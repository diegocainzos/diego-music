# DiegoMusic

Ecosistema privado de música para **iOS, iPadOS, macOS, Android y Web**. Utiliza YouTube Data API v3 para explorar el catálogo musical y un backend propio FastAPI para resolver y entregar audio de alta fidelidad mediante sesiones opacas.

DiegoMusic no es una aplicación oficial ni está afiliada con YouTube o Google. Su uso respeta las condiciones del servicio y los derechos aplicables al contenido.

---

## Características principales

- **Ecosistema Multiplataforma Unificado**:
  - **iOS / iPadOS 17+ y macOS 14.8.5+**: App nativa Swift / SwiftUI con `AVPlayer`, Core Data, Now Playing y soporte completo para pantalla de bloqueo y Centro de control.
  - **Android**: App nativa en Kotlin con Jetpack Compose y Media3 (`android/`), port 1:1 de la app Swift con la interfaz Donda.
  - **Web**: Cliente web responsive Donda en React 19, TypeScript y Vite (`web/`), integrado en Docker Compose detrás de Traefik, con botón «DESCARGAR APK».
- **Letras sincronizadas en vivo (Live Lyrics)**:
  - Integración con la API pública de LRCLIB (`lrclib.net`), resaltado de línea activa en tiempo real, autoscroll, tap-to-seek y fondo glassmorphism con carátula difuminada.
  - **Normalización profunda de metadatos de YouTube**: Limpieza de sufijos de canales (`- Topic`, `VEVO` con división CamelCase `LadyGagaVEVO` → `Lady Gaga`, `Official`, `Music`), separación de colaboraciones y eliminación de etiquetas audiovisuales (`(Official Video)`, `(Video Oficial)`, `(Audio)`, `(Remastered ...)`, `[4K]`, `(feat. ...)`).
  - **Cascada tolerante de consulta (5 niveles)**: Búsqueda exacta por duración (`durationSeconds`), búsqueda limpia sin duración, búsqueda estructurada por campos, búsqueda de texto libre y fallback por título.
  - **Scoring y filtrado de candidatos**: Priorización de letras sincronizadas y validación por proximidad de duración (±3s a ±8s) para descartar pistas erróneas.
  - **Layout adaptativo**: Soporte para versos multilínea con anchura fijada a la ventana (`viewportWidth`) para evitar recortes horizontales en modo vertical.
  - **Botón minimalista de letras**: Acceso rápido en el reproductor minimizado (dock) y en la barra de herramientas y panel de acciones del reproductor expandido.
- **Autenticación y Sincronización en la Nube**:
  - Puerta de autenticación obligatoria (`AuthGate`) con registro seguro, hashing PBKDF2/bcrypt y tokens JWT.
  - Sincronización bidireccional en el backend de favoritos, playlists e historial de reproducción con SQLite WAL.
- **Búsqueda optimizada y gestión de cuota**:
  - Búsqueda bajo demanda, pool de claves con rotación automática (`KeyPool`) ante errores 403 (cuota) / 429, y deduplicación con caché local (`SearchCache`).
  - Endpoints alternativos en el VPS (`/v1/search`, `/v1/artist/{artist_id}` y `/v1/radio/{video_id}`, este último para la radio Mix) impulsados por `yt-dlp` y caché LRU de artistas (`TTLCache`) cuando se agota la cuota oficial.
- **Reproductor Atmosférico y Temas Personalizados**:
  - **Interfaz Donda**: monocromo absoluto en negro o blanco, tipografía monoespaciada y condensada en mayúsculas, tres pestañas y mini‑player flotante. Incluye podcasts de YouTube (seguir programas, reanudar episodios, velocidad, saltos de −15/+30 s y descarga) y una radio bajo demanda basada en el Mix de YouTube.
  - **Halo Circular de Progreso (`CircularHaloScrubber`)**: Carátula central recortada en disco circular perfecto encuadrada dentro de un anillo de progreso reactivo con resplandor ambiental y soporte para gestos táctiles angulares de búsqueda de tiempo.
  - **Cabecera Minimalista**: Repliegue rápido con botón circular, sin títulos redundantes, con acceso directo a Letras (`quote.bubble`) y menú contextual de 3 puntos (`ellipsis`).
  - **Consola de 5 Controles**: Botón central elevado en disco blanco de alto contraste para Play/Pause, junto a anterior/siguiente y modos aleatorio/repetir.
  - **Cola de Reproducción Flotante**: Lista de pistas que levita sobre el fondo ambiental sin contenedores pesados, con carátulas redondeadas, metadatos y duración a la derecha.
  - Un único `AVPlayer` con play, pausa, seek, cola de reproducción y precarga silenciosa.
  - Caché de audio M4A persistente en el VPS (volumen Docker con límite global y expulsión LRU).
  - HTTPS automático mediante Traefik (proxy central del VPS).

---

## Plataformas y requisitos

| Componente | Requisito / Stack |
| --- | --- |
| **iPhone / iPad** | iOS/iPadOS 17 o posterior (Swift / SwiftUI) |
| **Mac** | macOS 14.8.5 o posterior (Swift / SwiftUI) |
| **Android** | Android 8.0+ (API 26+) — Kotlin, Jetpack Compose, Media3 |
| **Web** | Navegadores modernos (React 19, TypeScript, Vite) |
| **Backend & Resolver** | Python 3.12, FastAPI, SQLite WAL, `yt-dlp`, Docker Compose |
| **VPS / Infraestructura** | Traefik con TLS automático (Let's Encrypt), puertos 80/443 |
| **Catálogo** | Clave(s) de YouTube Data API v3 (admite lista separada por comas) |

El bundle ID de Apple es `com.diegocainzos.DiegoMusic`.

---

## Arquitectura del sistema

```text
                           CATÁLOGO Y AUTENTICACIÓN
DiegoMusic (iOS/Android/Web) ──> YouTube Data API v3 (KeyPool) ──> Búsqueda y catálogo
   │                               │
   │                               └── Fallback a VPS (/v1/search, /v1/artist) + radio (/v1/radio)
   │
   └── Backend FastAPI (/api/v1/auth, /api/v1/users/me, /api/v1/playlists) ──> SQLite WAL

                             SISTEMA DE LETRAS
DiegoMusic (iOS/Android/Web) ──> Normalización y limpieza de metadatos
   │
   └── Cascada tolerante 5 niveles ──> LRCLIB (lrclib.net) ──> Live Synced Lyrics

                               REPRODUCCIÓN
videoId ──> ResolverService (FastAPI) ──> yt-dlp ──> URL temporal upstream
   │               │
   │               ├── Sesión opaca firmada con expiración
   │               ├── Proxy HTTP HEAD/Range (206 Partial Content)
   │               └── Descarga y caché M4A persistente en disco
   │
   └──────── URL opaca temporal ────────> AVPlayer / ExoPlayer / Web Audio
```

La aplicación nunca recibe la URL upstream de Googlevideo ni sus cabeceras. El resolutor conserva esa información en memoria y solo entrega una URL opaca de vida limitada.

### Estructura de directorios

```text
DiegoMusic/                App nativa para iOS y macOS (Swift / SwiftUI)
  ├── App/                 Arranque, ciclo de vida y navegación
  ├── Core/                Modelos, networking, base de datos y preferencias
  ├── YouTube/             YouTube Data API, KeyPool, SearchCache y DTOs
  ├── Lyrics/              Cliente LRCLIB, extractor de metadatos, parser LRC y LyricsView
  ├── Features/Player/     PlayerDock, reproductor ampliado y gestión de cola
  └── Design/              Sistema de diseño Donda

ResolverService/           Servicio resolutor de audio (FastAPI + yt-dlp)
  ├── app/                 Resolución de audio, streaming, caché M4A y sesiones
  └── tests/               Pruebas del resolutor y del backend de usuarios (auth, playlists, favoritos, historial)

app/                       Backend API de usuarios (FastAPI + SQLite); la imagen lo copia como backend_app
  └── routers/             Endpoints de autenticación, favoritos, historial y playlists

android/                   App nativa para Android (Kotlin, Jetpack Compose, Media3, Room)
web/                       Cliente web Donda (React 19, TypeScript, Vite) + descarga del APK
openspec/                  Especificaciones formales, diseño y tareas (OpenSpec)
```

---

## Caché multicapa

1. **Búsquedas locales (`SearchCache`)**: Actor en memoria con TTL de 24 horas y normalización de textos para deduplicar búsquedas idénticas sin consumir cuota de YouTube.
2. **Descriptores en el cliente**: Reutilización de sesiones activas, margen de seguridad y deduplicación de peticiones simultáneas.
3. **Resoluciones en el VPS**: Caché LRU `videoId → ResolvedAudio` (500 entradas, TTL máximo de 3 horas).
4. **Artistas en el VPS (`TTLCache`)**: Caché LRU en FastAPI (`ARTIST_CACHE_MAX_ENTRIES=1000`, `TTL=86400s`) para perfiles y discografía.
5. **Audio M4A persistente**: Descarga en segundo plano con `yt-dlp`, validación de tamaño, escritura atómica y expulsión LRU en el volumen `audio_cache` (hasta 5 GiB, máx. 256 MiB por pista).
6. **Precarga de cola**: Precarga silenciosa del siguiente tema y reintento automático transparente ante expiración.

---

## Configuración y Puesta en marcha

### 1. Variables de entorno locales

Crea `./.env` en la raíz del proyecto:

```dotenv
YOUTUBE_DATA_KEY=CLAVE_1,CLAVE_2
AUDIO_RESOLVER_BASE_URL=https://music.diegocainzos.cv
DIEGOMUSIC_API_TOKEN=EL_MISMO_VALOR_QUE_EN_ResolverService/.env
```

Genera el proyecto Xcode sin exponer secretos:

```bash
./scripts/generate-project.sh
```

`generate-secrets.sh` (lo llama `generate-project.sh`) crea `Config/Secrets.xcconfig` y falla con un mensaje claro si falta una variable obligatoria, si conserva un valor de ejemplo o si tiene un formato inválido. Además, el target `DiegoMusic` tiene la fase «Verificar Secrets.xcconfig», que aborta la compilación si `Config/Secrets.xcconfig` falta o trae placeholders (en CI, con `CI=true`, solo avisa).

| Variable | Dónde vive | ¿Obligatoria? | Formato | Si falta o no coincide |
| --- | --- | --- | --- | --- |
| `YOUTUBE_DATA_KEY` | Cliente: `./.env` → `Config/Secrets.xcconfig` (iOS/macOS y APK) | Sí | Una o varias claves de YouTube Data API v3 separadas por comas | `generate-secrets.sh` y la compilación fallan. Si la clave no es válida o se agota la cuota, la búsqueda y el catálogo devuelven error. |
| `AUDIO_RESOLVER_BASE_URL` | Cliente: `./.env` → `Config/Secrets.xcconfig` (iOS/macOS y APK) | Sí | URL `https://` sin query ni fragmento | `generate-secrets.sh` y la compilación fallan. Si la app se compila sin ella, Ajustes y la pantalla de acceso avisan de «Resolutor pendiente de configuración» y no se puede iniciar sesión ni reproducir. |
| `DIEGOMUSIC_API_TOKEN` | Cliente (`./.env` → `Config/Secrets.xcconfig`, solo iOS/macOS) **y** servidor (`ResolverService/.env`) | Sí, en los dos | 32 caracteres o más de `[A-Za-z0-9._~-]` (`openssl rand -hex 32`) | Si falta: igual que la URL. Si no coincide con el servidor, al arrancar y al iniciar sesión la app llama a `GET /v1/audio/ping` (401) y Ajustes muestra «El token de esta app no coincide con el servidor…». Al reproducir aparece «CREDENCIAL RECHAZADA: …». En el servidor, si falta o tiene menos de 32 caracteres, el servicio no arranca. |
| `RESOLVER_DOMAIN` | Servidor: `ResolverService/.env` | Sí | Dominio público servido por Traefik | Traefik no enruta y la app avisa de «VPS sin respuesta». |
| `SECRET_KEY` | Servidor: `ResolverService/.env` | Sí | 32 caracteres o más | El servicio no arranca. Si cambia, se cierran todas las sesiones de usuario. |
| `SEED_DEMO_DATA` | Servidor | No (`false`) | `true`, `1` o `yes` | Sin ella no se crea el usuario demo. |
| `YTDLP_PLAYER_CLIENTS`, `YTDLP_COOKIES_FILE` | Servidor | No | Ver `ResolverService/README.md` | Valores por defecto de `yt-dlp`. Las pistas que exigen identidad fallan con «RECHAZADA POR EL VPS: …». |
| Resto de `ResolverService/.env.example` (TTL, timeouts, cachés) | Servidor | No | Enteros o segundos | Se usan los valores por defecto. |

Migración: `DIEGOMUSIC_API_TOKEN` es ahora el único nombre del token. Si tu `.env` aún usa `AUDIO_RESOLVER_API_TOKEN`, `generate-secrets.sh` lo acepta como alias con un aviso: renómbralo y vuelve a ejecutar `./scripts/generate-project.sh`.

### 2. Despliegue en VPS (Docker Compose)

En el servidor, desde la raíz del repositorio (el `compose.yml` raíz define el resolver y el servicio web detrás de Traefik):

```bash
cp ResolverService/.env.example ResolverService/.env
# Configura RESOLVER_DOMAIN, DIEGOMUSIC_API_TOKEN y SECRET_KEY en ResolverService/.env
# SECRET_KEY es obligatoria (mínimo 32 caracteres, p. ej. openssl rand -hex 32); sin ella el servicio no arranca
```

Despliegue unificado con Traefik:

```bash
docker compose --file compose.yml config --quiet
docker compose --file compose.yml up -d --build
```

`config --quiet` no imprime nada: `docker compose config` expandiría los secretos de `ResolverService/.env`. El usuario demo solo se crea con `SEED_DEMO_DATA=true` (por defecto desactivado).

Comprobación del estado:

```bash
curl --fail https://music.diegocainzos.cv/health
```

---

## Descargas y Ejecución

- **iOS / macOS**: Abrir `DiegoMusic.xcodeproj` en Xcode 15+, configurar Team de firma y ejecutar con `⌘R`.
- **Android** (`android/`):
  - Requiere JDK 17 y Android SDK 35. `./scripts/publish-apk.sh` compila el APK y lo deja en `web/downloads/diegomusic.apk`.
  - El APK lee `YOUTUBE_DATA_KEY` y `AUDIO_RESOLVER_BASE_URL` del `.env` raíz al compilar. **No** lleva el token del resolutor: usa el JWT del usuario. Como se publica en la web, restringe la clave de YouTube en Google Cloud al paquete `com.diegocainzos.diegomusic` y al SHA‑1 que imprime el script.
  - Descarga: botón «DESCARGAR APK» de la web, o [https://music.diegocainzos.cv/downloads/diegomusic.apk](https://music.diegocainzos.cv/downloads/diegomusic.apk) (el enlace antiguo `/diegomusic.apk` redirige).
- **Web** (`web/`): `npm install && npm run dev` (proxy de `/api` y `/v1` al VPS). En producción la construye `compose.yml` y Traefik la sirve en el dominio del resolutor. Usa solo el JWT del usuario: no lleva claves.

---

## Validación y Pruebas

Comprobación de seguridad (sin filtrado de secretos):

```bash
./scripts/verify-no-secrets.py
```

Pruebas del resolutor y backend (incluye autenticación, playlists, favoritos e historial):

```bash
./scripts/validate-resolver.sh
docker compose --file compose.yml config --quiet
```

Pruebas de la app Swift:

```bash
DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer \
xcodebuild -project DiegoMusic.xcodeproj -scheme DiegoMusic \
  -destination 'platform=macOS,arch=arm64' \
  CODE_SIGNING_ALLOWED=NO test
```

Pruebas de Android:

```bash
cd android && ./gradlew :app:testDebugUnitTest :app:assembleDebug
```

Pruebas de la web:

```bash
cd web && npm test && npm run build
```

---

## Seguridad

- **Nunca versionar ni mostrar en logs valores de `.env`, `Secrets.xcconfig`, `SECRET_KEY` ni tokens.**
- `SECRET_KEY` (firma de los JWT de usuario) es obligatoria, sin valor por defecto, y debe tener al menos 32 caracteres.
- No registrar URLs completas de YouTube Data API (contienen la clave en el query string).
- No registrar Bearer tokens, tokens opacos de stream, cookies ni URLs de Googlevideo.
- Mantener Traefik como único punto de entrada público seguro con HTTPS.

Consulta [`AGENTS.md`](AGENTS.md) antes de realizar modificaciones automatizadas.
