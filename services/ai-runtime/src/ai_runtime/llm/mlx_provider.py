"""MLX-LM provider. Local inference only; the model path must be a local directory."""

from __future__ import annotations

import asyncio
import gc
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from ai_runtime.llm.base import (
    GenerationStats,
    LLMCancelledError,
    LLMError,
    LLMTimeoutError,
)


class MLXProvider:
    def __init__(
        self,
        model_path: str | Path,
        *,
        timeout_s: float = 20.0,
        max_context_tokens: int = 8192,
        enable_thinking: bool = False,
        reuse_prefix_cache: bool = True,
        cache_slots: int = 2,
        min_reuse_tokens: int = 64,
    ) -> None:
        self.model_path = Path(model_path).expanduser()
        self.timeout_s = timeout_s
        self.max_context_tokens = max_context_tokens
        self.enable_thinking = enable_thinking
        self.reuse_prefix_cache = reuse_prefix_cache
        # KV caches of recent requests. Prompts of the same kind (suggestions, summaries, drafts)
        # share a long prefix, so only the new suffix has to be prefilled. Several slots keep one
        # prompt kind from evicting another's cache. The active slot is `_cache`.
        self.cache_slots = max(1, cache_slots)
        # Every chat prompt shares a few template tokens; reusing (and trimming) a slot for such a
        # short match would destroy another prompt kind's cache for no gain.
        self.min_reuse_tokens = max(1, min_reuse_tokens)
        self._cache: Any = None
        self._cache_tokens: list[int] = []
        self._parked: list[tuple[Any, list[int]]] = []  # least recently used first
        # MLX streams are thread-local: load and generate on one dedicated thread.
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mlx")
        self._model: Any = None
        self._tokenizer: Any = None
        self._load_lock = asyncio.Lock()
        self._gen_lock = asyncio.Lock()
        self.last_stats = GenerationStats()
        self.load_time_ms: float = 0.0

    @property
    def loaded(self) -> bool:
        return self._model is not None

    async def load(self) -> None:
        async with self._load_lock:
            if self._model is not None:
                return
            if not (self.model_path / "config.json").is_file():
                raise LLMError(f"LLM model not found at {self.model_path}")
            loop = asyncio.get_running_loop()
            started = time.perf_counter()
            await loop.run_in_executor(self._executor, self._load_sync)
            self.load_time_ms = (time.perf_counter() - started) * 1000

    def _load_sync(self) -> None:
        from mlx_lm import load

        self._model, self._tokenizer = load(str(self.model_path))

    async def unload(self) -> None:
        async with self._load_lock:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(self._executor, self._unload_sync)

    def _unload_sync(self) -> None:
        import mlx.core as mx

        self._model = None
        self._tokenizer = None
        self._cache = None
        self._cache_tokens = []
        self._parked = []
        gc.collect()
        mx.clear_cache()

    async def generate(
        self,
        messages: list[dict],
        temperature: float = 0.3,
        max_tokens: int = 256,
        cancel: threading.Event | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        """`on_text` receives the accumulated text after each token, on the MLX thread."""
        await self.load()
        cancel = cancel or threading.Event()
        loop = asyncio.get_running_loop()
        async with self._gen_lock:
            future = loop.run_in_executor(
                self._executor, self._generate_sync, messages, temperature, max_tokens, cancel, on_text
            )
            try:
                return await asyncio.wait_for(asyncio.shield(future), timeout=self.timeout_s)
            except TimeoutError:
                cancel.set()
                await asyncio.gather(future, return_exceptions=True)
                raise LLMTimeoutError(f"Generation exceeded {self.timeout_s:.1f}s") from None
            except asyncio.CancelledError:
                cancel.set()
                await asyncio.gather(future, return_exceptions=True)
                raise

    def _generate_sync(
        self,
        messages: list[dict],
        temperature: float,
        max_tokens: int,
        cancel: threading.Event,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        import mlx.core as mx
        from mlx_lm.generate import stream_generate
        from mlx_lm.models.cache import can_trim_prompt_cache, make_prompt_cache, trim_prompt_cache
        from mlx_lm.sample_utils import make_sampler

        prompt = self._tokenizer.apply_chat_template(
            messages,
            add_generation_prompt=True,
            tokenize=False,
            enable_thinking=self.enable_thinking,
        )
        prompt_tokens = self._tokenizer.encode(prompt)
        if len(prompt_tokens) + max_tokens > self.max_context_tokens:
            raise LLMError(f"Prompt of {len(prompt_tokens)} tokens exceeds context budget {self.max_context_tokens}")
        sampler = make_sampler(temp=temperature, top_p=0.9 if temperature > 0 else 0.0)
        mx.reset_peak_memory()
        started = time.perf_counter()
        reused = self._prepare_cache(prompt_tokens, make_prompt_cache, can_trim_prompt_cache, trim_prompt_cache)
        first_token_at: float | None = None
        parts: list[str] = []
        generated: list[int] = []
        last = None
        try:
            for response in stream_generate(
                self._model,
                self._tokenizer,
                prompt_tokens[reused:],
                max_tokens=max_tokens,
                sampler=sampler,
                prompt_cache=self._cache,
            ):
                if first_token_at is None:
                    first_token_at = time.perf_counter()
                parts.append(response.text)
                generated.append(int(response.token))
                last = response
                if on_text is not None:
                    on_text("".join(parts))
                if cancel.is_set():
                    raise LLMCancelledError("Generation cancelled")
        except BaseException:
            # Cache contents are unknown after an interruption.
            self._cache, self._cache_tokens = None, []
            raise
        offset = self._cache_offset()
        self._cache_tokens = (prompt_tokens + generated)[:offset] if offset is not None else []
        finished = time.perf_counter()
        self.last_stats = GenerationStats(
            prompt_tokens=last.prompt_tokens if last else len(prompt_tokens),
            generation_tokens=last.generation_tokens if last else 0,
            time_to_first_token_ms=((first_token_at or finished) - started) * 1000,
            total_ms=(finished - started) * 1000,
            prompt_tps=last.prompt_tps if last else 0.0,
            generation_tps=last.generation_tps if last else 0.0,
            peak_memory_bytes=int(mx.get_peak_memory()),
            finish_reason=last.finish_reason if last else None,
            extra={"reused_prefix_tokens": float(reused)},
        )
        return "".join(parts)

    def _prepare_cache(self, tokens: list[int], make_cache, can_trim, trim) -> int:
        """Returns how many leading prompt tokens are already in the KV cache."""
        if not self.reuse_prefix_cache:
            self._cache = make_cache(self._model)
            return 0
        self._select_slot(tokens)
        common = 0
        if self._cache is not None and can_trim(self._cache):
            limit = min(len(tokens) - 1, len(self._cache_tokens))
            while common < limit and tokens[common] == self._cache_tokens[common]:
                common += 1
            excess = len(self._cache_tokens) - common
            if excess and trim(self._cache, excess) != excess:
                common = 0
        if common == 0:
            self._cache = make_cache(self._model)
        return common

    def _select_slot(self, tokens: list[int]) -> None:
        """Activates the cache slot sharing the longest prefix with `tokens` (LRU eviction)."""
        if self._cache is not None:
            self._parked.append((self._cache, self._cache_tokens))
        best, best_len = None, 0
        for i, (_, cached) in enumerate(self._parked):
            length = _common_prefix(tokens, cached)
            if length >= self.min_reuse_tokens and length > best_len:
                best, best_len = i, length
        if best is None:
            self._cache, self._cache_tokens = None, []
        else:
            self._cache, self._cache_tokens = self._parked.pop(best)
        while len(self._parked) > self.cache_slots - 1:
            self._parked.pop(0)

    def _cache_offset(self) -> int | None:
        if not self._cache:
            return None
        offset = getattr(self._cache[0], "offset", None)
        return int(offset) if offset is not None else None

    async def healthcheck(self) -> bool:
        return self._model is not None or (self.model_path / "config.json").is_file()

    async def close(self) -> None:
        await self.unload()
        self._executor.shutdown(wait=True)


def _common_prefix(a: list[int], b: list[int]) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i
