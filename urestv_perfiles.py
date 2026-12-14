# -*- coding: utf-8 -*-
"""
Urestv Descargas - formatos de video (perfiles) y revisión de archivos.

Hay tres formas de decirle a ffmpeg cómo dejar el video:

  1. UresTV (AutoPowerTV)  -> el formato exacto que AutoPowerTV lee sin mostrar 00:00.
  2. Personalizado         -> los mismos parámetros, pero editables (resolución, cuadros
                              por segundo, calidad, audio…).
  3. Libre                 -> escribes tú mismo las opciones de ffmpeg.

Términos, en simple:
  - H.264 / libx264 : la forma de comprimir video que todos los reproductores entienden.
  - yuv420p         : forma estándar de guardar el color (la de TV y web).
  - AAC             : la forma de comprimir audio que va dentro de un MP4.
  - fps             : cuadros (imágenes) por segundo.
  - CRF             : calidad del video. Más bajo = mejor calidad y archivo más pesado (18-23 es lo normal).
  - +faststart      : pone el "índice" del MP4 (el bloque moov, donde va la duración) al
                      principio del archivo. Sin eso, AutoPowerTV muestra 00:00.
  - Rec. 709 / BT.709 : el estándar de color de la TV en alta definición.
"""
from __future__ import annotations

import hashlib
import re
import shlex
import struct
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Optional

MODO_URESTV = "urestv"
MODO_PERSONAL = "personalizado"
MODO_LIBRE = "libre"
MODOS = {
    MODO_URESTV: "UresTV (AutoPowerTV)",
    MODO_PERSONAL: "Personalizado",
    MODO_LIBRE: "Libre (opciones de ffmpeg)",
}

AJUSTES = {
    "barras": "Barras negras (no corta nada)",
    "recortar": "Recortar para llenar la pantalla",
    "estirar": "Estirar (deforma la imagen)",
}
FPS_OPCIONES = {
    "30": "30", "29.97": "30000/1001", "60": "60", "59.94": "60000/1001",
    "25": "25", "24": "24", "original": "",
}
PRESETS = ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"]
PERFILES_H264 = ["high", "main", "baseline"]
NIVELES_H264 = ["4.0", "4.1", "4.2", "5.0", "5.1"]
AUDIO_KBPS = [128, 160, 192, 256, 320]
AUDIO_HZ = [44100, 48000]


@dataclass
class PerfilVideo:
    ancho: int = 1920
    alto: int = 1080
    ajuste: str = "barras"          # barras | recortar | estirar
    fps: str = "30"                 # clave de FPS_OPCIONES
    preset: str = "fast"            # velocidad de compresión
    crf: int = 20                   # calidad
    perfil: str = "high"            # perfil H.264
    nivel: str = "4.1"              # nivel H.264 (4.1 = 1080p hasta 30 fps; para 60 fps usa 4.2)
    bt709: bool = True              # color Rec. 709
    audio_kbps: int = 192
    audio_hz: int = 48000
    faststart: bool = True

    @classmethod
    def desde_dict(cls, d: Optional[dict]) -> "PerfilVideo":
        p = cls()
        if not isinstance(d, dict):
            return p
        for f in fields(cls):
            if f.name in d:
                try:
                    v = d[f.name]
                    setattr(p, f.name, type(getattr(p, f.name))(v) if not isinstance(getattr(p, f.name), bool) else bool(v))
                except (TypeError, ValueError):
                    pass
        return p

    def a_dict(self) -> dict:
        return asdict(self)

    def validar(self) -> list[str]:
        err = []
        if not (160 <= self.ancho <= 3840 and 120 <= self.alto <= 2160):
            err.append("La resolución debe estar entre 160x120 y 3840x2160.")
        if self.ancho % 2 or self.alto % 2:
            err.append("Ancho y alto deben ser números pares (H.264 lo exige).")
        if not 0 <= self.crf <= 51:
            err.append("La calidad (CRF) va de 0 a 51.")
        if self.fps not in FPS_OPCIONES:
            err.append("Cuadros por segundo no válidos.")
        if self.ajuste not in AJUSTES:
            err.append("Ajuste de imagen no válido.")
        return err

    def resumen(self) -> str:
        fps = "fps del original" if self.fps == "original" else f"{self.fps} fps"
        nivel = args_perfil(self)[args_perfil(self).index("-level:v") + 1]
        return (f"MP4 · H.264 {self.perfil} {nivel} · {self.ancho}x{self.alto} · {fps} · yuv420p"
                f"{' · Rec.709' if self.bt709 else ''} · CRF {self.crf} ({self.preset}) · "
                f"AAC {self.audio_kbps} kbps {self.audio_hz / 1000:g} kHz"
                f"{' · +faststart' if self.faststart else ' · SIN faststart'}")


URESTV = PerfilVideo()   # el formato fijo del canal (no se edita)


def filtro_video(p: PerfilVideo) -> str:
    w, h = p.ancho, p.alto
    color = ":out_color_matrix=bt709" if p.bt709 else ""
    if p.ajuste == "recortar":
        vf = f"scale={w}:{h}:force_original_aspect_ratio=increase{color},crop={w}:{h}"
    elif p.ajuste == "estirar":
        vf = f"scale={w}:{h}{color}"
    else:
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease{color},"
              f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
    vf += ",setsar=1"
    rate = FPS_OPCIONES.get(p.fps, "")
    if rate:
        vf += f",fps={rate}"          # cuadros constantes (CFR), sin saltos de tiempo
    vf += ",format=yuv420p"
    return vf


def args_perfil(p: PerfilVideo) -> list[str]:
    """Opciones de ffmpeg (entre la entrada y el archivo de salida) para un perfil."""
    rate = FPS_OPCIONES.get(p.fps, "")
    fps_num = eval_rate(rate) if rate else 0.0
    nivel = p.nivel
    if fps_num > 31 and nivel in ("4.0", "4.1"):
        nivel = "4.2"                 # 1080p a 60 fps necesita nivel 4.2
    a = ["-vf", filtro_video(p),
         "-c:v", "libx264", "-preset", p.preset, "-crf", str(p.crf),
         "-profile:v", p.perfil, "-level:v", nivel, "-pix_fmt", "yuv420p"]
    if rate:
        a += ["-g", str(round(fps_num * 2)), "-keyint_min", str(round(fps_num))]  # un cuadro clave cada 2 s
    if p.bt709:
        a += ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    a += ["-c:a", "aac", "-b:a", f"{p.audio_kbps}k", "-ar", str(p.audio_hz), "-ac", "2"]
    if p.faststart:
        a += ["-movflags", "+faststart"]
    return a


def eval_rate(rate: str) -> float:
    if "/" in rate:
        n, d = rate.split("/", 1)
        return float(n) / float(d)
    return float(rate)


def texto_args(args: list[str]) -> str:
    """Convierte la lista de opciones en una línea editable para el modo Libre."""
    return " ".join(shlex.quote(a) for a in args)


def leer_libre(texto: str) -> list[str]:
    """Lee las opciones escritas a mano. Lanza ValueError si hay algo que no se puede usar."""
    texto = " ".join(l for l in texto.splitlines() if not l.strip().startswith("#"))
    try:
        args = shlex.split(texto)
    except ValueError as e:
        raise ValueError(f"Hay comillas sin cerrar: {e}") from None
    if not args:
        raise ValueError("Escribe al menos una opción de ffmpeg (por ejemplo -c:v libx264).")
    prohibidas = {"-i": "la entrada la pone el programa", "-y": "ya se usa", "-f": "el contenedor siempre es MP4",
                  "-progress": "lo usa el programa para la barra de avance"}
    for a in args:
        if a in prohibidas:
            raise ValueError(f"Quita «{a}»: {prohibidas[a]}.")
    return args


DEFAULT_LIBRE = texto_args(args_perfil(URESTV))


def resolver(cfg: dict) -> tuple[list[str], str, str]:
    """
    Según la configuración guardada devuelve:
      (opciones de ffmpeg, clave corta del formato, texto para mostrar).
    La clave cambia cuando cambian los parámetros, así no se copia un archivo viejo
    que se hizo con otro formato.
    """
    modo = cfg.get("perfil_modo", MODO_URESTV)
    if modo == MODO_LIBRE:
        args = leer_libre(cfg.get("perfil_libre") or DEFAULT_LIBRE)
        return args, f"video:libre:{_huella(args)}", "Libre: " + texto_args(args)
    if modo == MODO_PERSONAL:
        p = PerfilVideo.desde_dict(cfg.get("perfil_personal"))
        errs = p.validar()
        if errs:
            raise ValueError(" ".join(errs))
        args = args_perfil(p)
        if args == args_perfil(URESTV):
            return args, "video:urestv", "Personalizado (igual a UresTV): " + p.resumen()
        return args, f"video:personal:{_huella(args)}", "Personalizado: " + p.resumen()
    return args_perfil(URESTV), "video:urestv", "UresTV (AutoPowerTV): " + URESTV.resumen()


def nombre_modo(cfg: dict) -> str:
    return MODOS.get(cfg.get("perfil_modo", MODO_URESTV), MODOS[MODO_URESTV])


def _huella(args: list[str]) -> str:
    return hashlib.sha1("\x00".join(args).encode("utf-8")).hexdigest()[:8]


# --------------------------------------------------------------------------
# Revisar si un archivo cumple lo que pide AutoPowerTV
# --------------------------------------------------------------------------
def moov_al_inicio(path: Path) -> Optional[bool]:
    """True si el índice (moov) está antes de los datos (mdat) = tiene +faststart.
    None si no es un MP4/MOV que se pueda leer."""
    try:
        with open(path, "rb") as f:
            for _ in range(10000):
                h = f.read(8)
                if len(h) < 8:
                    return None
                size, typ = struct.unpack(">I4s", h)
                hdr = 8
                if size == 1:
                    size = struct.unpack(">Q", f.read(8))[0]
                    hdr = 16
                elif size == 0:
                    return False if typ == b"mdat" else (True if typ == b"moov" else None)
                if typ == b"moov":
                    return True
                if typ == b"mdat":
                    return False
                if size < hdr:
                    return None
                f.seek(size - hdr, 1)
    except OSError:
        return None
    return None


_RE_VID = re.compile(r"Stream #\S+.*?: Video: (\w+)(?: \(([^)]*)\))?(.*)")
_RE_AUD = re.compile(r"Stream #\S+.*?: Audio: (\w+)")
_RE_SIZE = re.compile(r"\b(\d{2,5})x(\d{2,5})\b")
_RE_FPS = re.compile(r"([\d.]+) fps")
_RE_PIX = re.compile(r",\s*(yuv\w+|rgb\w*|gbr\w*|nv\w+|gray\w*)")
_RE_DURA = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_RE_FMT = re.compile(r"Input #0, ([^,]+(?:,[^,]+)*?), from")


@dataclass
class Revision:
    ok: bool
    problemas: list[str]
    avisos: list[str]
    resumen: str
    duracion: float = 0.0

    @property
    def texto(self) -> str:
        if self.ok and not self.avisos:
            return "✔ Cumple"
        if self.ok:
            return "✔ Cumple (" + "; ".join(self.avisos) + ")"
        return "✖ " + "; ".join(self.problemas + self.avisos)


def revisar_salida_ffmpeg(path: Path, salida_ffmpeg: str) -> Revision:
    """Revisa un archivo a partir de lo que imprime «ffmpeg -i archivo»."""
    prob: list[str] = []
    avis: list[str] = []
    partes: list[str] = []
    dur = 0.0
    m = _RE_DURA.search(salida_ffmpeg)
    if m:
        dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    fm = _RE_FMT.search(salida_ffmpeg)
    if path.suffix.lower() != ".mp4":
        prob.append(f"no es .mp4 ({path.suffix or 'sin extensión'})")
    elif fm and "mp4" not in fm.group(1):
        prob.append(f"por dentro no es MP4 ({fm.group(1)})")

    v = _RE_VID.search(salida_ffmpeg)
    if not v:
        prob.append("no tiene video")
    else:
        codec, prof, rest = v.group(1), (v.group(2) or ""), v.group(3)
        partes.append(codec.upper() + (f" {prof}" if prof else ""))
        if codec != "h264":
            nombre = {"hevc": "HEVC/H.265", "av1": "AV1", "prores": "ProRes", "vp9": "VP9"}.get(codec, codec)
            prob.append(f"video en {nombre}, debe ser H.264")
        elif prof and prof.lower() not in ("main", "high", "baseline", "constrained baseline"):
            prob.append(f"perfil H.264 «{prof}» (usa Main o High)")
        pix = _RE_PIX.search(rest)
        if pix:
            partes.append(pix.group(1))
            if pix.group(1) != "yuv420p" and not pix.group(1).startswith("yuvj420p"):
                prob.append(f"color {pix.group(1)}, debe ser yuv420p")
        sz = _RE_SIZE.search(rest)
        if sz:
            w, h = int(sz[1]), int(sz[2])
            partes.append(f"{w}x{h}")
            if w > 1920 or h > 1080:
                prob.append(f"resolución {w}x{h} mayor que 1080p")
        fps = _RE_FPS.search(rest)
        if fps:
            f = float(fps.group(1))
            partes.append(f"{f:g} fps")
            if f > 60.5:
                prob.append(f"{f:g} fps (máximo 60)")
            elif not any(abs(f - s) < 0.05 for s in (29.97, 30, 59.94, 60)):
                avis.append(f"{f:g} fps (lo estándar es 30, 29.97 o 60)")

    a = _RE_AUD.search(salida_ffmpeg)
    if not a:
        avis.append("sin audio")
    else:
        partes.append(a.group(1).upper())
        if a.group(1) != "aac":
            prob.append(f"audio en {a.group(1)}, debe ser AAC")

    if path.suffix.lower() in (".mp4", ".m4v", ".mov"):
        mv = moov_al_inicio(path)
        if mv is False:
            prob.append("falta +faststart (la duración está al final del archivo)")
        elif mv is None:
            avis.append("no pude leer el índice del MP4")
        else:
            partes.append("faststart")
    if dur:
        mm, ss = divmod(int(round(dur)), 60)
        partes.insert(0, f"{mm}:{ss:02d}")
    return Revision(ok=not prob, problemas=prob, avisos=avis, resumen=" · ".join(partes), duracion=dur)
