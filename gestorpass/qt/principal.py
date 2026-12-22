"""Main window: top bar, categories, table and detail panel."""
from __future__ import annotations

import re
import webbrowser

from PySide6.QtCore import QItemSelectionModel, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QPushButton, QScrollArea, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from .. import config, fortaleza, i18n, totp
from .comun import (PELIGRO, L, boton_icono, colorear, mono, seccion, tenue, texto_plano, titulo)

OCULTO = "••••••••••"
SIN_CATEGORIA = "Sin categoría"   # the key Boveda.filtrar expects
# Share of the table width for each column; less than 1 so no horizontal bar appears.
PROPORCIONES = (0.18, 0.29, 0.12, 0.25, 0.15)
COLUMNAS_ORDEN = ("sitio", "usuario", "contrasena", "fuerza", "categoria")


def partir(texto: str) -> str:
    """Let a label wrap long words. Only for display: never copy this text."""
    return re.sub(r"\S{25,}", lambda m: "\u200b".join(m.group()), texto)


class Fila(QTreeWidgetItem):
    def __init__(self, id_entrada: str, textos: list[str], claves: tuple):
        super().__init__(textos)
        self.id_entrada = id_entrada
        self.claves = claves

    def __lt__(self, otra) -> bool:
        columna = self.treeWidget().sortColumn()
        return self.claves[columna] < otra.claves[columna]


class Tabla(QTreeWidget):
    def seleccionar(self, fila) -> None:
        """Select exactly this row, even if Ctrl or Shift is being held down."""
        self.setCurrentItem(fila, 0, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)

    def keyPressEvent(self, evento) -> None:
        # Qt would copy the visible cell, without the "do not keep" mark.
        if evento.matches(QKeySequence.Copy):
            evento.ignore()
            return
        super().keyPressEvent(evento)

    def resizeEvent(self, evento) -> None:
        super().resizeEvent(evento)
        disponible = self.viewport().width() - 4
        for columna, proporcion in enumerate(PROPORCIONES):
            self.setColumnWidth(columna, max(70, int(disponible * proporcion)))


class Enlace(QLabel):
    pulsado = Signal()

    def mousePressEvent(self, evento) -> None:
        if evento.button() == Qt.LeftButton:
            self.pulsado.emit()


class VentanaPrincipal(QMainWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.filtro_categoria: str | None = None
        self.solo_favoritos = False
        self.mostrar_pass = False
        self.seleccion_actual: str | None = None
        self.totp_visible: totp.Totp | None = None   # the one in the detail panel
        self.reloj_totp = QTimer(self, interval=500, timeout=self._pintar_codigo)
        self.setWindowTitle(f"{config.APP_NAME} {config.APP_VERSION}")
        self._construir()
        self.refrescar()

    # ------------------------------------------------------------------ layout
    def _construir(self) -> None:
        central = QWidget()
        raiz = QVBoxLayout(central)
        raiz.addLayout(self._barra_superior())

        cuerpo = QHBoxLayout()
        raiz.addLayout(cuerpo, 1)

        self.lateral = QListWidget()
        self.lateral.setFixedWidth(185)
        self.lateral.currentItemChanged.connect(self._cambio_filtro)
        cuerpo.addWidget(self.lateral)

        self.tabla = Tabla()
        self.tabla.setHeaderLabels([i18n.t("col_site"), i18n.t("col_user"), i18n.t("col_pass"),
                                    L("Fortaleza", "Strength"), i18n.t("col_cat")])
        self.tabla.setRootIsDecorated(False)
        self.tabla.setAlternatingRowColors(True)
        self.tabla.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tabla.header().setSectionResizeMode(QHeaderView.Interactive)
        self.tabla.header().setStretchLastSection(True)
        self.tabla.header().setSortIndicator(0, Qt.AscendingOrder)
        self.tabla.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabla.customContextMenuRequested.connect(self._menu_contextual)
        self.tabla.itemSelectionChanged.connect(self._cambio_seleccion)
        self.tabla.itemDoubleClicked.connect(lambda *_: self.editar_entrada())
        cuerpo.addWidget(self.tabla, 1)

        self.panel = QScrollArea()
        self.panel.setFixedWidth(265)
        self.panel.setWidgetResizable(True)
        self.panel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        cuerpo.addWidget(self.panel)

        self.setCentralWidget(central)
        self.lbl_estado = tenue()
        self.statusBar().addPermanentWidget(self.lbl_estado)
        self._menus()
        self._atajos()

    def _barra_superior(self) -> QHBoxLayout:
        barra = QHBoxLayout()
        barra.addWidget(titulo("🔐 " + i18n.t("app_title")))
        self.busqueda = QLineEdit()
        self.busqueda.setPlaceholderText(i18n.t("search_placeholder"))
        self.busqueda.setClearButtonEnabled(True)
        self.busqueda.textChanged.connect(lambda _t: self.refrescar())
        barra.addSpacing(16)
        barra.addWidget(self.busqueda, 1)
        barra.addSpacing(12)
        for clave, accion, ayuda in (("btn_new", self.app.nueva_entrada, "Ctrl+N"),
                                     ("btn_generator", self.app.abrir_generador, "Ctrl+G"),
                                     ("btn_audit", self.app.abrir_auditoria, i18n.t("audit_title"))):
            boton = QPushButton(i18n.t(clave))
            boton.setToolTip(ayuda)
            boton.clicked.connect(lambda _=False, f=accion: f())
            barra.addWidget(boton)
        barra.addWidget(boton_icono("⚙", i18n.t("btn_settings"), self.app.abrir_ajustes))
        barra.addWidget(boton_icono("🔒", i18n.t("btn_lock") + " (Ctrl+L)", self.app.bloquear))
        return barra

    def _menus(self) -> None:
        def accion(menu, texto, funcion, tecla=None):
            nueva = QAction(texto, self)
            if tecla:
                nueva.setShortcut(QKeySequence(tecla))
            nueva.triggered.connect(lambda _=False: funcion())
            menu.addAction(nueva)

        app = self.app
        archivo = self.menuBar().addMenu(L("Archivo", "File"))
        accion(archivo, L("Nueva cuenta...", "New account..."), app.nueva_entrada, "Ctrl+N")
        archivo.addSeparator()
        accion(archivo, L("Carga masiva (pegar texto)...", "Bulk import (paste text)..."),
               app.importar_texto)
        accion(archivo, L("Importar desde Excel...", "Import from Excel..."),
               lambda: app.importar_archivo("excel"))
        accion(archivo, L("Importar desde CSV...", "Import from CSV..."),
               lambda: app.importar_archivo("csv"))
        archivo.addSeparator()
        accion(archivo, L("Exportar a Excel...", "Export to Excel..."), lambda: app.exportar("excel"))
        accion(archivo, L("Exportar a CSV...", "Export to CSV..."), lambda: app.exportar("csv"))
        accion(archivo, i18n.t("export_keepassxc"), lambda: app.exportar("keepassxc"))
        archivo.addSeparator()
        accion(archivo, i18n.t("btn_lock"), app.bloquear, "Ctrl+L")
        accion(archivo, L("Salir", "Quit"), app.salir, "Ctrl+Q")

        herramientas = self.menuBar().addMenu(L("Herramientas", "Tools"))
        accion(herramientas, L("Generador de contraseñas", "Password generator"),
               app.abrir_generador, "Ctrl+G")
        accion(herramientas, L("Análisis de seguridad", "Security review"), app.abrir_auditoria)
        accion(herramientas, i18n.t("org_menu"), app.organizar)
        herramientas.addSeparator()
        accion(herramientas, L("Cambiar contraseña maestra...", "Change master password..."),
               app.cambiar_maestra)
        accion(herramientas, L("Ajustes...", "Settings..."), app.abrir_ajustes)

        # In both languages, so that whoever cannot read the current one finds it.
        idiomas = self.menuBar().addMenu("Idioma / Language")
        grupo = QActionGroup(self)
        for codigo, nombre in (("es", "Español"), ("en", "English")):
            opcion = grupo.addAction(nombre)
            opcion.setCheckable(True)
            opcion.setChecked(i18n.get_idioma() == codigo)
            opcion.triggered.connect(lambda _=False, c=codigo: app.cambiar_idioma(c))
            idiomas.addAction(opcion)

        ayuda = self.menuBar().addMenu(L("Ayuda", "Help"))
        accion(ayuda, L("Atajos de teclado", "Keyboard shortcuts"), app.mostrar_atajos)
        accion(ayuda, L("Acerca de", "About"), app.acerca_de)

    def _atajos(self) -> None:
        for tecla, funcion in (("Ctrl+F", self.busqueda.setFocus), ("Ctrl+C", self.copiar_pass),
                               ("Ctrl+U", self.copiar_usuario), ("Ctrl+T", self.copiar_totp),
                               ("Ctrl+E", self.editar_entrada),
                               ("F5", self.refrescar)):
            atajo = QShortcut(QKeySequence(tecla), self)
            atajo.activated.connect(lambda f=funcion: f())
        for tecla, funcion in (("Delete", self.eliminar_entradas), ("Return", self.editar_entrada),
                               ("Enter", self.editar_entrada)):
            atajo = QShortcut(QKeySequence(tecla), self.tabla)
            atajo.setContext(Qt.WidgetShortcut)
            atajo.activated.connect(lambda f=funcion: f())

    # ----------------------------------------------------------------- content
    def refrescar(self) -> None:
        boveda = self.app.boveda
        self._pintar_lateral()

        tabla = self.tabla
        tabla.blockSignals(True)
        tabla.setSortingEnabled(False)
        tabla.clear()
        elegida = None
        for e in boveda.filtrar(self.busqueda.text().strip(), self.filtro_categoria,
                                self.solo_favoritos):
            info = fortaleza.evaluar(e.contrasena)
            puntos = "●" * (info["puntaje"] + 1) + "○" * (4 - info["puntaje"])
            fila = Fila(e.id,
                        [("★ " if e.favorito else "") + e.sitio, e.usuario,
                         e.contrasena if self.mostrar_pass else OCULTO,
                         f"{puntos}  {info['etiqueta']}", e.categoria],
                        (e.sitio.lower(), e.usuario.lower(), e.contrasena.lower(),
                         info["entropia"], e.categoria.lower()))
            fila.setToolTip(0, e.sitio)
            fila.setToolTip(1, e.usuario)
            tabla.addTopLevelItem(fila)
            if e.id == self.seleccion_actual:
                elegida = fila
        tabla.setSortingEnabled(True)
        if elegida:
            tabla.seleccionar(elegida)
            tabla.scrollToItem(elegida)
        else:
            self.seleccion_actual = None
        tabla.blockSignals(False)

        self._pintar_detalle()
        total = len(boveda.entradas)
        visibles = tabla.topLevelItemCount()
        if visibles != total:
            self.lbl_estado.setText(i18n.t("status_filtered", count=visibles, total=total))
        else:
            self.lbl_estado.setText(i18n.t("status_accounts", total=total,
                                           favs=sum(e.favorito for e in boveda.entradas)))

    def _pintar_lateral(self) -> None:
        boveda = self.app.boveda
        contador: dict[str, int] = {}
        for e in boveda.entradas:
            clave = e.categoria.strip() or SIN_CATEGORIA
            contador[clave] = contador.get(clave, 0) + 1
        categorias = boveda.categorias()
        # A category that no longer exists would leave an empty table with nothing selected.
        if self.filtro_categoria not in (None, *categorias, SIN_CATEGORIA) or (
                self.filtro_categoria == SIN_CATEGORIA and SIN_CATEGORIA not in contador):
            self.filtro_categoria = None

        lista = self.lateral
        lista.blockSignals(True)
        lista.clear()

        def agregar(texto, dato, activo):
            item = QListWidgetItem(texto)
            item.setData(Qt.UserRole, dato)
            lista.addItem(item)
            if activo:
                lista.setCurrentItem(item)

        def cabecera(texto):
            item = QListWidgetItem(texto.upper())
            item.setFlags(Qt.NoItemFlags)
            lista.addItem(item)

        cabecera(L("Biblioteca", "Library"))
        agregar(f"{i18n.t('filter_all')}   ({len(boveda.entradas)})", ("todas", None),
                self.filtro_categoria is None and not self.solo_favoritos)
        agregar(f"{i18n.t('filter_favorites')}   ({sum(e.favorito for e in boveda.entradas)})",
                ("favoritos", None), self.solo_favoritos)
        if categorias or SIN_CATEGORIA in contador:
            cabecera(L("Categorías", "Categories"))
        for nombre in categorias + ([SIN_CATEGORIA] if SIN_CATEGORIA in contador else []):
            visto = i18n.t("filter_uncategorized") if nombre == SIN_CATEGORIA else nombre
            agregar(f"{visto}   ({contador.get(nombre, 0)})", ("categoria", nombre),
                    self.filtro_categoria == nombre and not self.solo_favoritos)
        lista.blockSignals(False)

    def _cambio_filtro(self, item, _anterior=None) -> None:
        dato = item.data(Qt.UserRole) if item else None
        if not dato:
            return
        tipo, valor = dato
        self.filtro_categoria = valor if tipo == "categoria" else None
        self.solo_favoritos = tipo == "favoritos"
        self.refrescar()

    def _pintar_detalle(self) -> None:
        entrada = (self.app.boveda.obtener(self.seleccion_actual)
                   if self.seleccion_actual else None)
        self.reloj_totp.stop()
        self.totp_visible = None
        hoja = QWidget()
        caja = QVBoxLayout(hoja)

        if entrada is None:
            caja.addStretch()
            vacio = tenue(L("Selecciona una cuenta\npara ver sus datos",
                            "Select an account\nto see details"))
            vacio.setAlignment(Qt.AlignCenter)
            caja.addWidget(vacio)
            caja.addStretch()
            self.panel.setWidget(hoja)
            return

        cabeza = QHBoxLayout()
        nombre = titulo(partir(entrada.sitio or L("(sin nombre)", "(no name)")))
        nombre.setWordWrap(True)
        cabeza.addWidget(nombre, 1)
        cabeza.addWidget(boton_icono("★" if entrada.favorito else "☆", i18n.t("entry_fav_label"),
                                     self.alternar_favorito), 0, Qt.AlignTop)
        caja.addLayout(cabeza)
        if entrada.categoria:
            caja.addWidget(seccion(entrada.categoria))
        linea = QFrame()
        linea.setFrameShape(QFrame.HLine)
        caja.addWidget(linea)

        def campo(rotulo, valor, botones=(), fuente=None):
            caja.addSpacing(6)
            caja.addWidget(seccion(rotulo))
            fila = QHBoxLayout()
            etiqueta = texto_plano(partir(valor) if valor else "—", ajustar=True)
            if fuente:
                etiqueta.setFont(fuente)
            fila.addWidget(etiqueta, 1)
            for boton in botones:
                fila.addWidget(boton, 0, Qt.AlignTop)
            caja.addLayout(fila)

        campo(i18n.t("entry_user_label"), entrada.usuario,
              [boton_icono("📋", i18n.t("copy"), self.copiar_usuario)] if entrada.usuario else [])
        botones = [boton_icono("👁", L("Mostrar u ocultar contraseñas", "Show/Hide passwords"),
                               self.alternar_visibilidad)]
        if entrada.contrasena:
            botones.append(boton_icono("📋", i18n.t("ctx_copy_pass"), self.copiar_pass))
        campo(i18n.t("entry_pass_label"),
              (entrada.contrasena if self.mostrar_pass else OCULTO) if entrada.contrasena else "",
              botones, mono())
        if entrada.contrasena:
            info = fortaleza.evaluar(entrada.contrasena)
            fuerza = tenue(f"{info['etiqueta']} · {info['entropia']:.0f} bits")
            colorear(fuerza, info["color"])
            caja.addWidget(fuerza)

        if entrada.totp:
            caja.addSpacing(6)
            caja.addWidget(seccion(i18n.t("entry_totp_label")))
            self.lbl_codigo = texto_plano(ajustar=True)
            fila = QHBoxLayout()
            fila.addWidget(self.lbl_codigo, 1)
            try:
                self.totp_visible = totp.leer(entrada.totp)
            except totp.ErrorTotp as exc:   # imported as it came
                self.lbl_codigo.setText(str(exc))
                colorear(self.lbl_codigo, PELIGRO)
            else:
                self.lbl_codigo.setFont(mono(self.font().pointSize() + 5))
                fila.addWidget(boton_icono("📋", i18n.t("ctx_copy_totp") + " (Ctrl+T)",
                                           self.copiar_totp), 0, Qt.AlignTop)
            caja.addLayout(fila)
            if self.totp_visible:
                self.lbl_restan = tenue()
                caja.addWidget(self.lbl_restan)
                self._pintar_codigo()
                self.reloj_totp.start()

        if entrada.url:
            caja.addSpacing(6)
            caja.addWidget(seccion(i18n.t("entry_url_label")))
            enlace = Enlace(partir(entrada.url))
            enlace.setTextFormat(Qt.PlainText)
            enlace.setWordWrap(True)
            enlace.setCursor(Qt.PointingHandCursor)
            enlace.setStyleSheet("color: palette(link)")
            enlace.pulsado.connect(self.abrir_web)
            caja.addWidget(enlace)
        if entrada.notas:
            campo(i18n.t("entry_notes_label"), entrada.notas)

        caja.addStretch()
        caja.addWidget(tenue(L("Modificada: ", "Modified: ") + entrada.modificado[:10]))
        acciones = QHBoxLayout()
        editar = QPushButton(i18n.t("edit"))
        editar.clicked.connect(lambda _=False: self.editar_entrada())
        borrar = QPushButton(i18n.t("delete"))
        colorear(borrar, PELIGRO)
        borrar.clicked.connect(lambda _=False: self.eliminar_entradas())
        acciones.addWidget(editar, 1)
        acciones.addWidget(borrar)
        caja.addLayout(acciones)
        self.panel.setWidget(hoja)

    def _pintar_codigo(self) -> None:
        if self.totp_visible and (self.isVisible() or not self.lbl_codigo.text()):
            self.lbl_codigo.setText(totp.agrupado(self.totp_visible.codigo()))
            self.lbl_restan.setText(L("Cambia en ", "Changes in ")
                                    + f"{self.totp_visible.restan()} s")

    # --------------------------------------------------------------- selection
    def seleccionadas(self) -> list:
        entradas = (self.app.boveda.obtener(f.id_entrada) for f in self.tabla.selectedItems())
        return [e for e in entradas if e]

    def _una_seleccionada(self):
        elegidas = self.seleccionadas()
        if len(elegidas) != 1:
            self.app.aviso(L("Selecciona una sola cuenta.", "Select a single account."))
            return None
        return elegidas[0]

    def _cambio_seleccion(self) -> None:
        filas = self.tabla.selectedItems()
        self.seleccion_actual = filas[0].id_entrada if len(filas) == 1 else None
        self._pintar_detalle()

    def _menu_contextual(self, punto) -> None:
        fila = self.tabla.itemAt(punto)
        if not fila:
            return
        if not fila.isSelected():
            self.tabla.seleccionar(fila)
        menu = QMenu(self)
        for texto, funcion in ((i18n.t("ctx_copy_pass") + "\tCtrl+C", self.copiar_pass),
                               (i18n.t("ctx_copy_user") + "\tCtrl+U", self.copiar_usuario),
                               (i18n.t("ctx_copy_totp") + "\tCtrl+T", self.copiar_totp),
                               (i18n.t("ctx_open_url"), self.abrir_web), (None, None),
                               (i18n.t("ctx_edit") + "...\tEnter", self.editar_entrada),
                               (i18n.t("ctx_duplicate"), self.duplicar_entrada),
                               (i18n.t("entry_fav_label"), self.alternar_favorito), (None, None),
                               (i18n.t("ctx_delete") + "\tSupr", self.eliminar_entradas)):
            if texto is None:
                menu.addSeparator()
            else:
                menu.addAction(texto).triggered.connect(lambda _=False, f=funcion: f())
        menu.exec(self.tabla.viewport().mapToGlobal(punto))
        menu.deleteLater()

    # ----------------------------------------------------------------- actions
    def editar_entrada(self) -> None:
        entrada = self._una_seleccionada()
        if entrada:
            self.app.editar_entrada(entrada.id)

    def duplicar_entrada(self) -> None:
        entrada = self._una_seleccionada()
        if entrada:
            copia = self.app.boveda.duplicar(entrada.id)
            if copia:
                self.seleccion_actual = copia.id
                self.app.aviso(L("Cuenta duplicada.", "Account duplicated."))
            self.refrescar()

    def eliminar_entradas(self) -> None:
        self.app.eliminar_entradas([e.id for e in self.seleccionadas()])

    def alternar_favorito(self) -> None:
        entrada = self._una_seleccionada()
        if entrada:
            self.app.boveda.actualizar(entrada.id, favorito=not entrada.favorito)
            self.refrescar()

    def alternar_visibilidad(self) -> None:
        self.mostrar_pass = not self.mostrar_pass
        self.refrescar()
        if self.mostrar_pass:
            self.app.aviso(L("Contraseñas visibles.", "Passwords visible."))

    def copiar_pass(self) -> None:
        entrada = self._una_seleccionada()
        if entrada:
            self.app.copiar(entrada.contrasena, L("Contraseña", "Password"))

    def copiar_usuario(self) -> None:
        entrada = self._una_seleccionada()
        if entrada:
            self.app.copiar(entrada.usuario, L("Usuario", "Username"))

    def copiar_totp(self) -> None:
        entrada = self._una_seleccionada()
        if entrada:
            self.app.copiar_totp(entrada)

    def abrir_web(self) -> None:
        entrada = self._una_seleccionada()
        if not entrada:
            return
        url = entrada.url.strip() or entrada.sitio.strip()
        if not url:
            return
        if not url.startswith(("http://", "https://")):
            if "." not in url:
                self.app.aviso(L("Esta cuenta no tiene una URL válida.",
                                 "This account has no valid URL."))
                return
            url = "https://" + url
        webbrowser.open(url)

    def closeEvent(self, evento) -> None:
        evento.ignore()   # the application decides: tray or quit
        self.app.cerrar_ventana()
