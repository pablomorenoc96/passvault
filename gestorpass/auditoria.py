"""Security review of the whole vault, independent of the interface."""
from __future__ import annotations

from . import fortaleza, i18n
from .boveda import Boveda

UMBRAL_DEBIL = 1  # scores 0 and 1 are passwords worth changing


def analizar(boveda: Boveda) -> dict:
    """Counters plus one row per problem, the serious ones first."""
    repetidas = boveda.contrasenas_repetidas()
    debiles = vacias = 0
    filas = []   # (problem, entry, detail, "critico" | "medio")

    for entrada in boveda.entradas:
        if not entrada.contrasena:
            vacias += 1
            filas.append((i18n.t("audit_issue_empty"), entrada,
                          i18n.t("audit_detail_empty"), "medio"))
            continue
        info = fortaleza.evaluar(entrada.contrasena)
        if info["puntaje"] <= UMBRAL_DEBIL:
            debiles += 1
            motivo = info["avisos"][0] if info["avisos"] else f"{info['entropia']:.0f} bits"
            filas.append((i18n.t("audit_issue_weak", nivel=info["etiqueta"].lower()),
                          entrada, motivo, "critico" if info["puntaje"] == 0 else "medio"))

    for grupo in repetidas.values():
        sitios = ", ".join(sorted({e.sitio for e in grupo}))
        for entrada in grupo:
            filas.append((i18n.t("audit_issue_reused"), entrada,
                          i18n.t("audit_detail_reused", sitios=sitios), "critico"))

    total = len(boveda.entradas)
    seguras = total - len({e.id for _, e, _, _ in filas})
    filas.sort(key=lambda f: f[3] != "critico")
    return {"total": total, "debiles": debiles, "vacias": vacias,
            "repetidas": len({e.id for grupo in repetidas.values() for e in grupo}),
            "salud": seguras / total * 100 if total else 100.0, "filas": filas}
