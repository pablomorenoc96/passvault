"""Quick search: type, press Enter, and the password is in the clipboard."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHeaderView, QLineEdit, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from .. import i18n
from .comun import L, tenue

MAXIMO = 50
FLECHAS = {Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown}


class Busqueda(QDialog):
    """Never shows a password. ``al_copiar(text, label)`` does the copying."""

    def __init__(self, boveda, al_copiar):
        super().__init__(None, Qt.Dialog | Qt.FramelessWindowHint)
        self.boveda = boveda
        self.al_copiar = al_copiar
        self._tuvo_foco = False
        self.setWindowTitle(L("Búsqueda rápida", "Quick search"))
        self.setModal(True)   # usable even while a form of the main window is open
        self.resize(560, 380)

        borde = QFrame()
        borde.setFrameShape(QFrame.StyledPanel)
        fuera = QVBoxLayout(self)
        fuera.setContentsMargins(0, 0, 0, 0)
        fuera.addWidget(borde)
        caja = QVBoxLayout(borde)
        caja.setContentsMargins(12, 12, 12, 10)

        self.campo = QLineEdit()
        self.campo.setPlaceholderText(i18n.t("search_placeholder"))
        fuente = self.campo.font()
        fuente.setPointSize(fuente.pointSize() + 4)
        self.campo.setFont(fuente)
        self.campo.textChanged.connect(self.llenar)
        self.campo.installEventFilter(self)
        caja.addWidget(self.campo)

        self.lista = QTreeWidget()
        self.lista.setColumnCount(2)
        self.lista.setHeaderHidden(True)
        self.lista.setRootIsDecorated(False)
        self.lista.setFocusPolicy(Qt.NoFocus)   # the text field keeps the keyboard
        self.lista.header().setStretchLastSection(False)
        for columna in (0, 1):
            self.lista.header().setSectionResizeMode(columna, QHeaderView.Stretch)
        self.lista.itemClicked.connect(lambda *_: self.copiar())
        caja.addWidget(self.lista, 1)

        self.pie = tenue()
        caja.addWidget(self.pie)
        self.llenar("")

    def llenar(self, texto: str) -> None:
        encontradas = self.boveda.buscar(texto)
        self.lista.clear()
        for e in encontradas[:MAXIMO]:
            fila = QTreeWidgetItem([("★ " if e.favorito else "") + e.sitio, e.usuario])
            fila.setData(0, Qt.UserRole, e.id)
            self.lista.addTopLevelItem(fila)
        if encontradas:
            self.lista.setCurrentItem(self.lista.topLevelItem(0))
            self.pie.setText(L("Enter: contraseña  ·  Mayús+Enter: usuario  ·  Esc: cerrar",
                               "Enter: password  ·  Shift+Enter: username  ·  Esc: close"))
        else:
            self.pie.setText(L("Ninguna cuenta coincide.", "No account matches."))

    def copiar(self, usuario: bool = False) -> None:
        fila = self.lista.currentItem()
        entrada = self.boveda.obtener(fila.data(0, Qt.UserRole)) if fila else None
        if entrada is None:
            return
        valor = entrada.usuario if usuario else entrada.contrasena
        rotulo = L("Usuario", "Username") if usuario else L("Contraseña", "Password")
        if not valor:
            self.pie.setText(f"{rotulo}: " + L("no hay nada que copiar.", "nothing to copy."))
            return
        self.al_copiar(valor, rotulo)
        self.accept()

    def eventFilter(self, _objeto, evento) -> bool:
        if evento.type() == QEvent.KeyPress:
            if evento.key() in FLECHAS:
                self.lista.keyPressEvent(evento)
                return True
            if evento.key() in (Qt.Key_Return, Qt.Key_Enter):
                self.copiar(usuario=bool(evento.modifiers() & Qt.ShiftModifier))
                return True
        return False

    def changeEvent(self, evento) -> None:
        super().changeEvent(evento)
        if evento.type() == QEvent.ActivationChange:
            if self.isActiveWindow():
                self._tuvo_foco = True
            elif self._tuvo_foco and self.isVisible():
                self.reject()   # like any launcher, it goes away with a click elsewhere
