# Capability: Audio Stream Latency Optimization

## ADDED Requirements

### Requirement: Resolución Inmediata en Backend
`POST /v1/audio/resolve` MUST responder con una sesión de streaming válida en menos de 50ms cuando la pista no esté previamente en disco, agendando la descarga asíncrona en `PersistentAudioCache`.

#### Scenario: Petición de resolución con cache miss
- GIVEN un `videoId` válido que no está presente en disco
- WHEN el cliente envía `POST /v1/audio/resolve`
- THEN el servidor agenda la descarga asíncrona y retorna `200 OK` con la URL de stream de la sesión sin esperar a la finalización de `yt-dlp`.

### Requirement: Entrega de Audio tras Descarga Única
`GET /v1/audio/stream/{token}` MUST aguardar la descarga activa iniciada por `schedule` y servir el archivo local remuxeado mediante `FileResponse`.

#### Scenario: Streaming de pista en proceso de descarga
- GIVEN un token de sesión cuya pista se encuentra descargándose
- WHEN el cliente conecta a `GET /v1/audio/stream/{token}`
- THEN el servidor espera a que la descarga finalice y entrega la respuesta de archivo con soporte de rangos.
