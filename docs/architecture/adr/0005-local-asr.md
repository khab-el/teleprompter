# ADR-0005: Local ASR with sherpa-onnx (Parakeet TDT v2 for English, GigaAM v3 for Russian)

- Status: Accepted
- Date: 2026-12-12
- Validation status: Validated on synthetic audio (benchmarks/reports/asr-*.md); real recordings pending

## Context

Transcription must be local, streaming-capable enough to finalize within ~1.5 s after the end of an
utterance, accurate on technical vocabulary and accented English, and leave memory for a 4B LLM.

## Decision

- Architecture: Silero VAD segments speech; an **offline** model decodes each finished segment
  (`VadOfflineRecognizer`). Optional partials re-decode the in-progress segment every 1 s.
- English (remote): `parakeet-tdt-0.6b-v2` int8.
- Russian (Draft Mode, local): `gigaam-v3-ru` (punctuated) int8 encoder.
- Models are configurable (`ASR_MODELS` registry); the runtime only depends on the
  `SpeechRecognizer` protocol.

## Alternatives (measured, see report)

| Model | WER EN | WER RU | Final p95 | Peak RSS |
|---|---:|---:|---:|---:|
| parakeet-tdt-0.6b-v2 | **0.8%** | — | 1.10 s | 1232 MB |
| parakeet-tdt-0.6b-v3 (multilingual) | 2.3% | 2.3% | 1.08 s | 1043 MB |
| moonshine-base-en | 4.1% | — | 0.95 s | 471 MB |
| gigaam-v4-ru-en | 7.5% | 2.3% | 0.96 s | 508 MB |
| zipformer-en streaming | 22.0% | — | 1.55 s | 282 MB |
| gigaam-v3-ru | — | 2.3% | 0.96 s | 412 MB |
| zipformer-ru streaming small | — | 4.7% | 1.53 s | 344 MB |

- WhisperKit: not benchmarked in Phase 0 (needs the full Xcode toolchain for Core ML model
  compilation and a Swift-side integration); Parakeet already meets accuracy/latency targets.
  Revisit only if real-world audio shows a gap.
- True streaming transducers give earlier partials but were far less accurate here.

## Trade-offs

Parakeet v2 costs ~1.1–1.2 GB RSS. If memory is tight on the target, `parakeet-tdt-0.6b-v3`
covers EN+RU in one model (~1.0 GB) at slightly higher English WER, removing GigaAM (~0.4 GB).
Moonshine base is the low-memory fallback (0.47 GB, 4.1% WER, worse on accents).

## Validation

Measured on M1 Pro with synthetic TTS. 60-minute soak (parakeet v2): 639 utterances, 0 errors,
RSS max 1.21 GB, no growth in the second half. IPC end-to-end (Rishi voice): speech end →
final transcript in Swift p50 0.88 s, p95 1.00 s. Pending: real recordings, noisy calls, base M1.
