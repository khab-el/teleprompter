# Benchmark methodology

Goal: choose ASR and LLM models and validate latency/memory targets (SPEC §15) **on the target
class of hardware** with reproducible, local-only measurements. Never fabricate numbers: every
report states what was measured and what is estimated.

## Rules

- All inputs, models and outputs stay on the machine. No benchmark service, no uploads.
- Each model runs in a **separate process** so memory numbers are isolated (RSS after load,
  peak RSS, and MLX peak memory for LLMs).
- One warm-up call is excluded for LLMs (kernel compilation); ASR model load time is reported separately.
- Reports go to `benchmarks/reports/<kind>-<date>.{md,json}` and record machine, macOS and library versions.
- Benchmarks are not unit tests; they are run manually via `scripts/benchmark.sh`.

## Hardware caveat

The Phase 0 numbers were measured on an **Apple M1 Pro, 16 GB** (the machine available). The
primary target is an **M1 (base), 16 GB**. M1 Pro has 8 performance cores vs. 4, a 14/16-core
GPU vs. 7/8, and ~3× the memory bandwidth (200 vs. 68 GB/s), so:

- ASR (CPU-bound, 2 threads) should be close on base M1 (RTF ≪ 1 leaves large headroom).
- LLM token generation is memory-bandwidth bound: expect roughly **2–3× lower tok/s** on base M1.
  LLM latency on the target must be re-measured before Phase 4 sign-off.

## ASR (`benchmarks/asr`)

Dataset (`dataset.json`): 18 English utterances (general, technical, interview, small talk) and
6 Russian utterances (Draft Mode), synthesized locally with macOS `say`:

| Set | Voices / accents | Rates (wpm) |
|---|---|---|
| English | Samantha (US), Daniel (GB), Karen (AU), Moira (IE), Rishi (IN) | 160/200/240 (US), 200 others |
| "Russian-accented English" | Milena (ru-RU voice reading English) | 170 |
| Russian | Milena | 170, 220 |

`generate_audio.py` writes 16 kHz mono WAVs to `benchmarks/audio/generated/` (git-ignored).

Limitations: TTS audio is clean (no room noise, codec artifacts, overlapping speakers, disfluencies).
The ru-voice-reading-English set is a crude proxy for a real Russian accent. Results are an upper
bound. Real recordings are supported via `run_asr_benchmark.py --manifest <file>` (JSON list of
`{"path", "text", "language"}`); keep them outside the repository.

Procedure (`run_asr_benchmark.py`): each utterance gets 0.3 s leading and 1.5 s trailing silence and is
fed through the **production recognizer classes** (`VadOfflineRecognizer`, `StreamingRecognizer`)
in 200 ms chunks, as the macOS client would send it.

Metrics:

- **WER**: word-level Levenshtein after lowercasing, `ё→е`, removing punctuation.
- **RTF**: total recognizer compute time / audio duration.
- **Finalization latency** (simulated real time): audio time from the end of speech (last sample
  above −40 dBFS) to the end of the chunk that produced the final transcript, plus that chunk's
  compute time. It includes the VAD silence wait (600 ms) or streaming endpoint rule (0.8 s) and
  200 ms chunk granularity; it excludes IPC.
- Load time, RSS after load, peak RSS, average CPU %.
- **Soak** (`--soak-minutes 60`): loops the dataset through one recognizer until 60 minutes of
  audio are processed (faster than real time), sampling RSS every audio-minute; reports errors and
  RSS growth in the second half.

## LLM (`benchmarks/llm`)

`eval_cases.json`: 16 curated conversation cases (9 should trigger a response, 7 should not:
status updates, agenda, questions addressed to a named colleague, plain facts, garbled speech) —
6 of them ask about the user's own experience, where facts are not in context — plus 4 Draft Mode
inputs (3 Russian, 1 rough English).

Procedure (`run_llm_benchmark.py`): production prompts from `prompts/`, production parsing
(`parse_suggestion`, `parse_draft`), `MLXProvider` with thinking disabled, temperature 0.3,
max 320 new tokens, each case repeated twice.

Metrics: load time, RSS, MLX peak memory, TTFT, total latency (p50/p95), generation tok/s,
JSON validity rate, `should_respond` precision/recall vs. ground truth, a heuristic
**invented-facts** counter (numbers/quantities in the answer that are absent from the context,
ignoring `[placeholders]`), Draft Mode validity and latency. Sample outputs are included in the
report for manual quality review (naturalness, conciseness, Russian explanation quality).

The invented-facts heuristic does not catch invented non-numeric facts (e.g. "I went hiking");
manual review of the sample outputs is required.

## IPC (`apps/macos/Sources/Spikes/IPCSpike`)

`ipc-spike` launches the runtime exactly as the app does (child process, env token, stdin
lifeline), connects, starts a session and streams audio in real time (20 ms producer buffers →
200 ms chunks). It pings once per second and reports:

- RTT (client monotonic → `runtime.health.ping_timestamp_ns` echo) p50/p95/max,
- chunks produced / received by the runtime / lost / dropped by back-pressure / sequence gaps,
- worst-case time spent in `sendAudio` on the producer thread,
- with `--asr --wav-dir …`: speech-end → `transcript.final` received in Swift (shared clock),
- with `--kill-after S`: SIGKILL of the runtime and time until the session is restored.

## System audio / microphone (`sck-spike`, `mic-spike`)

Manual, because they require macOS privacy permissions and real playback/devices. See
[permissions.md](permissions.md) and the checklist in [phase-0-plan.md](phase-0-plan.md).

### Suggestion pipeline (`run_suggestion_pipeline.py`, `scripts/benchmark.sh suggestions`)

Runs the runtime's real `SuggestionEngine` (gate → LLM → early stop → streaming → validation) on the
same eval cases, with the same warm-up as the runtime (the suggestion prompt is prefilled). Measures
what the user sees, from the moment the final turn reaches the engine: how many turns reach the LLM,
precision/recall of shown suggestions, time to the first streamed words and to the full suggestion,
and for personal questions whether the answer uses `[placeholders]`, is flagged as guessed
(`unverified_personal`) or states guessed facts without a warning. End-to-end latency including ASR
comes from `ipc-spike --asr` (`suggestion_end_to_end_ms_*`).
