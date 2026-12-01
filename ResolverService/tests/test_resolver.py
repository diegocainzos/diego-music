from __future__ import annotations

from datetime import timezone
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from app.config import Settings
from app.models import ArtistDetailResponse
from app.resolver import AudioResolutionError, YTDLPResolver
from fake_binaries import fake_ytdlp, process_exists


@pytest.fixture
def resolver() -> YTDLPResolver:
    return YTDLPResolver(
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="https://audio.example.test",
        )
    )


@pytest.mark.asyncio
async def test_every_ytdlp_call_ends_with_fixed_target_after_double_dash(tmp_path: Path) -> None:
    ytdlp = fake_ytdlp(tmp_path, payload=None, stdout="{}")
    resolver = resolver_using(ytdlp.path)

    with pytest.raises(AudioResolutionError):
        await resolver.resolve("M7lc1UVf-VE")  # "{}" no es una pista válida; solo interesan los argumentos
    await resolver.search("-coldplay", limit=1)
    await resolver.radio("M7lc1UVf-VE", limit=1)

    resolve_args, search_args, radio_args = ytdlp.calls
    assert resolve_args[-2:] == ["--", "https://www.youtube.com/watch?v=M7lc1UVf-VE"]
    assert search_args[-2:] == ["--", "ytsearch1:-coldplay"]
    assert radio_args[-2:] == ["--", "https://www.youtube.com/watch?v=M7lc1UVf-VE&list=RDM7lc1UVf-VE"]
    assert "--no-playlist" in resolve_args
    assert "--no-cache-dir" in resolve_args
    assert "bestaudio[ext=m4a][acodec^=mp4a]/bestaudio[ext=m4a]" in resolve_args
    # Regresión: ios/web/mweb/web_embedded quedaron SABR-only en 2026-11 y ya no dan URL.
    assert "youtube:player_client=android_vr,android_music,default" in resolve_args


@pytest.mark.asyncio
async def test_every_ytdlp_call_uses_player_clients_from_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    info = {
        "url": "https://rr1.googlevideo.com/videoplayback?expire=1893456000",
        "ext": "m4a",
        "acodec": "mp4a.40.2",
        "vcodec": "none",
    }
    ytdlp = fake_ytdlp(tmp_path, payload=None, stdout=json.dumps(info))
    monkeypatch.setenv("DIEGOMUSIC_API_TOKEN", "test-token-with-at-least-thirty-two-characters")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://audio.example.test")
    monkeypatch.setenv("YTDLP_BINARY", str(ytdlp.path))
    monkeypatch.setenv("YTDLP_PLAYER_CLIENTS", " tv , -web ")
    resolver = YTDLPResolver(Settings.from_environment())

    await resolver.resolve("M7lc1UVf-VE")
    await resolver.search("coldplay", limit=1)
    await resolver.radio("M7lc1UVf-VE", limit=1)

    assert len(ytdlp.calls) == 3
    for arguments in ytdlp.calls:
        index = arguments.index("--extractor-args")
        assert arguments[index + 1] == "youtube:player_client=tv,-web"


def test_parse_info_accepts_audio_only_m4a(resolver: YTDLPResolver) -> None:
    result = resolver._parse_info(
        {
            "url": "https://rr1.googlevideo.com/videoplayback?expire=1893456000",
            "ext": "m4a",
            "acodec": "mp4a.40.2",
            "vcodec": "none",
            "http_headers": {
                "User-Agent": "allowed",
                "X-Internal": "discarded",
            },
        }
    )

    assert result.content_type == "audio/mp4"
    assert result.headers == {"User-Agent": "allowed"}
    assert result.upstream_expires_at is not None
    assert result.upstream_expires_at.tzinfo == timezone.utc


@pytest.mark.parametrize(
    "changes",
    [
        {"url": "https://attacker.example/audio.m4a"},
        {"ext": "webm", "acodec": "opus"},
        {"vcodec": "avc1.640028"},
    ],
)
def test_parse_info_rejects_incompatible_or_untrusted_formats(
    resolver: YTDLPResolver,
    changes: dict[str, str],
) -> None:
    info = {
        "url": "https://rr1.googlevideo.com/videoplayback?expire=1893456000",
        "ext": "m4a",
        "acodec": "mp4a.40.2",
        "vcodec": "none",
    }
    info.update(changes)

    with pytest.raises(AudioResolutionError):
        resolver._parse_info(info)


SEARCH_OUTPUT = json.dumps(
    {
        "entries": [
            {"id": "M7lc1UVf-VE", "title": "Primera", "uploader": "Canal A"},
            {"id": "AAAAAAAAAAA", "title": "Segunda", "channel": "Canal B"},
            {"id": "BBBBBBBBBBB"},  # sin título: se descarta
            "no es un diccionario",
        ]
    }
)


def resolver_using(binary: Path) -> YTDLPResolver:
    return YTDLPResolver(
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="https://audio.example.test",
            ytdlp_binary=str(binary),
        )
    )


@pytest.mark.asyncio
async def test_search_returns_items_in_the_public_shape(tmp_path: Path) -> None:
    ytdlp = fake_ytdlp(tmp_path, payload=None, stdout=SEARCH_OUTPUT)
    resolver = resolver_using(ytdlp.path)

    items = await resolver.search("coldplay", limit=2)

    assert items == [
        {
            "id": "M7lc1UVf-VE",
            "kind": "video",
            "title": "Primera",
            "channelTitle": "Canal A",
            "thumbnailURL": "https://i.ytimg.com/vi/M7lc1UVf-VE/hqdefault.jpg",
        },
        {
            "id": "AAAAAAAAAAA",
            "kind": "video",
            "title": "Segunda",
            "channelTitle": "Canal B",
            "thumbnailURL": "https://i.ytimg.com/vi/AAAAAAAAAAA/hqdefault.jpg",
        },
    ]
    (arguments,) = ytdlp.calls
    assert arguments[-1] == "ytsearch2:coldplay"


@pytest.mark.asyncio
async def test_artist_detail_reuses_search_items_without_copies(tmp_path: Path) -> None:
    ytdlp = fake_ytdlp(tmp_path, payload=None, stdout=SEARCH_OUTPUT)
    resolver = resolver_using(ytdlp.path)

    detail = await resolver.get_artist_detail("Coldplay")
    response = ArtistDetailResponse(**detail)

    assert [call[-1] for call in ytdlp.calls] == ["ytsearch15:Coldplay tracks", "ytsearch8:Coldplay radio"]
    assert response.artist.id == "Coldplay"
    assert response.artist.title == "Coldplay"
    assert response.artist.thumbnail_url == "https://i.ytimg.com/vi/M7lc1UVf-VE/hqdefault.jpg"
    assert [item.id for item in response.top_tracks] == ["M7lc1UVf-VE", "AAAAAAAAAAA"]
    assert [item.id for item in response.related] == ["M7lc1UVf-VE", "AAAAAAAAAAA"]


RADIO_OUTPUT = json.dumps(
    {
        "entries": [
            {
                "id": "M7lc1UVf-VE",
                "title": "Pista semilla",
                "uploader": "Artista semilla",
                "duration": 200,
            },
            {
                "id": "short",
                "title": "Id corto",
                "channel": "Canal",
            },
            {
                "id": "toolongvideoid",
                "title": "Id largo",
                "channel": "Canal",
            },
            {
                "id": "invalid!char",
                "title": "Caracteres inválidos",
                "channel": "Canal",
            },
            {
                "id": "11111111111",
                "title": "Primera radio",
                "channel": "Canal 1",
                "duration": 180,
            },
            {
                "id": "11111111111",
                "title": "Primera radio dupe",
                "channel": "Canal 1",
            },
            {
                "id": "22222222222",
                "title": "Segunda radio",
                "uploader": "Subidor 2",
                "duration": 240.8,
            },
            {
                "id": "33333333333",
                "title": "Tercera radio",
            },
            "no es un diccionario",
        ]
    }
)


@pytest.mark.asyncio
async def test_radio_arguments_use_flat_playlist_and_seed_mix(tmp_path: Path) -> None:
    ytdlp = fake_ytdlp(tmp_path, payload=None, stdout=RADIO_OUTPUT)
    resolver = resolver_using(ytdlp.path)

    items = await resolver.radio("M7lc1UVf-VE", limit=30)

    assert len(items) == 3
    (arguments,) = ytdlp.calls
    assert arguments[-1] == "https://www.youtube.com/watch?v=M7lc1UVf-VE&list=RDM7lc1UVf-VE"
    assert "--flat-playlist" in arguments
    assert "--playlist-end" in arguments
    assert arguments[arguments.index("--playlist-end") + 1] == "30"
    assert "--dump-single-json" in arguments
    assert "--no-warnings" in arguments
    assert "--quiet" in arguments
    assert "--no-cache-dir" in arguments
    assert "--skip-download" in arguments


@pytest.mark.asyncio
async def test_radio_filters_seed_invalid_ids_and_deduplicates(tmp_path: Path) -> None:
    ytdlp = fake_ytdlp(tmp_path, payload=None, stdout=RADIO_OUTPUT)
    resolver = resolver_using(ytdlp.path)

    items = await resolver.radio("M7lc1UVf-VE", limit=30)

    assert items == [
        {
            "id": "11111111111",
            "title": "Primera radio",
            "channel": "Canal 1",
            "duration_seconds": 180,
        },
        {
            "id": "22222222222",
            "title": "Segunda radio",
            "channel": "Subidor 2",
            "duration_seconds": 240,
        },
        {
            "id": "33333333333",
            "title": "Tercera radio",
            "channel": "",
            "duration_seconds": None,
        },
    ]


@pytest.mark.asyncio
async def test_radio_caps_at_limit(tmp_path: Path) -> None:
    ytdlp = fake_ytdlp(tmp_path, payload=None, stdout=RADIO_OUTPUT)
    resolver = resolver_using(ytdlp.path)

    items = await resolver.radio("M7lc1UVf-VE", limit=2)

    assert len(items) == 2
    assert [item["id"] for item in items] == ["11111111111", "22222222222"]


@pytest.mark.asyncio
async def test_radio_returns_empty_list_on_nonzero_exit_or_bad_json(tmp_path: Path) -> None:
    failing_ytdlp = fake_ytdlp(tmp_path / "fail", payload=None, exit_code=1)
    bad_json_ytdlp = fake_ytdlp(tmp_path / "bad", payload=None, stdout="{malformed json")

    assert await resolver_using(failing_ytdlp.path).radio("M7lc1UVf-VE") == []
    assert await resolver_using(bad_json_ytdlp.path).radio("M7lc1UVf-VE") == []


@pytest.mark.asyncio
async def test_radio_timeout_raises_audio_resolution_error(tmp_path: Path) -> None:
    slow_ytdlp = fake_ytdlp(tmp_path, payload=None, sleep=0.5)
    resolver = YTDLPResolver(
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="https://audio.example.test",
            ytdlp_binary=str(slow_ytdlp.path),
            resolve_timeout_seconds=0.05,
        )
    )

    with pytest.raises(AudioResolutionError, match="No se pudo generar la radio."):
        await resolver.radio("M7lc1UVf-VE")


@pytest.mark.asyncio
async def test_search_timeout_kills_ytdlp(tmp_path: Path) -> None:
    slow_ytdlp = fake_ytdlp(tmp_path, payload=None, sleep=5)
    resolver = YTDLPResolver(
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="https://audio.example.test",
            ytdlp_binary=str(slow_ytdlp.path),
            resolve_timeout_seconds=0.5,
        )
    )

    with pytest.raises(AudioResolutionError, match="búsqueda alternativa"):
        await resolver.search("coldplay")
    assert slow_ytdlp.pid is not None
    assert not process_exists(slow_ytdlp.pid)  # antes la búsqueda dejaba el proceso vivo tras el timeout


@pytest.mark.asyncio
async def test_radio_oserror_raises_audio_resolution_error() -> None:
    resolver = YTDLPResolver(
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="https://audio.example.test",
            ytdlp_binary="/nonexistent/path/to/yt-dlp",
        )
    )

    with pytest.raises(AudioResolutionError, match="No se pudo generar la radio."):
        await resolver.radio("M7lc1UVf-VE")



@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stderr", "reason", "message"),
    [
        ("ERROR: [youtube] x: Sign in to confirm your age.", "age_restricted", "Esta pista tiene restricción de edad."),
        (
            "ERROR: [youtube] x: The uploader has not made this video available in your country",
            "geo_blocked",
            "Esta pista no está disponible en la región del servidor.",
        ),
        (
            "ERROR: [youtube] x: Sign in to confirm you\u2019re not a bot.",
            "bot_check",
            "YouTube ha bloqueado temporalmente el resolutor. Inténtalo más tarde.",
        ),
        (
            "ERROR: [youtube] x: Requested format is not available.",
            "format_unavailable",
            "Este contenido no ofrece una pista M4A/AAC compatible.",
        ),
        (
            "ERROR: [youtube] x: Private video. Sign in if you've been granted access",
            "unavailable",
            "Esta pista no está disponible (privada, eliminada o restringida).",
        ),
        ("OSError: [Errno 30] Read-only file system", "other", "No se pudo resolver una pista de audio compatible."),
    ],
)
async def test_resolve_failure_is_classified_without_raw_stderr(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, stderr: str, reason: str, message: str
) -> None:
    resolver = resolver_using(fake_ytdlp(tmp_path, payload=None, exit_code=1, stderr=stderr).path)

    with caplog.at_level("WARNING", logger="app.resolver"), pytest.raises(AudioResolutionError) as raised:
        await resolver.resolve("M7lc1UVf-VE")

    assert raised.value.public_message == message
    assert caplog.messages == [f"resolve failed video_id=M7lc1UVf-VE reason={reason}"]


@pytest.mark.asyncio
async def test_resolve_failure_never_leaks_upstream_urls(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    secret_url = "https://rr3---sn-abc.googlevideo.com/videoplayback?expire=1&sig=SECRETSIG"
    stderr = f"ERROR: unable to download {secret_url}\nHTTP Error 403: Forbidden"
    resolver = resolver_using(fake_ytdlp(tmp_path, payload=None, exit_code=1, stderr=stderr).path)

    with caplog.at_level("DEBUG"), pytest.raises(AudioResolutionError) as raised:
        await resolver.resolve("M7lc1UVf-VE")

    for leaked in ("googlevideo", "SECRETSIG", "videoplayback"):
        assert leaked not in raised.value.public_message
        assert leaked not in caplog.text


@pytest.mark.asyncio
async def test_resolve_with_read_only_cookies_passes_a_disposable_copy(tmp_path: Path) -> None:
    """Regresión 2026-12-01: yt-dlp reescribe --cookies al salir y con el montaje :ro acababa en código 1."""
    info = {"url": "https://rr1.googlevideo.com/videoplayback?expire=1893456000", "ext": "m4a", "acodec": "mp4a.40.2"}
    ytdlp = fake_ytdlp(tmp_path / "bin", payload=None, stdout=json.dumps(info))
    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n")
    resolver = YTDLPResolver(
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="https://audio.example.test",
            ytdlp_binary=str(ytdlp.path),
            cookies_file=cookies,
        )
    )

    await resolver.resolve("M7lc1UVf-VE")

    (arguments,) = ytdlp.calls
    copy = Path(arguments[arguments.index("--cookies") + 1])
    assert copy != cookies
    assert not copy.exists()
    assert cookies.read_text() == "# Netscape HTTP Cookie File\n"


@pytest.mark.network
@pytest.mark.asyncio
async def test_real_video_resolves_to_googlevideo_m4a() -> None:
    """Detecta cuándo YouTube rompe los player clients. Opt-in: `pytest -m network`."""
    resolver = YTDLPResolver(
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="https://audio.example.test",
            resolve_timeout_seconds=90,
        )
    )

    audio = await resolver.resolve("dQw4w9WgXcQ")

    assert audio.upstream_url is not None
    assert (urlsplit(audio.upstream_url).hostname or "").endswith(".googlevideo.com")
    assert audio.content_type == "audio/mp4"
    assert audio.download_info is not None
    info = json.loads(audio.download_info)
    assert info["ext"] == "m4a"
    assert info["format_id"].split("-")[0] in {"139", "140", "141"}
