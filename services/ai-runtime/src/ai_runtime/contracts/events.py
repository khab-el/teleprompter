"""Versioned JSON control-event contract shared with the macOS client.

The canonical description lives in packages/contracts/protocol.md; shared
fixtures in packages/contracts/fixtures are validated by both Python and Swift
tests to keep the two implementations synchronized.
"""

from __future__ import annotations

import time
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

PROTOCOL_VERSION = 1
MAX_CONTROL_MESSAGE_BYTES = 64 * 1024


class ClientEvent(StrEnum):
    RUNTIME_START = "runtime.start"
    RUNTIME_STOP = "runtime.stop"
    RUNTIME_PING = "runtime.ping"
    SESSION_START = "session.start"
    SESSION_STOP = "session.stop"
    AUDIO_START = "audio.start"
    AUDIO_STOP = "audio.stop"
    AUDIO_CHUNK = "audio.chunk"
    DRAFT_START = "draft.start"
    DRAFT_STOP = "draft.stop"
    DRAFT_SUBMIT = "draft.submit"
    DRAFT_REGENERATE = "draft.regenerate"
    SUGGESTION_REGENERATE = "suggestion.regenerate"
    SUGGESTION_DISMISS = "suggestion.dismiss"
    SUGGESTION_SELECT = "suggestion.select"
    SETTINGS_UPDATE = "settings.update"
    CONVERSATION_CLEAR = "conversation.clear"
    HISTORY_LIST = "history.list"
    HISTORY_DELETE = "history.delete"
    HISTORY_CLEAR = "history.clear"


class RuntimeEvent(StrEnum):
    RUNTIME_READY = "runtime.ready"
    RUNTIME_ERROR = "runtime.error"
    RUNTIME_HEALTH = "runtime.health"
    SESSION_STARTED = "session.started"
    SESSION_STOPPED = "session.stopped"
    AUDIO_STATUS = "audio.status"
    TRANSCRIPT_PARTIAL = "transcript.partial"
    TRANSCRIPT_FINAL = "transcript.final"
    CONVERSATION_UPDATED = "conversation.updated"
    SUGGESTION_GENERATING = "suggestion.generating"
    SUGGESTION_READY = "suggestion.ready"
    SUGGESTION_FAILED = "suggestion.failed"
    DRAFT_GENERATING = "draft.generating"
    DRAFT_READY = "draft.ready"
    DRAFT_FAILED = "draft.failed"
    MODEL_LOADING = "model.loading"
    MODEL_READY = "model.ready"
    MODEL_UNLOADED = "model.unloaded"
    DIAGNOSTICS_UPDATED = "diagnostics.updated"
    HISTORY_LISTED = "history.listed"
    HISTORY_DELETED = "history.deleted"


class ErrorCode(StrEnum):
    """Stable error codes. Never rename; only add."""

    INVALID_MESSAGE = "INVALID_MESSAGE"
    UNSUPPORTED_PROTOCOL_VERSION = "UNSUPPORTED_PROTOCOL_VERSION"
    UNKNOWN_EVENT = "UNKNOWN_EVENT"
    MESSAGE_TOO_LARGE = "MESSAGE_TOO_LARGE"
    INVALID_AUDIO_FRAME = "INVALID_AUDIO_FRAME"
    NO_ACTIVE_SESSION = "NO_ACTIVE_SESSION"
    SESSION_MISMATCH = "SESSION_MISMATCH"
    AUDIO_SEQUENCE_GAP = "AUDIO_SEQUENCE_GAP"
    AUDIO_QUEUE_OVERFLOW = "AUDIO_QUEUE_OVERFLOW"
    ASR_MODEL_NOT_FOUND = "ASR_MODEL_NOT_FOUND"
    ASR_FAILURE = "ASR_FAILURE"
    VAD_MODEL_NOT_FOUND = "VAD_MODEL_NOT_FOUND"
    LLM_MODEL_NOT_FOUND = "LLM_MODEL_NOT_FOUND"
    LLM_FAILURE = "LLM_FAILURE"
    LLM_TIMEOUT = "LLM_TIMEOUT"
    INVALID_MODEL_OUTPUT = "INVALID_MODEL_OUTPUT"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    HISTORY_UNAVAILABLE = "HISTORY_UNAVAILABLE"


class ErrorInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ErrorCode
    message: str
    recoverable: bool


class Envelope(BaseModel):
    """Common shape of every JSON control message in both directions."""

    model_config = ConfigDict(extra="forbid")

    protocol_version: int
    event: str
    session_id: UUID | None = None
    timestamp_ns: int = Field(ge=0)
    payload: dict[str, Any] = Field(default_factory=dict)
    error: ErrorInfo | None = None


# Inbound payload schemas. Events not listed here must have an empty payload.
class SessionStartPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persist_history: bool = False
    persist_transcripts: bool = False
    # Lets suggestions tell questions addressed to the user by name from ones addressed to others.
    user_name: str | None = Field(default=None, max_length=80)


class AudioControlPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["local", "remote"]


class DraftSubmitPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)


class SuggestionRefPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggestion_id: str | None = None


class PingPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_timestamp_ns: int = Field(ge=0)


class SettingsUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asr_language: Literal["en", "ru", "auto"] | None = None
    llm_model: str | None = None
    llm_temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    llm_max_tokens: int | None = Field(default=None, ge=16, le=2048)
    persist_history: bool | None = None
    persist_transcripts: bool | None = None
    vad_min_silence_ms: int | None = Field(default=None, ge=100, le=5000)
    user_name: str | None = Field(default=None, max_length=80)


class HistoryDeletePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID


class EmptyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")


INBOUND_PAYLOADS: dict[ClientEvent, type[BaseModel]] = {
    ClientEvent.SESSION_START: SessionStartPayload,
    ClientEvent.AUDIO_START: AudioControlPayload,
    ClientEvent.AUDIO_STOP: AudioControlPayload,
    ClientEvent.DRAFT_SUBMIT: DraftSubmitPayload,
    ClientEvent.SUGGESTION_REGENERATE: SuggestionRefPayload,
    ClientEvent.SUGGESTION_DISMISS: SuggestionRefPayload,
    ClientEvent.SUGGESTION_SELECT: SuggestionRefPayload,
    ClientEvent.RUNTIME_PING: PingPayload,
    ClientEvent.SETTINGS_UPDATE: SettingsUpdatePayload,
    ClientEvent.HISTORY_DELETE: HistoryDeletePayload,
}


class ProtocolError(Exception):
    def __init__(self, code: ErrorCode, message: str, recoverable: bool = True) -> None:
        super().__init__(message)
        self.info = ErrorInfo(code=code, message=message, recoverable=recoverable)


class InboundMessage(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    envelope: Envelope
    event: ClientEvent
    payload: BaseModel


def parse_inbound(raw: str | bytes) -> InboundMessage:
    """Validate a client JSON message. Raises ProtocolError on any violation."""
    if len(raw) > MAX_CONTROL_MESSAGE_BYTES:
        raise ProtocolError(ErrorCode.MESSAGE_TOO_LARGE, "Control message exceeds size limit")
    try:
        envelope = Envelope.model_validate_json(raw)
    except ValidationError as exc:
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, _summarize(exc)) from None
    if envelope.protocol_version != PROTOCOL_VERSION:
        raise ProtocolError(
            ErrorCode.UNSUPPORTED_PROTOCOL_VERSION,
            f"Unsupported protocol version {envelope.protocol_version}; expected {PROTOCOL_VERSION}",
            recoverable=False,
        )
    try:
        event = ClientEvent(envelope.event)
    except ValueError:
        raise ProtocolError(ErrorCode.UNKNOWN_EVENT, f"Unknown event '{envelope.event}'") from None
    if event is ClientEvent.AUDIO_CHUNK:
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, "audio.chunk must be sent as a binary frame")
    payload_model = INBOUND_PAYLOADS.get(event, EmptyPayload)
    try:
        payload = payload_model.model_validate(envelope.payload)
    except ValidationError as exc:
        raise ProtocolError(ErrorCode.INVALID_MESSAGE, _summarize(exc)) from None
    return InboundMessage(envelope=envelope, event=event, payload=payload)


def make_event(
    event: RuntimeEvent,
    session_id: UUID | None = None,
    payload: dict[str, Any] | None = None,
    error: ErrorInfo | None = None,
) -> str:
    return Envelope(
        protocol_version=PROTOCOL_VERSION,
        event=event.value,
        session_id=session_id,
        timestamp_ns=time.monotonic_ns(),
        payload=payload or {},
        error=error,
    ).model_dump_json(exclude_none=True)


def _summarize(exc: ValidationError) -> str:
    # Field locations only; never echo user content back.
    parts = [f"{'.'.join(str(p) for p in e['loc'])}: {e['type']}" for e in exc.errors()[:5]]
    return "Invalid message: " + "; ".join(parts)
