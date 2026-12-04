# -*- coding: utf-8 -*-
"""
Urestv Descargas - pestañas "Registro" y "Estadísticas" (tkinter).

La lógica (base de datos, importar/exportar, cálculos) está en urestv_registro.py;
aquí solo va la parte visual.
"""
from __future__ import annotations

import os
import threading
import tkinter as tk
import webbrowser
from datetime import date
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

import urestv_core as core
import urestv_registro as R

APP = core.APP_NAME

# Colores (tema claro). Un solo color para las barras: cada gráfico es una sola serie.
C_BARRA = "#257de0"
C_BARRA_HOVER = "#1757ac"
C_TEXTO = "#191919"
C_TEXTO2 = "#666666"
C_GRILLA = "#e6e6e6"
C_FONDO = "#ffffff"

# Color del texto de cada fila según su estado (los demás estados, en negro).
COLOR_ESTADO = {
    "Descargada": "#1757ac",
    "En Proceso": "#9a5b00",
    "Pendiente": "#9a5b00",
    "Retirada": "#777777",
    "Descartada": "#777777",
}

COLUMNAS = [
    # id, encabezado, ancho, ancla, estira
    ("id", "ID", 54, "e", False),
    ("titulo", "Título de la canción", 230, "w", True),
    ("artista", "Artista / Banda", 200, "w", True),
    ("genero", "Género", 150, "w", False),
    ("estado", "Estado", 96, "w", False),
    ("fecha_registro", "Registro", 86, "w", False),
    ("fecha_montaje", "Montaje", 86, "w", False),
    ("pack", "Pack", 140, "w", False),
]


def _abrir(p: Path) -> None:
    try:
        if core.IS_WIN:
            os.startfile(str(p))  # type: ignore[attr-defined]
        else:
            import subprocess
            import sys
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)])
    except Exception as e:
        messagebox.showerror(APP, f"No pude abrir:\n{p}\n\n{e}")


def _fecha_valida(s: str) -> bool:
    if not s:
        return True
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _centrar(win: tk.Toplevel, parent: tk.Misc) -> None:
    win.update_idletasks()
    try:
        x = parent.winfo_rootx() + (parent.winfo_width() - win.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - win.winfo_height()) // 3
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
    except tk.TclError:
        pass


# ==========================================================================
# Pestaña REGISTRO
# ==========================================================================
class RegistroTab(ttk.Frame):
    def __init__(self, parent, reg: R.Registro, on_cambio: Optional[Callable[[], None]] = None):
        super().__init__(parent, padding=(12, 10, 12, 8))
        self.reg = reg
        self.on_cambio = on_cambio or (lambda: None)
        self.filas: list[dict] = []
        self.visibles: list[dict] = []
        self.repetidas: set[str] = set()
        self.orden = ("id", False)
        self._periodos: list[tuple[str, str, str]] = []
        self._build()
        self.recargar()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        f = ttk.Frame(self)
        f.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(f, text="Buscar").grid(row=0, column=0, sticky="w")
        self.v_texto = tk.StringVar()
        e = ttk.Entry(f, textvariable=self.v_texto, width=22)
        e.grid(row=1, column=0, sticky="w", padx=(0, 10))
        self.v_texto.trace_add("write", lambda *_: self._programar_filtro())

        def combo(col: int, titulo: str, ancho: int) -> tuple[tk.StringVar, ttk.Combobox]:
            ttk.Label(f, text=titulo).grid(row=0, column=col, sticky="w")
            v = tk.StringVar(value="Todos")
            cb = ttk.Combobox(f, textvariable=v, state="readonly", width=ancho)
            cb.grid(row=1, column=col, sticky="w", padx=(0, 10))
            cb.bind("<<ComboboxSelected>>", lambda _e: self.aplicar_filtro())
            return v, cb

        self.v_estado, self.cb_estado = combo(1, "Estado", 12)
        self.v_genero, self.cb_genero = combo(2, "Género", 20)
        self.v_pack, self.cb_pack = combo(3, "Pack", 18)
        self.v_periodo, self.cb_periodo = combo(4, "Registradas en", 15)
        self.v_rep = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="Solo posibles repetidas", variable=self.v_rep,
                        command=self.aplicar_filtro).grid(row=1, column=5, sticky="w", padx=(0, 10))
        ttk.Button(f, text="Quitar filtros", command=self.quitar_filtros).grid(row=1, column=6, sticky="w")

        # tabla
        box = ttk.Frame(self)
        box.grid(row=1, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(box, columns=[c[0] for c in COLUMNAS], show="headings", selectmode="extended")
        for cid, txt, w, anchor, stretch in COLUMNAS:
            self.tree.heading(cid, text=txt, command=lambda c=cid: self.ordenar_por(c))
            self.tree.column(cid, width=w, minwidth=40, anchor=anchor, stretch=stretch)
        ysb = ttk.Scrollbar(box, command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        for est, col in COLOR_ESTADO.items():
            self.tree.tag_configure("e_" + est, foreground=col)
        self.tree.tag_configure("rep", background="#fff3cd")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._actualizar_pie())
        self.tree.bind("<Double-1>", lambda _e: self.editar())
        self.tree.bind("<Button-3>", self._menu_contextual)
        self.tree.bind("<Delete>", lambda _e: self.eliminar())
        self.tree.bind("<Control-a>", lambda _e: (self.tree.selection_set(self.tree.get_children()), "break")[1])

        # acciones
        a = ttk.Frame(self)
        a.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.mb_estado = ttk.Menubutton(a, text="Cambiar estado ▾")
        self.mb_estado.pack(side="left")
        self.mb_genero = ttk.Menubutton(a, text="Cambiar género ▾")
        self.mb_genero.pack(side="left", padx=6)
        ttk.Button(a, text="Editar…", command=self.editar).pack(side="left")
        ttk.Button(a, text="Agregar…", command=self.agregar).pack(side="left", padx=6)
        mas = ttk.Menubutton(a, text="Más ▾")
        mas.pack(side="left")
        m = tk.Menu(mas, tearoff=False)
        m.add_command(label="Intercambiar artista ↔ título", command=self.intercambiar)
        m.add_command(label="Limpiar textos «(Video Oficial)»…", command=self.limpiar)
        m.add_separator()
        m.add_command(label="Eliminar seleccionadas", command=self.eliminar)
        m.add_separator()
        m.add_command(label="Abrir carpeta de copias de seguridad", command=lambda: _abrir(self.reg._backup_dir()))
        mas["menu"] = m

        ttk.Button(a, text="Listas y meta…", command=self.listas).pack(side="right")
        ttk.Button(a, text="Exportar a Excel…", command=self.exportar).pack(side="right", padx=6)
        ttk.Button(a, text="Importar Excel…", command=self.importar).pack(side="right")

        self.lbl_pie = ttk.Label(self, style="Hint.TLabel")
        self.lbl_pie.grid(row=3, column=0, sticky="w", pady=(6, 0))
        self._after_filtro = None

    def _llenar_menus(self) -> None:
        for mb, lista, campo in ((self.mb_estado, self.reg.estados(), "estado"),
                                 (self.mb_genero, self.reg.generos(), "genero")):
            m = tk.Menu(mb, tearoff=False)
            for v in lista:
                m.add_command(label=v, command=lambda v=v, c=campo: self.cambiar(c, v))
            if campo == "genero":
                m.add_separator()
                m.add_command(label="(quitar género)", command=lambda: self.cambiar("genero", ""))
            mb["menu"] = m

    def _menu_contextual(self, ev) -> None:
        iid = self.tree.identify_row(ev.y)
        if not iid:
            return
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        m = tk.Menu(self, tearoff=False)
        me = tk.Menu(m, tearoff=False)
        for v in self.reg.estados():
            me.add_command(label=v, command=lambda v=v: self.cambiar("estado", v))
        mg = tk.Menu(m, tearoff=False)
        for v in self.reg.generos():
            mg.add_command(label=v, command=lambda v=v: self.cambiar("genero", v))
        m.add_cascade(label="Cambiar estado", menu=me)
        m.add_cascade(label="Cambiar género", menu=mg)
        m.add_separator()
        m.add_command(label="Editar…", command=self.editar)
        m.add_command(label="Intercambiar artista ↔ título", command=self.intercambiar)
        m.add_separator()
        m.add_command(label="Eliminar", command=self.eliminar)
        m.tk_popup(ev.x_root, ev.y_root)

    # ------------------------------------------------------------ datos
    def recargar(self, mantener_seleccion: bool = True) -> None:
        sel = set(self.tree.selection()) if mantener_seleccion else set()
        y = self.tree.yview()[0]
        self.filas = self.reg.todas()
        self.repetidas = self.reg.claves_repetidas()
        self._llenar_menus()
        self.cb_estado["values"] = ["Todos"] + self.reg.estados()
        self.cb_genero["values"] = ["Todos"] + self.reg.generos() + [R.SIN_GENERO]
        self.cb_pack["values"] = ["Todos"] + self.reg.packs()
        self._periodos = R.periodos(self.filas)
        self.cb_periodo["values"] = [p[0] for p in self._periodos]
        for v, cb in ((self.v_estado, self.cb_estado), (self.v_genero, self.cb_genero),
                      (self.v_pack, self.cb_pack), (self.v_periodo, self.cb_periodo)):
            if v.get() not in cb["values"]:
                v.set(cb["values"][0])
        self.aplicar_filtro(sel, y)

    def filtro(self) -> R.Filtro:
        per = next((p for p in self._periodos if p[0] == self.v_periodo.get()), ("Todo", "", ""))
        val = lambda v: "" if v.get() == "Todos" else v.get()  # noqa: E731
        return R.Filtro(texto=self.v_texto.get().strip(), estado=val(self.v_estado), genero=val(self.v_genero),
                        pack=val(self.v_pack), desde=per[1], hasta=per[2], solo_repetidas=self.v_rep.get())

    def _programar_filtro(self) -> None:
        if self._after_filtro:
            self.after_cancel(self._after_filtro)
        self._after_filtro = self.after(250, self.aplicar_filtro)

    def aplicar_filtro(self, sel: Optional[set] = None, y: float = 0.0) -> None:
        self._after_filtro = None
        self.visibles = R.filtrar(self.filas, self.filtro(), self.repetidas)
        campo, desc = self.orden
        if campo == "id":
            clave = lambda r: r["id"]  # noqa: E731
        else:
            clave = lambda r: (core.normalize(str(r[campo] or "")) or "~", r["id"])  # noqa: E731
        self.visibles.sort(key=clave, reverse=desc)
        t = self.tree
        t.delete(*t.get_children())
        for r in self.visibles:
            tags = ["e_" + r["estado"]]
            if self.v_rep.get() and r["clave"] in self.repetidas:
                tags.append("rep")
            t.insert("", "end", iid=str(r["id"]), tags=tags,
                     values=[r[c[0]] for c in COLUMNAS])
        for cid, txt, *_ in COLUMNAS:
            flecha = (" ▼" if desc else " ▲") if cid == campo else ""
            t.heading(cid, text=txt + flecha)
        if sel:
            keep = [i for i in sel if t.exists(i)]
            if keep:
                t.selection_set(keep)
        if y:
            t.yview_moveto(y)
        self._actualizar_pie()

    def ordenar_por(self, campo: str) -> None:
        actual, desc = self.orden
        self.orden = (campo, not desc if actual == campo else False)
        self.aplicar_filtro(set(self.tree.selection()))

    def quitar_filtros(self) -> None:
        self.v_texto.set("")
        for v in (self.v_estado, self.v_genero, self.v_pack):
            v.set("Todos")
        self.v_periodo.set("Todo")
        self.v_rep.set(False)
        self.aplicar_filtro()

    def _actualizar_pie(self) -> None:
        n_sel = len(self.tree.selection())
        cuenta: dict[str, int] = {}
        for r in self.visibles:
            cuenta[r["estado"]] = cuenta.get(r["estado"], 0) + 1
        partes = " · ".join(f"{e}: {cuenta[e]}" for e in self.reg.estados() if cuenta.get(e))
        txt = f"Mostrando {len(self.visibles)} de {len(self.filas)} canciones"
        if partes:
            txt += f"   ({partes})"
        if n_sel:
            txt += f"   ·   {n_sel} seleccionada{'s' if n_sel != 1 else ''}"
        if self.v_rep.get():
            txt += "   ·   Las repetidas se detectan ignorando tildes, mayúsculas y «(Video Oficial)»."
        self.lbl_pie.configure(text=txt)

    def seleccion(self) -> list[int]:
        return [int(i) for i in self.tree.selection()]

    def _hecho(self) -> None:
        self.recargar()
        self.on_cambio()

    # ------------------------------------------------------------ acciones
    def cambiar(self, campo: str, valor: str) -> None:
        ids = self.seleccion()
        if not ids:
            messagebox.showinfo(APP, "Selecciona primero una o varias canciones en la tabla.\n"
                                "(Ctrl o Shift + clic para elegir varias; Ctrl+A para todas las que se ven)")
            return
        if len(ids) > 20 and not messagebox.askyesno(
                APP, f"¿Cambiar el {'estado' if campo == 'estado' else 'género'} de {len(ids)} canciones a "
                f"«{valor or 'sin género'}»?"):
            return
        self.reg.actualizar_varias(ids, {campo: valor})
        self._hecho()

    def editar(self) -> None:
        ids = self.seleccion()
        if not ids:
            return
        if len(ids) > 1:
            messagebox.showinfo(APP, "Para editar, selecciona una sola canción.\n"
                                "Para cambiar estado o género de varias a la vez usa los botones de abajo.")
            return
        r = self.reg.get(ids[0])
        if r:
            DialogoCancion(self, self.reg, r, on_ok=self._hecho)

    def agregar(self) -> None:
        DialogoCancion(self, self.reg, None, on_ok=self._hecho)

    def intercambiar(self) -> None:
        ids = self.seleccion()
        if ids:
            self.reg.intercambiar_artista_titulo(ids)
            self._hecho()

    def limpiar(self) -> None:
        ids = self.seleccion() or [r["id"] for r in self.visibles]
        if not ids:
            return
        cambios = [(r, R.limpiar_texto(r["artista"]), R.limpiar_texto(r["titulo"]))
                   for r in (x for x in self.filas if x["id"] in set(ids))]
        cambios = [c for c in cambios if (c[1], c[2]) != (c[0]["artista"], c[0]["titulo"])]
        if not cambios:
            messagebox.showinfo(APP, "No hay nada que limpiar en esas canciones.")
            return
        ej = "\n".join(f"• {c[0]['artista']} - {c[0]['titulo']}\n   → {c[1]} - {c[2]}" for c in cambios[:5])
        donde = "las seleccionadas" if self.seleccion() else "las que se ven en la tabla"
        if messagebox.askyesno(APP, f"Se quitará «(Video Oficial)», «[Official Video]», «Xvid», «??»… de "
                               f"{len(cambios)} canciones ({donde}). Ejemplos:\n\n{ej}\n\n¿Continuar?"):
            self.reg.limpiar_textos([c[0]["id"] for c in cambios])
            self._hecho()

    def eliminar(self) -> None:
        ids = self.seleccion()
        if not ids:
            return
        if messagebox.askyesno(APP, f"¿Eliminar {len(ids)} canción(es) del registro?\n\n"
                               "Esto NO borra los archivos de video. Antes de eliminar se guarda una copia "
                               "de seguridad del registro.", icon="warning"):
            self.reg.eliminar(ids)
            self._hecho()

    def importar(self) -> None:
        f = filedialog.askopenfilename(title="Importar Excel", filetypes=[("Excel", "*.xlsx *.xlsm"), ("Todos", "*.*")])
        if not f:
            return
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            lec = R.leer_excel(Path(f))
        except Exception as e:
            messagebox.showerror(APP, f"No pude leer ese Excel:\n{e}\n\n"
                                 "Si lo tienes abierto en Excel, ciérralo e intenta de nuevo.")
            return
        finally:
            self.config(cursor="")
        if not lec.hojas:
            messagebox.showwarning(APP, "Ese archivo no tiene hojas con datos.")
            return
        DialogoImportar(self, self.reg, lec, on_ok=self._hecho)

    def exportar(self) -> None:
        filas = list(self.visibles)
        if not filas:
            messagebox.showinfo(APP, "No hay canciones para exportar con este filtro.")
            return
        exportar_excel(self, self.reg, filas, self.filtro().describir())

    def listas(self) -> None:
        DialogoListas(self, self.reg, on_ok=self._hecho)


def exportar_excel(parent: tk.Misc, reg: R.Registro, filas: list[dict], descripcion: str) -> None:
    nombre = f"Reporte canciones Urestv {date.today().isoformat()}.xlsx"
    f = filedialog.asksaveasfilename(title="Guardar reporte", defaultextension=".xlsx", initialfile=nombre,
                                     filetypes=[("Excel", "*.xlsx")])
    if not f:
        return
    try:
        p = R.exportar(Path(f), filas, reg, descripcion)
    except PermissionError:
        messagebox.showerror(APP, "No pude guardar: el archivo está abierto en Excel. Ciérralo e intenta de nuevo.")
        return
    except Exception as e:
        messagebox.showerror(APP, f"No pude crear el Excel:\n{e}")
        return
    if messagebox.askyesno(APP, f"Reporte guardado ({len(filas)} canciones):\n{p}\n\n¿Abrirlo ahora?"):
        _abrir(p)


# ==========================================================================
# Diálogo: editar / agregar una canción
# ==========================================================================
class DialogoCancion(tk.Toplevel):
    def __init__(self, parent, reg: R.Registro, fila: Optional[dict], on_ok: Callable[[], None]):
        super().__init__(parent)
        self.reg, self.fila, self.on_ok = reg, fila, on_ok
        self.title("Editar canción" if fila else "Agregar canción")
        self.transient(parent.winfo_toplevel())
        self.resizable(True, False)
        fr = ttk.Frame(self, padding=14)
        fr.pack(fill="both", expand=True)
        fr.columnconfigure(1, weight=1)
        d = fila or {"estado": "Descargada", "fecha_registro": date.today().isoformat()}
        self.vars: dict[str, tk.StringVar] = {}
        filas = [("titulo", "Título", None), ("artista", "Artista / Banda", None),
                 ("genero", "Género", reg.generos()), ("estado", "Estado", reg.estados()),
                 ("fecha_registro", "Fecha de registro", None), ("fecha_montaje", "Fecha de montaje", None),
                 ("pack", "Pack", reg.packs())]
        for i, (k, lbl, opciones) in enumerate(filas):
            ttk.Label(fr, text=lbl).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 10))
            v = tk.StringVar(value=d.get(k, "") or "")
            self.vars[k] = v
            w = ttk.Combobox(fr, textvariable=v, values=opciones, width=44) if opciones is not None \
                else ttk.Entry(fr, textvariable=v, width=46)
            w.grid(row=i, column=1, sticky="ew", pady=3)
            if k.startswith("fecha"):
                ttk.Label(fr, text="AAAA-MM-DD", style="Hint.TLabel").grid(row=i, column=2, sticky="w", padx=6)
        n = len(filas)
        ttk.Label(fr, text="Notas").grid(row=n, column=0, sticky="nw", pady=3)
        self.txt_notas = tk.Text(fr, height=3, width=46, font=("Segoe UI", 10), wrap="word")
        self.txt_notas.grid(row=n, column=1, sticky="ew", pady=3)
        self.txt_notas.insert("1.0", d.get("notas", "") or "")
        ttk.Label(fr, text="Si eliges «Montada» y dejas vacía la fecha de montaje, se pone la de hoy.",
                  style="Hint.TLabel").grid(row=n + 1, column=1, sticky="w")

        if fila:
            info = ttk.LabelFrame(fr, text="Origen", padding=8)
            info.grid(row=n + 2, column=0, columnspan=3, sticky="ew", pady=(10, 0))
            info.columnconfigure(0, weight=1)
            origen = {"excel": "importada de Excel", "descarga": "descargada con el programa",
                      "manual": "agregada a mano", "biblioteca": "de la versión 1.0"}.get(fila["origen"], fila["origen"])
            lineas = [f"ID {fila['id']} · {origen} · creada {fila['creado'][:16]}"]
            if fila["texto_original"] and fila["texto_original"] != f"{fila['artista']} - {fila['titulo']}":
                lineas.append(f"Texto original: {fila['texto_original']}")
            if fila["video_titulo"]:
                lineas.append(f"Video: {fila['video_titulo']}")
            ttk.Label(info, text="\n".join(lineas), wraplength=520, justify="left").grid(row=0, column=0, sticky="w")
            bb = ttk.Frame(info)
            bb.grid(row=1, column=0, sticky="w", pady=(4, 0))
            if fila["video_id"]:
                ttk.Button(bb, text="Ver video", command=lambda: webbrowser.open(
                    f"https://www.youtube.com/watch?v={fila['video_id']}")).pack(side="left")
            if fila["archivo"]:
                ttk.Button(bb, text="Abrir carpeta del archivo",
                           command=lambda: _abrir(Path(fila["archivo"]).parent)).pack(side="left", padx=6)

            hist = reg.historial(fila["id"])
            if hist:
                hf = ttk.LabelFrame(fr, text="Historial de cambios", padding=6)
                hf.grid(row=n + 3, column=0, columnspan=3, sticky="ew", pady=(8, 0))
                hf.columnconfigure(0, weight=1)
                ht = ttk.Treeview(hf, columns=("f", "c", "a", "d"), show="headings", height=min(6, len(hist)))
                for c, t, w in (("f", "Fecha", 130), ("c", "Qué cambió", 110), ("a", "Antes", 150), ("d", "Después", 150)):
                    ht.heading(c, text=t)
                    ht.column(c, width=w, stretch=c in ("a", "d"))
                for h in hist:
                    ht.insert("", "end", values=(h["fecha"][:16], R.CAMPOS.get(h["campo"], h["campo"]).split(" de la")[0],
                                                 h["antes"], h["despues"]))
                ht.grid(row=0, column=0, sticky="ew")

        bot = ttk.Frame(fr)
        bot.grid(row=n + 4, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(bot, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(bot, text="Guardar", style="Accent.TButton", command=self.guardar).pack(side="right", padx=8)
        self.bind("<Escape>", lambda _e: self.destroy())
        _centrar(self, parent)
        self.grab_set()

    def guardar(self) -> None:
        d = {k: v.get().strip() for k, v in self.vars.items()}
        d["notas"] = self.txt_notas.get("1.0", "end").strip()
        if not d["titulo"] and not d["artista"]:
            messagebox.showwarning(APP, "Escribe al menos el título o el artista.", parent=self)
            return
        for k in ("fecha_registro", "fecha_montaje"):
            if not _fecha_valida(d[k]):
                messagebox.showwarning(APP, f"La {R.CAMPOS[k].lower()} debe ir como AAAA-MM-DD "
                                       f"(por ejemplo {date.today().isoformat()}).", parent=self)
                return
        if not d["estado"]:
            d["estado"] = "Descargada"
        if self.fila:
            self.reg.actualizar(self.fila["id"], d)
        else:
            self.reg.agregar(d, origen="manual")
        self.destroy()
        self.on_ok()


# ==========================================================================
# Diálogo: importar Excel
# ==========================================================================
class DialogoImportar(tk.Toplevel):
    NO_USAR = "(no usar)"

    def __init__(self, parent, reg: R.Registro, lec: R.LecturaExcel, on_ok: Callable[[], None]):
        super().__init__(parent)
        self.reg, self.lec, self.on_ok = reg, lec, on_ok
        self.title("Importar desde Excel")
        self.transient(parent.winfo_toplevel())
        self.geometry("940x640")
        self.minsize(760, 520)
        fr = ttk.Frame(self, padding=14)
        fr.pack(fill="both", expand=True)
        fr.columnconfigure(0, weight=1)
        fr.rowconfigure(3, weight=1)

        ttk.Label(fr, text=lec.path.name, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        top = ttk.Frame(fr)
        top.grid(row=1, column=0, sticky="ew", pady=(6, 6))
        ttk.Label(top, text="Hoja").pack(side="left")
        self.v_hoja = tk.StringVar(value=lec.mejor.nombre if lec.mejor else "")
        cb = ttk.Combobox(top, textvariable=self.v_hoja, values=[h.nombre for h in lec.hojas], state="readonly", width=30)
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda _e: self._cargar_hoja())
        self.lbl_hoja = ttk.Label(top, style="Hint.TLabel")
        self.lbl_hoja.pack(side="left", padx=8)

        mp = ttk.LabelFrame(fr, text="¿Qué columna del Excel corresponde a cada dato?", padding=8)
        mp.grid(row=2, column=0, sticky="ew")
        self.v_map: dict[str, tk.StringVar] = {}
        self.cb_map: dict[str, ttk.Combobox] = {}
        for i, (k, lbl) in enumerate(R.CAMPOS.items()):
            r, c = divmod(i, 2)
            ttk.Label(mp, text=lbl).grid(row=r, column=c * 2, sticky="w", padx=(0 if c == 0 else 18, 6), pady=2)
            v = tk.StringVar()
            cbm = ttk.Combobox(mp, textvariable=v, state="readonly", width=27)
            cbm.grid(row=r, column=c * 2 + 1, sticky="w", pady=2)
            cbm.bind("<<ComboboxSelected>>", lambda _e: self._vista_previa())
            self.v_map[k], self.cb_map[k] = v, cbm

        pv = ttk.LabelFrame(fr, text="Vista previa (primeras filas, ya limpias)", padding=6)
        pv.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        pv.columnconfigure(0, weight=1)
        pv.rowconfigure(0, weight=1)
        self.prev = ttk.Treeview(pv, columns=("t", "a", "g", "e", "fr", "fm"), show="headings", height=8)
        for c, t, w in (("t", "Título", 200), ("a", "Artista", 180), ("g", "Género", 140), ("e", "Estado", 90),
                        ("fr", "Registro", 86), ("fm", "Montaje", 86)):
            self.prev.heading(c, text=t)
            self.prev.column(c, width=w, stretch=c in ("t", "a"))
        self.prev.grid(row=0, column=0, sticky="nsew")

        op = ttk.Frame(fr)
        op.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        self.v_limpiar = tk.BooleanVar(value=True)
        ttk.Checkbutton(op, text="Limpiar textos: quitar «(Video Oficial)», «[Official Video]», «Xvid», «??»",
                        variable=self.v_limpiar, command=self._vista_previa).grid(row=0, column=0, sticky="w")
        self.v_act = tk.BooleanVar(value=False)
        ttk.Checkbutton(op, text="Si una canción ya está en el registro, actualizar su estado, género y fechas con lo del Excel",
                        variable=self.v_act).grid(row=1, column=0, sticky="w")
        self.v_meta = tk.BooleanVar(value=bool(lec.meta))
        if lec.meta:
            ttk.Checkbutton(op, text=f"Usar la meta mensual del Excel: {lec.meta} canciones",
                            variable=self.v_meta).grid(row=2, column=0, sticky="w")
        ttk.Label(op, text="Las canciones que ya estén en el registro no se duplican, así que puedes importar "
                  "el mismo Excel otra vez sin problema. Antes de importar se guarda una copia de seguridad.",
                  style="Hint.TLabel", wraplength=820, justify="left").grid(row=3, column=0, sticky="w", pady=(4, 0))

        bot = ttk.Frame(fr)
        bot.grid(row=5, column=0, sticky="e", pady=(10, 0))
        ttk.Button(bot, text="Cancelar", command=self.destroy).pack(side="right")
        self.btn = ttk.Button(bot, text="Importar", style="Accent.TButton", command=self.importar)
        self.btn.pack(side="right", padx=8)
        self.bind("<Escape>", lambda _e: self.destroy())
        self._cargar_hoja()
        _centrar(self, parent)
        self.grab_set()

    @property
    def hoja(self) -> Optional[R.HojaExcel]:
        return next((h for h in self.lec.hojas if h.nombre == self.v_hoja.get()), None)

    def _opciones(self, h: R.HojaExcel) -> list[str]:
        from openpyxl.utils import get_column_letter
        return [self.NO_USAR] + [f"{get_column_letter(i + 1)}: {t or '(sin título)'}" for i, t in enumerate(h.encabezados)]

    def _cargar_hoja(self) -> None:
        h = self.hoja
        if not h:
            return
        ops = self._opciones(h)
        for k, cb in self.cb_map.items():
            cb["values"] = ops
            i = h.mapeo.get(k)
            self.v_map[k].set(ops[i + 1] if i is not None and i + 1 < len(ops) else self.NO_USAR)
        self.lbl_hoja.configure(text=f"encabezado en la fila {h.fila_encabezado} · {len(h.filas)} filas con datos")
        self._vista_previa()

    def mapeo(self) -> dict[str, int]:
        h = self.hoja
        m: dict[str, int] = {}
        if not h:
            return m
        ops = self._opciones(h)
        for k, v in self.v_map.items():
            if v.get() in ops[1:]:
                m[k] = ops.index(v.get()) - 1
        if "id" in h.mapeo:
            m["id"] = h.mapeo["id"]
        return m

    def _vista_previa(self) -> None:
        self.prev.delete(*self.prev.get_children())
        h = self.hoja
        if not h:
            return
        m = self.mapeo()
        lim = self.v_limpiar.get()

        def v(r, k):
            i = m.get(k)
            x = r[i] if i is not None and i < len(r) else None
            return "" if x is None else str(x).strip()
        for r in h.filas[:40]:
            t, a = v(r, "titulo"), v(r, "artista")
            if lim:
                t, a = R.limpiar_texto(t), R.limpiar_texto(a)
            self.prev.insert("", "end", values=(t, a, v(r, "genero"), v(r, "estado"),
                                                R.fecha_iso(r[m["fecha_registro"]]) if "fecha_registro" in m else "",
                                                R.fecha_iso(r[m["fecha_montaje"]]) if "fecha_montaje" in m else ""))

    def importar(self) -> None:
        h = self.hoja
        m = self.mapeo()
        if not h or ("titulo" not in m and "artista" not in m):
            messagebox.showwarning(APP, "Indica al menos la columna del título o la del artista.", parent=self)
            return
        self.btn.configure(state="disabled")
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            res = R.importar(self.reg, h, m, limpiar=self.v_limpiar.get(), actualizar_existentes=self.v_act.get(),
                             meta=self.lec.meta if self.v_meta.get() else None)
        except Exception as e:
            self.config(cursor="")
            self.btn.configure(state="normal")
            messagebox.showerror(APP, f"No se pudo importar:\n{e}", parent=self)
            return
        self.destroy()
        self.on_ok()
        messagebox.showinfo(APP, "Importación terminada.\n\n" + res.resumen())


# ==========================================================================
# Diálogo: listas de estados / géneros y meta
# ==========================================================================
class DialogoListas(tk.Toplevel):
    def __init__(self, parent, reg: R.Registro, on_ok: Callable[[], None]):
        super().__init__(parent)
        self.reg, self.on_ok = reg, on_ok
        self.title("Listas y meta")
        self.transient(parent.winfo_toplevel())
        fr = ttk.Frame(self, padding=14)
        fr.pack(fill="both", expand=True)
        ttk.Label(fr, text="Escribe una opción por línea. El orden es el de los menús.",
                  style="Hint.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Label(fr, text="Estados", style="Title.TLabel").grid(row=1, column=0, sticky="w")
        ttk.Label(fr, text="Géneros", style="Title.TLabel").grid(row=1, column=1, sticky="w", padx=(14, 0))
        self.t_est = tk.Text(fr, width=28, height=12, font=("Segoe UI", 10))
        self.t_gen = tk.Text(fr, width=32, height=12, font=("Segoe UI", 10))
        self.t_est.grid(row=2, column=0, sticky="nsew")
        self.t_gen.grid(row=2, column=1, sticky="nsew", padx=(14, 0))
        self.t_est.insert("1.0", "\n".join(reg.estados()))
        self.t_gen.insert("1.0", "\n".join(reg.generos()))
        ttk.Label(fr, text="«Descargada» y «Montada» siempre están:\nel programa las usa al descargar\n"
                  "y para la fecha de montaje.", style="Hint.TLabel", justify="left").grid(row=3, column=0, sticky="w")
        ttk.Label(fr, text="Cambiar un nombre aquí no cambia las\ncanciones que ya lo tienen.",
                  style="Hint.TLabel", justify="left").grid(row=3, column=1, sticky="w", padx=(14, 0))
        mf = ttk.Frame(fr)
        mf.grid(row=4, column=0, columnspan=2, sticky="w", pady=(12, 0))
        ttk.Label(mf, text="Meta mensual (canciones montadas por mes):").pack(side="left")
        self.v_meta = tk.StringVar(value=str(reg.meta_mensual() or ""))
        ttk.Entry(mf, textvariable=self.v_meta, width=8).pack(side="left", padx=6)
        ttk.Label(mf, text="vacío = sin meta", style="Hint.TLabel").pack(side="left")
        bot = ttk.Frame(fr)
        bot.grid(row=5, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(bot, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(bot, text="Guardar", style="Accent.TButton", command=self.guardar).pack(side="right", padx=8)
        self.bind("<Escape>", lambda _e: self.destroy())
        _centrar(self, parent)
        self.grab_set()

    def guardar(self) -> None:
        meta = self.v_meta.get().strip()
        if meta and not meta.isdigit():
            messagebox.showwarning(APP, "La meta debe ser un número entero.", parent=self)
            return
        self.reg.set_estados(self.t_est.get("1.0", "end").splitlines())
        self.reg.set_generos(self.t_gen.get("1.0", "end").splitlines())
        self.reg.set_ajuste("meta_mensual", int(meta) if meta else 0)
        self.destroy()
        self.on_ok()


# ==========================================================================
# Gráfico de barras sencillo en un Canvas (con tooltip al pasar el mouse)
# ==========================================================================
def _barra_redondeada(cv: tk.Canvas, x0, y0, x1, y1, r: float, horizontal: bool, tag: str, color: str) -> None:
    """Barra con el extremo de datos redondeado (radio r) y la base recta.
    Se arma con rectángulos y óvalos que comparten la etiqueta `tag` (para el hover)."""
    kw = dict(fill=color, outline="", width=0, tags=(tag,))
    if horizontal:
        r = max(0.0, min(r, (y1 - y0) / 2, x1 - x0))
        if r < 1:
            cv.create_rectangle(x0, y0, x1, y1, **kw)
            return
        cv.create_rectangle(x0, y0, x1 - r, y1, **kw)
        cv.create_rectangle(x1 - r - 1, y0 + r, x1, y1 - r, **kw)
        cv.create_oval(x1 - 2 * r, y0, x1, y0 + 2 * r, **kw)
        cv.create_oval(x1 - 2 * r, y1 - 2 * r, x1, y1, **kw)
    else:
        r = max(0.0, min(r, (x1 - x0) / 2, y1 - y0))
        if r < 1:
            cv.create_rectangle(x0, y0, x1, y1, **kw)
            return
        cv.create_rectangle(x0, y0 + r, x1, y1, **kw)
        cv.create_rectangle(x0 + r, y0, x1 - r, y0 + r + 1, **kw)
        cv.create_oval(x0, y0, x0 + 2 * r, y0 + 2 * r, **kw)
        cv.create_oval(x1 - 2 * r, y0, x1, y0 + 2 * r, **kw)


class GraficoBarras(ttk.Frame):
    """titulo + Canvas. horizontal=True para listas (géneros, artistas); False para tiempo."""

    def __init__(self, parent, titulo: str, horizontal: bool, max_barras: int = 12):
        super().__init__(parent)
        self.horizontal, self.max_barras = horizontal, max_barras
        self.lbl = ttk.Label(self, text=titulo, style="Title.TLabel")
        self.lbl.pack(anchor="w")
        self.sub = ttk.Label(self, text="", style="Hint.TLabel")
        self.sub.pack(anchor="w")
        self.cv = tk.Canvas(self, background=C_FONDO, highlightthickness=1, highlightbackground="#dddddd", height=200)
        self.cv.pack(fill="both", expand=True, pady=(4, 0))
        self.datos: list[tuple[str, int, str]] = []    # (etiqueta corta, valor, texto del tooltip)
        self.vacio = "Sin datos en este período"
        self.cv.bind("<Configure>", lambda _e: self.dibujar())
        self.cv.bind("<Leave>", lambda _e: self._ocultar_tip())
        self._tip_items: list[int] = []
        self._hover: Optional[int] = None

    def set_datos(self, datos: list[tuple[str, int, str]], subtitulo: str = "", vacio: str = "") -> None:
        self.datos = datos
        self.sub.configure(text=subtitulo)
        if vacio:
            self.vacio = vacio
        self.dibujar()

    def dibujar(self) -> None:
        cv = self.cv
        cv.delete("all")
        self._tip_items = []
        W, H = cv.winfo_width(), cv.winfo_height()
        if W < 40 or H < 40:
            return
        datos = self.datos[: self.max_barras] if self.horizontal else self.datos
        if not datos or not any(v for _, v, _ in datos):
            cv.create_text(W / 2, H / 2, text=self.vacio, fill=C_TEXTO2, font=("Segoe UI", 10))
            return
        vmax = max(v for _, v, _ in datos) or 1
        fuente = ("Segoe UI", 9)
        if self.horizontal:
            self._dibujar_h(datos, vmax, W, H, fuente)
        else:
            self._dibujar_v(datos, vmax, W, H, fuente)

    def _dibujar_h(self, datos, vmax, W, H, fuente) -> None:
        cv = self.cv
        pad_t, pad_b = 8, 8
        ancho_lbl = min(int(W * 0.42), max(cv.tk.call("font", "measure", fuente, e) for e, _, _ in datos) + 12)
        ancho_val = cv.tk.call("font", "measure", fuente, f"{vmax:,}".replace(",", ".")) + 14
        x0 = ancho_lbl
        x1 = W - ancho_val - 6
        banda = (H - pad_t - pad_b) / len(datos)
        grosor = min(22, banda * 0.62)
        cv.create_line(x0, pad_t, x0, H - pad_b, fill="#c8c8c8")
        for i, (et, v, tip) in enumerate(datos):
            yc = pad_t + banda * (i + 0.5)
            txt = et
            while txt and cv.tk.call("font", "measure", fuente, txt) > ancho_lbl - 12:
                txt = txt[:-2] + "…" if len(txt) > 2 else ""
            cv.create_text(x0 - 8, yc, text=txt, anchor="e", fill=C_TEXTO, font=fuente)
            xe = x0 + (x1 - x0) * v / vmax
            if v > 0:
                _barra_redondeada(cv, x0, yc - grosor / 2, max(xe, x0 + 2), yc + grosor / 2, 4, True,
                                  f"b{i}", C_BARRA)
            cv.create_text(max(xe, x0) + 6, yc, text=f"{v:,}".replace(",", "."), anchor="w", fill=C_TEXTO2, font=fuente)
            hit = cv.create_rectangle(0, yc - banda / 2, W, yc + banda / 2, outline="", fill="")
            cv.tag_bind(hit, "<Enter>", lambda e, i=i, t=tip: self._mostrar_tip(e, i, t))
            cv.tag_bind(hit, "<Motion>", lambda e, i=i, t=tip: self._mostrar_tip(e, i, t))

    def _dibujar_v(self, datos, vmax, W, H, fuente) -> None:
        cv = self.cv
        pad_l, pad_r, pad_t, pad_b = 44, 12, 14, 26
        y0, y1 = H - pad_b, pad_t
        # grilla recesiva: 4 divisiones con números redondos
        paso = _paso_bonito(vmax / 4)
        tope = max(paso, paso * -(-vmax // paso))
        k = 0
        while k <= tope:
            y = y0 - (y0 - y1) * k / tope
            cv.create_line(pad_l, y, W - pad_r, y, fill=C_GRILLA if k else "#c8c8c8")
            cv.create_text(pad_l - 6, y, text=f"{int(k):,}".replace(",", "."), anchor="e", fill=C_TEXTO2, font=fuente)
            k += paso
        n = len(datos)
        banda = (W - pad_l - pad_r) / n
        grosor = max(2, min(24, banda * 0.7))
        cada = max(1, int(-(-n * 46 // max(1, W - pad_l - pad_r))))   # cuántas etiquetas saltar
        for i, (et, v, tip) in enumerate(datos):
            xc = pad_l + banda * (i + 0.5)
            if v > 0:
                ytop = y0 - (y0 - y1) * v / tope
                _barra_redondeada(cv, xc - grosor / 2, min(ytop, y0 - 2), xc + grosor / 2, y0, 4, False,
                                  f"b{i}", C_BARRA)
            if i % cada == 0 or i == n - 1 and n <= 14:
                cv.create_text(xc, y0 + 12, text=et, fill=C_TEXTO2, font=fuente)
            hit = cv.create_rectangle(xc - banda / 2, y1 - 10, xc + banda / 2, y0 + 20, outline="", fill="")
            cv.tag_bind(hit, "<Enter>", lambda e, i=i, t=tip: self._mostrar_tip(e, i, t))
            cv.tag_bind(hit, "<Motion>", lambda e, i=i, t=tip: self._mostrar_tip(e, i, t))

    def _mostrar_tip(self, ev, i: int, texto: str) -> None:
        cv = self.cv
        if self._hover != i:
            if self._hover is not None:
                cv.itemconfigure(f"b{self._hover}", fill=C_BARRA)
            cv.itemconfigure(f"b{i}", fill=C_BARRA_HOVER)
            self._hover = i
        for it in self._tip_items:
            cv.delete(it)
        x, y = ev.x + 14, ev.y - 10
        t = cv.create_text(x + 8, y + 6, text=texto, anchor="nw", fill=C_TEXTO, font=("Segoe UI", 9))
        bx = cv.bbox(t)
        W = cv.winfo_width()
        if bx[2] + 8 > W:                                   # que no se salga por la derecha
            cv.move(t, -((bx[2] - bx[0]) + 44), 0)
            bx = cv.bbox(t)
        if bx[1] < 2:
            cv.move(t, 0, 2 - bx[1] + 20)
            bx = cv.bbox(t)
        fondo = cv.create_rectangle(bx[0] - 8, bx[1] - 5, bx[2] + 8, bx[3] + 5, fill="#ffffff", outline="#bdbdbd")
        cv.tag_raise(t, fondo)
        self._tip_items = [fondo, t]

    def _ocultar_tip(self) -> None:
        for it in self._tip_items:
            self.cv.delete(it)
        self._tip_items = []
        if self._hover is not None:
            self.cv.itemconfigure(f"b{self._hover}", fill=C_BARRA)
            self._hover = None


def _paso_bonito(x: float) -> int:
    if x <= 1:
        return 1
    import math
    e = 10 ** int(math.floor(math.log10(x)))
    for m in (1, 2, 2.5, 5, 10):
        if m * e >= x:
            return max(1, int(m * e))
    return int(10 * e)


# ==========================================================================
# Pestaña ESTADÍSTICAS
# ==========================================================================
class EstadisticasTab(ttk.Frame):
    def __init__(self, parent, reg: R.Registro):
        super().__init__(parent, padding=(12, 10, 12, 8))
        self.reg = reg
        self._periodos: list[tuple[str, str, str]] = []
        self.filas_periodo: list[dict] = []
        self._build()

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        self.rowconfigure(3, weight=1)

        f = ttk.Frame(self)
        f.grid(row=0, column=0, sticky="ew")
        ttk.Label(f, text="Período").pack(side="left")
        self.v_periodo = tk.StringVar(value="Todo")
        self.cb_periodo = ttk.Combobox(f, textvariable=self.v_periodo, state="readonly", width=18)
        self.cb_periodo.pack(side="left", padx=(6, 16))
        self.cb_periodo.bind("<<ComboboxSelected>>", lambda _e: self.recalcular())
        ttk.Label(f, text="Género").pack(side="left")
        self.v_genero = tk.StringVar(value="Todos")
        self.cb_genero = ttk.Combobox(f, textvariable=self.v_genero, state="readonly", width=22)
        self.cb_genero.pack(side="left", padx=(6, 16))
        self.cb_genero.bind("<<ComboboxSelected>>", lambda _e: self.recalcular())
        ttk.Label(f, text="Estado").pack(side="left")
        self.v_estado = tk.StringVar(value="Todos")
        self.cb_estado = ttk.Combobox(f, textvariable=self.v_estado, state="readonly", width=14)
        self.cb_estado.pack(side="left", padx=(6, 16))
        self.cb_estado.bind("<<ComboboxSelected>>", lambda _e: self.recalcular())
        ttk.Button(f, text="Exportar este reporte a Excel…", command=self.exportar).pack(side="right")

        # tarjetas con los números clave
        self.cards = ttk.Frame(self)
        self.cards.grid(row=1, column=0, sticky="ew", pady=(10, 10))
        self.card_vals: dict[str, tuple] = {}
        for i, k in enumerate(("total", "montadas", "sin_montar", "pendientes", "artistas")):
            self.cards.columnconfigure(i, weight=1, uniform="c")
            c = tk.Frame(self.cards, background="#f4f6f9", highlightthickness=1, highlightbackground="#e1e5ea")
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            t = tk.Label(c, text="", background="#f4f6f9", foreground=C_TEXTO2, font=("Segoe UI", 9), anchor="w")
            t.pack(fill="x", padx=12, pady=(8, 0))
            v = tk.Label(c, text="—", background="#f4f6f9", foreground=C_TEXTO, font=("Segoe UI", 20, "bold"), anchor="w")
            v.pack(fill="x", padx=12)
            s = tk.Label(c, text="", background="#f4f6f9", foreground=C_TEXTO2, font=("Segoe UI", 9), anchor="w",
                         justify="left", wraplength=200)
            s.pack(fill="x", padx=12, pady=(0, 8), side="bottom")
            s.bind("<Configure>", lambda e, s=s: s.configure(wraplength=max(80, e.width - 4)))
            self.card_vals[k] = (t, v, s)
            if k == "montadas":
                self.meta_bar = ttk.Progressbar(c, maximum=100)
                self._meta_antes = s

        self.g_tiempo = GraficoBarras(self, "Canciones agregadas", horizontal=False)
        self.g_tiempo.grid(row=2, column=0, sticky="nsew")
        abajo = ttk.Frame(self)
        abajo.grid(row=3, column=0, sticky="nsew", pady=(12, 0))
        for i in range(3):
            abajo.columnconfigure(i, weight=1, uniform="g")
        abajo.rowconfigure(0, weight=1)
        self.g_genero = GraficoBarras(abajo, "Por género", horizontal=True, max_barras=10)
        self.g_genero.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.g_artistas = GraficoBarras(abajo, "Artistas con más canciones", horizontal=True, max_barras=10)
        self.g_artistas.grid(row=0, column=1, sticky="nsew", padx=8)
        cola = ttk.Frame(abajo)
        cola.grid(row=0, column=2, sticky="nsew", padx=(8, 0))
        cola.rowconfigure(1, weight=1)
        cola.columnconfigure(0, weight=1)
        self.v_tercero = tk.StringVar(value="Por estado")
        cb = ttk.Combobox(cola, textvariable=self.v_tercero, values=["Por estado", "Por pack"], state="readonly", width=12)
        cb.grid(row=0, column=0, sticky="e")
        cb.bind("<<ComboboxSelected>>", lambda _e: self._dibujar_tercero())
        self.g_tercero = GraficoBarras(cola, "Por estado", horizontal=True, max_barras=10)
        self.g_tercero.grid(row=1, column=0, sticky="nsew")
        self.st: dict = {}

    def recargar(self) -> None:
        todas = self.reg.todas()
        self._todas = todas
        self._periodos = R.periodos(todas)
        self.cb_periodo["values"] = [p[0] for p in self._periodos]
        if self.v_periodo.get() not in self.cb_periodo["values"]:
            self.v_periodo.set("Todo")
        self.cb_genero["values"] = ["Todos"] + self.reg.generos() + [R.SIN_GENERO]
        if self.v_genero.get() not in self.cb_genero["values"]:
            self.v_genero.set("Todos")
        self.cb_estado["values"] = ["Todos"] + self.reg.estados()
        if self.v_estado.get() not in self.cb_estado["values"]:
            self.v_estado.set("Todos")
        self.recalcular()

    def filtro(self) -> R.Filtro:
        per = next((p for p in self._periodos if p[0] == self.v_periodo.get()), ("Todo", "", ""))
        g = self.v_genero.get()
        e = self.v_estado.get()
        return R.Filtro(genero="" if g == "Todos" else g, estado="" if e == "Todos" else e,
                        desde=per[1], hasta=per[2])

    def recalcular(self) -> None:
        if not hasattr(self, "_todas"):
            return
        f = self.filtro()
        self.filas_periodo = R.filtrar(self._todas, f)
        base_montaje = R.filtrar(self._todas, R.Filtro(genero=f.genero))
        st = R.estadisticas(self.filas_periodo, base_montaje, f.desde, f.hasta,
                            self.reg.meta_mensual(), self.reg.estados())
        self.st = st
        es_mes = self.v_periodo.get() not in ("Todo", "Últimos 7 días", "Últimos 30 días")
        ests = dict(st["estados"])
        periodo_txt = "en total" if self.v_periodo.get() == "Todo" else self.v_periodo.get().lower()

        def card(k, titulo, valor, sub=""):
            t, v, s = self.card_vals[k]
            t.configure(text=titulo)
            v.configure(text=f"{valor:,}".replace(",", ".") if isinstance(valor, int) else valor)
            s.configure(text=sub)

        sub_total = ""
        if st["mejor_dia"] and st["total"]:
            d, n = st["mejor_dia"]
            sub_total = f"Día con más: {d} ({n})"
        if st["sin_fecha"]:
            sub_total += f"{' · ' if sub_total else ''}{st['sin_fecha']} sin fecha"
        card("total", f"Registradas ({periodo_txt})", st["total"], sub_total)

        meta = st["meta"]
        if self.v_periodo.get() == "Todo":
            card("montadas", "Montadas en el canal (total)", ests.get("Montada", 0),
                 f"{(ests.get('Montada', 0) / st['total'] * 100):.0f}% del registro" if st["total"] else "")
            self.meta_bar.pack_forget()
        else:
            m = st["montadas_periodo"]
            sub = "por fecha de montaje"
            if es_mes and meta:
                pct = m / meta * 100
                sub = f"Meta {meta:,}: {pct:.0f}% · faltan {max(0, meta - m):,}".replace(",", ".")
                self.meta_bar["value"] = min(100, pct)
                self.meta_bar.pack(fill="x", padx=12, pady=(2, 4), before=self._meta_antes)
            else:
                self.meta_bar.pack_forget()
            card("montadas", f"Montadas ({periodo_txt})", m, sub)
        card("sin_montar", "Descargadas sin montar", ests.get("Descargada", 0),
             "de las registradas en el período" if self.v_periodo.get() != "Todo" else "listas para montar")
        pend = ests.get("Pendiente", 0) + ests.get("En Proceso", 0)
        card("pendientes", "Pendientes / en proceso", pend,
             f"Pendiente {ests.get('Pendiente', 0)} · En Proceso {ests.get('En Proceso', 0)}")
        card("artistas", "Artistas distintos", st["n_artistas"],
             f"Más canciones: {st['artistas'][0][0]}" if st["artistas"] else "")

        # gráfico de tiempo
        if st["escala"] == "día":
            datos = [(f"{d[8:10]}/{d[5:7]}" if i == 0 or d[8:10] == "01" else d[8:10].lstrip("0"), n,
                      f"{d}: {n} canciones") for i, (d, n) in enumerate(st["tiempo"])]
            sub = "por día, según la fecha de registro"
        else:
            datos = [(R.nombre_mes(ym)[:3] + " " + ym[2:4], n, f"{R.nombre_mes(ym)}: {n} canciones")
                     for ym, n in st["tiempo"]]
            sub = "por mes, según la fecha de registro"
        self.g_tiempo.lbl.configure(text="Canciones agregadas")
        self.g_tiempo.set_datos(datos, sub)

        tot = st["total"] or 1
        self.g_genero.set_datos([(g, n, f"{g}: {n} ({n / tot * 100:.0f}%)") for g, n in st["generos"]],
                                f"{len(st['generos'])} géneros")
        self.g_artistas.set_datos([(a, n, f"{a}: {n} canciones") for a, n in st["artistas"]],
                                  "agrupa colaboraciones bajo el artista principal")
        self._dibujar_tercero()

    def _dibujar_tercero(self) -> None:
        st = self.st
        if not st:
            return
        tot = st["total"] or 1
        if self.v_tercero.get() == "Por pack":
            self.g_tercero.lbl.configure(text="Por pack")
            self.g_tercero.set_datos([(p, n, f"{p}: {n} canciones") for p, n in st["packs"]],
                                     "packs descargados con el programa",
                                     vacio="Aún no hay packs: se llenan al descargar")
        else:
            self.g_tercero.lbl.configure(text="Por estado")
            self.g_tercero.set_datos([(e, n, f"{e}: {n} ({n / tot * 100:.0f}%)") for e, n in st["estados"]],
                                     "estado actual de cada canción")

    def exportar(self) -> None:
        if not self.filas_periodo:
            messagebox.showinfo(APP, "No hay canciones en este período.")
            return
        exportar_excel(self, self.reg, self.filas_periodo, self.filtro().describir())
