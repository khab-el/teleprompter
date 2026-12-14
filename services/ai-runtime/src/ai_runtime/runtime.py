"""Transport-agnostic runtime core: sessions, audio queues and ASR processing."""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

import psutil

from ai_runtime.asr.base import SpeechRecognizer, TranscriptEvent
from ai_runtime.audio.queue import BoundedAudioQueue, SequenceTracker
from ai_runtime.config import RuntimeConfig
from ai_runtime.contracts.audio_frame import decode_audio_frame
from ai_runtime.contracts.events import (
    PROTOCOL_VERSION,
    ClientEvent,
    ErrorCode,
    ErrorInfo,
    HistoryDeletePayload,
    InboundMessage,
    PingPayload,
    ProtocolError,
    RuntimeEvent,
    SessionStartPayload,
    SettingsUpdatePayload,
    make_event,
)
from ai_runtime.conversation.aggregator import TranscriptAggregator
from ai_runtime.conversation.context import ConversationContext, LLMSummarizer, Summarizer, TruncatingSummarizer
from ai_runtime.conversation.models import ConversationTurn
from ai_runtime.conversation.pipeline import ConversationPipeline
from ai_runtime.conversation.prompts import suggestion_messages
from ai_runtime.conversation.suggestions import SuggestionEngine
from ai_runtime.diagnostics.metrics import Metrics
from ai_runtime.llm.base import LLMProvider
from ai_runtime.persistence.store import HistoryStore

log = logging.getLogger(__name__)

Source = Literal["local", "remote"]
SOURCES: tuple[Source, ...] = ("local", "remote")
Emit = Callable[[str], Awaitable[None]]


class RecognizerFactory(Protocol):
    def __call__(self, session_id: str, source: Source) -> SpeechRecognizer | None: ...


@dataclass(slots=True)
class SourceStats:
    received: int = 0
    processed: int = 0
    dropped: int = 0
    gaps: int = 0
    missing_chunks: int = 0
    out_of_order: int = 0


class Session:
    def __init__(
        self, session_id: UUID, config: RuntimeConfig, metrics: Metrics, pipeline: ConversationPipeline
    ) -> None:
        self.id = session_id
        self.pipeline = pipeline
        self.started_ns = time.monotonic_ns()
        self.active_sources: set[Source] = set()
        self.queues = {s: BoundedAudioQueue(s, config.audio_queue_max_chunks, metrics) for s in SOURCES}
        self.trackers = {s: SequenceTracker() for s in SOURCES}
        self.stats = {s: SourceStats() for s in SOURCES}
        self.recognizers: dict[Source, asyncio.Task[SpeechRecognizer | None]] = {}
        self.tasks: list[asyncio.Task[None]] = []
        self.suggestions: SuggestionEngine | None = None


class Runtime:
    def __init__(
        self,
        config: RuntimeConfig | None = None,
        recognizer_factory: RecognizerFactory | None = None,
        metrics: Metrics | None = None,
        history_store: HistoryStore | None = None,
        llm_provider: LLMProvider | None = None,
    ) -> None:
        self.config = config or RuntimeConfig()
        self.metrics = metrics or Metrics()
        self._recognizer_factory = recognizer_factory or SherpaRecognizerFactory(self.config, self.metrics)
        # The store opens its database lazily, on first use.
        self.history = history_store or HistoryStore(self.config.history_db)
        self._llm = llm_provider
        self._llm_warm = llm_provider is not None
        self._llm_preload: asyncio.Task[None] | None = None
        self.settings: dict[str, Any] = {"persist_history": False, "persist_transcripts": False, "user_name": None}
        self._emit: Emit | None = None
        self.session: Session | None = None
        self._started_ns = time.monotonic_ns()
        self._process = psutil.Process(os.getpid())
        self._background: list[asyncio.Task[None]] = []
        self.shutdown_requested = asyncio.Event()

    # ---- connection lifecycle -------------------------------------------------

    async def attach(self, emit: Emit) -> None:
        """Attach a (re)connected client. Session state survives reconnects."""
        self._emit = emit
        await self.send(
            RuntimeEvent.RUNTIME_READY,
            session_id=self.session.id if self.session else None,
            payload={
                "protocol_version": PROTOCOL_VERSION,
                "pid": os.getpid(),
                "active_session": str(self.session.id) if self.session else None,
            },
        )
        if not self._background:
            self._background = [
                asyncio.create_task(self._audio_status_loop(), name="audio-status"),
                asyncio.create_task(self._health_loop(), name="health"),
            ]

    def detach(self, emit: Emit) -> None:
        if self._emit is emit:
            self._emit = None

    async def send(
        self,
        event: RuntimeEvent,
        *,
        session_id: UUID | None = None,
        payload: dict[str, Any] | None = None,
        error: ErrorInfo | None = None,
    ) -> None:
        emit = self._emit
        if emit is None:
            return
        try:
            await emit(make_event(event, session_id=session_id, payload=payload, error=error))
        except Exception:  # noqa: BLE001 - client disconnects are routine
            log.info("emit failed; client likely disconnected", extra={"fields": {"event": event.value}})

    async def send_error(self, code: ErrorCode, message: str, recoverable: bool = True) -> None:
        self.metrics.inc("runtime_errors_total", code=code.value)
        await self.send(
            RuntimeEvent.RUNTIME_ERROR,
            session_id=self.session.id if self.session else None,
            error=ErrorInfo(code=code, message=message, recoverable=recoverable),
        )

    # ---- inbound --------------------------------------------------------------

    async def handle_control(self, message: InboundMessage) -> None:
        event = message.event
        if event is ClientEvent.RUNTIME_START:
            if self._emit is not None:
                await self.attach(self._emit)
        elif event is ClientEvent.RUNTIME_STOP:
            await self.stop_session()
            self.shutdown_requested.set()
        elif event is ClientEvent.RUNTIME_PING:
            assert isinstance(message.payload, PingPayload)
            await self.send_health(ping_timestamp_ns=message.payload.client_timestamp_ns)
        elif event is ClientEvent.SESSION_START:
            assert isinstance(message.payload, SessionStartPayload)
            await self.start_session(
                message.envelope.session_id,
                message.payload.persist_history,
                message.payload.persist_transcripts,
                user_name=message.payload.user_name,
            )
        elif event is ClientEvent.SESSION_STOP:
            await self.stop_session()
        elif event in (ClientEvent.AUDIO_START, ClientEvent.AUDIO_STOP):
            await self._audio_control(event, message.payload.source)  # type: ignore[attr-defined]
        elif event is ClientEvent.CONVERSATION_CLEAR:
            await self.clear_conversation()
        elif event in (
            ClientEvent.SUGGESTION_REGENERATE,
            ClientEvent.SUGGESTION_DISMISS,
            ClientEvent.SUGGESTION_SELECT,
        ):
            await self._suggestion_command(event)
        elif event is ClientEvent.SETTINGS_UPDATE:
            assert isinstance(message.payload, SettingsUpdatePayload)
            await self.update_settings(message.payload)
        elif event in (ClientEvent.HISTORY_LIST, ClientEvent.HISTORY_DELETE, ClientEvent.HISTORY_CLEAR):
            await self._history_command(event, message.payload)
        else:
            await self.send_error(
                ErrorCode.UNKNOWN_EVENT, f"Event '{event.value}' is not implemented in this runtime build"
            )

    def handle_audio_frame(self, frame: bytes) -> None:
        """Hot path. Must never await ASR/LLM or disk; only validates and enqueues."""
        chunk = decode_audio_frame(frame)
        session = self.session
        if session is None:
            raise ProtocolError(ErrorCode.NO_ACTIVE_SESSION, "Audio received without an active session")
        if chunk.session_id != str(session.id):
            raise ProtocolError(ErrorCode.SESSION_MISMATCH, "Audio frame belongs to a different session")
        stats = session.stats[chunk.source]
        stats.received += 1
        self.metrics.inc("audio_chunks_total", source=chunk.source)
        check = session.trackers[chunk.source].check(chunk.sequence_id)
        if check.duplicate_or_reordered:
            stats.out_of_order += 1
            self.metrics.inc("audio_chunks_out_of_order_total", source=chunk.source)
            return
        if check.missing:
            stats.gaps += 1
            stats.missing_chunks += check.missing
            self.metrics.inc("audio_chunks_missing_total", check.missing, source=chunk.source)
        if chunk.source not in session.active_sources:
            # Audio for a paused/stopped source is discarded but still counted.
            stats.dropped += 1
            self.metrics.inc("audio_chunks_dropped_total", source=chunk.source, reason="inactive")
            return
        if not session.queues[chunk.source].put_nowait(chunk):
            stats.dropped += 1

    # ---- sessions -------------------------------------------------------------

    async def start_session(
        self,
        session_id: UUID | None,
        persist_history: bool = False,
        persist_transcripts: bool = False,
        user_name: str | None = None,
    ) -> None:
        if self.session is not None:
            await self.stop_session()
        sid = session_id or uuid.uuid4()
        self.settings.update(
            persist_history=persist_history, persist_transcripts=persist_transcripts, user_name=user_name
        )
        pipeline = ConversationPipeline(
            str(sid),
            TranscriptAggregator(self.config.aggregator),
            ConversationContext(self.config.context, summarizer=self._make_summarizer()),
            self.metrics,
            store=self.history,
            persist_history=persist_history,
            persist_transcripts=persist_transcripts,
        )
        try:
            await pipeline.start()
        except Exception:  # noqa: BLE001
            log.exception("history unavailable; continuing without persistence")
            await self.send_error(ErrorCode.HISTORY_UNAVAILABLE, "Session history could not be opened")
            await pipeline.set_persistence(False, False)
        session = Session(sid, self.config, self.metrics, pipeline)
        self.session = session
        session.suggestions = await self._make_suggestion_engine(session)
        for source in SOURCES:
            session.tasks.append(asyncio.create_task(self._process_source(session, source), name=f"asr-{source}"))
        await self.send(
            RuntimeEvent.SESSION_STARTED,
            session_id=sid,
            payload={"persist_history": pipeline.persist_history, "persist_transcripts": persist_transcripts},
        )
        # Load ASR now so the first utterance is not delayed by model loading.
        for source in self.config.preload_sources:
            if source in SOURCES:
                self._recognizer_task(session, source)  # type: ignore[arg-type]
        if session.suggestions is not None and not self._llm_warm and self._llm_preload is None:
            self._llm_preload = asyncio.create_task(self._preload_llm(session.suggestions.llm), name="llm-preload")

    async def _make_suggestion_engine(self, session: Session) -> SuggestionEngine | None:
        llm = self._llm_provider()
        if llm is None:
            if self.config.llm_model is not None:
                await self.send_error(
                    ErrorCode.LLM_MODEL_NOT_FOUND,
                    "Language model not found (run scripts/download_models.sh llm); reply suggestions are off",
                )
            return None

        async def emit(event: RuntimeEvent, payload: dict[str, Any]) -> None:
            await self.send(event, session_id=session.id, payload=payload)

        return SuggestionEngine(
            llm,
            session.pipeline.context,
            emit,
            self.metrics,
            self.config.suggestions,
            user_name=self.settings["user_name"],
            before_generate=session.pipeline.cancel_summary,
            on_ready=session.pipeline.save_suggestion,
        )

    async def _preload_llm(self, llm: LLMProvider) -> None:
        """Loads the LLM and prefills the suggestion prompt so the first suggestion is not delayed."""
        try:
            await self.send(RuntimeEvent.MODEL_LOADING, payload={"kind": "llm"})
            load = getattr(llm, "load", None)
            if load is not None:
                await load()
            # Prefilling the real system prompt puts it in the prefix cache (~3 s saved on M1 Pro).
            probe = ConversationTurn(id="warmup", speaker="remote", text="Hello?", timestamp_ns=0, language="en")
            await llm.generate(suggestion_messages([], probe), temperature=0.0, max_tokens=1)
            self._llm_warm = True
            await self.send(RuntimeEvent.MODEL_READY, payload={"kind": "llm"})
        except Exception:  # noqa: BLE001
            log.exception("LLM preload failed")
            await self.send_error(ErrorCode.LLM_FAILURE, "Language model failed to load; reply suggestions are off")
        finally:
            self._llm_preload = None

    async def _suggestion_command(self, event: ClientEvent) -> None:
        session = self.session
        if session is None:
            await self.send_error(ErrorCode.NO_ACTIVE_SESSION, f"{event.value} requires an active session")
            return
        engine = session.suggestions
        if engine is None:
            await self.send_error(ErrorCode.LLM_MODEL_NOT_FOUND, "Reply suggestions are unavailable")
            return
        if event is ClientEvent.SUGGESTION_REGENERATE:
            if not engine.regenerate():
                await self.send(
                    RuntimeEvent.SUGGESTION_FAILED,
                    session_id=session.id,
                    payload={
                        "suggestion_id": None,
                        "trigger_turn_id": None,
                        "manual": True,
                        "reason": "no_utterance",
                        "code": None,
                    },
                )
        elif event is ClientEvent.SUGGESTION_DISMISS:
            engine.cancel()
            self.metrics.inc("suggestions_dismissed_total")
        else:
            self.metrics.inc("suggestions_selected_total")

    def _make_summarizer(self) -> Summarizer:
        if self.config.summarizer == "llm":
            llm = self._llm_provider()
            if llm is not None:
                return LLMSummarizer(llm)
        return TruncatingSummarizer(self.config.context.max_summary_tokens)

    def _llm_provider(self) -> LLMProvider | None:
        if self._llm is None:
            path = self.config.llm_model_path()
            if path is None or not (path / "config.json").is_file():
                return None
            from ai_runtime.llm.mlx_provider import MLXProvider

            self._llm = MLXProvider(path, timeout_s=self.config.llm_timeout_s)
        return self._llm

    async def clear_conversation(self) -> None:
        session = self.session
        if session is None:
            await self.send_error(ErrorCode.NO_ACTIVE_SESSION, "conversation.clear requires an active session")
            return
        if session.suggestions is not None:
            session.suggestions.reset()
        session.pipeline.clear()
        await self.send(RuntimeEvent.CONVERSATION_UPDATED, session_id=session.id, payload={"kind": "cleared"})

    async def update_settings(self, payload: SettingsUpdatePayload) -> None:
        if payload.persist_history is not None:
            self.settings["persist_history"] = payload.persist_history
        if payload.persist_transcripts is not None:
            self.settings["persist_transcripts"] = payload.persist_transcripts
        if payload.user_name is not None:
            self.settings["user_name"] = payload.user_name or None
            if self.session is not None and self.session.suggestions is not None:
                self.session.suggestions.user_name = self.settings["user_name"]
        if self.session is not None:
            try:
                await self.session.pipeline.set_persistence(payload.persist_history, payload.persist_transcripts)
            except Exception:  # noqa: BLE001
                log.exception("history unavailable")
                await self.send_error(ErrorCode.HISTORY_UNAVAILABLE, "Session history could not be opened")

    async def _history_command(self, event: ClientEvent, payload: Any) -> None:
        try:
            if event is ClientEvent.HISTORY_LIST:
                records = await self.history.list_sessions() if self.history.exists() else []
                await self.send(
                    RuntimeEvent.HISTORY_LISTED,
                    payload={
                        "sessions": [
                            {
                                "id": r.id,
                                "started_at": r.started_at,
                                "ended_at": r.ended_at,
                                "title": r.title,
                                "utterance_count": r.utterance_count,
                            }
                            for r in records
                        ]
                    },
                )
            elif event is ClientEvent.HISTORY_DELETE:
                assert isinstance(payload, HistoryDeletePayload)
                deleted = await self.history.delete_session(str(payload.session_id)) if self.history.exists() else False
                await self.send(
                    RuntimeEvent.HISTORY_DELETED,
                    payload={"session_id": str(payload.session_id), "deleted": int(deleted)},
                )
            else:
                count = await self.history.delete_all() if self.history.exists() else 0
                await self.send(RuntimeEvent.HISTORY_DELETED, payload={"session_id": None, "deleted": count})
        except Exception:  # noqa: BLE001
            log.exception("history command failed")
            await self.send_error(ErrorCode.HISTORY_UNAVAILABLE, "Session history is unavailable")

    async def stop_session(self) -> None:
        session = self.session
        if session is None:
            return
        self.session = None
        for source in SOURCES:
            session.queues[source].close()
        await asyncio.gather(*session.tasks, return_exceptions=True)
        for source, task in session.recognizers.items():
            try:
                recognizer = await task
                if recognizer is None:
                    continue
                for event in await recognizer.flush():
                    await self._emit_transcript(session, event)
                await recognizer.close()
            except Exception:  # noqa: BLE001
                log.exception("recognizer shutdown failed", extra={"fields": {"source": source}})
        for source in SOURCES:
            session.queues[source].clear()
        if session.suggestions is not None:
            await session.suggestions.close()
        await session.pipeline.stop()
        await self.send(
            RuntimeEvent.SESSION_STOPPED,
            session_id=session.id,
            payload={"stats": {s: _stats_dict(session.stats[s]) for s in SOURCES}},
        )

    async def _audio_control(self, event: ClientEvent, source: Source) -> None:
        session = self.session
        if session is None:
            await self.send_error(ErrorCode.NO_ACTIVE_SESSION, "audio control requires an active session")
            return
        if event is ClientEvent.AUDIO_START:
            session.active_sources.add(source)
            session.trackers[source].reset()
        else:
            session.active_sources.discard(source)
            session.queues[source].clear()
        await self._send_audio_status(session)

    def _recognizer_task(self, session: Session, source: Source) -> asyncio.Task[SpeechRecognizer | None]:
        """Single-flight recognizer creation shared by preload and the processing loop."""
        task = session.recognizers.get(source)
        if task is None:
            task = asyncio.create_task(self._create_recognizer(session, source), name=f"asr-load-{source}")
            session.recognizers[source] = task
        return task

    async def _create_recognizer(self, session: Session, source: Source) -> SpeechRecognizer | None:
        recognizer: SpeechRecognizer | None = None
        try:
            await self.send(
                RuntimeEvent.MODEL_LOADING, session_id=session.id, payload={"kind": "asr", "source": source}
            )
            loop = asyncio.get_running_loop()
            recognizer = await loop.run_in_executor(None, self._recognizer_factory, str(session.id), source)
            if recognizer is not None:
                await recognizer.start()
                await self.send(
                    RuntimeEvent.MODEL_READY, session_id=session.id, payload={"kind": "asr", "source": source}
                )
        except FileNotFoundError as exc:
            await self.send_error(ErrorCode.ASR_MODEL_NOT_FOUND, str(exc))
        except Exception:  # noqa: BLE001
            log.exception("ASR initialization failed")
            await self.send_error(ErrorCode.ASR_FAILURE, "Speech recognition failed to initialize")
        return recognizer

    async def _process_source(self, session: Session, source: Source) -> None:
        queue = session.queues[source]
        recognizer: SpeechRecognizer | None = None
        initialized = False
        while True:
            chunk = await queue.get()
            if chunk is None:
                return
            if not initialized:
                recognizer = await self._recognizer_task(session, source)
                initialized = True
            session.stats[source].processed += 1
            self.metrics.inc("audio_chunks_processed_total", source=source)
            if recognizer is None:
                continue
            try:
                events = await recognizer.process_audio(chunk)
            except Exception:  # noqa: BLE001
                log.exception("ASR processing failed", extra={"fields": {"source": source}})
                await self.send_error(ErrorCode.ASR_FAILURE, "Speech recognition failed on an audio chunk")
                continue
            for event in events:
                await self._emit_transcript(session, event)

    async def _emit_transcript(self, session: Session, event: TranscriptEvent) -> None:
        result = None
        if event.is_final:
            result = await session.pipeline.on_transcript(event)
            if result is None:
                return  # duplicate or echo: never shown twice
        payload = {
            "source": event.source,
            "text": event.text,
            "start_timestamp_ns": event.start_timestamp_ns,
            "end_timestamp_ns": event.end_timestamp_ns,
            "is_final": event.is_final,
            "confidence": event.confidence,
            "language": event.language,
            "emitted_at_ns": time.monotonic_ns(),
        }
        if result is not None:
            payload["turn_id"] = result.turn.id
        await self.send(
            RuntimeEvent.TRANSCRIPT_FINAL if event.is_final else RuntimeEvent.TRANSCRIPT_PARTIAL,
            session_id=session.id,
            payload=payload,
        )
        if result is not None:
            window = session.pipeline.context.window()
            await self.send(
                RuntimeEvent.CONVERSATION_UPDATED,
                session_id=session.id,
                payload={
                    "kind": result.kind,
                    "turn": result.turn.model_dump(),
                    "context": {
                        "turns": len(session.pipeline.context.turns),
                        "window_turns": len(window.recent),
                        "window_tokens": window.tokens,
                        "has_summary": window.summary is not None,
                    },
                },
            )
            # Only while the session is live; turns flushed during stop get no new suggestion.
            if session.suggestions is not None and self.session is session:
                session.suggestions.on_turn(result.turn)

    # ---- periodic status ------------------------------------------------------

    async def _send_audio_status(self, session: Session) -> None:
        await self.send(
            RuntimeEvent.AUDIO_STATUS,
            session_id=session.id,
            payload={
                "active_sources": sorted(session.active_sources),
                "sources": {
                    s: {**_stats_dict(session.stats[s]), "queue_size": len(session.queues[s])} for s in SOURCES
                },
            },
        )

    async def _audio_status_loop(self) -> None:
        while True:
            await asyncio.sleep(self.config.audio_status_interval_s)
            if self.session is not None:
                await self._send_audio_status(self.session)

    async def send_health(self, ping_timestamp_ns: int | None = None) -> None:
        mem = self._process.memory_info().rss
        self.metrics.set("runtime_memory_bytes", mem)
        cpu = self._process.cpu_percent(interval=None)
        self.metrics.set("runtime_cpu_usage", cpu)
        payload: dict[str, Any] = {
            "uptime_ms": (time.monotonic_ns() - self._started_ns) // 1_000_000,
            "rss_bytes": mem,
            "cpu_percent": cpu,
            "session_active": self.session is not None,
        }
        if ping_timestamp_ns is not None:
            payload["ping_timestamp_ns"] = ping_timestamp_ns
        await self.send(
            RuntimeEvent.RUNTIME_HEALTH, session_id=self.session.id if self.session else None, payload=payload
        )

    async def _health_loop(self) -> None:
        while True:
            await asyncio.sleep(self.config.health_interval_s)
            await self.send_health()
            await self.send(RuntimeEvent.DIAGNOSTICS_UPDATED, payload={"metrics": self.metrics.snapshot()})

    async def close(self) -> None:
        await self.stop_session()
        if self._llm_preload is not None:
            self._llm_preload.cancel()
            await asyncio.gather(self._llm_preload, return_exceptions=True)
        if self.history.exists():
            await self.history.close()
        close_llm = getattr(self._llm, "close", None)
        if close_llm is not None:
            await close_llm()
        for task in self._background:
            task.cancel()
        await asyncio.gather(*self._background, return_exceptions=True)
        self._background = []


def _stats_dict(stats: SourceStats) -> dict[str, int]:
    return {
        "received": stats.received,
        "processed": stats.processed,
        "dropped": stats.dropped,
        "gaps": stats.gaps,
        "missing_chunks": stats.missing_chunks,
        "out_of_order": stats.out_of_order,
    }


class SherpaRecognizerFactory:
    """Creates sherpa-onnx recognizers lazily; shares loaded models across sessions."""

    def __init__(self, config: RuntimeConfig, metrics: Metrics) -> None:
        self.config = config
        self.metrics = metrics
        self._offline: dict[str, Any] = {}
        self._online: dict[str, Any] = {}
        self._executors = {s: ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"asr-{s}") for s in SOURCES}

    def __call__(self, session_id: str, source: Source) -> SpeechRecognizer | None:
        from ai_runtime.asr.sherpa import (
            ASR_MODELS,
            StreamingRecognizer,
            VadOfflineRecognizer,
            create_offline_recognizer,
            create_online_recognizer,
            create_vad,
        )

        name = self.config.remote_asr_model if source == "remote" else self.config.local_asr_model
        if name is None:
            return None
        spec = ASR_MODELS.get(name)
        if spec is None:
            raise FileNotFoundError(f"Unknown ASR model '{name}'")
        language = self.config.remote_language if source == "remote" else self.config.local_language
        if spec.kind == "online_transducer":
            if name not in self._online:
                self._online[name] = create_online_recognizer(spec, self.config.models_dir, self.config.asr_threads)
            return StreamingRecognizer(
                session_id=session_id,
                source=source,
                online_recognizer=self._online[name],
                language=language,
                metrics=self.metrics,
                executor=self._executors[source],
            )
        if name not in self._offline:
            self._offline[name] = create_offline_recognizer(spec, self.config.models_dir, self.config.asr_threads)
        return VadOfflineRecognizer(
            session_id=session_id,
            source=source,
            offline_recognizer=self._offline[name],
            vad=create_vad(self.config.models_dir, self.config.vad),
            language=language,
            metrics=self.metrics,
            executor=self._executors[source],
            vad_config=self.config.vad,
            partial_interval_ms=self.config.partial_interval_ms,
        )
