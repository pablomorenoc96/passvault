"""What ties the program to the desktop: single instance, session lock and autostart."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import SLOT, QObject, QSettings, Signal, Slot
# Local, same-user messages only. Nothing else may be imported from QtNetwork.
from PySide6.QtNetwork import QLocalServer, QLocalSocket

ORDENES = ("mostrar", "buscar", "nada")
CLAVE_WINDOWS = r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run"


def nombre_canal(carpeta: Path) -> str:
    """One channel per data folder, inside the user's private folder when there is one."""
    huella = hashlib.sha256(str(Path(carpeta).resolve()).encode()).hexdigest()[:16]
    privada = os.environ.get("XDG_RUNTIME_DIR", "")
    if sys.platform != "win32" and os.path.isdir(privada):
        return f"{privada}/passvault-{huella}"
    return f"passvault-{huella}"


def avisar(nombre: str, orden: str, ficha: str = "") -> bool:
    """Hands ``orden`` to the open program. False if there is none.

    ``ficha`` is the Wayland token that lets the other process take the focus.
    """
    enchufe = QLocalSocket()
    enchufe.connectToServer(nombre)
    if not enchufe.waitForConnected(500):
        return False
    enchufe.write(f"{orden} {ficha}\n".encode())
    enchufe.waitForBytesWritten(1000)
    # The other side hangs up once it has read the order. Leaving earlier can
    # lose it on Windows, where the pipe goes away with whoever wrote.
    if enchufe.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        enchufe.waitForDisconnected(3000)
    return True


class Canal(QObject):
    """Receives the orders of later launches. It never answers: no data leaves through it."""

    orden = Signal(str)

    def __init__(self, nombre: str, padre=None):
        super().__init__(padre)
        self.nombre = nombre
        self.servidor = QLocalServer(self)
        self.servidor.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.servidor.newConnection.connect(self._atender)

    def escuchar(self) -> bool:
        if self.servidor.listen(self.nombre):
            return True
        QLocalServer.removeServer(self.nombre)   # left behind by a crash
        return self.servidor.listen(self.nombre)

    def _atender(self) -> None:
        while (enchufe := self.servidor.nextPendingConnection()) is not None:
            enchufe.readyRead.connect(lambda e=enchufe: self._leer(e))
            enchufe.disconnected.connect(enchufe.deleteLater)
            self._leer(enchufe)

    def _leer(self, enchufe) -> None:
        if enchufe.canReadLine():
            linea = bytes(enchufe.readLine(4096)).decode("utf-8", "replace")
            enchufe.disconnectFromServer()   # one order per connection
            orden, _, ficha = linea.strip().partition(" ")
            if orden in ORDENES:
                if ficha and "\0" not in ficha:
                    os.environ["XDG_ACTIVATION_TOKEN"] = ficha   # Qt spends it on the next window
                self.orden.emit(orden)
            return
        if enchufe.bytesAvailable() > 4096:
            enchufe.abort()


class Sesion(QObject):
    """Says when the screen is locked or the machine is about to sleep (Linux)."""

    ausente = Signal()

    def __init__(self, padre=None):
        super().__init__(padre)
        self.conectada = False
        try:
            from PySide6.QtDBus import QDBusConnection
        except ImportError:
            return
        self._buses = QDBusConnection.sessionBus(), QDBusConnection.systemBus()
        pantalla = self._buses[0].connect(
            "org.freedesktop.ScreenSaver", "", "org.freedesktop.ScreenSaver",
            "ActiveChanged", self, SLOT("cambio(bool)"))
        self._buses[1].connect("org.freedesktop.login1", "/org/freedesktop/login1",
                               "org.freedesktop.login1.Manager", "PrepareForSleep",
                               self, SLOT("cambio(bool)"))
        self.conectada = pantalla

    @Slot(bool)
    def cambio(self, activo: bool) -> None:
        if activo:
            self.ausente.emit()


# ------------------------------------------------------------------ autostart
def _orden_propia() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--oculto"]
    python = Path(sys.executable)
    if sys.platform == "win32" and python.with_name("pythonw.exe").exists():
        python = python.with_name("pythonw.exe")   # no console window
    return [str(python), str(Path(__file__).resolve().parents[2] / "gestor_passwords.py"), "--oculto"]


def _entrecomillar(texto: str) -> str:
    """One argument of ``Exec``, as the Desktop Entry specification asks."""
    for signo in ("\\", '"', "`", "$"):
        texto = texto.replace(signo, "\\" + signo)
    # The backslash is escaped once more because the value is itself a string.
    return '"' + texto.replace("\\", "\\\\").replace("%", "%%") + '"'


def _archivo_arranque() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "autostart" / "passvault.desktop"


def arranca_solo() -> bool:
    if sys.platform == "win32":
        return QSettings(CLAVE_WINDOWS, QSettings.NativeFormat).contains("PassVault")
    return _archivo_arranque().exists()


def arrancar_solo(activar: bool) -> None:
    """Opens PassVault in the tray, still locked, when the session starts."""
    if sys.platform == "win32":
        registro = QSettings(CLAVE_WINDOWS, QSettings.NativeFormat)
        if activar:
            registro.setValue("PassVault", subprocess.list2cmdline(_orden_propia()))
        else:
            registro.remove("PassVault")
        return
    archivo = _archivo_arranque()
    if not activar:
        archivo.unlink(missing_ok=True)
        return
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text("[Desktop Entry]\nType=Application\nName=PassVault\nIcon=passvault\n"
                       f"Exec={' '.join(map(_entrecomillar, _orden_propia()))}\n"
                       "Terminal=false\nStartupNotify=false\n", encoding="utf-8")
