"""Types the username and the password into the program the user was in (Linux).

Wayland does not let a program type into another one; the desktop portal does,
after asking the user. What is granted lasts until PassVault quits: it is never
written to disk. Enter is never pressed, so nothing is sent by itself.
"""
from __future__ import annotations

import secrets
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal

from ..i18n import L

try:   # only used on Linux; it talks to the local D-Bus, not to the network
    from jeepney import DBusAddress, MatchRule, message_bus, new_method_call
    from jeepney.io.blocking import open_dbus_connection
except ImportError:
    open_dbus_connection = None

TECLA_TAB = 0xFF09
PAUSA = 0.006              # seconds between key events: some programs lose faster ones
ESPERA_PERMISO = 120
PREGUNTO = 1.0             # an answer slower than this means that a person gave it
RUTA = "/org/freedesktop/portal/desktop"


class ErrorTeclado(Exception):
    """A message for the user."""


def disponible() -> bool:
    return sys.platform.startswith("linux") and open_dbus_connection is not None


def simbolos(texto: str) -> list[int]:
    """X11 key symbols. Refuses what could press Enter or be lost on the way."""
    salida = []
    for letra in texto:
        numero = ord(letra)
        if 0x20 <= numero <= 0x7E or 0xA0 <= numero <= 0xFF:
            salida.append(numero)
        else:
            raise ErrorTeclado(L("Tiene un signo que no se puede escribir. Cópiala con Enter.",
                                 "It has a character that cannot be typed. Copy it with Enter."))
    return salida


def guion(usuario: str, contrasena: str, solo_contrasena: bool = False) -> list[int]:
    """What gets typed: the username, a tab and the password."""
    if not contrasena:
        raise ErrorTeclado(L("Esta cuenta no tiene contraseña.", "This account has no password."))
    if solo_contrasena or not usuario:
        return simbolos(contrasena)
    return [*simbolos(usuario), TECLA_TAB, *simbolos(contrasena)]


def _direccion(interfaz: str, ruta: str = RUTA):
    return DBusAddress(ruta, bus_name="org.freedesktop.portal.Desktop", interface=interfaz)


class Portal:
    """One keyboard session. Everything here blocks: use it from a thread."""

    def __init__(self, id_app: str = "passvault"):
        self.con = open_dbus_connection(bus="SESSION")
        self.remoto = _direccion("org.freedesktop.portal.RemoteDesktop")
        self.sesion = None
        try:   # so that the question carries our name; fails if there is no .desktop
            self._llamar(_direccion("org.freedesktop.host.portal.Registry"), "Register",
                         "sa{sv}", (id_app, {}))
        except ErrorTeclado:
            pass

    def _llamar(self, destino, metodo: str, firma: str, datos: tuple, espera: float = 20):
        respuesta = self.con.send_and_get_reply(
            new_method_call(destino, metodo, firma, datos), timeout=espera)
        if respuesta.header.message_type.name == "error":
            raise ErrorTeclado(L("El escritorio no permitió escribir: ",
                                 "The desktop did not allow typing: ") + str(respuesta.body[:1]))
        return respuesta.body

    def _pedir(self, metodo: str, firma: str, datos: tuple, opciones: dict, espera: float = 20) -> dict:
        """Portal methods answer later, with a signal on a path known beforehand."""
        ficha = "pv" + secrets.token_hex(8)
        quien = self.con.unique_name[1:].replace(".", "_")
        regla = MatchRule(type="signal", interface="org.freedesktop.portal.Request",
                          member="Response", path=f"{RUTA}/request/{quien}/{ficha}")
        self.con.send_and_get_reply(message_bus.AddMatch(regla), timeout=20)
        with self.con.filter(regla) as cola:
            self._llamar(self.remoto, metodo, firma,
                         (*datos, {**opciones, "handle_token": ("s", ficha)}))
            codigo, resultado = self.con.recv_until_filtered(cola, timeout=espera).body
        if codigo != 0:
            raise ErrorTeclado(L("No se dio el permiso para escribir.",
                                 "Permission to type was not given."))
        return {clave: valor[1] for clave, valor in resultado.items()}

    def abrir(self, ficha: str = "") -> tuple[str, bool]:
        """Returns the token that avoids asking again and whether somebody was asked."""
        self.sesion = self._pedir("CreateSession", "a{sv}", (), {
            "session_handle_token": ("s", "pv" + secrets.token_hex(8))})["session_handle"]
        opciones = {"types": ("u", 1), "persist_mode": ("u", 1)}   # keyboard; until we quit
        if ficha:
            opciones["restore_token"] = ("s", ficha)
        self._pedir("SelectDevices", "oa{sv}", (self.sesion,), opciones)
        inicio = time.monotonic()
        datos = self._pedir("Start", "osa{sv}", (self.sesion, ""), {}, ESPERA_PERMISO)
        return datos.get("restore_token", ""), time.monotonic() - inicio > PREGUNTO

    def pulsar(self, simbolo: int) -> None:
        for estado in (1, 0):
            self._llamar(self.remoto, "NotifyKeyboardKeysym", "oa{sv}iu",
                         (self.sesion, {}, simbolo, estado))
            time.sleep(PAUSA)

    def cerrar(self) -> None:
        try:
            if self.sesion:
                self._llamar(_direccion("org.freedesktop.portal.Session", self.sesion), "Close", "", ())
        except Exception:
            pass   # closing the connection ends the session too
        self.con.close()


class Escritor(QObject):
    terminado = Signal(str)   # empty, or what went wrong

    def __init__(self, padre=None, portal=Portal):
        super().__init__(padre)
        self._portal = portal
        self._ficha = ""
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    def ocupado(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def escribir(self, teclas: list[int]) -> None:
        if self.ocupado():
            return
        self._parar.clear()
        self._hilo = threading.Thread(target=self._trabajo, args=(teclas,), daemon=True)
        self._hilo.start()

    def parar(self) -> None:
        self._parar.set()

    def _trabajo(self, teclas: list[int]) -> None:
        aviso, portal = "", None
        try:
            portal = self._portal()
            self._ficha, pregunto = portal.abrir(self._ficha)
            if pregunto:
                # The question took the focus: typing now could land anywhere.
                aviso = L("Permiso concedido. Pon el cursor en el campo y repite.",
                          "Permission given. Put the cursor in the field and do it again.")
                return
            for tecla in teclas:
                if self._parar.is_set():
                    aviso = L("Se dejó de escribir: cambió la ventana.",
                              "Typing stopped: the window changed.")
                    return
                portal.pulsar(tecla)
        except ErrorTeclado as exc:
            aviso = str(exc)
        except Exception as exc:   # no bus, no portal, timeouts
            aviso = L("Este escritorio no permite escribir por ti. ",
                      "This desktop does not allow typing for you. ") + type(exc).__name__
        finally:
            if portal:
                portal.cerrar()
            self.terminado.emit(aviso)
