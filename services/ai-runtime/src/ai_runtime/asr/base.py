from __future__ import annotations

from bisect import bisect_right
from collections import deque
from dataclasses import dataclass
from typing import Literal, Protocol

from ai_runtime.contracts.audio_frame import AudioChunk


@dataclass(frozen=True, slots=True)
class TranscriptEvent:
    session_id: str
    source: Literal["local", "remote"]
    text: str
    start_timestamp_ns: int
    end_timestamp_ns: int
    is_final: bool
    confidence: float | None
    language: str | None


class SpeechRecognizer(Protocol):
    async def start(self) -> None: ...

    async def process_audio(self, chunk: AudioChunk) -> list[TranscriptEvent]: ...

    async def flush(self) -> list[TranscriptEvent]: ...

    async def close(self) -> None: ...


class SampleClock:
    """Maps a running sample index back to host monotonic timestamps.

    Every incoming chunk adds an anchor (first sample index -> chunk timestamp),
    so dropped chunks or clock drift do not accumulate timestamp error.
    """

    def __init__(self, sample_rate: int, max_anchors: int = 4096) -> None:
        self.sample_rate = sample_rate
        self.total_samples = 0
        self._indices: deque[int] = deque(maxlen=max_anchors)
        self._timestamps: deque[int] = deque(maxlen=max_anchors)

    def add_chunk(self, timestamp_ns: int, n_samples: int) -> None:
        self._indices.append(self.total_samples)
        self._timestamps.append(timestamp_ns)
        self.total_samples += n_samples

    def timestamp_at(self, sample_index: int) -> int:
        if not self._indices:
            return 0
        pos = bisect_right(self._indices, sample_index) - 1
        pos = max(pos, 0)
        base_index = self._indices[pos]
        return self._timestamps[pos] + (sample_index - base_index) * 1_000_000_000 // self.sample_rate

    def reset(self) -> None:
        self.total_samples = 0
        self._indices.clear()
        self._timestamps.clear()
