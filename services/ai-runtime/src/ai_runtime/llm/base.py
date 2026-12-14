from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(slots=True)
class GenerationStats:
    prompt_tokens: int = 0
    generation_tokens: int = 0
    time_to_first_token_ms: float = 0.0
    total_ms: float = 0.0
    prompt_tps: float = 0.0
    generation_tps: float = 0.0
    peak_memory_bytes: int = 0
    finish_reason: str | None = None
    extra: dict[str, float] = field(default_factory=dict)


class LLMError(Exception):
    pass


class LLMTimeoutError(LLMError):
    pass


class LLMCancelledError(LLMError):
    pass


class LLMProvider(Protocol):
    async def generate(
        self,
        messages: list[dict],
        temperature: float = 0.3,
        max_tokens: int = 256,
        cancel: threading.Event | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        """`on_text` receives the accumulated text as it is generated (possibly from another thread).
        Setting `cancel` stops generation and raises LLMCancelledError."""
        ...

    async def healthcheck(self) -> bool: ...


class FakeLLMProvider:
    """Deterministic provider for tests and for running the runtime without models.

    Streams `response` in `chunk_size` pieces, sleeping `delay_s` between them."""

    def __init__(self, response: str = "{}", delay_s: float = 0.0, chunk_size: int = 0) -> None:
        self.response = response
        self.delay_s = delay_s
        self.chunk_size = chunk_size
        self.calls: list[list[dict]] = []
        self.temperatures: list[float] = []

    async def generate(
        self,
        messages: list[dict],
        temperature: float = 0.3,
        max_tokens: int = 256,
        cancel: threading.Event | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        self.calls.append(messages)
        self.temperatures.append(temperature)
        step = self.chunk_size or len(self.response) or 1
        for end in range(step, len(self.response) + step, step):
            if self.delay_s:
                await asyncio.sleep(self.delay_s)
            if cancel is not None and cancel.is_set():
                raise LLMCancelledError("Generation cancelled")
            if on_text is not None:
                on_text(self.response[:end])
        return self.response

    async def healthcheck(self) -> bool:
        return True
