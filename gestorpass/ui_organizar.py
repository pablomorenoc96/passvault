"""Ventana para repartir muchas cuentas en categorías de una sola vez."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import categorias, i18n
from .escala import px
from .widgets import DialogoBase


class DialogoOrganizar(DialogoBase):
    """Propone una categoría por cuenta. No guarda nada hasta pulsar Guardar.

    ``resultado`` queda como ``{id: categoría}`` con lo que cambió.
    """

    def __init__(self, padre, colores: dict, boveda):
        super().__init__(padre, colores, i18n.t("org_title"), 780, 620, redimensionable=True)
        self.boveda = boveda
        idioma = i18n.get_idioma()
        self.propuestas = {e.id: e.categoria or categorias.sugerir(e, idioma)
                           for e in boveda.entradas}
        self.var_categoria = tk.StringVar()
        self.var_solo_vacias = tk.BooleanVar(value=False)
        self._construir(idioma)
        self._llenar()

    def _construir(self, idioma: str) -> None:
        raiz = self.contenedor
        ttk.Label(raiz, text=i18n.t("org_title"), style="Titulo.TLabel").pack(anchor="w")
        ttk.Label(raiz, text=i18n.t("org_hint"), style="Tenue.TLabel",
                  wraplength=px(720), justify="left").pack(anchor="w", pady=(4, 10))
        self.lbl_resumen = ttk.Label(raiz, text="", style="Tenue.TLabel")
        self.lbl_resumen.pack(anchor="w")
        ttk.Checkbutton(raiz, text=i18n.t("org_only_empty"), variable=self.var_solo_vacias,
                        command=self._llenar, style="Fondo.TCheckbutton").pack(anchor="w", pady=(4, 8))

        # El pie se reserva antes que la tabla, que es la que crece.
        pie = ttk.Frame(raiz)
        pie.pack(side="bottom", fill="x", pady=(12, 0))
        ttk.Button(pie, text=i18n.t("save"), style="Acento.TButton",
                   command=self._guardar).pack(side="right")
        ttk.Button(pie, text=i18n.t("cancel"),
                   command=self.cancelar).pack(side="right", padx=(0, 8))

        fila = ttk.Frame(raiz)
        fila.pack(side="bottom", fill="x", pady=(10, 0))
        opciones = sorted({*categorias.nombres(idioma), *self.boveda.categorias()}, key=str.lower)
        ttk.Combobox(fila, textvariable=self.var_categoria, values=opciones,
                     width=26).pack(side="left")
        ttk.Button(fila, text=i18n.t("org_assign"),
                   command=self._asignar).pack(side="left", padx=(8, 0))

        marco = ttk.Frame(raiz, style="Panel.TFrame")
        marco.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(marco, columns=("sitio", "usuario", "categoria"),
                                 show="headings", selectmode="extended")
        for col, titulo, ancho in (("sitio", i18n.t("audit_col_site"), 240),
                                   ("usuario", i18n.t("audit_col_user"), 250),
                                   ("categoria", i18n.t("col_cat"), 220)):
            self.tree.heading(col, text=titulo, anchor="w")
            self.tree.column(col, width=px(ancho), minwidth=px(110), anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)
        barra = ttk.Scrollbar(marco, orient="vertical", command=self.tree.yview)
        barra.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=barra.set)

    def _llenar(self) -> None:
        seleccion = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        visibles = [e for e in self.boveda.entradas
                    if not (self.var_solo_vacias.get() and self.propuestas[e.id])]
        # Primero las que faltan; el resto, agrupado por categoría.
        visibles.sort(key=lambda e: (self.propuestas[e.id].lower(), e.sitio.lower()))
        for entrada in visibles:
            self.tree.insert("", "end", iid=entrada.id,
                             values=(entrada.sitio, entrada.usuario,
                                     self.propuestas[entrada.id] or "—"))
        self.tree.selection_set([i for i in seleccion if self.tree.exists(i)])
        sin = sum(1 for valor in self.propuestas.values() if not valor)
        self.lbl_resumen.configure(
            text=i18n.t("org_summary", total=len(self.propuestas), sin=sin))

    def _asignar(self) -> None:
        categoria = self.var_categoria.get().strip()
        if not categoria:
            return
        for id_entrada in self.tree.selection():
            self.propuestas[id_entrada] = categoria
        self.tree.selection_set([])
        self._llenar()

    def _guardar(self) -> None:
        self.resultado = {e.id: self.propuestas[e.id] for e in self.boveda.entradas
                          if self.propuestas[e.id] != e.categoria}
        self.destroy()
