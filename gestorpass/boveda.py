"""Modelo de datos de la bóveda: entradas, CRUD, importación y exportación."""
from __future__ import annotations

import csv
import io
import os
import re
import secrets
import unicodedata
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from . import crypto
# Se re-exportan para que quien use la bóveda no tenga que importar crypto.
from .crypto import BovedaCorrupta, ContrasenaIncorrecta, ErrorBoveda
from .i18n import L

__all__ = ["Boveda", "Entrada", "ErrorBoveda", "ContrasenaIncorrecta",
           "BovedaCorrupta", "buscar_excel_para_migrar"]

MAX_HISTORIAL = 10
CARPETA_COPIAS = "copias"
MAX_COPIAS = 60          # días con cambios que se conservan
CAMPOS_EXPORT = ["Sitio", "Usuario", "Contraseña", "URL", "Categoría", "Notas",
                 "Creado", "Modificado", "TOTP"]
CAMPOS_KEEPASSXC = ["Group", "Title", "Username", "Password", "URL", "Notes", "TOTP"]


def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _texto(valor) -> str:
    if valor is None:
        return ""
    texto = str(valor).strip()
    return "" if texto.lower() == "nan" else texto


def ruta_respaldo(ruta) -> Path:
    return Path(str(ruta) + ".bak")


_DOMINIO = re.compile(r"(localhost|\d{1,3}(\.\d{1,3}){3}|[\w-]+(\.[\w-]+)*\.[^\W\d_]{2,})(:\d+)?([/?#]\S*)?", re.IGNORECASE)


def _parece_url(texto: str) -> bool:
    return bool(re.fullmatch(r"[a-z][a-z0-9+.-]*://\S+", texto, re.IGNORECASE)
                or _DOMINIO.fullmatch(texto))


def _dominio(url: str) -> str:
    """``https://www.ejemplo.com:8080/ruta`` -> ``ejemplo.com``."""
    sin_esquema = re.sub(r"^[a-z][a-z0-9+.-]*://", "", url.strip(), flags=re.IGNORECASE)
    anfitrion = re.split(r"[/?#]", sin_esquema, maxsplit=1)[0].rsplit("@", 1)[-1]
    anfitrion = re.sub(r":\d+$", "", anfitrion).lower()
    return anfitrion[4:] if anfitrion.startswith("www.") else anfitrion


def _escribir_csv(ruta, encabezado: list[str], filas: list[list[str]], codificacion: str) -> None:
    memoria = io.StringIO(newline="")
    escritor = csv.writer(memoria)
    escritor.writerow(encabezado)
    escritor.writerows(filas)
    crypto.escribir_privado(ruta, memoria.getvalue().encode(codificacion))


@dataclass
class Entrada:
    sitio: str = ""
    usuario: str = ""
    contrasena: str = ""
    url: str = ""
    categoria: str = ""
    notas: str = ""
    favorito: bool = False
    totp: str = ""   # clave o enlace otpauth://, como se pegó
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    creado: str = field(default_factory=_ahora)
    modificado: str = field(default_factory=_ahora)
    historial: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)   # campos de versiones posteriores

    @classmethod
    def desde_dict(cls, datos: dict) -> "Entrada":
        conocidos = {f for f in cls.__dataclass_fields__} - {"extra"}
        limpio = {k: v for k, v in datos.items() if k in conocidos}
        entrada = cls(**limpio)
        entrada.extra = {k: v for k, v in datos.items() if k not in conocidos}
        entrada.favorito = bool(entrada.favorito)
        entrada.totp = str(entrada.totp or "")
        if not isinstance(entrada.historial, list):
            entrada.historial = []
        return entrada

    def como_dict(self) -> dict:
        datos = asdict(self)
        extra = datos.pop("extra")
        return {**extra, **datos}

    def coincide(self, texto: str) -> bool:
        texto = texto.lower()
        return any(texto in campo.lower() for campo in
                   (self.sitio, self.usuario, self.url, self.categoria, self.notas))


class Boveda:
    """Bóveda cifrada en memoria, respaldada por un único archivo en disco."""

    def __init__(self, ruta: Path, contrasena: str, datos: dict | None = None,
                 kdf: dict | None = None):
        self.ruta = Path(ruta)
        self._contrasena = contrasena
        self._kdf = kdf or crypto.parametros_kdf()
        datos = datos or {}
        self.entradas: list[Entrada] = [
            Entrada.desde_dict(item) for item in datos.get("entradas", [])
        ]
        self.creada = datos.get("creada", _ahora())
        # Lo que añada una versión posterior se conserva tal cual al guardar.
        self._extra = {k: v for k, v in datos.items()
                       if k not in ("creada", "modificada", "entradas")}
        self.recuperada = False              # se abrió desde el respaldo
        self.cerrada = False                 # bloqueada: sin datos en memoria
        self.lineas_dudosas: list[int] = []  # de la última carga masiva

    # ---------------------------------------------------------------- ciclo de vida
    @classmethod
    def crear(cls, ruta: Path, contrasena: str) -> "Boveda":
        ruta = Path(ruta)
        if ruta.exists():
            raise ErrorBoveda(L("Ya existe una bóveda en ", "There is already a vault in ") + str(ruta))
        if ruta_respaldo(ruta).exists():
            # Crear otra encima acabaría sobrescribiendo el respaldo.
            raise ErrorBoveda(L("Hay un respaldo de otra bóveda en ",
                                "There is a backup of another vault in ") + str(ruta_respaldo(ruta)))
        boveda = cls(ruta, contrasena)
        boveda.guardar()
        return boveda

    @classmethod
    def abrir(cls, ruta: Path, contrasena: str) -> "Boveda":
        ruta = Path(ruta)
        try:
            datos, kdf = crypto.descifrar(ruta.read_bytes(), contrasena)
            return cls(ruta, contrasena, datos, kdf)
        except ContrasenaIncorrecta:
            raise
        except (BovedaCorrupta, FileNotFoundError) as exc:
            principal = exc
        except OSError as exc:
            # Un fallo de lectura no prueba que el archivo esté dañado: no se toca.
            raise ErrorBoveda(L("No se pudo leer la bóveda: ",
                                "Could not read the vault: ") + str(exc)) from exc

        respaldo = ruta_respaldo(ruta)
        try:
            datos, kdf = crypto.descifrar(respaldo.read_bytes(), contrasena)
        except ContrasenaIncorrecta:
            raise
        except (BovedaCorrupta, OSError):
            raise ErrorBoveda(L("No se pudo leer la bóveda: ",
                                "Could not read the vault: ") + str(principal)) from principal

        boveda = cls(ruta, contrasena, datos, kdf)
        if ruta.exists():
            # Se aparta en vez de borrarse, por si algún día se puede rescatar algo.
            marca = datetime.now().strftime("%Y%m%d-%H%M%S")
            try:
                os.replace(ruta, f"{ruta}.danada-{marca}")
            except OSError as exc:
                raise ErrorBoveda(L("No se pudo apartar la bóveda dañada: ",
                                    "Could not set the damaged vault aside: ") + str(exc)) from exc
        boveda.guardar()
        boveda.recuperada = True
        return boveda

    def cerrar(self) -> None:
        """Suelta los datos descifrados al bloquear. ``reabrir`` los lee del disco.

        El objeto es el mismo para que un formulario a medias siga sirviendo.
        """
        self.cerrada = True
        self.entradas, self._extra, self._contrasena = [], {}, None

    def reabrir(self, contrasena: str) -> None:
        nueva = Boveda.abrir(self.ruta, contrasena)
        for campo in ("entradas", "_extra", "_contrasena", "_kdf", "creada", "recuperada"):
            setattr(self, campo, getattr(nueva, campo))
        self.cerrada = False

    def _exigir_abierta(self) -> None:
        # Guardar cerrada escribiría una bóveda vacía encima de la buena.
        if self.cerrada:
            raise ErrorBoveda(L("La bóveda está bloqueada", "The vault is locked"))

    def guardar(self) -> None:
        self._exigir_abierta()
        datos = {
            **self._extra,
            "creada": self.creada,
            "modificada": _ahora(),
            "entradas": [e.como_dict() for e in self.entradas],
        }
        contenido = crypto.cifrar(datos, self._contrasena, self._kdf)
        self._copia_del_dia()
        try:
            crypto.escribir_atomico(self.ruta, contenido)
        except OSError as exc:
            raise ErrorBoveda(L("No se pudo guardar la bóveda: ",
                                "Could not save the vault: ") + str(exc)) from exc

    def carpeta_copias(self) -> Path:
        return self.ruta.parent / CARPETA_COPIAS

    def _copia_del_dia(self) -> None:
        """Antes del primer cambio de cada día se aparta la bóveda como estaba.

        ``.bak`` solo conserva la versión anterior: tras dos guardados ya no
        sirve para recuperar algo borrado por error.
        """
        destino = self.carpeta_copias() / f"{self.ruta.stem}-{datetime.now():%Y-%m-%d}.dat"
        try:
            if destino.exists() or not self.ruta.exists():
                return
            destino.parent.mkdir(mode=0o700, exist_ok=True)
            crypto.escribir_privado(destino, self.ruta.read_bytes())
            for vieja in sorted(destino.parent.glob(f"{self.ruta.stem}-*.dat"))[:-MAX_COPIAS]:
                vieja.unlink()
        except OSError:
            pass  # Una copia que falla no debe impedir guardar el cambio.

    @contextmanager
    def _cambio(self):
        """Si no se puede guardar, la memoria vuelve a quedar igual que el disco."""
        self._exigir_abierta()
        previas = [e.como_dict() for e in self.entradas]
        try:
            yield
            self.guardar()
        except Exception:
            self.entradas = [Entrada.desde_dict(d) for d in previas]
            raise

    def cambiar_maestra(self, nueva: str) -> None:
        self._exigir_abierta()
        anterior = self._contrasena, self._kdf
        self._contrasena = nueva
        self._kdf = crypto.parametros_kdf()
        try:
            self.guardar()
        except Exception:
            self._contrasena, self._kdf = anterior
            raise
        # Se guarda otra vez para que el respaldo tampoco abra con la anterior.
        try:
            self.guardar()
        except ErrorBoveda:
            pass  # La bóveda ya cambió; el respaldo se renovará al siguiente guardado.

    def verificar_maestra(self, contrasena: str) -> bool:
        if self._contrasena is None:
            return False
        c1 = unicodedata.normalize("NFC", contrasena).encode("utf-8")
        c2 = unicodedata.normalize("NFC", self._contrasena).encode("utf-8")
        return secrets.compare_digest(c1, c2)

    # ---------------------------------------------------------------------- CRUD
    def obtener(self, id_entrada: str) -> Entrada | None:
        return next((e for e in self.entradas if e.id == id_entrada), None)

    def agregar(self, entrada: Entrada) -> Entrada:
        entrada.creado = entrada.modificado = _ahora()
        with self._cambio():
            self.entradas.append(entrada)
        return entrada

    def actualizar(self, id_entrada: str, **campos) -> Entrada:
        entrada = self.obtener(id_entrada)
        if entrada is None:
            raise ErrorBoveda(L("La entrada ya no existe.", "The account no longer exists."))

        nueva_pass = campos.get("contrasena")
        with self._cambio():
            if nueva_pass is not None and nueva_pass != entrada.contrasena and entrada.contrasena:
                entrada.historial.append({"contrasena": entrada.contrasena,
                                          "fecha": entrada.modificado})
                del entrada.historial[:-MAX_HISTORIAL]

            for clave, valor in campos.items():
                if hasattr(entrada, clave) and clave not in ("id", "creado", "historial", "extra"):
                    setattr(entrada, clave, valor)
            entrada.modificado = _ahora()
        return entrada

    def asignar_categorias(self, cambios: dict[str, str]) -> int:
        """``{id: categoría}``. Todo se guarda de una vez; solo cambia la categoría."""
        pendientes = [(e, cambios[e.id].strip()) for e in self.entradas
                      if e.id in cambios and cambios[e.id].strip() != e.categoria]
        if pendientes:
            with self._cambio():
                for entrada, categoria in pendientes:
                    entrada.categoria = categoria
                    entrada.modificado = _ahora()
        return len(pendientes)

    def eliminar(self, ids: list[str]) -> int:
        objetivo = set(ids)
        quedan = [e for e in self.entradas if e.id not in objetivo]
        borradas = len(self.entradas) - len(quedan)
        if borradas:
            with self._cambio():
                self.entradas = quedan
        return borradas

    def duplicar(self, id_entrada: str) -> Entrada | None:
        original = self.obtener(id_entrada)
        if original is None:
            return None
        copia = Entrada.desde_dict(original.como_dict())
        copia.id = uuid.uuid4().hex
        copia.sitio = f"{original.sitio} " + L("(copia)", "(copy)")
        copia.historial = []
        return self.agregar(copia)

    # ------------------------------------------------------------------ consultas
    def filtrar(self, texto: str = "", categoria: str | None = None,
                solo_favoritos: bool = False) -> list[Entrada]:
        resultado = self.entradas
        if solo_favoritos:
            resultado = [e for e in resultado if e.favorito]
        if categoria:
            resultado = [e for e in resultado if (e.categoria or "Sin categoría") == categoria]
        if texto:
            resultado = [e for e in resultado if e.coincide(texto)]
        return resultado

    def buscar(self, texto: str = "") -> list[Entrada]:
        """``filtrar`` con lo más probable primero: el nombre que empieza así."""
        texto = texto.strip().lower()

        def peso(e: Entrada) -> tuple:
            sitio = e.sitio.lower()
            lugar = (0 if sitio.startswith(texto) else 1 if texto in sitio
                     else 2 if texto in f"{e.usuario}\n{e.url}".lower() else 3)
            return lugar, not e.favorito, sitio

        return sorted(self.filtrar(texto), key=peso)

    def categorias(self) -> list[str]:
        vistos = {e.categoria.strip() for e in self.entradas if e.categoria.strip()}
        return sorted(vistos, key=str.lower)

    def contrasenas_repetidas(self) -> dict[str, list[Entrada]]:
        por_clave: dict[str, list[Entrada]] = {}
        for entrada in self.entradas:
            if entrada.contrasena:
                por_clave.setdefault(entrada.contrasena, []).append(entrada)
        return {k: v for k, v in por_clave.items() if len(v) > 1}

    # --------------------------------------------------------------- importación
    def _agregar_lote(self, filas: list[dict], omitir_duplicados: bool = True) -> tuple[int, int]:
        """Agrega varias entradas de una sola vez. Devuelve (agregadas, omitidas)."""
        existentes = {(e.sitio.lower(), e.usuario.lower(), e.contrasena): e
                      for e in self.entradas}
        sin_codigo: list[tuple[Entrada, str]] = []
        nuevas: list[Entrada] = []
        omitidas = 0

        for fila in filas:
            entrada = Entrada(
                sitio=_texto(fila.get("sitio")),
                usuario=_texto(fila.get("usuario")),
                contrasena=str(fila.get("contrasena") or ""),
                url=_texto(fila.get("url")),
                categoria=_texto(fila.get("categoria")),
                notas=str(fila.get("notas") or ""),
                totp=_texto(fila.get("totp")),
            )
            if not entrada.sitio:   # Firefox y Zen exportan sin nombre
                entrada.sitio = _dominio(entrada.url)
            if not entrada.sitio and not entrada.usuario:
                omitidas += 1
                continue
            clave = (entrada.sitio.lower(), entrada.usuario.lower(), entrada.contrasena)
            if omitir_duplicados and clave in existentes:
                # Descartarla sin más perdería una clave TOTP que aquí falta.
                if entrada.totp and not existentes[clave].totp:
                    sin_codigo.append((existentes[clave], entrada.totp))
                omitidas += 1
                continue
            existentes.setdefault(clave, entrada)
            nuevas.append(entrada)

        if nuevas or sin_codigo:
            with self._cambio():
                self.entradas.extend(nuevas)
                for entrada, clave_totp in sin_codigo:
                    entrada.totp = clave_totp
                    entrada.modificado = _ahora()
        return len(nuevas), omitidas

    def importar_texto(self, texto: str, separador: str = ",",
                       omitir_duplicados: bool = True) -> tuple[int, int]:
        """Importa líneas con formato ``Sitio<sep>Usuario<sep>Contraseña[<sep>URL...]``.

        Una contraseña que contenga el separador va entre comillas. Si una línea
        trae campos de más, no se adivina dónde se cortó: se omite y su número
        queda en ``lineas_dudosas``.
        """
        filas = []
        self.lineas_dudosas = []
        errores = 0
        for numero, linea in enumerate(texto.splitlines(), 1):
            linea = linea.strip()
            if not linea:
                continue
            try:
                partes = [p.strip() for p in next(csv.reader(
                    [linea], delimiter=separador, skipinitialspace=True, strict=True))]
            except csv.Error:   # comillas sin cerrar
                self.lineas_dudosas.append(numero)
                errores += 1
                continue
            if len(partes) < 2:
                errores += 1
                continue
            if len(partes) > 5 or (len(partes) > 3 and partes[3] and not _parece_url(partes[3])):
                self.lineas_dudosas.append(numero)
                errores += 1
                continue
            partes += [""] * (5 - len(partes))
            filas.append({"sitio": partes[0], "usuario": partes[1],
                          "contrasena": partes[2], "url": partes[3],
                          "categoria": partes[4]})
        agregadas, omitidas = self._agregar_lote(filas, omitir_duplicados)
        return agregadas, omitidas + errores

    def importar_excel(self, ruta, omitir_duplicados: bool = True) -> tuple[int, int]:
        from openpyxl import load_workbook

        libro = load_workbook(ruta, read_only=True, data_only=True)
        hoja = libro.active
        filas_iter = hoja.iter_rows(values_only=True)
        try:
            encabezado = next(filas_iter)
        except StopIteration:
            libro.close()
            return 0, 0

        indices = _mapear_columnas([_texto(c) for c in encabezado])
        filas = []
        if not indices:
            # Sin encabezado reconocible: se asumen las 3 primeras columnas.
            indices = {"sitio": 0, "usuario": 1, "contrasena": 2}
            filas.append(_fila_a_dict(encabezado, indices))

        for cruda in filas_iter:
            filas.append(_fila_a_dict(cruda, indices))
        libro.close()
        return self._agregar_lote(filas, omitir_duplicados)

    def importar_csv(self, ruta, omitir_duplicados: bool = True) -> tuple[int, int]:
        with open(ruta, "r", encoding="utf-8-sig", newline="") as fh:
            muestra = fh.read(4096)
            fh.seek(0)
            try:
                dialecto = csv.Sniffer().sniff(muestra, delimiters=",;\t")
                dialecto.quotechar = '"'
            except csv.Error:
                dialecto = csv.excel
            lector = csv.reader(fh, dialecto)
            todas = [list(f) for f in lector]

        if not todas:
            return 0, 0

        indices = _mapear_columnas([_texto(c) for c in todas[0]])
        cuerpo = todas[1:]
        if not indices:
            indices = {"sitio": 0, "usuario": 1, "contrasena": 2}
            cuerpo = todas
        filas = [_fila_a_dict(f, indices) for f in cuerpo]
        return self._agregar_lote(filas, omitir_duplicados)

    # --------------------------------------------------------------- exportación
    def exportar_excel(self, ruta) -> int:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill

        libro = Workbook()
        hoja = libro.active
        hoja.title = "Contraseñas"
        hoja.append(CAMPOS_EXPORT)

        relleno = PatternFill("solid", fgColor="1F3A5F")
        for celda in hoja[1]:
            celda.font = Font(bold=True, color="FFFFFF")
            celda.fill = relleno
            celda.alignment = Alignment(horizontal="center")

        for e in sorted(self.entradas, key=lambda x: x.sitio.lower()):
            hoja.append([_sanitizar_formula(e.sitio),
                         _sanitizar_formula(e.usuario),
                         _sanitizar_formula(e.contrasena),
                         _sanitizar_formula(e.url),
                         _sanitizar_formula(e.categoria),
                         _sanitizar_formula(e.notas),
                         e.creado, e.modificado, _sanitizar_formula(e.totp)])

        for columna, ancho in zip("ABCDEFGHI", (28, 32, 26, 30, 18, 40, 20, 20, 40)):
            hoja.column_dimensions[columna].width = ancho
        hoja.freeze_panes = "A2"

        memoria = io.BytesIO()
        libro.save(memoria)
        crypto.escribir_privado(ruta, memoria.getvalue())
        return len(self.entradas)

    def exportar_csv(self, ruta) -> int:
        filas = [[_sanitizar_formula(e.sitio), _sanitizar_formula(e.usuario),
                  _sanitizar_formula(e.contrasena), _sanitizar_formula(e.url),
                  _sanitizar_formula(e.categoria), _sanitizar_formula(e.notas),
                  e.creado, e.modificado, _sanitizar_formula(e.totp)] for e in self._por_sitio()]
        _escribir_csv(ruta, CAMPOS_EXPORT, filas, "utf-8-sig")
        return len(filas)

    def exportar_keepassxc(self, ruta) -> int:
        """CSV con las columnas de KeePassXC.

        Aquí no se neutralizan fórmulas: el archivo lo lee KeePassXC y no una
        hoja de cálculo, y el apóstrofo quedaría dentro de la contraseña.
        """
        filas = [[e.categoria, e.sitio, e.usuario, e.contrasena, e.url, e.notas, e.totp]
                 for e in self._por_sitio()]
        _escribir_csv(ruta, CAMPOS_KEEPASSXC, filas, "utf-8")
        return len(filas)

    def _por_sitio(self) -> list[Entrada]:
        return sorted(self.entradas, key=lambda x: x.sitio.lower())


# ------------------------------------------------------------------- utilidades
ALIAS_COLUMNAS = {
    "sitio": ("sitio", "site", "sitio web", "nombre", "name", "title", "titulo",
              "servicio", "cuenta", "aplicacion", "app"),
    "usuario": ("usuario", "user", "username", "correo", "email", "e-mail",
                "login", "user name"),
    "contrasena": ("contrasena", "contraseña", "password", "pass", "clave",
                   "pwd", "secret"),
    "url": ("url", "web", "link", "enlace", "direccion", "website"),
    "categoria": ("categoria", "categoría", "grupo", "carpeta", "folder",
                  "group", "type", "tipo"),
    "notas": ("notas", "nota", "note", "notes", "comentario", "comments",
              "observaciones"),
    "totp": ("totp", "otp", "otpauth", "2fa", "login_totp"),
}


def _normalizar(texto: str) -> str:
    tabla = str.maketrans("áéíóúÁÉÍÓÚñÑ", "aeiouAEIOUnN")
    return texto.translate(tabla).strip().lower()


def _mapear_columnas(encabezado: list[str]) -> dict[str, int]:
    indices: dict[str, int] = {}
    for posicion, titulo in enumerate(encabezado):
        limpio = _normalizar(titulo)
        for campo, alias in ALIAS_COLUMNAS.items():
            if campo in indices:
                continue
            if limpio in (_normalizar(a) for a in alias):
                indices[campo] = posicion
                break
    # Se exige al menos sitio o usuario para considerarlo un encabezado real.
    return indices if ("sitio" in indices or "usuario" in indices) else {}


def _sanitizar_formula(valor: str) -> str:
    """Previene Formula Injection / CSV Injection (CWE-1236) en hojas de cálculo.
    Si una celda inicia con =, +, -, @, \\t o \\r, se neutraliza con un apóstrofo (')
    para que Excel o Calc lo traten como texto literal seguro."""
    if not valor:
        return ""
    val_str = str(valor)
    if val_str and val_str[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + val_str
    return val_str


def _desanitizar_formula(valor: str) -> str:
    """Restaura el valor original si fue protegido previamente con apóstrofo."""
    if valor and valor.startswith("'") and len(valor) > 1 and valor[1] in ("=", "+", "-", "@", "\t", "\r"):
        return valor[1:]
    return valor


def _fila_a_dict(fila, indices: dict[str, int]) -> dict:
    resultado = {}
    for campo, posicion in indices.items():
        try:
            val = fila[posicion]
            if campo == "contrasena":
                # Los espacios de una contraseña son parte de ella.
                if isinstance(val, float) and val.is_integer():
                    val = int(val)   # Excel guarda 1234 como 1234.0
                texto = "" if val is None else str(val)
            else:
                texto = _texto(val)
            resultado[campo] = _desanitizar_formula(texto)
        except (IndexError, TypeError):
            resultado[campo] = ""
    return resultado


def buscar_excel_para_migrar() -> list[Path]:
    """Excels en texto plano junto al programa, candidatos a importarse."""
    from .config import directorio_app

    carpeta = directorio_app()
    candidatos = []
    for nombre in ("mis_contrasenas.xlsx", "contrasenas_organizadas.xlsx"):
        ruta = carpeta / nombre
        if ruta.exists() and os.path.getsize(ruta) > 0:
            candidatos.append(ruta)
    return candidatos
