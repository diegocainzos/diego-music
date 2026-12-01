from __future__ import annotations

import asyncio
from dataclasses import replace
from contextlib import asynccontextmanager
import hmac
from typing import Any, AsyncIterator

import httpx
from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.background import BackgroundTask

from .audio_cache import PersistentAudioCache
from .config import Settings
from .models import (
    ArtistDetailResponse,
    HealthResponse,
    RadioResponse,
    ResolveRequest,
    ResolveResponse,
    SearchResponse,
    VIDEO_ID_PATTERN,
)
from .resolution_cache import CachingAudioResolver
from .resolver import AudioResolutionError, AudioResolving, YTDLPResolver
from .sessions import SessionExpiredError, SessionNotFoundError, SessionStore
from .ttl_cache import TTLCache

from backend_app.auth import decode_user_id
import backend_app.config as backend_config
import backend_app.database as backend_database
import backend_app.seed as backend_seed
from backend_app.playlist_maintenance import merge_duplicate_playlists
import backend_app.routers.auth as backend_auth
import backend_app.routers.users as backend_users
import backend_app.routers.playlists as backend_playlists

_FORWARDED_REQUEST_HEADERS = {"range", "if-range"}
_FORWARDED_RESPONSE_HEADERS = {
    "accept-ranges",
    "cache-control",
    "content-encoding",
    "content-length",
    "content-range",
    "content-type",
    "etag",
    "last-modified",
}


def _forwarded_response_headers(upstream: httpx.Response, content_type: str) -> dict[str, str]:
    headers = {
        name: value
        for name, value in upstream.headers.items()
        if name.lower() in _FORWARDED_RESPONSE_HEADERS
    }
    headers.setdefault("content-type", content_type)
    return headers


def create_app(
    settings: Settings | None = None,
    resolver: AudioResolving | None = None,
    store: SessionStore | None = None,
    upstream_client: httpx.AsyncClient | None = None,
    audio_cache: PersistentAudioCache | None = None,
) -> FastAPI:
    service_settings = settings or Settings.from_environment()
    base_resolver = resolver or YTDLPResolver(service_settings)
    service_resolver = CachingAudioResolver(
        resolver=base_resolver,
        max_entries=service_settings.resolution_cache_max_entries,
        ttl_seconds=service_settings.resolution_cache_ttl_seconds,
        safety_margin_seconds=service_settings.resolution_cache_safety_margin_seconds,
    )
    session_store = store or SessionStore(service_settings.session_ttl_seconds)
    persistent_cache = audio_cache or PersistentAudioCache(
        directory=service_settings.audio_cache_directory,
        max_bytes=service_settings.audio_cache_max_bytes,
        max_file_bytes=service_settings.audio_cache_max_file_bytes,
        ffmpeg_binary=service_settings.ffmpeg_binary,
        ytdlp_binary=service_settings.ytdlp_binary,
        cookies_file=service_settings.cookies_file,
        player_clients=service_settings.ytdlp_player_clients,
    )
    artist_cache: TTLCache[dict[str, Any]] = TTLCache(
        service_settings.artist_cache_max_entries, service_settings.artist_cache_ttl_seconds
    )
    radio_cache: TTLCache[list[dict[str, Any]]] = TTLCache(max_entries=500, ttl_seconds=21_600)
    owns_upstream_client = upstream_client is None

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.upstream_client = upstream_client or httpx.AsyncClient(
            timeout=httpx.Timeout(service_settings.upstream_timeout_seconds),
            follow_redirects=True,
        )
        await persistent_cache.initialize()

        # Inicializar la base de datos SQLite del backend; el usuario demo es opcional
        backend_database.Base.metadata.create_all(bind=backend_database.engine)
        db = backend_database.SessionLocal()
        try:
            merge_duplicate_playlists(db)
            if service_settings.seed_demo_data:
                backend_seed.seed_database(db)
        finally:
            db.close()

        yield
        await persistent_cache.close()
        if owns_upstream_client:
            await application.state.upstream_client.aclose()

    app = FastAPI(
        title="DiegoMusic Private Audio Resolver & Backend API",
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    bearer = HTTPBearer(auto_error=False)

    async def require_api_token(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    ) -> None:
        # HTTPBearer ya devuelve None si falta la cabecera o el esquema no es Bearer.
        token = credentials.credentials if credentials is not None else ""
        # Se comparan bytes: compare_digest lanza TypeError con str no ASCII.
        if hmac.compare_digest(token.encode(), service_settings.api_token.encode()):
            return
        if decode_user_id(token) is not None:
            return
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Credencial no válida.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse()

    # Comprobación barata de la credencial: 204 si el token es válido, 401 si no. No toca yt-dlp.
    @app.get(
        "/v1/audio/ping",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=[Depends(require_api_token)],
    )
    async def ping() -> Response:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.post(
        "/v1/audio/resolve",
        response_model=ResolveResponse,
        dependencies=[Depends(require_api_token)],
    )
    async def resolve_audio(payload: ResolveRequest) -> ResolveResponse:
        try:
            audio = await persistent_cache.get(payload.video_id)
            if audio is None:
                audio = await service_resolver.resolve(payload.video_id)
                persistent_cache.schedule(payload.video_id, audio.download_info)
            # La sesión no necesita el JSON de descarga (contiene la URL upstream y ocupa RAM).
            session = session_store.create(payload.video_id, replace(audio, download_info=None))
        except AudioResolutionError as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=error.public_message) from error
        except SessionExpiredError as error:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="El origen devolvió una sesión expirada.") from error

        return ResolveResponse(
            streamURL=f"{service_settings.public_base_url}/v1/audio/stream/{session.token}",
            expiresAt=session.expires_at,
            contentType=session.audio.content_type,
            cacheStatus=session.audio.cache_status,
        )

    @app.get(
        "/v1/search",
        response_model=SearchResponse,
        dependencies=[Depends(require_api_token)],
    )
    async def search_fallback(q: str) -> SearchResponse:
        query = q.strip()
        if not query:
            return SearchResponse(items=[])
        try:
            return SearchResponse(items=await base_resolver.search(query))
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Error al realizar búsqueda alternativa en VPS.",
            ) from error

    @app.get(
        "/v1/artist/{artist_id}",
        response_model=ArtistDetailResponse,
        dependencies=[Depends(require_api_token)],
    )
    async def get_artist_detail(artist_id: str) -> ArtistDetailResponse:
        key = artist_id.strip()
        if not key:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="ID de artista no válido.")

        try:
            detail = await artist_cache.get_or_load(key.lower(), lambda: base_resolver.get_artist_detail(key))
            return ArtistDetailResponse(**detail)
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Error al resolver información del artista en el VPS.",
            ) from error

    @app.get(
        "/v1/radio/{video_id}",
        response_model=RadioResponse,
        dependencies=[Depends(require_api_token)],
    )
    async def get_radio(
        video_id: str = Path(pattern=VIDEO_ID_PATTERN),
    ) -> RadioResponse:
        try:
            return RadioResponse(items=await radio_cache.get_or_load(video_id, lambda: base_resolver.radio(video_id)))
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Radio no disponible.",
            ) from error

    async def proxy_audio(request: Request, token: str, head_only: bool) -> Response:
        try:
            session = session_store.get(token)
        except SessionExpiredError as error:
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="La sesión de audio expiró.") from error
        except SessionNotFoundError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="La sesión de audio no existe.") from error

        audio = await persistent_cache.get(session.video_id)
        if audio is None:
            persistent_cache.schedule(session.video_id)
            try:
                await asyncio.wait_for(persistent_cache.wait_for_download(session.video_id), timeout=30.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            audio = await persistent_cache.get(session.video_id) or session.audio

        if audio.cached_path is not None:
            if not audio.cached_path.is_file():
                raise HTTPException(status_code=status.HTTP_410_GONE, detail="El archivo cacheado ya no está disponible.")
            return FileResponse(
                audio.cached_path,
                media_type=audio.content_type,
            )

        if audio.upstream_url is None:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="La fuente de audio no es válida.")

        headers = dict(audio.headers)
        for name in _FORWARDED_REQUEST_HEADERS:
            if value := request.headers.get(name):
                headers[name] = value

        if head_only:
            # HEAD se responde con una sonda GET de 1 byte (clave en minúsculas: sustituye el Range del cliente).
            headers["range"] = "bytes=0-0"

        client: httpx.AsyncClient = request.app.state.upstream_client
        try:
            upstream = await client.send(client.build_request("GET", audio.upstream_url, headers=headers), stream=True)
        except httpx.RequestError as error:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="El origen de audio no respondió.") from error

        if upstream.status_code not in ((200, 206) if head_only else (200, 206, 416)):
            await upstream.aclose()
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="El origen rechazó la reproducción.")

        response_headers = _forwarded_response_headers(upstream, audio.content_type)
        if head_only:
            await upstream.aclose()
            response_headers.setdefault("accept-ranges", "bytes")
            return Response(status_code=status.HTTP_200_OK, headers=response_headers)

        return StreamingResponse(
            upstream.aiter_raw(),
            status_code=upstream.status_code,
            headers=response_headers,
            background=BackgroundTask(upstream.aclose),
        )

    @app.get("/v1/audio/stream/{token}")
    async def stream_audio(request: Request, token: str) -> Response:
        return await proxy_audio(request, token, head_only=False)

    @app.head("/v1/audio/stream/{token}")
    async def inspect_audio(request: Request, token: str) -> Response:
        return await proxy_audio(request, token, head_only=True)

    # Routers del backend de usuarios: autenticación, favoritos/historial y playlists
    app.include_router(backend_auth.router, prefix=backend_config.settings.API_V1_STR)
    app.include_router(backend_users.router, prefix=backend_config.settings.API_V1_STR)
    app.include_router(backend_playlists.router, prefix=backend_config.settings.API_V1_STR)

    return app
