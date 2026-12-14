# ADR-0012: Single active LLM to limit memory pressure

- Status: Accepted
- Date: 2026-12-12
- Validation status: Validated for memory budget (see ADR-0006 measurements)

## Decision

Exactly one `MLXProvider` is loaded at a time, lazily on the first generation request, reused for
the session, and unloaded (`mx.clear_cache`) on session end or model switch. Intent detection,
suggestion generation and Draft Mode share the same model (single combined JSON call per
suggestion). All MLX work runs on one dedicated thread (MLX streams are thread-local).

## Memory budget (measured on M1 Pro, see reports)

| Component | Measured |
|---|---|
| ASR parakeet v2 (peak RSS) | ~1.2 GB |
| ASR GigaAM v3 (peak RSS) | ~0.4 GB |
| LLM Qwen3-4B 4-bit (MLX peak, incl. KV cache) | ~3.0 GB |
| **Runtime total (sum of the above)** | **~4.6 GB** |
| Swift app | to be measured in Phase 5 |

Fits within the SPEC target of ≤ 10 GB (combined peak not yet measured in one process — Phase 4); a second LLM (e.g. a dedicated intent classifier) is not
needed.
