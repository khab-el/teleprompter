# Phase 3 report — ASR and conversation core

Branch: `phase-3-conversation-core`. Machine: Apple M1 Pro 16 GB (measurements are **measured**
unless marked otherwise).

## Implemented

| SPEC item | Implementation |
|---|---|
| Integrate VAD / selected ASR | Done in Phase 0 (Silero VAD + Parakeet v2 / GigaAM v3). **New:** remote ASR is preloaded on `session.start` (single-flight with the processing loop) |
| Partial / final transcripts | `transcript.partial` / `transcript.final`; finals now carry `turn_id` |
| Transcript aggregation | `TranscriptAggregator`: merges segments split on a ≤ 800 ms pause without sentence-final punctuation (`revision` increments), drops overlapping or long identical duplicates, keeps short real repeats ("Yes." … "Yes."), drops remote echo of the user's own recent speech |
| Conversation context | `ConversationContext`: full original transcript kept in memory; LLM window = last 10 turns + summary within a token budget (default 6000, ~4 chars/token) |
| Context summarization | `LLMSummarizer` (`prompts/context_summary.md`, Qwen3-4B) folds turns that leave the window into bullets in the background; falls back to `TruncatingSummarizer` (never invents content) if the LLM is missing or fails |
| Persistence configuration | `HistoryStore` (SQLite, SPEC schema), `persist_history` + `persist_transcripts` flags (both off by default, changeable mid-session), `history.list/delete/clear`, secure deletion |
| Overlay | Shows turns from `conversation.updated` (`ConversationLog`: replace by id, ignore stale revisions, bounded); menu toggles for history/transcripts, "Clear Conversation", "Delete All History…" |
| Benchmarks | ASR benchmark accepts `--manifest` with the user's own local recordings (real-call accuracy) |

Protocol additions (non-breaking, see [protocol.md](../packages/contracts/protocol.md)):
`conversation.updated` payload, `history.list|delete|clear`, `history.listed|deleted`,
`persist_transcripts`, `turn_id`, error `HISTORY_UNAVAILABLE`.

## Tests

- Python **83** (was 53): aggregator (merge, no-merge cases, duplicates vs. real repeats, echo),
  context (window limits, token budget, incremental summary, fallback), history store (roundtrip,
  cascade delete, 0600 permissions, deleted text absent from the file), WebSocket integration
  (merged/deduplicated turns, history off → no DB file, history on → utterances stored, metadata-only
  mode, list/delete/clear, conversation.clear, ASR preload), multi-slot prefix cache.
- Swift **19** (was 15): `ConversationLog`, `conversation.updated` fixture.

## Measurements

| What | Result |
|---|---|
| Live IPC + ASR (Daniel en-GB, 60 s) | 13 turns, speech end → final in Swift **p50 0.88 s / p95 0.93 s**, 0 lost chunks |
| ASR preload | model ready **1.47 s** after `session.start` |
| LLM summary of 5 turns (Qwen3-4B) | 1.6 s, 36 tokens, faithful bullets (no invented facts) |
| Suggestion TTFT right after a summary call | **235 ms** with 2 cache slots + 64-token reuse threshold (2.5 s before the fix) |

Finding fixed during the phase: the shared chat-template prefix (~3 tokens) made a summary request
"reuse" — and trim — the suggestion KV cache. The provider now reuses a slot only for ≥ 64 shared tokens.

`ipc-spike` now excludes finals produced by `flush()` after streaming stops (they are a shutdown
artifact, not live latency) and reports `conversation_turns` and ASR preload time.

## Acceptance criteria (SPEC Phase 3)

| Criterion | Status |
|---|---|
| Live transcript is visible in the overlay | ✅ implemented; verified via the same event stream in ipc-spike; visual check pending |
| Duplicate transcript segments are prevented | ✅ tested (aggregator + integration) |
| Local and remote speech are distinguished | ✅ separate sources, speaker on every turn, echo guard |
| Context is bounded | ✅ 10 turns + summary within token budget (tested) |
| Audio is not persisted | ✅ no audio write path; history stores text only and is opt-in |

## Remaining risks / follow-ups

- Summaries share the single MLX thread with Phase 4 suggestions: suggestions must get priority
  (summarize only when idle, or cancel summaries when a question arrives).
- Echo guard only helps while the microphone is active; acoustic echo cancellation is out of scope.
- Real-call ASR accuracy still unmeasured — record a few calls locally and run
  `run_asr_benchmark.py --manifest …`.
- Merge gap (800 ms) and VAD silence (600 ms) need tuning on real speech.
- Speaker diarization is out of scope; multiple remote speakers are one "remote" stream.
