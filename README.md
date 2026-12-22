# Urestv Descargas

Programa de escritorio (Windows) para armar los packs de música del canal **Urestv**
del Centro Botánico. Reemplaza el `.bat` + `yt-dlp.exe` + ffmpeg que se usaba a mano.

Por defecto deja cada video en el formato **UresTV (AutoPowerTV)**, el que AutoPowerTV lee
sin dejar la duración en 00:00: MP4, H.264 perfil High 4.1, color yuv420p / Rec. 709,
1920×1080 a 30 fps constantes, audio AAC 192 kbps a 48 kHz y `+faststart`, con barras
negras si el original no es 16:9. Se puede cambiar en **Formato…** (ver más abajo).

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

Opciones: **Solo audio MP3** (con título y artista en las etiquetas), **Volver a descargar
aunque ya exista** y **Género (para el registro)**, que se le pone a todo el pack.

## Conversión con tarjeta de video y tiempo restante (versión 1.6)

**Tarjeta de video (GPU).** Si el PC tiene una tarjeta **NVIDIA** (GTX 10xx, RTX…), el programa
la usa para convertir los videos con su chip de compresión (NVENC). Es varias veces más rápido
que con el procesador y deja el PC libre para otras cosas. El formato final es el mismo
(H.264 High 4.1, 1080p, 30 fps, AAC), así que AutoPowerTV y vMix lo leen igual.

- Al abrir, en la línea de **Herramientas** aparece `GPU NVIDIA ✔ (conversión rápida)` o
  `GPU: no (convierte con el procesador)`.
- Durante la descarga, el estado dice **Convirtiendo con GPU 45%** cuando la está usando.
- Si la tarjeta falla con algún video, ese video se repite solo con el procesador. Tras 3 fallos
  seguidos, el programa deja de intentar con la GPU hasta que se vuelva a abrir.
- Sin tarjeta NVIDIA (o con una AMD/Intel) todo sigue igual que antes, con el procesador.
- Para desactivarla a mano: en `config.json` pon `"usar_gpu": false`.

**Tiempo restante.** La barra de avance muestra cuánto falta y a qué hora termina, por ejemplo
`43 de 1000: Convirtiendo con GPU 22%  ·  faltan ≈ 5 h 10 min (termina hoy 23:40)`.
Se calcula con el promedio de las últimas 15 canciones bajadas, así que se ajusta solo si la
conexión o el PC van más rápido o más lento. Si muchas canciones de la lista ya existen y se
saltan, terminará antes de lo que dice.

## Listas de trabajo con casillas (versión 1.5)

Se puede pegar o abrir la lista tal como la llenan a mano, por ejemplo:

```
=== VALLENATO (17) ===
001. [ ] Diomedes Díaz - Amarte Más No Pude  ->  Video oficial
002. [X] Alzate - Me Dedico a Beber  ->  Sale la letra en el video
003. [?] Giovanny Ayala - Piensa en Mí  ->  Hay videoclip, pero no lo vi en un canal oficial
```

- **[ ]** se busca y se baja · **[X]** se salta (no se baja) · **[?]** se busca pero queda en
  ⚠ Revisar para elegir el video a mano.
- Se quitan solos el número, la casilla y la nota después de `->`.
- Las secciones `=== VALLENATO (17) ===` se guardan como **género** en el registro (si no
  escribes otro en «Género»).
- Los títulos e instrucciones sin casilla se ignoran. Las listas simples
  (`Artista - Canción`, una por línea) siguen funcionando igual.

## Bloqueos de YouTube y discos que se desconectan (versión 1.4)

- **«YouTube frenó las descargas…»** (antes salía, mal traducido, como «YouTube pide iniciar
  sesión»): YouTube pide «confirmar que no eres un robot» cuando se bajan muchos videos seguidos o
  desde varios PC con el mismo internet. Ahora el programa **se detiene solo después de 3 bloqueos
  seguidos** (antes seguía y marcaba error en todas) y explica qué hacer. Lo pendiente queda guardado.
- **Conexión con YouTube…** (botón de arriba):
  - *Usar la sesión de*: el programa usa la sesión de YouTube de ese navegador, y con eso YouTube
    casi no frena. Recomendado **Firefox** (funciona aunque esté abierto). Chrome/Edge/Brave deben
    estar cerrados y aun así a veces Windows no deja leer su sesión.
  - *Archivo cookies.txt*: alternativa si el navegador no funciona.
  - *Pausa entre canciones*: segundos de espera entre descargas (por defecto 5).
  - **Probar**: comprueba en el momento si YouTube deja descargar.
- **«[WinError 21] El dispositivo no está listo»**: la carpeta del pack (por ejemplo `D:\MUSICA`)
  dejó de responder: disco externo/USB desconectado o dormido. Ahora la conversión se hace en el
  disco del PC y solo al final se copia al pack; si la carpeta no responde, el programa **espera
  hasta 3 minutos** a que vuelva y, si no vuelve, se detiene con un aviso en vez de fallar todas.
- **Buscar otra vez no borra lo elegido**: las canciones ya buscadas conservan su video; solo se
  buscan las nuevas y las que fallaron.
- Si YouTube tarda mucho en responder, el error sale en español.

## Listas grandes y apagones (versión 1.3)

- **La revisión ya no se pierde.** La lista buscada, con el video elegido para cada canción
  (incluidos los que cambiaste a mano o pegaste con enlace), se guarda sola en `sesion.json`
  después de buscar, de cada cambio en la revisión y de cada canción descargada. Si el PC se
  apaga, se suspende o el programa se cierra, al abrirlo de nuevo pregunta
  **«¿Recuperar la sesión?»**; di que sí y pulsa **4. Descargar** para seguir donde iba.
- **No deja que el PC se suspenda** mientras busca o descarga (en Windows y en Linux).
  Ojo: no puede evitar la suspensión al **cerrar la tapa** del portátil ni por **batería baja**;
  para dejarlo toda la noche, déjalo conectado al cargador y con la tapa abierta.
- **Al buscar, se salta lo que ya está en la carpeta del pack**, así no se vuelven a buscar ni
  a revisar las canciones ya descargadas (salvo que marques «Volver a descargar»).
- Si pulsas «Buscar videos» con una lista ya revisada y sin descargar, pide confirmación antes
  de borrar esas elecciones.
- Al empezar a descargar se limpia lo que haya quedado a medias de una descarga interrumpida.

## Formato de video (versión 1.2)

Junto a **Video MP4** está el botón **Formato…**, con tres opciones:

- **UresTV (AutoPowerTV)** — recomendado. MP4 · H.264 High 4.1 · yuv420p · Rec. 709 ·
  1920×1080 · 30 fps · AAC 192 kbps 48 kHz · `+faststart`.
- **Personalizado** — los mismos parámetros, editables: resolución (1080p, 720p…), qué hacer si
  el video no es 16:9 (barras, recortar o estirar), cuadros por segundo (30, 29.97, 60, 59.94,
  25, 24 u original), calidad CRF, velocidad, perfil/nivel H.264, audio y las casillas Rec. 709
  y `+faststart`. Para 60 fps el nivel sube solo a 4.2.
- **Libre** — escribes tú las opciones de ffmpeg (el programa pone la entrada, `-f mp4` y la
  salida). Trae copiadas las de UresTV como punto de partida y avisa si falta algo que
  AutoPowerTV necesita.

Qué significa cada cosa: **H.264** es la compresión de video que todo reproductor entiende;
**yuv420p** es la forma estándar de guardar el color; **AAC** es el audio del MP4; **fps** son
cuadros por segundo; **CRF** es la calidad (más bajo = mejor y más pesado); **`+faststart`**
pone el índice del MP4 (donde va la duración) al principio del archivo: **sin eso AutoPowerTV
muestra 00:00**.

El programa recuerda con qué formato se hizo cada archivo: si cambias el formato, no reutiliza
(copia) archivos de otros packs hechos con el formato anterior, sino que los vuelve a convertir.

### Revisar / convertir videos

Botón **Revisar / convertir videos…** (arriba). Sirve para los videos que no vienen de YouTube:
exportados de Premiere, CapCut, generadores de IA, etc.

1. **Agregar videos…** o **Agregar carpeta…**: cada archivo sale con ✔ si AutoPowerTV lo va a
   leer bien o ✖ con la razón (HEVC/H.265, AV1, ProRes, color que no es yuv420p, más de 1080p,
   más de 60 fps, audio que no es AAC, o sin `+faststart`).
2. **Convertir**: convierte los que tienen ✖ (o los seleccionados) con el formato elegido en
   **Formato…**. Quedan en una subcarpeta **Convertidos UresTV** junto a cada archivo, con el
   mismo nombre en `.mp4`. El original no se toca.

Si exportas tú mismo desde Premiere/CapCut: MP4 (H.264), perfil Main o High, Rec. 709 / 4:2:0,
audio AAC 44.1 o 48 kHz. Evita HEVC (H.265), AV1 o ProRes.

## Registro de canciones (versión 1.1)

El programa lleva la cuenta de todo lo descargado y montado. Tiene tres pestañas:
**Descargar**, **Registro** y **Estadísticas**.

### Primer uso: pasar el Excel al programa

1. Pestaña **Registro → Importar Excel…** y elige el control (por ejemplo
   `Control_Canciones_RadioTV_RetoMensual-v4.xlsx`).
2. El programa encuentra solo la hoja y las columnas (título, artista, género, estado, fechas).
   Si algo quedó mal, cámbialo en los desplegables y mira la vista previa.
3. **Importar**. Conserva el ID de cada canción del Excel y toma la meta mensual.

Se puede importar el mismo Excel varias veces: lo que ya está no se duplica.
Antes de cada importación se guarda una copia de seguridad del registro.

### Estados

`Pendiente` (por descargar) · `En Proceso` · `Descargada` (lista para montar) ·
`Montada` (ya subida al canal) · `Retirada` · `Descartada`.
Se pueden agregar más en **Listas y meta…**.

- Al descargar con el programa, cada canción queda sola como **Descargada**, con el pack,
  el archivo y el video de YouTube que se usó.
- Al pasarla a **Montada**, la fecha de montaje se pone sola (la de ese día).
- Cada cambio queda en el **historial** de la canción (doble clic para verlo).

### Pestaña Registro

- Filtros por texto, estado, género, pack y mes de registro.
- Selecciona varias filas (Ctrl/Shift + clic, Ctrl+A) y usa **Cambiar estado** o **Cambiar género**
  para cambiarlas todas a la vez. También con clic derecho.
- **Solo posibles repetidas**: muestra canciones que parecen la misma (ignora tildes, mayúsculas,
  el orden artista/título y adornos como «(Video Oficial)»).
- **Más ▾**: intercambiar artista ↔ título (cuando quedaron al revés), limpiar textos y eliminar.
- **Exportar a Excel…**: guarda lo que se ve en la tabla, con una hoja **Resumen** (conteos por
  estado, género y mes, artistas, packs y gráficos) y la hoja **Inventario** con las mismas
  columnas del control original, con listas desplegables de estado y género.

### Pestaña Estadísticas

Elige el período (todo, últimos 7 o 30 días, o un mes) y, si quieres, un género o un estado.
Muestra cuántas se registraron y montaron, el avance de la **meta del mes** (por fecha de
montaje), canciones agregadas por día o por mes, por género, artistas con más canciones
(las colaboraciones cuentan para el artista principal) y por estado o por pack.

### En la pestaña Descargar

La columna **En el registro** avisa si una canción de la lista ya está registrada.
Al pulsar Descargar, si hay canciones ya montadas o descargadas, el programa pregunta si se
bajan igual o se saltan.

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
`biblioteca.json` (lo ya descargado), **`registro.db`** (el registro de canciones), la carpeta
`copias_registro` (copias de seguridad automáticas, las 20 más recientes) y la carpeta `reportes`.

`registro.db` es una base de datos SQLite: un solo archivo, sin servidor. Para llevar el registro
a otro PC basta con copiar ese archivo. Ojo: no conviene abrirlo desde dos PCs al mismo tiempo
(por ejemplo en una carpeta compartida).

## Generar el .exe

Hace falta compilarlo en Windows (no se puede desde Linux/Mac). Dos caminos:

- **En un PC con Python 3.10+**: doble clic a `construir_exe.bat`. Queda en `dist\Urestv Descargas.exe`.
- **Con GitHub**: sube esta carpeta a un repositorio, ve a *Actions → Compilar para Windows → Run workflow*
  y descarga el `.exe` desde *Artifacts* (ver `.github/workflows/build-windows.yml`).

También se puede ejecutar sin compilar: `py urestv_descargas.py`. Solo necesita la librería
estándar de Python más **openpyxl** (para leer y escribir Excel): `py -m pip install openpyxl`.

Windows puede mostrar el aviso de "editor desconocido" (SmartScreen) la primera vez, porque el
`.exe` no está firmado digitalmente: *Más información → Ejecutar de todas formas*.

## Estructura

- `urestv_core.py` — lógica sin ventanas: lista, búsqueda, puntaje de candidatos, descarga, conversión, biblioteca.
- `urestv_registro.py` — el registro: base de datos, importar/exportar Excel, estadísticas.
- `urestv_registro_ui.py` — pestañas Registro y Estadísticas.
- `urestv_descargas.py` — la ventana principal (tkinter).
- `lista_ejemplo.txt` — la lista de DICIEMBRE 3 para probar.

El formato del canal está al inicio de `urestv_core.py` (`FFMPEG_VIDEO_ARGS`, `VIDEO_W`, `VIDEO_H`).

## Aviso

Bajar videos de YouTube puede ir contra sus condiciones de uso, y emitir música de terceros
en el canal (en el local o por internet) normalmente requiere las licencias de comunicación pública
correspondientes. Conviene confirmarlo con el cliente.
