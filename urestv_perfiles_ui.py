# -*- coding: utf-8 -*-
"""
Urestv Descargas - ventanas de "Formato de video" y "Revisar / convertir archivos".
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

import urestv_core as core
import urestv_perfiles as P

EXT_VIDEO = (".mp4", ".mov", ".mkv", ".m4v", ".avi", ".webm", ".wmv", ".mts", ".ts", ".flv", ".mpg", ".mpeg")
CARPETA_SALIDA = "Convertidos UresTV"


class PerfilDialog(tk.Toplevel):
    """Elegir el formato con que se guardan los videos: UresTV, Personalizado o Libre."""

    def __init__(self, parent: tk.Misc, cfg: dict):
        super().__init__(parent)
        self.title("Formato de video")
        self.transient(parent)
        self.resizable(True, True)
        self.result: Optional[dict] = None
        self.var_modo = tk.StringVar(value=cfg.get("perfil_modo", P.MODO_URESTV))
        per = P.PerfilVideo.desde_dict(cfg.get("perfil_personal"))
        self.v: dict[str, tk.Variable] = {
            "ancho": tk.StringVar(value=str(per.ancho)), "alto": tk.StringVar(value=str(per.alto)),
            "ajuste": tk.StringVar(value=P.AJUSTES.get(per.ajuste, P.AJUSTES["barras"])),
            "fps": tk.StringVar(value=per.fps), "preset": tk.StringVar(value=per.preset),
            "crf": tk.StringVar(value=str(per.crf)), "perfil": tk.StringVar(value=per.perfil),
            "nivel": tk.StringVar(value=per.nivel), "bt709": tk.BooleanVar(value=per.bt709),
            "audio_kbps": tk.StringVar(value=str(per.audio_kbps)),
            "audio_hz": tk.StringVar(value=str(per.audio_hz)), "faststart": tk.BooleanVar(value=per.faststart),
        }
        self._build(cfg.get("perfil_libre") or P.DEFAULT_LIBRE)
        self._modo_cambio()
        self.grab_set()
        self.wait_visibility()
        self.focus_set()

    def _build(self, libre: str) -> None:
        f = ttk.Frame(self, padding=14)
        f.grid(sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        f.columnconfigure(0, weight=1)

        # 1) UresTV
        ttk.Radiobutton(f, text=P.MODOS[P.MODO_URESTV] + "   — recomendado para el canal",
                        variable=self.var_modo, value=P.MODO_URESTV,
                        command=self._modo_cambio).grid(row=0, column=0, sticky="w")
        ttk.Label(f, text=P.URESTV.resumen() + "\nEs el formato que AutoPowerTV lee sin dejar la duración en 00:00.",
                  style="Hint.TLabel", wraplength=640, justify="left").grid(row=1, column=0, sticky="w", padx=(24, 0))

        # 2) Personalizado
        ttk.Radiobutton(f, text=P.MODOS[P.MODO_PERSONAL] + "   — cambiar parámetros",
                        variable=self.var_modo, value=P.MODO_PERSONAL,
                        command=self._modo_cambio).grid(row=2, column=0, sticky="w", pady=(12, 0))
        self.fr_per = ttk.Frame(f)
        self.fr_per.grid(row=3, column=0, sticky="w", padx=(24, 0), pady=(4, 0))
        g = self.fr_per

        def lab(r, c, t):
            ttk.Label(g, text=t).grid(row=r, column=c, sticky="w", padx=(0, 6), pady=2)

        lab(0, 0, "Resolución")
        res = ttk.Frame(g)
        res.grid(row=0, column=1, sticky="w")
        ttk.Entry(res, textvariable=self.v["ancho"], width=6).pack(side="left")
        ttk.Label(res, text=" x ").pack(side="left")
        ttk.Entry(res, textvariable=self.v["alto"], width=6).pack(side="left")
        self.cb_res = ttk.Combobox(res, width=10, state="readonly",
                                   values=["1920x1080", "1280x720", "854x480"])
        self.cb_res.pack(side="left", padx=(8, 0))
        self.cb_res.bind("<<ComboboxSelected>>", self._res_rapida)
        lab(0, 2, "Si no es 16:9")
        ttk.Combobox(g, textvariable=self.v["ajuste"], values=list(P.AJUSTES.values()),
                     state="readonly", width=30).grid(row=0, column=3, sticky="w")
        lab(1, 0, "Cuadros por segundo")
        ttk.Combobox(g, textvariable=self.v["fps"], values=list(P.FPS_OPCIONES), state="readonly",
                     width=10).grid(row=1, column=1, sticky="w")
        lab(1, 2, "Calidad (CRF, 18-23)")
        ttk.Spinbox(g, textvariable=self.v["crf"], from_=0, to=51, width=6).grid(row=1, column=3, sticky="w")
        lab(2, 0, "Velocidad (preset)")
        ttk.Combobox(g, textvariable=self.v["preset"], values=P.PRESETS, state="readonly",
                     width=10).grid(row=2, column=1, sticky="w")
        lab(2, 2, "Perfil / nivel H.264")
        pn = ttk.Frame(g)
        pn.grid(row=2, column=3, sticky="w")
        ttk.Combobox(pn, textvariable=self.v["perfil"], values=P.PERFILES_H264, state="readonly",
                     width=9).pack(side="left")
        ttk.Combobox(pn, textvariable=self.v["nivel"], values=P.NIVELES_H264, state="readonly",
                     width=5).pack(side="left", padx=(6, 0))
        lab(3, 0, "Audio AAC")
        au = ttk.Frame(g)
        au.grid(row=3, column=1, columnspan=3, sticky="w")
        ttk.Combobox(au, textvariable=self.v["audio_kbps"], values=P.AUDIO_KBPS, state="readonly",
                     width=5).pack(side="left")
        ttk.Label(au, text="kbps   ").pack(side="left")
        ttk.Combobox(au, textvariable=self.v["audio_hz"], values=P.AUDIO_HZ, state="readonly",
                     width=7).pack(side="left")
        ttk.Label(au, text="Hz").pack(side="left")
        chk = ttk.Frame(g)
        chk.grid(row=4, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Checkbutton(chk, text="Color Rec. 709 (estándar de TV HD)", variable=self.v["bt709"]).pack(side="left")
        ttk.Checkbutton(chk, text="+faststart (sin esto AutoPowerTV muestra 00:00)",
                        variable=self.v["faststart"]).pack(side="left", padx=(16, 0))
        ttk.Button(g, text="Volver a los valores de UresTV", command=self._reset_personal).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))

        # 3) Libre
        ttk.Radiobutton(f, text=P.MODOS[P.MODO_LIBRE] + "   — para usuarios avanzados",
                        variable=self.var_modo, value=P.MODO_LIBRE,
                        command=self._modo_cambio).grid(row=4, column=0, sticky="w", pady=(12, 0))
        self.fr_lib = ttk.Frame(f)
        self.fr_lib.grid(row=5, column=0, sticky="nsew", padx=(24, 0), pady=(4, 0))
        f.rowconfigure(5, weight=1)
        self.fr_lib.columnconfigure(0, weight=1)
        ttk.Label(self.fr_lib, style="Hint.TLabel", wraplength=640, justify="left",
                  text="Opciones de ffmpeg que van entre la entrada y la salida. El programa pone solo "
                       "-i (entrada), -f mp4 y el nombre del archivo. Las líneas que empiezan con # se ignoran."
                  ).grid(row=0, column=0, sticky="w")
        self.txt_lib = tk.Text(self.fr_lib, height=5, width=80, wrap="word", font=("Consolas", 9))
        self.txt_lib.grid(row=1, column=0, sticky="nsew")
        self.txt_lib.insert("1.0", libre)
        bl = ttk.Frame(self.fr_lib)
        bl.grid(row=2, column=0, sticky="w", pady=(4, 0))
        ttk.Button(bl, text="Copiar las de UresTV", command=lambda: self._set_libre(P.args_perfil(P.URESTV))).pack(side="left")
        ttk.Button(bl, text="Copiar las de Personalizado", command=self._copiar_personal).pack(side="left", padx=6)

        # botones
        bot = ttk.Frame(f)
        bot.grid(row=6, column=0, sticky="e", pady=(14, 0))
        ttk.Button(bot, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(bot, text="Guardar", style="Accent.TButton", command=self._guardar).pack(side="right", padx=8)
        self.bind("<Escape>", lambda _e: self.destroy())

    # ------------------------------------------------------------------
    def _res_rapida(self, _e=None) -> None:
        w, h = self.cb_res.get().split("x")
        self.v["ancho"].set(w)
        self.v["alto"].set(h)

    def _reset_personal(self) -> None:
        d = P.URESTV.a_dict()
        for k, var in self.v.items():
            var.set(P.AJUSTES[d[k]] if k == "ajuste" else (d[k] if isinstance(var, tk.BooleanVar) else str(d[k])))

    def _set_libre(self, args: list[str]) -> None:
        self.txt_lib.delete("1.0", "end")
        self.txt_lib.insert("1.0", P.texto_args(args))

    def _copiar_personal(self) -> None:
        p, errs = self._leer_personal()
        if errs:
            messagebox.showwarning("Formato de video", "\n".join(errs), parent=self)
            return
        self._set_libre(P.args_perfil(p))

    def _modo_cambio(self) -> None:
        m = self.var_modo.get()
        for fr, activo in ((self.fr_per, m == P.MODO_PERSONAL), (self.fr_lib, m == P.MODO_LIBRE)):
            _habilitar(fr, activo)
        self.txt_lib.configure(state="normal" if m == P.MODO_LIBRE else "disabled",
                               background="white" if m == P.MODO_LIBRE else "#f0f0f0")

    def _leer_personal(self) -> tuple[P.PerfilVideo, list[str]]:
        inv_aj = {v: k for k, v in P.AJUSTES.items()}
        d = {}
        try:
            d = {
                "ancho": int(self.v["ancho"].get()), "alto": int(self.v["alto"].get()),
                "ajuste": inv_aj.get(self.v["ajuste"].get(), "barras"), "fps": self.v["fps"].get(),
                "preset": self.v["preset"].get(), "crf": int(self.v["crf"].get()),
                "perfil": self.v["perfil"].get(), "nivel": self.v["nivel"].get(),
                "bt709": bool(self.v["bt709"].get()), "audio_kbps": int(self.v["audio_kbps"].get()),
                "audio_hz": int(self.v["audio_hz"].get()), "faststart": bool(self.v["faststart"].get()),
            }
        except ValueError:
            return P.PerfilVideo(), ["Revisa que resolución, calidad y audio sean números."]
        p = P.PerfilVideo.desde_dict(d)
        return p, p.validar()

    def _guardar(self) -> None:
        m = self.var_modo.get()
        res = {"perfil_modo": m}
        p, errs = self._leer_personal()
        if m == P.MODO_PERSONAL:
            if errs:
                messagebox.showwarning("Formato de video", "\n".join(errs), parent=self)
                return
            if not p.faststart and not messagebox.askyesno(
                    "Formato de video", "Sin +faststart, AutoPowerTV mostrará la duración en 00:00.\n"
                    "¿Guardar así de todos modos?", parent=self):
                return
        if not errs:
            res["perfil_personal"] = p.a_dict()
        libre = self.txt_lib.get("1.0", "end").strip()
        if m == P.MODO_LIBRE:
            try:
                args = P.leer_libre(libre)
            except ValueError as e:
                messagebox.showwarning("Formato de video", str(e), parent=self)
                return
            falta = [t for t, ok in (("+faststart", "+faststart" in " ".join(args)),
                                     ("libx264 (H.264)", "libx264" in args or "h264" in " ".join(args)),
                                     ("aac", "aac" in args)) if not ok]
            if falta and not messagebox.askyesno(
                    "Formato de video", "Para AutoPowerTV faltan: " + ", ".join(falta) +
                    ".\nEl video podría quedar en 00:00. ¿Guardar así de todos modos?", parent=self):
                return
        res["perfil_libre"] = libre
        self.result = res
        self.destroy()


def _habilitar(widget: tk.Misc, activo: bool) -> None:
    for w in widget.winfo_children():
        try:
            if isinstance(w, ttk.Combobox):
                w.configure(state="readonly" if activo else "disabled")
            else:
                w.configure(state="normal" if activo else "disabled")
        except tk.TclError:
            pass
        _habilitar(w, activo)


class ConvertirVentana(tk.Toplevel):
    """Revisa videos del computador (los de Premiere, CapCut, IA…) y los convierte
    al formato elegido. Los originales nunca se tocan: el resultado queda en una
    subcarpeta «Convertidos UresTV» junto a cada archivo."""

    def __init__(self, parent: tk.Misc, get_ffmpeg: Callable[[], Optional[Path]],
                 get_args: Callable[[], tuple[list[str], str]], on_busy: Callable[[bool], None]):
        super().__init__(parent)
        self.title("Revisar / convertir videos al formato del canal")
        self.geometry("1000x520")
        self.minsize(820, 400)
        self.transient(parent)
        self.get_ffmpeg, self.get_args, self.on_busy = get_ffmpeg, get_args, on_busy
        self.q: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.items: dict[str, dict] = {}     # iid -> {path, rev, out}
        self._n = 0
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._cerrar)
        self.after(100, self._pump)

    def _build(self) -> None:
        f = ttk.Frame(self, padding=10)
        f.pack(fill="both", expand=True)
        f.columnconfigure(0, weight=1)
        f.rowconfigure(2, weight=1)
        ttk.Label(f, style="Hint.TLabel", wraplength=960, justify="left",
                  text="Agrega videos para ver si AutoPowerTV los va a leer bien (✔) o si quedarán en 00:00 (✖). "
                       "«Convertir» los deja en el formato elegido en una subcarpeta «Convertidos UresTV» "
                       "junto a cada archivo; el original no se modifica.").grid(row=0, column=0, sticky="w")
        self.lbl_fmt = ttk.Label(f, style="Hint.TLabel", wraplength=960, justify="left")
        self.lbl_fmt.grid(row=1, column=0, sticky="w", pady=(4, 6))
        box = ttk.Frame(f)
        box.grid(row=2, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        cols = ("archivo", "estado", "detalle")
        self.tree = ttk.Treeview(box, columns=cols, show="headings", selectmode="extended")
        for c, t, w in (("archivo", "Archivo", 280), ("estado", "¿Sirve para AutoPowerTV?", 380), ("detalle", "Detalle", 300)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, minwidth=60, anchor="w", stretch=True)
        sb = ttk.Scrollbar(box, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.tag_configure("ok", foreground="#1b7f3b")
        self.tree.tag_configure("bad", foreground="#b3261e")

        bar = ttk.Frame(f)
        bar.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.btns = [
            ttk.Button(bar, text="Agregar videos…", command=self._agregar),
            ttk.Button(bar, text="Agregar carpeta…", command=self._agregar_carpeta),
            ttk.Button(bar, text="Quitar", command=self._quitar),
        ]
        for b in self.btns:
            b.pack(side="left", padx=(0, 6))
        self.var_todos = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Convertir también los que ya cumplen", variable=self.var_todos).pack(side="left", padx=(12, 0))
        self.btn_stop = ttk.Button(bar, text="Detener", command=self.cancel.set, state="disabled")
        self.btn_stop.pack(side="right")
        self.btn_conv = ttk.Button(bar, text="Convertir", style="Accent.TButton", command=self._convertir)
        self.btn_conv.pack(side="right", padx=6)
        self.btns.append(self.btn_conv)
        foot = ttk.Frame(f)
        foot.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        foot.columnconfigure(0, weight=1)
        self.pb = ttk.Progressbar(foot, maximum=100)
        self.pb.grid(row=0, column=0, sticky="ew")
        self.lbl = ttk.Label(foot, text="", width=46, anchor="e")
        self.lbl.grid(row=0, column=1, padx=(8, 0))
        self._mostrar_formato()

    def _mostrar_formato(self) -> None:
        try:
            _args, desc = self.get_args()
            self.lbl_fmt.configure(text="Formato de salida → " + desc)
        except ValueError as e:
            self.lbl_fmt.configure(text=f"Formato de salida → con errores: {e}")

    # ------------------------------------------------------------------
    def _ffmpeg(self) -> Optional[Path]:
        ff = self.get_ffmpeg()
        if not ff:
            messagebox.showwarning(core.APP_NAME, "Falta ffmpeg. Usa «Actualizar herramientas» en la ventana principal.",
                                   parent=self)
        return ff

    def _agregar(self) -> None:
        fs = filedialog.askopenfilenames(parent=self, title="Videos a revisar",
                                         filetypes=[("Videos", " ".join("*" + e for e in EXT_VIDEO)), ("Todos", "*.*")])
        self._sumar([Path(x) for x in fs])

    def _agregar_carpeta(self) -> None:
        d = filedialog.askdirectory(parent=self, title="Carpeta con videos")
        if d:
            ps = sorted(p for p in Path(d).iterdir()
                        if p.is_file() and p.suffix.lower() in EXT_VIDEO and not p.name.startswith("."))
            if not ps:
                messagebox.showinfo(core.APP_NAME, "No hay videos en esa carpeta.", parent=self)
            self._sumar(ps)

    def _sumar(self, paths: list[Path]) -> None:
        if not paths or self.busy:
            return
        ff = self._ffmpeg()
        if not ff:
            return
        ya = {str(it["path"]) for it in self.items.values()}
        nuevos = []
        for p in paths:
            if str(p) in ya:
                continue
            self._n += 1
            iid = str(self._n)
            self.items[iid] = {"path": p, "rev": None, "out": None}
            self.tree.insert("", "end", iid=iid, values=(p.name, "Revisando…", ""))
            nuevos.append(iid)
        if nuevos:
            self._tarea(lambda: self._revisar(ff, nuevos))

    def _revisar(self, ff: Path, iids: list[str]) -> None:
        for n, iid in enumerate(iids):
            if self.cancel.is_set():
                break
            p = self.items[iid]["path"]
            try:
                rev = core.revisar_archivo(ff, p)
            except Exception as e:
                rev = P.Revision(False, [f"no se pudo leer: {e}"], [], "")
            self.items[iid]["rev"] = rev
            self.q.put(("row", iid))
            self.q.put(("prog", f"Revisando {n + 1} de {len(iids)}", (n + 1) / len(iids)))

    def _quitar(self) -> None:
        if self.busy:
            return
        for iid in self.tree.selection():
            self.tree.delete(iid)
            self.items.pop(iid, None)

    def _convertir(self) -> None:
        if self.busy:
            return
        ff = self._ffmpeg()
        if not ff:
            return
        try:
            args, desc = self.get_args()
        except ValueError as e:
            messagebox.showwarning(core.APP_NAME, f"El formato elegido tiene errores:\n{e}", parent=self)
            return
        self._mostrar_formato()
        sel = set(self.tree.selection())
        base = [iid for iid in self.tree.get_children() if not sel or iid in sel]
        todo = [iid for iid in base
                if self.var_todos.get() or not (self.items[iid]["rev"] and self.items[iid]["rev"].ok)]
        if not todo:
            messagebox.showinfo(core.APP_NAME, "Todos cumplen ya. Marca «Convertir también los que ya cumplen» "
                                "si igual quieres convertirlos.", parent=self)
            return
        self._tarea(lambda: self._conv_trabajo(ff, args, todo))

    def _conv_trabajo(self, ff: Path, args: list[str], iids: list[str]) -> None:
        total = len(iids)
        for n, iid in enumerate(iids):
            if self.cancel.is_set():
                break
            it = self.items[iid]
            src: Path = it["path"]

            def prog(text: str, frac: float, n=n, iid=iid) -> None:
                self.q.put(("estado", iid, text))
                self.q.put(("prog", f"{n + 1} de {total}: {text}", (n + frac) / total))

            try:
                out = core.convert_local(ff, src, src.parent / CARPETA_SALIDA, args, self.cancel, prog)
                it["out"] = out
                rev = core.revisar_archivo(ff, out)
                rev.avisos.insert(0, f"guardado en {CARPETA_SALIDA}")
                it["rev"] = rev
            except core.Cancelled:
                self.q.put(("estado", iid, "Detenido"))
                break
            except Exception as e:
                it["rev"] = P.Revision(False, [str(e)], [], "")
            self.q.put(("row", iid))

    def _tarea(self, fn: Callable[[], None]) -> None:
        self.cancel.clear()
        self._set_busy(True)

        def run():
            try:
                fn()
            finally:
                self.q.put(("fin",))
        threading.Thread(target=run, daemon=True).start()

    def _set_busy(self, b: bool) -> None:
        self.busy = b
        for x in self.btns:
            x.configure(state="disabled" if b else "normal")
        self.btn_stop.configure(state="normal" if b else "disabled")
        self.on_busy(b)

    def _pump(self) -> None:
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "row" and self.tree.exists(m[1]):
                    it = self.items[m[1]]
                    rev: Optional[P.Revision] = it["rev"]
                    nombre = it["path"].name + (f"  →  {it['out'].name}" if it["out"] else "")
                    self.tree.item(m[1], values=(nombre, rev.texto if rev else "", rev.resumen if rev else ""),
                                   tags=(("ok",) if rev and rev.ok else ("bad",)))
                elif m[0] == "estado" and self.tree.exists(m[1]):
                    self.tree.set(m[1], "estado", m[2])
                elif m[0] == "prog":
                    self.lbl.configure(text=m[1])
                    self.pb["value"] = max(0, min(100, m[2] * 100))
                elif m[0] == "fin":
                    self._set_busy(False)
                    ok = sum(1 for it in self.items.values() if it["rev"] and it["rev"].ok)
                    self.lbl.configure(text=f"{ok} de {len(self.items)} sirven para AutoPowerTV")
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(100, self._pump)

    def _cerrar(self) -> None:
        if self.busy:
            if not messagebox.askyesno(core.APP_NAME, "Hay un trabajo en curso. ¿Detenerlo y cerrar?", parent=self):
                return
            self.cancel.set()
            self.on_busy(False)
        self.destroy()
