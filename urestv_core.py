# -*- coding: utf-8 -*-
"""
Urestv Descargas - lógica (sin ventanas).

Aquí vive todo lo que NO es interfaz: leer la lista, buscar en YouTube con yt-dlp,
elegir el mejor candidato, descargar y recodificar con ffmpeg al formato del canal,
y llevar la biblioteca de lo ya descargado.

Términos, en simple:
  - yt-dlp : programa que busca y baja videos de YouTube.
  - ffmpeg : programa que convierte video/audio de un formato a otro.
  - Deno   : componente que yt-dlp necesita desde nov-2025 para que YouTube
             le entregue todos los formatos (sin él, a veces faltan calidades).
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import urestv_perfiles as perfiles

APP_NAME = "Urestv Descargas"
APP_VERSION = "1.6"
IS_WIN = os.name == "nt"
EXE = ".exe" if IS_WIN else ""

# --------------------------------------------------------------------------
# Formato del canal Urestv. Por defecto, el que pide AutoPowerTV (ver urestv_perfiles.py):
# MP4, H.264 high yuv420p, 1920x1080 a 30 fps, AAC 192 kbps y +faststart.
# --------------------------------------------------------------------------
FFMPEG_VIDEO_ARGS = perfiles.args_perfil(perfiles.URESTV)
FFMPEG_AUDIO_ARGS = ["-vn", "-c:a", "libmp3lame", "-b:a", "192k", "-ar", "44100"]

# Formato que se pide a yt-dlp: hasta 1080p, prefiere mp4/m4a, y si no hay, lo que haya.
YTDLP_FORMAT_VIDEO = (
    "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b"
)
YTDLP_FORMAT_AUDIO = "ba[ext=m4a]/ba/b"

MIN_DURATION = 90          # igual que el .bat: ignora videos de menos de 90 s
MAX_REASONABLE = 8 * 60    # más de 8 min suele ser enganchado / en vivo / compilación

URL_YTDLP = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
URL_DENO = "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip"
URLS_FFMPEG = [
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
    "https://github.com/BtbN/FFmpeg-Builds/releases/latest/download/ffmpeg-master-latest-win64-gpl.zip",
]


class Cancelled(Exception):
    """El usuario pidió detener el trabajo."""


class YouTubeBlocked(RuntimeError):
    """YouTube frenó las descargas desde esta conexión ("confirma que no eres un robot")."""


class DiskNotReady(RuntimeError):
    """La carpeta de destino no responde (disco externo/USB/red desconectado o dormido)."""


# Opciones extra para yt-dlp que pone la ventana "Conexión con YouTube":
#   YTDLP_AUTH  -> usar la sesión de YouTube de un navegador o un archivo cookies.txt
YTDLP_AUTH: list[str] = []


def auth_args(navegador: str = "", archivo: str = "") -> list[str]:
    if archivo:
        return ["--cookies", archivo]
    if navegador:
        return ["--cookies-from-browser", navegador]
    return []


# --------------------------------------------------------------------------
# Carpetas y herramientas
# --------------------------------------------------------------------------
def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    base = os.environ.get("APPDATA") if IS_WIN else None
    p = Path(base) / "UrestvDescargas" if base else Path.home() / ".urestv_descargas"
    p.mkdir(parents=True, exist_ok=True)
    return p


def tools_dir() -> Path:
    p = data_dir() / "bin"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _extra_search_dirs() -> list[Path]:
    """Mismos lugares que revisaba el .bat antiguo, más la carpeta de la app."""
    dirs = [tools_dir(), app_dir(), app_dir() / "bin"]
    if IS_WIN:
        dirs += [
            Path(r"D:\MUSICA"), Path(r"C:\ffmpeg\bin"),
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links",
            Path(os.environ.get("USERPROFILE", "")) / ".deno" / "bin",
        ]
    return dirs


def find_tool(name: str) -> Optional[Path]:
    """Busca yt-dlp / ffmpeg / deno. Primero en la carpeta propia de la app, luego en el PATH."""
    fname = name + EXE
    for d in _extra_search_dirs():
        p = d / fname
        if p.is_file():
            return p
    found = shutil.which(name)
    return Path(found) if found else None


def _popen_flags() -> dict:
    """Evita que en Windows se abra una ventana negra por cada comando."""
    if IS_WIN:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return {"creationflags": subprocess.CREATE_NO_WINDOW, "startupinfo": si}
    return {}


def _env() -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def run_capture(cmd: list[str], timeout: int = 120) -> tuple[int, str, str]:
    """Ejecuta un comando y devuelve (código, salida normal, mensajes de error)."""
    try:
        p = subprocess.run(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout, env=_env(), **_popen_flags(),
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"YouTube tardó más de {timeout} s en responder (conexión lenta o saturada)") from None
    return (p.returncode, p.stdout.decode("utf-8", errors="replace"),
            p.stderr.decode("utf-8", errors="replace"))


def tool_version(path: Path, flag: str = "--version") -> str:
    try:
        rc, out, _err = run_capture([str(path), flag], timeout=30)
        return out.strip().splitlines()[0] if out.strip() else ""
    except Exception:
        return ""


def ytdlp_age_days(version: str) -> Optional[int]:
    """yt-dlp numera sus versiones por fecha (2026.11.23). Devuelve cuántos días tiene."""
    m = re.match(r"(\d{4})\.(\d{2})\.(\d{2})", version or "")
    if not m:
        return None
    try:
        return (datetime.now() - datetime(int(m[1]), int(m[2]), int(m[3]))).days
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Descarga/instalación de herramientas
# --------------------------------------------------------------------------
ProgressFn = Callable[[str, float], None]   # (texto, 0..1)


def _download_file(url: str, dest: Path, progress: Optional[ProgressFn], label: str,
                   cancel: Optional[threading.Event] = None) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if progress and total:
                progress(f"{label}: {got / 1e6:.0f} de {total / 1e6:.0f} MB", got / total)
    os.replace(tmp, dest)


def _extract_one(zip_path: Path, member_suffix: str, dest: Path) -> bool:
    with zipfile.ZipFile(zip_path) as z:
        for n in z.namelist():
            if n.lower().endswith(member_suffix):
                with z.open(n) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
                return True
    return False


def install_ytdlp(progress: Optional[ProgressFn] = None) -> Path:
    """Baja (o vuelve a bajar = actualiza) la última versión oficial de yt-dlp."""
    dest = tools_dir() / "yt-dlp.exe"
    _download_file(URL_YTDLP, dest, progress, "Descargando yt-dlp")
    return dest


def install_deno(progress: Optional[ProgressFn] = None) -> Path:
    zp = tools_dir() / "deno.zip"
    _download_file(URL_DENO, zp, progress, "Descargando Deno")
    dest = tools_dir() / "deno.exe"
    ok = _extract_one(zp, "deno.exe", dest)
    zp.unlink(missing_ok=True)
    if not ok:
        raise RuntimeError("No encontré deno.exe dentro del archivo descargado.")
    return dest


def install_ffmpeg(progress: Optional[ProgressFn] = None) -> Path:
    zp = tools_dir() / "ffmpeg.zip"
    last_err: Optional[Exception] = None
    for url in URLS_FFMPEG:
        try:
            _download_file(url, zp, progress, "Descargando ffmpeg")
            dest = tools_dir() / "ffmpeg.exe"
            if _extract_one(zp, "/bin/ffmpeg.exe", dest):
                _extract_one(zp, "/bin/ffprobe.exe", tools_dir() / "ffprobe.exe")  # opcional
                zp.unlink(missing_ok=True)
                return dest
            last_err = RuntimeError("ffmpeg.exe no estaba dentro del archivo")
        except Exception as e:  # prueba la siguiente fuente
            last_err = e
    zp.unlink(missing_ok=True)
    raise RuntimeError(f"No se pudo descargar ffmpeg: {last_err}")


# --------------------------------------------------------------------------
# Lista de canciones
# --------------------------------------------------------------------------
_STOP = {"de", "del", "la", "las", "los", "el", "y", "e", "the", "and", "sus", "con", "a", "en", "un", "una", "mi", "tu"}


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def normalize(s: str) -> str:
    s = strip_accents(s).lower().replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def tokens(s: str) -> list[str]:
    return [t for t in normalize(s).split() if t not in _STOP and (len(t) > 2 or t.isdigit())]


def safe_filename(name: str, limit: int = 150) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name[:limit]).strip(" .") or "sin_nombre"


@dataclass
class Candidate:
    id: str
    title: str
    channel: str
    duration: Optional[int]
    views: Optional[int]
    url: str
    score: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def duration_str(self) -> str:
        if not self.duration:
            return "—"
        m, s = divmod(int(self.duration), 60)
        return f"{m}:{s:02d}"


@dataclass
class Song:
    query: str                       # línea tal cual, ej. "Pastor Lopez - El Hijo Ausente"
    artist: str
    title: str
    forced_url: Optional[str] = None  # si la línea trae "| https://..."
    # --- estado de trabajo ---
    candidates: list[Candidate] = field(default_factory=list)
    chosen: int = -1                  # índice en candidates (-1 = ninguno)
    needs_review: bool = False
    status: str = "Pendiente"
    progress: float = 0.0
    output: Optional[Path] = None
    error: str = ""
    pedir_revision: bool = False      # marcada [?] en la lista: siempre se revisa a mano
    genero: str = ""                  # sección de la lista (=== VALLENATO ===), para el registro

    @property
    def key(self) -> str:
        return normalize(self.query)

    @property
    def filename(self) -> str:
        return safe_filename(self.query)

    @property
    def current(self) -> Optional[Candidate]:
        return self.candidates[self.chosen] if 0 <= self.chosen < len(self.candidates) else None


# Estados que se conservan al guardar la sesión; los "Descargando 40%" y similares
# se vuelven a "Buscada"/"Revisar" porque ese trabajo quedó a medias.
_ESTADOS_FIJOS = {"OK", "Revisar", "Buscada", "Pendiente", "No encontrada", "Error"}


def song_to_dict(s: Song) -> dict:
    return {
        "query": s.query, "artist": s.artist, "title": s.title, "forced_url": s.forced_url,
        "candidates": [{"id": c.id, "title": c.title, "channel": c.channel, "duration": c.duration,
                        "views": c.views, "url": c.url, "score": c.score, "notes": c.notes}
                       for c in s.candidates],
        "chosen": s.chosen, "needs_review": s.needs_review, "status": s.status,
        "output": str(s.output) if s.output else "", "error": s.error,
        "pedir_revision": s.pedir_revision, "genero": s.genero,
    }


def song_from_dict(d: dict) -> Song:
    s = Song(query=d.get("query", ""), artist=d.get("artist", ""), title=d.get("title", ""),
             forced_url=d.get("forced_url") or None,
             pedir_revision=bool(d.get("pedir_revision")), genero=d.get("genero", ""))
    for c in d.get("candidates") or []:
        s.candidates.append(Candidate(
            id=c.get("id", ""), title=c.get("title", ""), channel=c.get("channel", ""),
            duration=c.get("duration"), views=c.get("views"), url=c.get("url", ""),
            score=float(c.get("score") or 0), notes=list(c.get("notes") or [])))
    s.chosen = int(d.get("chosen", -1))
    if not 0 <= s.chosen < len(s.candidates):
        s.chosen = 0 if s.candidates else -1
    s.needs_review = bool(d.get("needs_review"))
    s.error = d.get("error", "")
    out = d.get("output") or ""
    s.output = Path(out) if out else None
    st = d.get("status", "Pendiente")
    if st == "OK" and not (s.output and s.output.is_file()):
        st = ""
    if st.startswith("Ya") and s.output and s.output.is_file():
        pass
    elif st not in _ESTADOS_FIJOS:
        st = ("Revisar" if s.needs_review else "Buscada") if s.current else "Pendiente"
    s.status = st
    return s


def save_session(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load_session(path: Path) -> Optional[dict]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        d["songs"] = [song_from_dict(x) for x in d.get("songs") or []]
        return d
    except Exception:
        return None


class KeepAwake:
    """Impide que el computador se suspenda por inactividad mientras se trabaja.
    Windows: SetThreadExecutionState (se llama desde el hilo que hace el trabajo).
    Linux: systemd-inhibit. No evita la suspensión al cerrar la tapa ni por batería baja."""

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self.ok = False

    def __enter__(self) -> "KeepAwake":
        try:
            if IS_WIN:
                import ctypes
                # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
                self.ok = bool(ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001 | 0x00000040)
                               or ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001))
            elif shutil.which("systemd-inhibit"):
                self._proc = subprocess.Popen(
                    ["systemd-inhibit", "--what=sleep:idle", f"--who={APP_NAME}",
                     "--why=Descargando canciones", "--mode=block", "sleep", "infinity"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.ok = True
        except Exception:
            self.ok = False
        return self

    def __exit__(self, *_exc) -> None:
        try:
            if IS_WIN:
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            elif self._proc is not None:
                self._proc.terminate()
                self._proc.wait(timeout=5)
        except Exception:
            pass


def clean_tmp(base: Path) -> None:
    """Borra lo que quedó a medias de una descarga interrumpida (apagón, suspensión…)."""
    shutil.rmtree(base / ".urestv_tmp", ignore_errors=True)     # versiones anteriores
    shutil.rmtree(data_dir() / "tmp", ignore_errors=True)


_URL_RE = re.compile(r"https?://\S+")


# Formato de lista "de trabajo", por ejemplo:
#   === VALLENATO (17) ===
#   001. [ ] Diomedes Díaz - Amarte Más No Pude  ->  Video oficial
#   002. [X] Alzate - Me Dedico a Beber  ->  Sale la letra en el video
#   003. [?] Giovanny Ayala - Piensa en Mí  ->  Hay videoclip, pero ...
# [ ] = bajar · [X] = no bajar · [?] = bajar, pero revisar a mano el video elegido.
_SECCION_RE = re.compile(r"^=+\s*(.*?)\s*=+$")
_ITEM_RE = re.compile(r"^(?:\d+\s*[.)\-:]\s*)?\[\s*([xX?✓✔✗✘]?)\s*\]\s*(.+)$")
_NUM_RE = re.compile(r"^\d+\s*[.)]\s+(.+)$")
_NOTA_RE = re.compile(r"\s*(?:->|→|=>)\s.*$|\s*(?:->|→|=>)\s*$")


def _limpiar_seccion(t: str) -> str:
    return re.sub(r"\s*\(\d+\)\s*$", "", t).strip().title()


def parse_list(text: str) -> tuple[list[Song], list[str]]:
    """Lee la lista pegada/abierta. Devuelve (canciones, avisos).

    Acepta una canción por línea ("Artista - Canción", opcionalmente con un enlace)
    y también listas de trabajo numeradas con casillas [ ] / [X] / [?], secciones
    "=== GÉNERO ===" y notas después de "->"."""
    songs: list[Song] = []
    warnings: list[str] = []
    seen: dict[str, int] = {}
    lines = text.replace("\ufeff", "").splitlines()
    # Si la lista trae casillas [ ], solo cuentan esas líneas (los títulos e instrucciones se ignoran).
    con_casillas = sum(1 for l in lines if _ITEM_RE.match(l.strip())) >= 2
    seccion = ""
    saltadas_x: list[str] = []
    ignoradas = 0
    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _SECCION_RE.match(line)
        if m:
            seccion = _limpiar_seccion(m.group(1))
            continue
        marca = ""
        mi = _ITEM_RE.match(line)
        if mi:
            marca, line = mi.group(1).upper(), mi.group(2).strip()
        elif con_casillas:
            ignoradas += 1
            continue
        else:
            mn = _NUM_RE.match(line)
            if mn:
                line = mn.group(1).strip()
        url = None
        mu = _URL_RE.search(line)
        if mu:
            url = mu.group(0)
            line = (line[:mu.start()] + line[mu.end():]).strip(" |;\t")
        line = _NOTA_RE.sub("", line).strip()
        if not line:
            line = url or ""
        if not line:
            continue
        line = re.sub(r"\s+", " ", line)
        if marca in ("X", "✗", "✘"):
            saltadas_x.append(line)
            continue
        if " - " in line:
            artist, title = [p.strip() for p in line.split(" - ", 1)]
        else:
            artist, title = "", line
        song = Song(query=line, artist=artist, title=title, forced_url=url,
                    pedir_revision=(marca == "?"), genero=seccion)
        if song.key in seen:
            warnings.append(f"Línea {n} repetida en la lista, se ignora: {line}")
            continue
        seen[song.key] = n
        songs.append(song)
    if saltadas_x:
        warnings.append(f"Se saltaron {len(saltadas_x)} canciones marcadas [X] (no se bajan).")
    if ignoradas:
        warnings.append(f"Se ignoraron {ignoradas} líneas de texto sin casilla [ ] (títulos, instrucciones…).")
    n_rev = sum(1 for x in songs if x.pedir_revision)
    if n_rev:
        warnings.append(f"{n_rev} canciones marcadas [?]: quedarán en ⚠ Revisar para que elijas el video a mano.")
    return songs, warnings


# --------------------------------------------------------------------------
# Búsqueda y elección del mejor video
# --------------------------------------------------------------------------
_BAD_WORDS = {
    # palabra: (penalización, nota)   -> solo penaliza si NO está en lo que se pidió
    "mix": (3.0, "mezcla"), "enganchado": (3.5, "enganchado"), "enganchados": (3.5, "enganchado"),
    "exitos": (2.5, "recopilación"), "mejores": (2.5, "recopilación"), "coleccion": (2.5, "recopilación"),
    "completo": (3.0, "álbum/completo"), "album": (3.0, "álbum"), "karaoke": (4.0, "karaoke"),
    "cover": (3.0, "cover"), "version": (1.0, "otra versión"), "remix": (3.0, "remix"),
    "reaccion": (4.0, "reacción"), "reaction": (4.0, "reacción"), "tutorial": (4.0, "tutorial"),
    "live": (2.0, "en vivo"), "vivo": (2.0, "en vivo"), "concierto": (2.0, "en vivo"),
    "lyrics": (1.5, "solo letra"), "lyric": (1.5, "solo letra"), "letra": (1.5, "solo letra"),
    "audio": (1.0, "solo audio"), "horas": (3.0, "muy largo"),
}


def score_candidate(song: Song, c: Candidate) -> tuple[float, list[str], bool]:
    """Devuelve (puntaje, notas, ok_automatico)."""
    notes: list[str] = []
    title_n = normalize(c.title)
    chan_n = normalize(c.channel)
    both = f"{title_n} {chan_n}"
    q_tokens_all = set(normalize(song.query).split())

    a_tok = tokens(song.artist)
    t_tok = tokens(song.title)
    a_cov = (sum(1 for t in a_tok if t in both) / len(a_tok)) if a_tok else 1.0
    t_cov = (sum(1 for t in t_tok if t in title_n) / len(t_tok)) if t_tok else 1.0

    score = 4.0 * t_cov + 3.0 * a_cov
    if t_cov < 0.67:
        notes.append("el título no coincide bien")
    if a_cov < 0.5:
        notes.append("el artista no coincide")

    if "oficial" in title_n or "official" in title_n:
        score += 2.0
    if "video oficial" in title_n or "official video" in title_n or "official music video" in title_n:
        score += 1.0
    if a_tok and all(t in chan_n for t in a_tok):
        score += 1.5
    if chan_n.endswith("vevo"):
        score += 1.5
    if chan_n.endswith("topic"):
        score -= 2.5
        notes.append("canal 'Topic' (solo audio con imagen fija)")

    penal = 0.0
    words = set(title_n.split())
    for w, (p, why) in _BAD_WORDS.items():
        if w in words and w not in q_tokens_all:
            penal += p
            if why not in notes:
                notes.append(why)
    score -= penal

    d = c.duration
    dur_bad = False
    if d is None:
        score -= 10
        notes.append("sin duración (¿en vivo?)")
        dur_bad = True
    elif d < MIN_DURATION:
        score -= 6
        notes.append("muy corto")
        dur_bad = True
    elif d > 9 * 60:
        score -= 4
        notes.append("muy largo")
        dur_bad = True
    elif d > MAX_REASONABLE:
        score -= 1.5
        notes.append("algo largo")

    if c.views:
        score += min(1.0, math.log10(c.views + 1) / 8)

    ok_auto = t_cov >= 0.67 and a_cov >= 0.5 and penal < 2.0 and not dur_bad
    return score, notes, ok_auto


def _ytdlp_base(ytdlp: Path) -> list[str]:
    cmd = [str(ytdlp), "--ignore-config", "--no-warnings", "--no-colors", "--encoding", "utf-8"]
    deno = find_tool("deno")
    if deno:
        cmd += ["--js-runtimes", f"deno:{deno}"]
    return cmd + YTDLP_AUTH


def _raise_ytdlp(text: str, default: str) -> None:
    msg = _last_error(text) or default
    if msg.startswith(BLOCKED_MSG):
        raise YouTubeBlocked(msg)
    raise RuntimeError(msg)


def search_candidates(ytdlp: Path, song: Song, n: int = 6, suffix: str = " Video Oficial") -> None:
    """Llena song.candidates y elige la mejor. Si la línea trae un enlace, usa ese."""
    if song.forced_url:
        cmd = _ytdlp_base(ytdlp) + ["--dump-single-json", "--no-playlist", song.forced_url]
        rc, out, err = run_capture(cmd, timeout=90)
        if rc != 0 or "{" not in out:
            _raise_ytdlp(err + out, "No pude leer ese enlace")
        info = _first_json(out)
        c = Candidate(
            id=info.get("id", ""), title=info.get("title", ""),
            channel=info.get("channel") or info.get("uploader") or "",
            duration=info.get("duration"), views=info.get("view_count"),
            url=info.get("webpage_url") or song.forced_url,
        )
        c.score, c.notes = 99.0, ["enlace indicado en la lista"]
        song.candidates, song.chosen, song.needs_review = [c], 0, False
        return

    q = f"ytsearch{n}:{song.query}{suffix}"
    cmd = _ytdlp_base(ytdlp) + ["--dump-single-json", "--flat-playlist", q]
    rc, out, err = run_capture(cmd, timeout=90)
    if rc != 0 or "{" not in out:
        _raise_ytdlp(err + out, "La búsqueda falló")
    data = _first_json(out)
    cands: list[Candidate] = []
    for e in data.get("entries") or []:
        if not e or not e.get("id"):
            continue
        cands.append(Candidate(
            id=e["id"], title=e.get("title") or "", channel=e.get("channel") or e.get("uploader") or "",
            duration=int(e["duration"]) if e.get("duration") else None, views=e.get("view_count"),
            url=e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
        ))
    if not cands:
        raise RuntimeError("No encontré resultados")
    oks = []
    for c in cands:
        c.score, c.notes, ok = score_candidate(song, c)
        oks.append(ok)
    order = sorted(range(len(cands)), key=lambda i: cands[i].score, reverse=True)
    cands = [cands[i] for i in order]
    oks = [oks[i] for i in order]
    song.candidates, song.chosen = cands, 0
    song.needs_review = (not oks[0]) or song.pedir_revision
    if song.pedir_revision:
        cands[0].notes.insert(0, "marcada [?] en la lista")


def _first_json(text: str) -> dict:
    obj, _ = json.JSONDecoder().raw_decode(text[text.find("{"):])
    return obj


BLOCKED_MSG = "YouTube frenó las descargas"
COOKIE_MSG = "No pude leer la sesión de YouTube del navegador"


def _last_error(text: str) -> str:
    full = text.lower()
    if "not a bot" in full or "confirm you" in full and "bot" in full or "http error 429" in full:
        return BLOCKED_MSG + " desde esta conexión (pide confirmar que no eres un robot)"
    if "could not copy" in full and "cookie" in full or "failed to decrypt" in full or "cookies database" in full:
        return COOKIE_MSG + " (cierra ese navegador o usa Firefox / archivo cookies.txt)"
    errs = [l for l in text.splitlines() if "ERROR" in l]
    msg = errs[-1] if errs else ""
    msg = re.sub(r"^.*?ERROR:\s*", "", msg).strip()
    msg = re.sub(r"^\[[^\]]+\]\s*(?:[\w-]{6,}:\s*)?", "", msg)   # quita "[youtube] ID: "
    low = msg.lower()
    if "private video" in low:
        return "Video privado"
    if "not available" in low or "unavailable" in low:
        return "Video no disponible (puede estar bloqueado por derechos)"
    if "confirm your age" in low or "age-restricted" in low or "inappropriate for some users" in low:
        return "Video con restricción de edad (necesita la sesión de YouTube)"
    if "sign in" in low:
        return "YouTube pide iniciar sesión"
    if "unable to download" in low or "urlopen" in low or "getaddrinfo" in low or "network" in low:
        return "Sin conexión a internet"
    return msg[:200]


# --------------------------------------------------------------------------
# Biblioteca (lo ya descargado)
# --------------------------------------------------------------------------
class Library:
    def __init__(self, path: Optional[Path] = None):
        self.path = path or (data_dir() / "biblioteca.json")
        self.items: dict[str, dict] = {}
        try:
            self.items = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            self.items = {}

    def lookup(self, song: Song) -> Optional[dict]:
        it = self.items.get(song.key)
        if it and Path(it.get("file", "")).is_file():
            return it
        return None

    def add(self, song: Song, pack: str, fmt: str) -> None:
        c = song.current
        self.items[song.key] = {
            "name": song.query, "file": str(song.output), "pack": pack, "format": fmt,
            "video_id": c.id if c else "", "video_title": c.title if c else "",
            "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        self.save()

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)


# --------------------------------------------------------------------------
# Descarga + conversión
# --------------------------------------------------------------------------
def _run_streaming(cmd: list[str], on_line: Callable[[str], None], cancel: threading.Event) -> tuple[int, list[str]]:
    """Ejecuta un comando y entrega cada línea de salida; se puede cancelar."""
    p = subprocess.Popen(
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env=_env(), **_popen_flags()
    )
    tail: list[str] = []
    try:
        assert p.stdout is not None
        for raw in iter(p.stdout.readline, b""):
            if cancel.is_set():
                raise Cancelled()
            line = raw.decode("utf-8", errors="replace").rstrip()
            tail.append(line)
            del tail[:-40]
            on_line(line)
        p.wait()
    except BaseException:
        p.kill()
        p.wait()
        raise
    return p.returncode, tail


_PCT = re.compile(r"(\d+(?:\.\d+)?)%")
_DUR = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


def process_song(
    song: Song, ytdlp: Path, ffmpeg: Path, dest_dir: Path, fmt: str,
    cancel: threading.Event, on_progress: Callable[[str, float], None],
    video_args: Optional[list[str]] = None,
) -> Path:
    """
    Baja el video elegido y lo convierte. Todo el trabajo se hace en una carpeta
    temporal y solo al final se mueve el archivo terminado a la carpeta del pack,
    así el canal nunca ve archivos a medias.
    """
    c = song.current
    if c is None:
        raise RuntimeError("No hay video elegido")
    check_dest(dest_dir)
    # El trabajo pesado se hace en el disco del computador (no en el disco del canal),
    # así un disco externo lento o que se duerme no daña la conversión.
    tmp_root = local_tmp()
    work = tmp_root / c.id
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    is_video = fmt == "video"
    out_ext = ".mp4" if is_video else ".mp3"
    final = dest_dir / f"{song.filename}{out_ext}"

    try:
        # ---- 1) descargar -------------------------------------------------
        cmd = _ytdlp_base(ytdlp) + [
            "--no-playlist", "--newline", "--ffmpeg-location", str(ffmpeg.parent),
            "-f", YTDLP_FORMAT_VIDEO if is_video else YTDLP_FORMAT_AUDIO,
            "--merge-output-format", "mkv",
            "--progress-template", "download:DL %(progress._percent_str)s",
            "-o", str(work / "%(id)s.%(ext)s"), c.url,
        ]
        state = {"run": 0, "last": 0.0}

        def on_dl(line: str) -> None:
            m = _PCT.search(line) if line.startswith("DL ") else None
            if not m:
                return
            pct = float(m.group(1))
            if pct + 20 < state["last"]:      # empezó el segundo archivo (el audio)
                state["run"] += 1
            state["last"] = pct
            frac = pct / 100
            base = 0.0 if state["run"] == 0 else 0.85
            span = 0.85 if state["run"] == 0 else 0.15
            on_progress(f"Descargando {pct:.0f}%", (base + span * frac) * 0.5)

        on_progress("Buscando el video…", 0.0)
        rc, tail = _run_streaming(cmd, on_dl, cancel)
        if rc != 0:
            _raise_ytdlp("\n".join(tail), "La descarga falló")
        parts = [p for p in work.iterdir()
                 if p.is_file() and not p.name.endswith((".part", ".ytdl", ".temp"))]
        if not parts:
            raise RuntimeError("yt-dlp no entregó ningún archivo")
        src = max(parts, key=lambda p: p.stat().st_size)

        # ---- 2) convertir -------------------------------------------------
        out_tmp = work / f"salida{out_ext}"
        if is_video:
            conv = list(video_args or FFMPEG_VIDEO_ARGS)
        else:
            conv = FFMPEG_AUDIO_ARGS + [
                "-metadata", f"title={song.title}",
                *(["-metadata", f"artist={song.artist}"] if song.artist else []),
            ]
        ffmpeg_convert(ffmpeg, src, out_tmp, conv, is_video, float(c.duration or 0),
                       cancel, on_progress, base=0.5, span=0.5)

        # ---- 3) mover al pack -----------------------------------------------
        on_progress("Guardando en la carpeta…", 1.0)
        place_file(out_tmp, final)
        on_progress("Listo", 1.0)
        return final
    finally:
        shutil.rmtree(work, ignore_errors=True)
        try:
            tmp_root.rmdir()      # solo se borra si quedó vacía
        except OSError:
            pass


# --------------------------------------------------------------------------
# Conversión con la tarjeta de video (NVIDIA NVENC)
# --------------------------------------------------------------------------
# Las tarjetas NVIDIA (GTX 10xx en adelante, RTX...) tienen un chip dedicado a
# comprimir video. Si el PC tiene una, ffmpeg convierte varias veces más rápido
# y casi sin usar el procesador. Si no hay tarjeta, o algo falla, el programa
# vuelve solo a convertir con el procesador (libx264), como siempre.
USAR_GPU = True                 # la ventana lo cambia según la configuración guardada
_GPU_CACHE: dict[str, bool] = {}
_GPU_LOCK = threading.Lock()
_gpu_fallos = 0                 # fallos seguidos; con 3 se deja de intentar en esta sesión
NVENC_PRESETS = {"ultrafast": "p1", "superfast": "p2", "veryfast": "p3", "faster": "p4",
                 "fast": "p5", "medium": "p6", "slow": "p7", "slower": "p7", "veryslow": "p7"}


def nvenc_disponible(ffmpeg: Optional[Path]) -> bool:
    """Prueba (una vez por sesión) si ffmpeg puede comprimir con una tarjeta NVIDIA."""
    if not ffmpeg:
        return False
    key = str(ffmpeg)
    with _GPU_LOCK:
        if key in _GPU_CACHE:
            return _GPU_CACHE[key]
        ok = False
        try:
            rc, _out, _err = run_capture(
                [key, "-hide_banner", "-nostdin", "-loglevel", "error",
                 "-f", "lavfi", "-i", "color=black:s=640x360:r=30:d=0.5",
                 "-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0",
                 "-profile:v", "high", "-pix_fmt", "yuv420p", "-f", "null", "-"], timeout=40)
            ok = rc == 0
        except Exception:
            ok = False
        _GPU_CACHE[key] = ok
        return ok


def a_nvenc(conv: list[str]) -> Optional[list[str]]:
    """Traduce opciones de libx264 a NVENC. Devuelve None si no usan libx264."""
    if not any(conv[k] in ("-c:v", "-vcodec", "-codec:v") and k + 1 < len(conv) and conv[k + 1] == "libx264"
               for k in range(len(conv))):
        return None
    sacar = {"-tune", "-x264-params", "-x264opts", "-keyint_min"}   # solo existen en libx264
    out: list[str] = []
    k = 0
    while k < len(conv):
        a = conv[k]
        v = conv[k + 1] if k + 1 < len(conv) else None
        if a in ("-c:v", "-vcodec", "-codec:v") and v == "libx264":
            out += [a, "h264_nvenc"]; k += 2; continue
        if a == "-preset" and v is not None:
            out += ["-preset", NVENC_PRESETS.get(v, "p5")]; k += 2; continue
        if a == "-crf" and v is not None:
            try:
                cq = min(51, int(float(v)) + 1)   # a igual número NVENC sale un poco más pesado
            except ValueError:
                cq = 21
            out += ["-rc", "vbr", "-cq", str(cq), "-b:v", "0", "-spatial-aq", "1"]; k += 2; continue
        if a in sacar and v is not None:
            k += 2; continue
        out.append(a); k += 1
    return out


def ffmpeg_convert(
    ffmpeg: Path, src: Path, out: Path, conv: list[str], is_video: bool, total_s: float,
    cancel: threading.Event, on_progress: Callable[[str, float], None],
    base: float = 0.0, span: float = 1.0,
) -> None:
    """Convierte src -> out con las opciones conv, avisando el avance (base..base+span).
    Si hay tarjeta NVIDIA la usa; si falla, repite con el procesador."""
    global _gpu_fallos
    if is_video and USAR_GPU and _gpu_fallos < 3:
        alt = a_nvenc(conv)
        if alt is not None and nvenc_disponible(ffmpeg):
            try:
                _ffmpeg_run(ffmpeg, src, out, alt, is_video, total_s, cancel, on_progress,
                            base, span, "Convirtiendo con GPU")
                _gpu_fallos = 0
                return
            except Cancelled:
                raise
            except RuntimeError:
                _gpu_fallos += 1
                on_progress("La GPU falló; convirtiendo con el procesador…", base)
    _ffmpeg_run(ffmpeg, src, out, conv, is_video, total_s, cancel, on_progress, base, span, "Convirtiendo")


def _ffmpeg_run(
    ffmpeg: Path, src: Path, out: Path, conv: list[str], is_video: bool, total_s: float,
    cancel: threading.Event, on_progress: Callable[[str, float], None],
    base: float, span: float, etiqueta: str,
) -> None:
    cmd = [str(ffmpeg), "-hide_banner", "-nostdin", "-y", "-i", str(src)]
    if is_video:
        cmd += ["-map", "0:v:0", "-map", "0:a:0?"]
    cmd += conv + ["-progress", "pipe:1", "-nostats", "-f", "mp4" if is_video else "mp3", str(out)]
    total = {"s": float(total_s or 0)}

    def on_ff(line: str) -> None:
        m = _DUR.search(line)
        if m and not total["s"]:
            total["s"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                t = int(line.split("=", 1)[1]) / 1e6
            except ValueError:
                return
            if total["s"] > 0 and t >= 0:
                f = min(1.0, t / total["s"])
                on_progress(f"{etiqueta} {f * 100:.0f}%", base + span * f)

    on_progress(f"{etiqueta}…", base)
    rc, tail = _run_streaming(cmd, on_ff, cancel)
    if rc != 0 or not out.is_file() or out.stat().st_size == 0:
        last = next((l for l in reversed(tail) if l and "=" not in l[:20]), "")
        raise RuntimeError(f"ffmpeg no pudo convertir: {last[:160]}")


def tiempo_restante(seg: float) -> str:
    """Texto corto: «≈ 2 d 14 h», «≈ 3 h 20 min», «≈ 12 min»."""
    seg = max(0, int(seg))
    d, r = divmod(seg, 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    if d:
        return f"≈ {d} d {h} h"
    if h:
        return f"≈ {h} h {m} min"
    return f"≈ {max(1, m)} min"


def hora_fin(seg: float) -> str:
    """«termina hoy 21:40», «termina mañana 08:10» o «termina vie 25 08:20»."""
    import datetime as _dt
    fin = _dt.datetime.now() + _dt.timedelta(seconds=max(0, seg))
    hoy = _dt.date.today()
    hora = fin.strftime("%H:%M")
    if fin.date() == hoy:
        return f"termina hoy {hora}"
    if fin.date() == hoy + _dt.timedelta(days=1):
        return f"termina mañana {hora}"
    dias = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
    return f"termina {dias[fin.weekday()]} {fin.day} {hora}"


def revisar_archivo(ffmpeg: Path, path: Path) -> perfiles.Revision:
    """Revisa si un video cumple lo que pide AutoPowerTV (sin modificarlo)."""
    rc, out, err = run_capture([str(ffmpeg), "-hide_banner", "-nostdin", "-i", str(path)], timeout=60)
    return perfiles.revisar_salida_ffmpeg(path, err + out)


def convert_local(
    ffmpeg: Path, src: Path, out_dir: Path, conv: list[str],
    cancel: threading.Event, on_progress: Callable[[str, float], None],
) -> Path:
    """Convierte un archivo del computador al formato elegido. Deja el resultado en
    out_dir con el mismo nombre y extensión .mp4; nunca toca el original."""
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / f"{src.stem}.mp4"
    if final.resolve() == src.resolve():
        raise RuntimeError("La salida sería el mismo archivo original")
    tmp = out_dir / f".{src.stem}.urestv_tmp.mp4"
    try:
        ffmpeg_convert(ffmpeg, src, tmp, conv, True, 0.0, cancel, on_progress)
        os.replace(tmp, final)
    finally:
        tmp.unlink(missing_ok=True)
    on_progress("Listo", 1.0)
    return final


def local_tmp() -> Path:
    p = data_dir() / "tmp"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _disk_error(e: OSError, where: Path) -> DiskNotReady:
    drive = where.drive or where.anchor or str(where)
    return DiskNotReady(f"La carpeta {drive} no responde ({e.strerror or e}). "
                        "¿El disco externo o USB se desconectó o se durmió?")


def check_dest(dest_dir: Path) -> None:
    """Comprueba que la carpeta del pack existe y responde; si no, lanza DiskNotReady."""
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        os.listdir(dest_dir)
    except OSError as e:
        raise _disk_error(e, dest_dir) from None


def place_file(src: Path, final: Path) -> None:
    """Copia el archivo terminado a la carpeta del pack sin dejar archivos a medias:
    primero a un nombre temporal y al final se renombra."""
    part = final.with_name(f".{final.stem}.urestv_part")
    try:
        try:
            os.replace(src, final)          # mismo disco: instantáneo
            return
        except OSError as e:
            if getattr(e, "errno", None) != 18 and getattr(e, "winerror", None) != 17:
                raise                       # 18 / WinError 17 = discos distintos -> copiar
        shutil.copyfile(src, part)
        os.replace(part, final)
    except OSError as e:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise _disk_error(e, final) from None


def write_report(pack: str, songs: list[Song]) -> Path:
    """Guarda el reporte en la carpeta de datos de la app (NO en la del canal)."""
    lines = [f"{APP_NAME} - reporte de '{pack}' - {datetime.now():%Y-%m-%d %H:%M}", ""]
    groups = [
        ("DESCARGADAS", lambda s: s.status == "OK"),
        ("YA ESTABAN", lambda s: s.status.startswith("Ya")),
        ("CON PROBLEMAS", lambda s: s.status in ("Error", "No encontrada")),
        ("SIN PROCESAR", lambda s: s.status in ("Pendiente", "Detenida", "Buscada", "Revisar")),
    ]
    for title, test in groups:
        sel = [s for s in songs if test(s)]
        if not sel:
            continue
        lines.append(f"== {title} ({len(sel)}) ==")
        for s in sel:
            extra = f"  -> {s.error}" if s.error else ""
            vid = f"  [{s.current.title} | {s.current.channel}]" if s.current and title == "DESCARGADAS" else ""
            lines.append(f"  {s.query}{vid}{extra}")
        lines.append("")
    folder = data_dir() / "reportes"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    p = folder / f"{safe_filename(pack)}_{stamp}.txt"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p
