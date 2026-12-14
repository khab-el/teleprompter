# ADR-0002: Python AI runtime as a separate child process

- Status: Accepted
- Date: 2026-12-12
- Validation status: Validated (IPC spike: start 0.5 s, crash recovery ~1 s; see benchmarks/reports)

## Context

The ML ecosystem (sherpa-onnx, MLX-LM, Silero VAD, Pydantic) is Python-first. A crash or OOM in
inference must not take down the UI or audio capture.

## Decision

`services/ai-runtime` is a Python 3.12 package started by the app as a child process
(`RuntimeProcess`), supervised by `RuntimeSupervisor` (restart with exponential backoff, max 5
attempts, session replay). The runtime owns no UI and no capture APIs. It exits when its stdin
closes, so it never outlives the app.

## Alternatives

- Embedding Python in the app (PythonKit): one process, but an inference crash kills the UI.
- Rewriting ML in Swift (WhisperKit + mlx-swift): viable later for ASR/LLM, but slows Phase 0 and
  loses the Python tooling for benchmarks and prompts.

## Trade-offs

IPC overhead (measured RTT p95 ≈ 4 ms — negligible); two processes to package (Phase 8).

## Consequences

Packaging must ship a relocatable Python environment (Phase 8). Session state must survive runtime
restarts — the supervisor re-sends `session.start`/`audio.start` with the same session id.

## Validation

`ipc-spike` (debug build, M1 Pro): runtime ready in ~0.5 s; after SIGKILL the supervisor
restarted it and restored the session in 0.98 s; ~1.8 s of audio (9 chunks) was lost during the
crash window and is counted, not silent.
