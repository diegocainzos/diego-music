from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
import weakref

from .resolver import AudioResolving, ResolvedAudio
from .ttl_cache import TTLCache


class CachingAudioResolver:
    """LRU temporal con un único resolve simultáneo por videoId."""

    def __init__(
        self,
        resolver: AudioResolving,
        max_entries: int,
        ttl_seconds: int,
        safety_margin_seconds: int,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.resolver = resolver
        self.safety_margin = timedelta(seconds=safety_margin_seconds)
        self._entries: TTLCache[ResolvedAudio] = TTLCache(max_entries, ttl_seconds, clock)
        self._locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()

    async def resolve(self, video_id: str) -> ResolvedAudio:
        if self._entries.max_entries == 0:
            return await self.resolver.resolve(video_id)

        if cached := self._entries.get(video_id):
            return cached

        lock = self._locks.get(video_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[video_id] = lock

        # No se usa TTLCache.get_or_load: quien espera recibe la copia cacheada ("resolution"), sin download_info.
        async with lock:
            if cached := self._entries.get(video_id):
                return cached

            audio = await self.resolver.resolve(video_id)
            expires_at = audio.upstream_expires_at - self.safety_margin if audio.upstream_expires_at else None
            self._entries.set(video_id, replace(audio, cache_status="resolution", download_info=None), expires_at)
            return replace(audio, cache_status="miss")
