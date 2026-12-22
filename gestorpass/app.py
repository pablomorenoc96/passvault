"""Aplicación: arranque, sesión, bloqueo automático y acciones globales."""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import filedialog, messagebox

from . import config, escala, i18n, tema
from .boveda import (Boveda, BovedaCorrupta, ContrasenaIncorrecta, Entrada,
                     ErrorBoveda, buscar_excel_para_migrar, ruta_respaldo)
from .escala import px
from .ui_acceso import VentanaAcceso
from .ui_dialogos import (DialogoAjustes, DialogoAuditoria, DialogoCambiarMaestra,
                          DialogoImportarTexto)
from .ui_entrada import DialogoEntrada
from .ui_generador import DialogoGenerador
from .ui_organizar import DialogoOrganizar
from .ui_principal import VentanaPrincipal


REVISION_MS = 2000      # cada cuánto se revisa la inactividad
SALTO_SUSPENSION = 20   # segundos sin revisar que delatan que el equipo se durmió


def _ahora() -> float:
    """Reloj que también avanza con el equipo suspendido.

    En Linux ``time.monotonic`` se detiene al suspender: tras una noche con la
    tapa cerrada, el bloqueo automático creería que no pasó nada.
    """
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


class App:
    def __init__(self):
        escala.activar()  # antes de crear la ventana: evita el texto borroso
        self.root = tk.Tk(className="passvault")
        self.root.withdraw()
        self.root.report_callback_exception = self._error_inesperado
        self.root.title(f"{config.APP_NAME} {config.APP_VERSION}")

        self._poner_icono()

        self.prefs = config.cargar_preferencias()
        i18n.set_idioma(self.prefs.get("idioma", "auto"))
        self.colores = tema.aplicar(self.root, self.prefs.get("tema", "oscuro"))

        self.boveda: Boveda | None = None
        self.ventana: VentanaPrincipal | None = None
        self.bloqueada = True
        self.cerrando = False
        self._ultimo_uso = self._ultima_revision = _ahora()
        self._tarea_bloqueo = None
        self._tarea_portapapeles = None
        self._tarea_aviso = None
        self._copiado = None

    def _poner_icono(self) -> None:
        windows = self.root.tk.call("tk", "windowingsystem") == "win32"
        icono = config.ruta_recurso("gestor.ico" if windows else "gestor.png")
        if not icono:
            return
        try:
            if windows:
                self.root.iconbitmap(default=str(icono))
            else:
                self._icono = tk.PhotoImage(file=str(icono))   # Tk no guarda la referencia
                self.root.iconphoto(True, self._icono)
        except tk.TclError:
            pass  # Sin icono se ve el de Tk, pero la app funciona igual.

    def _error_inesperado(self, tipo, valor, rastro) -> None:
        """Lo que falle dentro de un botón se muestra; antes solo iba a la consola."""
        if isinstance(valor, tk.TclError) and self.cerrando:
            return
        if not isinstance(valor, ErrorBoveda):
            import traceback
            traceback.print_exception(tipo, valor, rastro)
        messagebox.showerror(config.APP_NAME, i18n.t("unexpected_error", error=valor))

    # ================================================================= arranque
    def ejecutar(self) -> None:
        if not self._sesion_inicial():
            self.root.destroy()
            return

        self._construir_ventana()
        self.root.deiconify()
        self._vigilar_inactividad()
        self.root.protocol("WM_DELETE_WINDOW", self.salir)
        self.root.mainloop()

    def _sesion_inicial(self) -> bool:
        ruta = config.ruta_vault()

        if not ruta.exists() and not ruta_respaldo(ruta).exists():
            acceso = VentanaAcceso(self.root, self.colores, "crear", ruta)
            maestra = acceso.esperar()
            if not maestra:
                return False
            try:
                self.boveda = Boveda.crear(ruta, maestra)
            except ErrorBoveda as exc:
                messagebox.showerror(config.APP_NAME, str(exc))
                return False
            self._ofrecer_migracion()
            self.bloqueada = False
            return True

        estado = {"boveda": None}

        def verificar(contrasena):
            try:
                estado["boveda"] = Boveda.abrir(ruta, contrasena)
                return True
            except ContrasenaIncorrecta:
                return False
            except (BovedaCorrupta, ErrorBoveda) as exc:
                return str(exc)

        acceso = VentanaAcceso(self.root, self.colores, "abrir", ruta, verificar)
        if not acceso.esperar():
            return False

        self.boveda = estado["boveda"]
        self.bloqueada = False
        if self.boveda.recuperada:
            messagebox.showwarning(config.APP_NAME, i18n.t("vault_recovered"))
        return True

    def _ofrecer_migracion(self) -> None:
        candidatos = buscar_excel_para_migrar()
        if not candidatos:
            return

        nombres = "\n".join(f"  •  {p.name}" for p in candidatos)
        if not messagebox.askyesno(
                config.APP_NAME,
                f"Se encontraron estos archivos de Excel con contraseñas:\n\n{nombres}\n\n"
                "Se pueden importar a la bóveda cifrada. Los archivos originales "
                "no se modifican.\n\n¿Importarlos ahora?"):
            return

        total = omitidas = 0
        for ruta in candidatos:
            try:
                agregadas, saltadas = self.boveda.importar_excel(ruta)
                total += agregadas
                omitidas += saltadas
            except Exception as exc:
                messagebox.showwarning(config.APP_NAME,
                                       f"No se pudo importar {ruta.name}:\n{exc}")

        if total:
            messagebox.showinfo(
                config.APP_NAME,
                f"Se importaron {total} cuentas ({omitidas} repetidas o vacías se omitieron).\n\n"
                "IMPORTANTE: los Excel originales siguen en texto plano. Cuando "
                "confirmes que todo está bien, bórralos o guárdalos en un lugar seguro.")

    def _construir_ventana(self) -> None:
        ancho = int(self.prefs.get("ancho_ventana", 1180))
        alto = int(self.prefs.get("alto_ventana", 720))
        if not self.prefs.get("geometria_escalada"):
            # La primera vez se convierten las medidas de diseño a píxeles reales;
            # después ya se guardan y se recuperan tal cual.
            ancho, alto = px(ancho), px(alto)
            self.prefs["geometria_escalada"] = True
        # El area de trabajo descuenta la barra de tareas.
        izq, arriba, der, abajo = escala.area_trabajo(self.root)
        marco = px(escala.ALTO_MARCO)
        ancho = min(ancho, der - izq - px(16))
        alto = min(alto, abajo - arriba - marco - px(8))
        self.root.minsize(min(px(940), ancho), min(px(560), alto))

        x = izq + (der - izq - ancho) // 2
        y = max(arriba, arriba + (abajo - arriba - marco - alto) // 2)
        self.root.geometry(f"{ancho}x{alto}+{x}+{y}")

        self._menu()
        self.ventana = VentanaPrincipal(self.root, self)

        for evento in ("<Any-KeyPress>", "<Any-Button>", "<Motion>", "<MouseWheel>"):
            self.root.bind_all(evento, self._marcar_actividad, add="+")

    def _menu(self) -> None:
        c = self.colores
        opciones = dict(tearoff=0, bg=c["panel"], fg=c["texto"], bd=0,
                        activebackground=c["seleccion"], activeforeground=c["texto"])
        barra = tk.Menu(self.root, **opciones)

        archivo = tk.Menu(barra, **opciones)
        archivo.add_command(label="Nueva cuenta...\tCtrl+N", command=self.nueva_entrada)
        archivo.add_separator()
        archivo.add_command(label="Carga masiva (pegar texto)...", command=self.importar_texto)
        archivo.add_command(label="Importar desde Excel...", command=lambda: self.importar_archivo("excel"))
        archivo.add_command(label="Importar desde CSV...", command=lambda: self.importar_archivo("csv"))
        archivo.add_separator()
        archivo.add_command(label="Exportar a Excel...", command=lambda: self.exportar("excel"))
        archivo.add_command(label="Exportar a CSV...", command=lambda: self.exportar("csv"))
        archivo.add_command(label=i18n.t("export_keepassxc"),
                            command=lambda: self.exportar("keepassxc"))
        archivo.add_separator()
        archivo.add_command(label="Bloquear\tCtrl+L", command=self.bloquear)
        archivo.add_command(label="Salir", command=self.salir)
        barra.add_cascade(label="Archivo", menu=archivo)

        herramientas = tk.Menu(barra, **opciones)
        herramientas.add_command(label="Generador de contraseñas\tCtrl+G",
                                 command=self.abrir_generador)
        herramientas.add_command(label="Análisis de seguridad", command=self.abrir_auditoria)
        herramientas.add_command(label=i18n.t("org_menu"), command=self.organizar)
        herramientas.add_separator()
        herramientas.add_command(label="Cambiar contraseña maestra...",
                                 command=self.cambiar_maestra)
        herramientas.add_command(label="Ajustes...", command=self.abrir_ajustes)
        barra.add_cascade(label="Herramientas", menu=herramientas)

        ayuda = tk.Menu(barra, **opciones)
        ayuda.add_command(label="Atajos de teclado", command=self._mostrar_atajos)
        ayuda.add_command(label="Acerca de", command=self._acerca_de)
        barra.add_cascade(label="Ayuda", menu=ayuda)

        self.root.configure(menu=barra)

    # =============================================================== inactividad
    def _marcar_actividad(self, _evento=None) -> None:
        self._ultimo_uso = _ahora()

    def _vigilar_inactividad(self) -> None:
        minutos = int(self.prefs.get("minutos_autobloqueo", 5))
        ahora = _ahora()
        durmio = ahora - self._ultima_revision > SALTO_SUSPENSION
        if minutos > 0 and not self.bloqueada:
            if durmio or ahora - self._ultimo_uso > minutos * 60:
                self.bloquear(automatico=True)
        if self.cerrando:
            return
        self._ultima_revision = _ahora()   # bloquear() espera a que se desbloquee
        self._tarea_bloqueo = self.root.after(REVISION_MS, self._vigilar_inactividad)

    def _dialogos_abiertos(self) -> list[str]:
        """Rutas Tk de las ventanas secundarias a la vista.

        Se pregunta a Tcl y no a tkinter porque los avisos y los selectores de
        archivo los crea Tk por su cuenta y tkinter no los conoce.
        """
        tk_ = self.root.tk
        abiertas, pendientes = [], ["."]
        while pendientes:
            for hijo in tk_.splitlist(tk_.call("winfo", "children", pendientes.pop(0))):
                hijo = str(hijo)
                pendientes.append(hijo)
                if (str(tk_.call("winfo", "toplevel", hijo)) == hijo
                        and str(tk_.call("winfo", "class", hijo)) != "Menu"
                        and tk_.getboolean(tk_.call("winfo", "viewable", hijo))):
                    abiertas.append(hijo)
        return abiertas

    def _restaurar_dialogos(self, dialogos: list[str], con_foco: str) -> None:
        tk_ = self.root.tk

        def existe(ventana):
            return bool(ventana) and tk_.getboolean(tk_.call("winfo", "exists", ventana))

        for dialogo in filter(existe, dialogos):
            if not tk_.getboolean(tk_.call("wm", "overrideredirect", dialogo)):
                tk_.call("wm", "deiconify", dialogo)
                tk_.call("raise", dialogo)
        if existe(con_foco):
            tk_.call("tkwait", "visibility", con_foco)
            tk_.call("grab", "set", con_foco)
            tk_.call("focus", "-force", con_foco)

    def bloquear(self, automatico: bool = False) -> None:
        if self.bloqueada or not self.boveda:
            return
        self.bloqueada = True
        self.limpiar_portapapeles()
        if self.ventana:
            self.ventana.mostrar_pass = False
            self.ventana.refrescar()
        # Un formulario abierto también enseña contraseñas. Se esconde en vez de
        # cerrarse, para no perder lo que se estaba escribiendo.
        dialogos = self._dialogos_abiertos()
        agarres = self.root.tk.splitlist(self.root.tk.call("grab", "current"))
        con_foco = str(agarres[0]) if agarres else ""
        for dialogo in dialogos:
            self.root.tk.call("wm", "withdraw", dialogo)
        self.root.withdraw()

        acceso = VentanaAcceso(self.root, self.colores, "desbloquear",
                               verificador=self.boveda.verificar_maestra)
        if acceso.esperar():
            self.bloqueada = False
            self._marcar_actividad()
            self.root.deiconify()
            self.root.lift()
            self._restaurar_dialogos(dialogos, con_foco)
        else:
            self.salir(forzar=True)

    # ============================================================= portapapeles
    def copiar(self, texto: str, etiqueta: str = "Dato") -> None:
        if not texto:
            self.aviso(f"{etiqueta}: no hay nada que copiar.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(texto)
        if self.root.tk.call("tk", "windowingsystem") == "x11":
            # Klipper y otros historiales no guardan lo que lleva esta marca.
            self.root.clipboard_append("secret", type="x-kde-passwordManagerHint")
        self.root.update_idletasks()
        self._copiado = texto

        segundos = int(self.prefs.get("segundos_portapapeles", 30))
        if self._tarea_portapapeles:
            self.root.after_cancel(self._tarea_portapapeles)
            self._tarea_portapapeles = None

        if segundos > 0:
            self._tarea_portapapeles = self.root.after(segundos * 1000,
                                                       self.limpiar_portapapeles)
            self.aviso(f"{etiqueta} copiada. Se borrará del portapapeles en {segundos}s.")
        else:
            self.aviso(f"{etiqueta} copiada al portapapeles.")

    def limpiar_portapapeles(self) -> None:
        self._tarea_portapapeles = None
        if not self._copiado:
            return
        try:
            if self.root.clipboard_get() == self._copiado:
                self.root.clipboard_clear()
                self.root.clipboard_append("")
        except tk.TclError:
            pass  # El portapapeles esta vacio o tiene otro formato.
        self._copiado = None

    # =================================================================== avisos
    def aviso(self, texto: str, error: bool = False) -> None:
        if not self.ventana:
            return
        color = self.colores["peligro"] if error else self.colores["texto_tenue"]
        self.ventana.lbl_aviso.configure(text=texto, foreground=color)
        if self._tarea_aviso:
            self.root.after_cancel(self._tarea_aviso)
        self._tarea_aviso = self.root.after(
            5000, lambda: self.ventana.lbl_aviso.configure(text=""))

    # ================================================================= entradas
    def nueva_entrada(self) -> None:
        dialogo = DialogoEntrada(self.root, self.colores, self.prefs,
                                 self.boveda.categorias(), None, self.copiar)
        dialogo.hacer_modal()
        if dialogo.resultado:
            try:
                self.boveda.agregar(Entrada(**dialogo.resultado))
            except ErrorBoveda as exc:
                messagebox.showerror(config.APP_NAME, str(exc))
                return
            self.ventana.refrescar()
            self.aviso("Cuenta guardada.")

    def editar_entrada(self, id_entrada: str) -> None:
        entrada = self.boveda.obtener(id_entrada)
        if not entrada:
            return
        dialogo = DialogoEntrada(self.root, self.colores, self.prefs,
                                 self.boveda.categorias(), entrada, self.copiar)
        dialogo.hacer_modal()
        if dialogo.resultado:
            try:
                self.boveda.actualizar(id_entrada, **dialogo.resultado)
            except ErrorBoveda as exc:
                messagebox.showerror(config.APP_NAME, str(exc))
                return
            self.ventana.refrescar()
            self.aviso("Cambios guardados.")

    def eliminar_entradas(self, ids: list[str]) -> None:
        if not ids:
            self.aviso("Selecciona al menos una cuenta.")
            return
        entrada = self.boveda.obtener(ids[0]) if len(ids) == 1 else None
        if entrada is not None:
            pregunta = f"¿Eliminar la cuenta de \"{entrada.sitio}\"?\n\nNo se puede deshacer."
        else:
            pregunta = f"¿Eliminar {len(ids)} cuentas seleccionadas?\n\nNo se puede deshacer."

        if not messagebox.askyesno(config.APP_NAME, pregunta, icon="warning"):
            return
        borradas = self.boveda.eliminar(ids)
        self.ventana.seleccion_actual = None
        self.ventana.refrescar()
        self.aviso(f"{borradas} cuenta(s) eliminada(s).")

    # ============================================================== herramientas
    def abrir_generador(self) -> None:
        dialogo = DialogoGenerador(self.root, self.colores, self.prefs, self.copiar)
        dialogo.hacer_modal()
        config.guardar_preferencias(self.prefs)

    def abrir_auditoria(self) -> None:
        dialogo = DialogoAuditoria(self.root, self.colores, self.boveda,
                                   al_editar=self.editar_entrada)
        dialogo.hacer_modal()
        self.ventana.refrescar()

    def organizar(self) -> None:
        dialogo = DialogoOrganizar(self.root, self.colores, self.boveda)
        dialogo.hacer_modal()
        if not dialogo.resultado:
            return
        try:
            cambiadas = self.boveda.asignar_categorias(dialogo.resultado)
        except ErrorBoveda as exc:
            messagebox.showerror(config.APP_NAME, str(exc))
            return
        self.ventana.filtro_categoria = None
        self.ventana.refrescar()
        self.aviso(i18n.t("org_done", n=cambiadas))

    def cambiar_maestra(self) -> None:
        dialogo = DialogoCambiarMaestra(self.root, self.colores,
                                        self.boveda.verificar_maestra)
        dialogo.hacer_modal()
        if dialogo.resultado:
            try:
                self.boveda.cambiar_maestra(dialogo.resultado)
            except ErrorBoveda as exc:
                messagebox.showerror(config.APP_NAME, str(exc))
                return
            messagebox.showinfo(config.APP_NAME,
                                "Contraseña maestra actualizada.\n"
                                "La bóveda se volvio a cifrar con la nueva llave.\n\n"
                                + i18n.t("master_old_copies",
                                         carpeta=self.boveda.carpeta_copias()))

    def abrir_ajustes(self) -> None:
        dialogo = DialogoAjustes(self.root, self.colores, self.prefs,
                                 str(config.ruta_vault()))
        dialogo.hacer_modal()
        if not dialogo.resultado:
            return

        tema_anterior = self.prefs.get("tema")
        idioma_anterior = self.prefs.get("idioma")
        self.prefs.update(dialogo.resultado)
        config.guardar_preferencias(self.prefs)

        cambio_tema = dialogo.resultado.get("tema") != tema_anterior
        cambio_idioma = dialogo.resultado.get("idioma") != idioma_anterior

        if cambio_idioma:
            i18n.set_idioma(self.prefs.get("idioma", "auto"))

        if cambio_tema or cambio_idioma:
            self._recargar_tema()
        self.aviso(i18n.t("success"))

    def _recargar_tema(self) -> None:
        self.colores = tema.aplicar(self.root, self.prefs.get("tema", "oscuro"))
        seleccion = self.ventana.seleccion_actual
        busqueda = self.ventana.var_busqueda.get()
        categoria, favoritos = self.ventana.filtro_categoria, self.ventana.solo_favoritos

        self.ventana.destroy()
        self._menu()
        self.ventana = VentanaPrincipal(self.root, self)
        self.ventana.filtro_categoria = categoria
        self.ventana.solo_favoritos = favoritos
        self.ventana.var_busqueda.set(busqueda)
        self.ventana.seleccion_actual = seleccion
        self.ventana.refrescar()

    # ============================================================ importar/exportar
    def importar_texto(self) -> None:
        dialogo = DialogoImportarTexto(self.root, self.colores)
        dialogo.hacer_modal()
        if not dialogo.resultado:
            return
        datos = dialogo.resultado
        try:
            agregadas, omitidas = self.boveda.importar_texto(
                datos["texto"], datos["separador"], datos["omitir"])
        except ErrorBoveda as exc:
            messagebox.showerror(config.APP_NAME, str(exc))
            return
        self.ventana.refrescar()
        messagebox.showinfo(config.APP_NAME,
                            f"Se importaron {agregadas} cuentas.\n"
                            f"Líneas omitidas o repetidas: {omitidas}")
        if self.boveda.lineas_dudosas:
            lineas = ", ".join(map(str, self.boveda.lineas_dudosas))
            messagebox.showwarning(config.APP_NAME, i18n.t("import_doubtful", lineas=lineas))

    def importar_archivo(self, formato: str) -> None:
        tipos = ([("Libros de Excel", "*.xlsx *.xlsm")] if formato == "excel"
                 else [("Archivos CSV", "*.csv *.txt")])
        ruta = filedialog.askopenfilename(title="Selecciona el archivo",
                                          filetypes=tipos + [("Todos", "*.*")])
        if not ruta:
            return
        try:
            if formato == "excel":
                agregadas, omitidas = self.boveda.importar_excel(ruta)
            else:
                agregadas, omitidas = self.boveda.importar_csv(ruta)
        except Exception as exc:
            messagebox.showerror(config.APP_NAME, f"No se pudo importar:\n{exc}")
            return
        self.ventana.refrescar()
        messagebox.showinfo(config.APP_NAME,
                            f"Se importaron {agregadas} cuentas.\n"
                            f"Filas omitidas o repetidas: {omitidas}")

    def exportar(self, formato: str) -> None:
        if not messagebox.askyesno(
                config.APP_NAME,
                "El archivo exportado queda SIN CIFRAR: cualquiera que lo abra vera "
                "todas tus contraseñas.\n\nGuárdalo solo en un lugar seguro.\n\n¿Continuar?",
                icon="warning"):
            return

        extension = ".xlsx" if formato == "excel" else ".csv"
        ruta = filedialog.asksaveasfilename(
            title="Guardar copia sin cifrar", defaultextension=extension,
            initialfile=("keepassxc" if formato == "keepassxc" else "contraseñas_export") + extension,
            filetypes=[("Excel", "*.xlsx")] if formato == "excel" else [("CSV", "*.csv")])
        if not ruta:
            return
        try:
            exportar = {"excel": self.boveda.exportar_excel, "csv": self.boveda.exportar_csv,
                        "keepassxc": self.boveda.exportar_keepassxc}[formato]
            total = exportar(ruta)
        except Exception as exc:
            messagebox.showerror(config.APP_NAME, f"No se pudo exportar:\n{exc}")
            return
        messagebox.showinfo(config.APP_NAME, f"Se exportaron {total} cuentas a:\n{ruta}")

    # ==================================================================== ayuda
    def _mostrar_atajos(self) -> None:
        messagebox.showinfo(
            "Atajos de teclado",
            "Ctrl + N      Nueva cuenta\n"
            "Ctrl + E      Editar la cuenta seleccionada\n"
            "Ctrl + C      Copiar contraseña\n"
            "Ctrl + U      Copiar usuario\n"
            "Ctrl + F      Ir al buscador\n"
            "Ctrl + G      Generador de contraseñas\n"
            "Ctrl + L      Bloquear la bóveda\n"
            "Supr          Eliminar selección\n"
            "Doble clic    Editar\n"
            "Clic derecho  Menú de acciones\n"
            "F5            Refrescar")

    def _acerca_de(self) -> None:
        from .crypto import HAY_ARGON2
        kdf = "Argon2id" if HAY_ARGON2 else "scrypt"
        messagebox.showinfo(
            f"Acerca de {config.APP_NAME}",
            f"{config.APP_NAME} {config.APP_VERSION}\n\n"
            f"Cifrado:  AES-256-GCM\n"
            f"Derivación de llave:  {kdf}\n"
            f"Generador:  CSPRNG del sistema (secrets)\n\n"
            f"Bóveda:\n{config.ruta_vault()}\n\n"
            "La contraseña maestra no se guarda en ningún lado.")

    # ===================================================================== salir
    def salir(self, forzar: bool = False) -> None:
        self.cerrando = True
        self.limpiar_portapapeles()
        try:
            if self.root.state() == "normal":
                self.prefs["ancho_ventana"] = self.root.winfo_width()
                self.prefs["alto_ventana"] = self.root.winfo_height()
            config.guardar_preferencias(self.prefs)
        except tk.TclError:
            pass
        self.root.quit()
        self.root.destroy()


def main() -> None:
    App().ejecutar()
