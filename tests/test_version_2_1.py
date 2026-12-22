"""Regresiones corregidas en la 2.1: respaldo, permisos, importación y arranque en Linux."""
from __future__ import annotations

import csv
import json
import os
import stat
import sys
from pathlib import Path

import pytest

from gestorpass import app, config, crypto, i18n
from gestorpass.boveda import Boveda, ContrasenaIncorrecta, Entrada, ErrorBoveda, _dominio

CLAVE = "ClaveDePrueba123!"


@pytest.fixture(autouse=True)
def kdf_rapido(monkeypatch):
    monkeypatch.setattr(crypto, "parametros_kdf",
                        lambda: {"algo": "scrypt", "n": 1024, "r": 8, "p": 1})


@pytest.fixture
def boveda(tmp_path) -> Boveda:
    b = Boveda.crear(tmp_path / "vault.dat", CLAVE)
    b.agregar(Entrada(sitio="Uno", usuario="u", contrasena="c1"))
    b.agregar(Entrada(sitio="Dos", usuario="u", contrasena="c2"))
    return b


def _danar(ruta: Path) -> None:
    archivo = json.loads(ruta.read_text(encoding="utf-8"))
    datos = bytearray(crypto._b64d(archivo["datos"]))
    datos[5] ^= 0xFF
    archivo["datos"] = crypto._b64e(bytes(datos))
    ruta.write_text(json.dumps(archivo), encoding="utf-8")


# ------------------------------------------------------------------ respaldo
def test_datos_danados_se_recuperan_del_respaldo(boveda):
    boveda.guardar()
    _danar(boveda.ruta)
    respaldo = Path(f"{boveda.ruta}.bak")
    bueno = respaldo.read_bytes()

    rescatada = Boveda.abrir(boveda.ruta, CLAVE)

    assert rescatada.recuperada
    assert [e.sitio for e in rescatada.entradas] == ["Uno", "Dos"]
    assert respaldo.read_bytes() == bueno, "el dañado no debe pisar el respaldo bueno"
    assert len(list(boveda.ruta.parent.glob("vault.dat.danada-*"))) == 1
    assert not Boveda.abrir(boveda.ruta, CLAVE).recuperada


def test_clave_incorrecta_no_toca_los_archivos(boveda):
    antes = {p.name: p.read_bytes() for p in boveda.ruta.parent.iterdir() if p.is_file()}
    with pytest.raises(ContrasenaIncorrecta):
        Boveda.abrir(boveda.ruta, "otra")
    assert antes == {p.name: p.read_bytes() for p in boveda.ruta.parent.iterdir() if p.is_file()}


def test_si_falta_la_boveda_se_usa_el_respaldo(boveda):
    boveda.guardar()
    boveda.ruta.unlink()
    with pytest.raises(ErrorBoveda):
        Boveda.crear(boveda.ruta, "nueva")
    assert len(Boveda.abrir(boveda.ruta, CLAVE).entradas) == 2


def test_error_de_lectura_no_aparta_la_boveda(boveda, monkeypatch):
    def sin_permiso(_self):
        raise PermissionError("no")
    monkeypatch.setattr(Path, "read_bytes", sin_permiso)
    with pytest.raises(ErrorBoveda):
        Boveda.abrir(boveda.ruta, CLAVE)
    assert boveda.ruta.exists()


def test_abre_bovedas_de_la_2_0(boveda):
    archivo = json.loads(boveda.ruta.read_text(encoding="utf-8"))
    del archivo["suma"]
    boveda.ruta.write_text(json.dumps(archivo), encoding="utf-8")
    abierta = Boveda.abrir(boveda.ruta, CLAVE)
    assert len(abierta.entradas) == 2
    abierta.guardar()
    assert "suma" in json.loads(boveda.ruta.read_text(encoding="utf-8"))


def test_cambiar_maestra_tambien_renueva_el_respaldo(boveda):
    boveda.cambiar_maestra("LaNueva456!")
    for ruta in (boveda.ruta, Path(f"{boveda.ruta}.bak")):
        crypto.descifrar(ruta.read_bytes(), "LaNueva456!")
        with pytest.raises(ContrasenaIncorrecta):
            crypto.descifrar(ruta.read_bytes(), CLAVE)


@pytest.mark.parametrize("cambio", [
    lambda b: b.agregar(Entrada(sitio="Tres")),
    lambda b: b.actualizar(b.entradas[0].id, contrasena="otra"),
    lambda b: b.eliminar([b.entradas[0].id]),
    lambda b: b.importar_texto("Cuatro,u,c"),
])
def test_si_no_se_puede_guardar_la_memoria_no_cambia(boveda, monkeypatch, cambio):
    antes = [e.como_dict() for e in boveda.entradas]

    def disco_lleno(*_args):
        raise OSError("disco lleno")
    monkeypatch.setattr(crypto, "escribir_atomico", disco_lleno)
    with pytest.raises(ErrorBoveda):
        cambio(boveda)
    assert [e.como_dict() for e in boveda.entradas] == antes


# ------------------------------------------------------------------ permisos
@pytest.mark.skipif(os.name != "posix", reason="permisos de POSIX")
def test_los_archivos_solo_los_lee_su_dueno(boveda, tmp_path):
    previa = os.umask(0o022)
    try:
        boveda.guardar()
        boveda.exportar_csv(tmp_path / "a.csv")
        boveda.exportar_excel(tmp_path / "a.xlsx")
        boveda.exportar_keepassxc(tmp_path / "k.csv")
    finally:
        os.umask(previa)
    for nombre in ("vault.dat", "vault.dat.bak", "a.csv", "a.xlsx", "k.csv"):
        assert stat.S_IMODE((tmp_path / nombre).stat().st_mode) == 0o600, nombre


# ------------------------------------------------------------------ importar
@pytest.mark.parametrize("linea, esperado", [
    ("S,u,c", ("c", "", "")),
    ("S,u,c,https://s.com,Web", ("c", "https://s.com", "Web")),
    ("S,u,c,s.com", ("c", "s.com", "")),
    ("S,u,c,192.168.1.1", ("c", "192.168.1.1", "")),
    ("S,u,c,,Web", ("c", "", "Web")),
    ('S,u,"cla,ve1"', ("cla,ve1", "", "")),
    ('S,u,cla"ve', ('cla"ve', "", "")),
])
def test_importar_texto_valido(tmp_path, linea, esperado):
    b = Boveda.crear(tmp_path / "v.dat", CLAVE)
    assert b.importar_texto(linea) == (1, 0)
    e = b.entradas[0]
    assert (e.contrasena, e.url, e.categoria) == esperado


@pytest.mark.parametrize("linea", ["S,u,cla,ve1", "S,u,a,b,c,d", 'S,u,"abierta'])
def test_importar_texto_no_corta_contrasenas(tmp_path, linea):
    b = Boveda.crear(tmp_path / "v.dat", CLAVE)
    assert b.importar_texto("Bien,u,c\n" + linea) == (1, 1)
    assert b.lineas_dudosas == [2]


def test_importar_csv_de_firefox(tmp_path):
    origen = tmp_path / "firefox.csv"
    origen.write_text('"url","username","password"\n'
                      '"https://www.ejemplo.com:8080/login","yo"," con espacio "\n',
                      encoding="utf-8")
    b = Boveda.crear(tmp_path / "v.dat", CLAVE)
    assert b.importar_csv(origen) == (1, 0)
    assert b.entradas[0].sitio == "ejemplo.com"
    assert b.entradas[0].contrasena == " con espacio "


@pytest.mark.parametrize("url, dominio", [
    ("https://www.ejemplo.com/a?b=c@d", "ejemplo.com"),
    ("http://yo:clave@sitio.org:81", "sitio.org"),
    ("ejemplo.mx/ruta", "ejemplo.mx"),
    ("", ""),
])
def test_dominio(url, dominio):
    assert _dominio(url) == dominio


def test_exportar_para_keepassxc_no_altera_contrasenas(tmp_path):
    b = Boveda.crear(tmp_path / "v.dat", CLAVE)
    b.agregar(Entrada(sitio="S", usuario="+u", contrasena='=1,"a"', notas="dos\nlíneas"))
    b.exportar_keepassxc(tmp_path / "k.csv")
    with open(tmp_path / "k.csv", encoding="utf-8", newline="") as fh:
        filas = list(csv.DictReader(fh))
    assert filas == [{"Group": "", "Title": "S", "Username": "+u", "Password": '=1,"a"',
                      "URL": "", "Notes": "dos\nlíneas"}]


# ------------------------------------------------------------------ sistema
@pytest.mark.skipif(sys.platform == "win32", reason="rutas de Linux")
def test_carpeta_de_datos_en_linux(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "directorio_app", lambda: tmp_path / "programa")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    nueva = tmp_path / ".local" / "share" / "GestorPasswords"
    assert config.directorio_datos() == nueva

    antigua = tmp_path / ".gestor_passwords"
    antigua.mkdir()
    (antigua / "vault.dat").write_bytes(b"x")
    assert config.directorio_datos() == antigua

    (nueva / "vault.dat.bak").write_bytes(b"x")
    assert config.directorio_datos() == nueva


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows lo dice el sistema")
@pytest.mark.parametrize("lang, idioma", [("es_MX.UTF-8", "es"), ("en_US.UTF-8", "en"), ("C", "en")])
def test_idioma_desde_el_entorno(monkeypatch, lang, idioma):
    for variable in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("LANG", lang)
    assert i18n.detectar_idioma_sistema() == idioma


# ------------------------------------------------------------------ bloqueo
@pytest.mark.parametrize("quieto, sin_revisar, minutos, bloquea", [
    (10, 2, 5, False),
    (301, 2, 5, True),
    (30, 25, 5, True),       # el equipo estuvo suspendido
    (9999, 9999, 0, False),  # bloqueo automático apagado
])
def test_bloqueo_automatico(monkeypatch, quieto, sin_revisar, minutos, bloquea):
    class Falsa:
        prefs = {"minutos_autobloqueo": minutos}
        bloqueada = cerrando = False
        _ultimo_uso, _ultima_revision = 10000 - quieto, 10000 - sin_revisar
        bloqueos = 0
        _vigilar_inactividad = None

        class root:
            after = staticmethod(lambda *_a: None)

        def bloquear(self, automatico):
            self.bloqueos += 1

    monkeypatch.setattr(app, "_ahora", lambda: 10000)
    falsa = Falsa()
    app.App._vigilar_inactividad(falsa)
    assert bool(falsa.bloqueos) is bloquea
