"""Bounded audio queue and sequence tracking.

Backpressure policy: the WebSocket receive loop must never wait on ASR/LLM.
When a source queue is full, the *oldest* chunk is dropped (newest audio is the
most valuable for live conversation) and the drop is counted per source.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass

from ai_runtime.contracts.audio_frame import AudioChunk
from ai_runtime.diagnostics.metrics import Metrics


class BoundedAudioQueue:
    def __init__(self, source: str, maxsize: int, metrics: Metrics) -> None:
        if maxsize < 1:
            raise ValueError("maxsize must be >= 1")
        self.source = source
        self.maxsize = maxsize
        self._items: deque[AudioChunk] = deque()
        self._event = asyncio.Event()
        self._metrics = metrics
        self._closed = False

    def __len__(self) -> int:
        return len(self._items)

    def put_nowait(self, chunk: AudioChunk) -> bool:
        """Enqueue without blocking. Returns False if an old chunk was dropped."""
        dropped = False
        if len(self._items) >= self.maxsize:
            self._items.popleft()
            dropped = True
            self._metrics.inc("audio_chunks_dropped_total", source=self.source)
            self._metrics.inc("audio_queue_overflow_total", source=self.source)
        self._items.append(chunk)
        self._metrics.set("audio_queue_size", len(self._items), source=self.source)
        self._event.set()
        return not dropped

    async def get(self) -> AudioChunk | None:
        """Wait for the next chunk; returns None once closed and drained."""
        while not self._items:
            if self._closed:
                return None
            self._event.clear()
            await self._event.wait()
        chunk = self._items.popleft()
        self._metrics.set("audio_queue_size", len(self._items), source=self.source)
        return chunk

    def clear(self) -> int:
        n = len(self._items)
        self._items.clear()
        self._metrics.set("audio_queue_size", 0, source=self.source)
        return n

    def close(self) -> None:
        self._closed = True
        self._event.set()


@dataclass(slots=True)
class SequenceCheck:
    ok: bool
    missing: int = 0
    duplicate_or_reordered: bool = False


class SequenceTracker:
    """Detects lost, duplicated and reordered chunks for one (session, source)."""

    def __init__(self) -> None:
        self._last: int | None = None

    def check(self, sequence_id: int) -> SequenceCheck:
        last = self._last
        if last is None:
            self._last = sequence_id
            return SequenceCheck(ok=True)
        if sequence_id <= last:
            return SequenceCheck(ok=False, duplicate_or_reordered=True)
        self._last = sequence_id
        missing = sequence_id - last - 1
        return SequenceCheck(ok=missing == 0, missing=missing)

    def reset(self) -> None:
        self._last = None
