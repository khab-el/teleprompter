# AI Teleprompter

A local-first macOS assistant for English conversations: it listens to the other participants
(system audio), transcribes them locally, and — from Phase 4 on — suggests natural English answers
with Russian explanations in a floating overlay. Draft Mode turns your Russian thoughts into
natural English. Nothing leaves the machine.

**Status: Phase 0 (technical spike) complete.** See [docs/phase-0-report.md](docs/phase-0-report.md).
Implemented: runtime ↔ app IPC, local ASR pipeline, audio capture code, overlay skeleton,
benchmarks. Not yet implemented: suggestions, Draft Mode generation UI, history, settings UI.

## Quick start (development)

Requirements: Apple Silicon Mac, macOS 14+, Command Line Tools (`xcode-select --install`),
[uv](https://docs.astral.sh/uv/).

```bash
scripts/setup.sh                 # Python env + Swift build
scripts/download_models.sh       # ~5 GB of local ASR/LLM models
cd apps/macos && make test       # Swift tests
cd services/ai-runtime && uv run pytest -q

# End-to-end IPC + ASR check without any permissions (uses locally synthesized audio):
python3 benchmarks/asr/generate_audio.py
cd apps/macos && .build/debug/ipc-spike --seconds 60 --asr \
  --wav-dir ../../benchmarks/audio/generated/english/Samantha-200

# The app (menu bar "TP" + overlay):
scripts/build_app.sh && open dist/AITeleprompter.app
```

Docs: [architecture](docs/architecture/overview.md) · [ADRs](docs/architecture/adr) ·
[protocol](packages/contracts/protocol.md) · [development](docs/development.md) ·
[permissions](docs/permissions.md) · [benchmarking](docs/benchmarking.md) ·
[troubleshooting](docs/troubleshooting.md) · [agents](AGENTS.md) · [spec](SPEC.md)
