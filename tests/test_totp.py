"""One-time codes: RFC 6238 vectors, what the user may paste, and never losing a key."""
from __future__ import annotations

import base64

import pytest

from gestorpass import i18n, totp
from gestorpass.boveda import Boveda, Entrada

CLAVE = "MaestraSegura123!*Test"
SECRETO = "JBSWY3DPEHPK3PXP"
ENLACE = f"otpauth://totp/GitHub:octocat?secret={SECRETO}&issuer=GitHub&algorithm=SHA256&digits=8&period=60"
# RFC 6238, appendix B
SEMILLAS = {"SHA1": b"12345678901234567890", "SHA256": b"12345678901234567890123456789012",
            "SHA512": b"1234567890123456789012345678901234567890123456789012345678901234"}
VECTORES = [
    (59, "94287082", "46119246", "90693936"),
    (1111111109, "07081804", "68084774", "25091201"),
    (1111111111, "14050471", "67062674", "99943326"),
    (1234567890, "89005924", "91819424", "93441116"),
    (2000000000, "69279037", "90698825", "38618901"),
    (20000000000, "65353130", "77737706", "47863826"),
]


@pytest.mark.parametrize("momento, sha1, sha256, sha512", VECTORES)
def test_vectores_de_la_rfc(momento, sha1, sha256, sha512):
    for algoritmo, esperado in (("SHA1", sha1), ("SHA256", sha256), ("SHA512", sha512)):
        secreto = base64.b32encode(SEMILLAS[algoritmo]).decode()
        clave = totp.leer(f"otpauth://totp/x?secret={secreto}&digits=8&algorithm={algoritmo}")
        assert clave.codigo(momento) == esperado


@pytest.mark.parametrize("texto", [
    SECRETO, "jbsw y3dp ehpk 3pxp", "JBSW-Y3DP-EHPK-3PXP", f"  {SECRETO}\n",
    f"otpauth://totp/x?secret={SECRETO}", f"OTPAUTH://TOTP/x?SECRET={SECRETO.lower()}&issuer=y"])
def test_formas_de_pegar_la_misma_clave(texto):
    assert totp.leer(texto) == totp.leer(SECRETO)
    assert totp.leer(texto).secreto == b"Hello!\xde\xad\xbe\xef"


@pytest.mark.parametrize("texto", [
    "", "123456", "234567", "no es una clave 1890", f"otpauth://hotp/x?secret={SECRETO}&counter=1",
    "otpauth://totp/x", "https://ejemplo.com/?secret=" + SECRETO, "otpauth-migration://offline?data=x",
    f"otpauth://totp/x?secret={SECRETO}&digits=abc", f"otpauth://totp/x?secret={SECRETO}&digits=40",
    f"otpauth://totp/x?secret={SECRETO}&period=0", f"otpauth://totp/x?secret={SECRETO}&algorithm=MD5",
    f"otpauth://totp/x?secret={SECRETO}&encoder=steam", "otpauth://[totp/x"])
def test_lo_que_no_sirve_se_dice(texto):
    with pytest.raises(totp.ErrorTotp) as error:
        totp.leer(texto)
    assert str(error.value) and SECRETO not in str(error.value)


def test_cuenta_atras_y_lectura():
    clave = totp.leer(ENLACE)
    assert (clave.digitos, clave.periodo, clave.algoritmo) == (8, 60, "SHA256")
    assert clave.restan(0) == 60 and clave.restan(59.9) == 1 and clave.restan(60) == 60
    assert totp.agrupado("123456") == "123 456" and totp.agrupado("12345678") == "1234 5678"
    assert "Hello" not in repr(clave)


def test_se_guarda_y_la_conservan_las_versiones_anteriores(boveda_vacia):
    boveda_vacia.agregar(Entrada(sitio="GitHub", totp=ENLACE))
    boveda_vacia.cerrar()
    boveda_vacia.reabrir(CLAVE)
    entrada = boveda_vacia.entradas[0]
    assert entrada.totp == ENLACE
    boveda_vacia.actualizar(entrada.id, sitio="GitHub 2")
    assert Boveda.abrir(boveda_vacia.ruta, CLAVE).entradas[0].totp == ENLACE
    # 2.2 to 3.1 do not know the field: they keep it among the extra ones.
    conocidos = set(Entrada.__dataclass_fields__) - {"extra", "totp"}
    datos = entrada.como_dict()
    assert {k: v for k, v in datos.items() if k not in conocidos} == {"totp": ENLACE}
    assert Entrada.desde_dict({"sitio": "vieja", "usuario": "sin el campo"}).totp == ""


@pytest.mark.parametrize("exportar, importar, archivo", [
    ("exportar_csv", "importar_csv", "a.csv"), ("exportar_keepassxc", "importar_csv", "k.csv"),
    ("exportar_excel", "importar_excel", "a.xlsx")])
def test_exportar_e_importar_conserva_la_clave(boveda_vacia, tmp_path, exportar, importar, archivo):
    boveda_vacia.agregar(Entrada(sitio="GitHub", usuario="u", contrasena="c", totp=ENLACE))
    boveda_vacia.agregar(Entrada(sitio="sin", usuario="u", contrasena="d"))
    getattr(boveda_vacia, exportar)(tmp_path / archivo)
    otra = Boveda.crear(tmp_path / "otra.dat", CLAVE)
    getattr(otra, importar)(tmp_path / archivo)
    assert {e.sitio: e.totp for e in otra.entradas} == {"GitHub": ENLACE, "sin": ""}


def test_importar_una_repetida_completa_la_clave_y_no_la_pisa(boveda_vacia, tmp_path):
    for sitio, clave in (("a", ""), ("b", SECRETO)):
        boveda_vacia.agregar(Entrada(sitio=sitio, usuario="u", contrasena="c", totp=clave))
    archivo = tmp_path / "x.csv"
    archivo.write_text(f"name,username,password,totp\na,u,c,{ENLACE}\nb,u,c,{ENLACE}\n", encoding="utf-8")
    assert boveda_vacia.importar_csv(archivo) == (0, 2)
    abierta = Boveda.abrir(boveda_vacia.ruta, CLAVE)
    assert {e.sitio: e.totp for e in abierta.entradas} == {"a": ENLACE, "b": SECRETO}


def test_en_ingles_no_queda_espanol():
    from gestorpass import fortaleza
    i18n.set_idioma("en")
    try:
        for contrasena in ("123456", "abcabcabc", "aaaa1999", "password", "Corta-1x"):
            assert fortaleza.evaluar(contrasena)["avisos"]
            for aviso in fortaleza.evaluar(contrasena)["avisos"]:
                assert not set(aviso) & set("áéíóúñ") and not aviso.startswith(("Sol", "Contiene", "Menos", "Dem"))
        with pytest.raises(totp.ErrorTotp, match="too short"):
            totp.leer("123456")
    finally:
        i18n.set_idioma("es")
