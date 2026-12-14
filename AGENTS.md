# AGENTS.md — guidance for coding agents

Read [SPEC.md](SPEC.md) first. The current phase and its plan are in
[docs/phase-0-plan.md](docs/phase-0-plan.md); results in [docs/phase-0-report.md](docs/phase-0-report.md).

## Repository map

| Path | What |
|---|---|
| `apps/macos` | SwiftPM package: `TeleprompterCore` (contracts, host clock, audio capture, runtime client/supervisor, state machine), `AITeleprompter` app (NSPanel overlay, hotkeys, menu bar), spikes `sck-spike`, `mic-spike`, `ipc-spike` |
| `services/ai-runtime` | Python 3.12 runtime (`src/ai_runtime`): WebSocket server, contracts, audio queues, VAD/ASR (sherpa-onnx), LLM (MLX-LM), conversation (`aggregator`, `context`, `pipeline`, `suggestions`, models/prompts), `persistence` (SQLite history, off by default) |
| `packages/contracts` | Protocol spec, event registry, shared fixtures used by **both** test suites |
| `prompts/` | All LLM prompts. Never inline prompt text in code |
| `benchmarks/` | ASR/LLM benchmark code and datasets; `reports/` holds measured results |
| `docs/` | Architecture overview, ADRs, development, permissions, benchmarking, troubleshooting |
| `scripts/` | `setup.sh`, `download_models.sh`, `benchmark.sh`, `build_app.sh` |

## Commands

```bash
# Python runtime
cd services/ai-runtime
uv sync --all-extras
uv run pytest -q
uv run ruff check . && uv run ruff format --check .

# Swift (Command Line Tools are enough; Xcode license not required)
cd apps/macos
make build
make test          # Swift Testing; Makefile adds the CLT framework/rpath flags

# Models (~5 GB, stored in ~/Library/Application Support/AITeleprompter/models)
scripts/download_models.sh

# Spikes / benchmarks
apps/macos/.build/debug/ipc-spike --seconds 60          # run from inside the repo
scripts/benchmark.sh asr|asr-soak|llm|suggestions|ipc
```

## Rules

- Local-only: no cloud APIs, telemetry or uploads. Never log transcript text, audio or tokens.
- Never write raw audio to disk (the only exception is the explicit `sck-spike --wav` debug flag).
- Do not block audio callbacks or the main thread: capture → `AudioChunker` → `RuntimeClient.sendAudio`
  only enqueues. Runtime receive loop only validates and enqueues.
- Contracts: when adding/changing an event, payload, error code or the binary header, update
  `packages/contracts/protocol.md`, `events/registry.json`, fixtures, `contracts/events.py` **and**
  `Contracts/Events.swift`; both test suites must pass. Follow the compatibility rules in protocol.md.
- Timestamps are host-monotonic nanoseconds (`HostClock.nowNs()` / `time.monotonic_ns()`).
- One LLM loaded at a time; MLX calls only on `MLXProvider`'s dedicated thread.
- Validate all model output with Pydantic (`parse_suggestion`, `parse_draft`); never show raw output.
- Pin dependencies exactly (`pyproject.toml` + `uv.lock`). Justify every new dependency.
- Benchmarks: never fabricate numbers; label estimates; record machine and versions.
- Work incrementally per SPEC §24: plan → small task → tests → docs → report remaining risks.
- Swift code uses language mode 5 with Swift 6 tools; avoid `NSLock.lock()` in async contexts (use `withLock`).
