# ADR-0006: MLX-LM local inference with Qwen3-4B (4-bit), thinking off, prefix KV-cache reuse

- Status: Accepted
- Date: 2026-12-12
- Validation status: Validated on M1 Pro 16 GB; **must be re-measured on base M1 16 GB** (target)

## Context

Suggestions must appear within ~2 s (LLM p95 target) / ~4 s end-to-end, be natural, never invent
personal facts, and fit next to ASR in 16 GB unified memory.

## Decision

- Runtime: MLX-LM 0.32.2 / MLX 0.32.5 (`MLXProvider`), one dedicated thread, lazy load, timeouts,
  cancellation between tokens, single model (ADR-0012).
- Model: **`mlx-community/Qwen3-4B-4bit`**, `enable_thinking=False`, temperature 0.3, ≤ 320 new tokens.
  Fallback: `Qwen3-1.7B-4bit` (configurable path, no code changes).
- One combined call returns intent + `should_respond` + responses as JSON (validated by Pydantic).
- **Prefix KV-cache reuse**: the system prompt (~825 tokens) and earlier transcript are a stable
  prefix; the provider trims the cache to the longest common token prefix and prefills only the suffix.
- JSON field order puts `primary_response` first so the UI can stream it (Phase 4).
- The provider keeps **2 LRU cache slots** and only reuses a slot sharing ≥ 64 prefix tokens, so
  context summaries (different system prompt) do not evict the suggestion cache. Measured: suggestion
  TTFT after a summary call 235 ms with slots vs 2.5 s when the single cache was overwritten.

## Measurements (M1 Pro 16 GB, benchmarks/reports/llm-2026-12-13-*.md)

Without prefix cache (baseline, older field order):

| Model | TTFT p95 | Total p95 | Peak MLX | JSON valid | Precision / Recall | Invented numbers |
|---|---:|---:|---:|---:|---:|---:|
| Qwen3-4B-4bit | 2657 ms | 5571 ms | 3.0 GB | 100% | 92% / 100% | 0 |
| Qwen3-1.7B-4bit | 976 ms | 2262 ms | 1.8 GB | 100% | 79% / 100% | 2 |
| Qwen3-4B-Instruct-2507-4bit | 2548 ms | 5702 ms | 3.0 GB | 94% | 92% / 100% | 3 |

With prefix cache (825 tokens reused, ~45 prefilled):

| Model | TTFT p50/p95 | Primary ready p50/p95 | Total p50/p95 | tok/s | JSON valid | Precision / Recall | Invented numbers |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Qwen3-4B-4bit** | 237 / 321 ms | **1147 / 1693 ms** | 2879 / 4192 ms | 52.9 | 100% | 92% / 100% | 0 |
| Qwen3-1.7B-4bit | 100 / 111 ms | 479 / 544 ms | 1146 / 1343 ms | 114.0 | 100% | 76% / 86% | 2 |
| Qwen3-4B-Instruct-2507-4bit | 234 / 253 ms | 1339 / 1714 ms | 2644 / 3988 ms | 54.7 | 94% | 92% / 100% | 4 |

## Alternatives

- Qwen3-1.7B: 2.5× faster but invents facts ("about 2 years"), more false positives on
  informational statements, weaker Russian explanations. Kept as the low-latency fallback.
- Qwen3-4B-Instruct-2507: same speed as 4B, but more invented numbers and one invalid JSON.
- Thinking mode: adds hundreds of tokens; incompatible with the latency target.
- llama.cpp/Ollama: viable, but MLX is the fastest Apple-Silicon path with a Python API.

## Trade-offs / risks

- Full JSON p95 (4.2 s on M1 Pro) exceeds the 2 s target; the user-visible metric is
  "primary ready" (1.7 s p95) **only if the UI streams the primary response**. Phase 4 must stream it.
- Base M1 has ~1/3 of the memory bandwidth of M1 Pro; expect ~2–3× lower tok/s → primary ready
  ≈ 2.5–4 s (estimate, not measured). Mitigations in order: shorter output (drop
  `question_summary`, generate the alternative on demand), 1.7B for the alternative, heuristic
  pre-filter to skip obvious non-questions.
- All models answered "Anna, when will the hiring plan be ready?" as if addressed to the user
  → addressee detection needs prompt work and/or a heuristic (Phase 4).
- 4B used `[placeholders]` in only 4 of 10 personal answers (no invented numbers, but some generic
  invented statements in small talk) → prompt iteration with the eval set in Phase 4.
