"""Regresiones y funciones de la 2.2: campos nuevos, copias con fecha y categorías."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from gestorpass import boveda as modulo
from gestorpass import categorias, crypto
from gestorpass.boveda import Boveda, Entrada

CLAVE = "ClaveDePrueba123!"


@pytest.fixture(autouse=True)
def kdf_rapido(monkeypatch):
    monkeypatch.setattr(crypto, "parametros_kdf",
                        lambda: {"algo": "scrypt", "n": 1024, "r": 8, "p": 1})


@pytest.fixture
def ruta(tmp_path) -> Path:
    return tmp_path / "vault.dat"


def _contenido(ruta: Path) -> dict:
    return crypto.descifrar(ruta.read_bytes(), CLAVE)[0]


# ------------------------------------------------------------ versiones nuevas
def test_los_campos_de_una_version_posterior_no_se_pierden(ruta):
    datos = {"creada": "2026", "modificada": "2026", "ajustes_nuevos": {"a": 1},
             "entradas": [{"id": "1", "sitio": "S", "totp": "SECRETO"}]}
    ruta.write_bytes(crypto.cifrar(datos, CLAVE, crypto.parametros_kdf()))

    b = Boveda.abrir(ruta, CLAVE)
    b.actualizar("1", usuario="yo", extra={})
    b.duplicar("1")
    with pytest.raises(Exception):
        b.actualizar("no-existe")

    guardado = _contenido(ruta)
    assert guardado["ajustes_nuevos"] == {"a": 1}
    assert [e["totp"] for e in guardado["entradas"]] == ["SECRETO", "SECRETO"]
    assert "extra" not in guardado["entradas"][0]


def test_un_formato_mas_nuevo_no_se_abre_ni_se_toca(ruta):
    b = Boveda.crear(ruta, CLAVE)
    b.agregar(Entrada(sitio="S"))
    archivo = json.loads(ruta.read_text(encoding="utf-8"))
    archivo["formato"] = crypto.FORMATO_VERSION + 1
    aad = json.dumps({k: archivo[k] for k in ("formato", "cifrado", "kdf", "sal", "nonce")},
                     sort_keys=True, separators=(",", ":")).encode("utf-8")
    archivo["suma"] = crypto._suma(aad, crypto._b64d(archivo["datos"]))
    ruta.write_text(json.dumps(archivo), encoding="utf-8")
    antes = {p: p.read_bytes() for p in ruta.parent.rglob("*") if p.is_file()}

    with pytest.raises(crypto.FormatoMasNuevo):
        Boveda.abrir(ruta, CLAVE)
    assert antes == {p: p.read_bytes() for p in ruta.parent.rglob("*") if p.is_file()}


# ------------------------------------------------------------ copias con fecha
def test_la_copia_del_dia_guarda_la_boveda_antes_del_primer_cambio(ruta):
    b = Boveda.crear(ruta, CLAVE)
    assert not b.carpeta_copias().exists()
    original = ruta.read_bytes()
    b.agregar(Entrada(sitio="Uno"))
    b.agregar(Entrada(sitio="Dos"))
    b.eliminar([e.id for e in b.entradas])

    copias = list(b.carpeta_copias().iterdir())
    assert len(copias) == 1 and copias[0].read_bytes() == original
    if os.name == "posix":
        assert stat.S_IMODE(copias[0].stat().st_mode) == 0o600


def test_solo_se_podan_las_copias_mas_viejas(ruta, monkeypatch):
    monkeypatch.setattr(modulo, "MAX_COPIAS", 3)
    b = Boveda.crear(ruta, CLAVE)
    b.carpeta_copias().mkdir()
    for dia in range(1, 6):
        (b.carpeta_copias() / f"vault-2000-01-0{dia}.dat").write_bytes(b"vieja")
    b.agregar(Entrada(sitio="S"))

    nombres = sorted(p.name for p in b.carpeta_copias().iterdir())
    assert len(nombres) == 3
    assert nombres[:2] == ["vault-2000-01-04.dat", "vault-2000-01-05.dat"]


def test_si_la_copia_falla_el_cambio_se_guarda(ruta):
    b = Boveda.crear(ruta, CLAVE)
    b.carpeta_copias().write_bytes(b"no es una carpeta")
    b.agregar(Entrada(sitio="S"))
    assert len(_contenido(ruta)["entradas"]) == 1


# ------------------------------------------------------------------ categorías
@pytest.mark.parametrize("sitio, url, esperada", [
    ("x", "https://accounts.google.com/login", "Tecnología"),
    ("x", "https://mail.google.com", "Correo"),
    ("x", "https://www.bbva.mx/personas", "Bancos"),
    ("x", "https://wwwmat.sat.gob.mx", "Gobierno"),
    ("x", "https://campus.universidad.edu.mx", "Trabajo y estudio"),
    ("Mercado Libre", "", "Compras"),
    ("Mi cuenta de Netflix", "", "Entretenimiento"),
    ("facebook.com", "", "Redes sociales"),
    ("Telcel", "https://pagina-sin-regla.mx", "Servicios y viajes"),
    ("Satélite de mi casa", "", ""),
    ("Algo raro", "https://netflix.estafa.example", ""),
    ("Router", "192.168.1.1", ""),
])
def test_categoria_sugerida(sitio, url, esperada):
    assert categorias.sugerir(Entrada(sitio=sitio, url=url)) == esperada


def test_el_usuario_no_decide_la_categoria():
    assert categorias.sugerir(Entrada(sitio="Foro", usuario="yo@gmail.com")) == ""


def test_asignar_categorias_no_toca_nada_mas(ruta):
    b = Boveda.crear(ruta, CLAVE)
    for i in range(150):
        b.entradas.append(Entrada(sitio=f"S{i}", usuario="u", contrasena=f"clave-{i}"))
    b.guardar()
    antes = {e.id: (e.sitio, e.usuario, e.contrasena, e.historial) for e in b.entradas}

    assert b.asignar_categorias({e.id: "Compras" for e in b.entradas}) == 150
    assert b.asignar_categorias({e.id: "Compras" for e in b.entradas}) == 0

    reabierta = Boveda.abrir(ruta, CLAVE)
    assert {e.id: (e.sitio, e.usuario, e.contrasena, e.historial)
            for e in reabierta.entradas} == antes
    assert reabierta.categorias() == ["Compras"]
