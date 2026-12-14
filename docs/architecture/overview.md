# Architecture overview

```text
┌──────────────────────── macOS app (Swift, apps/macos) ────────────────────────┐
│                                                                              │
│  SystemAudioCapture (SCStream, audio only) ─┐                                │
│                                             ├─ CanonicalAudioConverter       │
│  MicrophoneCapture (AVAudioEngine tap) ─────┘   (16 kHz mono Float32)        │
│                                                   │                          │
│                                        AudioChunker (200 ms, seq, host ns)   │
│                                                   │ enqueue only             │
│  OverlayPanel (NSPanel) ◄── AppModel ◄── RuntimeSupervisor ── RuntimeClient ─┼──┐
│  HotkeyManager (Carbon)      │ AppStateMachine     │ restart + session replay  │  │
│  Menu bar item               │                     └ RuntimeProcess (child)    │  │
└──────────────────────────────┴─────────────────────────────────────────────────┘  │
                                                    ws://127.0.0.1:<port> + token   │
┌──────────────────────── AI runtime (Python, services/ai-runtime) ───────────────┐ │
│  RuntimeServer (websockets, auth, size limits) ◄────────────────────────────────┼─┘
│        │ JSON → parse_inbound → Runtime.handle_control                          │
│        │ binary → decode_audio_frame → Runtime.handle_audio_frame (non-blocking)│
│  Session: per-source BoundedAudioQueue (drop-oldest) + SequenceTracker          │
│        │                                                                        │
│  per-source task → SpeechRecognizer (VadOfflineRecognizer: Silero VAD +         │
│                    Parakeet/GigaAM via sherpa-onnx, own thread)                 │
│        │ transcript.partial / transcript.final                                  │
│  ConversationPipeline: TranscriptAggregator (merge, dedup, echo guard)          │
│        → ConversationContext (10 recent turns + LLM summary, token budget)      │
│        → HistoryStore (SQLite, opt-in)   → conversation.updated                 │
│  [Phase 4] intent + suggestion (MLXProvider, Qwen3, prefix-cache slots)         │
│  Metrics → diagnostics.updated / runtime.health (no content)                    │
└─────────────────────────────────────────────────────────────────────────────────┘
```

## Key properties

- **Process isolation**: inference crashes/OOM cannot kill the UI; the supervisor restarts the
  runtime and replays the session (ADR-0002).
- **No blocking on hot paths**: capture threads only convert + chunk + enqueue; the WebSocket receive
  loop only validates + enqueues; ASR runs on per-source threads; MLX on its own thread.
- **Back-pressure is explicit and counted** at both ends (drop-oldest), see ADR-0007.
- **One clock**: all timestamps are host-monotonic ns, so latency can be measured across processes.
- **Contracts are shared**: `packages/contracts` fixtures are tested by both languages.
- **Privacy**: loopback-only, token auth, no audio persistence, content-free logs/metrics.

## Application states

`IDLE → INITIALIZING → LISTENING ⇄ TRANSCRIBING → THINKING → SUGGESTION_READY`, plus `PAUSED`,
`DRAFT_MODE`, `ERROR`. Implemented as a pure `AppStateMachine` (tested); the UI derives state only
from it. A new partial/final transcript never replaces a suggestion that is on screen.

## Decisions

See [adr/](adr). ADR-0006 (LLM) and ADR-0005 (ASR) contain the measured benchmark summaries.
