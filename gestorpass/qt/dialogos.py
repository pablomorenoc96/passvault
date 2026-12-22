"""Secondary windows. Each leaves what the user chose in ``self.datos``."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QSlider, QSpinBox,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import categorias, fortaleza, generador, i18n, totp
from ..auditoria import analizar
from .comun import (AVISO, EXITO, PELIGRO, BarraFortaleza, CampoContrasena, L, abierto,
                    boton_icono, colorear, mono, preguntar, seccion, tenue, titulo)


class Dialogo(QDialog):
    def __init__(self, padre, nombre: str, ancho: int = 480, alto: int = 0):
        super().__init__(padre)
        self.datos = None
        self.setWindowTitle(nombre)
        self.resize(ancho, alto or self.sizeHint().height())
        self.setMinimumWidth(min(ancho, 440))
        self.caja = QVBoxLayout(self)
        self.caja.setContentsMargins(20, 18, 20, 18)

    def botonera(self, *botones) -> QHBoxLayout:
        """``(text, action)`` pairs, right aligned; none fires on a stray Enter."""
        fila = QHBoxLayout()
        fila.addStretch()
        for texto, accion in botones:
            boton = QPushButton(texto)
            boton.setAutoDefault(False)
            boton.clicked.connect(lambda _=False, f=accion: f())
            fila.addWidget(boton)
        self.caja.addLayout(fila)
        return fila

    def pedir(self):
        """Shows the window and returns ``datos``, or None if it was cancelled."""
        return self.datos if abierto(self) == QDialog.Accepted else None

    def listo(self, datos) -> None:
        self.datos = datos
        self.accept()


def tabla(columnas: list[str], anchos: list[int]) -> QTreeWidget:
    arbol = QTreeWidget()
    arbol.setHeaderLabels(columnas)
    arbol.setRootIsDecorated(False)
    arbol.setAlternatingRowColors(True)
    arbol.header().setSectionResizeMode(QHeaderView.Interactive)
    for i, ancho in enumerate(anchos):
        arbol.setColumnWidth(i, ancho)
    return arbol


# ------------------------------------------------------------------------ entry
class DialogoEntrada(Dialogo):
    def __init__(self, padre, prefs: dict, lista_categorias: list[str], entrada=None,
                 al_copiar=None):
        nombre = i18n.t("entry_edit_title" if entrada else "entry_new_title")
        super().__init__(padre, nombre, 520, 640)
        self.prefs = prefs
        self.al_copiar = al_copiar
        caja = self.caja
        caja.addWidget(titulo(nombre))

        def campo(rotulo, widget, estira=0):
            caja.addWidget(seccion(rotulo))
            caja.addWidget(widget, estira)
            return widget

        def valor(atributo):
            return getattr(entrada, atributo) if entrada else ""

        self.sitio = campo(i18n.t("entry_site_label"), QLineEdit(valor("sitio")))
        self.usuario = campo(i18n.t("entry_user_label"), QLineEdit(valor("usuario")))
        self.campo_pass = campo(i18n.t("entry_pass_label"), CampoContrasena(
            valor("contrasena"), al_generar=self._generar, al_copiar=al_copiar))
        self.barra = BarraFortaleza()
        caja.addWidget(self.barra)
        self.lbl_fuerza = tenue(ajustar=True)
        caja.addWidget(self.lbl_fuerza)
        self.url = campo(i18n.t("entry_url_label"), QLineEdit(valor("url")))
        self.totp_previo = valor("totp")
        self.campo_totp = campo(i18n.t("entry_totp_label"), CampoContrasena(self.totp_previo))
        self.campo_totp.entrada.setPlaceholderText(
            L("Opcional: pega la clave o el enlace otpauth:// del sitio",
              "Optional: paste the key or the otpauth:// link from the site"))
        self.campo_totp.setToolTip(L(
            "Quien abra tu bóveda tendrá la contraseña y también este código. Para tu correo\n"
            "principal y tu banco es más seguro dejarlo en el teléfono.",
            "Whoever opens your vault gets the password and this code too. For your main email\n"
            "and your bank it is safer to keep it on the phone."))
        self.lbl_totp = tenue(ajustar=True)
        caja.addWidget(self.lbl_totp)
        self.categoria = QComboBox()
        self.categoria.setEditable(True)
        self.categoria.addItems(lista_categorias)
        self.categoria.setCurrentText(valor("categoria"))
        campo(i18n.t("entry_cat_label"), self.categoria)
        self.notas = QPlainTextEdit()
        self.notas.setPlainText(valor("notas"))
        self.notas.setTabChangesFocus(True)
        campo(i18n.t("entry_notes_label"), self.notas, 1)
        self.favorito = QCheckBox(i18n.t("entry_fav_label"))
        self.favorito.setChecked(bool(entrada and entrada.favorito))
        caja.addWidget(self.favorito)

        if entrada:
            pie = L("Creada: ", "Created: ") + entrada.creado[:16].replace("T", " ")
            if entrada.modificado != entrada.creado:
                pie += "   ·   Mod: " + entrada.modificado[:16].replace("T", " ")
            if entrada.historial:
                pie += f"   ·   ({len(entrada.historial)})"
            caja.addWidget(tenue(pie))

        self.lbl_error = tenue()
        colorear(self.lbl_error, PELIGRO)
        caja.addWidget(self.lbl_error)
        self.botonera((i18n.t("cancel"), self.reject), (i18n.t("save"), self.guardar))
        for tecla in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(tecla), self).activated.connect(self.guardar)

        self.campo_pass.entrada.textChanged.connect(lambda _t: self._medir())
        self._medir()
        self.campo_totp.entrada.textChanged.connect(lambda _t: self._ver_codigo())
        self.reloj_totp = QTimer(self, interval=1000, timeout=self._ver_codigo)
        self.reloj_totp.start()
        self._ver_codigo()
        self.sitio.setFocus()

    def _ver_codigo(self) -> None:
        """The current code, to compare it with the phone before saving."""
        texto = self.campo_totp.entrada.text().strip()
        self.lbl_totp.setVisible(bool(texto))
        if not texto:
            return
        try:
            clave = totp.leer(texto)
        except totp.ErrorTotp as exc:
            self.lbl_totp.setText(str(exc))
            colorear(self.lbl_totp, PELIGRO)
            return
        self.lbl_totp.setText(L("Código ahora: ", "Code now: ") + totp.agrupado(clave.codigo())
                              + f"  ·  {clave.restan()} s")
        colorear(self.lbl_totp, "")

    def _medir(self) -> None:
        contrasena = self.campo_pass.entrada.text()
        if not contrasena:
            self.barra.actualizar(-1)
            self.lbl_fuerza.setText(L("Sin contraseña", "No password"))
            colorear(self.lbl_fuerza, "")
            return
        info = fortaleza.evaluar(contrasena)
        self.barra.actualizar(info["puntaje"], info["color"])
        self.lbl_fuerza.setText(f"{info['etiqueta']} · {info['entropia']:.0f} bits · "
                                + L("se descifraría en ", "would be cracked in ")
                                + fortaleza.formatear_tiempo(info["segundos"]))
        colorear(self.lbl_fuerza, info["color"])

    def _generar(self) -> None:
        nueva = DialogoGenerador(self, self.prefs, self.al_copiar, elegir=True).pedir()
        if nueva:
            self.campo_pass.entrada.setText(nueva)
            self.campo_pass.mostrar(True)

    def guardar(self) -> None:
        sitio = self.sitio.text().strip()
        if not sitio:
            self.lbl_error.setText(L("El sitio es obligatorio.", "The site is required."))
            self.sitio.setFocus()
            return
        clave_totp = self.campo_totp.entrada.text().strip()
        if clave_totp != self.totp_previo:
            try:
                if clave_totp:
                    totp.leer(clave_totp)
            except totp.ErrorTotp as exc:
                self.lbl_error.setText(str(exc))
                self.campo_totp.entrada.setFocus()
                return
            if self.totp_previo and not preguntar(self, L(
                    "Vas a cambiar o quitar la clave de los códigos de esta cuenta.\n\n"
                    "Si el sitio sigue usando la anterior, podrías quedarte sin entrar. ¿Continuar?",
                    "You are about to change or remove the code key of this account.\n\n"
                    "If the site still uses the old one, you could be locked out. Continue?"),
                    icono=QMessageBox.Warning):
                return
        self.listo({"sitio": sitio,
                    "usuario": self.usuario.text().strip(),
                    "contrasena": self.campo_pass.entrada.text(),
                    "url": self.url.text().strip(),
                    "categoria": self.categoria.currentText().strip(),
                    "notas": self.notas.toPlainText().strip(),
                    "favorito": self.favorito.isChecked(),
                    "totp": clave_totp})


# -------------------------------------------------------------------- generator
class DialogoGenerador(Dialogo):
    def __init__(self, padre, prefs: dict, al_copiar=None, elegir: bool = False):
        super().__init__(padre, i18n.t("gen_title"), 540)
        self.prefs = prefs
        self.al_copiar = al_copiar
        self.elegir = elegir
        caja = self.caja
        caja.addWidget(titulo(i18n.t("gen_title")))
        caja.addWidget(tenue(i18n.t("gen_subtitle"), ajustar=True))

        fila = QHBoxLayout()
        self.resultado = QLineEdit()
        self.resultado.setReadOnly(True)
        self.resultado.setAlignment(Qt.AlignCenter)
        fuente = mono(14)
        fuente.setBold(True)
        self.resultado.setFont(fuente)
        fila.addWidget(self.resultado, 1)
        fila.addWidget(boton_icono("↻", L("Generar otra (Ctrl+R)", "Generate another (Ctrl+R)"),
                                   self.regenerar))
        fila.addWidget(boton_icono("📋", L("Copiar al portapapeles", "Copy to clipboard"), self.copiar))
        caja.addLayout(fila)
        self.barra = BarraFortaleza()
        caja.addWidget(self.barra)
        self.lbl_nivel = tenue()
        self.lbl_tiempo = tenue(ajustar=True)
        caja.addWidget(self.lbl_nivel)
        caja.addWidget(self.lbl_tiempo)

        modos = QHBoxLayout()
        self.modo_aleatorio = QRadioButton(i18n.t("gen_tab_random"))
        self.modo_palabra = QRadioButton(i18n.t("gen_tab_word"))
        grupo = QButtonGroup(self)
        for boton in (self.modo_aleatorio, self.modo_palabra):
            grupo.addButton(boton)
            modos.addWidget(boton)
        modos.addStretch()
        caja.addLayout(modos)

        def casilla(clave, pref, defecto):
            marca = QCheckBox(i18n.t(clave))
            marca.setChecked(bool(prefs.get(pref, defecto)))
            marca.toggled.connect(lambda _v: self.regenerar())
            return marca

        self.panel_aleatorio = QWidget()
        opciones = QVBoxLayout(self.panel_aleatorio)
        opciones.setContentsMargins(0, 0, 0, 0)
        cabecera = QHBoxLayout()
        cabecera.addWidget(seccion(L("Longitud", "Length")))
        cabecera.addStretch()
        self.lbl_longitud = tenue()
        self.lbl_longitud.setFont(mono(12))
        cabecera.addWidget(self.lbl_longitud)
        opciones.addLayout(cabecera)
        self.longitud = QSlider(Qt.Horizontal)
        self.longitud.setRange(generador.LONGITUD_MINIMA, generador.LONGITUD_MAXIMA)
        self.longitud.setValue(int(prefs.get("gen_longitud", 20)))
        self.longitud.valueChanged.connect(lambda _v: self.regenerar())
        opciones.addWidget(self.longitud)
        opciones.addWidget(seccion(L("Incluir", "Include")))
        rejilla = QGridLayout()
        self.may = casilla("gen_uppercase", "gen_mayusculas", True)
        self.num = casilla("gen_numbers", "gen_numeros", True)
        self.min = casilla("gen_lowercase", "gen_minusculas", True)
        self.sim = casilla("gen_symbols", "gen_simbolos", True)
        for i, marca in enumerate((self.may, self.num, self.min, self.sim)):
            rejilla.addWidget(marca, i // 2, i % 2)
        opciones.addLayout(rejilla)
        self.amb = casilla("gen_no_ambiguous", "gen_sin_ambiguos", False)
        opciones.addWidget(self.amb)
        caja.addWidget(self.panel_aleatorio)

        self.panel_palabra = QWidget()
        opciones = QVBoxLayout(self.panel_palabra)
        opciones.setContentsMargins(0, 0, 0, 0)
        opciones.addWidget(seccion(i18n.t("gen_base_word_label")))
        self.palabra = QLineEdit(prefs.get("gen_palabra", "PassVault"))
        self.palabra.textChanged.connect(lambda _t: self.regenerar())
        opciones.addWidget(self.palabra)
        self.leet = casilla("gen_opt_leet", "gen_leet", True)
        self.case = casilla("gen_opt_case", "gen_case", True)
        self.sufijo = casilla("gen_opt_suffix", "gen_sufijo", True)
        for marca in (self.leet, self.case, self.sufijo):
            opciones.addWidget(marca)
        caja.addWidget(self.panel_palabra)

        self.lbl_error = tenue(ajustar=True)
        colorear(self.lbl_error, PELIGRO)
        caja.addWidget(self.lbl_error)
        caja.addStretch()
        if elegir:
            self.botonera((i18n.t("cancel"), self.reject), (i18n.t("gen_use_btn"), self.usar))
        else:
            self.botonera((i18n.t("close"), self.reject), (i18n.t("copy"), self.copiar))
        QShortcut(QKeySequence("Ctrl+R"), self).activated.connect(self.regenerar)
        for tecla in ("Return", "Enter"):
            QShortcut(QKeySequence(tecla), self).activated.connect(
                self.usar if elegir else self.copiar)

        (self.modo_palabra if prefs.get("gen_modo") == "palabra" else self.modo_aleatorio).setChecked(True)
        self.modo_palabra.toggled.connect(lambda _v: self.regenerar())
        self.regenerar()
        self.adjustSize()
        self.resize(540, self.sizeHint().height())

    def regenerar(self) -> None:
        de_palabra = self.modo_palabra.isChecked()
        self.panel_palabra.setVisible(de_palabra)
        self.panel_aleatorio.setVisible(not de_palabra)
        self.lbl_longitud.setText(str(self.longitud.value()))
        try:
            if de_palabra:
                palabra = self.palabra.text().strip()
                if not palabra:
                    return self._vacio(i18n.t("gen_base_word_placeholder"))
                nueva = generador.generar_desde_palabra(
                    palabra=palabra, leet=self.leet.isChecked(),
                    capitalizar=self.case.isChecked(), con_sufijo=self.sufijo.isChecked())
                bits, detalle = fortaleza.evaluar(nueva)["entropia"], ""
            else:
                marcas = (self.may.isChecked(), self.min.isChecked(), self.num.isChecked(),
                          self.sim.isChecked())
                nueva = generador.generar(
                    longitud=self.longitud.value(), mayusculas=marcas[0], minusculas=marcas[1],
                    numeros=marcas[2], simbolos=marcas[3], sin_ambiguos=self.amb.isChecked())
                alfabeto = generador.tamano_alfabeto(*marcas, self.amb.isChecked())
                bits = generador.entropia_generada(len(nueva), alfabeto)
                detalle = f"  ({alfabeto} " + L("caracteres posibles)", "possible characters)")
        except generador.ErrorGenerador as exc:
            return self._vacio(str(exc))

        self.lbl_error.setText("")
        self.resultado.setText(nueva)
        etiqueta, color, puntaje = fortaleza.nivel_por_entropia(bits)
        self.barra.actualizar(puntaje, color)
        self.lbl_nivel.setText(f"{etiqueta}   ·   {bits:.0f} " + L("bits de entropía", "bits of entropy"))
        colorear(self.lbl_nivel, color)
        self.lbl_tiempo.setText(L("Tiempo estimado para descifrarla: ", "Estimated time to crack it: ")
                                + fortaleza.formatear_tiempo(fortaleza._segundos_para_romper(bits))
                                + detalle)
        self._guardar_prefs()

    def _vacio(self, error: str) -> None:
        self.lbl_error.setText(error)
        self.resultado.clear()
        self.barra.actualizar(-1)
        self.lbl_nivel.setText("")
        self.lbl_tiempo.setText("")

    def _guardar_prefs(self) -> None:
        self.prefs.update({
            "gen_modo": "palabra" if self.modo_palabra.isChecked() else "aleatorio",
            "gen_palabra": self.palabra.text(), "gen_leet": self.leet.isChecked(),
            "gen_case": self.case.isChecked(), "gen_sufijo": self.sufijo.isChecked(),
            "gen_longitud": self.longitud.value(), "gen_mayusculas": self.may.isChecked(),
            "gen_minusculas": self.min.isChecked(), "gen_numeros": self.num.isChecked(),
            "gen_simbolos": self.sim.isChecked(), "gen_sin_ambiguos": self.amb.isChecked()})

    def copiar(self) -> None:
        if self.al_copiar and self.resultado.text():
            self.al_copiar(self.resultado.text())

    def usar(self) -> None:
        if self.resultado.text():
            self.listo(self.resultado.text())


# ------------------------------------------------------------------ bulk import
class DialogoImportarTexto(Dialogo):
    def __init__(self, padre):
        nombre = L("Carga masiva", "Bulk import")
        super().__init__(padre, nombre, 560, 480)
        self.caja.addWidget(titulo(nombre))
        self.caja.addWidget(tenue(L(
            "Pega una línea por cuenta con el formato:\nSitio , Usuario , Contraseña , URL , Categoría\n"
            "Los últimos dos campos son opcionales.",
            "Paste one line per account:\nSite , Username , Password , URL , Category\n"
            "The last two fields are optional.")))
        self.texto = QPlainTextEdit()
        self.texto.setFont(mono())
        self.texto.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.texto.setPlaceholderText(L("ejemplo.com, juan@correo.com, MiClaveSegura123!",
                                        "example.com, john@mail.com, MySafePassword123!"))
        self.caja.addWidget(self.texto, 1)
        opciones = QHBoxLayout()
        opciones.addWidget(tenue(L("Separador:", "Separator:")))
        self.separador = QComboBox()
        self.separador.addItems([",", ";", "|", "TAB"])
        opciones.addWidget(self.separador)
        self.omitir = QCheckBox(L("Omitir duplicados exactos", "Skip exact duplicates"))
        self.omitir.setChecked(True)
        opciones.addWidget(self.omitir)
        opciones.addStretch()
        self.caja.addLayout(opciones)
        self.botonera((i18n.t("cancel"), self.reject), (L("Importar", "Import"), self.importar))

    def importar(self) -> None:
        separador = self.separador.currentText()
        self.listo({"texto": self.texto.toPlainText(),
                    "separador": "\t" if separador == "TAB" else separador,
                    "omitir": self.omitir.isChecked()})


# ------------------------------------------------------------------------ audit
class DialogoAuditoria(Dialogo):
    def __init__(self, padre, boveda, al_editar=None):
        super().__init__(padre, i18n.t("audit_title"), 860, 620)
        self.boveda = boveda
        self.al_editar = al_editar
        self.caja.addWidget(titulo(i18n.t("audit_title")))
        self.lbl_resumen = tenue(ajustar=True)
        self.caja.addWidget(self.lbl_resumen)
        self.tarjetas = QHBoxLayout()
        self.caja.addLayout(self.tarjetas)
        self.tabla = tabla([i18n.t(f"audit_col_{c}") for c in ("issue", "site", "user", "detail")],
                           [160, 140, 180, 280])
        self.tabla.itemDoubleClicked.connect(lambda item, _c: self.abrir(item))
        self.caja.addWidget(self.tabla, 1)
        self.caja.addWidget(tenue(i18n.t("audit_hint_edit")))
        self.botonera((i18n.t("close"), self.reject))
        self.cifras: dict[str, str] = {}
        self.analizar()

    def analizar(self) -> None:
        r = analizar(self.boveda)
        while (hueco := self.tarjetas.takeAt(0)) is not None:
            hueco.widget().deleteLater()
        for clave, valor, color in (
                ("total", str(r["total"]), ""),
                ("weak", str(r["debiles"]), PELIGRO if r["debiles"] else EXITO),
                ("reused", str(r["repetidas"]), PELIGRO if r["repetidas"] else EXITO),
                ("empty", str(r["vacias"]), AVISO if r["vacias"] else EXITO),
                ("health", f"{r['salud']:.0f}%", EXITO if r["salud"] >= 80 else AVISO)):
            tarjeta = QFrame()
            tarjeta.setFrameShape(QFrame.StyledPanel)
            dentro = QVBoxLayout(tarjeta)
            cifra = titulo(valor)
            colorear(cifra, color)
            dentro.addWidget(cifra)
            dentro.addWidget(tenue(i18n.t(f"audit_card_{clave}")))
            self.tarjetas.addWidget(tarjeta)

        self.tabla.clear()
        for problema, entrada, detalle, nivel in r["filas"]:
            item = QTreeWidgetItem([problema, entrada.sitio, entrada.usuario, detalle])
            item.setData(0, Qt.UserRole, entrada.id)
            item.setToolTip(3, detalle)
            item.setForeground(0, QColor(PELIGRO if nivel == "critico" else AVISO))
            self.tabla.addTopLevelItem(item)

        if r["filas"]:
            self.lbl_resumen.setText(L(
                f"{len(r['filas'])} avisos en {r['total']} cuentas. Las contraseñas repetidas son el "
                "riesgo más grave: si filtran una, entran a todas.",
                f"{len(r['filas'])} warnings across {r['total']} accounts. Reused passwords are the "
                "worst risk: if one leaks, they all open."))
        else:
            self.lbl_resumen.setText(L("Sin problemas detectados. Todas tus contraseñas son fuertes y únicas.",
                                       "No problems found. All your passwords are strong and unique."))
        colorear(self.lbl_resumen, "" if r["filas"] else EXITO)

    def abrir(self, item) -> None:
        if self.al_editar:
            self.al_editar(item.data(0, Qt.UserRole))
            self.analizar()


# ------------------------------------------------------------- master password
class DialogoCambiarMaestra(Dialogo):
    def __init__(self, padre, verificador):
        nombre = L("Cambiar contraseña maestra", "Change master password")
        super().__init__(padre, nombre, 460)
        self.verificador = verificador
        self.caja.addWidget(titulo(nombre))
        self.caja.addWidget(tenue(L("La bóveda se volverá a cifrar con la nueva llave.",
                                    "The vault will be encrypted again with the new key.")))
        campos = []
        for rotulo in (L("Contraseña actual", "Current password"), L("Nueva contraseña", "New password"),
                       L("Repite la nueva", "Repeat the new one")):
            self.caja.addWidget(tenue(rotulo))
            campo = QLineEdit()
            campo.setEchoMode(QLineEdit.Password)
            campo.setFont(mono(11))
            self.caja.addWidget(campo)
            campos.append(campo)
            if len(campos) == 2:
                self.barra = BarraFortaleza()
                self.lbl_fuerza = tenue()
                self.caja.addWidget(self.barra)
                self.caja.addWidget(self.lbl_fuerza)
        self.actual, self.nueva, self.confirmar = campos
        self.nueva.textChanged.connect(self._medir)
        self.lbl_error = tenue(ajustar=True)
        colorear(self.lbl_error, PELIGRO)
        self.caja.addWidget(self.lbl_error)
        self.botonera((i18n.t("cancel"), self.reject), (L("Cambiar", "Change"), self.cambiar))
        self.adjustSize()

    def _medir(self, valor: str) -> None:
        if not valor:
            self.barra.actualizar(-1)
            self.lbl_fuerza.setText("")
            return
        info = fortaleza.evaluar(valor)
        self.barra.actualizar(info["puntaje"], info["color"])
        self.lbl_fuerza.setText(info["etiqueta"])
        colorear(self.lbl_fuerza, info["color"])

    def cambiar(self) -> None:
        if not self.verificador(self.actual.text()):
            error = L("La contraseña actual no es correcta.", "The current password is wrong.")
        elif len(self.nueva.text()) < 8:
            error = L("La nueva debe tener al menos 8 caracteres.",
                      "The new one needs at least 8 characters.")
        elif self.nueva.text() != self.confirmar.text():
            error = L("Las contraseñas nuevas no coinciden.", "The new passwords do not match.")
        else:
            self.listo(self.nueva.text())
            return
        self.lbl_error.setText(error)


# --------------------------------------------------------------------- settings
class DialogoAjustes(Dialogo):
    def __init__(self, padre, prefs: dict, ruta_vault: str, arranque: bool = False):
        super().__init__(padre, i18n.t("settings_title"), 500)
        caja = self.caja
        caja.addWidget(titulo(i18n.t("settings_title")))

        caja.addWidget(seccion(i18n.t("settings_lang_label")))
        self.idioma = QComboBox()
        for codigo, nombre in (("auto", L("Automático (el del equipo)", "Automatic (this computer's)")), ("en", "English"), ("es", "Español")):
            self.idioma.addItem(nombre, codigo)
        self.idioma.setCurrentIndex(max(0, self.idioma.findData(prefs.get("idioma", "auto"))))
        caja.addWidget(self.idioma)

        caja.addWidget(seccion(i18n.t("settings_theme_label")))
        fila = QHBoxLayout()
        self.temas = {}
        for codigo, nombre in (("sistema", L("Como el sistema", "Follow system")),
                               ("oscuro", i18n.t("settings_theme_dark")),
                               ("claro", i18n.t("settings_theme_light"))):
            self.temas[codigo] = QRadioButton(nombre)
            fila.addWidget(self.temas[codigo])
        fila.addStretch()
        self.temas.get(prefs.get("aspecto"), self.temas["sistema"]).setChecked(True)
        caja.addLayout(fila)

        def numero(rotulo, clave, defecto, maximo, unidad):
            caja.addWidget(seccion(i18n.t(rotulo)))
            caja_numero = QSpinBox()
            caja_numero.setRange(0, maximo)
            caja_numero.setValue(int(prefs.get(clave, defecto)))
            caja_numero.setSuffix(" " + unidad)
            caja_numero.setSpecialValueText(L("apagado", "off"))
            caja.addWidget(caja_numero)
            return caja_numero

        self.bloqueo = numero("settings_autolock_label", "minutos_autobloqueo", 5, 120, "min")
        self.portapapeles = numero("settings_clipboard_label", "segundos_portapapeles", 30, 300, "s")

        caja.addWidget(seccion(L("Bandeja del sistema", "System tray")))
        self.bandeja = QCheckBox(L("Al cerrar la ventana, seguir en la bandeja",
                                   "Closing the window keeps it in the tray"))
        self.bandeja.setChecked(bool(prefs.get("cerrar_a_bandeja", True)))
        self.arranque = QCheckBox(L("Abrir en la bandeja al iniciar sesión (bloqueado)",
                                    "Open in the tray when the session starts (locked)"))
        self.arranque.setChecked(arranque)
        caja.addWidget(self.bandeja)
        caja.addWidget(self.arranque)

        caja.addWidget(seccion(L("Archivo de la bóveda", "Vault file")))
        ruta = tenue(ruta_vault, ajustar=True)
        ruta.setTextInteractionFlags(Qt.TextSelectableByMouse)
        caja.addWidget(ruta)
        self.botonera((i18n.t("cancel"), self.reject), (i18n.t("save"), self.guardar))
        self.adjustSize()

    def guardar(self) -> None:
        self.listo({"idioma": self.idioma.currentData(),
                    "aspecto": next(c for c, b in self.temas.items() if b.isChecked()),
                    "minutos_autobloqueo": self.bloqueo.value(),
                    "segundos_portapapeles": self.portapapeles.value(),
                    "cerrar_a_bandeja": self.bandeja.isChecked(),
                    "arranque": self.arranque.isChecked()})


# --------------------------------------------------------------------- organize
class DialogoOrganizar(Dialogo):
    """Suggests a category per account. Nothing is saved until Save.

    ``datos`` is ``{id: category}`` with what changed.
    """

    def __init__(self, padre, boveda):
        super().__init__(padre, i18n.t("org_title"), 800, 620)
        self.boveda = boveda
        idioma = i18n.get_idioma()
        self.propuestas = {e.id: e.categoria or categorias.sugerir(e, idioma) for e in boveda.entradas}
        self.caja.addWidget(titulo(i18n.t("org_title")))
        self.caja.addWidget(tenue(i18n.t("org_hint"), ajustar=True))
        self.lbl_resumen = tenue()
        self.caja.addWidget(self.lbl_resumen)
        self.solo_vacias = QCheckBox(i18n.t("org_only_empty"))
        self.solo_vacias.toggled.connect(lambda _v: self.llenar())
        self.caja.addWidget(self.solo_vacias)
        self.tabla = tabla([i18n.t("audit_col_site"), i18n.t("audit_col_user"), i18n.t("col_cat")],
                           [240, 260, 200])
        self.tabla.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.caja.addWidget(self.tabla, 1)
        fila = QHBoxLayout()
        self.categoria = QComboBox()
        self.categoria.setEditable(True)
        self.categoria.addItems(sorted({*categorias.nombres(idioma), *boveda.categorias()}, key=str.lower))
        self.categoria.setCurrentText("")
        self.categoria.setMinimumWidth(240)
        fila.addWidget(self.categoria)
        asignar = QPushButton(i18n.t("org_assign"))
        asignar.setAutoDefault(False)
        asignar.clicked.connect(lambda _=False: self.asignar())
        fila.addWidget(asignar)
        fila.addStretch()
        self.caja.addLayout(fila)
        self.botonera((i18n.t("cancel"), self.reject), (i18n.t("save"), self.guardar))
        self.llenar()

    def llenar(self) -> None:
        elegidas = {f.data(0, Qt.UserRole) for f in self.tabla.selectedItems()}
        self.tabla.clear()
        visibles = [e for e in self.boveda.entradas
                    if not (self.solo_vacias.isChecked() and self.propuestas[e.id])]
        # The ones without a category first; the rest grouped by category.
        visibles.sort(key=lambda e: (self.propuestas[e.id].lower(), e.sitio.lower()))
        for entrada in visibles:
            item = QTreeWidgetItem([entrada.sitio, entrada.usuario, self.propuestas[entrada.id] or "—"])
            item.setData(0, Qt.UserRole, entrada.id)
            self.tabla.addTopLevelItem(item)
            item.setSelected(entrada.id in elegidas)
        sin = sum(1 for valor in self.propuestas.values() if not valor)
        self.lbl_resumen.setText(i18n.t("org_summary", total=len(self.propuestas), sin=sin))

    def asignar(self) -> None:
        categoria = self.categoria.currentText().strip()
        if not categoria:
            return
        for item in self.tabla.selectedItems():
            self.propuestas[item.data(0, Qt.UserRole)] = categoria
        self.tabla.clearSelection()
        self.llenar()

    def guardar(self) -> None:
        self.listo({e.id: self.propuestas[e.id] for e in self.boveda.entradas
                    if self.propuestas[e.id] != e.categoria})
