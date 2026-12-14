"""Reply suggestions: when to ask the LLM, and turning its output into suggestion events.

Policy (SPEC §8.3–8.6):
- Only final remote turns are considered, never ASR partials.
- A cheap rule-based gate drops statements, fragments and questions addressed to someone
  else by name, so the LLM is not invoked for every sentence. The LLM then classifies intent.
- A turn without sentence-final punctuation may still be extended by the aggregator, so it is
  debounced; a newer relevant turn cancels a stale generation.
- One generation at a time; it takes priority over background summaries.
- Output is validated (`parse_suggestion`); raw model text never reaches the client.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from ai_runtime.contracts.events import ErrorCode, RuntimeEvent
from ai_runtime.conversation.context import ConversationContext
from ai_runtime.conversation.models import (
    ConversationSuggestion,
    ConversationTurn,
    InvalidModelOutput,
    parse_suggestion,
)
from ai_runtime.conversation.prompts import suggestion_messages
from ai_runtime.diagnostics.metrics import Metrics
from ai_runtime.llm.base import LLMCancelledError, LLMError, LLMProvider, LLMTimeoutError

log = logging.getLogger(__name__)

Emit = Callable[[RuntimeEvent, dict[str, Any]], Awaitable[None]]


@dataclass(slots=True)
class SuggestionConfig:
    min_words: int = 3
    # Slightly longer than the aggregator's merge gap, so a question split by a pause is complete.
    debounce_ms: int = 900
    timeout_s: float = 12.0
    temperature: float = 0.3
    regenerate_temperature: float = 0.7
    max_tokens: int = 320
    partial_interval_ms: int = 120


# ---- gate -----------------------------------------------------------------------------------

_TERMINAL = re.compile(r"[.?!…]['\"»”)]*$")
_WORD = re.compile(r"[\w']+")
_QUESTION_START = {
    "what", "how", "why", "when", "where", "who", "whom", "whose", "which",
    "do", "does", "did", "are", "is", "was", "were", "can", "could", "would", "will",
    "should", "shall", "have", "has", "had", "may", "might", "any", "anything", "tell",
}  # fmt: skip
_REQUEST_PHRASES = (
    "tell me", "tell us", "walk me through", "walk us through", "explain", "an example",
    "your thoughts", "your opinion", "your take", "what about you", "how about you",
    "do you think", "would you say", "i'd like to hear", "i would like to hear", "i wonder",
    "i was wondering", "curious to hear", "could you", "can you", "would you", "will you",
    "agree", "isn't it", "aren't you", "don't you", "share", "describe", "introduce yourself",
    "your turn", "over to you", "any questions", "any ideas", "make sense",
)  # fmt: skip
# Capitalized words that open a sentence with a comma but are not names.
_NOT_NAMES = {
    "so", "okay", "ok", "well", "yes", "yeah", "yep", "no", "nope", "right", "sure", "now",
    "and", "but", "alright", "great", "thanks", "thank", "actually", "also", "anyway",
    "honestly", "look", "listen", "sorry", "um", "uh", "hmm", "oh", "guys", "everyone",
    "folks", "team", "all", "hi", "hey", "hello", "good", "fine", "cool", "nice", "perfect",
    "first", "second", "then", "next", "finally", "basically", "obviously", "please", "again",
    "today", "yesterday", "otherwise", "however", "meanwhile", "besides", "plus",
    "i", "you", "we", "they", "he", "she", "it", "this", "that", "these", "those", "here", "there",
}  # fmt: skip
_LEADING_VOCATIVE = re.compile(r"^(?:(?:so|okay|ok|and|well|now|hey|hi)\s*,?\s+)?([A-Z][a-z]+)\s*,")
_TRAILING_VOCATIVE = re.compile(r",\s*([A-Z][a-z]+)\s*[?.!]*$")


def _names_match(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    return a == b or SequenceMatcher(None, a, b).ratio() >= 0.75


def addressed_name(text: str) -> str | None:
    """A name the utterance is addressed to ("Anna, when…" / "…, Anna?"), if any."""
    for pattern in (_LEADING_VOCATIVE, _TRAILING_VOCATIVE):
        match = pattern.search(text.strip())
        if match and match.group(1).lower() not in _NOT_NAMES:
            return match.group(1)
    return None


def gate(text: str, user_name: str | None = None, min_words: int = 3) -> str | None:
    """Returns why a remote utterance should NOT be sent to the LLM, or None if it may need a reply."""
    stripped = text.strip()
    words = [w.lower() for w in _WORD.findall(stripped)]
    is_question = stripped.endswith("?")
    if len(words) < (2 if is_question else min_words):
        return "too_short"
    name = addressed_name(stripped)
    if name is not None:
        user_names = (user_name or "").split()
        if not any(_names_match(name, n) for n in user_names):
            return "addressed_to_other"
    lowered = " ".join(words)
    if is_question or words[0] in _QUESTION_START or any(p in lowered for p in _REQUEST_PHRASES):
        return None
    return "statement"


# ---- streaming partial output ---------------------------------------------------------------

_PRIMARY = re.compile(r'"primary_response"\s*:\s*"((?:[^"\\]|\\.)*)')
_SHOULD_RESPOND = re.compile(r'"should_respond"\s*:\s*(true|false)')
_INTENT = re.compile(r'"intent"\s*:\s*"([A-Z_]+)"')


def _decode_partial_string(raw: str) -> str:
    # Drop an incomplete trailing escape such as a lone backslash or a partial \uXXXX.
    raw = re.sub(r"\\(u[0-9a-fA-F]{0,3})?$", "", raw)
    try:
        return json.loads(f'"{raw}"')
    except json.JSONDecodeError:
        return raw


@dataclass(slots=True)
class PartialSuggestion:
    should_respond: bool | None = None
    intent: str | None = None
    primary_response: str | None = None


def parse_partial(text: str) -> PartialSuggestion:
    """Extracts fields from incomplete JSON. Field order is fixed by prompts/response_generation.md."""
    out = PartialSuggestion()
    if m := _SHOULD_RESPOND.search(text):
        out.should_respond = m.group(1) == "true"
    if m := _INTENT.search(text):
        out.intent = m.group(1)
    if m := _PRIMARY.search(text):
        out.primary_response = _decode_partial_string(m.group(1))
    return out


# ---- engine ---------------------------------------------------------------------------------


class _NotNeeded(Exception):
    pass


class SuggestionEngine:
    """Per-session suggestion generation. All methods must be called on the event loop."""

    def __init__(
        self,
        llm: LLMProvider,
        context: ConversationContext,
        emit: Emit,
        metrics: Metrics,
        config: SuggestionConfig | None = None,
        *,
        user_name: str | None = None,
        before_generate: Callable[[], None] | None = None,
        on_ready: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.llm = llm
        self.context = context
        self.emit = emit
        self.metrics = metrics
        self.config = config or SuggestionConfig()
        self.user_name = user_name
        self._before_generate = before_generate
        self._on_ready = on_ready
        self._task: asyncio.Task[None] | None = None
        self._task_key: tuple[str, int, bool] | None = None
        # Set synchronously on cancel, so already-queued streaming callbacks emit nothing more.
        self._cancel_event: threading.Event | None = None
        self._last_remote: ConversationTurn | None = None
        self._latest_by_turn: dict[str, str] = {}

    @property
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    def on_turn(self, turn: ConversationTurn) -> None:
        if turn.speaker != "remote":
            return
        self._last_remote = turn
        reason = gate(turn.text, self.user_name, self.config.min_words)
        if reason is not None:
            self.metrics.inc("suggestions_skipped_total", reason=reason)
            # A merged update can turn a question into something else; drop its stale generation.
            if self._task_key is not None and self._task_key[0] == turn.id:
                self.cancel()
            return
        if self._task_key == (turn.id, turn.revision, False) and self.busy:
            return
        self._start(turn, manual=False)

    def regenerate(self) -> bool:
        """Manual request for the latest remote turn, bypassing the gate. False if there is none."""
        if self._last_remote is None:
            return False
        self._start(self._last_remote, manual=True)
        return True

    def cancel(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self._cancel_event = None
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None
        self._task_key = None

    def reset(self) -> None:
        self.cancel()
        self._last_remote = None
        self._latest_by_turn.clear()

    async def close(self) -> None:
        task = self._task
        self.cancel()
        if task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def _start(self, turn: ConversationTurn, manual: bool) -> None:
        self.cancel()
        self._task_key = (turn.id, turn.revision, manual)
        self._cancel_event = threading.Event()
        self._task = asyncio.create_task(self._run(turn, manual, self._cancel_event), name="suggestion")

    async def _run(self, turn: ConversationTurn, manual: bool, cancel: threading.Event) -> None:
        if not manual and not _TERMINAL.search(turn.text.strip()):
            await asyncio.sleep(self.config.debounce_ms / 1000)
        suggestion_id = str(uuid.uuid4())
        base = {"suggestion_id": suggestion_id, "trigger_turn_id": turn.id, "manual": manual}
        if self._before_generate is not None:
            self._before_generate()
        await self.emit(RuntimeEvent.SUGGESTION_GENERATING, {**base, "partial": None})
        self.metrics.inc("suggestions_requested_total", trigger="manual" if manual else "auto")
        started = time.monotonic_ns()
        try:
            result = await asyncio.wait_for(self._generate(turn, manual, base, cancel), self.config.timeout_s)
        except _NotNeeded:
            self.metrics.inc("suggestions_not_needed_total")
            await self._fail(base, "not_needed", None)
            return
        except (TimeoutError, LLMTimeoutError):
            await self._fail(base, "timeout", ErrorCode.LLM_TIMEOUT)
            return
        except InvalidModelOutput as exc:
            log.warning("invalid suggestion output", extra={"fields": {"reason": str(exc)[:80]}})
            await self._fail(base, "invalid_output", ErrorCode.INVALID_MODEL_OUTPUT)
            return
        except (LLMError, Exception):  # noqa: BLE001 - a failed suggestion must never break the session
            log.exception("suggestion generation failed")
            await self._fail(base, "llm_error", ErrorCode.LLM_FAILURE)
            return
        if not result.should_respond:
            self.metrics.inc("suggestions_not_needed_total")
            await self._fail(base, "not_needed", None)
            return
        now = time.monotonic_ns()
        latency_ms = (now - started) // 1_000_000
        self.metrics.observe("suggestion_generation_ms", latency_ms)
        end_ns = turn.end_timestamp_ns or turn.timestamp_ns
        # Turn timestamps come from the host monotonic clock (audio capture), like time.monotonic_ns().
        e2e_ms = (now - end_ns) // 1_000_000 if 0 < end_ns <= now else None
        if e2e_ms is not None:
            self.metrics.observe("suggestion_end_to_end_ms", e2e_ms)
        # The model often states the user's experience as fact despite the prompt; flag it for the UI.
        # The primary response is the one displayed prominently, so it must use placeholders.
        unverified_personal = result.about_user and "[" not in result.primary_response
        if unverified_personal:
            self.metrics.inc("suggestions_unverified_personal_total")
        previous = self._latest_by_turn.get(turn.id)
        self._latest_by_turn[turn.id] = suggestion_id
        payload = {
            **base,
            "id": suggestion_id,
            "kind": "updated" if previous else "new",
            "replaces": previous,
            "intent": result.intent.value,
            "about_user": result.about_user,
            "unverified_personal": unverified_personal,
            "question": result.question_summary,
            "russian_explanation": result.russian_explanation,
            "primary_response": result.primary_response,
            "alternative_response": result.alternative_response,
            "buy_time_phrase": result.buy_time_phrase,
            "confidence": result.confidence,
            "created_at_ns": now,
            "generation_latency_ms": latency_ms,
            "end_to_end_latency_ms": e2e_ms,
        }
        self.metrics.inc("suggestions_ready_total", intent=result.intent.value)
        await self.emit(RuntimeEvent.SUGGESTION_READY, payload)
        if self._on_ready is not None:
            try:
                await self._on_ready(payload)
            except Exception:  # noqa: BLE001
                log.exception("failed to persist suggestion")

    async def _generate(
        self, turn: ConversationTurn, manual: bool, base: dict[str, Any], cancel: threading.Event
    ) -> ConversationSuggestion:
        window = self.context.window()
        messages = suggestion_messages(window.recent, turn, window.summary, user_name=self.user_name, manual=manual)
        loop = asyncio.get_running_loop()
        state = {"not_needed": False, "last_emit": 0.0, "last_primary": ""}
        pending: list[asyncio.Future[None]] = []
        interval = self.config.partial_interval_ms / 1000

        def on_partial(text: str) -> None:
            if cancel.is_set():
                return
            partial = parse_partial(text)
            if partial.should_respond is False and not manual:
                # The model decided no reply is needed: stop instead of generating empty fields.
                state["not_needed"] = True
                cancel.set()
                return
            primary = partial.primary_response
            if not primary or primary == state["last_primary"]:
                return
            now = time.monotonic()
            if now - state["last_emit"] < interval:
                return
            state["last_emit"], state["last_primary"] = now, primary
            payload = {**base, "partial": {"intent": partial.intent, "primary_response": primary}}
            pending.append(asyncio.ensure_future(self.emit(RuntimeEvent.SUGGESTION_GENERATING, payload)))

        def on_text(text: str) -> None:
            # Called on the LLM thread; parsing and emitting happen on the event loop.
            loop.call_soon_threadsafe(on_partial, text)

        temperature = self.config.regenerate_temperature if manual else self.config.temperature
        try:
            text = await self.llm.generate(
                messages, temperature=temperature, max_tokens=self.config.max_tokens, cancel=cancel, on_text=on_text
            )
        except asyncio.CancelledError:
            cancel.set()
            raise
        except LLMCancelledError:
            if state["not_needed"]:
                raise _NotNeeded from None
            raise
        finally:
            # Partial events must reach the client before the final ready/failed event.
            await asyncio.sleep(0)
            cancel.set()
            with contextlib.suppress(Exception):
                await asyncio.gather(*pending, return_exceptions=True)
        if state["not_needed"]:
            raise _NotNeeded
        return parse_suggestion(text)

    async def _fail(self, base: dict[str, Any], reason: str, code: ErrorCode | None) -> None:
        self.metrics.inc("suggestions_failed_total", reason=reason)
        payload = {**base, "reason": reason, "code": code.value if code else None}
        await self.emit(RuntimeEvent.SUGGESTION_FAILED, payload)
