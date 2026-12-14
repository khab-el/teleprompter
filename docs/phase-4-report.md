# Phase 4 report — AI suggestions

Branch: `phase-4-suggestions`. Machine: Apple M1 Pro 16 GB, macOS 26.7, Qwen3-4B-4bit (MLX,
thinking disabled). All numbers are **measured** unless marked otherwise.

## Implemented

| SPEC item | Implementation |
|---|---|
| Integrate local LLM / model lifecycle | One shared `MLXProvider` (suggestions + context summaries). Loaded on the first `session.start` in the background (`model.loading` / `model.ready` with `kind: "llm"`), then prefilled with the real suggestion prompt so its KV prefix is cached; stays loaded until the runtime exits. Missing model → `LLM_MODEL_NOT_FOUND` once per session, transcription continues without suggestions |
| Intent detection | Two stages: a rule-based gate (`conversation/suggestions.py: gate`) drops fragments, statements and questions addressed to someone else by name, so the LLM is not invoked for every sentence; the LLM then classifies the intent (SPEC §8.3) and decides `should_respond` |
| Addressee detection | Vocative names ("Anna, …?" / "…, Anna?") skip the turn unless the name matches the user's name (menu **Your Name…**, fuzzy match for ASR spelling). Fixes the Phase 0 finding that every model answered a question addressed to "Anna" |
| Response generation | `prompts/response_generation.md` (+ `manual_request.md` for ⌥↩). New `about_user` field before the answer: the model first decides whether the answer depends on the user's own facts, then must use `[placeholders]` |
| Structured output validation | `parse_suggestion` (Pydantic). Invalid output → `suggestion.failed` (`invalid_output`); raw model text never leaves the runtime |
| Cancellation and timeouts | One generation at a time; a newer relevant turn cancels the stale one; an unpunctuated turn is debounced (900 ms) until the aggregator stops extending it; `suggestion.dismiss` cancels; 12 s timeout (`LLM_TIMEOUT`). Suggestions pre-empt background summaries (retried on a later turn) |
| Early stop | `"should_respond": false` is the first JSON field: the engine stops generation as soon as it streams, instead of generating empty fields |
| Suggestion events | `suggestion.generating` (start + streamed primary response), `suggestion.ready` (SPEC §8.5 fields, `kind: new/updated`, latencies), `suggestion.failed` (`reason`). See [protocol.md](../packages/contracts/protocol.md) |
| Guessed personal facts | If `about_user` is true but the primary response has no `[placeholder]`, the suggestion is marked `unverified_personal` and the overlay shows "⚠ Details about you are guessed — say only what is true for you" |
| Overlay | `SuggestionDeck` (TeleprompterCore): THEY ASKED / СМЫСЛ / suggested response / ALTERNATIVE / BUY TIME; streamed primary response; "thinking…" indicator; an automatic suggestion never replaces one shown < 6 s ago (SPEC §3.4) — it waits ("NEW ⌥↓"); manual requests show immediately; history 1/N with ⌥↑/⌥↓; ⌥↩ Regenerate (also for statements); ⌥⎋ dismiss; buttons Regenerate / Next / Pause |
| History | Suggestions are saved to SQLite only when both "Save Session History" and "Save Transcripts in History" are on |
| Benchmarks | `scripts/benchmark.sh suggestions` runs the real engine on `benchmarks/llm/eval_cases.json`; `ipc-spike --asr` now reports suggestions and end-to-end latency |

Protocol additions (non-breaking): `user_name` in `session.start` / `settings.update`; payloads of
`suggestion.generating|ready|failed`; `model.loading|ready` with `kind: "llm"`.

## Tests

- Python **118** (was 83): gate on all 16 eval cases + name handling, partial-JSON parsing,
  streaming then ready (no partial after the final event), statements never reaching the LLM,
  stale-generation cancellation, debounce of an unfinished question, early stop on "no reply needed",
  invalid output and timeout without leaking raw text, manual regeneration (`kind: updated`,
  higher temperature, manual prompt), guessed-personal flag, WebSocket integration
  (question → suggestion → regenerate → history rows).
- Swift **26** (was 21): `SuggestionDeck` (hold while reading, manual immediate, navigation,
  stale events, fixture parsing), state machine returns to SUGGESTION_READY when a generation
  produces nothing.
- Earlier runtime tests silently loaded the real 4B model in the background (≈10 s per run);
  the test config now disables it (`llm_model=None`).

## Measurements

Engine on the eval set ([suggestions-2026-12-14.md](../benchmarks/reports/suggestions-2026-12-14.md),
3 × 16 cases, warm model, latency from the final turn):

| Metric | Result |
|---|---|
| LLM invoked | 33 of 48 turns (gate skipped the rest) |
| Suggestion shown: precision / recall | **1.00 / 1.00** (0 false positives, 0 false negatives) |
| First streamed words p50 / p95 | **830 / 903 ms** |
| Full suggestion p50 / p95 | 3.03 / 4.00 s |
| Personal questions: `[placeholders]` / flagged / unmarked guess | 12 / 3 / **0** of 15 |
| Invented numbers | 0 |

Prompt iteration on the same set: personal answers with placeholders 5/15 → 12/15; a small model
copied a "Wrong:" example from the prompt verbatim, so the prompt has positive templates only.
Prefilling the real prompt at load time cut the first question's first-word latency from 3.4 s to 0.64 s.

Live run ([ipc-asr-suggestions-2026-12-14.json](../benchmarks/reports/ipc-asr-suggestions-2026-12-14.json),
Swift client → runtime → Parakeet → Qwen3-4B, 90 s of synthesized speech, 18 utterances):
9 suggestions for 10 questions, 0 for 7 statements, 0 lost chunks, 0 errors; ASR ready 1.5 s and
LLM ready 7.8 s after `session.start`; final transcript p95 1.05 s; **utterance end → full suggestion
on the client p50 4.1 s / p95 5.1 s**.

## Acceptance criteria (SPEC Phase 4)

| Criterion | Status |
|---|---|
| Relevant questions trigger suggestions | ✅ eval recall 1.00; live 9/10 (miss: "Where are you based…?" judged not needing a reply by the model) |
| Ordinary statements do not trigger excessive suggestions | ✅ eval precision 1.00; live 0/7 statements; ~30 % of turns never reach the LLM |
| Suggestions use conversation context | ✅ recent turns + summary in every request (tested); replies refer to earlier turns in eval cases |
| Russian explanations are available | ✅ required by validation whenever a reply is suggested |
| No personal facts are invented | ⚠ mostly: 0 unmarked guesses on the eval set, but the 4B model still sometimes asserts "Yes, I've worked with…" or a motivation; these are flagged in the overlay rather than prevented |
| Generation errors do not break the application | ✅ timeout / invalid output / LLM failure → `suggestion.failed`, session continues (tested) |

## Remaining risks / follow-ups

- **Latency.** Full suggestion p95 (4.0 s engine, 5.1 s end-to-end) is above the SPEC targets
  (LLM ≤ 2 s, end-to-end ≤ 4 s). The streamed primary response appears ≈ 1.8 s after the utterance
  ends, which is what the user reads first. Options: shorter output (drop `question_summary`),
  Qwen3-1.7B, or a smaller prompt.
- **Personal facts.** The flag catches answers without placeholders, but not mixed ones
  ("Yes, I've worked with X. I used [tool]…"). Next steps: a stricter post-check or one corrective retry.
- **Gate recall.** Rule-based: a provocative statement expecting disagreement, or a question without
  "?" and without a question word, gets no automatic suggestion (⌥↩ still works). Tune on real calls.
- The user's name must be set for questions addressed to them by name; until then such questions are skipped.
- LLM load takes ~8 s at the first session; a question in that window waits for the model.
- Not yet validated: overlay buttons inside the non-activating panel in real conferencing apps,
  real-call accuracy, base M1.
