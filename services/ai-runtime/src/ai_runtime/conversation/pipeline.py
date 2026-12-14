"""Per-session conversation pipeline: final transcripts -> turns -> context (+ optional history)."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from ai_runtime.asr.base import TranscriptEvent
from ai_runtime.conversation.aggregator import AggregationResult, TranscriptAggregator
from ai_runtime.conversation.context import ConversationContext
from ai_runtime.diagnostics.metrics import Metrics
from ai_runtime.persistence.store import HistoryStore

log = logging.getLogger(__name__)


class ConversationPipeline:
    def __init__(
        self,
        session_id: str,
        aggregator: TranscriptAggregator,
        context: ConversationContext,
        metrics: Metrics,
        store: HistoryStore | None = None,
        persist_history: bool = False,
        persist_transcripts: bool = False,
    ) -> None:
        self.session_id = session_id
        self.aggregator = aggregator
        self.context = context
        self.metrics = metrics
        self.store = store
        self.persist_history = persist_history and store is not None
        self.persist_transcripts = persist_transcripts
        self._history_started = False
        self._summary_task: asyncio.Task[bool] | None = None

    async def start(self) -> None:
        await self._ensure_history_session()

    async def set_persistence(self, persist_history: bool | None, persist_transcripts: bool | None) -> None:
        if persist_history is not None:
            self.persist_history = persist_history and self.store is not None
        if persist_transcripts is not None:
            self.persist_transcripts = persist_transcripts
        await self._ensure_history_session()

    async def _ensure_history_session(self) -> None:
        if self.persist_history and not self._history_started and self.store is not None:
            await self.store.start_session(self.session_id)
            self._history_started = True

    async def on_transcript(self, event: TranscriptEvent) -> AggregationResult | None:
        result = self.aggregator.add(event)
        if result is None:
            reason = self.aggregator.last_drop_reason or "unknown"
            self.metrics.inc("transcripts_dropped_total", source=event.source, reason=reason)
            return None
        self.metrics.inc("conversation_turns_total", kind=result.kind, speaker=result.turn.speaker)
        self.context.upsert(result.turn)
        if self.persist_history and self.persist_transcripts and self.store is not None:
            try:
                await self.store.save_utterance(self.session_id, result.turn)
            except Exception:  # noqa: BLE001 - history must never break live transcription
                log.exception("failed to persist utterance")
                self.metrics.inc("history_errors_total")
        self._schedule_summary()
        return result

    def _schedule_summary(self) -> None:
        if self._summary_task is not None and not self._summary_task.done():
            return
        if self.context.pending_summary_turns >= self.context.config.summarize_after_turns:
            self._summary_task = asyncio.create_task(self.context.maybe_summarize(), name="context-summary")

    def cancel_summary(self) -> None:
        """Suggestions take priority over background summaries; the summary is retried on a later turn."""
        if self._summary_task is not None and not self._summary_task.done():
            self._summary_task.cancel()
            self.metrics.inc("context_summaries_preempted_total")

    async def save_suggestion(self, suggestion: dict) -> None:
        # Suggestions quote the transcript, so they follow the transcript setting.
        if self.persist_history and self.persist_transcripts and self.store is not None:
            await self.store.save_suggestion(self.session_id, suggestion)

    def clear(self) -> None:
        if self._summary_task is not None:
            self._summary_task.cancel()
        self.aggregator.reset()
        self.context.clear()

    async def stop(self, summary_timeout_s: float = 10.0) -> None:
        if self._summary_task is not None and not self._summary_task.done():
            with contextlib.suppress(Exception, asyncio.TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(self._summary_task, summary_timeout_s)
        if self._history_started and self.store is not None:
            try:
                # The summary is derived from transcript text, so it follows the transcript setting.
                summary = self.context.summary if self.persist_transcripts else None
                await self.store.end_session(self.session_id, summary)
            except Exception:  # noqa: BLE001
                log.exception("failed to close history session")
        # Without history, conversation data lives only in memory and is discarded here.
        self.clear()
