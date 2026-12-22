"""Typing into other programs, with an invented portal: nothing is really typed."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from gestorpass import i18n  # noqa: E402
from gestorpass.qt import teclado  # noqa: E402


@pytest.fixture(autouse=True)
def espanol():
    i18n.set_idioma("es")


def test_guion_usuario_tab_contrasena():
    assert teclado.guion("añ", "B ~") == [0x61, 0xF1, teclado.TECLA_TAB, 0x42, 0x20, 0x7E]
    assert teclado.guion("ana", "x", solo_contrasena=True) == [0x78]
    assert teclado.guion("", "x") == [0x78]


@pytest.mark.parametrize("usuario, contrasena", [
    ("ana", ""), ("ana", "a\nb"), ("ana", "a\rb"), ("ana", "a\tb"), ("a\tb", "c"),
    ("ana", "clave€"), ("ana", "a\x00"), ("ana", "a\x7f"), ("ana", "a\x9fb")])
def test_nunca_pulsa_enter_ni_escribe_a_medias(usuario, contrasena):
    with pytest.raises(teclado.ErrorTeclado) as error:
        teclado.guion(usuario, contrasena)
    assert "clave€" not in str(error.value)


class PortalFalso:
    pregunta = False
    falla = None
    al_pulsar = None

    def __init__(self):
        type(self).ultimo = self
        self.teclas, self.cerrado = [], False

    def abrir(self, ficha):
        self.ficha = ficha
        if self.falla:
            raise self.falla
        return "ficha-2", self.pregunta

    def pulsar(self, tecla):
        self.teclas.append(tecla)
        if self.al_pulsar:
            self.al_pulsar()

    def cerrar(self):
        self.cerrado = True


def correr(escritor, teclas=(1, 2, 3)):
    avisos = []
    escritor.terminado.connect(avisos.append)
    escritor._trabajo(list(teclas))
    escritor.terminado.disconnect(avisos.append)
    assert PortalFalso.ultimo.cerrado          # the permission is never left open
    return avisos[0], PortalFalso.ultimo


def test_escribe_y_recuerda_el_permiso_solo_en_memoria():
    escritor = teclado.Escritor(portal=PortalFalso)
    aviso, portal = correr(escritor)
    assert (aviso, portal.teclas, portal.ficha) == ("", [1, 2, 3], "")
    assert correr(escritor)[1].ficha == "ficha-2"


def test_si_pregunto_no_escribe_hasta_la_siguiente(monkeypatch):
    monkeypatch.setattr(PortalFalso, "pregunta", True)
    aviso, portal = correr(teclado.Escritor(portal=PortalFalso))
    assert portal.teclas == [] and "repite" in aviso


def test_se_detiene_a_media_palabra(monkeypatch):
    escritor = teclado.Escritor(portal=PortalFalso)
    monkeypatch.setattr(PortalFalso, "al_pulsar", staticmethod(escritor.parar))
    aviso, portal = correr(escritor)
    assert portal.teclas == [1] and "dejó de escribir" in aviso


@pytest.mark.parametrize("falla, dice", [
    (teclado.ErrorTeclado("No se dio el permiso"), "permiso"), (TimeoutError(), "no permite")])
def test_los_fallos_se_dicen(monkeypatch, falla, dice):
    monkeypatch.setattr(PortalFalso, "falla", falla)
    aviso, portal = correr(teclado.Escritor(portal=PortalFalso))
    assert dice in aviso and portal.teclas == []
