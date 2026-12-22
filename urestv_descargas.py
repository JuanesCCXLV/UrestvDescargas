# -*- coding: utf-8 -*-
"""
Urestv Descargas - programa de escritorio para armar los packs de música del canal.

Flujo:  1) pegas/abres la lista  ->  2) "Buscar videos"  ->  3) revisas lo marcado con ⚠
        ->  4) "Descargar"  ->  los videos quedan en 1920x1080 listos para la cabecera.

Pestañas "Registro" y "Estadísticas": llevan la cuenta de todo lo descargado/montado
(base de datos registro.db), con importar/exportar Excel. Ver urestv_registro*.py.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import urestv_core as core
import urestv_perfiles as PERF
import urestv_perfiles_ui as PUI
import urestv_registro as R
import urestv_registro_ui as RUI

CFG_PATH = core.data_dir() / "config.json"
SESSION_PATH = core.data_dir() / "sesion.json"   # búsqueda y revisión en curso (se guarda sola)
SEARCH_WORKERS = 4

HELP_LIST = (
    "Una canción por línea:  Artista - Canción\n"
    "Para forzar un video exacto, agrega  | enlace de YouTube  al final de la línea."
)


def load_cfg() -> dict:
    try:
        return json.loads(CFG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_cfg(cfg: dict) -> None:
    try:
        CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def open_path(p: Path) -> None:
    try:
        if core.IS_WIN:
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception as e:
        messagebox.showerror(core.APP_NAME, f"No pude abrir:\n{p}\n\n{e}")


def default_base() -> str:
    if core.IS_WIN and Path("D:/MUSICA").exists():
        return r"D:\MUSICA"
    for name in ("Videos", "Music"):
        p = Path.home() / name
        if p.exists():
            return str(p / "MUSICA")
    return str(Path.home() / "MUSICA")


class App:
    # ------------------------------------------------------------------ setup
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.cfg = load_cfg()
        core.USAR_GPU = bool(self.cfg.get("usar_gpu", True))
        self.gpu = None
        self.lib = core.Library()
        self.reg = R.Registro()
        self.reg_cache: dict[str, str] = {}
        self._stats_sucias = True
        if self.reg.nueva and self.lib.items:
            try:
                n = self.reg.migrar_biblioteca(self.lib.items)
                if n:
                    root.after(600, lambda: self.log(f"Registro creado: se pasaron {n} canciones de la biblioteca anterior."))
            except Exception:
                pass
        self.songs: list[core.Song] = []
        self.cancel = threading.Event()
        self.busy = False
        self.ytdlp = self.ffmpeg = self.deno = None
        self.last_report: Path | None = None
        self.sel_index = -1
        self._autoupdated = False
        self.stop_reason = ""          # "bloqueo" | "disco" | "" (por qué se detuvo solo)
        self._apply_yt_cfg()

        root.title(f"{core.APP_NAME} {core.APP_VERSION}")
        root.geometry(self.cfg.get("geometry", "1240x780"))
        root.minsize(1100, 680)
        self._style()
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self._pump)
        root.after(400, self.check_tools)
        root.after(800, self.offer_restore)

    def _style(self) -> None:
        st = ttk.Style()
        try:
            st.theme_use("vista" if core.IS_WIN else "clam")
        except tk.TclError:
            pass
        st.configure("Treeview", rowheight=26)
        st.configure("Accent.TButton", font=("Segoe UI", 10, "bold"), padding=(14, 7))
        st.configure("Big.TButton", padding=(12, 6))
        st.configure("Hint.TLabel", foreground="#666666")
        st.configure("Title.TLabel", font=("Segoe UI", 11, "bold"))

    def _build(self) -> None:
        r = self.root
        r.columnconfigure(0, weight=1)
        r.rowconfigure(1, weight=1)

        # ---- barra de herramientas -------------------------------------
        top = ttk.Frame(r, padding=(12, 8, 12, 0))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(0, weight=1)
        self.lbl_tools = ttk.Label(top, text="Revisando herramientas…", style="Hint.TLabel")
        self.lbl_tools.grid(row=0, column=0, sticky="w")
        self.btn_yt = ttk.Button(top, text="Conexión con YouTube…", command=self.open_yt_cfg)
        self.btn_yt.grid(row=0, column=1, sticky="e", padx=(0, 6))
        self.btn_conv = ttk.Button(top, text="Revisar / convertir videos…", command=self.open_convert)
        self.btn_conv.grid(row=0, column=2, sticky="e", padx=(0, 6))
        self.btn_tools = ttk.Button(top, text="Actualizar herramientas", command=self.update_tools)
        self.btn_tools.grid(row=0, column=3, sticky="e")

        # ---- pestañas: Descargar / Registro / Estadísticas -----------------
        self.nb = ttk.Notebook(r)
        self.nb.grid(row=1, column=0, sticky="nsew", padx=8, pady=(6, 8))
        tab = ttk.Frame(self.nb)
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(0, weight=1)
        self.nb.add(tab, text="  Descargar  ")
        self.tab_reg = RUI.RegistroTab(self.nb, self.reg, on_cambio=self._registro_cambio)
        self.nb.add(self.tab_reg, text="  Registro  ")
        self.tab_stats = RUI.EstadisticasTab(self.nb, self.reg)
        self.nb.add(self.tab_stats, text="  Estadísticas  ")
        self.nb.bind("<<NotebookTabChanged>>", self._on_tab)

        # ---- cuerpo: lista a la izquierda, resultados a la derecha -------
        body = ttk.Frame(tab, padding=(4, 8, 4, 4))
        body.grid(row=0, column=0, sticky="nsew")
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 12))
        left.rowconfigure(2, weight=1)
        ttk.Label(left, text="1. Lista de canciones", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(left, text=HELP_LIST, style="Hint.TLabel", wraplength=290, justify="left").grid(
            row=1, column=0, sticky="w", pady=(2, 6))
        box = ttk.Frame(left)
        box.grid(row=2, column=0, sticky="nsew")
        box.rowconfigure(0, weight=1)
        self.txt = tk.Text(box, width=36, height=10, wrap="none", undo=True, font=("Segoe UI", 10))
        sb = ttk.Scrollbar(box, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.txt.insert("1.0", self.cfg.get("list_text", ""))
        row = ttk.Frame(left)
        row.grid(row=3, column=0, sticky="ew", pady=(6, 8))
        ttk.Button(row, text="Abrir .txt…", command=self.open_list).pack(side="left")
        ttk.Button(row, text="Limpiar", command=lambda: self.txt.delete("1.0", "end")).pack(side="left", padx=6)
        self.btn_search = ttk.Button(left, text="2. Buscar videos", style="Accent.TButton", command=self.start_search)
        self.btn_search.grid(row=4, column=0, sticky="ew")

        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=3)
        right.rowconfigure(3, weight=1)
        ttk.Label(right, text="3. Revisa lo encontrado (⚠ = conviene mirarlo)", style="Title.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 4))
        cols = ("n", "estado", "pedida", "registro", "video", "canal", "dur")
        self.tree = ttk.Treeview(right, columns=cols, show="headings", selectmode="browse")
        for c, t, w, a_ in (("n", "#", 32, "e"), ("estado", "Estado", 150, "w"),
                            ("pedida", "Canción pedida", 190, "w"), ("registro", "En el registro", 140, "w"),
                            ("video", "Video elegido", 230, "w"),
                            ("canal", "Canal", 100, "w"), ("dur", "Dur.", 44, "e")):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, minwidth=30, anchor=a_, stretch=(c in ("pedida", "video")))
        ysb = ttk.Scrollbar(right, command=self.tree.yview)
        self.tree.configure(yscrollcommand=ysb.set)
        self.tree.grid(row=1, column=0, sticky="nsew")
        ysb.grid(row=1, column=1, sticky="ns")
        self.tree.tag_configure("ok", foreground="#1b7f3b")
        self.tree.tag_configure("review", background="#fff3cd")
        self.tree.tag_configure("err", foreground="#b3261e")
        self.tree.tag_configure("skip", foreground="#777777")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        ttk.Label(right, text="Otras opciones para la canción seleccionada (doble clic para elegir otra)",
                  style="Hint.TLabel").grid(row=2, column=0, sticky="w", pady=(8, 2))
        self.alt = ttk.Treeview(right, columns=("video", "canal", "dur", "notas"), show="headings",
                                selectmode="browse", height=4)
        for c, t, w in (("video", "Video", 250), ("canal", "Canal", 110), ("dur", "Dur.", 48), ("notas", "Avisos", 220)):
            self.alt.heading(c, text=t)
            self.alt.column(c, width=w, minwidth=30, anchor="e" if c == "dur" else "w", stretch=(c in ("video", "notas")))
        self.alt.grid(row=3, column=0, sticky="nsew")
        self.alt.tag_configure("chosen", background="#dff0d8")
        self.alt.bind("<Double-1>", self.choose_alt)
        bar = ttk.Frame(right)
        bar.grid(row=4, column=0, sticky="nw", pady=(6, 0))
        ttk.Button(bar, text="Usar la opción marcada", command=self.choose_alt).pack(side="left")
        ttk.Button(bar, text="Ver en el navegador", command=self.preview).pack(side="left", padx=6)
        ttk.Button(bar, text="Pegar otro enlace…", command=self.paste_link).pack(side="left")
        ttk.Button(bar, text="Quitar de la lista", command=self.remove_song).pack(side="left", padx=6)

        # ---- franja de destino y formato ---------------------------------
        opts = ttk.LabelFrame(tab, text="Destino y formato", padding=(10, 4, 10, 6))
        opts.grid(row=1, column=0, sticky="ew", padx=4, pady=(4, 6))
        opts.columnconfigure(1, weight=1)
        ttk.Label(opts, text="Nombre del pack").grid(row=0, column=0, sticky="w")
        self.var_pack = tk.StringVar(value=self.cfg.get("pack", ""))
        ttk.Entry(opts, textvariable=self.var_pack, width=28).grid(row=1, column=0, sticky="ew", padx=(0, 12))
        ttk.Label(opts, text="Carpeta base").grid(row=0, column=1, sticky="w")
        self.var_base = tk.StringVar(value=self.cfg.get("base", default_base()))
        ttk.Entry(opts, textvariable=self.var_base).grid(row=1, column=1, sticky="ew")
        ttk.Button(opts, text="…", width=3, command=self.pick_base).grid(row=1, column=2, padx=(4, 16))
        self.var_fmt = tk.StringVar(value=self.cfg.get("fmt", "video"))
        vrow = ttk.Frame(opts)
        vrow.grid(row=0, column=3, sticky="w")
        ttk.Radiobutton(vrow, text="Video MP4:", variable=self.var_fmt, value="video").pack(side="left")
        self.lbl_perfil = ttk.Label(vrow, text="", font=("Segoe UI", 9, "bold"))
        self.lbl_perfil.pack(side="left", padx=(4, 6))
        self.btn_perfil = ttk.Button(vrow, text="Formato…", command=self.pick_profile)
        self.btn_perfil.pack(side="left")
        ttk.Radiobutton(opts, text="Solo audio MP3", variable=self.var_fmt,
                        value="audio").grid(row=1, column=3, sticky="w")
        self.var_redo = tk.BooleanVar(value=self.cfg.get("redo", False))
        ttk.Checkbutton(opts, text="Volver a descargar\naunque ya exista", variable=self.var_redo).grid(
            row=0, column=4, rowspan=2, sticky="w", padx=(16, 0))
        ttk.Label(opts, text="Género (para el registro)").grid(row=0, column=5, sticky="w", padx=(16, 0))
        self.var_genero = tk.StringVar(value=self.cfg.get("genero", ""))
        self.cb_genero = ttk.Combobox(opts, textvariable=self.var_genero, width=24,
                                      values=[""] + self.reg.generos())
        self.cb_genero.grid(row=1, column=5, sticky="w", padx=(16, 0))
        self.lbl_dest = ttk.Label(opts, style="Hint.TLabel")
        self.lbl_dest.grid(row=2, column=0, columnspan=6, sticky="w", pady=(4, 0))
        self.lbl_perfil_det = ttk.Label(opts, style="Hint.TLabel")
        self.lbl_perfil_det.grid(row=3, column=0, columnspan=6, sticky="w")
        self._upd_perfil()
        self.var_pack.trace_add("write", lambda *_: self._upd_dest())
        self.var_base.trace_add("write", lambda *_: self._upd_dest())
        self._upd_dest()

        # ---- pie ---------------------------------------------------------
        foot = ttk.Frame(tab, padding=(4, 0, 4, 6))
        foot.grid(row=2, column=0, sticky="ew")
        foot.columnconfigure(1, weight=1)
        self.btn_dl = ttk.Button(foot, text="4. Descargar", style="Accent.TButton", command=self.start_download)
        self.btn_dl.grid(row=0, column=0, padx=(0, 10))
        self.pb = ttk.Progressbar(foot, maximum=100)
        self.pb.grid(row=0, column=1, sticky="ew")
        self.lbl_prog = ttk.Label(foot, text="", width=38, anchor="e")
        self.lbl_prog.grid(row=0, column=2, padx=8)
        self.btn_stop = ttk.Button(foot, text="Detener", command=self.stop, state="disabled")
        self.btn_stop.grid(row=0, column=3)
        self.btn_folder = ttk.Button(foot, text="Abrir carpeta", command=self.open_dest)
        self.btn_folder.grid(row=0, column=4, padx=(10, 0))
        self.btn_report = ttk.Button(foot, text="Ver reporte", command=self.open_report, state="disabled")
        self.btn_report.grid(row=0, column=5, padx=(6, 0))
        self.log_box = tk.Text(foot, height=3, state="disabled", font=("Consolas", 9), background="#f6f6f6")
        self.log_box.grid(row=1, column=0, columnspan=6, sticky="ew", pady=(8, 0))

    # ----------------------------------------------------------- registro
    def _on_tab(self, _e=None) -> None:
        actual = self.nb.index(self.nb.select())
        if actual == 2 and self._stats_sucias:
            self._stats_sucias = False
            self.tab_stats.recargar()
        elif actual == 0:
            self.cb_genero["values"] = [""] + self.reg.generos()

    def _registro_cambio(self) -> None:
        """Algo cambió en el registro: refresca lo que dependa de él."""
        self._stats_sucias = True
        self.reg_cache.clear()
        for i in range(len(self.songs)):
            self.update_row(i)

    def reg_text(self, s: core.Song) -> str:
        k = s.key
        if k not in self.reg_cache:
            try:
                prev = self.reg.por_clave(s.artist, s.title)
            except Exception:
                prev = []
            if prev:
                r = prev[-1]
                fecha = r["fecha_montaje"] if r["estado"] == "Montada" and r["fecha_montaje"] else r["fecha_registro"]
                self.reg_cache[k] = f"{r['estado']}" + (f" {fecha[8:10]}/{fecha[5:7]}" if fecha else "")
            else:
                self.reg_cache[k] = ""
        return self.reg_cache[k]

    # ---------------------------------------------------------------- sesión
    def save_session(self) -> None:
        """Guarda la lista buscada/revisada para no perderla si el PC se apaga o se suspende."""
        if not self.songs:
            return
        try:
            core.save_session(SESSION_PATH, {
                "pack": self.var_pack.get(), "base": self.var_base.get(), "fmt": self.var_fmt.get(),
                "fecha": core.datetime.now().strftime("%Y-%m-%d %H:%M"),
                "songs": [core.song_to_dict(x) for x in self.songs],
            })
        except Exception as e:
            self.log(f"No pude guardar la sesión: {e}")

    @staticmethod
    def _pendientes(songs: list) -> int:
        return sum(1 for x in songs if x.current is not None and x.status != "OK" and not x.status.startswith("Ya"))

    def offer_restore(self) -> None:
        d = core.load_session(SESSION_PATH)
        if not d or not d.get("songs") or self.songs:
            return
        songs = d["songs"]
        pend = self._pendientes(songs)
        if not pend:
            return
        hechas = sum(1 for x in songs if x.status == "OK" or x.status.startswith("Ya"))
        if not messagebox.askyesno(
                core.APP_NAME,
                f"Hay una sesión sin terminar del {d.get('fecha', '')}:\n\n"
                f"Pack: {d.get('pack') or '(sin nombre)'}\n"
                f"{len(songs)} canciones · {hechas} ya descargadas · {pend} por descargar\n\n"
                "Se conservan los videos que se eligieron y revisaron.\n¿Recuperarla?"):
            self.log("Sesión anterior no recuperada (sigue guardada hasta la próxima búsqueda).")
            return
        self.songs = songs
        if d.get("pack"):
            self.var_pack.set(d["pack"])
        if d.get("base"):
            self.var_base.set(d["base"])
        if d.get("fmt"):
            self.var_fmt.set(d["fmt"])
        self.reg_cache.clear()
        self.refill_tree()
        n_rev = sum(1 for x in songs if x.status == "Revisar")
        self.log(f"Sesión recuperada: {hechas} ya descargadas, {pend} por descargar"
                 + (f", {n_rev} aún por revisar (⚠)." if n_rev else ". Pulsa «4. Descargar» para seguir."))
        self.set_progress(f"Sesión recuperada: faltan {pend}", hechas / max(1, len(songs)))

    # --------------------------------------------------------------- helpers
    def log(self, msg: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def dest_dir(self) -> Path:
        return Path(self.var_base.get().strip() or ".") / core.safe_filename(self.var_pack.get().strip() or "SIN NOMBRE")

    def _upd_dest(self) -> None:
        self.lbl_dest.configure(text=f"Se guardará en:  {self.dest_dir()}")

    def video_args(self) -> tuple[list[str], str, str]:
        """(opciones de ffmpeg, clave del formato, descripción) según el formato elegido."""
        return PERF.resolver(self.cfg)

    def _upd_perfil(self) -> None:
        self.lbl_perfil.configure(text=PERF.nombre_modo(self.cfg).split(" (")[0])
        try:
            _a, _k, desc = self.video_args()
        except ValueError as e:
            desc = f"⚠ El formato tiene errores: {e}"
        self.lbl_perfil_det.configure(text="Formato del video:  " + desc[:220])

    def pick_profile(self) -> None:
        if self.busy:
            return
        d = PUI.PerfilDialog(self.root, self.cfg)
        self.root.wait_window(d)
        if d.result:
            self.cfg.update(d.result)
            self.var_fmt.set("video")
            self.save_state()
            self._upd_perfil()
            self.log("Formato de video: " + PERF.nombre_modo(self.cfg))

    def _apply_yt_cfg(self) -> None:
        core.YTDLP_AUTH = core.auth_args(self.cfg.get("yt_navegador", ""), self.cfg.get("yt_cookies", ""))

    def open_yt_cfg(self) -> None:
        if self.busy:
            return
        d = YouTubeDialog(self.root, self.cfg, lambda: self.ytdlp)
        self.root.wait_window(d)
        if d.result is not None:
            self.cfg.update(d.result)
            self._apply_yt_cfg()
            self.save_state()
            how = (f"archivo {Path(self.cfg['yt_cookies']).name}" if self.cfg.get("yt_cookies")
                   else self.cfg.get("yt_navegador") or "sin sesión")
            self.log(f"Conexión con YouTube: {how} · pausa entre canciones {self.cfg.get('pausa', 5)} s")

    def open_convert(self) -> None:
        if self.busy:
            return
        w = getattr(self, "_conv_win", None)
        if w is not None and w.winfo_exists():
            w.lift()
            return

        def args():
            a, _k, desc = self.video_args()
            return a, desc
        self._conv_win = PUI.ConvertirVentana(self.root, lambda: self.ffmpeg, args, self.set_busy)

    def pick_base(self) -> None:
        d = filedialog.askdirectory(initialdir=self.var_base.get() or None, title="Carpeta base de la música")
        if d:
            self.var_base.set(os.path.normpath(d))

    def open_list(self) -> None:
        f = filedialog.askopenfilename(title="Abrir lista", filetypes=[("Texto", "*.txt"), ("Todos", "*.*")])
        if not f:
            return
        for enc in ("utf-8-sig", "cp1252"):
            try:
                text = Path(f).read_text(encoding=enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            messagebox.showerror(core.APP_NAME, "No pude leer ese archivo.")
            return
        self.txt.delete("1.0", "end")
        self.txt.insert("1.0", text)
        if not self.var_pack.get().strip():
            stem = Path(f).stem.replace("lista_", "").replace("_", " ").upper()
            self.var_pack.set("MUSICA " + stem if not stem.startswith("MUSICA") else stem)

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        st = "disabled" if busy else "normal"
        for b in (self.btn_search, self.btn_dl, self.btn_tools, self.btn_conv, self.btn_perfil, self.btn_yt):
            b.configure(state=st)
        self.btn_stop.configure(state="normal" if busy else "disabled")
        if not busy and self.sel_index >= 0:
            self.fill_alt(self.sel_index)

    def set_progress(self, text: str, frac: float | None) -> None:
        self.lbl_prog.configure(text=text)
        if frac is not None:
            self.pb["value"] = max(0, min(100, frac * 100))

    @staticmethod
    def status_text(s: core.Song) -> str:
        st = s.status
        if st == "OK":
            return "✔ Listo"
        if st == "Revisar":
            return "⚠ Revisar"
        if st == "Buscada":
            return "✓ Encontrada"
        if st == "Error":
            return "✖ " + (s.error or "Error")[:70]
        if st == "No encontrada":
            return "✖ " + (s.error or "No encontrada")[:70]
        if st.startswith("Ya"):
            return "● " + st
        return st

    @staticmethod
    def status_tag(s: core.Song) -> tuple:
        st = s.status
        if st == "OK":
            return ("ok",)
        if st == "Revisar":
            return ("review",)
        if st in ("Error", "No encontrada"):
            return ("err",)
        if st.startswith("Ya"):
            return ("skip",)
        return ()

    def row_values(self, i: int) -> tuple:
        s = self.songs[i]
        c = s.current
        return (i + 1, self.status_text(s), s.query, self.reg_text(s), c.title if c else "",
                c.channel if c else "", c.duration_str if c else "")

    def refill_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for i, s in enumerate(self.songs):
            self.tree.insert("", "end", iid=str(i), values=self.row_values(i), tags=self.status_tag(s))
        self.alt.delete(*self.alt.get_children())

    def update_row(self, i: int) -> None:
        if 0 <= i < len(self.songs) and self.tree.exists(str(i)):
            s = self.songs[i]
            self.tree.item(str(i), values=self.row_values(i), tags=self.status_tag(s))
            if i == self.sel_index and not self.busy:
                self.fill_alt(i)

    # ------------------------------------------------------ alternativas/edición
    def on_select(self, _e=None) -> None:
        sel = self.tree.selection()
        self.sel_index = int(sel[0]) if sel else -1
        self.fill_alt(self.sel_index)

    def fill_alt(self, i: int) -> None:
        self.alt.delete(*self.alt.get_children())
        if i < 0 or i >= len(self.songs):
            return
        s = self.songs[i]
        for k, c in enumerate(s.candidates):
            self.alt.insert("", "end", iid=str(k), tags=("chosen",) if k == s.chosen else (),
                            values=(("★ " if k == s.chosen else "") + c.title, c.channel, c.duration_str,
                                    "; ".join(c.notes)))

    def choose_alt(self, _e=None) -> None:
        if self.busy:
            return
        sel = self.alt.selection()
        if self.sel_index < 0 or not sel:
            return
        s = self.songs[self.sel_index]
        s.chosen = int(sel[0])
        s.needs_review = False
        if s.status in ("Revisar", "Buscada", "Pendiente"):
            s.status = "Buscada"
        self.update_row(self.sel_index)
        self.save_session()

    def preview(self) -> None:
        if self.sel_index < 0:
            return
        s = self.songs[self.sel_index]
        sel = self.alt.selection()
        c = s.candidates[int(sel[0])] if sel else s.current
        if c:
            webbrowser.open(c.url)

    def paste_link(self) -> None:
        if self.busy or self.sel_index < 0 or not self.ytdlp:
            return
        url = simpledialog.askstring(core.APP_NAME, "Pega el enlace de YouTube del video correcto:", parent=self.root)
        if not url or not url.strip().lower().startswith("http"):
            return
        i = self.sel_index
        s = self.songs[i]
        self.set_busy(True)
        self.set_progress("Leyendo el enlace…", None)

        def work():
            try:
                tmp = core.Song(query=s.query, artist=s.artist, title=s.title, forced_url=url.strip())
                core.search_candidates(self.ytdlp, tmp)
                s.candidates.insert(0, tmp.candidates[0])
                s.chosen, s.needs_review, s.status, s.error = 0, False, "Buscada", ""
            except Exception as e:
                self.q.put(("log", f"Enlace no válido: {e}"))
            self.q.put(("row", i))
            self.q.put(("session",))
            self.q.put(("idle", ""))
        threading.Thread(target=work, daemon=True).start()

    def remove_song(self) -> None:
        if self.busy or self.sel_index < 0:
            return
        del self.songs[self.sel_index]
        self.sel_index = -1
        self.refill_tree()
        self.save_session()

    # --------------------------------------------------------------- herramientas
    def check_tools(self) -> None:
        def work():
            found = {n: core.find_tool(n) for n in ("yt-dlp", "ffmpeg", "deno")}
            ver = core.tool_version(found["yt-dlp"]) if found["yt-dlp"] else ""
            self.q.put(("tools", found, ver))
            if found["ffmpeg"] and core.USAR_GPU:
                self.q.put(("gpu", core.nvenc_disponible(found["ffmpeg"]), ver))
        threading.Thread(target=work, daemon=True).start()

    def _tools_label(self, ver: str = "") -> None:
        def mark(p, extra=""):
            return ("✔" + extra) if p else "✖ falta"
        age = core.ytdlp_age_days(ver)
        extra = f" {ver}" if ver else ""
        self.lbl_tools.configure(
            text=f"Herramientas →  yt-dlp {mark(self.ytdlp, extra)}   ·   ffmpeg {mark(self.ffmpeg)}   ·   "
                 f"Deno {mark(self.deno)}" + (f"   (yt-dlp tiene {age} días)" if age and age > 30 else "")
            + ("   ·   GPU NVIDIA ✔ (conversión rápida)" if self.gpu
               else "   ·   GPU: no (convierte con el procesador)" if self.gpu is False else ""))

    def _install(self, names: list[str], then=None) -> None:
        """Instala/actualiza herramientas en segundo plano."""
        self.set_busy(True)

        def work():
            fns = {"yt-dlp": core.install_ytdlp, "ffmpeg": core.install_ffmpeg, "deno": core.install_deno}
            err = None
            for n in names:
                try:
                    self.q.put(("log", f"Instalando {n}…"))
                    fns[n](lambda t, f: self.q.put(("prog", t, f)))
                    self.q.put(("log", f"{n} listo."))
                except Exception as e:
                    err = f"{n}: {e}"
                    self.q.put(("log", f"No se pudo instalar {err}"))
            self.q.put(("installed", err, then))
        threading.Thread(target=work, daemon=True).start()

    def update_tools(self) -> None:
        if not core.IS_WIN:
            messagebox.showinfo(core.APP_NAME, "La instalación automática solo funciona en Windows.")
            return
        names = ["yt-dlp"] + [n for n, p in (("ffmpeg", self.ffmpeg), ("deno", self.deno)) if not p]
        self._install(names)

    def ensure_tools(self, need_ffmpeg: bool) -> bool:
        missing = [n for n, p in (("yt-dlp", self.ytdlp), ("ffmpeg", self.ffmpeg if need_ffmpeg else True))
                   if not p]
        if not missing:
            return True
        if core.IS_WIN and messagebox.askyesno(
                core.APP_NAME, "Faltan herramientas (" + ", ".join(missing) + ").\n¿Las instalo ahora? "
                "Es una sola vez y se bajan de sus páginas oficiales."):
            self._install(missing + ([] if self.deno else ["deno"]))
        else:
            messagebox.showwarning(core.APP_NAME, "Faltan: " + ", ".join(missing))
        return False

    # -------------------------------------------------------------- buscar
    def start_search(self) -> None:
        if self.busy:
            return
        songs, warns = core.parse_list(self.txt.get("1.0", "end"))
        if not songs:
            messagebox.showinfo(core.APP_NAME, "Escribe o abre primero la lista de canciones.")
            return
        if not self.ensure_tools(need_ffmpeg=False):
            return
        # Las canciones que ya se buscaron (y quizá se revisaron) conservan su video elegido:
        # solo se buscan las nuevas y las que fallaron (por ejemplo por un bloqueo de YouTube).
        previas = {x.key: x for x in self.songs if x.current is not None}
        nuevas_claves = {x.key for x in songs}
        perdidas = sum(1 for k, x in previas.items() if k not in nuevas_claves
                       and x.status != "OK" and not x.status.startswith("Ya"))
        if perdidas and not messagebox.askyesno(
                core.APP_NAME, f"{perdidas} canciones ya buscadas y sin descargar ya no están en la lista "
                "y se quitarán de la tabla.\n\n¿Seguir?"):
            return
        conservadas = 0
        for x in songs:
            p = previas.get(x.key)
            if p is not None and not x.forced_url:
                x.candidates, x.chosen, x.needs_review = p.candidates, p.chosen, p.needs_review
                x.status = "Revisar" if p.status == "Revisar" else "Buscada"
                conservadas += 1
        # Lo que ya está en la carpeta del pack no se vuelve a buscar.
        if not self.var_redo.get():
            ext = ".mp4" if self.var_fmt.get() == "video" else ".mp3"
            dest = self.dest_dir()
            for x in songs:
                f = dest / f"{x.filename}{ext}"
                if f.is_file():
                    x.status, x.output = "Ya existe en este pack", f
        self.songs = songs
        self.sel_index = -1
        self.reg_cache.clear()
        self.refill_tree()
        ya = [s for s in songs if self.reg_text(s)]
        if ya:
            self.log(f"{len(ya)} de {len(songs)} canciones ya aparecen en el registro (columna «En el registro»).")
        for w in warns:
            self.log(w)
        if conservadas:
            self.log(f"{conservadas} canciones conservan el video que ya tenían elegido; solo se buscan las demás.")
        self.cancel.clear()
        self.set_busy(True)
        total = len(songs)
        self.set_progress(f"Buscando 0 de {total}", 0)
        done = {"n": 0, "bloq": 0}
        lock = threading.Lock()
        self.stop_reason = ""

        def one(i: int) -> None:
            s = self.songs[i]
            if s.status.startswith("Ya") or (s.current is not None and s.status in ("Buscada", "Revisar")):
                pass
            elif self.cancel.is_set():
                s.status = "Detenida"
            else:
                s.status = "Buscando…"
                self.q.put(("row", i))
                try:
                    core.search_candidates(self.ytdlp, s)
                    s.status = "Revisar" if s.needs_review else "Buscada"
                    with lock:
                        done["bloq"] = 0
                except core.YouTubeBlocked as e:
                    s.status, s.error = "Pendiente", str(e)
                    with lock:
                        done["bloq"] += 1
                        if done["bloq"] >= 4 and not self.cancel.is_set():
                            self.stop_reason = "bloqueo"
                            self.cancel.set()
                except Exception as e:
                    s.status, s.error = "No encontrada", str(e)
            with lock:
                done["n"] += 1
                n = done["n"]
            self.q.put(("row", i))
            self.q.put(("prog", f"Buscando {n} de {total}", n / total))
            if n % 25 == 0:
                self.q.put(("session",))

        def work():
            with core.KeepAwake(), ThreadPoolExecutor(SEARCH_WORKERS) as ex:
                list(ex.map(one, range(total)))
            self.q.put(("search_done",))
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ descargar
    def start_download(self) -> None:
        if self.busy:
            return
        if not self.songs:
            messagebox.showinfo(core.APP_NAME, "Primero busca los videos (paso 2).")
            return
        if not self.var_pack.get().strip():
            messagebox.showinfo(core.APP_NAME, "Escribe el nombre del pack (por ejemplo MUSICA DICIEMBRE 3).")
            return
        fmt = self.var_fmt.get()
        vargs, fmt_key = None, "audio"
        if fmt == "video":
            try:
                vargs, fmt_key, _desc = self.video_args()
            except ValueError as e:
                messagebox.showwarning(core.APP_NAME, f"El formato de video tiene errores:\n{e}\n\n"
                                       "Corrígelo en «Formato…».")
                return
        if not self.ensure_tools(need_ffmpeg=True):
            return
        todo = [i for i, s in enumerate(self.songs)
                if s.current is not None and not s.status.startswith("OK")]
        if not todo:
            messagebox.showinfo(core.APP_NAME, "No hay nada pendiente por descargar.")
            return
        rev = [i for i in todo if self.songs[i].status == "Revisar"]
        if rev and not messagebox.askyesno(
                core.APP_NAME, f"Hay {len(rev)} canciones marcadas con ⚠ que no has revisado.\n"
                "¿Descargar de todos modos con el video que se eligió automáticamente?"):
            return
        en_reg = [i for i in todo if self.reg_text(self.songs[i])
                  and not self.reg_text(self.songs[i]).startswith(("Pendiente", "En Proceso"))]
        if en_reg:
            ej = "\n".join(f"• {self.songs[i].query}  ({self.reg_text(self.songs[i])})" for i in en_reg[:8])
            mas = f"\n… y {len(en_reg) - 8} más" if len(en_reg) > 8 else ""
            resp = messagebox.askyesnocancel(
                core.APP_NAME, f"{len(en_reg)} canciones ya están en el registro:\n\n{ej}{mas}\n\n"
                "¿Descargarlas también?\n\nSí = descargar todo   ·   No = saltar esas   ·   Cancelar = no hacer nada")
            if resp is None:
                return
            if resp is False:
                for i in en_reg:
                    self.songs[i].status = "Ya en el registro"
                    self.update_row(i)
                todo = [i for i in todo if i not in set(en_reg)]
                if not todo:
                    messagebox.showinfo(core.APP_NAME, "No quedó nada por descargar.")
                    return
        dest = self.dest_dir()
        redo = self.var_redo.get()
        pack = self.var_pack.get().strip()
        genero = self.var_genero.get().strip()
        self.save_state()
        self.cancel.clear()
        self.set_busy(True)
        self.btn_report.configure(state="disabled")
        ext = ".mp4" if fmt == "video" else ".mp3"
        total = len(todo)
        self.log(f"Descargando {total} canciones a: {dest}")
        if fmt == "video":
            self.log("Formato: " + PERF.nombre_modo(self.cfg))

        try:
            core.clean_tmp(dest.parent)
        except Exception:
            pass
        self.save_session()
        awake = core.KeepAwake()
        self.stop_reason = ""
        pausa = max(0, int(self.cfg.get("pausa", 5) or 0))

        def esperar(seg: float) -> None:
            fin = time.time() + seg
            while time.time() < fin and not self.cancel.is_set():
                time.sleep(0.5)

        def disco_listo(texto: str) -> bool:
            """Si la carpeta no responde, espera hasta 3 minutos a que vuelva."""
            for k in range(36):
                try:
                    core.check_dest(dest)
                    return True
                except core.DiskNotReady:
                    if self.cancel.is_set():
                        return False
                    self.q.put(("prog", f"{texto}: esperando la carpeta {dest.drive or dest}… ({k * 5} s)", None))
                    esperar(5)
            return False

        def work():
            with awake:
                if not awake.ok:
                    self.q.put(("log", "Aviso: no pude impedir que el PC se suspenda; revisa las opciones de energía."))
                bloqueos = 0
                bajo_algo = False
                duraciones: list[float] = []      # segundos de las últimas canciones bajadas
                t_item = time.time()

                def eta(n_hechas: int) -> str:
                    """Tiempo que falta, con el promedio de las últimas 15 canciones bajadas."""
                    faltan = total - n_hechas
                    if faltan <= 0:
                        return ""
                    if not duraciones:
                        return "  ·  calculando tiempo…"
                    rec = duraciones[-15:]
                    seg = sum(rec) / len(rec) * faltan
                    return f"  ·  faltan {core.tiempo_restante(seg)} ({core.hora_fin(seg)})"

                for n, i in enumerate(todo):
                    if self.cancel.is_set():
                        break
                    s = self.songs[i]
                    final = dest / f"{s.filename}{ext}"
                    if not disco_listo(f"{n + 1} de {total}"):
                        if not self.cancel.is_set():
                            self.stop_reason = "disco"
                        break
                    t_item = time.time()          # la pausa entre canciones también cuenta
                    if bajo_algo and pausa:
                        self.q.put(("prog", f"{n + 1} de {total}: pausa de {pausa} s{eta(n)}", n / total))
                        esperar(pausa)
                    bajo_algo = False

                    texto_eta = eta(n)

                    def on_prog(text: str, frac: float, i=i, n=n, s=s, texto_eta=texto_eta):
                        s.status = text
                        self.q.put(("row", i))
                        self.q.put(("prog", f"{n + 1} de {total}: {text}{texto_eta}", (n + frac) / total))

                    try:
                        if final.is_file() and not redo:
                            s.status, s.output = "Ya existe en este pack", final
                            self._anotar(s, pack, fmt_key, genero)
                        else:
                            prev = self.lib.lookup(s)
                            if (prev and not redo and prev.get("format") == fmt_key
                                    and Path(prev["file"]).resolve() != final.resolve()):
                                dest.mkdir(parents=True, exist_ok=True)
                                shutil.copy2(prev["file"], final)
                                s.status, s.output = f"Ya en {prev['pack']}: copiada", final
                                self._anotar(s, pack, fmt_key, genero)
                            else:
                                bajo_algo = True
                                s.output = core.process_song(s, self.ytdlp, self.ffmpeg, dest, fmt, self.cancel,
                                                             on_prog, video_args=vargs)
                                s.status, s.error = "OK", ""
                                duraciones.append(time.time() - t_item)
                                bloqueos = 0
                                self.lib.add(s, pack, fmt_key)
                                self._anotar(s, pack, fmt_key, genero)
                    except core.Cancelled:
                        s.status = "Detenida"
                        self.q.put(("row", i))
                        break
                    except core.YouTubeBlocked as e:
                        s.status, s.error = "Error", str(e)
                        self.q.put(("log", f"✖ {s.query}: {e}"))
                        bloqueos += 1
                        if bloqueos >= 3:
                            self.stop_reason = "bloqueo"
                            self.q.put(("row", i))
                            break
                        esperar(30)          # a veces es momentáneo
                    except core.DiskNotReady as e:
                        s.status, s.error = "Error", str(e)
                        self.q.put(("log", f"✖ {s.query}: {e}"))
                    except Exception as e:
                        s.status, s.error = "Error", str(e)
                        self.q.put(("log", f"✖ {s.query}: {e}"))
                    self.q.put(("row", i))
                    self.q.put(("session",))
                    self.q.put(("prog", f"{n + 1} de {total}{eta(n + 1)}", (n + 1) / total))
                try:
                    rp = core.write_report(pack, self.songs)
                except Exception:
                    rp = None
                self.q.put(("download_done", rp))
        threading.Thread(target=work, daemon=True).start()

    def _anotar(self, s: core.Song, pack: str, fmt: str, genero: str) -> None:
        """Deja la canción en el registro (lo llama el hilo de descarga)."""
        try:
            self.reg.registrar_descarga(s, pack, fmt, genero or s.genero)
            self.reg_cache.pop(s.key, None)
        except Exception as e:
            self.q.put(("log", f"No pude anotar en el registro «{s.query}»: {e}"))

    def stop(self) -> None:
        self.cancel.set()
        self.set_progress("Deteniendo…", None)

    def open_dest(self) -> None:
        d = self.dest_dir()
        open_path(d if d.exists() else d.parent if d.parent.exists() else Path.home())

    def open_report(self) -> None:
        if self.last_report and self.last_report.exists():
            open_path(self.last_report)

    # ---------------------------------------------------------------- cola UI
    def _pump(self) -> None:
        try:
            while True:
                self._handle(self.q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(100, self._pump)

    def _handle(self, m: tuple) -> None:
        k = m[0]
        if k == "row":
            self.update_row(m[1])
        elif k == "log":
            self.log(m[1])
        elif k == "prog":
            self.set_progress(m[1], m[2])
        elif k == "session":
            self.save_session()
        elif k == "idle":
            self.set_busy(False)
            self.set_progress("", 0)
        elif k == "gpu":
            self.gpu = m[1]
            self._tools_label(m[2])
            if self.gpu:
                self.log("Tarjeta NVIDIA detectada: los videos se convierten con la GPU (más rápido).")
        elif k == "tools":
            found, ver = m[1], m[2]
            self.ytdlp, self.ffmpeg, self.deno = found["yt-dlp"], found["ffmpeg"], found["deno"]
            self._tools_label(ver)
            missing = [n for n, p in found.items() if not p]
            if missing and core.IS_WIN:
                if messagebox.askyesno(
                        core.APP_NAME, "Para funcionar, el programa necesita estas herramientas gratuitas: "
                        + ", ".join(missing) + ".\n\n• yt-dlp: busca y baja los videos de YouTube.\n"
                        "• ffmpeg: convierte el video al formato del canal.\n"
                        "• Deno: componente que hoy exige YouTube para entregar todos los formatos.\n\n"
                        "¿Instalarlas ahora? (una sola vez, ~200 MB, desde sus páginas oficiales)"):
                    self._install(missing)
            else:
                age = core.ytdlp_age_days(ver)
                if age is not None and age > 30 and core.IS_WIN and not self._autoupdated:
                    self._autoupdated = True
                    self.log(f"yt-dlp tiene {age} días; lo actualizo automáticamente…")
                    self._install(["yt-dlp"])
        elif k == "installed":
            err, then = m[1], m[2]
            self.set_busy(False)
            self.set_progress("", 0)
            self.check_tools()
            if err:
                messagebox.showerror(core.APP_NAME, f"No se pudo instalar:\n{err}\n\nRevisa la conexión a internet.")
            else:
                self.log("Herramientas listas.")
                if then:
                    then()
        elif k == "search_done":
            self.set_busy(False)
            self.save_session()
            n_rev = sum(1 for s in self.songs if s.status == "Revisar")
            n_bad = sum(1 for s in self.songs if s.status == "No encontrada")
            n_ok = sum(1 for s in self.songs if s.status == "Buscada")
            self.set_progress(f"{n_ok} seguras · {n_rev} por revisar · {n_bad} sin resultado", 1)
            self.log(f"Búsqueda lista: {n_ok} seguras, {n_rev} por revisar (⚠), {n_bad} sin resultado.")
            if self.stop_reason == "bloqueo":
                self._aviso_bloqueo("La búsqueda se detuvo")
            first = next((i for i, s in enumerate(self.songs) if s.status == "Revisar"), None)
            if first is not None:
                self.tree.selection_set(str(first))
                self.tree.see(str(first))
        elif k == "download_done":
            self.set_busy(False)
            self.save_session()
            self.tab_reg.recargar()
            self._registro_cambio()
            rp = m[1]
            ok = sum(1 for s in self.songs if s.status == "OK")
            skip = sum(1 for s in self.songs if s.status.startswith("Ya"))
            bad = sum(1 for s in self.songs if s.status in ("Error", "No encontrada"))
            stopped = self.cancel.is_set() or bool(self.stop_reason)
            self.set_progress(("Detenido. " if stopped else "Listo. ") + f"{ok} nuevas · {skip} ya estaban · {bad} con error",
                              None if stopped else 1)
            if rp:
                self.last_report = rp
                self.btn_report.configure(state="normal")
            if self.stop_reason == "bloqueo":
                self._aviso_bloqueo(f"La descarga se detuvo ({ok} nuevas)")
            elif self.stop_reason == "disco":
                messagebox.showwarning(
                    core.APP_NAME,
                    f"La descarga se detuvo ({ok} nuevas): la carpeta\n{self.dest_dir()}\nno respondió en 3 minutos.\n\n"
                    "Suele pasar cuando el disco es externo o USB y se desconectó o Windows lo durmió "
                    "(el error «WinError 21: el dispositivo no está listo»).\n\n"
                    "• Revisa el cable / que el disco aparezca en «Este equipo».\n"
                    "• Para dejarlo toda la noche, usa una carpeta del disco interno (C:) o desactiva "
                    "«Suspensión selectiva de USB» en las opciones de energía.\n\n"
                    "Lo descargado quedó guardado; al pulsar «4. Descargar» sigue con lo que falta.")
            elif not stopped:
                messagebox.showinfo(core.APP_NAME, f"Terminé.\n\n✔ Descargadas: {ok}\n● Ya estaban: {skip}\n"
                                    f"✖ Con problemas: {bad}\n\nCarpeta: {self.dest_dir()}")

    def _aviso_bloqueo(self, que: str) -> None:
        con = bool(self.cfg.get("yt_navegador") or self.cfg.get("yt_cookies"))
        messagebox.showwarning(
            core.APP_NAME,
            f"{que}: YouTube frenó las descargas desde esta conexión a internet "
            "(pide «confirmar que no eres un robot»). Pasa cuando se bajan muchos videos seguidos "
            "o desde varios PC con el mismo internet.\n\n"
            "Qué hacer:\n"
            + ("" if con else "• En «Conexión con YouTube…» elige el navegador donde tienes YouTube abierto "
               "con tu cuenta (mejor Firefox) y pulsa «Probar».\n")
            + "• Espera 1 o 2 horas antes de seguir, y no descargues en dos PC a la vez.\n"
              "• Sube la pausa entre canciones (por ejemplo a 15 s).\n\n"
              "Las canciones pendientes y lo que elegiste quedan guardados; pulsa «4. Descargar» para seguir.")

    # ----------------------------------------------------------------- salir
    def save_state(self) -> None:
        self.cfg.update(pack=self.var_pack.get(), base=self.var_base.get(), fmt=self.var_fmt.get(),
                        genero=self.var_genero.get(),
                        redo=self.var_redo.get(), geometry=self.root.geometry(),
                        list_text=self.txt.get("1.0", "end").strip())
        save_cfg(self.cfg)

    def on_close(self) -> None:
        if self.busy and not messagebox.askyesno(core.APP_NAME, "Hay un trabajo en curso. ¿Salir y detenerlo?"):
            return
        self.cancel.set()
        self.save_state()
        self.save_session()
        try:
            self.reg.close()
        except Exception:
            pass
        self.root.destroy()


class YouTubeDialog(tk.Toplevel):
    """Usar la sesión de YouTube de un navegador (o un archivo cookies.txt) y la pausa entre canciones."""
    NAVEGADORES = [("Ninguno (sin sesión)", ""), ("Firefox (recomendado)", "firefox"), ("Microsoft Edge", "edge"),
                   ("Google Chrome", "chrome"), ("Brave", "brave"), ("Opera", "opera")]

    def __init__(self, parent: tk.Misc, cfg: dict, get_ytdlp):
        super().__init__(parent)
        self.title("Conexión con YouTube")
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        self.get_ytdlp = get_ytdlp
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, wraplength=520, justify="left", text=(
            "Si YouTube responde «confirma que no eres un robot», el programa puede usar tu sesión de "
            "YouTube del navegador. Abre YouTube en ese navegador, inicia sesión con una cuenta "
            "(mejor una cuenta solo para esto), y elige el navegador aquí.")).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(f, text="Usar la sesión de:").grid(row=1, column=0, sticky="w", pady=(10, 0))
        nombres = [n for n, _ in self.NAVEGADORES]
        actual = next((n for n, v in self.NAVEGADORES if v == cfg.get("yt_navegador", "")), nombres[0])
        self.var_nav = tk.StringVar(value=actual)
        ttk.Combobox(f, textvariable=self.var_nav, values=nombres, state="readonly", width=26).grid(
            row=1, column=1, sticky="w", pady=(10, 0))
        ttk.Label(f, style="Hint.TLabel", wraplength=520, justify="left", text=(
            "Chrome, Edge y Brave deben estar CERRADOS mientras se descarga (y aun así a veces Windows no "
            "deja leer su sesión). Firefox funciona aunque esté abierto.")).grid(row=2, column=0, columnspan=3, sticky="w")
        ttk.Label(f, text="O un archivo cookies.txt:").grid(row=3, column=0, sticky="w", pady=(10, 0))
        self.var_file = tk.StringVar(value=cfg.get("yt_cookies", ""))
        ttk.Entry(f, textvariable=self.var_file, width=40).grid(row=3, column=1, sticky="w", pady=(10, 0))
        ttk.Button(f, text="…", width=3, command=self._pick).grid(row=3, column=2, padx=(4, 0), pady=(10, 0))
        ttk.Label(f, text="Pausa entre canciones (s):").grid(row=4, column=0, sticky="w", pady=(10, 0))
        self.var_pausa = tk.StringVar(value=str(cfg.get("pausa", 5)))
        ttk.Spinbox(f, from_=0, to=120, textvariable=self.var_pausa, width=6).grid(row=4, column=1, sticky="w", pady=(10, 0))
        ttk.Label(f, style="Hint.TLabel", text="Más pausa = YouTube frena menos (5 a 15 s está bien).").grid(
            row=5, column=0, columnspan=3, sticky="w")
        self.lbl = ttk.Label(f, text="", wraplength=520, justify="left")
        self.lbl.grid(row=6, column=0, columnspan=3, sticky="w", pady=(10, 0))
        bot = ttk.Frame(f)
        bot.grid(row=7, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(bot, text="Probar", command=self._probar).pack(side="left")
        ttk.Button(bot, text="Guardar", style="Accent.TButton", command=self._guardar).pack(side="left", padx=8)
        ttk.Button(bot, text="Cancelar", command=self.destroy).pack(side="left")
        self.grab_set()

    def _valores(self) -> dict:
        nav = dict(self.NAVEGADORES).get(self.var_nav.get(), "")
        try:
            pausa = max(0, min(120, int(self.var_pausa.get())))
        except ValueError:
            pausa = 5
        return {"yt_navegador": nav, "yt_cookies": self.var_file.get().strip(), "pausa": pausa}

    def _pick(self) -> None:
        p = filedialog.askopenfilename(parent=self, title="Archivo cookies.txt",
                                       filetypes=[("Texto", "*.txt"), ("Todos", "*.*")])
        if p:
            self.var_file.set(os.path.normpath(p))

    def _probar(self) -> None:
        yt = self.get_ytdlp()
        if not yt:
            self.lbl.configure(text="Falta yt-dlp.")
            return
        v = self._valores()
        self.lbl.configure(text="Probando…", foreground="")
        auth = core.auth_args(v["yt_navegador"], v["yt_cookies"])

        def work():
            viejo = core.YTDLP_AUTH
            try:
                core.YTDLP_AUTH = auth
                cmd = core._ytdlp_base(yt) + ["--simulate", "--no-playlist", "-f", core.YTDLP_FORMAT_VIDEO,
                                              "https://www.youtube.com/watch?v=jNQXAC9IVRw"]
                rc, out, err = core.run_capture(cmd, timeout=120)
                txt, ok = ("✔ Funciona: YouTube deja descargar.", True) if rc == 0 else \
                    ("✖ " + (core._last_error(err + out) or "No funcionó"), False)
            except Exception as e:
                txt, ok = f"✖ {e}", False
            finally:
                core.YTDLP_AUTH = viejo
            try:
                self.after(0, lambda: self.lbl.configure(text=txt, foreground="#1b7f3b" if ok else "#b3261e"))
            except tk.TclError:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _guardar(self) -> None:
        v = self._valores()
        if v["yt_cookies"] and not Path(v["yt_cookies"]).is_file():
            messagebox.showwarning("Conexión con YouTube", "No encuentro ese archivo cookies.txt.", parent=self)
            return
        self.result = v
        self.destroy()


def main() -> None:
    if core.IS_WIN:
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
