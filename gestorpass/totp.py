"""Time-based one-time codes (RFC 6238), with the standard library only.

The key is stored as it was pasted: a base32 text or an ``otpauth://`` link.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

from .i18n import L

ALGORITMOS = {"SHA1": hashlib.sha1, "SHA256": hashlib.sha256, "SHA512": hashlib.sha512}
MINIMO_LETRAS = 10   # shorter than any real key: probably a code was pasted


class ErrorTotp(ValueError):
    """The text is not a usable key."""


@dataclass(frozen=True)
class Totp:
    secreto: bytes = field(repr=False)
    digitos: int = 6
    periodo: int = 30
    algoritmo: str = "SHA1"

    def codigo(self, momento: float | None = None) -> str:
        cuenta = int(time.time() if momento is None else momento) // self.periodo
        firma = hmac.digest(self.secreto, cuenta.to_bytes(8, "big"), ALGORITMOS[self.algoritmo])
        inicio = firma[-1] & 0x0F
        numero = int.from_bytes(firma[inicio:inicio + 4], "big") & 0x7FFFFFFF
        return str(numero % 10 ** self.digitos).zfill(self.digitos)

    def restan(self, momento: float | None = None) -> int:
        """Seconds until the code changes, from ``periodo`` down to 1."""
        return self.periodo - int(time.time() if momento is None else momento) % self.periodo


def agrupado(codigo: str) -> str:
    """``123456`` -> ``123 456``. Only to read it: never copy this text."""
    mitad = (len(codigo) + 1) // 2
    return f"{codigo[:mitad]} {codigo[mitad:]}"


def _secreto(texto: str) -> bytes:
    limpio = "".join(texto.split()).replace("-", "").rstrip("=").upper()
    if len(limpio) < MINIMO_LETRAS:
        raise ErrorTotp(L("La clave es demasiado corta. Pega la clave larga que da el sitio, no el "
                          "código de 6 dígitos.",
                          "The key is too short. Paste the long key the site gives you, not the "
                          "6-digit code."))
    try:
        return base64.b32decode(limpio + "=" * (-len(limpio) % 8))
    except (binascii.Error, ValueError):
        raise ErrorTotp(L("No es una clave válida: solo lleva letras y los números del 2 al 7.",
                          "Not a valid key: it only has letters and the digits 2 to 7.")) from None


def leer(texto: str) -> Totp:
    texto = texto.strip()
    if "://" not in texto:
        return Totp(_secreto(texto))

    no_sirve = ErrorTotp(L("Ese enlace no sirve. Debe empezar con otpauth://totp/",
                           "That link does not work. It must start with otpauth://totp/"))
    try:
        enlace = urlsplit(texto)
        datos = {k.lower(): v[0] for k, v in parse_qs(enlace.query).items()}
        if enlace.scheme.lower() != "otpauth" or enlace.netloc.lower() != "totp":
            raise no_sirve
        digitos, periodo = int(datos.get("digits", 6)), int(datos.get("period", 30))
    except ErrorTotp:
        raise
    except ValueError:
        raise no_sirve from None
    algoritmo = datos.get("algorithm", "SHA1").upper().replace("-", "")
    if (algoritmo not in ALGORITMOS or not 6 <= digitos <= 8 or not 1 <= periodo <= 3600
            or "encoder" in datos):   # Steam and others do not use plain digits
        raise ErrorTotp(L("Ese tipo de código no está soportado.", "That kind of code is not supported."))
    return Totp(_secreto(datos.get("secret", "")), digitos, periodo, algoritmo)
