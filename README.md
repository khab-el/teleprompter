# AI Teleprompter

A local-first macOS assistant for English conversations: it listens to the other participants
(system audio), transcribes them locally, and suggests natural English answers with Russian
explanations in a floating overlay. Draft Mode turns your Russian thoughts into
natural English. Nothing leaves the machine.

**Status: Phases 0, 3 and 4 complete.** See [phase-0-report](docs/phase-0-report.md),
[phase-3-report](docs/phase-3-report.md) and [phase-4-report](docs/phase-4-report.md).
Implemented: runtime ↔ app IPC, local ASR, conversation turns with dedup and context summary,
opt-in local history, overlay with live transcript, reply suggestions (local Qwen3-4B).
Not yet implemented: Draft Mode generation UI, settings/history screens. Speech from the other
side is recognized in English only.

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

The overlay's **CONVERSATION** section shows the full transcript. Scroll up to read earlier
turns, including in Compact Mode. After **Start / Stop Session** stops listening, the transcript
stays in the window until you start a new session, choose **Clear Conversation**, or quit the app.
Viewing the transcript in the window does not require saving history to disk.

When someone asks you a question, **SUGGESTED RESPONSE** shows a reply you can say, its meaning
in Russian (СМЫСЛ), an alternative and a phrase to buy time. The reply streams in about a second
after the question ends; the full suggestion takes 3–5 s. `[Brackets]` mark details only you know
(fill them in while speaking). Shortcuts: ⌥↩ suggest a reply now (also for statements),
⌥↑/⌥↓ previous/next suggestion, ⌥⎋ dismiss (hides the overlay when nothing is shown), ⌥Space
show/hide the overlay. Set **TP → Your Name…** so that questions addressed
to you by name still get a suggestion (questions addressed to other people by name are skipped).
The language model loads in about 8 s when the first session starts.

**TP → Settings…** (⌘,) changes the global shortcuts, overlay opacity and compact mode. The dots in
the overlay header show RT (runtime), ASR, LLM and AUD (system audio) status — hover for details;
the menu-bar title shows `TP ●` while listening.

## Share a beta build

On an Apple Silicon Mac, run `scripts/build_distribution.sh`. It creates
`dist/AITeleprompter-beta-apple-silicon.zip` (~21 MB), containing the complete app, its standalone
`uv` installer and the Python runtime source. The friend opens the app in Finder; the first launch
installs a managed Python 3.12 environment and downloads only the required ASR and Qwen3-4B models into
`~/Library/Application Support/AITeleprompter` (several GB). See [the included beta instructions](docs/distribution-beta.txt).

This is an unsigned, unnotarized beta. On first open, Control-click the app and choose **Open**;
macOS will show its developer warning. Ordinary distribution without this warning requires an
Apple Developer ID Application certificate and notarization.

Docs: [architecture](docs/architecture/overview.md) · [ADRs](docs/architecture/adr) ·
[protocol](packages/contracts/protocol.md) · [development](docs/development.md) ·
[permissions](docs/permissions.md) · [benchmarking](docs/benchmarking.md) ·
[troubleshooting](docs/troubleshooting.md) · [agents](AGENTS.md) · [spec](SPEC.md)
