from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable
from datetime import datetime, timedelta, timezone
from typing import Generic, TypeVar

V = TypeVar("V")


class TTLCache(Generic[V]):
    """LRU en memoria con caducidad por entrada; base de las cachés de resolución, radio y artistas."""

    def __init__(
        self,
        max_entries: int,
        ttl_seconds: int,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._entries: OrderedDict[Hashable, tuple[V, datetime]] = OrderedDict()
        self._inflight: dict[Hashable, asyncio.Future[V]] = {}

    def get(self, key: Hashable) -> V | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry[1] <= self.clock():
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return entry[0]

    def set(self, key: Hashable, value: V, expires_at: datetime | None = None) -> None:
        """Guarda `value` hasta el TTL o hasta `expires_at` si llega antes."""
        if self.max_entries <= 0:
            return
        now = self.clock()
        deadline = now + timedelta(seconds=self.ttl_seconds)
        if expires_at is not None:
            deadline = min(deadline, expires_at)
        if deadline <= now:
            return
        self._entries[key] = (value, deadline)
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    async def get_or_load(self, key: Hashable, load: Callable[[], Awaitable[V]]) -> V:
        """Single-flight: una sola carga simultánea por clave; los fallos y resultados vacíos no se guardan."""
        cached = self.get(key)
        if cached is not None:
            return cached
        task = self._inflight.get(key)
        if task is None:
            task = asyncio.ensure_future(self._load(key, load))
            self._inflight[key] = task
        return await asyncio.shield(task)

    async def _load(self, key: Hashable, load: Callable[[], Awaitable[V]]) -> V:
        try:
            value = await load()
            if value:
                self.set(key, value)
            return value
        finally:
            self._inflight.pop(key, None)
