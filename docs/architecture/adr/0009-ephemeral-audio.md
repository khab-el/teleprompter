# ADR-0009: Ephemeral audio buffers

- Status: Accepted
- Date: 2026-12-12
- Validation status: Validated by design and tests (no audio write path in the runtime)

## Decision

Audio exists only in bounded in-memory queues and VAD buffers. The runtime has no code path that
writes audio to disk. On `session.stop` queues are cleared and recognizers closed. Logs and metrics
never contain samples or transcript text.

The only audio-writing code is `sck-spike --wav <path>`, an explicit developer opt-in for
verifying capture; it is not part of the app.

## Consequences

Debugging recognition errors requires reproducing with local test audio rather than inspecting
captured sessions.
