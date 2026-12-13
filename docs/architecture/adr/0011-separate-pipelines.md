# ADR-0011: Separate conversation and Draft Mode pipelines

- Status: Accepted
- Date: 2026-12-12
- Validation status: Partially validated (separate sources, queues and recognizers per source)

## Decision

`remote` (system audio) feeds the conversation pipeline (English ASR → context → intent →
suggestions). `local` (microphone) feeds Draft Mode (Russian/English ASR → draft generation).
Each source has its own sequence numbering, bounded queue, VAD and recognizer, and can be
started/paused independently (`audio.start`/`audio.stop`). Streams are never mixed.

## Consequences

The user's own voice can leak into system audio when using speakers (echo), producing duplicate
"remote" turns; headphones are recommended. A transcript-level dedup against recent local
transcripts is a Phase 3 option.
