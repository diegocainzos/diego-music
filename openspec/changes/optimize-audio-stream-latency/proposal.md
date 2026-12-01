# Proposal: Optimización de Latencia Inicial de Audio y Descarga Única

## Contexto y Problema
Al reproducir una canción por primera vez (no presente en la caché del VPS), el cliente experimentaba una latencia acumulada de entre 7 y 9 segundos antes de iniciar el sonido.

Este retardo se originaba por la ejecución redundante y secuencial de dos procesos pesados de `yt-dlp`:
1. `POST /v1/audio/resolve` ejecutaba `yt-dlp --dump-json` con Deno para extraer metadatos (~4.5s).
2. `GET /v1/audio/stream/{token}` esperaba la descarga y remuxeo de la pista en un segundo proceso de `yt-dlp` (~3.5s).

## Propuesta
1. **Resolución Inmediata en Backend (`Resolve Instantáneo`):**  
   Modificar `POST /v1/audio/resolve` para que, en caso de fallo de caché de disco, agende inmediatamente la descarga completa mediante `PersistentAudioCache.schedule(video_id)` y retorne una sesión de streaming de inmediato (<15ms) sin ejecutar un `dump-json` redundante.
2. **Priorización de Clientes Extractor:**  
   Configurar `youtube:player_client=android,web_embedded,web` para acelerar la velocidad de descarga inicial.
3. **Espera de Descarga Única en Streaming:**  
   En `proxy_audio` (`GET /v1/audio/stream/{token}`), el servidor espera la finalización de la descarga única activa y entrega el archivo remuxeado progresivo mediante `FileResponse`.
4. **Validación de Precarga en iOS (Prefetching):**  
   Asegurar que la cola de reproducción en iOS (`AudioPlayerCoordinator.schedulePrefetch`) dispare la resolución/descarga anticipada de la siguiente pista en segundo plano, logrando reproducción con latencia cero al avanzar de canción.

## Riesgos y Mitigación
- **Riesgo:** Peticiones concurrentes de resolución para el mismo `videoId`.
  - **Mitigación:** `PersistentAudioCache` deduplica descargas concurrentes internamente (`self._downloads`).
- **Riesgo:** Pistas inválidas o con restricciones que fallen en la descarga.
  - **Mitigación:** `proxy_audio` maneja el fallo de descarga devolviendo un HTTP 502 sanitizado tras el tiempo límite.
