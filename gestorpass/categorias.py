"""Propone una categoría a partir de la dirección o del nombre del sitio.

No usa red ni mira el usuario ni la contraseña. Si no reconoce el sitio,
no propone nada.
"""
from __future__ import annotations

import re
import unicodedata

from .boveda import Entrada, _dominio

NOMBRES = {
    "correo": ("Correo", "Email"),
    "bancos": ("Bancos", "Banking"),
    "redes": ("Redes sociales", "Social"),
    "compras": ("Compras", "Shopping"),
    "estudio": ("Trabajo y estudio", "Work and study"),
    "tecnologia": ("Tecnología", "Technology"),
    "ocio": ("Entretenimiento", "Entertainment"),
    "gobierno": ("Gobierno", "Government"),
    "servicios": ("Servicios y viajes", "Services and travel"),
}

# Cada palabra vale como nombre del sitio y como nombre del dominio
# ("netflix" reconoce netflix.com). Con punto, es un dominio exacto.
SITIOS = {
    "correo": "gmail hotmail outlook yahoo proton protonmail icloud zoho tutanota "
              "mail.google.com live.com",
    "bancos": "bbva bancomer banorte santander hsbc banamex citibanamex scotiabank "
              "inbursa bancoazteca bancoppel nubank nu.com.mx heybanco klar stori "
              "mercadopago paypal payoneer stripe wise revolut binance bitso coinbase "
              "amex americanexpress visa mastercard afore gbm cetesdirecto",
    "redes": "facebook instagram twitter tiktok linkedin reddit whatsapp telegram "
             "snapchat pinterest discord threads mastodon bluesky x.com",
    "compras": "amazon mercadolibre mercadolivre liverpool palacio coppel walmart "
               "sams costco soriana chedraui aliexpress temu shein ebay etsy shopee "
               "homedepot sears",
    "estudio": "unam ipn coursera udemy edx duolingo moodle zoom slack notion trello "
               "asana workana fiverr upwork freelancer indeed occ computrabajo "
               "researchgate academia overleaf office.com",
    "tecnologia": "github gitlab bitbucket stackoverflow cloudflare docker pypi npmjs "
                  "digitalocean vercel netlify heroku godaddy namecheap hostinger "
                  "openai anthropic claude chatgpt azure aws microsoft google apple "
                  "adobe mathworks autodesk dropbox mega",
    "ocio": "netflix spotify youtube disneyplus hbomax max.com primevideo vix twitch "
            "steam steampowered epicgames playstation xbox nintendo riotgames "
            "battle.net roblox minecraft crunchyroll deezer",
    "gobierno": "sat.gob.mx gob.mx imss infonavit curp",
    "servicios": "telmex telcel att movistar izzi totalplay megacable cfe uber didi "
                 "rappi cabify airbnb booking expedia aeromexico volaris vivaaerobus "
                 "ado cinepolis cinemex",
}

_POR_PALABRA = {palabra: clave for clave, texto in SITIOS.items()
                for palabra in texto.split() if "." not in palabra}
_POR_DOMINIO = {palabra: clave for clave, texto in SITIOS.items()
                for palabra in texto.split() if "." in palabra}


def nombre(clave: str, idioma: str = "es") -> str:
    return NOMBRES[clave][0 if idioma == "es" else 1]


def nombres(idioma: str = "es") -> list[str]:
    return [nombre(clave, idioma) for clave in NOMBRES]


def _sin_acentos(texto: str) -> str:
    plano = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in plano if not unicodedata.combining(c))


def _por_direccion(direccion: str) -> str:
    dominio = _dominio(direccion)
    if "." not in dominio:
        return ""
    partes = dominio.split(".")
    # De lo más concreto a lo más general: mail.google.com antes que google.
    for i in range(len(partes) - 1):
        sufijo = ".".join(partes[i:])
        if sufijo in _POR_DOMINIO:
            return _POR_DOMINIO[sufijo]
    if partes[-2] == "edu" or partes[-1] == "edu":
        return "estudio"
    # El nombre registrado: "ejemplo" en ejemplo.com y en ejemplo.com.mx.
    indice = -3 if len(partes) > 2 and partes[-2] in ("com", "gob", "org", "net", "co") else -2
    return _POR_PALABRA.get(partes[indice], "")


def _por_nombre(sitio: str) -> str:
    texto = _sin_acentos(sitio).strip()
    if " " not in texto and "." in texto:
        return _por_direccion(texto)
    palabras = re.findall(r"[a-z0-9]+", texto)
    for palabra in ["".join(palabras), *palabras]:   # "mercado libre" -> "mercadolibre"
        if palabra in _POR_PALABRA:
            return _POR_PALABRA[palabra]
    for a, b in zip(palabras, palabras[1:]):
        if a + b in _POR_PALABRA:
            return _POR_PALABRA[a + b]
    return ""


def sugerir(entrada: Entrada, idioma: str = "es") -> str:
    clave = _por_direccion(entrada.url) or _por_nombre(entrada.sitio)
    return nombre(clave, idioma) if clave else ""
