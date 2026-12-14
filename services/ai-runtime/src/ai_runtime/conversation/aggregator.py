"""Turns final ASR segments into conversation turns.

- Merges segments the VAD split on a short pause (no sentence-final punctuation).
- Drops exact/near duplicates of recent segments from the same source.
- Drops remote segments that echo what the user just said (speaker playback
  leaking the user's voice into system audio).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from ai_runtime.asr.base import TranscriptEvent
from ai_runtime.conversation.models import ConversationTurn

_TERMINAL = re.compile(r"[.?!…]['\"»”)]*$")
_NON_WORD = re.compile(r"[^\w\s']")


@dataclass(slots=True)
class AggregatorConfig:
    merge_gap_ms: int = 800
    duplicate_window_ms: int = 10_000
    duplicate_similarity: float = 0.9
    # Short repeats ("Yes." ... "Yes.") are normal speech; only long texts count as
    # duplicates unless the segments overlap in time.
    duplicate_min_chars: int = 25
    overlap_tolerance_ms: int = 500
    echo_window_ms: int = 6_000
    echo_similarity: float = 0.8
    min_chars: int = 2
    history: int = 20


@dataclass(frozen=True, slots=True)
class AggregationResult:
    kind: Literal["created", "updated"]
    turn: ConversationTurn


DropReason = Literal["empty", "duplicate", "echo"]


def normalize_text(text: str) -> str:
    text = _NON_WORD.sub(" ", text.lower().replace("ё", "е"))
    return " ".join(text.split())


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


class TranscriptAggregator:
    def __init__(
        self,
        config: AggregatorConfig | None = None,
        id_factory: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self.config = config or AggregatorConfig()
        self._id_factory = id_factory
        self._turns: list[ConversationTurn] = []
        self._recent_segments: list[tuple[str, str, int, int]] = []  # (source, normalized, start, end)
        self.last_drop_reason: DropReason | None = None

    def reset(self) -> None:
        self._turns.clear()
        self._recent_segments.clear()

    def add(self, event: TranscriptEvent) -> AggregationResult | None:
        """Returns the created/updated turn, or None if the segment was dropped."""
        self.last_drop_reason = None
        if not event.is_final:
            return None
        text = event.text.strip()
        norm = normalize_text(text)
        if len(norm) < self.config.min_chars:
            return self._drop("empty")
        start, end = event.start_timestamp_ns, event.end_timestamp_ns
        if self._is_duplicate(event.source, norm, start):
            return self._drop("duplicate")
        if event.source == "remote" and self._is_echo(norm, start, end):
            return self._drop("echo")
        self._remember(event.source, norm, start, end)

        last = self._last_turn(event.source)
        if last is not None and self._should_merge(last, event):
            merged = last.model_copy(
                update={
                    "text": f"{last.text} {text}",
                    "end_timestamp_ns": event.end_timestamp_ns,
                    "revision": last.revision + 1,
                }
            )
            self._turns[self._turns.index(last)] = merged
            return AggregationResult("updated", merged)

        turn = ConversationTurn(
            id=self._id_factory(),
            speaker=event.source,
            text=text,
            timestamp_ns=event.start_timestamp_ns,
            end_timestamp_ns=event.end_timestamp_ns,
            language=event.language or "unknown",
        )
        self._turns.append(turn)
        del self._turns[: -self.config.history]
        return AggregationResult("created", turn)

    def _drop(self, reason: DropReason) -> None:
        self.last_drop_reason = reason
        return None

    def _last_turn(self, source: str) -> ConversationTurn | None:
        # Only the most recent turn overall may be extended; a turn by another speaker in
        # between means the conversation moved on.
        if self._turns and self._turns[-1].speaker == source:
            return self._turns[-1]
        return None

    def _should_merge(self, last: ConversationTurn, event: TranscriptEvent) -> bool:
        if _TERMINAL.search(last.text):
            return False
        gap_ns = event.start_timestamp_ns - (last.end_timestamp_ns or last.timestamp_ns)
        return gap_ns <= self.config.merge_gap_ms * 1_000_000

    def _is_duplicate(self, source: str, norm: str, start_ns: int) -> bool:
        window = self.config.duplicate_window_ms * 1_000_000
        tolerance = self.config.overlap_tolerance_ms * 1_000_000
        for seg_source, seg_norm, _seg_start, seg_end in self._recent_segments:
            if seg_source != source or start_ns - seg_end > window:
                continue
            overlapping = start_ns <= seg_end + tolerance
            long_enough = len(norm) >= self.config.duplicate_min_chars
            if not (overlapping or long_enough):
                continue
            if norm == seg_norm or similarity(norm, seg_norm) >= self.config.duplicate_similarity:
                return True
        return False

    def _is_echo(self, norm: str, start_ns: int, end_ns: int) -> bool:
        window = self.config.echo_window_ms * 1_000_000
        for seg_source, seg_norm, seg_start, seg_end in self._recent_segments:
            if seg_source != "local":
                continue
            # The echo is heard while (or shortly after) the user speaks.
            if end_ns < seg_start or start_ns > seg_end + window:
                continue
            if similarity(norm, seg_norm) >= self.config.echo_similarity:
                return True
        return False

    def _remember(self, source: str, norm: str, start_ns: int, end_ns: int) -> None:
        self._recent_segments.append((source, norm, start_ns, end_ns))
        del self._recent_segments[: -self.config.history]
