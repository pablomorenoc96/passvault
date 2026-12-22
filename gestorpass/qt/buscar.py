"""Quick search: type, press Enter, and the password is in the clipboard."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHeaderView, QLineEdit, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from .. import i18n
from .comun import L, tenue

MAXIMO = 50
MODIFICADORES = {Qt.ShiftModifier: Qt.Key_Shift, Qt.ControlModifier: Qt.Key_Control,
                 Qt.AltModifier: Qt.Key_Alt, Qt.MetaModifier: Qt.Key_Meta}
FLECHAS = {Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown}


class Busqueda(QDialog):
    """Never shows a password. ``al_copiar(text, label)`` does the copying.

    ``al_copiar_totp(entry)`` copies the current code and says whether it could.
    ``al_escribir(entry, only_password)`` types into the previous window; None if it cannot.
    """

    def __init__(self, boveda, al_copiar, al_copiar_totp, al_escribir=None):
        super().__init__(None, Qt.Dialog | Qt.FramelessWindowHint)
        self.boveda = boveda
        self.al_copiar = al_copiar
        self.al_copiar_totp = al_copiar_totp
        self.al_escribir = al_escribir
        self._por_soltar: set | None = None   # keys still held after asking to type
        self._solo_contrasena = False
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
        self.lista.currentItemChanged.connect(lambda *_: self._pintar_pie())
        self.lista.itemClicked.connect(lambda *_: self.copiar())
        caja.addWidget(self.lista, 1)

        self.pie = tenue(ajustar=True)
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
        else:
            self.pie.setText(L("Ninguna cuenta coincide.", "No account matches."))

    def _elegida(self):
        fila = self.lista.currentItem()
        return self.boveda.obtener(fila.data(0, Qt.UserRole)) if fila else None

    def _pintar_pie(self) -> None:
        entrada = self._elegida()
        if entrada:
            codigo = L("  ·  Ctrl+Enter: código", "  ·  Ctrl+Enter: code") if entrada.totp else ""
            texto = L(f"Enter: contraseña  ·  Mayús+Enter: usuario{codigo}  ·  Esc: cerrar",
                      f"Enter: password  ·  Shift+Enter: username{codigo}  ·  Esc: close")
            if self.al_escribir:
                texto += "\n" + L(
                    "Alt+Enter: escribir usuario y contraseña  ·  Alt+Mayús+Enter: solo contraseña",
                    "Alt+Enter: type username and password  ·  Alt+Shift+Enter: only password")
            self.pie.setText(texto)

    def _pedir_escribir(self, evento) -> None:
        """Waits until every key is up: a held Alt would turn the letters into shortcuts."""
        self._solo_contrasena = bool(evento.modifiers() & Qt.ShiftModifier)
        self._por_soltar = {tecla for m, tecla in MODIFICADORES.items() if evento.modifiers() & m}
        self._por_soltar.add(evento.key())

    def _soltada(self, tecla) -> None:
        # With Shift held, the Alt key is reported as Meta.
        self._por_soltar -= {Qt.Key_Alt, Qt.Key_Meta} if tecla in (Qt.Key_Alt, Qt.Key_Meta) else {tecla}
        if self._por_soltar:
            return
        self._por_soltar = None
        entrada = self._elegida()
        if entrada:
            self.accept()
            self.al_escribir(entrada, self._solo_contrasena)

    def copiar_codigo(self) -> None:
        entrada = self._elegida()
        if entrada and self.al_copiar_totp(entrada):
            self.accept()
        elif entrada:
            self.pie.setText(L("Esta cuenta no tiene un código que copiar.",
                               "This account has no code to copy."))

    def copiar(self, usuario: bool = False) -> None:
        entrada = self._elegida()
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
        if evento.type() == QEvent.KeyRelease and self._por_soltar is not None:
            if not evento.isAutoRepeat():
                self._soltada(evento.key())
            return True
        if evento.type() == QEvent.KeyPress:
            if self._por_soltar is not None:
                return True
            if evento.key() in FLECHAS:
                self.lista.keyPressEvent(evento)
                return True
            if evento.key() in (Qt.Key_Return, Qt.Key_Enter):
                if evento.modifiers() & Qt.AltModifier:
                    if self.al_escribir and self._elegida():
                        self._pedir_escribir(evento)
                elif evento.modifiers() & Qt.ControlModifier:
                    self.copiar_codigo()
                else:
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
