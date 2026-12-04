# Urestv Descargas

Programa de escritorio (Windows) para armar los packs de música del canal **Urestv**
del Centro Botánico. Reemplaza el `.bat` + `yt-dlp.exe` + ffmpeg que se usaba a mano.

Deja cada video en el **mismo formato que ya usaba el `.bat`**: MP4 1920×1080, H.264
(`libx264`, preset `fast`, CRF 20), audio AAC 192 kbps a 48 kHz, con barras negras si el
original no es 16:9. Esto es lo que espera la cabecera del canal.

## Cómo se usa

1. **Lista**: pega las canciones (una por línea, `Artista - Canción`) o usa **Abrir .txt…**.
   Para forzar un video exacto, agrega ` | https://youtube.com/...` al final de la línea.
2. **Buscar videos**: el programa busca en YouTube y elige el mejor resultado por canción.
   Las que le generen duda quedan marcadas con **⚠ Revisar** (por ejemplo, si lo más probable
   es un enganchado, un "en vivo", un karaoke, una versión de otro artista o un video muy largo).
3. **Revisar**: haz clic en una fila y abajo verás las otras opciones; doble clic para cambiar.
   También puedes ver el video en el navegador, pegar otro enlace o quitar la canción.
4. **Descargar**: escribe el *nombre del pack* (ej. `MUSICA DICIEMBRE 3`), elige la carpeta base
   (por defecto `D:\MUSICA`) y pulsa Descargar. Los archivos quedan en `D:\MUSICA\<pack>\Artista - Canción.mp4`.

Opciones: **Solo audio MP3** (con título y artista en las etiquetas) y **Volver a descargar
aunque ya exista**.

## Qué mejora frente al `.bat`

- Muestra qué video eligió antes de bajar, en vez de tomar el primer resultado a ciegas.
- Nombres de archivo limpios (`Artista - Canción.mp4`) en lugar del título de YouTube.
- Recuerda lo ya descargado: si una canción ya está en otro pack, **la copia** en vez de bajarla de nuevo.
- Barra de progreso por canción, botón **Detener** y reporte de lo que falló.
- El archivo se arma en una carpeta temporal y solo se mueve al pack cuando está **terminado**,
  así la cabecera nunca ve videos a medias.
- Instala y actualiza solo yt-dlp, ffmpeg y Deno; ya no hay `.exe` sueltos que bajar a mano.

## Primer arranque

Al abrir por primera vez, si faltan herramientas el programa lo avisa y las instala (una sola vez,
~200 MB, desde sus páginas oficiales). También busca las que ya existan en `D:\MUSICA`,
`C:\ffmpeg\bin` o WinGet, igual que hacía el `.bat`.

- **yt-dlp**: busca y baja los videos de YouTube. Se actualiza solo si tiene más de 30 días
  (YouTube cambia seguido y las versiones viejas dejan de funcionar).
- **ffmpeg**: convierte el video al formato del canal.
- **Deno**: desde noviembre de 2025 yt-dlp lo necesita para que YouTube le entregue todos los formatos.

Se guardan en `%APPDATA%\UrestvDescargas\bin`. Allí también quedan la configuración,
`biblioteca.json` (lo ya descargado) y la carpeta `reportes`.

## Generar el .exe

Hace falta compilarlo en Windows (no se puede desde Linux/Mac). Dos caminos:

- **En un PC con Python 3.10+**: doble clic a `construir_exe.bat`. Queda en `dist\Urestv Descargas.exe`.
- **Con GitHub**: sube esta carpeta a un repositorio, ve a *Actions → Compilar para Windows → Run workflow*
  y descarga el `.exe` desde *Artifacts* (ver `.github/workflows/build-windows.yml`).

También se puede ejecutar sin compilar: `py urestv_descargas.py` (solo usa la librería estándar de Python).

Windows puede mostrar el aviso de "editor desconocido" (SmartScreen) la primera vez, porque el
`.exe` no está firmado digitalmente: *Más información → Ejecutar de todas formas*.

## Estructura

- `urestv_core.py` — lógica sin ventanas: lista, búsqueda, puntaje de candidatos, descarga, conversión, biblioteca.
- `urestv_descargas.py` — la ventana (tkinter).
- `lista_ejemplo.txt` — la lista de DICIEMBRE 3 para probar.

El formato del canal está al inicio de `urestv_core.py` (`FFMPEG_VIDEO_ARGS`, `VIDEO_W`, `VIDEO_H`).

## Aviso

Bajar videos de YouTube puede ir contra sus condiciones de uso, y emitir música de terceros
en el canal (en el local o por internet) normalmente requiere las licencias de comunicación pública
correspondientes. Conviene confirmarlo con el cliente.
