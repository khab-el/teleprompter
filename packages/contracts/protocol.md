# Runtime ↔ macOS client protocol (v1)

Transport: WebSocket on `ws://127.0.0.1:<dynamic-port>`.

- The runtime binds **only** to loopback (`RuntimeServer` refuses any other host).
- The macOS app generates a 256-bit random token per runtime process and passes it in the
  `TELEPROMPTER_RUNTIME_TOKEN` environment variable (never argv). The runtime removes it
  from its environment after reading.
- Every connection must send the header `X-Teleprompter-Token: <token>`; otherwise the
  handshake is rejected with HTTP 401 (constant-time comparison).
- The runtime prints one JSON line on stdout when listening:
  `{"event": "runtime.listening", "protocol_version": 1, "port": 54321}`.
- One active client: a newer authenticated connection replaces the older one (close code 4000).
  Session state lives in the runtime, not the connection, so a reconnect resumes it
  (`runtime.ready.payload.active_session`).
- Size limits: JSON control messages ≤ 64 KiB (`MESSAGE_TOO_LARGE`), binary frames ≤ 44 + 64000 bytes
  (larger frames close the socket with 1009).

## JSON control messages

Every JSON message (both directions) is an envelope:

```json
{
  "protocol_version": 1,
  "event": "session.start",
  "session_id": "6f1c2b7e-3d4a-4f5b-9c8d-0e1f2a3b4c5d",
  "timestamp_ns": 123456789,
  "payload": {},
  "error": {"code": "ASR_MODEL_NOT_FOUND", "message": "…", "recoverable": true}
}
```

- `session_id` and `payload` are optional; `error` is present only on `runtime.error`.
- Unknown top-level fields are rejected (`INVALID_MESSAGE`).
- `timestamp_ns` uses the shared host monotonic clock: `mach_absolute_time` in ns
  (`clock_gettime_nsec_np(CLOCK_UPTIME_RAW)` in Swift, `time.monotonic_ns()` in Python,
  CoreMedia host time for ScreenCaptureKit buffers). Timestamps are therefore directly
  comparable across the two processes for latency measurements.

The authoritative list of events and error codes is [events/registry.json](events/registry.json).
Payload schemas are defined in `services/ai-runtime/src/ai_runtime/contracts/events.py`
(`INBOUND_PAYLOADS`). Fixtures in [fixtures/](fixtures/) are validated by both the Python
and Swift test suites.

### Client → runtime payloads (v1)

| Event | Payload |
|---|---|
| `runtime.ping` | `{"client_timestamp_ns": int}` → answered with `runtime.health` echoing `ping_timestamp_ns` |
| `session.start` | `{"persist_history": bool = false, "persist_transcripts": bool = false, "user_name": str \| null (≤ 80)}`; `session_id` in the envelope (runtime generates one if absent). Transcripts are stored only if both are true. `user_name` lets suggestions keep questions addressed to the user by name ("Eldar, …?") while skipping ones addressed to others |
| `audio.start` / `audio.stop` | `{"source": "local" \| "remote"}` — audio for inactive sources is counted and discarded |
| `draft.submit` | `{"text": str (1–4000)}` |
| `suggestion.regenerate` / `.dismiss` / `.select` | `{"suggestion_id": str \| null}` (currently ignored). `regenerate` asks for a suggestion for the latest remote turn, bypassing the "needs a reply?" gate; `dismiss` cancels a generation in progress; `select` is counted in metrics only |
| `settings.update` | subset of `asr_language`, `llm_model`, `llm_temperature`, `llm_max_tokens`, `persist_history`, `persist_transcripts`, `vad_min_silence_ms`, `user_name` (`""` clears it). Persistence flags and `user_name` apply to the active session immediately |
| `conversation.clear` | empty; clears the active session's turns and summary |
| `history.list` | empty → `history.listed` |
| `history.delete` | `{"session_id": uuid}` → `history.deleted` |
| `history.clear` | empty; deletes all saved sessions → `history.deleted` with `session_id: null` |
| others | empty payload |

`audio.chunk` is never sent as JSON (rejected); audio uses binary frames.

### Runtime → client payloads (implemented)

| Event | Payload |
|---|---|
| `runtime.ready` | `protocol_version`, `pid`, `active_session` |
| `runtime.health` | `uptime_ms`, `rss_bytes`, `cpu_percent`, `session_active`, optional `ping_timestamp_ns` |
| `session.started` / `session.stopped` | `persist_history`, `persist_transcripts` / `stats` per source |
| `audio.status` | `active_sources`, `sources.{local,remote}.{received,processed,dropped,gaps,missing_chunks,out_of_order,queue_size}` |
| `transcript.partial` / `.final` | `source`, `text`, `start_timestamp_ns`, `end_timestamp_ns`, `is_final`, `confidence`, `language`, `emitted_at_ns`; finals also carry `turn_id`. Finals dropped as duplicates/echo are **not** sent |
| `conversation.updated` | `{"kind": "created" \| "updated", "turn": {id, speaker, text, timestamp_ns, end_timestamp_ns, language, revision}, "context": {turns, window_turns, window_tokens, has_summary}}` or `{"kind": "cleared"}`. `updated` means later segments were merged into the turn (`revision` increases); clients replace by `id` and ignore lower revisions |
| `suggestion.generating` | `suggestion_id`, `trigger_turn_id`, `manual`, `partial`. Sent with `partial: null` when generation starts, then repeatedly with `partial: {intent, primary_response}` as the primary response streams in. A new `suggestion_id` supersedes the previous generation (the runtime cancelled it) |
| `suggestion.ready` | `suggestion_id` and `id` (same value), `trigger_turn_id`, `manual`, `kind` (`"new"`, or `"updated"` when it replaces suggestion `replaces` for the same turn), `intent`, `about_user` (the answer depends on facts about the user), `unverified_personal` (`about_user` but the primary response uses no `[placeholders]`: the model guessed the user's facts; the UI must warn), `question`, `russian_explanation`, `primary_response`, `alternative_response`, `buy_time_phrase` (str \| null), `confidence`, `created_at_ns`, `generation_latency_ms`, `end_to_end_latency_ms` (from the end of the utterance; null if unknown). Always validated; raw model output is never sent |
| `suggestion.failed` | `suggestion_id` (null if no generation started), `trigger_turn_id`, `manual`, `reason`: `not_needed` (the model decided no reply is needed), `no_utterance` (regenerate with nothing to answer), `timeout`, `invalid_output`, `llm_error`; `code`: matching error code or null. Not a `runtime.error`; cancelled generations send nothing |
| `history.listed` | `{"sessions": [{id, started_at, ended_at, title, utterance_count}]}` |
| `history.deleted` | `{"session_id": uuid \| null, "deleted": int}` |
| `model.loading` / `model.ready` | `kind` (`"asr"` with `source`, or `"llm"`) |
| `diagnostics.updated` | `metrics` (counters/gauges/histogram summaries; never content) |
| `runtime.error` | `error` object; no stack traces |

Events listed in the registry but not yet produced (`draft.*`, `model.unloaded`) are reserved for
later phases.

## Binary audio frames (client → runtime)

Little-endian, 44-byte header followed by Float32 PCM samples:

| Offset | Size | Field |
|---:|---:|---|
| 0 | 4 | magic `TPA1` |
| 4 | 1 | header version = 1 |
| 5 | 1 | source: 0 = local (microphone), 1 = remote (system audio) |
| 6 | 2 | channels (must be 1) |
| 8 | 4 | sample rate (must be 16000) |
| 12 | 8 | sequence id, monotonically increasing per (session, source), starts at 0 |
| 20 | 8 | timestamp of the first sample, host monotonic ns |
| 28 | 16 | session UUID (RFC 4122 byte order) |
| 44 | n×4 | samples |

The runtime detects gaps (missing sequence ids), duplicates/reordering and session mismatches and
reports them in `audio.status` and metrics. Fixture: [fixtures/audio_frame_v1.bin](fixtures/audio_frame_v1.bin).

## Compatibility rules

1. `protocol_version` changes only for breaking changes; the runtime rejects other versions
   with `UNSUPPORTED_PROTOCOL_VERSION` (non-recoverable) and the client rejects unknown versions.
2. Adding an event, an optional payload field or an error code is non-breaking. Clients ignore
   unknown runtime events and keep unknown error codes as strings.
3. Removing or renaming events/fields/error codes, or changing the binary header, is breaking.
   The binary header has its own version byte.
4. Every change updates `events/registry.json` and fixtures; both test suites must pass.
