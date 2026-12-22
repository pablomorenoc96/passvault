"""Qt interface. Every test works on a throwaway folder, never on a real vault."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox  # noqa: E402

from gestorpass import config, i18n  # noqa: E402
from gestorpass.boveda import Boveda, Entrada  # noqa: E402
from gestorpass.qt import app as qtapp  # noqa: E402
from gestorpass.qt import comun  # noqa: E402
from gestorpass.qt import dialogos  # noqa: E402
from gestorpass.qt import sistema  # noqa: E402
from gestorpass.qt.acceso import Acceso  # noqa: E402
from gestorpass.qt.principal import OCULTO, VentanaPrincipal, partir  # noqa: E402

CLAVE = "MaestraSegura123!*Test"
RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def qt():
    return qtapp.crear_aplicacion(["prueba"])


@pytest.fixture
def datos(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "directorio_datos", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def ctl(qt, datos):
    """A controller with an unlocked vault of invented accounts and its window."""
    boveda = Boveda.crear(datos / "vault.dat", CLAVE)
    for sitio, usuario, clave, categoria, favorito in (
            ("GitHub", "octocat", "ghp_Secreto123!", "Trabajo", True),
            ("banco.example", "ana", "123456", "Bancos", False),
            ("zeta", "bruno", "Otra-Clave-99#x", "", False)):
        boveda.agregar(Entrada(sitio=sitio, usuario=usuario, contrasena=clave,
                               categoria=categoria, favorito=favorito))
    control = qtapp.Controlador(qt)
    i18n.set_idioma("es")
    control.boveda = boveda
    control.bloqueada = False
    control.ventana = VentanaPrincipal(control)
    control.ventana.show()
    control.ventana.activateWindow()
    qt.processEvents()
    yield control
    control.reloj_inactividad.stop()
    for ventana in qt.topLevelWidgets():
        ventana.hide()
        ventana.deleteLater()
    QGuiApplication.clipboard().clear()
    qt.processEvents()


def cuando(clase, accion, errores, espera_ms=6000):
    """Runs ``accion(window)`` as soon as a window of ``clase`` is on screen."""
    def mirar(resta):
        for w in QApplication.topLevelWidgets():
            if isinstance(w, clase) and w.isVisible():
                try:
                    accion(w)
                except BaseException as exc:  # surfaced by the test
                    errores.append(exc)
                    w.done(0)
                return
        if resta > 0:
            QTimer.singleShot(20, lambda: mirar(resta - 20))
        else:
            errores.append(AssertionError(f"no apareció {clase.__name__}"))
            for w in QApplication.topLevelWidgets():
                if w.isVisible() and hasattr(w, "done"):
                    w.done(0)
    QTimer.singleShot(0, lambda: mirar(espera_ms))


def esperar(condicion, ms=5000):
    for _ in range(ms // 20):
        if condicion():
            return True
        QTest.qWait(20)
    return condicion()


def sitios(ventana):
    arbol = ventana.tabla
    return [arbol.topLevelItem(i).text(0).removeprefix("★ ") for i in range(arbol.topLevelItemCount())]


def elegir(ventana, nombre):
    arbol = ventana.tabla
    for i in range(arbol.topLevelItemCount()):
        if arbol.topLevelItem(i).text(0).removeprefix("★ ") == nombre:
            arbol.seleccionar(arbol.topLevelItem(i))
            return
    raise AssertionError(nombre)


def filtro(ventana, inicio):
    lista = ventana.lateral
    for i in range(lista.count()):
        if lista.item(i).text().startswith(inicio):
            lista.setCurrentRow(i)
            return
    raise AssertionError(inicio)


# ------------------------------------------------------------------------ access
def test_crear_exige_largo_y_coincidencia(qt, datos):
    acceso = Acceso("crear")
    for primera, segunda, ok in (("corta", "corta", False), ("unaclave-larga", "otra", False),
                                 ("unaclave-larga", "unaclave-larga", True)):
        acceso.entrada.setText(primera)
        acceso.entrada2.setText(segunda)
        acceso.boton.click()
        assert (acceso.contrasena is not None) is ok
        assert ok or acceso.lbl_error.text()
    assert acceso.entrada.text() == ""


def test_abrir_reintenta_tras_un_error(qt, datos):
    acceso = Acceso("abrir", verificador=lambda c: c == "buena")
    acceso.entrada.setText("mala")
    acceso.boton.click()
    assert acceso.contrasena is None and acceso.lbl_error.text() and acceso.entrada.text() == ""
    acceso.entrada.setText("buena")
    acceso.show()
    QTest.keyClick(acceso.entrada, Qt.Key_Return)
    assert acceso.contrasena == "buena"


# ------------------------------------------------------------------- main window
def test_tabla_filtros_y_busqueda(ctl):
    v = ctl.ventana
    assert sitios(v) == ["banco.example", "GitHub", "zeta"]
    assert all(v.tabla.topLevelItem(i).text(2) == OCULTO for i in range(3))
    filtro(v, "Bancos")
    assert sitios(v) == ["banco.example"]
    filtro(v, i18n.t("filter_favorites"))
    assert sitios(v) == ["GitHub"]
    filtro(v, i18n.t("filter_uncategorized"))
    assert sitios(v) == ["zeta"]
    filtro(v, i18n.t("filter_all"))
    v.busqueda.setText("octo")
    assert sitios(v) == ["GitHub"]
    assert "1" in v.lbl_estado.text()


def test_ordenar_por_fortaleza(ctl):
    ctl.ventana.tabla.sortByColumn(3, Qt.AscendingOrder)
    assert sitios(ctl.ventana)[0] == "banco.example"


def test_ver_contrasenas(ctl):
    v = ctl.ventana
    v.alternar_visibilidad()
    assert "123456" in {v.tabla.topLevelItem(i).text(2) for i in range(3)}
    v.alternar_visibilidad()
    assert "123456" not in {v.tabla.topLevelItem(i).text(2) for i in range(3)}


def test_un_nombre_no_se_interpreta_como_html(ctl):
    ctl.boveda.agregar(Entrada(sitio="<b>x</b>", usuario="<i>y</i>", contrasena="z"))
    ctl.ventana.refrescar()
    elegir(ctl.ventana, "<b>x</b>")
    etiquetas = ctl.ventana.panel.widget().findChildren(QLabel)
    propias = [e for e in etiquetas if e.text() in ("<b>x</b>", "<i>y</i>")]
    assert len(propias) == 2 and all(e.textFormat() == Qt.PlainText for e in propias)


def test_la_seleccion_no_depende_de_las_teclas_pulsadas(ctl, qt):
    elegir(ctl.ventana, "GitHub")
    QTest.keyPress(ctl.ventana.tabla, Qt.Key_Control, Qt.ControlModifier)
    ctl.ventana.refrescar()     # Ctrl+L refreshes while Ctrl is still down
    QTest.keyRelease(ctl.ventana.tabla, Qt.Key_Control)
    assert [f.id_entrada for f in ctl.ventana.tabla.selectedItems()] == [ctl.ventana.seleccion_actual]


def test_partir_solo_palabras_largas():
    assert partir("texto corto") == "texto corto"
    assert partir("a" * 40).replace("\u200b", "") == "a" * 40


# --------------------------------------------------------------------- clipboard
def test_ctrl_c_copia_la_contrasena_marcada_como_secreta(ctl, qt):
    elegir(ctl.ventana, "GitHub")
    ctl.ventana.tabla.setFocus()
    qt.processEvents()
    QTest.keyClick(ctl.ventana.tabla, Qt.Key_C, Qt.ControlModifier)
    qt.processEvents()
    portapapeles = QGuiApplication.clipboard()
    assert portapapeles.text() == "ghp_Secreto123!"
    assert bytes(portapapeles.mimeData().data(qtapp.MARCA_SECRETA)) == b"secret"


def test_limpiar_borra_lo_propio_y_respeta_lo_ajeno(ctl):
    portapapeles = QGuiApplication.clipboard()
    ctl.copiar("secreto-1", "Contraseña")
    assert ctl.reloj_portapapeles.isActive()
    ctl.limpiar_portapapeles()
    assert portapapeles.text() == ""

    ctl.copiar("secreto-2", "Contraseña")
    portapapeles.setText("cosa de otro programa")
    ctl._copiado = "secreto-2"
    # Offscreen, setText keeps ownership in this process: simulate losing it.
    propio = type(portapapeles).ownsClipboard
    try:
        type(portapapeles).ownsClipboard = lambda _self: False
        ctl.limpiar_portapapeles()
    finally:
        type(portapapeles).ownsClipboard = propio
    assert portapapeles.text() == "cosa de otro programa"


# ----------------------------------------------------------------------- entries
def test_alta_edicion_y_borrado_quedan_en_disco(ctl, datos):
    errores = []

    def alta(d):
        d.guardar()
        assert d.lbl_error.text()            # the site is required
        d.sitio.setText("nuevo.example")
        d.campo_pass.entrada.setText("Clave-Nueva-1")
        d.categoria.setCurrentText("Correo")
        d.guardar()

    cuando(dialogos.DialogoEntrada, alta, errores)
    ctl.nueva_entrada()
    assert not errores, errores
    assert Boveda.abrir(datos / "vault.dat", CLAVE).entradas[-1].categoria == "Correo"

    def edicion(d):
        d.usuario.setText("cambiado")
        d.guardar()

    elegir(ctl.ventana, "nuevo.example")
    cuando(dialogos.DialogoEntrada, edicion, errores)
    ctl.ventana.editar_entrada()
    assert not errores, errores
    assert Boveda.abrir(datos / "vault.dat", CLAVE).entradas[-1].usuario == "cambiado"

    elegir(ctl.ventana, "nuevo.example")
    cuando(QMessageBox, lambda c: c.defaultButton().click(), errores)   # "Cancel"
    ctl.ventana.eliminar_entradas()
    assert len(ctl.boveda.entradas) == 4
    elegir(ctl.ventana, "nuevo.example")
    cuando(QMessageBox, lambda c: next(b for b in c.buttons()
                                       if c.buttonRole(b) == QMessageBox.YesRole).click(), errores)
    ctl.ventana.eliminar_entradas()
    assert not errores, errores
    assert len(Boveda.abrir(datos / "vault.dat", CLAVE).entradas) == 3


def test_cancelar_no_guarda(ctl, datos):
    antes = (datos / "vault.dat").read_bytes()
    errores = []

    def escribir_y_cancelar(d):
        d.sitio.setText("no")
        d.reject()

    cuando(dialogos.DialogoEntrada, escribir_y_cancelar, errores)
    ctl.nueva_entrada()
    assert not errores and (datos / "vault.dat").read_bytes() == antes


# -------------------------------------------------------------------------- lock
def test_bloquear_conserva_el_formulario_a_medias(ctl, qt):
    errores, visto = [], {}

    def desbloquear(a):
        visto["formulario_oculto"] = not formulario[0].isVisible()
        visto["ventana_oculta"] = not ctl.ventana.isVisible()
        a.entrada.setText("mala")
        a.boton.click()
        visto["sigue"] = a.isVisible()
        a.entrada.setText(CLAVE)
        a.boton.click()

    formulario = []

    def rellenar(d):
        formulario.append(d)
        d.sitio.setText("a medias")
        cuando(Acceso, desbloquear, errores)
        ctl.bloquear()
        visto["cerrada"] = ctl.boveda.cerrada and not ctl.boveda.entradas
        assert esperar(lambda: not ctl.bloqueada, 8000)
        visto["de_vuelta"] = d.isVisible() and ctl.ventana.isVisible()
        visto["texto"] = d.sitio.text()
        d.guardar()

    cuando(dialogos.DialogoEntrada, rellenar, errores)
    ctl.nueva_entrada()
    assert not errores, errores
    assert visto == {"formulario_oculto": True, "ventana_oculta": True, "sigue": True,
                     "cerrada": True, "de_vuelta": True, "texto": "a medias"}
    assert ctl.boveda.entradas[-1].sitio == "a medias"


def test_cerrar_el_desbloqueo_sale_sin_guardar(ctl, qt, datos):
    antes = (datos / "vault.dat").read_bytes()
    errores = []

    def rellenar(d):
        d.sitio.setText("no debe guardarse")
        cuando(Acceso, lambda a: a.reject(), errores)
        ctl.bloquear()

    cuando(dialogos.DialogoEntrada, rellenar, errores)
    tope = QTimer(singleShot=True, timeout=qt.quit)
    tope.start(8000)
    QTimer.singleShot(0, ctl.nueva_entrada)
    qt.exec()                # quitting must end every nested window
    tope.stop()
    assert ctl.saliendo and ctl.bloqueada
    assert not errores and (datos / "vault.dat").read_bytes() == antes


@pytest.mark.parametrize("quieto, sin_revisar, minutos, bloquea", [
    (10, 2, 5, False),
    (301, 2, 5, True),
    (30, 25, 5, True),       # the machine was suspended
    (9999, 9999, 0, False),  # automatic lock off
])
def test_bloqueo_automatico(ctl, monkeypatch, quieto, sin_revisar, minutos, bloquea):
    bloqueos = []
    monkeypatch.setattr(qtapp, "_ahora", lambda: 10000)
    monkeypatch.setattr(ctl, "bloquear", lambda automatico=False: bloqueos.append(1))
    ctl.prefs["minutos_autobloqueo"] = minutos
    ctl._ultimo_uso, ctl._ultima_revision = 10000 - quieto, 10000 - sin_revisar
    ctl.vigilar_inactividad()
    assert bool(bloqueos) is bloquea


# -------------------------------------------------------------------------- tray
@pytest.fixture
def residente(ctl, monkeypatch):
    """As in a desktop with a tray; the offscreen platform has none."""
    monkeypatch.setattr(ctl, "_residente", lambda: True)
    ctl._crear_bandeja()
    avisos = []
    monkeypatch.setattr(ctl, "aviso", avisos.append)
    ctl.avisos = avisos
    yield ctl
    ctl.bandeja.hide()


def abrir_con(ctl, qt, clave=CLAVE):
    ctl.acceso.entrada.setText(clave)
    ctl.acceso.boton.click()
    qt.processEvents()


def test_cerrar_la_ventana_la_deja_en_la_bandeja(residente, qt):
    residente.ventana.alternar_visibilidad()
    residente.ventana.close()
    residente.ventana.close()
    assert not residente.ventana.isVisible() and not residente.saliendo
    assert not residente.ventana.mostrar_pass
    assert config.cargar_preferencias()["aviso_bandeja"]
    assert sum("bandeja" in a for a in residente.avisos) == 1   # explained only once
    residente.mostrar()
    assert residente.ventana.isVisible()


def test_sin_bandeja_cerrar_la_ventana_sale(ctl, monkeypatch):
    monkeypatch.setattr(ctl, "_residente", lambda: False)
    salidas = []
    # Quitting for real with no loop running would end every later nested loop.
    monkeypatch.setattr(ctl, "salir", lambda: salidas.append(1))
    ctl.ventana.close()
    assert salidas == [1]


def test_desde_la_bandeja_bloquea_en_silencio(residente, qt):
    residente.ventana.close()
    residente.bloquear()
    assert residente.bloqueada and residente.acceso is None
    assert not residente.acciones[2].isEnabled()
    assert "bloqueado" in residente.bandeja.toolTip()
    residente.mostrar()
    assert residente.acceso.isVisible() and not residente.ventana.isVisible()
    abrir_con(residente, qt)
    assert residente.ventana.isVisible() and len(sitios(residente.ventana)) == 3


def test_cancelar_el_desbloqueo_conserva_todo_en_la_bandeja(residente, qt):
    elegir(residente.ventana, "zeta")
    filtro(residente.ventana, "Bancos")
    elegir(residente.ventana, "banco.example")
    elegida = residente.ventana.seleccion_actual
    residente.bloquear()
    residente.acceso.reject()
    qt.processEvents()
    assert residente.bloqueada and not residente.saliendo and residente.acceso is None
    assert not [w for w in qt.topLevelWidgets() if w.isVisible()]
    residente.buscar()                      # unlocks only for the search
    abrir_con(residente, qt)
    assert residente.busqueda.isVisible() and not residente.ventana.isVisible()
    residente.busqueda.reject()
    residente.mostrar()
    assert sitios(residente.ventana) == ["banco.example"]
    assert residente.ventana.seleccion_actual == elegida


def test_la_busqueda_copia_con_enter(residente, qt):
    residente.ventana.close()
    residente.buscar()
    busqueda = residente.busqueda
    QTest.keyClicks(busqueda.campo, "git")
    assert busqueda.lista.topLevelItemCount() == 1
    textos = [busqueda.lista.topLevelItem(0).text(i) for i in (0, 1)]
    assert textos == ["★ GitHub", "octocat"]      # never the password
    QTest.keyClick(busqueda.campo, Qt.Key_Return)
    assert QGuiApplication.clipboard().text() == "ghp_Secreto123!"
    assert QGuiApplication.clipboard().mimeData().hasFormat(qtapp.MARCA_SECRETA)
    assert residente.busqueda is None and not residente.ventana.isVisible()


def test_la_busqueda_se_mueve_y_copia_el_usuario(residente, qt):
    residente.buscar()
    campo = residente.busqueda.campo
    QTest.keyClick(campo, Qt.Key_Down)
    QTest.keyClick(campo, Qt.Key_Return, Qt.ShiftModifier)
    assert QGuiApplication.clipboard().text() == "ana"    # favorite first, then by name


def test_la_busqueda_sin_resultados_no_copia(residente, qt):
    QGuiApplication.clipboard().setText("de otro")
    residente.buscar()
    QTest.keyClicks(residente.busqueda.campo, "no existe")
    QTest.keyClick(residente.busqueda.campo, Qt.Key_Return)
    assert residente.busqueda.isVisible()
    assert QGuiApplication.clipboard().text() == "de otro"


def test_bloquear_cierra_la_busqueda_y_no_la_devuelve(residente, qt):
    residente.ventana.close()
    residente.buscar()
    residente.bloquear()
    assert residente.busqueda is None and residente.acceso is None and not residente._ocultas


def test_arrancar_oculto_no_pregunta_nada(qt, datos, monkeypatch):
    Boveda.crear(datos / "vault.dat", CLAVE)
    control = qtapp.Controlador(qt)
    i18n.set_idioma("es")
    monkeypatch.setattr(control, "_residente", lambda: True)
    control.iniciar("nada")
    try:
        assert control.boveda is None and control.acceso is None and control.ventana is None
        control.obedecer("mostrar")
        control.acceso.reject()
        qt.processEvents()
        assert not control.saliendo         # still there, in the tray
        control.obedecer("mostrar")
        abrir_con(control, qt)
        assert control.ventana.isVisible() and not control.bloqueada
        control.sesion.cambio(False)
        assert not control.bloqueada
        control.sesion.cambio(True)         # the screen was locked
        assert control.bloqueada and control.boveda.cerrada
    finally:
        qt.removeEventFilter(control)
        control.reloj_inactividad.stop()
        control.bandeja.hide()
        for ventana in qt.topLevelWidgets():
            ventana.hide()
            ventana.deleteLater()


def test_segunda_copia_solo_avisa(qt, datos, monkeypatch):
    nombre = sistema.nombre_canal(datos)
    assert sistema.avisar(nombre, "mostrar") is False
    canal = sistema.Canal(nombre)
    assert canal.escuchar()
    recibidas = []
    canal.orden.connect(recibidas.append)
    monkeypatch.setenv("XDG_ACTIVATION_TOKEN", "vieja")
    # From another process, as it really happens.
    guion = ("import sys; from gestorpass.qt import sistema;"
             "sys.exit(0 if sistema.avisar(*sys.argv[1:]) else 5)")
    for orden, ficha in (("buscar", "ficha-1"), ("borrar-todo", "x"), ("mostrar", "")):
        otra = subprocess.Popen([sys.executable, "-c", guion, nombre, orden, ficha], cwd=RAIZ)
        assert esperar(lambda: otra.poll() is not None, 30000), "the second copy did not finish"
        assert otra.returncode == 0
    assert esperar(lambda: len(recibidas) == 2, 3000), recibidas
    assert recibidas == ["buscar", "mostrar"]            # anything unknown is ignored
    assert os.environ["XDG_ACTIVATION_TOKEN"] == "ficha-1"
    if os.name == "posix":
        assert os.stat(canal.servidor.fullServerName()).st_mode & 0o077 == 0
    canal.servidor.close()


@pytest.mark.skipif(os.name != "posix", reason="desktop files")
def test_arranque_con_la_sesion(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "con fig"))
    monkeypatch.setattr(sistema, "_orden_propia", lambda: ["/ruta con espacio/100%/p$y", "--oculto"])
    assert not sistema.arranca_solo()
    sistema.arrancar_solo(True)
    assert sistema.arranca_solo()
    texto = (tmp_path / "con fig/autostart/passvault.desktop").read_text(encoding="utf-8")
    assert 'Exec="/ruta con espacio/100%%/p\\\\$y" "--oculto"' in texto
    sistema.arrancar_solo(False)
    sistema.arrancar_solo(False)
    assert not sistema.arranca_solo()


def test_sin_red_en_el_codigo():
    """The invariant of CONTRIBUTING.md: the local channel is the only exception."""
    import ast
    prohibidos = {"socket", "requests", "httpx", "urllib.request", "http.client", "ssl", "random"}
    for archivo in Path(config.__file__).parent.rglob("*.py"):
        for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.Import):
                assert not prohibidos & {a.name for a in nodo.names}, archivo
            elif isinstance(nodo, ast.ImportFrom):
                assert nodo.module not in prohibidos, archivo
                if nodo.module and nodo.module.endswith("QtNetwork"):
                    assert archivo.name == "sistema.py"
                    assert {a.name for a in nodo.names} == {"QLocalServer", "QLocalSocket"}


# -------------------------------------------------------------------- 2FA codes
SECRETO = "JBSWY3DPEHPK3PXP"


@pytest.fixture
def con_codigo(residente, monkeypatch):
    from gestorpass import totp
    monkeypatch.setattr(totp.time, "time", lambda: 1_000_000_015.0)
    github = residente.boveda.buscar("git")[0]
    residente.boveda.actualizar(github.id, totp=SECRETO)
    residente.ventana.refrescar()
    residente.esperado = totp.leer(SECRETO).codigo()
    return residente


def test_el_panel_muestra_y_copia_el_codigo(con_codigo):
    ventana = con_codigo.ventana
    elegir(ventana, "GitHub")
    assert ventana.lbl_codigo.text().replace(" ", "") == con_codigo.esperado
    assert " 5 s" in ventana.lbl_restan.text() and ventana.reloj_totp.isActive()
    ventana.copiar_totp()
    assert QGuiApplication.clipboard().text() == con_codigo.esperado
    assert SECRETO not in " ".join(w.text() for w in ventana.panel.findChildren(QLabel))
    elegir(ventana, "zeta")
    assert not ventana.reloj_totp.isActive() and ventana.totp_visible is None
    ventana.copiar_totp()
    assert "no tiene código" in con_codigo.avisos[-1]


def test_al_bloquear_se_olvida_el_codigo(con_codigo):
    elegir(con_codigo.ventana, "GitHub")
    con_codigo.ventana.close()
    con_codigo.bloquear()
    assert con_codigo.ventana.totp_visible is None and not con_codigo.ventana.reloj_totp.isActive()


def test_la_busqueda_copia_el_codigo(con_codigo):
    con_codigo.buscar()
    busqueda = con_codigo.busqueda
    assert "Ctrl+Enter" in busqueda.pie.text()          # GitHub, the favorite, is first
    QTest.keyClick(busqueda.campo, Qt.Key_Down)
    assert "Ctrl+Enter" not in busqueda.pie.text()
    QTest.keyClick(busqueda.campo, Qt.Key_Return, Qt.ControlModifier)
    assert busqueda.isVisible()                         # nothing to copy: it stays
    QTest.keyClick(busqueda.campo, Qt.Key_Up)
    QTest.keyClick(busqueda.campo, Qt.Key_Return, Qt.ControlModifier)
    assert con_codigo.busqueda is None
    assert QGuiApplication.clipboard().text() == con_codigo.esperado


@pytest.mark.parametrize("boton, queda", [(QMessageBox.NoRole, SECRETO), (QMessageBox.YesRole, "")])
def test_quitar_la_clave_pide_confirmacion(con_codigo, boton, queda):
    errores = []

    def contestar(caja):
        next(b for b in caja.buttons() if caja.buttonRole(b) == boton).click()

    def editar(d):
        d.campo_totp.entrada.setText("123456")
        d.guardar()
        assert "corta" in d.lbl_error.text() and d.isVisible()
        d.campo_totp.entrada.clear()
        cuando(QMessageBox, contestar, errores)
        d.guardar()
        if d.isVisible():
            d.reject()

    cuando(dialogos.DialogoEntrada, editar, errores)
    con_codigo.editar_entrada(con_codigo.boveda.buscar("git")[0].id)
    assert not errores, errores
    assert con_codigo.boveda.buscar("git")[0].totp == queda


def test_editar_otra_cosa_no_toca_la_clave(con_codigo):
    errores = []

    def editar(d):
        assert con_codigo.esperado in d.lbl_totp.text().replace(" ", "")
        d.notas.setPlainText("nueva")
        d.guardar()

    cuando(dialogos.DialogoEntrada, editar, errores)
    con_codigo.editar_entrada(con_codigo.boveda.buscar("git")[0].id)
    entrada = con_codigo.boveda.buscar("git")[0]
    assert not errores and (entrada.totp, entrada.notas) == (SECRETO, "nueva")


# ------------------------------------------------------------------------ typing
@pytest.fixture
def escribe(residente, monkeypatch):
    monkeypatch.setattr(residente, "_puede_escribir", lambda: True)
    monkeypatch.setattr(qtapp, "ESPERA_FOCO", 0)
    residente.escrito = []
    monkeypatch.setattr(residente.escritor, "escribir", residente.escrito.append)
    return residente


@pytest.mark.parametrize("mayus", [False, True])
def test_escribir_espera_a_soltar_las_teclas(escribe, qt, mayus):
    escribe.ventana.close()
    escribe.buscar()
    campo = escribe.busqueda.campo
    QTest.keyClicks(campo, "git")
    teclas = Qt.AltModifier | (Qt.ShiftModifier if mayus else Qt.NoModifier)

    def tecla(tipo, cual, con=Qt.NoModifier):    # QTest would release Alt on its own
        QApplication.sendEvent(campo, QKeyEvent(tipo, cual, con))

    tecla(QEvent.KeyPress, Qt.Key_Return, teclas)
    tecla(QEvent.KeyRelease, Qt.Key_Return, teclas)
    assert escribe.busqueda.isVisible() and not escribe.escrito      # Alt is still down
    if mayus:
        tecla(QEvent.KeyRelease, Qt.Key_Meta, Qt.ShiftModifier)      # Alt, seen with Shift held
        assert escribe.busqueda.isVisible()
        tecla(QEvent.KeyRelease, Qt.Key_Shift)
    else:
        tecla(QEvent.KeyRelease, Qt.Key_Alt)
    assert escribe.busqueda is None
    assert esperar(lambda: escribe.escrito)
    letras = "".join("|" if t == 0xFF09 else chr(t) for t in escribe.escrito[0])
    assert letras == ("ghp_Secreto123!" if mayus else "octocat|ghp_Secreto123!")
    assert QGuiApplication.clipboard().text() == ""                  # it is not copied


def test_no_escribe_en_una_ventana_propia_ni_bloqueado(escribe, qt):
    github = escribe.boveda.buscar("git")[0]
    escribe.ventana.show()
    escribe.ventana.activateWindow()
    assert esperar(lambda: qt.focusWindow() is not None)
    escribe._escribir_ya([1])
    assert not escribe.escrito and "otro programa" in escribe.avisos[-1]
    escribe.ventana.close()
    escribe.escribir(github)
    escribe.bloquear()
    QTest.qWait(50)
    assert not escribe.escrito


def test_sin_permiso_de_escribir_no_se_ofrece(residente, monkeypatch):
    monkeypatch.setattr(residente, "_puede_escribir", lambda: False)
    residente.buscar()
    assert "Alt+Enter" not in residente.busqueda.pie.text()
    QTest.keyClick(residente.busqueda.campo, Qt.Key_Return, Qt.AltModifier)
    assert residente.busqueda.isVisible()


def test_no_exporta_si_se_bloqueo_eligiendo_archivo(ctl, datos, monkeypatch):
    destino = datos / "plano.csv"

    def elegir_mientras_bloquea(*_a, **_k):
        ctl.bloqueada = True
        return str(destino)

    monkeypatch.setattr(qtapp, "preguntar", lambda *_a, **_k: True)
    monkeypatch.setattr(qtapp, "elegir_archivo", elegir_mientras_bloquea)
    ctl.exportar("csv")
    assert not destino.exists()


# ----------------------------------------------------------------------- tools
def test_generador_entrega_la_contrasena(ctl):
    errores = []

    def usar(d):
        d.longitud.setValue(32)
        assert len(d.resultado.text()) == 32
        d.usar()

    cuando(dialogos.DialogoGenerador, usar, errores)
    nueva = dialogos.DialogoGenerador(ctl.ventana, ctl.prefs, elegir=True).pedir()
    assert not errores, errores
    assert len(nueva) == 32 and ctl.prefs["gen_longitud"] == 32


def test_ordenar_por_categorias(ctl):
    errores = []

    def asignar(d):
        d.solo_vacias.setChecked(True)
        d.tabla.selectAll()
        d.categoria.setCurrentText("Compras")
        d.asignar()
        d.guardar()

    cuando(dialogos.DialogoOrganizar, asignar, errores)
    ctl.organizar()
    assert not errores, errores
    assert {e.sitio: e.categoria for e in ctl.boveda.entradas}["zeta"] in ("Compras", "Tecnología")


def test_analisis_cuenta_debiles(ctl):
    errores, visto = [], {}

    def mirar(d):
        visto["filas"] = d.tabla.topLevelItemCount()
        d.reject()

    cuando(dialogos.DialogoAuditoria, mirar, errores)
    ctl.abrir_auditoria()
    assert not errores and visto["filas"] >= 1


def test_cambiar_idioma_rehace_la_ventana(ctl):
    errores = []

    def ingles(d):
        d.idioma.setCurrentIndex(d.idioma.findData("en"))
        d.guardar()

    anterior = ctl.ventana
    anterior.busqueda.setText("git")
    cuando(dialogos.DialogoAjustes, ingles, errores)
    ctl.abrir_ajustes()
    assert not errores, errores
    assert ctl.ventana is not anterior and ctl.ventana.busqueda.text() == "git"
    assert ctl.ventana.menuBar().actions()[0].text() == "File"
    assert config.cargar_preferencias()["idioma"] == "en"
    i18n.set_idioma("es")


def test_menu_de_idioma(ctl):
    def opciones():
        menu = next(a.menu() for a in ctl.ventana.menuBar().actions() if a.text() == "Idioma / Language")
        return {a.text(): a for a in menu.actions()}

    assert [t for t, a in opciones().items() if a.isChecked()] == ["Español"]
    opciones()["English"].trigger()
    assert ctl.ventana.menuBar().actions()[0].text() == "File"
    assert [t for t, a in opciones().items() if a.isChecked()] == ["English"]
    assert config.cargar_preferencias()["idioma"] == "en"
    opciones()["Español"].trigger()
    assert ctl.ventana.menuBar().actions()[0].text() == "Archivo"
    assert config.cargar_preferencias()["idioma"] == "es"


def test_el_tema_cambia_los_colores_y_vuelve(qt):
    del_sistema = qt.palette().window().color()
    comun.aplicar_tema("claro")
    assert qt.palette().window().color().lightness() > 200
    comun.aplicar_tema("oscuro")
    assert qt.palette().window().color().lightness() < 50
    comun.aplicar_tema("sistema")
    assert qt.palette().window().color() == del_sistema


def test_comprobar_no_toca_los_datos(qt, monkeypatch):
    def prohibido():
        raise AssertionError("no debe buscar la bóveda")
    monkeypatch.setattr(config, "directorio_datos", prohibido)
    assert qtapp.comprobar(qt) == 0
