from __future__ import annotations

import asyncio
import dataclasses
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
from typing import Any, Final, Literal, Mapping, Protocol
from urllib.parse import parse_qs, urlsplit

from .config import Settings, writable_cookies, ytdlp_source_args
from .models import VIDEO_ID_PATTERN


_ALLOWED_UPSTREAM_HEADERS = {
    "accept",
    "accept-encoding",
    "accept-language",
    "cookie",
    "origin",
    "referer",
    "user-agent",
}

VIDEO_ID: Final = re.compile(VIDEO_ID_PATTERN)
AUDIO_FORMAT: Final = "bestaudio[ext=m4a][acodec^=mp4a]/bestaudio[ext=m4a]"

_LOGGER: Final = logging.getLogger(__name__)

# stderr de yt-dlp -> categoría fija. El orden importa: la edad también dice "Sign in to confirm".
_FAILURE_PATTERNS: Final = (
    ("age_restricted", re.compile(r"confirm your age|age[- ]restricted|inappropriate for some users", re.I)),
    ("geo_blocked", re.compile(r"available in your country|geo[- ]?restrict", re.I)),
    ("bot_check", re.compile(r"not a bot", re.I)),
    ("format_unavailable", re.compile(r"requested format is not available", re.I)),
    ("unavailable", re.compile(r"video unavailable|private video|members[- ]only|live event|premieres in", re.I)),
)
_FAILURE_MESSAGES: Final = {
    "age_restricted": "Esta pista tiene restricción de edad.",
    "geo_blocked": "Esta pista no está disponible en la región del servidor.",
    "bot_check": "YouTube ha bloqueado temporalmente el resolutor. Inténtalo más tarde.",
    "format_unavailable": "Este contenido no ofrece una pista M4A/AAC compatible.",
    "unavailable": "Esta pista no está disponible (privada, eliminada o restringida).",
}

_DOWNLOAD_INFO_DROP: Final = frozenset({
    "formats",
    "requested_formats",
    "thumbnails",
    "automatic_captions",
    "subtitles",
    "heatmap",
    "description",
})


class AudioResolutionError(RuntimeError):
    def __init__(self, public_message: str = "No se pudo resolver una pista de audio compatible.") -> None:
        super().__init__(public_message)
        self.public_message = public_message


@dataclass(frozen=True, slots=True)
class ResolvedAudio:
    upstream_url: str | None
    headers: Mapping[str, str]
    content_type: str
    upstream_expires_at: datetime | None = None
    cached_path: Path | None = None
    cache_status: Literal["miss", "resolution", "disk"] = "miss"
    download_info: bytes | None = field(default=None, repr=False, compare=False)


class AudioResolving(Protocol):
    async def resolve(self, video_id: str) -> ResolvedAudio: ...


class YTDLPResolver:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def resolve(self, video_id: str) -> ResolvedAudio:
        try:
            returncode, stdout, stderr = await self._run(
                "--no-playlist", "--format", AUDIO_FORMAT, target=f"https://www.youtube.com/watch?v={video_id}"
            )
        except OSError as error:
            raise AudioResolutionError("El ejecutable del resolutor no está disponible.") from error
        except TimeoutError as error:
            raise AudioResolutionError("La resolución de la pista agotó el tiempo disponible.") from error

        if returncode != 0:
            reason = classify_failure(stderr)
            # Solo id + categoría: el stderr crudo puede llevar URLs de Googlevideo o cabeceras.
            _LOGGER.warning("resolve failed video_id=%s reason=%s", video_id, reason)
            if reason in _FAILURE_MESSAGES:
                raise AudioResolutionError(_FAILURE_MESSAGES[reason])
            raise AudioResolutionError()
        if len(stdout) > 5_000_000:
            raise AudioResolutionError("El resolutor devolvió una respuesta inesperada.")

        try:
            info = json.loads(stdout)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise AudioResolutionError("El resolutor devolvió una respuesta inválida.") from error

        audio = self._parse_info(info)
        slim = {k: v for k, v in info.items() if k not in _DOWNLOAD_INFO_DROP}
        return dataclasses.replace(audio, download_info=json.dumps(slim).encode())

    async def search(self, query: str, limit: int = 15) -> list[dict[str, str]]:
        entries = await self._flat_entries(
            target=f"ytsearch{limit}:{query}", failure="No se pudo realizar la búsqueda alternativa."
        )
        results: list[dict[str, str]] = []
        for entry in entries:
            video_id = entry.get("id")
            title = entry.get("title")
            if not video_id or not title:
                continue
            channel = entry.get("uploader") or entry.get("channel") or entry.get("uploader_id") or "Desconocido"
            results.append({
                "id": str(video_id),
                "kind": "video",
                "title": str(title),
                "channelTitle": str(channel),
                "thumbnailURL": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
            })
        return results

    async def radio(self, video_id: str, limit: int = 30) -> list[dict[str, str | int | None]]:
        entries = await self._flat_entries(
            "--playlist-end",
            str(limit),
            target=f"https://www.youtube.com/watch?v={video_id}&list=RD{video_id}",
            failure="No se pudo generar la radio.",
        )
        results: list[dict[str, str | int | None]] = []
        seen_ids: set[str] = set()
        for entry in entries:
            entry_id = entry.get("id")
            if (
                not isinstance(entry_id, str)
                or not VIDEO_ID.fullmatch(entry_id)
                or entry_id == video_id
                or entry_id in seen_ids
            ):
                continue
            seen_ids.add(entry_id)

            raw_duration = entry.get("duration") if entry.get("duration") is not None else entry.get("duration_seconds")
            duration_seconds: int | None = None
            if raw_duration is not None:
                try:
                    duration_seconds = int(raw_duration)
                except (ValueError, TypeError):
                    duration_seconds = None

            results.append({
                "id": entry_id,
                "title": str(entry.get("title") or ""),
                "channel": str(entry.get("channel") or entry.get("uploader") or ""),
                "duration_seconds": duration_seconds,
            })
            if len(results) >= limit:
                break

        return results

    async def get_artist_detail(self, artist_id: str) -> dict[str, Any]:
        top_tracks = await self.search(f"{artist_id} tracks", limit=15)
        related = await self.search(f"{artist_id} radio", limit=8)

        return {
            "artist": {
                "id": artist_id,
                "title": artist_id,
                "bio": "Perfil de artista del servicio VPS",
                "thumbnailURL": top_tracks[0]["thumbnailURL"] if top_tracks else None,
            },
            "topTracks": top_tracks,
            "related": related,
        }

    def _command(self, *options: str, target: str, cookies_file: Path | None) -> list[str]:
        return [
            self.settings.ytdlp_binary,
            "--dump-single-json",
            "--no-warnings",
            "--quiet",
            "--no-cache-dir",
            "--skip-download",
            *options,
            *ytdlp_source_args(self.settings.ytdlp_player_clients, cookies_file, target),
        ]

    async def _run(self, *options: str, target: str) -> tuple[int | None, bytes, bytes]:
        """Ejecuta yt-dlp sin shell; lo mata si expira o se cancela. OSError y TimeoutError se propagan."""
        with writable_cookies(self.settings.cookies_file) as cookies_file:
            process = await asyncio.create_subprocess_exec(
                *self._command(*options, target=target, cookies_file=cookies_file),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(), timeout=self.settings.resolve_timeout_seconds
                )
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
        return process.returncode, stdout, stderr

    async def _flat_entries(self, *options: str, target: str, failure: str) -> list[dict[str, Any]]:
        """Entradas de una lista plana (búsqueda o Mix); [] si yt-dlp falla o devuelve algo inesperado."""
        try:
            returncode, stdout, _ = await self._run("--flat-playlist", *options, target=target)
        except (OSError, TimeoutError) as error:
            raise AudioResolutionError(failure) from error
        if returncode != 0 or not stdout:
            return []
        try:
            info = json.loads(stdout)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return []
        entries = info.get("entries") if isinstance(info, dict) else None
        return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []

    def _parse_info(self, info: object) -> ResolvedAudio:
        if not isinstance(info, dict):
            raise AudioResolutionError("El resolutor devolvió una respuesta inválida.")

        upstream_url = info.get("url")
        extension = info.get("ext")
        audio_codec = info.get("acodec")
        video_codec = info.get("vcodec")
        if (
            not isinstance(upstream_url, str)
            or extension != "m4a"
            or not isinstance(audio_codec, str)
            or not audio_codec.startswith("mp4a")
            or video_codec not in (None, "none")
        ):
            raise AudioResolutionError("Este contenido no ofrece una pista M4A/AAC compatible.")

        parsed = urlsplit(upstream_url)
        hostname = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not (hostname == "googlevideo.com" or hostname.endswith(".googlevideo.com")):
            raise AudioResolutionError("El resolutor devolvió un origen multimedia no permitido.")

        raw_headers = info.get("http_headers")
        headers: dict[str, str] = {}
        if isinstance(raw_headers, dict):
            for name, value in raw_headers.items():
                if isinstance(name, str) and isinstance(value, str) and name.lower() in _ALLOWED_UPSTREAM_HEADERS:
                    headers[name] = value

        return ResolvedAudio(
            upstream_url=upstream_url,
            headers=headers,
            content_type="audio/mp4",
            upstream_expires_at=_expiration_from_url(upstream_url),
        )


def classify_failure(stderr: bytes) -> str:
    """Categoría fija de un fallo de yt-dlp; nunca devuelve texto del stderr."""
    text = stderr[-16_384:].decode("utf-8", "replace")
    return next((reason for reason, pattern in _FAILURE_PATTERNS if pattern.search(text)), "other")


def _expiration_from_url(url: str) -> datetime | None:
    values = parse_qs(urlsplit(url).query).get("expire")
    if not values:
        return None
    try:
        return datetime.fromtimestamp(int(values[0]), tz=timezone.utc)
    except (ValueError, OverflowError):
        return None
