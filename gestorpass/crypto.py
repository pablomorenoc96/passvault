"""Cifrado de la bóveda: Argon2id (o scrypt) + AES-256-GCM.

La contraseña maestra nunca se guarda en ningún lado. De ella se deriva una
llave de 32 bytes con un KDF lento y con sal aleatoria; esa llave cifra el JSON
completo de la bóveda. Si la contraseña es incorrecta, el tag de autenticación
de GCM no válida y se levanta ``ContrasenaIncorrecta``.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import unicodedata

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .i18n import L

try:  # argon2-cffi es la opción preferida (más resistente a GPU/ASIC).
    from argon2.low_level import Type as _Argon2Type
    from argon2.low_level import hash_secret_raw as _argon2_raw

    HAY_ARGON2 = True
except ImportError:  # pragma: no cover - depende del entorno
    HAY_ARGON2 = False

FORMATO_VERSION = 1
LONGITUD_LLAVE = 32   # AES-256
LONGITUD_SAL = 16
LONGITUD_NONCE = 12   # recomendado para GCM

# Parámetros Argon2id muy por encima del mínimo recomendado por OWASP.
# Cuesta ~0.25 s por intento en un equipo moderno: imperceptible al abrir la
# bóveda, carísimo para quien intente millones de contraseñas por fuerza bruta.
ARGON2_MEMORIA_KIB = 262144   # 256 MiB
ARGON2_ITERACIONES = 4
ARGON2_PARALELISMO = 4

# Parámetros scrypt para el respaldo si no hay argon2-cffi.
SCRYPT_N = 2 ** 16
SCRYPT_R = 8
SCRYPT_P = 1


class ErrorBoveda(Exception):
    """Error genérico al leer o escribir la bóveda."""


class ContrasenaIncorrecta(ErrorBoveda):
    """La contraseña maestra no descifra la bóveda."""


class BovedaCorrupta(ErrorBoveda):
    """El archivo existe pero no tiene un formato válido."""


class FormatoMasNuevo(ErrorBoveda):
    """La escribió una versión posterior. No está dañada y no se toca."""


def _b64e(datos: bytes) -> str:
    return base64.b64encode(datos).decode("ascii")


def _b64d(texto: str) -> bytes:
    return base64.b64decode(texto.encode("ascii"))


def _normalizar_secreto(texto: str) -> bytes:
    """Normaliza canónicamente a NFC para garantizar interoperabilidad entre teclados y OS."""
    return unicodedata.normalize("NFC", texto).encode("utf-8")


def _derivar_llave(contrasena: str, sal: bytes, kdf: dict) -> bytes:
    algoritmo = kdf.get("algo", "argon2id")
    secreto = _normalizar_secreto(contrasena)

    if algoritmo == "argon2id":
        if not HAY_ARGON2:
            raise ErrorBoveda(
                L("Esta bóveda usa Argon2id pero falta el paquete 'argon2-cffi'.\n"
                  "Instálalo con:  pip install argon2-cffi",
                  "This vault uses Argon2id but the 'argon2-cffi' package is missing.\n"
                  "Install it with:  pip install argon2-cffi")
            )
        return _argon2_raw(
            secret=secreto,
            salt=sal,
            time_cost=int(kdf.get("iteraciones", ARGON2_ITERACIONES)),
            memory_cost=int(kdf.get("memoria_kib", ARGON2_MEMORIA_KIB)),
            parallelism=int(kdf.get("paralelismo", ARGON2_PARALELISMO)),
            hash_len=LONGITUD_LLAVE,
            type=_Argon2Type.ID,
        )

    if algoritmo == "scrypt":
        return Scrypt(
            salt=sal,
            length=LONGITUD_LLAVE,
            n=int(kdf.get("n", SCRYPT_N)),
            r=int(kdf.get("r", SCRYPT_R)),
            p=int(kdf.get("p", SCRYPT_P)),
        ).derive(secreto)

    raise BovedaCorrupta(L("KDF desconocido: ", "Unknown KDF: ") + repr(algoritmo))


def _suma(aad: bytes, cifrado: bytes) -> str:
    return hashlib.sha256(aad + cifrado).hexdigest()


def parametros_kdf() -> dict:
    """Parámetros del KDF que se usaran para una bóveda nueva."""
    if HAY_ARGON2:
        return {
            "algo": "argon2id",
            "memoria_kib": ARGON2_MEMORIA_KIB,
            "iteraciones": ARGON2_ITERACIONES,
            "paralelismo": ARGON2_PARALELISMO,
        }
    return {"algo": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P}


def cifrar(datos: dict, contrasena: str, kdf: dict | None = None) -> bytes:
    """Serializa ``datos`` a JSON y devuelve el archivo de bóveda completo."""
    kdf = kdf or parametros_kdf()
    sal = secrets.token_bytes(LONGITUD_SAL)
    nonce = secrets.token_bytes(LONGITUD_NONCE)

    llave = _derivar_llave(contrasena, sal, kdf)
    payload = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    # La cabecera va como "additional authenticated data": si alguien la
    # manipula (por ejemplo para bajar los parámetros del KDF), GCM lo detecta.
    cabecera = {
        "formato": FORMATO_VERSION,
        "cifrado": "AES-256-GCM",
        "kdf": kdf,
        "sal": _b64e(sal),
        "nonce": _b64e(nonce),
    }
    aad = json.dumps(cabecera, sort_keys=True, separators=(",", ":")).encode("utf-8")
    cifrado = AESGCM(llave).encrypt(nonce, payload, aad)

    archivo = dict(cabecera)
    archivo["datos"] = _b64e(cifrado)
    # No aporta seguridad (eso lo hace GCM): solo distingue un archivo dañado de
    # una contraseña incorrecta, que para GCM son el mismo error.
    archivo["suma"] = _suma(aad, cifrado)
    return json.dumps(archivo, indent=1).encode("utf-8")


def descifrar(contenido: bytes, contrasena: str) -> tuple[dict, dict]:
    """Devuelve ``(datos, kdf)`` a partir del contenido del archivo de bóveda."""
    try:
        archivo = json.loads(contenido.decode("utf-8"))
        kdf = archivo["kdf"]
        sal = _b64d(archivo["sal"])
        nonce = _b64d(archivo["nonce"])
        cifrado = _b64d(archivo["datos"])
        cabecera = {k: archivo[k] for k in ("formato", "cifrado", "kdf", "sal", "nonce")}
        suma = archivo.get("suma")   # las bóvedas de la 2.0 no la llevan
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise BovedaCorrupta(L("El archivo de bóveda no es válido: ",
                               "The vault file is not valid: ") + str(exc)) from exc

    formato = cabecera["formato"]
    if isinstance(formato, int) and formato > FORMATO_VERSION:
        raise FormatoMasNuevo(L("Esta bóveda la guardó una versión más nueva de PassVault. "
                                "Actualiza el programa para abrirla.",
                                "This vault was saved by a newer version of PassVault. "
                                "Update the program to open it."))

    aad = json.dumps(cabecera, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if suma is not None and suma != _suma(aad, cifrado):
        raise BovedaCorrupta(L("El archivo de bóveda está dañado: la suma no coincide.",
                               "The vault file is damaged: the checksum does not match."))

    llave = _derivar_llave(contrasena, sal, kdf)
    try:
        payload = AESGCM(llave).decrypt(nonce, cifrado, aad)
    except InvalidTag as exc:
        raise ContrasenaIncorrecta(L("Contraseña maestra incorrecta.",
                                     "Wrong master password.")) from exc

    try:
        return json.loads(payload.decode("utf-8")), kdf
    except ValueError as exc:  # pragma: no cover - solo si el JSON interno se dana
        raise BovedaCorrupta(L("Contenido descifrado ilegible: ",
                               "The decrypted content cannot be read: ") + str(exc)) from exc


def escribir_privado(destino, contenido: bytes) -> None:
    """Escribe de forma atómica un archivo que solo puede leer su dueño."""
    destino = str(destino)
    temporal = destino + ".tmp"
    banderas = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    if os.path.exists(temporal):
        os.remove(temporal)   # uno viejo conservaría sus permisos
    fd = os.open(temporal, banderas, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(contenido)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporal, destino)
    except OSError:
        try:
            os.remove(temporal)
        except OSError:
            pass
        raise
    _sincronizar_carpeta(os.path.dirname(os.path.abspath(destino)))


def _sincronizar_carpeta(carpeta: str) -> None:
    """Asegura en disco el cambio de nombre. Windows no lo permite ni lo necesita."""
    if os.name != "posix":
        return
    try:
        fd = os.open(carpeta, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def escribir_atomico(ruta, contenido: bytes) -> None:
    """Reemplaza la bóveda de forma atómica, conservando la anterior en ``.bak``.

    El respaldo se copia en vez de renombrarse: así ``ruta`` existe en todo
    momento, aunque el equipo se apague a la mitad.
    """
    ruta = str(ruta)
    if os.path.exists(ruta):
        try:
            with open(ruta, "rb") as fh:
                anterior = fh.read()
            escribir_privado(ruta + ".bak", anterior)
        except OSError:
            pass  # Si el respaldo falla, igual seguimos con el reemplazo.
    escribir_privado(ruta, contenido)
