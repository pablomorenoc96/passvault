"""Locking drops the decrypted data, and a locked vault can never be saved."""
from __future__ import annotations

import pytest

from gestorpass.boveda import Boveda, Entrada
from gestorpass.crypto import ContrasenaIncorrecta, ErrorBoveda

CLAVE = "MaestraSegura123!*Test"


def test_cerrar_suelta_los_datos_y_reabrir_los_devuelve(boveda_con_datos):
    antes = [e.como_dict() for e in boveda_con_datos.entradas]
    boveda_con_datos.cerrar()
    assert boveda_con_datos.entradas == [] and boveda_con_datos._contrasena is None
    with pytest.raises(ContrasenaIncorrecta):
        boveda_con_datos.reabrir("otra")
    assert boveda_con_datos.cerrada
    boveda_con_datos.reabrir(CLAVE)
    assert [e.como_dict() for e in boveda_con_datos.entradas] == antes
    assert not boveda_con_datos.cerrada


@pytest.mark.parametrize("accion", [
    lambda b: b.guardar(),
    lambda b: b.agregar(Entrada(sitio="x", usuario="y", contrasena="z")),
    lambda b: b.cambiar_maestra("OtraMaestra123!"),
    lambda b: b.eliminar(["x"]),
    lambda b: b.importar_texto("a.com,b,c"),
])
def test_cerrada_nunca_escribe(boveda_con_datos, accion):
    """Writing while locked would leave an empty vault over the good one."""
    ruta = boveda_con_datos.ruta
    carpeta = {p: p.read_bytes() for p in ruta.parent.rglob("*") if p.is_file()}
    boveda_con_datos.cerrar()
    try:
        accion(boveda_con_datos)
    except ErrorBoveda:
        pass
    assert {p: p.read_bytes() for p in ruta.parent.rglob("*") if p.is_file()} == carpeta
    boveda_con_datos.reabrir(CLAVE)
    assert len(boveda_con_datos.entradas) == 3


def test_reabrir_conserva_lo_de_versiones_nuevas(boveda_con_datos):
    boveda_con_datos._extra = {"algo_nuevo": [1, 2]}
    boveda_con_datos.guardar()
    boveda_con_datos.cerrar()
    boveda_con_datos.reabrir(CLAVE)
    boveda_con_datos.guardar()
    assert Boveda.abrir(boveda_con_datos.ruta, CLAVE)._extra == {"algo_nuevo": [1, 2]}


def test_buscar_pone_primero_lo_mas_probable(boveda_vacia):
    for sitio, usuario, favorito in (("mi github viejo", "a", False), ("zeta", "github@x.mx", False),
                                     ("GitHub", "b", False), ("github.io", "c", True)):
        boveda_vacia.agregar(Entrada(sitio=sitio, usuario=usuario, favorito=favorito))
    assert [e.sitio for e in boveda_vacia.buscar(" git ")] == [
        "github.io", "GitHub", "mi github viejo", "zeta"]
    assert len(boveda_vacia.buscar()) == 4
