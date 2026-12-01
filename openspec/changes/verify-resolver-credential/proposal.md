## Why

Si el token compilado en la app no coincide con el del VPS, todo `resolve` devuelve 401 y la app solo mostraba 00:00/pausado. Además, la misma credencial tenía dos nombres (`DIEGOMUSIC_API_TOKEN` en el servidor y `AUDIO_RESOLVER_API_TOKEN` en el cliente).

## What Changes

- Nuevo `GET /v1/audio/ping` autenticado (204 o 401) que no ejecuta `yt-dlp`.
- La app comprueba la configuración local y el token al arrancar y tras iniciar sesión (best-effort) y muestra un aviso accionable en Ajustes, en la pantalla de acceso y en el login.
- Los errores del reproductor se muestran siempre, con su categoría delante, en el mini-player, en el reproductor ampliado y en un toast.
- `DIEGOMUSIC_API_TOKEN` pasa a ser el único nombre. `generate-secrets.sh` acepta `AUDIO_RESOLVER_API_TOKEN` como alias con un aviso, hace obligatorias `YOUTUBE_DATA_KEY`, `AUDIO_RESOLVER_BASE_URL` y `DIEGOMUSIC_API_TOKEN` y rechaza valores de ejemplo.
- Fase de compilación «Verificar Secrets.xcconfig» (definida en `project.yml`): aborta si faltan valores o quedan placeholders. En CI solo avisa.

## Impact

- ResolverService: `app/main.py` y pruebas.
- Cliente Swift: `AudioResolverClient`, `AudioResolverConfiguration`, `AppEnvironment`, `AudioPlayerCoordinator`, `PlayerDock`, `SettingsView`, `AuthGateView` y `LoginView`.
- Configuración: `project.yml`, `Config/*`, `scripts/generate-secrets.sh`, `scripts/verify-no-secrets.py` y README. Hay que regenerar el proyecto con `./scripts/generate-project.sh`.
