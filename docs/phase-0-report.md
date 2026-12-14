# Phase 0 report — technical spike

Date: 2026-12-12/13. Machine: **Apple M1 Pro, 16 GB, macOS 26.7** (the target is a base M1 16 GB —
see "Compatibility issues"). All numbers below are **measured** unless marked *estimate*.
Raw reports: [benchmarks/reports](../benchmarks/reports).

## What was implemented

| Area | Implementation |
|---|---|
| Repository | Monorepo per SPEC §17 (`apps/macos`, `services/ai-runtime`, `packages/contracts`, `prompts`, `benchmarks`, `docs`, `scripts`), AGENTS.md, README |
| Contracts | Versioned JSON envelope + 44-byte binary audio frame; event registry and fixtures shared by Python and Swift tests ([protocol.md](../packages/contracts/protocol.md)) |
| Python runtime | Loopback-only, token-authenticated WebSocket server; message validation and size limits; sessions; per-source bounded queues (drop-oldest, counted); sequence gap/reorder detection; Silero VAD + sherpa-onnx ASR (`SpeechRecognizer` protocol, VAD-segmented offline and streaming implementations); MLX LLM provider with timeouts, cancellation and **prefix KV-cache reuse**; Pydantic validation of LLM output; prompts in `prompts/`; health/diagnostics/metrics without content; JSON logs |
| Swift core | Host clock shared with Python; canonical converter (→16 kHz mono Float32); `AudioChunker` (200 ms, sequence, timestamps, discontinuity handling); `SystemAudioCapture` (ScreenCaptureKit audio-only, restart with backoff, output-device listener); `MicrophoneCapture` (AVAudioEngine, config-change restart); `RuntimeProcess` (child process, env token, stdin lifeline); `RuntimeClient` (bounded audio window); `RuntimeSupervisor` (crash restart + session replay); `AppStateMachine` (SPEC §3.5 states) |
| macOS app | Menu-bar accessory with non-activating `NSPanel` overlay (SwiftUI), live transcript, global shortcuts (Carbon), pause, Draft Mode microphone capture, opacity/compact, frame autosave, `sharingType = .none`; `.app` bundling with ad-hoc signing |
| Spikes | `sck-spike`, `mic-spike`, `ipc-spike` (synthetic / WAV / live system audio, crash injection) |
| Benchmarks | ASR (7 models, 156 utterances, 60-min soak), LLM (3 models, 16 conversation + 4 draft cases, with/without prefix cache), IPC |
| Docs | ADR template + 12 ADRs, benchmark methodology, architecture overview, development, permissions, troubleshooting, phase-0 plan |

## What was tested

- Python: **53 tests** (contracts vs shared fixtures, invalid messages/frames, queue back-pressure,
  sequence tracking, timestamp re-anchoring, LLM output parsing, prompt construction, prefix-cache
  logic, WebSocket auth 401, loopback-only bind, end-to-end audio → transcript, error handling
  without disconnect, paused sources, reconnect preserving the session). `ruff` clean.
- Swift: **15 tests** (event registry and fixtures, byte-exact audio frame, envelope encoding,
  chunker sequencing/timestamps/discontinuities, state machine transitions). Builds with no warnings.
- Manual/automated runs on this Mac: SCK capture of local playback, SCK restarts, 16 kHz SCK mode,
  built-in microphone, IPC real-time streaming, runtime SIGKILL recovery, live SCK → ASR, app launch
  and clean shutdown (runtime exits with the app).

## Benchmark results (measured)

### ASR — [asr-2026-12-13.md](../benchmarks/reports/asr-2026-12-13.md) (synthetic TTS audio)

| Model | WER EN | WER RU | WER ru-accented EN | Final p95 | Peak RSS | RTF |
|---|---:|---:|---:|---:|---:|---:|
| **parakeet-tdt-0.6b-v2** | **0.8%** | — | **4.1%** | 1.10 s | 1232 MB | 0.041 |
| parakeet-tdt-0.6b-v3 | 2.3% | 2.3% | 12.8% | 1.08 s | 1043 MB | 0.039 |
| moonshine-base-en | 4.1% | — | 22.2% | 0.95 s | 471 MB | 0.022 |
| gigaam-v4-ru-en | 7.5% | 2.3% | — | 0.96 s | 508 MB | 0.022 |
| **gigaam-v3-ru** | — | **2.3%** | — | 0.96 s | 412 MB | 0.029 |
| zipformer-en streaming | 22.0% | — | 46.1% | 1.55 s | 282 MB | 0.040 |
| zipformer-ru streaming small | — | 4.7% | — | 1.53 s | 344 MB | 0.024 |

Soak ([asr-soak-2026-12-13.json](../benchmarks/reports/asr-soak-2026-12-13.json)): parakeet v2,
60.1 min of audio (accelerated, 139 s wall), 639 utterances, **0 errors**, RSS max 1209 MB,
second-half growth −117 MB (no leak).

### LLM — [llm-2026-12-13-prefix-cache.md](../benchmarks/reports/llm-2026-12-13-prefix-cache.md), baseline: [llm-2026-12-13-baseline.md](../benchmarks/reports/llm-2026-12-13-baseline.md)

| Model | Prefix cache | TTFT p95 | Primary ready p95 | Total p95 | tok/s | Peak MLX | JSON valid | Precision / Recall | Invented numbers |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Qwen3-4B-4bit** | off | 2657 ms | — | 5571 ms | 54 | 3.0 GB | 100% | 92% / 100% | 0 |
| **Qwen3-4B-4bit** | **on** | **321 ms** | **1693 ms** | 4192 ms | 53 | 3.1 GB | 100% | 92% / 100% | 0 |
| Qwen3-1.7B-4bit | on | 111 ms | 544 ms | 1343 ms | 114 | 1.8 GB | 100% | 76% / 86% | 2 |
| Qwen3-4B-Instruct-2507-4bit | on | 253 ms | 1714 ms | 3988 ms | 55 | 3.0 GB | 94% | 92% / 100% | 4 |

Draft Mode (4B, prefix cache): 100% valid, p95 3.0 s; outputs natural (see report samples).

### IPC — reports `ipc-*.json`

| Run | Result |
|---|---|
| 60 s synthetic, no ASR | 300/300 chunks, 0 gaps, RTT p50 1.8 ms / p95 4.1 ms |
| 120 s WAV loop + ASR (Rishi, en-IN) | 600/600 chunks, 22 transcripts, speech end → final in Swift **p50 0.88 s / p95 1.00 s** |
| 75 s **live system audio (SCK)** + ASR | 393/393 chunks, 13 transcripts, **p50 0.94 s / p95 1.25 s** |
| SIGKILL of runtime at 20 s | restarted + session restored in **0.98 s**; 9 chunks (~1.8 s audio) lost, all counted |
| 30 min WAV loop + ASR (Samantha, en-US) | **9000/9000 chunks, 0 gaps, 0 errors, 0 reconnects, 354 transcripts**; RTT p50 2.0 ms / p95 9.6 ms / max 195 ms; final latency p50 0.93 s / p95 2.75 s — see note |

Note on the 30-minute run: the Mac (on battery) went through system sleep / DarkWake cycles during
the run (confirmed in `pmset -g log`), and Swift builds/tests ran concurrently for part of it. The
monotonic clock pauses during sleep, so the run covered 30 min of *awake* time. Stability and loss
results are valid (and show the connection survives sleep cycles); the latency tails (p95 2.75 s,
85 ms worst `sendAudio`, runtime RSS paged down from 896 to 182 MB) are **not representative** —
rerun on an idle machine on AC power (`caffeinate -i scripts/benchmark.sh ipc`).

Producer-thread `sendAudio` cost: ≤ 0.5 ms typical after moving frame encoding off the capture thread
(it was 5.5 ms with per-sample encoding); 3 ms outliers observed on the SCK callback queue.

## Memory usage (measured, separate processes)

| Component | Memory |
|---|---|
| Runtime idle (Python, no models) | ~35–46 MB RSS |
| + parakeet v2 (remote ASR) | +~1.1–1.2 GB RSS |
| + GigaAM v3 (Draft ASR) | +~0.4 GB RSS |
| + Qwen3-4B-4bit | ~3.0–3.1 GB MLX peak (Metal memory, not in RSS) |
| macOS app idle | ~52 MB RSS |
| **Estimated total** (*estimate*: sum of separately measured parts) | **~4.7 GB** — within the 10 GB target |

## Latency (measured vs SPEC §15 targets, M1 Pro)

| Metric | Target | Measured |
|---|---:|---:|
| ASR finalization p95 after utterance end | ≤ 1.5 s | 1.00 s (WAV), 1.25 s (live SCK) incl. IPC |
| LLM generation p95 | ≤ 2 s | 4.2 s full JSON; **1.7 s until the primary response is complete** |
| End-to-end suggestion p95 | ≤ 4 s | *estimate* 1.25 s + 1.7 s ≈ **3.0 s** to primary response with streaming; ~5.5 s to full JSON |

## Compatibility issues found

- **Hardware**: measurements are on M1 Pro, not base M1. LLM decoding is memory-bandwidth bound
  (M1 ≈ 68 GB/s vs 200 GB/s) → *estimate* 2–3× slower generation on the target. Must be re-measured.
- **Xcode license** not accepted on this machine: the project builds and tests with Command Line
  Tools only (SwiftPM + Makefile flags for Swift Testing).
- **ScreenCaptureKit**: video cannot be fully disabled (configured 2×2 px @ 1 fps, no video output).
  SCK delivers 16 kHz mono natively. Permission is "Screen & System Audio Recording".
- **Hugging Face API rate limiting (429)**: the download script fetches pinned `resolve/` URLs instead.
- **Python**: dataclasses with `slots=True` expose member descriptors as class attributes — caused a
  real bug in CLI defaults (found by the live IPC run, fixed, test added).
- **Qwen3**: models sometimes omit `confidence`; made optional. Thinking mode must be disabled.
- **WhisperKit** not evaluated (needs the full Xcode toolchain for Core ML compilation); Parakeet
  already meets targets.

## Recommendations

- **Production ASR**: `parakeet-tdt-0.6b-v2` (English, remote) + `gigaam-v3-ru` (Russian, Draft Mode),
  VAD-segmented offline decoding. Low-memory fallback: `parakeet-tdt-0.6b-v3` for both languages.
- **Production LLM**: `Qwen3-4B-4bit` via MLX-LM, thinking off, temperature 0.3, prefix KV-cache reuse,
  **stream `primary_response` to the overlay**. Fallback: `Qwen3-1.7B-4bit` (faster, more false
  positives, sometimes invents facts).

## Updated architecture decisions

ADR-0001…0012 written; key updates from measurements: ADR-0005 (ASR choice with table), ADR-0006
(LLM choice, prefix cache, streaming requirement), ADR-0007 (IPC validated), ADR-0003/0004
(partially validated), ADR-0012 (memory budget).

## Remaining risks

1. LLM latency on base M1 (unmeasured) — may push primary-ready beyond 3 s.
2. Overlay focus behavior and exclusion from screen sharing in Zoom/Meet/Teams — unverified.
3. SCK with Bluetooth HFP, output-device switches and real conferencing apps — unverified.
4. ASR accuracy on real calls (noise, codecs, overlapping speech, real Russian accents) — only TTS tested.
5. Addressee detection: all models answered a question addressed to "Anna" (false positive).
6. Echo of the user's voice into system audio when using speakers (ADR-0011).
7. Combined memory of ASR + LLM in one process not yet measured under load.
9. 30-minute latency tails need a clean rerun (the run was disturbed by system sleep and concurrent builds).
8. Packaging a relocatable Python runtime (Phase 8).

## Next implementation tasks

See [phase-0-plan.md](phase-0-plan.md#updated-implementation-plan-after-phase-0): manual checklist
(conferencing apps, devices, screen sharing), base-M1 LLM measurement, then Phase 3 (context,
aggregation, ASR preload, persistence off by default) and Phase 4 (streamed suggestions with
prefix cache, heuristic pre-filter, cancellation/debounce, prompt iteration on the eval set).
