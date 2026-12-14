# Phase 0 — Technical spike plan

Goal (SPEC §20): validate the highest-risk assumptions before building the product.
Status legend: ✅ done & measured · 🟡 implemented, needs manual/interactive validation · ⬜ not started.

## Tasks

| ID | Task | Status | Evidence |
|---|---|---|---|
| — | Monorepo structure, AGENTS.md, README, docs skeleton | ✅ | repo root |
| — | ADR template + ADRs 0001–0012 | ✅ | docs/architecture/adr |
| — | Benchmark methodology | ✅ | docs/benchmarking.md |
| — | Versioned protocol + shared fixtures + tests on both sides | ✅ | packages/contracts, 53 Python + 15 Swift tests |
| SP-01 | ScreenCaptureKit system-audio capture (`SystemAudioCapture`, `sck-spike`) | 🟡 | captured local playback (afplay) incl. live ASR; restarts ~0.2 s; conferencing apps / devices pending |
| SP-02 | Microphone capture (`MicrophoneCapture`, `mic-spike`, level meter, device-change restart) | 🟡 | built-in mic 48→16 kHz, 0 gaps; device switching pending |
| SP-03 | Swift ↔ Python IPC (child process, token auth, binary audio, reconnect, restart) | ✅ | ipc-spike reports incl. 30-min run (0 loss); latency tails to re-measure on an idle machine |
| SP-04 | ASR benchmark (7 sherpa-onnx models, EN + RU, 60-min soak) | ✅ | benchmarks/reports/asr-*.md |
| SP-05 | LLM benchmark (Qwen3 4B / 1.7B / 4B-Instruct-2507, MLX) | ✅ | benchmarks/reports/llm-*.md |
| — | Initial macOS app (NSPanel overlay, hotkeys, menu bar, live transcript) | 🟡 | builds; overlay/focus behavior to verify manually |

## Manual validation checklist (requires a person at the Mac)

Grant permissions to the app that launches the spike (Terminal/VS Code) or use the bundled app.

SP-01 — `cd apps/macos && .build/debug/sck-spike --seconds 60`

- [ ] Permission flow: first run shows the system prompt; denied → clear error, no crash. (Permission was already granted to the terminal host, so the prompt path is untested.)
- [x] Audio captured from local playback (`afplay`), transcribed live through the runtime (ipc-spike `--system`).
- [ ] Audio captured while playing: YouTube in Safari/Chrome, Zoom call, Google Meet, Teams, FaceTime.
- [x] Level meter reacts; `coverage_ratio` ≈ 1.0; `sequence_gaps` = 0 (built-in speakers).
- [ ] Built-in speakers, wired headphones, AirPods (A2DP and HFP during a call), USB DAC.
- [ ] Switch output device mid-run → `device_changes` increments, capture continues (or restarts).
- [x] `--restart-every 8` → restarts 197–240 ms, no crash, no gaps.
- [x] `--rate 16000 --channels 1` → SCK delivers 16 kHz mono directly (no app-side resampling); used by ipc-spike `--system`.
- [ ] Verify `--wav /tmp/sck.wav` sounds right, then delete the file.

SP-02 — `.build/debug/mic-spike --seconds 30`

- [ ] Permission prompt and denial handling.
- [x] Level meter; timestamp jitter 0.00 ms; `sequence_gaps` = 0 (built-in mic).
- [ ] Switch default input (built-in ↔ AirPods ↔ USB) during the run → restart, capture continues.

App — `scripts/build_app.sh && open dist/AITeleprompter.app`

- [ ] Overlay stays above Zoom/Teams/Meet windows, including full-screen spaces.
- [ ] Typing in the conferencing app is never interrupted when the overlay updates or is clicked.
- [ ] ⌥Space/⌥P/⌥D/⌥⎋ work while another app is frontmost; conflicts reported.
- [ ] Overlay hidden from screen share (Zoom, Meet in Chrome, Teams) with `sharingType = .none`? Record per app.
- [ ] Session start → live English transcript from a played recording.
- [ ] `kill -9 <runtime pid>` → overlay shows restarting, transcript resumes.

## Updated implementation plan (after Phase 0)

Phase 1–2 (foundation + audio) are largely covered by the spike code; remaining:

1. **Manual validation** of the checklist above; record results in docs/phase-0-report.md and ADR-0003/0004/0010.
2. Clean rerun of the 30-minute IPC run on AC power (`caffeinate -i`), and a 60-minute live session with real playback.
3. **Re-measure LLM latency on a base M1 16 GB** (target hardware) — biggest open risk.
4. ✅ Phase 3 (see [phase-3-report.md](phase-3-report.md)): ASR preload, aggregation/dedup/echo guard,
   `ConversationContext` (10 turns + LLM summary), opt-in SQLite history. Real-recording ASR run
   is tooling-ready (`--manifest`) and waits for recordings.
5. Phase 4: suggestion pipeline with prefix KV-cache reuse, streaming of `primary_response` to the
   overlay (`suggestion.generating` with partial text), cheap heuristic pre-filter before the LLM,
   debounce/cancel stale generations, prompt work on addressee detection (all models failed c12),
   priority of suggestions over background summaries on the shared MLX thread.
6. Phase 5–6: overlay suggestion UI, compact/full modes, Draft Mode input panel (separate key window),
   clipboard.
7. Phase 7–8: diagnostics/settings screens, history, packaging of the Python runtime.
