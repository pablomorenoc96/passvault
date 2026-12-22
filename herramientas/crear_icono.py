"""Genera el icono del programa: gestor.svg, gestor.png y gestor.ico.

Se ejecuta solo al cambiar el dibujo; los tres quedan versionados.
    pip install pillow
    python herramientas/crear_icono.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

LADO = 256
FONDO = "#14284b"      # azul noche
CANDADO = "#ffffff"
CERRADURA = "#ff9f43"
MUESTREO = 8           # se dibuja más grande y se reduce, para suavizar los bordes

# Medidas sobre un lienzo de 256. El arco es un marco redondeado cuya mitad
# inferior tapa el cuerpo: así no hay uniones entre curva y recta.
MARCO = (8, 8, 248, 248, 54)
ARCO = (80, 38, 176, 170, 48)
GROSOR = 24
CUERPO = (52, 112, 204, 212, 24)
OJO = (128, 150, 17)
RANURA = (119, 150, 137, 188, 9)

SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect x="8" y="8" width="240" height="240" rx="54" fill="{fondo}"/>
  <rect x="92" y="50" width="72" height="108" rx="36" fill="none" stroke="{candado}" stroke-width="24"/>
  <rect x="52" y="112" width="152" height="100" rx="24" fill="{candado}"/>
  <circle cx="128" cy="150" r="17" fill="{cerradura}"/>
  <rect x="119" y="150" width="18" height="38" rx="9" fill="{cerradura}"/>
</svg>
"""


def crear(lado: int = LADO) -> Image.Image:
    escala = MUESTREO * lado / LADO
    grande = Image.new("RGBA", (lado * MUESTREO,) * 2, (0, 0, 0, 0))
    pintor = ImageDraw.Draw(grande)

    def rectangulo(medidas, color, borde=0):
        x0, y0, x1, y1, radio = (m * escala for m in medidas)
        estilo = {"outline": color, "width": round(borde * escala)} if borde else {"fill": color}
        pintor.rounded_rectangle([x0, y0, x1 - 1, y1 - 1], radius=radio, **estilo)

    rectangulo(MARCO, FONDO)
    rectangulo(ARCO, CANDADO, GROSOR)
    rectangulo(CUERPO, CANDADO)
    x, y, radio = OJO
    rectangulo((x - radio, y - radio, x + radio, y + radio, radio), CERRADURA)
    rectangulo(RANURA, CERRADURA)
    return grande.resize((lado, lado), Image.Resampling.LANCZOS)


def main() -> None:
    destino = Path(__file__).resolve().parent.parent / "assets"
    destino.mkdir(exist_ok=True)
    (destino / "gestor.svg").write_text(
        SVG.format(fondo=FONDO, candado=CANDADO, cerradura=CERRADURA), encoding="utf-8")
    crear().save(destino / "gestor.png")
    tamanos = [16, 24, 32, 48, 64, 128, 256]
    imagenes = [crear(t) for t in tamanos]
    imagenes[-1].save(destino / "gestor.ico", sizes=[(t, t) for t in tamanos],
                      append_images=imagenes[:-1])
    print(f"Icono creado en {destino}")


if __name__ == "__main__":
    main()
