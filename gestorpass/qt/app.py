"""Qt application: session, automatic lock, clipboard and global actions."""
from __future__ import annotations

import os
import sys
import time
import traceback

from PySide6.QtCore import QEvent, QMimeData, QObject, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from .. import config, i18n, totp
from ..boveda import (Boveda, BovedaCorrupta, ContrasenaIncorrecta, Entrada, ErrorBoveda,
                      buscar_excel_para_migrar, ruta_respaldo)
from . import comun, dialogos, sistema, teclado
from .acceso import Acceso
from .buscar import Busqueda
from .comun import L, elegir_archivo, mensaje, preguntar
from .principal import VentanaPrincipal

REVISION_MS = 2000      # how often inactivity is checked
SALTO_SUSPENSION = 20   # seconds without a check that mean the machine slept
ESPERA_FOCO = 400        # ms for the previous window to get the keyboard back
ACTIVIDAD = {QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.Wheel}
# Klipper and other histories do not keep what carries this mark.
MARCA_SECRETA = "x-kde-passwordManagerHint"


def _ahora() -> float:
    """A clock that keeps running while the machine is suspended.

    On Linux ``time.monotonic`` stops: after a night with the lid closed the
    automatic lock would think no time had passed.
    """
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


class Controlador(QObject):
    def __init__(self, qt: QApplication):
        super().__init__()
        self.qt = qt
        self.prefs = config.cargar_preferencias()
        i18n.set_idioma(self.prefs.get("idioma", "auto"))
        comun.aplicar_tema(self.prefs.get("aspecto", "sistema"))
        self.boveda: Boveda | None = None
        self.ventana: VentanaPrincipal | None = None
        self.acceso: Acceso | None = None
        self.busqueda: Busqueda | None = None
        self.bandeja: QSystemTrayIcon | None = None
        self.bloqueada = True
        self.saliendo = False
        self.oculto = False           # started in the tray, with the session
        self._luego = "mostrar"       # what to do after unlocking
        self._ocultas = []            # windows hidden by the lock
        self._vista = None, None      # selection and category before the lock
        self._ultimo_uso = self._ultima_revision = _ahora()
        self._copiado = None
        self.escritor = teclado.Escritor(self)
        self.escritor.terminado.connect(self._tras_escribir)
        self.reloj_portapapeles = QTimer(self, singleShot=True, timeout=self.limpiar_portapapeles)
        self.reloj_inactividad = QTimer(self, interval=REVISION_MS, timeout=self.vigilar_inactividad)

    # ------------------------------------------------------------------ startup
    def iniciar(self, orden: str = "mostrar") -> None:
        """``nada`` starts locked in the tray, without asking for anything."""
        self.oculto = orden == "nada"
        self._crear_bandeja()
        self.sesion = sistema.Sesion(self)
        self.sesion.ausente.connect(self.bloquear)
        self.qt.installEventFilter(self)
        self.qt.focusWindowChanged.connect(self._cambio_foco)
        self._marcar_actividad()
        self._ultima_revision = _ahora()
        self.reloj_inactividad.start()
        self.obedecer(orden)

    def obedecer(self, orden: str) -> None:
        if orden == "mostrar":
            self.mostrar()
        elif orden == "buscar":
            self.buscar()

    # ------------------------------------------------------------------- access
    def _pedir_acceso(self, luego: str) -> None:
        """Asks for the master password and then does ``luego``."""
        self._luego = luego
        if self.acceso is None:
            ruta = config.ruta_vault()
            if self.boveda is not None:
                modo = "desbloquear"
            elif ruta.exists() or ruta_respaldo(ruta).exists():
                modo = "abrir"
            else:
                modo = "crear"
            self.acceso = Acceso(modo, None if modo == "desbloquear" else ruta, self._abrir_boveda)
            self.acceso.setModal(True)
            self.acceso.finished.connect(self._tras_acceso)
        self.acceso.show()
        self.acceso.raise_()
        self.acceso.activateWindow()

    def _abrir_boveda(self, contrasena: str) -> bool | str:
        try:
            if self.boveda is None:
                self.boveda = Boveda.abrir(config.ruta_vault(), contrasena)
            else:
                self.boveda.reabrir(contrasena)
            return True
        except ContrasenaIncorrecta:
            return False
        except (BovedaCorrupta, ErrorBoveda) as exc:
            return str(exc)

    def _tras_acceso(self, _resultado: int) -> None:
        acceso, self.acceso = self.acceso, None
        contrasena = acceso.contrasena
        acceso.contrasena = None
        acceso.deleteLater()
        if contrasena is None:
            primera_vez = self.boveda is None and not self.oculto
            if primera_vez or not self._residente():
                self.salir(forzar=True)
            return
        if acceso.modo == "crear":
            try:
                self.boveda = Boveda.crear(config.ruta_vault(), contrasena)
            except ErrorBoveda as exc:
                mensaje(None, str(exc), QMessageBox.Critical)
                self.salir(forzar=True)
                return
            self._ofrecer_migracion()
        self.bloqueada = False
        self._marcar_actividad()
        self._ultima_revision = _ahora()
        self._pintar_bandeja()
        if self.boveda.recuperada:
            self.boveda.recuperada = False
            mensaje(None, i18n.t("vault_recovered"), QMessageBox.Warning)
        if self.ventana:
            (self.ventana.seleccion_actual, self.ventana.filtro_categoria) = self._vista
            self.ventana.refrescar()
        self.obedecer(self._luego)

    # --------------------------------------------------------------------- tray
    def _crear_bandeja(self) -> None:
        self.bandeja = QSystemTrayIcon(self)
        self.menu_bandeja = menu = QMenu()
        # Kept and relabelled: rebuilding the menu would delete the action being run.
        self.acciones = [menu.addAction("", accion) for accion in (self.mostrar, self.buscar)]
        menu.addSeparator()
        self.acciones += [menu.addAction("", accion) for accion in (self.bloquear, self.salir)]
        self.bandeja.setContextMenu(self.menu_bandeja)
        self.bandeja.activated.connect(self._clic_bandeja)
        self._pintar_bandeja()
        self.bandeja.show()

    def _pintar_bandeja(self) -> None:
        if not self.bandeja:
            return
        estado = L("bloqueado", "locked") if self.bloqueada else L("abierto", "unlocked")
        self.bandeja.setIcon(icono_bandeja(abierta=not self.bloqueada))
        self.bandeja.setToolTip(f"{config.APP_NAME}: {estado}")
        for accion, texto in zip(self.acciones, (
                L("Abrir PassVault", "Open PassVault"), L("Búsqueda rápida...", "Quick search..."),
                i18n.t("btn_lock"), L("Salir", "Quit"))):
            accion.setText(texto)
        self.acciones[2].setEnabled(not self.bloqueada)

    def _clic_bandeja(self, motivo) -> None:
        if motivo == QSystemTrayIcon.ActivationReason.Trigger:
            if self.ventana and self.ventana.isVisible() and self.ventana.isActiveWindow():
                self.cerrar_ventana()
            else:
                self.mostrar()

    def _residente(self) -> bool:
        """True when the program can go on without any window."""
        return bool(self.bandeja and QSystemTrayIcon.isSystemTrayAvailable()
                    and (self.oculto or self.prefs.get("cerrar_a_bandeja", True)))

    # ------------------------------------------------------------------ windows
    def mostrar(self) -> None:
        if self.bloqueada:
            self._pedir_acceso("mostrar")
            return
        if self.ventana is None:
            self.ventana = VentanaPrincipal(self)
            self._colocar_ventana()
            self.ventana.tabla.setFocus()
        ocultas, self._ocultas = self._ocultas, []
        for ventana in [self.ventana] + [w for w in ocultas if w is not self.ventana]:
            ventana.setWindowState(ventana.windowState() & ~Qt.WindowMinimized)
            ventana.show()
        delante = QApplication.activeModalWidget() or self.ventana
        delante.raise_()
        delante.activateWindow()

    def buscar(self) -> None:
        if self.bloqueada:
            self._pedir_acceso("buscar")
            return
        if self.busqueda is None:
            self.busqueda = Busqueda(self.boveda, self.copiar, self.copiar_totp,
                                     self.escribir if self._puede_escribir() else None)
            self.busqueda.finished.connect(self._tras_buscar)
        self.busqueda.show()
        self.busqueda.raise_()
        self.busqueda.activateWindow()
        self.busqueda.campo.setFocus()

    def _tras_buscar(self, _resultado: int = 0) -> None:
        busqueda, self.busqueda = self.busqueda, None
        if busqueda:
            busqueda.deleteLater()
        # Without a tray icon there would be no way back to the program.
        if not (self.bloqueada or self.saliendo or self._residente()):
            self.mostrar()

    # ------------------------------------------------------------------- typing
    def _puede_escribir(self) -> bool:
        # Without a tray the main window comes back and takes the focus.
        return teclado.disponible() and self._residente()

    def escribir(self, entrada: Entrada, solo_contrasena: bool = False) -> None:
        """Types into whatever program gets the focus once the search is gone."""
        try:
            teclas = teclado.guion(entrada.usuario, entrada.contrasena, solo_contrasena)
        except teclado.ErrorTeclado as exc:
            self.aviso(str(exc))
            return
        QTimer.singleShot(ESPERA_FOCO, lambda: self._escribir_ya(teclas))

    def _escribir_ya(self, teclas: list[int]) -> None:
        if self.bloqueada:
            return
        propia = self.qt.focusWindow()
        if propia is not None and propia.isVisible():
            self.aviso(L("Pon el cursor en el campo del otro programa y abre la búsqueda desde ahí.",
                         "Put the cursor in the other program's field and open the search from there."))
            return
        self.escritor.escribir(teclas)

    def _cambio_foco(self, ventana) -> None:
        if ventana is not None:   # one of ours: never type a password there
            self.escritor.parar()

    def _tras_escribir(self, problema: str) -> None:
        if problema and not self.saliendo:
            self.aviso(problema)

    def cerrar_ventana(self) -> None:
        """What the close button does: stay in the tray, or quit."""
        if not self._residente():
            self.salir()
            return
        self.ventana.mostrar_pass = False
        self.ventana.refrescar()
        self.ventana.hide()
        if not self.prefs.get("aviso_bandeja"):
            self.prefs["aviso_bandeja"] = True
            config.guardar_preferencias(self.prefs)
            self.aviso(L("PassVault sigue aquí, en la bandeja. Para cerrarlo del todo, usa «Salir» "
                         "en su menú.",
                         "PassVault is still here, in the tray. To close it completely, use \"Quit\" "
                         "in its menu."))

    def _ofrecer_migracion(self) -> None:
        candidatos = buscar_excel_para_migrar()
        if not candidatos:
            return
        nombres = "\n".join(f"  •  {p.name}" for p in candidatos)
        if not preguntar(None, L(
                f"Se encontraron estos archivos de Excel con contraseñas:\n\n{nombres}\n\n"
                "Se pueden importar a la bóveda cifrada. Los archivos originales no se modifican.\n\n"
                "¿Importarlos ahora?",
                f"These Excel files with passwords were found:\n\n{nombres}\n\n"
                "They can be imported into the encrypted vault. The originals are not changed.\n\n"
                "Import them now?")):
            return
        total = omitidas = 0
        for ruta in candidatos:
            try:
                agregadas, saltadas = self.boveda.importar_excel(ruta)
                total += agregadas
                omitidas += saltadas
            except Exception as exc:
                mensaje(None, L("No se pudo importar ", "Could not import ") + f"{ruta.name}:\n{exc}",
                        QMessageBox.Warning)
        if total:
            mensaje(None, L(
                f"Se importaron {total} cuentas ({omitidas} repetidas o vacías se omitieron).\n\n"
                "IMPORTANTE: los Excel originales siguen en texto plano. Cuando confirmes que todo "
                "está bien, bórralos o guárdalos en un lugar seguro.",
                f"{total} accounts imported ({omitidas} repeated or empty were skipped).\n\n"
                "IMPORTANT: the original Excel files are still in plain text. Once you have checked "
                "everything, delete them or keep them somewhere safe."))

    def _colocar_ventana(self) -> None:
        libre = self.ventana.screen().availableGeometry()
        ancho = min(int(self.prefs.get("ancho_ventana", 1180)), libre.width())
        alto = min(int(self.prefs.get("alto_ventana", 720)), libre.height())
        self.ventana.setMinimumSize(min(940, libre.width()), min(560, libre.height()))
        self.ventana.resize(ancho, alto)

    # --------------------------------------------------------------- inactivity
    def eventFilter(self, _objeto, evento) -> bool:
        if evento.type() in ACTIVIDAD:
            self._marcar_actividad()
        return False

    def _marcar_actividad(self) -> None:
        self._ultimo_uso = _ahora()

    def vigilar_inactividad(self) -> None:
        minutos = int(self.prefs.get("minutos_autobloqueo", 5))
        ahora = _ahora()
        durmio = ahora - self._ultima_revision > SALTO_SUSPENSION
        self._ultima_revision = ahora
        if minutos > 0 and not self.bloqueada and (durmio or ahora - self._ultimo_uso > minutos * 60):
            self.bloquear(automatico=True)

    def bloquear(self, automatico: bool = False) -> None:
        if self.bloqueada or not self.boveda:
            return
        self.bloqueada = True
        self.escritor.parar()
        self.limpiar_portapapeles()
        comun.cerrar_emergentes()
        if self.busqueda:
            self.busqueda.reject()
        # An open form also shows passwords. It is hidden, not closed, so that
        # nothing half typed is lost.
        visibles = [w for w in QApplication.topLevelWidgets()
                    if w.isVisible() and w.windowType() in (Qt.Window, Qt.Dialog)]
        visibles.sort(key=lambda w: w != self.ventana)   # main window back first
        for ventana in visibles:
            ventana.hide()
        self._ocultas = visibles
        if self.ventana:
            self._vista = self.ventana.seleccion_actual, self.ventana.filtro_categoria
        self.boveda.cerrar()
        if self.ventana:
            self.ventana.mostrar_pass = False
            self.ventana.refrescar()
        self._pintar_bandeja()
        if visibles:   # from the tray it locks silently
            self._pedir_acceso("mostrar")

    # ---------------------------------------------------------------- clipboard
    def copiar(self, texto: str, etiqueta: str = "") -> None:
        etiqueta = etiqueta or L("Dato", "Value")
        if not texto:
            self.aviso(L(f"{etiqueta}: no hay nada que copiar.", f"{etiqueta}: nothing to copy."))
            return
        datos = QMimeData()
        datos.setText(texto)
        datos.setData(MARCA_SECRETA, b"secret")
        QGuiApplication.clipboard().setMimeData(datos)
        self._copiado = texto
        self.reloj_portapapeles.stop()
        segundos = int(self.prefs.get("segundos_portapapeles", 30))
        if segundos > 0:
            self.reloj_portapapeles.start(segundos * 1000)
            self.aviso(L(f"Copiado: {etiqueta}. Se borrará del portapapeles en {segundos}s.",
                         f"Copied: {etiqueta}. The clipboard will be cleared in {segundos}s."))
        else:
            self.aviso(L(f"Copiado al portapapeles: {etiqueta}.", f"Copied to the clipboard: {etiqueta}."))

    def copiar_totp(self, entrada: Entrada) -> bool:
        """Copies the current code; False when the account has no usable key."""
        rotulo = L("Código", "Code")
        if not entrada.totp:
            self.aviso(L("Esta cuenta no tiene código de verificación.",
                         "This account has no verification code."))
            return False
        try:
            clave = totp.leer(entrada.totp)
        except totp.ErrorTotp as exc:
            self.aviso(str(exc))
            return False
        self.copiar(clave.codigo(), f"{rotulo} ({clave.restan()} s)")
        return True

    def limpiar_portapapeles(self) -> None:
        self.reloj_portapapeles.stop()
        if not self._copiado:
            return
        portapapeles = QGuiApplication.clipboard()
        # Clear only what is still ours; what another program copied stays.
        if portapapeles.ownsClipboard() or portapapeles.text() == self._copiado:
            portapapeles.clear()
        self._copiado = None

    def aviso(self, texto: str) -> None:
        if self.ventana and self.ventana.isVisible() and not self.busqueda:
            self.ventana.statusBar().showMessage(texto, 5000)
        elif self.bandeja:
            self.bandeja.showMessage(config.APP_NAME, texto, self.qt.windowIcon(), 4000)

    # ------------------------------------------------------------------ entries
    def _intentar(self, accion) -> bool:
        try:
            accion()
        except ErrorBoveda as exc:
            mensaje(self.ventana, str(exc), QMessageBox.Critical)
            return False
        return True

    def nueva_entrada(self) -> None:
        datos = dialogos.DialogoEntrada(self.ventana, self.prefs, self.boveda.categorias(),
                                        None, self.copiar).pedir()
        if datos and self._intentar(lambda: self.boveda.agregar(Entrada(**datos))):
            self.ventana.refrescar()
            self.aviso(L("Cuenta guardada.", "Account saved."))

    def editar_entrada(self, id_entrada: str) -> None:
        entrada = self.boveda.obtener(id_entrada)
        if not entrada:
            return
        datos = dialogos.DialogoEntrada(self.ventana, self.prefs, self.boveda.categorias(),
                                        entrada, self.copiar).pedir()
        if datos and self._intentar(lambda: self.boveda.actualizar(id_entrada, **datos)):
            self.ventana.refrescar()
            self.aviso(L("Cambios guardados.", "Changes saved."))

    def eliminar_entradas(self, ids: list[str]) -> None:
        if not ids:
            self.aviso(L("Selecciona al menos una cuenta.", "Select at least one account."))
            return
        entrada = self.boveda.obtener(ids[0]) if len(ids) == 1 else None
        if entrada is not None:
            pregunta = L(f"¿Eliminar la cuenta de \"{entrada.sitio}\"?",
                         f"Delete the account for \"{entrada.sitio}\"?")
        else:
            pregunta = L(f"¿Eliminar {len(ids)} cuentas seleccionadas?",
                         f"Delete {len(ids)} selected accounts?")
        pregunta += L("\n\nNo se puede deshacer.", "\n\nThis cannot be undone.")
        if not preguntar(self.ventana, pregunta, i18n.t("delete"), i18n.t("cancel"),
                         QMessageBox.Warning):
            return
        borradas = []
        if self._intentar(lambda: borradas.append(self.boveda.eliminar(ids))):
            self.ventana.seleccion_actual = None
            self.ventana.refrescar()
            self.aviso(L(f"{borradas[0]} cuenta(s) eliminada(s).", f"{borradas[0]} account(s) deleted."))

    # -------------------------------------------------------------------- tools
    def abrir_generador(self) -> None:
        dialogos.DialogoGenerador(self.ventana, self.prefs, self.copiar).pedir()
        config.guardar_preferencias(self.prefs)

    def abrir_auditoria(self) -> None:
        dialogos.DialogoAuditoria(self.ventana, self.boveda, al_editar=self.editar_entrada).pedir()
        self.ventana.refrescar()

    def organizar(self) -> None:
        cambios = dialogos.DialogoOrganizar(self.ventana, self.boveda).pedir()
        hechas = []
        if cambios and self._intentar(lambda: hechas.append(self.boveda.asignar_categorias(cambios))):
            self.ventana.filtro_categoria = None
            self.ventana.refrescar()
            self.aviso(i18n.t("org_done", n=hechas[0]))

    def cambiar_maestra(self) -> None:
        nueva = dialogos.DialogoCambiarMaestra(self.ventana, self.boveda.verificar_maestra).pedir()
        if nueva and self._intentar(lambda: self.boveda.cambiar_maestra(nueva)):
            mensaje(self.ventana, L("Contraseña maestra actualizada.\n"
                                    "La bóveda se volvió a cifrar con la nueva llave.\n\n",
                                    "Master password changed.\n"
                                    "The vault was encrypted again with the new key.\n\n")
                    + i18n.t("master_old_copies", carpeta=self.boveda.carpeta_copias()))

    def abrir_ajustes(self) -> None:
        nuevos = dialogos.DialogoAjustes(self.ventana, self.prefs, str(config.ruta_vault()),
                                         sistema.arranca_solo()).pedir()
        if not nuevos:
            return
        arranque = nuevos.pop("arranque")
        if arranque != sistema.arranca_solo():
            try:
                sistema.arrancar_solo(arranque)
            except OSError as exc:
                mensaje(self.ventana, str(exc), QMessageBox.Warning)
        idioma = nuevos.pop("idioma")
        self.prefs.update(nuevos)
        config.guardar_preferencias(self.prefs)
        comun.aplicar_tema(nuevos["aspecto"])
        self.cambiar_idioma(idioma)
        self.aviso(i18n.t("success"))

    def cambiar_idioma(self, idioma: str) -> None:
        if idioma == self.prefs.get("idioma"):
            return
        self.prefs["idioma"] = idioma
        config.guardar_preferencias(self.prefs)
        i18n.set_idioma(idioma)
        self._rehacer_ventana()
        self._pintar_bandeja()

    def _rehacer_ventana(self) -> None:
        vieja = self.ventana
        self.ventana = VentanaPrincipal(self)
        self.ventana.filtro_categoria = vieja.filtro_categoria
        self.ventana.solo_favoritos = vieja.solo_favoritos
        self.ventana.seleccion_actual = vieja.seleccion_actual
        self.ventana.busqueda.setText(vieja.busqueda.text())
        self.ventana.refrescar()
        self.ventana.setMinimumSize(vieja.minimumSize())
        self.ventana.resize(vieja.size())
        self.ventana.show()
        vieja.hide()
        vieja.deleteLater()

    # ------------------------------------------------------------ import/export
    def importar_texto(self) -> None:
        datos = dialogos.DialogoImportarTexto(self.ventana).pedir()
        if not datos:
            return
        cuenta = []
        if not self._intentar(lambda: cuenta.extend(self.boveda.importar_texto(
                datos["texto"], datos["separador"], datos["omitir"]))):
            return
        self.ventana.refrescar()
        mensaje(self.ventana, L(f"Se importaron {cuenta[0]} cuentas.\nLíneas omitidas o repetidas: {cuenta[1]}",
                                f"{cuenta[0]} accounts imported.\nSkipped or repeated lines: {cuenta[1]}"))
        if self.boveda.lineas_dudosas:
            lineas = ", ".join(map(str, self.boveda.lineas_dudosas))
            mensaje(self.ventana, i18n.t("import_doubtful", lineas=lineas), QMessageBox.Warning)

    def importar_archivo(self, formato: str) -> None:
        filtro = ("Excel (*.xlsx *.xlsm)" if formato == "excel" else "CSV (*.csv *.txt)")
        ruta = elegir_archivo(self.ventana, L("Selecciona el archivo", "Choose the file"),
                              filtro + ";;" + L("Todos (*)", "All (*)"))
        if not ruta or self.bloqueada:
            return
        importar = self.boveda.importar_excel if formato == "excel" else self.boveda.importar_csv
        try:
            agregadas, omitidas = importar(ruta)
        except Exception as exc:
            mensaje(self.ventana, L("No se pudo importar:\n", "Could not import:\n") + str(exc),
                    QMessageBox.Critical)
            return
        self.ventana.refrescar()
        mensaje(self.ventana, L(f"Se importaron {agregadas} cuentas.\nFilas omitidas o repetidas: {omitidas}",
                                f"{agregadas} accounts imported.\nSkipped or repeated rows: {omitidas}"))

    def exportar(self, formato: str) -> None:
        if not preguntar(self.ventana, L(
                "El archivo exportado queda SIN CIFRAR: cualquiera que lo abra verá todas tus "
                "contraseñas.\n\nGuárdalo solo en un lugar seguro.\n\n¿Continuar?",
                "The exported file is NOT ENCRYPTED: anyone who opens it sees all your passwords.\n\n"
                "Keep it only somewhere safe.\n\nContinue?"), icono=QMessageBox.Warning):
            return
        extension = ".xlsx" if formato == "excel" else ".csv"
        nombre = "keepassxc" if formato == "keepassxc" else L("contraseñas_export", "passwords_export")
        ruta = elegir_archivo(self.ventana, L("Guardar copia sin cifrar", "Save unencrypted copy"),
                              "Excel (*.xlsx)" if formato == "excel" else "CSV (*.csv)",
                              guardar=True, sugerido=nombre + extension)
        if not ruta or self.bloqueada:   # never write plain text while locked
            return
        exportar = {"excel": self.boveda.exportar_excel, "csv": self.boveda.exportar_csv,
                    "keepassxc": self.boveda.exportar_keepassxc}[formato]
        try:
            total = exportar(ruta)
        except Exception as exc:
            mensaje(self.ventana, L("No se pudo exportar:\n", "Could not export:\n") + str(exc),
                    QMessageBox.Critical)
            return
        mensaje(self.ventana, L(f"Se exportaron {total} cuentas a:\n{ruta}",
                                f"{total} accounts exported to:\n{ruta}"))

    # --------------------------------------------------------------------- help
    def mostrar_atajos(self) -> None:
        filas = (("Ctrl + N", "Nueva cuenta", "New account"),
                 ("Ctrl + E", "Editar la cuenta seleccionada", "Edit the selected account"),
                 ("Ctrl + C", "Copiar contraseña", "Copy password"),
                 ("Ctrl + U", "Copiar usuario", "Copy username"),
                 ("Ctrl + T", "Copiar código de verificación", "Copy verification code"),
                 ("Ctrl + F", "Ir al buscador", "Go to search"),
                 ("Ctrl + G", "Generador de contraseñas", "Password generator"),
                 ("Ctrl + L", "Bloquear la bóveda", "Lock the vault"),
                 ("Ctrl + Q", "Salir del todo", "Quit completely"),
                 (L("Supr", "Del"), "Eliminar selección", "Delete selection"),
                 (L("Doble clic", "Double click"), "Editar", "Edit"),
                 (L("Clic derecho", "Right click"), "Menú de acciones", "Actions menu"),
                 ("F5", "Refrescar", "Refresh"))
        mensaje(self.ventana, "\n".join(f"{tecla}:  {L(es, en)}" for tecla, es, en in filas),
                titulo=L("Atajos de teclado", "Keyboard shortcuts"))

    def acerca_de(self) -> None:
        from ..crypto import HAY_ARGON2
        kdf = "Argon2id" if HAY_ARGON2 else "scrypt"
        mensaje(self.ventana, f"{config.APP_NAME} {config.APP_VERSION}\n\n"
                + L("Cifrado", "Encryption") + ": AES-256-GCM\n"
                + L("Derivación de llave", "Key derivation") + f": {kdf}\n"
                + L("Generador: CSPRNG del sistema (secrets)", "Generator: system CSPRNG (secrets)")
                + "\n\n" + L("Bóveda", "Vault") + f":\n{config.ruta_vault()}\n\n"
                + L("La contraseña maestra no se guarda en ningún lado.",
                    "The master password is not stored anywhere."),
                titulo=L("Acerca de ", "About ") + config.APP_NAME)

    # --------------------------------------------------------------------- quit
    def salir(self, forzar: bool = False) -> None:
        self.saliendo = True
        self.escritor.parar()
        self.reloj_inactividad.stop()
        self.limpiar_portapapeles()
        if self.bandeja:
            self.bandeja.hide()
        if self.ventana:
            if not (forzar or self.ventana.isMaximized()):
                self.prefs["ancho_ventana"] = self.ventana.width()
                self.prefs["alto_ventana"] = self.ventana.height()
            config.guardar_preferencias(self.prefs)
        self.qt.exit(0)

    def error_inesperado(self, tipo, valor, rastro) -> None:
        """Whatever fails inside a button is shown, not only printed."""
        if not isinstance(valor, ErrorBoveda):
            traceback.print_exception(tipo, valor, rastro)
        mensaje(self.ventana, i18n.t("unexpected_error", error=valor), QMessageBox.Critical)


def crear_aplicacion(argumentos: list[str]) -> QApplication:
    qt = QApplication.instance() or QApplication(argumentos)
    qt.setApplicationName("passvault")
    qt.setDesktopFileName("passvault")   # so Wayland shows the installed icon
    qt.setQuitOnLastWindowClosed(False)  # locking hides every window
    icono = config.ruta_recurso("gestor.ico" if sys.platform == "win32" else "gestor.png")
    if icono:
        qt.setWindowIcon(QIcon(str(icono)))
    return qt


def icono_bandeja(abierta: bool) -> QIcon:
    """The padlock; while the vault is open it carries a green dot."""
    lienzo = QApplication.windowIcon().pixmap(64, 64)
    if abierta and not lienzo.isNull():
        pintor = QPainter(lienzo)
        pintor.setRenderHint(QPainter.Antialiasing)
        lado = lienzo.width() / lienzo.devicePixelRatio()
        pintor.setPen(QColor("white"))
        pintor.setBrush(QColor(comun.EXITO))
        pintor.drawEllipse(int(lado * 0.6), int(lado * 0.6), int(lado * 0.36), int(lado * 0.36))
        pintor.end()
    return QIcon(lienzo)


def comprobar(qt: QApplication) -> int:
    """For the release build: shows the access window with the bundled libraries.

    It never looks for a vault nor writes anything. 0 means everything loaded.
    """
    from ..crypto import HAY_ARGON2
    acceso = Acceso("abrir")
    acceso.show()
    QTimer.singleShot(1500, lambda: qt.exit(0 if acceso.isVisible() and HAY_ARGON2 else 3))
    return qt.exec()


def main() -> None:
    argumentos = sys.argv[1:]
    # Taken before Qt starts: whoever shows the window needs it to get the focus.
    ficha = os.environ.get("XDG_ACTIVATION_TOKEN", "")
    qt = crear_aplicacion(sys.argv)
    if "--comprobar" in argumentos:
        sys.exit(comprobar(qt))
    orden = ("buscar" if "--buscar" in argumentos else
             "nada" if "--oculto" in argumentos else "mostrar")
    nombre = sistema.nombre_canal(config.directorio_datos())
    if sistema.avisar(nombre, orden, ficha):
        return   # two copies would overwrite each other's changes
    canal = sistema.Canal(nombre, qt)
    canal.escuchar()
    controlador = Controlador(qt)
    sys.excepthook = controlador.error_inesperado
    canal.orden.connect(controlador.obedecer)
    controlador.iniciar(orden)
    if not controlador.saliendo:
        qt.exec()
