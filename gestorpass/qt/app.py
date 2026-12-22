"""Qt application: session, automatic lock, clipboard and global actions."""
from __future__ import annotations

import sys
import time
import traceback

from PySide6.QtCore import QEvent, QMimeData, QObject, QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import config, i18n
from ..boveda import (Boveda, BovedaCorrupta, ContrasenaIncorrecta, Entrada, ErrorBoveda,
                      buscar_excel_para_migrar, ruta_respaldo)
from . import comun, dialogos
from .acceso import Acceso
from .comun import L, elegir_archivo, mensaje, preguntar
from .principal import VentanaPrincipal

REVISION_MS = 2000      # how often inactivity is checked
SALTO_SUSPENSION = 20   # seconds without a check that mean the machine slept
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
        self.bloqueada = True
        self.saliendo = False
        self._ultimo_uso = self._ultima_revision = _ahora()
        self._copiado = None
        self.reloj_portapapeles = QTimer(self, singleShot=True, timeout=self.limpiar_portapapeles)
        self.reloj_inactividad = QTimer(self, interval=REVISION_MS, timeout=self.vigilar_inactividad)

    # ------------------------------------------------------------------ startup
    def iniciar(self) -> bool:
        """Asks for the master password and shows the window. False to quit."""
        if not self._sesion_inicial():
            return False
        self.ventana = VentanaPrincipal(self)
        self._colocar_ventana()
        self.ventana.show()
        self.ventana.tabla.setFocus()
        self._marcar_actividad()
        self._ultima_revision = _ahora()
        self.qt.installEventFilter(self)
        self.reloj_inactividad.start()
        return True

    def _sesion_inicial(self) -> bool:
        ruta = config.ruta_vault()

        if not ruta.exists() and not ruta_respaldo(ruta).exists():
            maestra = Acceso("crear", ruta).pedir()
            if not maestra:
                return False
            try:
                self.boveda = Boveda.crear(ruta, maestra)
            except ErrorBoveda as exc:
                mensaje(None, str(exc), QMessageBox.Critical)
                return False
            self._ofrecer_migracion()
            self.bloqueada = False
            return True

        abierta = {}

        def verificar(contrasena):
            try:
                abierta["boveda"] = Boveda.abrir(ruta, contrasena)
                return True
            except ContrasenaIncorrecta:
                return False
            except (BovedaCorrupta, ErrorBoveda) as exc:
                return str(exc)

        if Acceso("abrir", ruta, verificar).pedir() is None:
            return False
        self.boveda = abierta["boveda"]
        self.bloqueada = False
        if self.boveda.recuperada:
            mensaje(None, i18n.t("vault_recovered"), QMessageBox.Warning)
        return True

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
        self.limpiar_portapapeles()
        self.ventana.mostrar_pass = False
        self.ventana.refrescar()
        # An open form also shows passwords. It is hidden, not closed, so that
        # nothing half typed is lost.
        comun.cerrar_emergentes()
        visibles = [w for w in QApplication.topLevelWidgets() if w.isVisible()]
        visibles.sort(key=lambda w: w != self.ventana)   # main window back first
        for ventana in visibles:
            ventana.hide()

        if Acceso("desbloquear", verificador=self.boveda.verificar_maestra).pedir() is None:
            self.salir(forzar=True)
            return
        self.bloqueada = False
        self._marcar_actividad()
        self._ultima_revision = _ahora()
        for ventana in visibles:
            ventana.show()
        if visibles:
            visibles[-1].raise_()
            visibles[-1].activateWindow()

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
            self.aviso(L(f"{etiqueta} copiada. Se borrará del portapapeles en {segundos}s.",
                         f"{etiqueta} copied. The clipboard will be cleared in {segundos}s."))
        else:
            self.aviso(L(f"{etiqueta} copiada al portapapeles.", f"{etiqueta} copied to the clipboard."))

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
        if self.ventana:
            self.ventana.statusBar().showMessage(texto, 5000)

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
        nuevos = dialogos.DialogoAjustes(self.ventana, self.prefs, str(config.ruta_vault())).pedir()
        if not nuevos:
            return
        cambio_idioma = nuevos["idioma"] != self.prefs.get("idioma")
        self.prefs.update(nuevos)
        config.guardar_preferencias(self.prefs)
        comun.aplicar_tema(nuevos["aspecto"])
        if cambio_idioma:
            i18n.set_idioma(nuevos["idioma"])
            self._rehacer_ventana()
        self.aviso(i18n.t("success"))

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
                 ("Ctrl + F", "Ir al buscador", "Go to search"),
                 ("Ctrl + G", "Generador de contraseñas", "Password generator"),
                 ("Ctrl + L", "Bloquear la bóveda", "Lock the vault"),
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
        self.reloj_inactividad.stop()
        self.limpiar_portapapeles()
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
    qt = crear_aplicacion(sys.argv)
    if "--comprobar" in sys.argv:
        sys.exit(comprobar(qt))
    controlador = Controlador(qt)
    sys.excepthook = controlador.error_inesperado
    if controlador.iniciar():
        qt.exec()
