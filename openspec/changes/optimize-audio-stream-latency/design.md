# Design: Optimización de Latencia Inicial de Audio

## Flujo de Datos Optimizado

### 1. Primera Reproducción (Cache Miss)
```text
iOS Client                      VPS Resolver
    |                                |
    |--- POST /v1/audio/resolve ---->|
    |                                |-- persistent_cache.schedule(video_id) [yt-dlp en background]
    |<-- 200 OK (streamURL, token) --|  [Latencia: < 15ms]
    |                                |
    |--- GET /v1/audio/stream/tok -->|
    |                                |-- await persistent_cache.wait_for_download(video_id)
    |                                |-- yt-dlp completa descarga y remux (~2.5s)
    |<-- 200/206 FileResponse -------|
```

### 2. Siguiente Pista en Cola (Prefetching)
```text
iOS Client (reproduciendo pista N)           VPS Resolver
    |                                             |
    |--- (Background) POST /resolve (N+1) ------->|
    |                                             |-- persistent_cache.schedule(video_id_N+1)
    |<-- 200 OK ----------------------------------|
    |                                             |-- Descarga N+1 completa mientras suena N
    |                                             |
[Usuario pasa a pista N+1]                        |
    |--- POST /v1/audio/resolve (N+1) ----------->|
    |<-- 200 OK (cacheStatus: disk) --------------| [0ms]
    |--- GET /v1/audio/stream ------------------->|
    |<-- 206 FileResponse ------------------------| [0ms instantáneo]
```

## Cambios de Componentes
- `ResolverService/app/main.py`:
  - `resolve_audio`: Si no está en disco, agenda la descarga y crea la sesión sin llamar a `service_resolver.resolve`.
  - `proxy_audio`: Aguarda la descarga activa si está en progreso antes de servir `FileResponse`.
- `ResolverService/app/audio_cache.py`:
  - Asegurar soporte de descarga directa con argumentos optimizados y fallback seguro.
