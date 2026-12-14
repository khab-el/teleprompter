"""Bounded conversation context: recent turns verbatim + a summary of older turns."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from ai_runtime.conversation.models import ConversationTurn
from ai_runtime.conversation.prompts import format_transcript, load_prompt
from ai_runtime.llm.base import LLMProvider

log = logging.getLogger(__name__)

TokenCounter = Callable[[str], int]


def approx_tokens(text: str) -> int:
    """~4 characters per token for English; conservative enough for budgeting."""
    return math.ceil(len(text) / 4)


class Summarizer(Protocol):
    async def summarize(self, previous_summary: str | None, turns: list[ConversationTurn]) -> str: ...


class TruncatingSummarizer:
    """LLM-free fallback: keeps the newest older lines that fit the budget. Never invents content."""

    def __init__(self, max_tokens: int = 600, token_counter: TokenCounter = approx_tokens) -> None:
        self.max_tokens = max_tokens
        self.count = token_counter

    async def summarize(self, previous_summary: str | None, turns: list[ConversationTurn]) -> str:
        lines = (previous_summary.splitlines() if previous_summary else []) + format_transcript(turns).splitlines()
        kept: list[str] = []
        used = 0
        for line in reversed(lines):
            cost = self.count(line)
            if used + cost > self.max_tokens:
                break
            kept.append(line)
            used += cost
        return "\n".join(reversed(kept))


class LLMSummarizer:
    def __init__(self, provider: LLMProvider, max_tokens: int = 200) -> None:
        self.provider = provider
        self.max_tokens = max_tokens

    async def summarize(self, previous_summary: str | None, turns: list[ConversationTurn]) -> str:
        parts = []
        if previous_summary:
            parts.append(f"EXISTING SUMMARY:\n{previous_summary}")
        parts.append(f"TRANSCRIPT TO ADD:\n{format_transcript(turns)}")
        messages = [
            {"role": "system", "content": load_prompt("context_summary")},
            {"role": "user", "content": "\n\n".join(parts)},
        ]
        text = await self.provider.generate(messages, temperature=0.0, max_tokens=self.max_tokens)
        return _clean_summary(text)


def _clean_summary(text: str) -> str:
    if "</think>" in text:
        text = text.split("</think>", 1)[1]
    lines = [line.rstrip() for line in text.strip().splitlines() if line.strip()]
    return "\n".join(lines)


@dataclass(slots=True)
class ContextConfig:
    recent_turns: int = 10
    token_budget: int = 6000
    # Summarize once this many turns have fallen out of the recent window.
    summarize_after_turns: int = 4
    max_summary_tokens: int = 600


@dataclass(slots=True)
class ContextWindow:
    summary: str | None
    recent: list[ConversationTurn] = field(default_factory=list)
    tokens: int = 0


class ConversationContext:
    def __init__(
        self,
        config: ContextConfig | None = None,
        summarizer: Summarizer | None = None,
        token_counter: TokenCounter = approx_tokens,
    ) -> None:
        self.config = config or ContextConfig()
        self.count = token_counter
        self.summarizer = summarizer or TruncatingSummarizer(self.config.max_summary_tokens, token_counter)
        # Full original transcript of the session (text only; bounded by session length).
        self.turns: list[ConversationTurn] = []
        self.summary: str | None = None
        self._summarized_upto = 0
        self._summary_lock = asyncio.Lock()

    def upsert(self, turn: ConversationTurn) -> None:
        for i in range(len(self.turns) - 1, -1, -1):
            if self.turns[i].id == turn.id:
                self.turns[i] = turn
                return
        self.turns.append(turn)

    def clear(self) -> None:
        self.turns.clear()
        self.summary = None
        self._summarized_upto = 0

    @property
    def _recent_start(self) -> int:
        return max(0, len(self.turns) - self.config.recent_turns)

    @property
    def pending_summary_turns(self) -> int:
        return max(0, self._recent_start - self._summarized_upto)

    def window(self) -> ContextWindow:
        """Summary + newest turns that fit both the turn limit and the token budget."""
        budget = self.config.token_budget
        summary = self.summary
        used = self.count(summary) if summary else 0
        if used > budget // 2 and summary:
            summary = _truncate_to_tokens(summary, budget // 2, self.count)
            used = self.count(summary)
        recent: list[ConversationTurn] = []
        for turn in reversed(self.turns[self._recent_start :]):
            cost = self.count(turn.text) + 2
            if recent and used + cost > budget:
                break
            recent.append(turn)
            used += cost
        recent.reverse()
        return ContextWindow(summary=summary, recent=recent, tokens=used)

    async def maybe_summarize(self) -> bool:
        """Folds turns that left the recent window into the summary. Safe to call often."""
        if self.pending_summary_turns < self.config.summarize_after_turns:
            return False
        async with self._summary_lock:
            start, end = self._summarized_upto, self._recent_start
            if end - start < self.config.summarize_after_turns:
                return False
            batch = list(self.turns[start:end])
            try:
                summary = await self.summarizer.summarize(self.summary, batch)
            except Exception:  # noqa: BLE001 - summary failure must not break the pipeline
                log.exception("context summarization failed; using truncation fallback")
                fallback = TruncatingSummarizer(self.config.max_summary_tokens, self.count)
                summary = await fallback.summarize(self.summary, batch)
            self.summary = _truncate_to_tokens(summary, self.config.max_summary_tokens, self.count)
            self._summarized_upto = end
            return True


def _truncate_to_tokens(text: str, max_tokens: int, count: TokenCounter) -> str:
    lines = text.splitlines()
    while lines and count("\n".join(lines)) > max_tokens:
        lines.pop(0)  # drop the oldest summary lines first
    return "\n".join(lines)
