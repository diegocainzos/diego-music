from __future__ import annotations

import pytest

from app.config import ConfigurationError, Settings


def test_settings_require_long_token() -> None:
    with pytest.raises(ConfigurationError, match="32"):
        Settings(api_token="short", public_base_url="https://audio.example.test")


def test_settings_require_https_public_url() -> None:
    with pytest.raises(ConfigurationError, match="HTTPS"):
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="http://audio.example.test",
        )


def test_settings_reject_invalid_cache_limits() -> None:
    with pytest.raises(ConfigurationError, match="RESOLUTION_CACHE_MAX_ENTRIES"):
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="https://audio.example.test",
            resolution_cache_max_entries=-1,
        )

    with pytest.raises(ConfigurationError, match="AUDIO_CACHE_DIR"):
        Settings(
            api_token="test-token-with-at-least-thirty-two-characters",
            public_base_url="https://audio.example.test",
            audio_cache_directory=None,
            audio_cache_max_bytes=100,
        )


def test_environment_enables_persistent_cache(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("DIEGOMUSIC_API_TOKEN", "test-token-with-at-least-thirty-two-characters")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://audio.example.test")
    monkeypatch.setenv("AUDIO_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("AUDIO_CACHE_MAX_BYTES", "12345")
    monkeypatch.setenv("RESOLUTION_CACHE_MAX_ENTRIES", "42")

    value = Settings.from_environment()

    assert value.audio_cache_directory == tmp_path
    assert value.audio_cache_max_bytes == 12345
    assert value.resolution_cache_max_entries == 42


def test_settings_normalize_trailing_slash() -> None:
    value = Settings(
        api_token="test-token-with-at-least-thirty-two-characters",
        public_base_url="https://audio.example.test/",
    )

    assert value.public_base_url == "https://audio.example.test"


@pytest.mark.parametrize(
    ("value", "enabled"),
    [("true", True), ("TRUE", True), ("1", True), ("yes", True), (" Yes ", True),
     ("false", False), ("0", False), ("no", False), ("on", False), ("", False)],
)
def test_environment_seed_demo_data_is_strictly_opt_in(
    monkeypatch: pytest.MonkeyPatch, value: str, enabled: bool
) -> None:
    monkeypatch.setenv("DIEGOMUSIC_API_TOKEN", "test-token-with-at-least-thirty-two-characters")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://audio.example.test")
    monkeypatch.setenv("SEED_DEMO_DATA", value)

    assert Settings.from_environment().seed_demo_data is enabled


def test_seed_demo_data_defaults_to_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DIEGOMUSIC_API_TOKEN", "test-token-with-at-least-thirty-two-characters")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://audio.example.test")
    monkeypatch.delenv("SEED_DEMO_DATA", raising=False)

    assert Settings.from_environment().seed_demo_data is False


@pytest.mark.parametrize("value", [None, "", " , "])
def test_player_clients_default_to_known_working_list(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.setenv("DIEGOMUSIC_API_TOKEN", "test-token-with-at-least-thirty-two-characters")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://audio.example.test")
    if value is None:
        monkeypatch.delenv("YTDLP_PLAYER_CLIENTS", raising=False)
    else:
        monkeypatch.setenv("YTDLP_PLAYER_CLIENTS", value)

    settings = Settings.from_environment()

    assert settings.ytdlp_player_clients == ("android_vr", "android_music", "default")
    assert settings.ytdlp_extractor_args == "youtube:player_client=android_vr,android_music,default"


def test_player_clients_are_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DIEGOMUSIC_API_TOKEN", "test-token-with-at-least-thirty-two-characters")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://audio.example.test")
    monkeypatch.setenv("YTDLP_PLAYER_CLIENTS", "tv_simply, default,-web")

    assert Settings.from_environment().ytdlp_extractor_args == "youtube:player_client=tv_simply,default,-web"


@pytest.mark.parametrize(
    "value", ["web;po_token=x", "youtube:player_client=web", "web skip", "Web", "--cookies"]
)
def test_player_clients_reject_anything_but_client_names(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("DIEGOMUSIC_API_TOKEN", "test-token-with-at-least-thirty-two-characters")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://audio.example.test")
    monkeypatch.setenv("YTDLP_PLAYER_CLIENTS", value)

    with pytest.raises(ConfigurationError, match="YTDLP_PLAYER_CLIENTS") as error:
        Settings.from_environment()
    assert value not in str(error.value)
