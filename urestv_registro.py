# -*- coding: utf-8 -*-
"""
Urestv Descargas - registro de canciones (sin ventanas).

Guarda todo lo descargado/montado en una base de datos SQLite: un solo archivo
(registro.db) en la carpeta de datos de la app. SQLite viene incluido en Python,
no hay que instalar ningún servidor.

Aquí vive:
  - la tabla de canciones y el historial de cambios de estado,
  - la limpieza de textos tipo "(Video Oficial)",
  - importar desde Excel y exportar el reporte a Excel,
  - los cálculos de las estadísticas.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

import urestv_core as core

DB_NAME = "registro.db"

# Estados que el programa entiende. "Descargada" y "Montada" los usa el programa
# (al descargar y para la fecha de montaje), por eso no se pueden quitar.
ESTADOS_BASE = ["Pendiente", "En Proceso", "Descargada", "Montada", "Retirada", "Descartada"]
ESTADOS_FIJOS = {"Descargada", "Montada"}
GENEROS_BASE = ["Ranchera / Popular", "Vallenato", "Tropical / Cumbia / Salsa",
                "Regional Mexicano", "Baladas / Pop Romántico", "Otros / Variados"]
SIN_GENERO = "(sin género)"

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]

# Campos de la tabla que se pueden editar / importar, con su nombre para mostrar.
CAMPOS = {
    "titulo": "Título de la canción",
    "artista": "Artista / Banda",
    "genero": "Género",
    "estado": "Estado",
    "fecha_registro": "Fecha de registro",
    "fecha_montaje": "Fecha de montaje",
    "pack": "Pack",
    "notas": "Notas",
}


def hoy() -> str:
    return date.today().isoformat()


def ahora() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def nombre_mes(ym: str) -> str:
    """'2026-11' -> 'Noviembre 2026'."""
    try:
        y, m = ym.split("-")[:2]
        return f"{MESES[int(m) - 1].capitalize()} {y}"
    except Exception:
        return ym


# --------------------------------------------------------------------------
# Limpieza de textos y clave para detectar repetidas
# --------------------------------------------------------------------------
_JUNK = re.compile(r"""(?ix)
    [\(\[\{]\s*(?:official\s*(?:music\s*)?video|official\s*audio|official|
                 v[ií]?deo\s*(?:clip\s*)?oficial|audio\s*oficial|videoclip|oficial|
                 lyric\s*video|video\s*lyrics?|lyrics?|letra|con\s*letra|audio|video|
                 hd|hq|4k|1080p?)\s*[\)\]\}]
  | \b(?:official\s+music\s+video|official\s+video|official\s+audio|
         v[ií]?deo\s*clip\s+oficial|v[ií]?deo\s+oficial|audio\s+oficial|v\s+deo\s+oficial)\b
  | \bxvid\b
  | \?{2,}
""")


def limpiar_texto(s) -> str:
    """Quita adornos de YouTube: '(Video Oficial)', '[Official Video]', 'Xvid', '??'.
    Deja '(live)', 'En Vivo', 'Remix', etc., porque esas sí son otra versión."""
    if s is None:
        return ""
    s = str(s).strip()
    t = _JUNK.sub(" ", s)
    t = re.sub(r"[\(\[\{]\s*[\)\]\}]", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -|,.")
    return t or s


def clave_de(artista: str, titulo: str) -> str:
    """Clave para reconocer la misma canción aunque cambien tildes, mayúsculas,
    el orden (artista y título invertidos) o los adornos tipo (Video Oficial)."""
    palabras = core.normalize(f"{limpiar_texto(artista)} {limpiar_texto(titulo)}").split()
    return " ".join(sorted(set(palabras)))


_SEP_ARTISTAS = re.compile(r"(?i)\s*(?:,|&|\+|/|\s+y\s+|\s+x\s+|\s+ft\.?\s+|\s+feat\.?\s+|\s+featuring\s+)\s*")


def artista_principal(artista: str) -> str:
    """'Romeo Santos, El Chaval de la Bachata' -> 'Romeo Santos'."""
    a = limpiar_texto(artista or "")
    parte = _SEP_ARTISTAS.split(a, maxsplit=1)[0].strip()
    return parte or a


# --------------------------------------------------------------------------
# Fechas que vienen de Excel en cualquier forma
# --------------------------------------------------------------------------
def fecha_iso(v) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (int, float)):
        if 20000 < v < 80000:            # número de serie de Excel
            return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
        return ""
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%d/%m/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    return f"{m[1]}-{m[2]}-{m[3]}" if m else ""


# --------------------------------------------------------------------------
# Base de datos
# --------------------------------------------------------------------------
ESQUEMA = """
CREATE TABLE IF NOT EXISTS canciones (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo         TEXT NOT NULL DEFAULT '',
    artista        TEXT NOT NULL DEFAULT '',
    genero         TEXT NOT NULL DEFAULT '',
    estado         TEXT NOT NULL DEFAULT 'Descargada',
    fecha_registro TEXT NOT NULL DEFAULT '',
    fecha_montaje  TEXT NOT NULL DEFAULT '',
    pack           TEXT NOT NULL DEFAULT '',
    archivo        TEXT NOT NULL DEFAULT '',
    formato        TEXT NOT NULL DEFAULT '',
    video_id       TEXT NOT NULL DEFAULT '',
    video_titulo   TEXT NOT NULL DEFAULT '',
    notas          TEXT NOT NULL DEFAULT '',
    origen         TEXT NOT NULL DEFAULT '',
    texto_original TEXT NOT NULL DEFAULT '',
    clave          TEXT NOT NULL DEFAULT '',
    creado         TEXT NOT NULL DEFAULT '',
    modificado     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_canciones_clave  ON canciones(clave);
CREATE INDEX IF NOT EXISTS ix_canciones_estado ON canciones(estado);
CREATE TABLE IF NOT EXISTS historial (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    cancion_id INTEGER NOT NULL,
    fecha      TEXT NOT NULL,
    campo      TEXT NOT NULL,
    antes      TEXT NOT NULL DEFAULT '',
    despues    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_historial_cancion ON historial(cancion_id);
CREATE TABLE IF NOT EXISTS ajustes (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
"""


class Registro:
    """Acceso a registro.db. Se puede usar desde varios hilos (tiene su propio candado)."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else core.data_dir() / DB_NAME
        nueva = not self.path.exists()
        self._lock = threading.RLock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(ESQUEMA)
        self.db.commit()
        self.nueva = nueva
        if nueva:
            self._backup_dir()  # crea la carpeta de copias

    # ---------------------------------------------------------------- básicos
    def close(self) -> None:
        with self._lock:
            self.db.close()

    def _q(self, sql: str, params: Iterable = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.db.execute(sql, tuple(params)).fetchall()

    def ajuste(self, clave: str, defecto=None):
        r = self._q("SELECT valor FROM ajustes WHERE clave=?", (clave,))
        if not r:
            return defecto
        try:
            return json.loads(r[0]["valor"])
        except Exception:
            return defecto

    def set_ajuste(self, clave: str, valor) -> None:
        with self._lock:
            self.db.execute("INSERT INTO ajustes(clave, valor) VALUES(?, ?) "
                            "ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
                            (clave, json.dumps(valor, ensure_ascii=False)))
            self.db.commit()

    # ------------------------------------------------------------------ listas
    def estados(self) -> list[str]:
        lst = self.ajuste("estados") or list(ESTADOS_BASE)
        for e in ESTADOS_FIJOS:
            if e not in lst:
                lst.append(e)
        return lst

    def generos(self) -> list[str]:
        return self.ajuste("generos") or list(GENEROS_BASE)

    def set_estados(self, lst: list[str]) -> None:
        lst = _sin_repetir(lst)
        for e in ESTADOS_FIJOS:
            if e not in lst:
                lst.append(e)
        self.set_ajuste("estados", lst)

    def set_generos(self, lst: list[str]) -> None:
        self.set_ajuste("generos", _sin_repetir(lst))

    def _asegurar_en_lista(self, nombre: str, valor: str) -> None:
        if not valor:
            return
        lst = self.estados() if nombre == "estados" else self.generos()
        if valor not in lst:
            lst.append(valor)
            self.set_ajuste(nombre, lst)

    def meta_mensual(self) -> int:
        try:
            return int(self.ajuste("meta_mensual", 0) or 0)
        except (TypeError, ValueError):
            return 0

    # ---------------------------------------------------------------- consultas
    def total(self) -> int:
        return self._q("SELECT COUNT(*) n FROM canciones")[0]["n"]

    def packs(self) -> list[str]:
        return [r["pack"] for r in self._q(
            "SELECT pack, MAX(fecha_registro) f FROM canciones WHERE pack<>'' GROUP BY pack ORDER BY f DESC, pack")]

    def todas(self) -> list[dict]:
        return [dict(r) for r in self._q("SELECT * FROM canciones ORDER BY id")]

    def get(self, cid: int) -> Optional[dict]:
        r = self._q("SELECT * FROM canciones WHERE id=?", (cid,))
        return dict(r[0]) if r else None

    def por_clave(self, artista: str, titulo: str) -> list[dict]:
        return [dict(r) for r in self._q("SELECT * FROM canciones WHERE clave=? ORDER BY id",
                                         (clave_de(artista, titulo),))]

    def claves_repetidas(self) -> set[str]:
        return {r["clave"] for r in self._q(
            "SELECT clave FROM canciones WHERE clave<>'' GROUP BY clave HAVING COUNT(*)>1")}

    def historial(self, cid: int) -> list[dict]:
        return [dict(r) for r in self._q(
            "SELECT fecha, campo, antes, despues FROM historial WHERE cancion_id=? ORDER BY id DESC", (cid,))]

    # ------------------------------------------------------------------ cambios
    def agregar(self, datos: dict, origen: str = "manual", fecha: Optional[str] = None,
                cid: Optional[int] = None, guardar: bool = True) -> int:
        d = {k: str(datos.get(k) or "").strip() for k in
             ("titulo", "artista", "genero", "estado", "fecha_registro", "fecha_montaje", "pack",
              "archivo", "formato", "video_id", "video_titulo", "notas", "texto_original")}
        d["estado"] = d["estado"] or "Descargada"
        d["fecha_registro"] = d["fecha_registro"] or (fecha if fecha is not None else hoy())
        if d["estado"] == "Montada" and not d["fecha_montaje"]:
            d["fecha_montaje"] = d["fecha_registro"] if origen in ("excel", "biblioteca") else hoy()
        d["clave"] = clave_de(d["artista"], d["titulo"])
        d["origen"] = origen
        d["creado"] = d["modificado"] = ahora()
        cols = list(d)
        vals = [d[c] for c in cols]
        with self._lock:
            if cid is not None and not self._q("SELECT 1 FROM canciones WHERE id=?", (cid,)):
                cols, vals = ["id"] + cols, [cid] + vals
            cur = self.db.execute(
                f"INSERT INTO canciones({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})", vals)
            new_id = int(cur.lastrowid)
            self.db.execute("INSERT INTO historial(cancion_id, fecha, campo, antes, despues) VALUES(?,?,?,?,?)",
                            (new_id, ahora(), "creada", "", f"{d['estado']} ({origen})"))
            if guardar:
                self.db.commit()
        self._asegurar_en_lista("estados", d["estado"])
        self._asegurar_en_lista("generos", d["genero"])
        return new_id

    def actualizar(self, cid: int, cambios: dict, guardar: bool = True) -> bool:
        """Cambia campos de una canción y anota cada cambio en el historial."""
        with self._lock:
            actual = self.get(cid)
            if not actual:
                return False
            nuevos = {k: str(v if v is not None else "").strip() for k, v in cambios.items()
                      if k in actual and k not in ("id", "clave", "creado", "modificado")}
            # Fecha de montaje automática al pasar a "Montada"; se borra si deja de estarlo.
            if "estado" in nuevos and nuevos["estado"] != actual["estado"]:
                if nuevos["estado"] == "Montada" and not nuevos.get("fecha_montaje", actual["fecha_montaje"]):
                    nuevos["fecha_montaje"] = hoy()
                elif actual["estado"] == "Montada" and nuevos["estado"] != "Montada" and "fecha_montaje" not in nuevos:
                    nuevos["fecha_montaje"] = ""
            dif = {k: v for k, v in nuevos.items() if v != (actual[k] or "")}
            if not dif:
                return False
            if "titulo" in dif or "artista" in dif:
                dif["clave"] = clave_de(dif.get("artista", actual["artista"]), dif.get("titulo", actual["titulo"]))
            dif["modificado"] = ahora()
            self.db.execute(f"UPDATE canciones SET {', '.join(f'{k}=?' for k in dif)} WHERE id=?",
                            [*dif.values(), cid])
            t = ahora()
            for k, v in dif.items():
                if k in CAMPOS:
                    self.db.execute(
                        "INSERT INTO historial(cancion_id, fecha, campo, antes, despues) VALUES(?,?,?,?,?)",
                        (cid, t, k, actual[k] or "", v))
            if guardar:
                self.db.commit()
        if "estado" in dif:
            self._asegurar_en_lista("estados", dif["estado"])
        if "genero" in dif:
            self._asegurar_en_lista("generos", dif["genero"])
        return True

    def actualizar_varias(self, ids: Iterable[int], cambios: dict) -> int:
        n = 0
        with self._lock:
            for cid in ids:
                n += self.actualizar(cid, cambios, guardar=False)
            self.db.commit()
        return n

    def intercambiar_artista_titulo(self, ids: Iterable[int]) -> int:
        n = 0
        with self._lock:
            for cid in ids:
                r = self.get(cid)
                if r:
                    n += self.actualizar(cid, {"artista": r["titulo"], "titulo": r["artista"]}, guardar=False)
            self.db.commit()
        return n

    def limpiar_textos(self, ids: Iterable[int]) -> int:
        n = 0
        with self._lock:
            for cid in ids:
                r = self.get(cid)
                if r:
                    n += self.actualizar(cid, {"artista": limpiar_texto(r["artista"]),
                                               "titulo": limpiar_texto(r["titulo"])}, guardar=False)
            self.db.commit()
        return n

    def eliminar(self, ids: Iterable[int]) -> int:
        ids = list(ids)
        with self._lock:
            self.copia_seguridad("antes_de_eliminar")
            for cid in ids:
                self.db.execute("DELETE FROM canciones WHERE id=?", (cid,))
                self.db.execute("DELETE FROM historial WHERE cancion_id=?", (cid,))
            self.db.commit()
        return len(ids)

    # ---------------------------------------------------- unión con las descargas
    def registrar_descarga(self, song: "core.Song", pack: str, fmt: str, genero: str = "") -> int:
        """Anota una canción recién descargada (o copiada desde otro pack).
        Si ya estaba en el registro y aún no se había descargado, la pasa a 'Descargada';
        si ya estaba montada no le baja el estado, solo completa los datos que falten."""
        c = song.current
        datos = {
            "titulo": song.title, "artista": song.artist, "genero": genero, "estado": "Descargada",
            "pack": pack, "archivo": str(song.output or ""), "formato": fmt,
            "video_id": c.id if c else "", "video_titulo": c.title if c else "",
            "texto_original": song.query,
        }
        with self._lock:
            prev = self.por_clave(song.artist, song.title)
            if not prev:
                return self.agregar(datos, origen="descarga")
            r = prev[-1]
            cambios = {k: datos[k] for k in ("pack", "archivo", "formato", "video_id", "video_titulo")}
            if r["estado"] in ("Pendiente", "En Proceso", ""):
                cambios["estado"] = "Descargada"
            if genero and not r["genero"]:
                cambios["genero"] = genero
            self.actualizar(r["id"], cambios)
            return r["id"]

    def migrar_biblioteca(self, items: dict) -> int:
        """Pasa al registro lo que la versión 1.0 tenía en biblioteca.json."""
        n = 0
        with self._lock:
            for it in items.values():
                name = it.get("name", "")
                artista, titulo = (name.split(" - ", 1) + [""])[:2] if " - " in name else ("", name)
                if not titulo or self.por_clave(artista, titulo):
                    continue
                self.agregar({
                    "titulo": titulo, "artista": artista, "estado": "Descargada", "pack": it.get("pack", ""),
                    "archivo": it.get("file", ""), "formato": it.get("format", ""),
                    "video_id": it.get("video_id", ""), "video_titulo": it.get("video_title", ""),
                    "fecha_registro": fecha_iso(it.get("date", "")[:10]), "texto_original": name,
                }, origen="biblioteca", guardar=False)
                n += 1
            self.db.commit()
        return n

    # ----------------------------------------------------------- copias de seguridad
    def _backup_dir(self) -> Path:
        p = self.path.parent / "copias_registro"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def copia_seguridad(self, motivo: str = "") -> Optional[Path]:
        """Copia registro.db a copias_registro/ (guarda las 20 más recientes)."""
        try:
            d = self._backup_dir()
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = d / f"registro_{stamp}{('_' + motivo) if motivo else ''}.db"
            with self._lock:
                self.db.commit()
                bk = sqlite3.connect(str(dest))
                self.db.backup(bk)
                bk.close()
            viejas = sorted(d.glob("registro_*.db"))[:-20]
            for v in viejas:
                v.unlink(missing_ok=True)
            return dest
        except Exception:
            return None


def _sin_repetir(lst: Iterable[str]) -> list[str]:
    out: list[str] = []
    for x in lst:
        x = (x or "").strip()
        if x and x not in out:
            out.append(x)
    return out


# --------------------------------------------------------------------------
# Filtros (los usa la tabla del registro, las estadísticas y el reporte)
# --------------------------------------------------------------------------
@dataclass
class Filtro:
    texto: str = ""
    estado: str = ""
    genero: str = ""
    pack: str = ""
    desde: str = ""      # fecha de registro, 'YYYY-MM-DD' incluida
    hasta: str = ""
    solo_repetidas: bool = False

    def describir(self) -> str:
        partes = []
        if self.texto:
            partes.append(f'texto "{self.texto}"')
        if self.estado:
            partes.append(f"estado {self.estado}")
        if self.genero:
            partes.append(f"género {self.genero}")
        if self.pack:
            partes.append(f"pack {self.pack}")
        if self.desde or self.hasta:
            partes.append(f"registradas {self.desde or '…'} a {self.hasta or '…'}")
        if self.solo_repetidas:
            partes.append("solo posibles repetidas")
        return "Todas las canciones" if not partes else "Filtro: " + ", ".join(partes)


def filtrar(filas: list[dict], f: Filtro, repetidas: Optional[set[str]] = None) -> list[dict]:
    palabras = core.normalize(f.texto).split() if f.texto else []
    out = []
    for r in filas:
        if f.estado and r["estado"] != f.estado:
            continue
        if f.genero:
            if f.genero == SIN_GENERO:
                if r["genero"]:
                    continue
            elif r["genero"] != f.genero:
                continue
        if f.pack and r["pack"] != f.pack:
            continue
        fr = r["fecha_registro"] or ""
        if f.desde and (not fr or fr < f.desde):
            continue
        if f.hasta and (not fr or fr > f.hasta):
            continue
        if f.solo_repetidas and (repetidas is None or r["clave"] not in repetidas):
            continue
        if palabras:
            hay = core.normalize(f"{r['titulo']} {r['artista']} {r['pack']} {r['notas']} {r['id']}")
            if not all(p in hay for p in palabras):
                continue
        out.append(r)
    return out


def periodos(filas: list[dict]) -> list[tuple[str, str, str]]:
    """Opciones de período para las estadísticas: (nombre, desde, hasta)."""
    t = date.today()
    ops = [("Todo", "", ""),
           ("Últimos 7 días", (t - timedelta(days=6)).isoformat(), t.isoformat()),
           ("Últimos 30 días", (t - timedelta(days=29)).isoformat(), t.isoformat())]
    meses = sorted({(r["fecha_registro"] or "")[:7] for r in filas if r["fecha_registro"]}
                   | {t.strftime("%Y-%m")}, reverse=True)
    for ym in meses:
        y, m = int(ym[:4]), int(ym[5:7])
        fin = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
        ops.append((nombre_mes(ym), f"{ym}-01", fin.isoformat()))
    return ops


# --------------------------------------------------------------------------
# Estadísticas
# --------------------------------------------------------------------------
def estadisticas(filas: list[dict], todas: list[dict], desde: str = "", hasta: str = "",
                 meta: int = 0, estados_orden: Optional[list[str]] = None) -> dict:
    """filas = canciones registradas en el período. todas = todo el registro
    (para contar las montadas en el período por su fecha de montaje)."""
    st = Counter(r["estado"] for r in filas)
    orden = [e for e in (estados_orden or []) if st.get(e)] + [e for e in st if e not in (estados_orden or [])]
    gen = Counter(r["genero"] or SIN_GENERO for r in filas)

    # artistas: se agrupan por el nombre normalizado y se muestra la forma más común
    grupos: dict[str, Counter] = defaultdict(Counter)
    for r in filas:
        a = artista_principal(r["artista"])
        if a and not core.normalize(a).startswith(("varios", "por clasificar", "desconocido")):
            grupos[core.normalize(a)][a] += 1
    artistas = sorted(((c.most_common(1)[0][0], sum(c.values())) for c in grupos.values()),
                      key=lambda x: (-x[1], x[0].lower()))

    # agregadas en el tiempo: por día si el rango es de hasta ~62 días, si no por mes
    fechas = sorted(r["fecha_registro"] for r in filas if r["fecha_registro"])
    sin_fecha = sum(1 for r in filas if not r["fecha_registro"])
    if fechas:
        d0 = date.fromisoformat(desde) if desde else date.fromisoformat(fechas[0])
        d1 = date.fromisoformat(hasta) if hasta else date.fromisoformat(fechas[-1])
        d1 = min(d1, max(date.today(), date.fromisoformat(fechas[-1])))
    else:
        d0 = d1 = date.today()
    tiempo: list[tuple[str, int]] = []
    if fechas and (d1 - d0).days <= 62:
        c = Counter(fechas)
        d = d0
        while d <= d1:
            tiempo.append((d.isoformat(), c.get(d.isoformat(), 0)))
            d += timedelta(days=1)
        escala = "día"
    else:
        c = Counter(f[:7] for f in fechas)
        if fechas:
            y, m = d0.year, d0.month
            while (y, m) <= (d1.year, d1.month):
                k = f"{y:04d}-{m:02d}"
                tiempo.append((k, c.get(k, 0)))
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        escala = "mes"

    montadas_periodo = sum(
        1 for r in todas if r["estado"] == "Montada" and r["fecha_montaje"]
        and (not desde or r["fecha_montaje"] >= desde) and (not hasta or r["fecha_montaje"] <= hasta))

    packs = Counter(r["pack"] for r in filas if r["pack"])
    dias_con_registro = Counter(fechas)
    return {
        "total": len(filas),
        "estados": [(e, st[e]) for e in orden],
        "generos": gen.most_common(),
        "artistas": artistas,
        "n_artistas": len(artistas),
        "tiempo": tiempo,
        "escala": escala,
        "sin_fecha": sin_fecha,
        "packs": packs.most_common(),
        "montadas_periodo": montadas_periodo,
        "meta": meta,
        "mejor_dia": dias_con_registro.most_common(1)[0] if dias_con_registro else None,
    }


# --------------------------------------------------------------------------
# Importar desde Excel
# --------------------------------------------------------------------------
# Palabras que suelen aparecer en el encabezado de cada columna.
_PISTAS = {
    "titulo": ["titulo", "cancion", "tema", "song", "title", "nombre"],
    "artista": ["artista", "banda", "interprete", "cantante", "artist", "grupo"],
    "genero": ["genero", "ritmo", "genre", "estilo", "categoria"],
    "estado": ["estado", "status", "situacion", "gestion"],
    "fecha_registro": ["fecha de registro", "registro", "fecha descarga", "descarga", "agregada", "fecha"],
    "fecha_montaje": ["montaje", "fecha montaje", "subida", "fecha de subida", "al aire"],
    "pack": ["pack", "carpeta", "lote", "lista"],
    "notas": ["notas", "observaciones", "comentarios", "nota"],
}


@dataclass
class HojaExcel:
    nombre: str
    fila_encabezado: int                 # 1 = primera fila
    encabezados: list[str]
    filas: list[tuple]                   # solo los datos (debajo del encabezado)
    mapeo: dict[str, int] = field(default_factory=dict)   # campo -> índice de columna
    puntaje: int = 0


@dataclass
class LecturaExcel:
    path: Path
    hojas: list[HojaExcel]
    meta: Optional[int] = None

    @property
    def mejor(self) -> Optional[HojaExcel]:
        return max(self.hojas, key=lambda h: (h.puntaje, len(h.filas)), default=None)


def _adivinar_mapeo(encabezados: list[str]) -> tuple[dict[str, int], int]:
    norm = [core.normalize(h or "") for h in encabezados]
    mapeo: dict[str, int] = {}
    usados: set[int] = set()
    # primero los más específicos, para que "Fecha de Montaje" no se lo quede "fecha_registro"
    for campo in ("fecha_montaje", "titulo", "artista", "genero", "estado", "pack", "notas", "fecha_registro"):
        mejor = None
        for pista in _PISTAS[campo]:
            for i, h in enumerate(norm):
                if i in usados or not h:
                    continue
                if h == pista or pista in h:
                    mejor = i
                    break
            if mejor is not None:
                break
        if mejor is not None:
            mapeo[campo] = mejor
            usados.add(mejor)
    for i, h in enumerate(norm):
        if i not in usados and h in ("id", "no", "n", "num", "numero", "codigo"):
            mapeo["id"] = i
            break
    puntaje = sum(2 if c in ("titulo", "artista") else 0 if c == "id" else 1 for c in mapeo)
    return mapeo, puntaje


def leer_excel(path: Path) -> LecturaExcel:
    """Lee un .xlsx y adivina en qué hoja y fila está la tabla de canciones."""
    try:
        import openpyxl
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("Falta la librería openpyxl para leer Excel.") from e
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    hojas: list[HojaExcel] = []
    meta = None
    try:
        for ws in wb.worksheets:
            filas = [tuple(r) for r in ws.iter_rows(values_only=True)]
            # meta mensual: una celda que diga "meta" con un número al lado
            for r in filas[:60]:
                for i, v in enumerate(r):
                    if isinstance(v, str) and "meta" in core.normalize(v) and meta is None:
                        for w in r[i + 1:i + 4]:
                            if isinstance(w, (int, float)) and not isinstance(w, bool) and 0 < w < 10 ** 6:
                                meta = int(w)
                                break
            mejor: Optional[HojaExcel] = None
            for idx, r in enumerate(filas[:40]):
                textos = [str(v).strip() if v is not None else "" for v in r]
                if sum(1 for t in textos if t) < 2:
                    continue
                mapeo, puntaje = _adivinar_mapeo(textos)
                if "titulo" not in mapeo and "artista" not in mapeo:
                    continue
                if mejor is None or puntaje > mejor.puntaje:
                    datos = [x for x in filas[idx + 1:] if _fila_con_datos(x, mapeo)]
                    mejor = HojaExcel(ws.title, idx + 1, textos, datos, mapeo, puntaje)
            if mejor is None and filas:
                # sin encabezado reconocible: se ofrece igual, con la primera fila como encabezado
                textos = [str(v).strip() if v is not None else f"Columna {i + 1}" for i, v in enumerate(filas[0])]
                mejor = HojaExcel(ws.title, 1, textos, [x for x in filas[1:] if any(v not in (None, "") for v in x)])
            if mejor is not None:
                hojas.append(mejor)
    finally:
        wb.close()
    return LecturaExcel(Path(path), hojas, meta)


def _fila_con_datos(r: tuple, mapeo: dict[str, int]) -> bool:
    for c in ("titulo", "artista"):
        i = mapeo.get(c)
        if i is not None and i < len(r) and r[i] not in (None, ""):
            return True
    return False


@dataclass
class ResultadoImport:
    nuevas: int = 0
    actualizadas: int = 0
    completadas: int = 0
    ya_estaban: int = 0
    vacias: int = 0
    limpiadas: int = 0
    repetidas_en_excel: int = 0
    estados_nuevos: list[str] = field(default_factory=list)
    generos_nuevos: list[str] = field(default_factory=list)
    sin_estado: int = 0
    respaldo: Optional[Path] = None

    def resumen(self) -> str:
        s = [f"✔ Nuevas en el registro: {self.nuevas}"]
        if self.ya_estaban:
            s.append(f"● Ya estaban (no se tocaron): {self.ya_estaban}")
        if self.completadas:
            s.append(f"✚ Ya estaban y se completaron con datos del Excel (género, estado…): {self.completadas}")
        if self.actualizadas:
            s.append(f"↻ Actualizadas con lo del Excel: {self.actualizadas}")
        if self.repetidas_en_excel:
            s.append(f"⚠ Filas que parecen la misma canción dentro del Excel: {self.repetidas_en_excel} "
                     "(se importaron; búscalas con «Solo posibles repetidas»)")
        if self.limpiadas:
            s.append(f"✂ Textos limpiados (se quitó «Video Oficial» y similares): {self.limpiadas}")
        if self.sin_estado:
            s.append(f"Sin estado en el Excel → quedaron como «Descargada»: {self.sin_estado}")
        if self.estados_nuevos:
            s.append("Estados nuevos agregados a la lista: " + ", ".join(self.estados_nuevos))
        if self.generos_nuevos:
            s.append("Géneros nuevos agregados a la lista: " + ", ".join(self.generos_nuevos))
        if self.vacias:
            s.append(f"Filas sin título ni artista (se saltaron): {self.vacias}")
        return "\n".join(s)


def _estado_de(valor, estados: list[str]) -> str:
    if valor in (None, ""):
        return ""
    v = str(valor).strip()
    nv = core.normalize(v)
    for e in estados:
        ne = core.normalize(e)
        if nv == ne or nv.startswith(ne + " ") or ne.startswith(nv + " "):
            return e
    sinon = {"subida": "Montada", "subido": "Montada", "al aire": "Montada", "montado": "Montada",
             "descargado": "Descargada", "pendiente por descargar": "Pendiente", "en revision": "En Proceso",
             "proceso": "En Proceso", "en proceso calidad": "En Proceso"}
    for k, e in sinon.items():
        if nv == k or nv.startswith(k):
            return e
    return v


def _genero_de(valor, generos: list[str]) -> str:
    if valor in (None, ""):
        return ""
    v = str(valor).strip()
    nv = core.normalize(v)
    for g in generos:
        if core.normalize(g) == nv:
            return g
    return v


def importar(reg: Registro, hoja: HojaExcel, mapeo: dict[str, int], limpiar: bool = True,
             actualizar_existentes: bool = False, meta: Optional[int] = None,
             origen: str = "excel") -> ResultadoImport:
    """Pasa las filas de la hoja al registro.

    Para no duplicar al importar dos veces el mismo Excel, se compara por canción:
    si en el Excel una canción aparece 2 veces y en el registro ya hay 2, no se agrega nada;
    si en el registro hay 1, se agrega solo la que falta.
    """
    res = ResultadoImport()
    res.respaldo = reg.copia_seguridad("antes_de_importar")
    estados_antes, generos_antes = set(reg.estados()), set(reg.generos())
    estados, generos = reg.estados(), reg.generos()

    def val(r: tuple, campo: str):
        i = mapeo.get(campo)
        return r[i] if i is not None and i < len(r) else None

    en_registro: dict[str, list[int]] = defaultdict(list)
    for row in reg._q("SELECT id, clave FROM canciones ORDER BY id"):
        en_registro[row["clave"]].append(row["id"])
    vistas: Counter = Counter()

    usar_id = "id" in mapeo
    por_guardar: list[tuple[dict, Optional[int]]] = []
    with reg._lock:
        for r in hoja.filas:
            titulo_raw = val(r, "titulo")
            artista_raw = val(r, "artista")
            titulo = str(titulo_raw).strip() if titulo_raw not in (None, "") else ""
            artista = str(artista_raw).strip() if artista_raw not in (None, "") else ""
            if not artista and " - " in titulo and "artista" not in mapeo:
                artista, titulo = [p.strip() for p in titulo.split(" - ", 1)]
            if not titulo and not artista:
                res.vacias += 1
                continue
            original = f"{artista} - {titulo}" if artista else titulo
            limpiada = False
            if limpiar:
                t2, a2 = limpiar_texto(titulo), limpiar_texto(artista)
                limpiada = (t2, a2) != (titulo, artista)
                titulo, artista = t2, a2
            estado = _estado_de(val(r, "estado"), estados)
            if not estado:
                res.sin_estado += 1
                estado = "Descargada"
            if estado not in estados:
                estados.append(estado)
            genero = _genero_de(val(r, "genero"), generos)
            if genero and genero not in generos:
                generos.append(genero)
            datos = {
                "titulo": titulo, "artista": artista, "genero": genero, "estado": estado,
                "fecha_registro": fecha_iso(val(r, "fecha_registro")),
                "fecha_montaje": fecha_iso(val(r, "fecha_montaje")),
                "pack": val(r, "pack") or "", "notas": val(r, "notas") or "",
                "texto_original": original,
            }
            k = clave_de(artista, titulo)
            vistas[k] += 1
            n = vistas[k]
            existentes = en_registro.get(k, [])
            if n <= len(existentes):
                eid = existentes[n - 1]
                if eid is None:          # repetida dentro de este mismo Excel, aún sin guardar
                    res.ya_estaban += 1
                    continue
                if actualizar_existentes:
                    cambios = {c: datos[c] for c in ("genero", "estado", "fecha_registro", "fecha_montaje",
                                                      "pack", "notas") if c in mapeo and datos[c]}
                    if reg.actualizar(eid, cambios, guardar=False):
                        res.actualizadas += 1
                    else:
                        res.ya_estaban += 1
                else:
                    # completar lo que esté vacío (p. ej. una canción que el programa descargó
                    # y que en el Excel ya tiene género o ya figura como montada)
                    ex = reg.get(eid) or {}
                    cambios = {c: datos[c] for c in ("genero", "fecha_montaje", "pack", "notas")
                               if c in mapeo and datos[c] and not ex.get(c)}
                    if (ex.get("origen") in ("descarga", "biblioteca") and ex.get("estado") == "Descargada"
                            and "estado" in mapeo and datos["estado"] and datos["estado"] != "Descargada"):
                        cambios["estado"] = datos["estado"]
                    if cambios and reg.actualizar(eid, cambios, guardar=False):
                        res.completadas += 1
                    else:
                        res.ya_estaban += 1
                continue
            excel_id = None
            if usar_id:
                try:
                    excel_id = int(val(r, "id"))
                except (TypeError, ValueError):
                    excel_id = None
            por_guardar.append((datos, excel_id))
            en_registro[k].append(None)
            res.nuevas += 1
            res.limpiadas += limpiada
            if n > 1:
                res.repetidas_en_excel += 1
        # Se guardan primero las que pueden conservar el ID que traen del Excel, y después
        # las demás (con un número nuevo), para que un choque no corra todos los IDs.
        ocupados = {row["id"] for row in reg._q("SELECT id FROM canciones")}
        luego = []
        for datos, excel_id in por_guardar:
            if excel_id is not None and excel_id > 0 and excel_id not in ocupados:
                ocupados.add(excel_id)
                reg.agregar(datos, origen=origen, fecha="", cid=excel_id, guardar=False)
            else:
                luego.append(datos)
        for datos in luego:
            reg.agregar(datos, origen=origen, fecha="", guardar=False)
        reg.db.commit()
    reg.set_estados(estados)
    reg.set_generos(generos)
    if meta:
        reg.set_ajuste("meta_mensual", int(meta))
    res.estados_nuevos = [e for e in estados if e not in estados_antes]
    res.generos_nuevos = [g for g in generos if g not in generos_antes]
    return res


# --------------------------------------------------------------------------
# Exportar el reporte a Excel
# --------------------------------------------------------------------------
def exportar(path: Path, filas: list[dict], reg: Registro, descripcion: str = "") -> Path:
    """Crea un .xlsx con la hoja 'Inventario' (mismas columnas que el control de Excel,
    más pack y video) y una hoja 'Resumen' con conteos y gráficos."""
    import openpyxl
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.Workbook()
    azul = PatternFill("solid", fgColor="1F4E78")
    claro = PatternFill("solid", fgColor="DDEBF7")
    blanco_b = Font(bold=True, color="FFFFFF")
    negrita = Font(bold=True)
    titulo_f = Font(bold=True, size=14, color="1F4E78")
    gris = Font(italic=True, color="666666")
    borde = Border(bottom=Side(style="thin", color="BFBFBF"))
    FMT_FECHA = "yyyy-mm-dd"

    # ---------------- Inventario
    ws = wb.active
    ws.title = "Inventario"
    cols = [("ID", 7), ("Título de la Canción", 38), ("Artista / Banda", 32), ("Género Musical", 24),
            ("Estado de Gestión", 16), ("Fecha de Registro", 14), ("Fecha de Montaje", 14),
            ("Pack", 22), ("Notas", 28), ("Video de YouTube", 44), ("Archivo", 50)]
    ws["A1"] = "INVENTARIO DE CANCIONES - URESTV"
    ws["A1"].font = titulo_f
    ws["A2"] = f"{descripcion or 'Todas las canciones'} · {len(filas)} canciones · generado {ahora()[:16]}"
    ws["A2"].font = gris
    H = 4
    for j, (name, w) in enumerate(cols, 1):
        c = ws.cell(row=H, column=j, value=name)
        c.font, c.fill = blanco_b, azul
        c.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.row_dimensions[H].height = 30
    for i, r in enumerate(filas, H + 1):
        vals = [r["id"], r["titulo"], r["artista"], r["genero"], r["estado"],
                _a_fecha(r["fecha_registro"]), _a_fecha(r["fecha_montaje"]), r["pack"], r["notas"],
                f"https://www.youtube.com/watch?v={r['video_id']}" if r["video_id"] else "", r["archivo"]]
        for j, v in enumerate(vals, 1):
            c = ws.cell(row=i, column=j, value=v if v != "" else None)
            if j in (6, 7):
                c.number_format = FMT_FECHA
    ultima = H + max(1, len(filas))
    ws.freeze_panes = ws.cell(row=H + 1, column=2)
    ws.auto_filter.ref = f"A{H}:{get_column_letter(len(cols))}{ultima}"

    # listas desplegables para Estado y Género (como en el control original)
    wl = wb.create_sheet("Listas")
    wl["A1"], wl["B1"] = "Estados", "Géneros"
    for i, e in enumerate(reg.estados(), 2):
        wl.cell(row=i, column=1, value=e)
    for i, g in enumerate(reg.generos(), 2):
        wl.cell(row=i, column=2, value=g)
    wl.sheet_state = "hidden"
    n_e, n_g = len(reg.estados()) + 1, len(reg.generos()) + 1
    dv_e = DataValidation(type="list", formula1=f"=Listas!$A$2:$A${n_e}", allow_blank=True)
    dv_g = DataValidation(type="list", formula1=f"=Listas!$B$2:$B${n_g}", allow_blank=True)
    ws.add_data_validation(dv_e)
    ws.add_data_validation(dv_g)
    dv_e.add(f"E{H + 1}:E{ultima + 2000}")
    dv_g.add(f"D{H + 1}:D{ultima + 2000}")

    # ---------------- Resumen
    rs = wb.create_sheet("Resumen", 0)
    rs.column_dimensions["A"].width = 34
    rs.column_dimensions["B"].width = 14
    rs.column_dimensions["C"].width = 12
    rs.column_dimensions["E"].width = 34
    rs.column_dimensions["F"].width = 14
    rs["A1"] = "REPORTE DE CANCIONES - URESTV"
    rs["A1"].font = titulo_f
    rs["A2"] = f"{descripcion or 'Todas las canciones'} · generado {ahora()[:16]}"
    rs["A2"].font = gris
    rango_e = f"Inventario!$E${H + 1}:$E${ultima}"
    rango_d = f"Inventario!$D${H + 1}:$D${ultima}"
    rango_f = f"Inventario!$F${H + 1}:$F${ultima}"

    def encabezado(fila: int, col: int, textos: list[str]) -> None:
        for k, t in enumerate(textos):
            c = rs.cell(row=fila, column=col + k, value=t)
            c.font, c.fill = negrita, claro

    st = estadisticas(filas, reg.todas(), meta=reg.meta_mensual(), estados_orden=reg.estados())
    rs["A4"], rs["B4"] = "Total de canciones", f"=COUNTA(Inventario!$A${H + 1}:$A${ultima})"
    rs["A4"].font = rs["B4"].font = Font(bold=True, size=12)
    rs["A5"], rs["B5"] = "Artistas distintos", st["n_artistas"]
    meta = reg.meta_mensual()
    if meta:
        rs["A6"], rs["B6"] = "Meta mensual (canciones)", meta

    # por estado
    f0 = 8
    rs.cell(row=f0 - 1, column=1, value="POR ESTADO").font = negrita
    encabezado(f0, 1, ["Estado", "Canciones", "% del total"])
    estados = [e for e, _ in st["estados"]] or reg.estados()
    for k, e in enumerate(estados, f0 + 1):
        rs.cell(row=k, column=1, value=e)
        rs.cell(row=k, column=2, value=f'=COUNTIF({rango_e},A{k})')
        c = rs.cell(row=k, column=3, value=f"=IF($B$4=0,0,B{k}/$B$4)")
        c.number_format = "0.0%"
    fin_e = f0 + len(estados)

    # por género
    g0 = fin_e + 3
    rs.cell(row=g0 - 1, column=1, value="POR GÉNERO").font = negrita
    encabezado(g0, 1, ["Género", "Canciones", "% del total"])
    gens = [g for g, _ in st["generos"]]
    for k, g in enumerate(gens, g0 + 1):
        rs.cell(row=k, column=1, value=g)
        formula = f"=COUNTBLANK({rango_d})" if g == SIN_GENERO else f"=COUNTIF({rango_d},A{k})"
        rs.cell(row=k, column=2, value=formula)
        c = rs.cell(row=k, column=3, value=f"=IF($B$4=0,0,B{k}/$B$4)")
        c.number_format = "0.0%"
    fin_g = g0 + len(gens)

    # agregadas por mes (siempre por mes en el reporte)
    m0 = fin_g + 3
    rs.cell(row=m0 - 1, column=1, value="AGREGADAS POR MES (fecha de registro)").font = negrita
    encabezado(m0, 1, ["Mes", "Canciones"])
    meses = sorted({(r["fecha_registro"] or "")[:7] for r in filas if r["fecha_registro"]})
    for k, ym in enumerate(meses, m0 + 1):
        y, m = int(ym[:4]), int(ym[5:7])
        ini = date(y, m, 1)
        fin = date(y + (m == 12), m % 12 + 1, 1)
        rs.cell(row=k, column=1, value=nombre_mes(ym))
        rs.cell(row=k, column=2, value=(f'=COUNTIFS({rango_f},">="&DATE({ini.year},{ini.month},1),'
                                        f'{rango_f},"<"&DATE({fin.year},{fin.month},1))'))
    fin_m = m0 + len(meses)

    # top artistas (valores calculados: agrupa variantes del mismo nombre)
    rs.cell(row=7, column=5, value="ARTISTAS CON MÁS CANCIONES (artista principal)").font = negrita
    encabezado(8, 5, ["Artista", "Canciones"])
    for k, (a, n) in enumerate(st["artistas"][:30], 9):
        rs.cell(row=k, column=5, value=a)
        rs.cell(row=k, column=6, value=n)

    # packs
    p0 = 9 + min(30, len(st["artistas"])) + 2
    if st["packs"]:
        rs.cell(row=p0 - 1, column=5, value="POR PACK").font = negrita
        encabezado(p0, 5, ["Pack", "Canciones"])
        for k, (p, n) in enumerate(st["packs"][:40], p0 + 1):
            rs.cell(row=k, column=5, value=p)
            rs.cell(row=k, column=6, value=n)

    for row in rs.iter_rows(min_row=f0 + 1, max_row=max(fin_m, 9), max_col=6):
        for c in row:
            if c.value is not None:
                c.border = borde

    # gráficos
    def grafico(titulo: str, r0: int, r1: int, ancla: str, horizontal: bool = False) -> None:
        if r1 <= r0:
            return
        ch = BarChart()
        ch.type = "bar" if horizontal else "col"
        ch.title = titulo
        ch.legend = None
        ch.style = 10
        data = Reference(rs, min_col=2, min_row=r0, max_row=r1)
        cats = Reference(rs, min_col=1, min_row=r0 + 1, max_row=r1)
        ch.add_data(data, titles_from_data=True)
        ch.set_categories(cats)
        ch.height, ch.width = 7.5, 15
        rs.add_chart(ch, ancla)

    grafico("Canciones por estado", f0, fin_e, "H2")
    grafico("Canciones por género", g0, fin_g, "H18", horizontal=True)
    grafico("Agregadas por mes", m0, fin_m, "H34")

    wb.calculation.fullCalcOnLoad = True
    path = Path(path)
    tmp = path.with_name(path.stem + ".tmp.xlsx")
    wb.save(str(tmp))
    shutil.move(str(tmp), str(path))
    return path


def _a_fecha(s: str):
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return s
