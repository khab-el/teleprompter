from __future__ import annotations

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
    ) -> str: ...

    async def healthcheck(self) -> bool: ...


class FakeLLMProvider:
    """Deterministic provider for tests and for running the runtime without models."""

    def __init__(self, response: str = "{}") -> None:
        self.response = response
        self.calls: list[list[dict]] = []

    async def generate(self, messages: list[dict], temperature: float = 0.3, max_tokens: int = 256) -> str:
        self.calls.append(messages)
        return self.response

    async def healthcheck(self) -> bool:
        return True
