from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.ttl_cache import TTLCache
from test_api import RadioResolver, authorization, settings


ITEMS = [{"id": "11111111111", "title": "Track 1", "channel": "Artist 1", "duration_seconds": 180}]


class CountingFetch:
    def __init__(self, result: list[dict] | Exception, delay: float = 0.0) -> None:
        self.result = result
        self.delay = delay
        self.calls = 0

    async def __call__(self) -> list[dict]:
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if isinstance(self.result, Exception):
            raise self.result
        return list(self.result)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


def test_segunda_peticion_desde_cache() -> None:
    async def scenario() -> None:
        cache = TTLCache(max_entries=10, ttl_seconds=60)
        fetch = CountingFetch(ITEMS)
        first = await cache.get_or_load("M7lc1UVf-VE", fetch)
        second = await cache.get_or_load("M7lc1UVf-VE", fetch)
        assert first == ITEMS
        assert second == ITEMS
        assert fetch.calls == 1

    asyncio.run(scenario())


def test_peticiones_simultaneas_una_sola_extraccion() -> None:
    async def scenario() -> None:
        cache = TTLCache(max_entries=10, ttl_seconds=60)
        fetch = CountingFetch(ITEMS, delay=0.05)
        results = await asyncio.gather(*(cache.get_or_load("M7lc1UVf-VE", fetch) for _ in range(5)))
        assert results == [ITEMS] * 5
        assert fetch.calls == 1

    asyncio.run(scenario())


def test_caducidad_vuelve_a_extraer() -> None:
    async def scenario() -> None:
        clock = Clock()
        cache = TTLCache(max_entries=10, ttl_seconds=10, clock=clock)
        fetch = CountingFetch(ITEMS)
        await cache.get_or_load("M7lc1UVf-VE", fetch)
        clock.now += timedelta(seconds=5)
        await cache.get_or_load("M7lc1UVf-VE", fetch)
        assert fetch.calls == 1
        clock.now += timedelta(seconds=10)
        assert await cache.get_or_load("M7lc1UVf-VE", fetch) == ITEMS
        assert fetch.calls == 2

    asyncio.run(scenario())


def test_fallo_no_cacheado_y_propaga_a_todos() -> None:
    async def scenario() -> None:
        cache = TTLCache(max_entries=10, ttl_seconds=60)
        failing = CountingFetch(RuntimeError("boom"), delay=0.05)
        results = await asyncio.gather(
            *(cache.get_or_load("M7lc1UVf-VE", failing) for _ in range(3)), return_exceptions=True
        )
        assert failing.calls == 1
        assert len(results) == 3
        assert all(isinstance(r, RuntimeError) for r in results)

        ok = CountingFetch(ITEMS)
        assert await cache.get_or_load("M7lc1UVf-VE", ok) == ITEMS
        assert ok.calls == 1

    asyncio.run(scenario())


def test_fallo_no_cacheado_lista_vacia() -> None:
    async def scenario() -> None:
        cache = TTLCache(max_entries=10, ttl_seconds=60)
        empty = CountingFetch([])
        assert await cache.get_or_load("M7lc1UVf-VE", empty) == []
        assert await cache.get_or_load("M7lc1UVf-VE", empty) == []
        assert empty.calls == 2

    asyncio.run(scenario())


def test_claves_distinguen_mayusculas() -> None:
    async def scenario() -> None:
        cache = TTLCache(max_entries=10, ttl_seconds=60)
        upper_items = [{"id": "22222222222", "title": "Upper"}]
        upper = CountingFetch(upper_items)
        lower = CountingFetch(ITEMS)
        assert await cache.get_or_load("abcDEFghiJK", upper) == upper_items
        assert await cache.get_or_load("abcdefghijk", lower) == ITEMS
        assert upper.calls == 1
        assert lower.calls == 1

    asyncio.run(scenario())


def test_endpoint_radio_usa_cache() -> None:
    resolver = RadioResolver(ITEMS)
    with TestClient(create_app(settings(), resolver=resolver)) as client:
        first = client.get("/v1/radio/M7lc1UVf-VE", headers=authorization())
        second = client.get("/v1/radio/M7lc1UVf-VE", headers=authorization())

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == {"items": ITEMS}
    assert second.json() == {"items": ITEMS}
    assert resolver.radio_calls == ["M7lc1UVf-VE"]


def test_endpoint_fallo_no_cacheado() -> None:
    resolver = RadioResolver(RuntimeError("boom"))
    with TestClient(create_app(settings(), resolver=resolver)) as client:
        assert client.get("/v1/radio/M7lc1UVf-VE", headers=authorization()).status_code == 502
        resolver.radio_items = ITEMS
        second = client.get("/v1/radio/M7lc1UVf-VE", headers=authorization())

    assert second.json() == {"items": ITEMS}
    assert resolver.radio_calls == ["M7lc1UVf-VE", "M7lc1UVf-VE"]


def test_lru_y_caducidad_por_entrada() -> None:
    clock = Clock()
    cache: TTLCache[str] = TTLCache(max_entries=2, ttl_seconds=60, clock=clock)
    cache.set("a", "A")
    cache.set("b", "B")
    cache.get("a")
    cache.set("c", "C")  # expulsa "b", el menos usado
    assert (cache.get("a"), cache.get("b"), cache.get("c")) == ("A", None, "C")

    cache.set("d", "D", expires_at=clock.now + timedelta(seconds=5))  # antes que el TTL
    clock.now += timedelta(seconds=6)
    assert cache.get("d") is None
    cache.set("e", "E", expires_at=clock.now)  # ya caducada: no se guarda
    assert cache.get("e") is None
