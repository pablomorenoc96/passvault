"""Small pieces shared by every Qt window."""
from __future__ import annotations

from PySide6.QtCore import QEventLoop, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPalette
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QToolButton, QWidget)

from .. import config, i18n

# Meaning colors; everything else comes from the system palette.
PELIGRO, AVISO, EXITO = "#e5484d", "#c98a0c", "#3fa45b"


def L(es: str, en: str) -> str:
    """Short interface texts that are used only once."""
    return es if i18n.get_idioma() == "es" else en


def abierto(ventana: QDialog) -> int:
    """Modal dialog that survives being hidden.

    ``exec()`` returns as soon as its dialog is hidden, and locking the vault
    hides every window. This waits for ``finished`` instead, so a half-typed
    form is still there after unlocking.
    """
    bucle = QEventLoop()
    ventana.finished.connect(bucle.quit)
    ventana.setModal(True)
    ventana.show()
    ventana.raise_()
    ventana.activateWindow()
    bucle.exec()
    return ventana.result()


def mensaje(padre, texto: str, icono=QMessageBox.Information, titulo: str = "") -> None:
    caja = QMessageBox(icono, titulo or config.APP_NAME, texto, QMessageBox.Ok, padre)
    caja.setTextFormat(Qt.PlainText)
    abierto(caja)
    caja.deleteLater()


def preguntar(padre, texto: str, si: str = "", no: str = "", icono=QMessageBox.Question) -> bool:
    caja = QMessageBox(icono, config.APP_NAME, texto, QMessageBox.NoButton, padre)
    caja.setTextFormat(Qt.PlainText)
    aceptar = caja.addButton(si or L("Sí", "Yes"), QMessageBox.YesRole)
    rechazar = caja.addButton(no or L("No", "No"), QMessageBox.NoRole)
    caja.setDefaultButton(rechazar)
    caja.setEscapeButton(rechazar)
    abierto(caja)
    elegido = caja.clickedButton() == aceptar   # "is" fails with PySide wrappers
    caja.deleteLater()
    return elegido


def elegir_archivo(padre, titulo: str, filtro: str, guardar: bool = False,
                   sugerido: str = "") -> str:
    """Qt's own file dialog: the native one cannot be hidden when the vault locks."""
    dialogo = QFileDialog(padre, titulo, "", filtro)
    dialogo.setOption(QFileDialog.DontUseNativeDialog, True)
    if guardar:
        dialogo.setAcceptMode(QFileDialog.AcceptSave)
        dialogo.selectFile(sugerido)
        dialogo.setDefaultSuffix(sugerido.rsplit(".", 1)[-1])
    else:
        dialogo.setFileMode(QFileDialog.ExistingFile)
    ruta = dialogo.selectedFiles()[0] if abierto(dialogo) == QDialog.Accepted else ""
    dialogo.deleteLater()
    return ruta


def mono(tamano: int = 0) -> QFont:
    fuente = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    if tamano:
        fuente.setPointSize(tamano)
    return fuente


def titulo(texto: str) -> QLabel:
    etiqueta = texto_plano(texto)
    fuente = etiqueta.font()
    fuente.setPointSize(fuente.pointSize() + 5)
    fuente.setBold(True)
    etiqueta.setFont(fuente)
    return etiqueta


def seccion(texto: str) -> QLabel:
    etiqueta = tenue(texto.upper())
    fuente = etiqueta.font()
    fuente.setPointSize(max(7, fuente.pointSize() - 1))
    fuente.setBold(True)
    etiqueta.setFont(fuente)
    return etiqueta


def texto_plano(texto: str = "", ajustar: bool = False) -> QLabel:
    """Vault data must never be read as rich text."""
    etiqueta = QLabel(texto)
    etiqueta.setTextFormat(Qt.PlainText)
    etiqueta.setWordWrap(ajustar)
    return etiqueta


def tenue(texto: str = "", ajustar: bool = False) -> QLabel:
    etiqueta = texto_plano(texto, ajustar)
    etiqueta.setForegroundRole(QPalette.PlaceholderText)
    return etiqueta


def colorear(etiqueta: QLabel, color: str) -> None:
    etiqueta.setStyleSheet(f"color: {color}" if color else "")


def boton_icono(texto: str, ayuda: str, accion=None) -> QToolButton:
    boton = QToolButton()
    boton.setText(texto)
    boton.setFixedSize(34, 30)   # emoji glyphs differ in height
    boton.setToolTip(ayuda)
    boton.setAccessibleName(ayuda)
    if accion:
        boton.clicked.connect(lambda _=False: accion())
    return boton


class BarraFortaleza(QWidget):
    """Five segments that show how strong a password is."""

    def __init__(self):
        super().__init__()
        self.puntaje, self.color = -1, ""
        self.setFixedHeight(7)

    def actualizar(self, puntaje: int, color: str = "") -> None:
        self.puntaje, self.color = puntaje, color
        self.update()

    def paintEvent(self, _evento) -> None:
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.Antialiasing)
        pintor.setPen(Qt.NoPen)
        ancho = (self.width() - 4 * 4) / 5
        apagado = self.palette().color(QPalette.Mid)
        for i in range(5):
            pintor.setBrush(QColor(self.color) if i <= self.puntaje else apagado)
            pintor.drawRoundedRect(int(i * (ancho + 4)), 0, int(ancho), self.height(), 3, 3)


class CampoContrasena(QWidget):
    """Password field with show, copy and generate buttons."""

    def __init__(self, valor: str = "", al_generar=None, al_copiar=None):
        super().__init__()
        fila = QHBoxLayout(self)
        fila.setContentsMargins(0, 0, 0, 0)
        self.entrada = QLineEdit(valor)
        self.entrada.setEchoMode(QLineEdit.Password)
        self.entrada.setFont(mono())
        fila.addWidget(self.entrada, 1)
        fila.addWidget(boton_icono("👁", L("Mostrar u ocultar", "Show or hide"), self.alternar))
        if al_copiar:
            fila.addWidget(boton_icono("📋", L("Copiar al portapapeles", "Copy to clipboard"),
                                       lambda: al_copiar(self.entrada.text())))
        if al_generar:
            fila.addWidget(boton_icono("✨", L("Generar contraseña segura", "Generate a strong password"),
                                       al_generar))

    def alternar(self) -> None:
        self.mostrar(self.entrada.echoMode() == QLineEdit.Password)

    def mostrar(self, visible: bool) -> None:
        self.entrada.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)


# window, field, alternate row, button, text, faded text, highlight, border, link
TEMAS = {
    "oscuro": ("#14161b", "#1c1f26", "#1f232b", "#242832", "#e7e9ee", "#98a0ad", "#2b3a5c",
               "#444b5a", "#6b93ff"),
    "claro": ("#eef0f4", "#ffffff", "#f5f6f9", "#ffffff", "#1b1f27", "#6a7280", "#d6e2ff",
              "#c3c8d3", "#2f62e0"),
}


def aplicar_tema(nombre: str) -> None:
    """``sistema`` follows the desktop; ``oscuro`` and ``claro`` force their colors.

    ``QStyleHints.setColorScheme`` is ignored by the KDE platform theme.
    """
    if nombre not in TEMAS:
        QApplication.setPalette(QPalette())   # an empty palette returns to the system's
        return
    ventana, campo, alterna, boton, texto, tenue_, resaltado, borde, enlace = map(QColor, TEMAS[nombre])
    paleta = QPalette()
    for rol, color in ((QPalette.Window, ventana), (QPalette.Base, campo),
                       (QPalette.AlternateBase, alterna), (QPalette.Button, boton),
                       (QPalette.WindowText, texto), (QPalette.Text, texto),
                       (QPalette.ButtonText, texto), (QPalette.HighlightedText, texto),
                       (QPalette.ToolTipBase, campo), (QPalette.ToolTipText, texto),
                       (QPalette.PlaceholderText, tenue_), (QPalette.Highlight, resaltado),
                       (QPalette.Mid, borde), (QPalette.Link, enlace)):
        paleta.setColor(rol, color)
    for rol in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        paleta.setColor(QPalette.Disabled, rol, tenue_)
    QApplication.setPalette(paleta)


def cerrar_emergentes() -> None:
    while (emergente := QApplication.activePopupWidget()) is not None:
        emergente.close()
        if QApplication.activePopupWidget() == emergente:
            return
