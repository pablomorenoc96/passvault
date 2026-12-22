"""Create the vault, open it, or unlock it again."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QLineEdit, QPushButton, QVBoxLayout)

from .. import fortaleza, i18n
from .comun import (AVISO, PELIGRO, BarraFortaleza, L, abierto, colorear, mono, tenue, titulo)

LONGITUD_MINIMA_MAESTRA = 8


class Acceso(QDialog):
    """``modo`` is ``crear``, ``abrir`` or ``desbloquear``.

    ``verificador(password)`` returns True, False or an error message.
    """

    def __init__(self, modo: str, ruta_vault=None, verificador=None, padre=None):
        super().__init__(padre)
        self.modo = modo
        self.verificador = verificador
        self.contrasena: str | None = None
        self._intentos = 0
        self.setWindowTitle(i18n.t("app_title"))
        self.setMinimumWidth(440)

        caja = QVBoxLayout(self)
        caja.setContentsMargins(32, 24, 32, 24)
        candado = tenue("🔐")
        candado.setStyleSheet("font-size: 34pt")
        candado.setAlignment(Qt.AlignCenter)
        caja.addWidget(candado)

        clave = "create" if modo == "crear" else "open"
        for widget in (titulo(i18n.t(f"access_{clave}_title")),
                       tenue(i18n.t(f"access_{clave}_desc"), ajustar=True)):
            widget.setAlignment(Qt.AlignCenter)
            caja.addWidget(widget)
        caja.addSpacing(12)

        caja.addWidget(tenue(i18n.t("access_master_label")))
        self.entrada = self._campo()
        caja.addWidget(self.entrada)

        self.entrada2 = None
        if modo == "crear":
            self.barra = BarraFortaleza()
            self.lbl_fuerza = tenue(i18n.t("access_err_short"), ajustar=True)
            caja.addWidget(self.barra)
            caja.addWidget(self.lbl_fuerza)
            caja.addWidget(tenue(i18n.t("access_confirm_label")))
            self.entrada2 = self._campo()
            caja.addWidget(self.entrada2)
            self.entrada.textChanged.connect(self._medir)

        ver = QCheckBox(L("Mostrar contraseña", "Show password"))
        ver.toggled.connect(self._ver)
        caja.addWidget(ver)

        self.lbl_error = tenue("", ajustar=True)
        colorear(self.lbl_error, PELIGRO)
        caja.addWidget(self.lbl_error)

        self.boton = QPushButton(i18n.t("access_btn_create" if modo == "crear" else "access_btn_unlock"))
        self.boton.setDefault(True)   # Enter in any field lands here, once
        self.boton.clicked.connect(self._aceptar)
        caja.addWidget(self.boton)

        if modo == "crear":
            aviso = tenue("⚠  " + L("Si la olvidas no hay forma de recuperar tus datos: no se guarda "
                                    "en ningún servidor ni en el programa.",
                                    "If you forget it there is no way to recover your data: it is not "
                                    "stored on any server or in the program."), ajustar=True)
            colorear(aviso, AVISO)
            caja.addWidget(aviso)
        elif ruta_vault:
            caja.addWidget(tenue(L("Bóveda: ", "Vault: ") + str(ruta_vault), ajustar=True))
        self.entrada.setFocus()

    def _campo(self) -> QLineEdit:
        campo = QLineEdit()
        campo.setEchoMode(QLineEdit.Password)
        campo.setFont(mono(11))
        return campo

    def _ver(self, visible: bool) -> None:
        for campo in (self.entrada, self.entrada2):
            if campo:
                campo.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)

    def _medir(self, valor: str) -> None:
        if not valor:
            self.barra.actualizar(-1)
            self.lbl_fuerza.setText(i18n.t("access_err_short"))
            colorear(self.lbl_fuerza, "")
            return
        info = fortaleza.evaluar(valor)
        self.barra.actualizar(info["puntaje"], info["color"])
        detalle = info["avisos"][0] if info["avisos"] else L("Buena elección", "Good choice")
        self.lbl_fuerza.setText(f"{info['etiqueta']} · {detalle}")
        colorear(self.lbl_fuerza, info["color"])

    def _error(self, texto: str) -> None:
        self.lbl_error.setText(texto)

    def _aceptar(self) -> None:
        contrasena = self.entrada.text()
        if not contrasena:
            self._error(i18n.t("access_err_empty"))
            return

        if self.modo == "crear":
            if len(contrasena) < LONGITUD_MINIMA_MAESTRA:
                self._error(i18n.t("access_err_short"))
                return
            if contrasena != self.entrada2.text():
                self._error(i18n.t("access_err_mismatch"))
                return
            self.contrasena = contrasena
            self.accept()
            return

        self.boton.setEnabled(False)
        self.boton.setText("…")
        self.lbl_error.setText("")
        self.boton.repaint()   # deriving the key takes a moment
        self.lbl_error.repaint()
        resultado = self.verificador(contrasena) if self.verificador else True
        self.boton.setEnabled(True)
        self.boton.setText(i18n.t("access_btn_unlock"))

        if resultado is True:
            self.contrasena = contrasena
            self.accept()
            return

        self._intentos += 1
        texto = resultado if isinstance(resultado, str) else i18n.t("access_err_wrong")
        if self._intentos >= 3:
            texto += f"  (#{self._intentos})"
        self._error(texto)
        self.entrada.clear()
        self.entrada.setFocus()

    def done(self, resultado: int) -> None:
        for campo in (self.entrada, self.entrada2):
            if campo:
                campo.clear()
        super().done(resultado)

    def pedir(self) -> str | None:
        return self.contrasena if abierto(self) == QDialog.Accepted else None
