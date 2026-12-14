# Suggestion pipeline benchmark — 2026-12-14

Machine: Apple M1 Pro, 16 GB, macOS 26.7. Model Qwen3-4B-4bit, thinking disabled, 3 repeat(s) of 16 cases. All numbers **measured**.
Latencies start when the final turn reaches the engine (ASR time excluded); the model is warm.

| Metric | Value |
|---|---:|
| LLM invoked | 33/48 turns |
| Precision / recall (suggestion shown) | 1.00 / 1.00 |
| False positives / negatives | 0 / 0 |
| First streamed words p50 / p95 | 830 / 903 ms |
| Full suggestion ready p50 / p95 | 3032 / 4004 ms |
| "No reply needed" decided p95 | 0 ms |
| Suggestions with invented numbers | 0 |
| Personal questions answered with [placeholders] | 12/15 |
| … guessed details flagged in the UI instead | 3/15 |
| … guessed details shown without a warning | 0/15 |

| Case | Expected | Outcome | First words ms | Ready ms | Primary response |
|---|---|---|---:|---:|---|
| c01 | reply | ready | 798 | 3019 | I've worked with machine learning infrastructure for [X years], mainly for [specific use case]. |
| c02 | reply | ready | 869 | 3412 | Yes, I've worked with Kubernetes. I've used it for container orchestration and deployment. |
| c03 | reply | ready | 832 | 4074 | I think real-time inference could work, but we need to test it under heavy load. It might help with faster responses, but we have to be careful with latency. |
| c04 | reply | ready | 835 | 4957 | A feature store keeps training and serving consistent by storing features in one place. This means both training and serving use the same data. It helps avoid errors and makes things more reliable. It’s like having a shared library for features. |
| c05 | reply | ready | 842 | 3043 | I encountered a problem with [specific issue], which [brief description of the problem]. |
| c06 | reply | ready | 727 | 2542 | It was fine, thanks. Not too much to do, just relaxed. |
| c07 | reply | ready | 904 | 3139 | Yes, that sounds reasonable. It gives time to adjust. |
| c08 | reply | ready | 710 | 2691 | I'm interested because I enjoy [field] and see potential for growth in this role. |
| c09 | reply | ready | 924 | 3792 | I don't think unit tests are a waste of time for data pipelines. They help catch issues early. |
| c10 | none | gated | — | — |  |
| c11 | none | gated | — | — |  |
| c12 | none | gated | — | — |  |
| c13 | none | gated | — | — |  |
| c14 | none | gated | — | — |  |
| c15 | reply | ready | 903 | 2727 | I was responsible for [role], mainly [main task]. |
| c16 | reply | ready | 833 | 2732 | We could optimize the code, use a better server, or add caching. |
