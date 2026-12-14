# AI Teleprompter — Product & Engineering Specification

**Version:** 1.0  
**Status:** Ready for implementation  
**Platform:** macOS  
**Primary hardware target:** MacBook Pro M1, 16 GB RAM  
**Architecture:** Native macOS application + local Python AI runtime  
**Privacy model:** Local-first, offline inference  
**Primary languages:** Russian (user), English (conversation)

---

# 1. Product Overview

## 1.1. Product goal

Build a native macOS application that acts as an AI-powered English conversation assistant.

The application helps a Russian-speaking user participate in English conversations by:

1. Listening to incoming audio from other participants.
2. Transcribing speech in real time.
3. Understanding the conversational context.
4. Identifying questions or statements that require a response from the user.
5. Generating concise, natural English response suggestions.
6. Explaining the meaning of suggested responses in Russian.
7. Helping the user formulate their own thoughts in Russian and convert them into natural English.

The application must work as a floating overlay above other applications, including video conferencing applications.

The user must be able to read suggestions without switching windows or interrupting the conversation.

## 1.2. Core product principles

- Local-first: all audio processing, transcription, context management, and LLM inference happen locally.
- Privacy by default: no audio or conversation content is uploaded to external services.
- Low latency: suggestions should appear quickly enough to be useful during a live conversation.
- Minimal interaction: the application should not require constant user attention.
- Non-intrusive: the overlay must not steal keyboard focus from the active application.
- Context-aware: suggestions must take previous conversation turns into account.
- Natural language: generated English should sound natural, not like literal machine translation.
- Resource-efficient: the application must be usable on a MacBook with 16 GB unified memory.

## 1.3. Target scenarios

The application must support:

- Work meetings.
- Technical discussions.
- Job interviews.
- Recruiter calls.
- Small talk.
- Everyday conversations.
- Questions about professional experience.
- Explaining technical concepts.
- Expressing opinions and disagreements.
- Asking clarifying questions.
- Giving short answers under time pressure.

---

# 2. Scope

## 2.1. MVP features

The first usable version must include:

1. Native macOS application.
2. Floating always-on-top overlay.
3. System audio capture.
4. Microphone capture.
5. Voice Activity Detection.
6. Local speech recognition.
7. Conversation transcript.
8. Conversation context management.
9. Detection of questions and conversational prompts.
10. AI-generated English response suggestions.
11. Russian explanation of suggestions.
12. Alternative response generation.
13. Draft Mode: Russian speech/text → natural English.
14. Global keyboard shortcuts.
15. Pause/resume listening.
16. Local session history.
17. Configuration of local models.
18. Basic error handling and diagnostics.

## 2.2. Explicitly out of scope for MVP

Do not implement these features unless required by the architecture:

- Cloud inference.
- Cloud transcription.
- External API calls for AI processing.
- Speaker diarization.
- OCR and screen content recognition.
- Meeting platform integrations.
- Automatic meeting recording.
- Automatic sending of messages.
- Automatic voice playback.
- Text-to-speech.
- Cross-device synchronization.
- Windows/Linux support.
- Multi-user accounts.
- Autonomous AI agents.
- Automatic participation in conversations.

The application is an assistant, not an autonomous participant.

---

# 3. User Experience

## 3.1. Main application window

The application should have a minimal native macOS interface.

Main sections:

- Conversation overlay.
- Draft Mode.
- Session history.
- Settings.
- Model status and diagnostics.

The primary interaction should happen through the overlay.

## 3.2. Floating overlay

Implement the overlay using AppKit `NSPanel`, with SwiftUI for its content.

The panel must:

- Stay above regular application windows.
- Be visible above video conferencing applications where macOS permits.
- Not steal keyboard focus when shown or updated.
- Be draggable.
- Be resizable.
- Support opacity configuration.
- Support multiple displays.
- Remember its last position and size.
- Have a compact mode.
- Have a full mode.
- Be hideable through a global shortcut.

Recommended AppKit configuration:

- `NSPanel`.
- Non-activating panel behavior.
- Appropriate floating window level.
- `hidesOnDeactivate = false`.
- Appropriate collection behavior for all spaces and full-screen use.
- No key-window activation when displaying suggestions.

Do not assume that one `NSWindow` configuration works for every conferencing application. Validate actual behavior during the technical spike.

The overlay must not appear in the user's shared screen capture if the selected macOS capture path allows this to be excluded. If this cannot be guaranteed, document the limitation and provide an explicit privacy warning and hide-overlay shortcut.

## 3.3. Overlay layout

The overlay should display:

1. Application status.
2. Latest recognized incoming speech.
3. The detected question or conversational prompt.
4. Main suggested response.
5. Alternative response.
6. Russian explanation.
7. Optional phrase for buying time.
8. Draft Mode status when active.

Example:

```text
LISTENING

THEY ASKED
"Could you tell me more about your experience
with machine learning infrastructure?"

СМЫСЛ
Расскажите подробнее о своём опыте
в инфраструктуре машинного обучения.

SUGGESTED RESPONSE

"I've been working on ML infrastructure
for several years, mainly focusing on
high-load inference systems and deployment
automation."

ALTERNATIVE

"Most of my recent work has been around
building scalable ML platforms for
multiple engineering teams."

BUY TIME

"That's an interesting question.
Let me think about it for a second."

[Regenerate] [Next suggestion] [Pause]
```

The example is illustrative. Actual content must come from the conversation context.

## 3.4. Visual behavior

- Keep the interface compact.
- Avoid excessive animations.
- Use clear typography.
- Distinguish recognized speech from generated suggestions.
- Use separate visual sections for English and Russian.
- Highlight the newest suggestion.
- Show a loading indicator while generating.
- Show errors without blocking the interface.
- Do not automatically replace a suggestion while the user is reading it.

## 3.5. Application states

Implement explicit application states:

```text
IDLE
INITIALIZING
LISTENING
TRANSCRIBING
THINKING
SUGGESTION_READY
DRAFT_MODE
PAUSED
ERROR
```

State transitions must be explicit and testable.

The UI must never infer application state from arbitrary backend log messages.

---

# 4. Keyboard Shortcuts

Implement configurable global shortcuts.

Default shortcuts:

| Shortcut | Action |
|---|---|
| Option + Space | Show / hide overlay |
| Option + D | Toggle Draft Mode |
| Option + Enter | Regenerate suggestion |
| Option + P | Pause / resume listening |
| Option + Up | Previous suggestion |
| Option + Down | Next suggestion |
| Option + Escape | Clear current suggestion / dismiss overlay |

Requirements:

- Register shortcuts at application startup.
- Handle registration conflicts.
- Display shortcut registration errors.
- Allow users to configure shortcuts in Settings.
- Do not intercept shortcuts when the application is not running.
- Ensure shortcuts work while another application is active.

---

# 5. Audio Capture Architecture

Audio capture is one of the most important parts of the project.

The application must distinguish between two audio sources:

- `remote`: audio coming from other participants through the system audio output.
- `local`: audio coming from the user's microphone.

## 5.1. System audio capture

Use Apple's ScreenCaptureKit.

Responsibilities:

- Capture system audio.
- Support macOS permission handling.
- Convert audio into a common format.
- Produce timestamped audio chunks.
- Handle interruptions.
- Handle changes in audio output devices.
- Handle stream restart and recovery.

Do not capture screen frames unless explicitly needed for future functionality.

Use the most appropriate ScreenCaptureKit audio-only configuration supported by the deployment target.

Validate:

- macOS version compatibility.
- Audio capture permissions.
- Capture behavior with Zoom, Google Meet, Teams, browser calls and other common applications.
- Behavior when headphones are connected.
- Behavior when Bluetooth devices are connected.
- Behavior when output devices change during a session.

## 5.2. Microphone capture

Use `AVAudioEngine` or another appropriate native macOS audio API.

Responsibilities:

- Capture microphone input.
- Handle microphone permission.
- Detect device changes.
- Handle interruptions.
- Convert audio into the common audio format.
- Produce timestamped chunks.

The microphone stream must not be mixed with system audio before ASR.

## 5.3. Audio format

Define one canonical internal format.

Recommended initial format:

```text
Sample rate: 16,000 Hz
Channels: 1
Sample format: Float32
Encoding: PCM
```

If an ASR model requires a different format, perform conversion inside the audio processing pipeline.

Audio capture must not block the main UI thread.

## 5.4. AudioChunk contract

All captured audio must be represented using a shared contract.

```python
class AudioChunk:
    session_id: str
    source: Literal["local", "remote"]
    sequence_id: int
    timestamp_ns: int
    sample_rate: int
    channels: int
    samples: bytes
    duration_ms: int
```

Requirements:

- `sequence_id` must be monotonically increasing per source and session.
- `timestamp_ns` must use a consistent monotonic time reference.
- Audio chunks must be ordered.
- Lost chunks must be detectable.
- The backend must distinguish local and remote streams.
- Audio chunks must not be persisted by default.

Use bounded queues between capture and processing.

Define an explicit backpressure policy. The capture callback must never wait for LLM inference or disk operations.

## 5.5. Audio buffering

Recommended initial parameters:

- Audio chunk duration: 100–250 ms.
- VAD frame size: model-dependent.
- Streaming ASR input: model-dependent.
- Maximum queue size: configurable.
- Queue overflow: drop according to a documented policy and emit metrics.

Do not silently drop audio.

Record counters for:

- Captured chunks.
- Processed chunks.
- Dropped chunks.
- Queue overflow.
- Capture interruptions.
- Audio stream restarts.

## 5.6. Echo and audio source separation

Do not merge microphone and system audio.

The system audio stream is the primary source for conversation understanding.

The microphone stream is used for Draft Mode and may be used for future conversational context.

Do not treat the user's own voice as a remote conversational turn.

If the user's voice is audible in system audio due to speaker playback, this may cause duplicate recognition. Document this limitation and evaluate whether an optional local transcript deduplication mechanism is needed.

---

# 6. Speech Recognition and VAD

## 6.1. VAD

Use Silero VAD or a suitable local VAD implementation.

Requirements:

- Detect speech start.
- Detect speech end.
- Avoid excessive segmentation.
- Handle short pauses.
- Support configurable silence thresholds.
- Work independently for local and remote streams.

VAD must not require network access.

## 6.2. ASR

Initial candidates:

1. `sherpa-onnx`.
2. `WhisperKit` as an alternative for evaluation.

Do not hardcode the application to a single ASR implementation.

Create an abstraction:

```python
class SpeechRecognizer(Protocol):
    async def start(self) -> None:
        ...

    async def process_audio(
        self,
        chunk: AudioChunk
    ) -> list[TranscriptEvent]:
        ...

    async def flush(self) -> list[TranscriptEvent]:
        ...

    async def close(self) -> None:
        ...
```

Support partial and final transcripts.

Transcript event:

```python
class TranscriptEvent:
    session_id: str
    source: Literal["local", "remote"]
    text: str
    start_timestamp_ns: int
    end_timestamp_ns: int
    is_final: bool
    confidence: float | None
    language: str | None
```

Requirements:

- Preserve timestamps.
- Distinguish partial and final results.
- Avoid generating suggestions from every partial transcript.
- Do not duplicate final transcript segments.
- Support English recognition as the primary language.
- Support Russian recognition for Draft Mode.
- Allow language configuration.
- Keep recognition local.

## 6.3. ASR benchmark

Before selecting the production model, evaluate:

- Recognition accuracy for different English accents.
- Recognition of technical terminology.
- Recognition latency.
- Streaming support.
- Memory usage.
- CPU/GPU utilization.
- Stability during a 60-minute session.

Create a benchmark dataset from appropriately licensed or user-provided audio.

Include examples of:

- General conversation.
- Technical discussions.
- Interview questions.
- Russian-accented English.
- Different speaking speeds.

Do not upload user audio to external benchmark services.

---

# 7. AI Runtime

## 7.1. Runtime architecture

Implement the AI runtime in Python.

Responsibilities:

- Audio pipeline orchestration.
- VAD.
- ASR.
- Transcript aggregation.
- Conversation context.
- Intent detection.
- Response generation.
- Draft Mode.
- Model lifecycle management.
- Local persistence.
- Backend diagnostics.

The Python runtime must not own the native macOS UI or audio capture APIs.

## 7.2. Communication between Swift and Python

Use a local WebSocket server.

Recommended address:

```text
ws://127.0.0.1:<dynamic-port>
```

Security requirements:

- Bind only to loopback.
- Generate a per-process authentication token.
- Validate the token during connection.
- Do not expose the service on LAN interfaces.
- Do not use a fixed unauthenticated public port.
- Handle disconnects and reconnects.
- Validate incoming message schemas.
- Limit message sizes.

Use JSON for control events and binary WebSocket frames for audio.

The protocol must be versioned.

## 7.3. Model serving

Use a local LLM runtime with an OpenAI-compatible API where possible.

Preferred initial option:

- MLX / MLX-LM on Apple Silicon.

Initial model candidates:

- Qwen3 4B, 4-bit quantization.
- Qwen3 1.7B as a fallback.

Model selection must remain configurable.

Do not assume benchmark results from M1 Max or machines with more RAM apply to the target M1 16 GB machine.

The application must support changing the model without changing application business logic.

Define an abstraction:

```python
class LLMProvider(Protocol):
    async def generate(
        self,
        messages: list[dict],
        temperature: float = 0.3,
        max_tokens: int = 256,
    ) -> str:
        ...

    async def healthcheck(self) -> bool:
        ...
```

Requirements:

- Local inference only.
- Configurable model path.
- Configurable context length.
- Configurable generation limits.
- Timeouts.
- Cancellation.
- Health checks.
- Model loading and unloading.
- Clear error reporting.

Do not load multiple large LLMs simultaneously.

## 7.4. Resource management

The primary hardware target has 16 GB unified memory.

Design for:

- One active LLM.
- One active ASR model.
- Lightweight VAD.
- Bounded audio buffers.
- Limited transcript context.
- Lazy model loading.

Recommended lifecycle:

1. Start the native application.
2. Start the Python runtime.
3. Initialize lightweight services.
4. Load ASR/VAD when a session begins.
5. Load the LLM on the first generation request.
6. Reuse the loaded model during the session.
7. Release models when the session ends, where supported.

Do not continuously reload the LLM for every question.

Memory usage must be measured rather than assumed.

---

# 8. Conversation Intelligence

## 8.1. Main pipeline

The primary conversation pipeline:

```text
Remote Audio
    |
    v
Audio Capture
    |
    v
VAD
    |
    v
Streaming ASR
    |
    v
Transcript Aggregation
    |
    v
Conversation Context
    |
    v
Question / Intent Detection
    |
    v
Response Generation
    |
    v
Suggestion Event
    |
    v
macOS Overlay
```

## 8.2. Conversation context

Maintain an ordered list of conversation turns.

```python
class ConversationTurn:
    id: str
    speaker: Literal["local", "remote", "unknown"]
    text: str
    timestamp_ns: int
    language: str
```

Requirements:

- Keep recent turns in full.
- Maintain a compact summary of older conversation.
- Preserve the original transcript.
- Do not assume all remote speakers are the same person.
- Support unknown speaker attribution.
- Keep the context bounded.

Initial context policy:

- Last 10 conversation turns in full.
- Older conversation compressed into a summary.
- Configurable token budget.
- Initial context target: 4,000–8,000 tokens.

Do not implement full speaker diarization in MVP.

## 8.3. Intent detection

The system must determine whether the latest incoming speech is likely to require a response.

Supported intents:

```text
DIRECT_QUESTION
FOLLOW_UP_QUESTION
REQUEST_FOR_OPINION
REQUEST_FOR_EXPLANATION
REQUEST_FOR_EXAMPLE
REQUEST_FOR_CLARIFICATION
AGREEMENT_EXPECTED
DISAGREEMENT_EXPECTED
SMALL_TALK
INFORMATIONAL
UNCLEAR
```

The system should also estimate whether the statement is addressed to the user.

Because speaker identity is not known in MVP, use conversational context and linguistic cues.

Examples:

- "What do you think?"
- "Could you explain how that works?"
- "Have you worked with Kubernetes?"
- "Can you give me an example?"
- "What was your role in that project?"

Do not generate a suggestion for every sentence.

Avoid false positives when the conversation is merely informational.

## 8.4. Suggestion generation

When a response is required, generate:

1. Primary English response.
2. Alternative English response.
3. Russian explanation.
4. Optional phrase to buy time.

The primary response should be concise and easy to say aloud.

Default target:

- Primary response: 1–4 sentences.
- Alternative response: 1–3 sentences.
- Buy-time phrase: one sentence.

The generated answer must:

- Use natural conversational English.
- Avoid unnecessarily complex vocabulary.
- Prefer clear sentence structures.
- Preserve the user's intended meaning.
- Avoid inventing professional experience or personal facts.
- Avoid unsupported claims.
- Use conversation context.
- Avoid repeating information already stated.
- Be appropriate for the conversational situation.

If the context is insufficient, the model should ask for clarification or produce a cautious response rather than inventing details.

## 8.5. Suggestion event

```python
class Suggestion:
    id: str
    session_id: str
    trigger_turn_id: str
    intent: str
    question: str
    russian_explanation: str
    primary_response: str
    alternative_response: str
    buy_time_phrase: str | None
    created_at_ns: int
    generation_latency_ms: int
```

The UI must be able to distinguish a new suggestion from an updated suggestion.

## 8.6. Avoid unnecessary generation

Do not invoke the LLM for every ASR partial result.

Use a generation policy:

- Wait for a meaningful utterance boundary.
- Prefer final transcript events.
- Apply a minimum utterance length.
- Detect whether the utterance requires a response.
- Debounce repeated requests.
- Cancel stale generations when a newer relevant question arrives.
- Allow manual regeneration.

A suggestion should not be generated if the system has insufficient information.

---

# 9. Draft Mode

## 9.1. Purpose

Draft Mode helps the user formulate their own thoughts in natural English.

The user may:

- Speak Russian into the microphone.
- Speak English and request a more natural formulation.
- Enter text manually.

## 9.2. Pipeline

```text
User Input
    |
    v
Microphone / Text Input
    |
    v
VAD / ASR (for speech)
    |
    v
Draft Generation
    |
    v
Natural English Output
    |
    v
Overlay
```

## 9.3. Output format

Generate two variants:

**Simple**

- Natural spoken English.
- Short sentences.
- Easy to pronounce.
- Everyday vocabulary.

**Professional**

- Suitable for work meetings and interviews.
- More precise terminology.
- Natural professional tone.
- No unnecessary corporate jargon.

Also provide:

- Original Russian meaning.
- Optional alternative wording.
- Short explanation of important wording choices when useful.

Example:

Input:

```text
Я занимался разработкой платформы,
которая позволяет ML-командам самостоятельно
деплоить модели без необходимости разбираться
в инфраструктуре.
```

Output:

```text
SIMPLE

I worked on a platform that allows ML teams
to deploy their models independently without
having to deal with the infrastructure.

PROFESSIONAL

I developed an ML platform that enables
engineering teams to independently deploy
and manage models without needing to handle
the underlying infrastructure.
```

## 9.4. Draft Mode interaction

- Toggle through Option + D.
- Provide a text input field.
- Support microphone input.
- Provide a Generate button.
- Provide a Regenerate button.
- Copy generated text to clipboard.
- Keep the conversation context available when useful.
- Allow the user to switch between Simple and Professional versions.

Draft Mode must not automatically send anything to the active application.

---

# 10. Prompt Engineering

Store prompts separately from application code.

Recommended structure:

```text
prompts/
    conversation_system.md
    intent_detection.md
    response_generation.md
    draft_simple.md
    draft_professional.md
    context_summary.md
```

## 10.1. Conversation assistant system prompt

The model should behave as an English conversation coach.

Core instructions:

- The user is a Russian-speaking person participating in an English conversation.
- Help the user respond naturally and confidently.
- Generate speech that is easy to say aloud.
- Prefer concise responses.
- Preserve the user's actual meaning.
- Never invent personal facts.
- Never invent professional experience.
- Use the available conversation context.
- Distinguish direct questions from general conversation.
- If the intended response is unclear, say so.
- Return structured output.

## 10.2. Structured output

Use Pydantic models for generated output.

Example:

```python
class ConversationSuggestion(BaseModel):
    should_respond: bool
    intent: str
    question_summary: str
    russian_explanation: str
    primary_response: str
    alternative_response: str
    buy_time_phrase: str | None
    confidence: float
```

Validate all model output.

Handle invalid JSON and incomplete responses.

Do not expose raw model output to the UI when validation fails.

---

# 11. Application Backend API

Implement versioned message contracts.

All messages must include:

```json
{
  "protocol_version": 1,
  "event": "event_name",
  "session_id": "uuid",
  "timestamp_ns": 0
}
```

## 11.1. Client → Runtime

Required events:

```text
runtime.start
runtime.stop

session.start
session.stop

audio.start
audio.stop
audio.chunk

draft.start
draft.stop
draft.submit
draft.regenerate

suggestion.regenerate
suggestion.dismiss
suggestion.select

settings.update

conversation.clear
```

## 11.2. Runtime → Client

Required events:

```text
runtime.ready
runtime.error
runtime.health

session.started
session.stopped

audio.status

transcript.partial
transcript.final

conversation.updated

suggestion.generating
suggestion.ready
suggestion.failed

draft.generating
draft.ready
draft.failed

model.loading
model.ready
model.unloaded

diagnostics.updated
```

## 11.3. Error format

Use a consistent error contract:

```json
{
  "event": "runtime.error",
  "error": {
    "code": "ASR_MODEL_NOT_FOUND",
    "message": "Speech recognition model is unavailable",
    "recoverable": true
  }
}
```

Define stable error codes.

Do not send stack traces to the UI.

Detailed diagnostics may be written to local logs, excluding conversation content.

## 11.4. Contract management

- Define shared schemas.
- Version the protocol.
- Validate every inbound message.
- Reject unknown protocol versions.
- Keep Python and Swift contracts synchronized.
- Add contract tests.
- Document backward compatibility rules.

---

# 12. Persistence

Use SQLite.

Recommended schema:

## sessions

```sql
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    title TEXT,
    summary TEXT
);
```

## utterances

```sql
CREATE TABLE utterances (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    speaker TEXT NOT NULL,
    text TEXT NOT NULL,
    timestamp_ns INTEGER NOT NULL,
    language TEXT,
    FOREIGN KEY(session_id) REFERENCES sessions(id)
);
```

## suggestions

```sql
CREATE TABLE suggestions (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    trigger_turn_id TEXT,
    intent TEXT,
    question TEXT,
    primary_response TEXT,
    alternative_response TEXT,
    russian_explanation TEXT,
    created_at_ns INTEGER NOT NULL,
    FOREIGN KEY(session_id) REFERENCES sessions(id)
);
```

## settings

Store application settings separately, preferably in native macOS preferences where appropriate.

Persistence rules:

- Do not save raw audio by default.
- Session history must be opt-in or clearly configurable.
- Provide a setting to disable transcript persistence.
- Provide a way to delete individual sessions.
- Provide a way to delete all local history.
- Never persist authentication tokens in SQLite.
- Use Keychain for secrets if any are introduced.
- Never log raw audio or full conversation transcripts.

If history is disabled, conversation data stays in memory only. The runtime discards the session
context when the session ends. The overlay keeps the finalized transcript visible until a new
session starts, the conversation is cleared, or the app quits.

---

# 13. Settings

The Settings screen must support:

## General

- Launch at login (optional).
- Start overlay hidden.
- Default overlay opacity.
- Overlay size.
- Overlay position.
- Compact mode.
- Global keyboard shortcuts.

## Audio

- Microphone selection.
- System audio capture status.
- Input level indicator.
- Test microphone.
- Audio device change handling.

## AI

- ASR model selection.
- LLM model selection.
- Model paths.
- Context size.
- Maximum response length.
- Temperature.
- Language configuration.

## Privacy

- Save conversation history.
- Save transcripts.
- Clear history.
- Pause listening.
- Hide overlay.
- Display current capture status.

## Diagnostics

- Runtime status.
- ASR status.
- LLM status.
- Current memory usage.
- Current model.
- Audio queue statistics.
- Recent errors.

---

# 14. macOS Permissions and Privacy

The application requires appropriate permissions for:

- Microphone access.
- System audio capture through ScreenCaptureKit.

Requirements:

- Explain why each permission is required.
- Provide a clear permission onboarding flow.
- Handle denied permissions gracefully.
- Provide instructions for enabling permissions in macOS Settings.
- Detect permission changes.
- Never attempt to bypass macOS privacy protections.

Privacy requirements:

- No cloud API calls for audio, transcript, or inference.
- No telemetry containing user content.
- No automatic recording to disk.
- No automatic upload.
- No hidden audio capture.
- Clear indication when listening is active.
- Immediate pause control.
- Audio buffers cleared when the session ends.

The application must clearly communicate when audio capture is active.

---

# 15. Performance Requirements

Target hardware: MacBook Pro M1, 16 GB RAM.

These are initial engineering targets, not guaranteed performance characteristics. Validate them using real measurements.

| Metric | Initial target |
|---|---:|
| Audio chunk duration | 100–250 ms |
| ASR finalization p95 after utterance end | ≤ 1.5 s |
| LLM generation p95 | ≤ 2 s |
| End-to-end suggestion p95 | ≤ 4 s |
| Preferred application memory | ≤ 10 GB |
| Audio loss | 0 in normal test sessions |
| Offline operation | 100% after model downloads |
| Continuous session test | 60 minutes minimum |

Measure:

- Time to first token.
- Total generation latency.
- ASR latency.
- End-to-end latency.
- Peak memory.
- Average memory.
- CPU utilization.
- GPU utilization where measurable.
- Audio queue depth.
- Dropped audio chunks.

Do not optimize based on assumptions.

Add performance benchmarks to the repository.

---

# 16. Failure Handling

The application must recover from:

- Python runtime crash.
- WebSocket disconnect.
- ASR model initialization failure.
- LLM model initialization failure.
- Microphone permission denial.
- ScreenCaptureKit permission denial.
- Microphone device disconnection.
- Audio output device change.
- Audio stream interruption.
- Invalid model output.
- Generation timeout.
- Out-of-memory conditions.

Expected behavior:

- Display a clear status.
- Keep the UI responsive.
- Allow retry where appropriate.
- Restart the runtime if possible.
- Do not silently lose session state.
- Never block the main application thread.
- Never leave the overlay permanently stuck in a loading state.

Implement graceful shutdown.

---

# 17. Architecture and Repository Structure

Use a monorepo.

Recommended structure:

```text
ai-teleprompter/
│
├── apps/
│   └── macos/
│       ├── Sources/
│       │   ├── App/
│       │   ├── Audio/
│       │   ├── Overlay/
│       │   ├── Hotkeys/
│       │   ├── Runtime/
│       │   ├── Settings/
│       │   └── Persistence/
│       ├── Resources/
│       └── Tests/
│
├── services/
│   └── ai-runtime/
│       ├── src/
│       │   ├── api/
│       │   ├── audio/
│       │   ├── vad/
│       │   ├── asr/
│       │   ├── llm/
│       │   ├── conversation/
│       │   ├── prompts/
│       │   ├── draft/
│       │   ├── persistence/
│       │   ├── diagnostics/
│       │   └── main.py
│       └── tests/
│
├── packages/
│   └── contracts/
│       ├── events/
│       ├── models/
│       └── protocol.md
│
├── prompts/
│   ├── conversation_system.md
│   ├── intent_detection.md
│   ├── response_generation.md
│   ├── draft_simple.md
│   ├── draft_professional.md
│   └── context_summary.md
│
├── benchmarks/
│   ├── audio/
│   ├── asr/
│   ├── llm/
│   └── reports/
│
├── docs/
│   ├── architecture/
│   │   ├── overview.md
│   │   └── adr/
│   ├── development.md
│   ├── permissions.md
│   ├── benchmarking.md
│   └── troubleshooting.md
│
├── scripts/
│   ├── setup.sh
│   ├── download_models.sh
│   └── benchmark.sh
│
├── AGENTS.md
├── README.md
└── SPEC.md
```

Adjust the exact structure if the implementation requires it, but keep the native macOS application, Python runtime, contracts, prompts, and benchmarks separated.

---

# 18. Technology Choices

## macOS application

- Swift.
- SwiftUI.
- AppKit.
- NSPanel.
- ScreenCaptureKit.
- AVAudioEngine.
- SQLite or native persistence layer.
- Native macOS global shortcut implementation.

## AI runtime

- Python 3.11+ (choose a version supported by selected ML dependencies).
- asyncio.
- Pydantic.
- WebSockets.
- SQLite.
- Structured logging.

## Audio and ML

- Silero VAD.
- sherpa-onnx as the first ASR candidate.
- WhisperKit as an alternative candidate.
- MLX-LM for local LLM inference.
- Qwen3 4B 4-bit as the initial LLM candidate.
- Qwen3 1.7B as a fallback.

All dependency versions must be pinned.

Before selecting exact versions, verify compatibility with the target macOS version and Apple Silicon.

Do not introduce a dependency without a clear reason.

---

# 19. Testing Strategy

## 19.1. Unit tests

Python:

- Audio chunk validation.
- Transcript aggregation.
- Conversation context.
- Intent detection.
- Suggestion validation.
- Draft generation.
- Context truncation.
- Protocol validation.
- Error handling.

Swift:

- Overlay state.
- State transitions.
- Shortcut handling.
- Settings persistence.
- Runtime connection management.
- Audio device state management.

## 19.2. Integration tests

- Swift ↔ Python WebSocket communication.
- Binary audio transport.
- ASR integration.
- LLM integration.
- Conversation pipeline.
- Draft Mode pipeline.
- SQLite persistence.
- Runtime restart.

## 19.3. End-to-end tests

Scenario 1: Basic conversation.

1. Start application.
2. Grant permissions.
3. Start a session.
4. Play a recorded English conversation through system audio.
5. Verify transcript.
6. Verify question detection.
7. Verify suggestion generation.
8. Verify overlay update.

Scenario 2: Draft Mode.

1. Start application.
2. Enable Draft Mode.
3. Speak in Russian.
4. Verify Russian transcription.
5. Verify Simple English output.
6. Verify Professional English output.
7. Copy the generated response.

Scenario 3: Pause/resume.

1. Start a session.
2. Pause capture.
3. Verify that audio processing stops.
4. Resume capture.
5. Verify that processing continues.

Scenario 4: Device change.

1. Start a session.
2. Change audio output device.
3. Verify stream recovery.
4. Verify that the application remains responsive.

Scenario 5: Runtime failure.

1. Start a session.
2. Terminate Python runtime.
3. Verify error handling.
4. Restart runtime.
5. Verify recovery.

Scenario 6: Long-running session.

1. Start a session.
2. Run for at least 60 minutes.
3. Monitor memory.
4. Monitor audio loss.
5. Monitor model stability.
6. Verify that the UI remains responsive.

## 19.4. Quality tests

Evaluate generated suggestions for:

- Correctness.
- Naturalness.
- Conciseness.
- Relevance.
- Context awareness.
- Ease of pronunciation.
- No invented personal facts.
- Appropriate tone.

Use a small manually curated evaluation dataset.

---

# 20. Implementation Plan

Implementation must be incremental.

Do not implement the entire product in one large change.

## Phase 0 — Technical Spike

Goal: validate the highest-risk technical assumptions.

Tasks:

### SP-01: ScreenCaptureKit

- Create a minimal native macOS test application.
- Capture system audio only.
- Output PCM audio.
- Validate capture in common conferencing scenarios.
- Test permission handling.
- Test device changes.
- Document limitations.

Acceptance criteria:

- System audio can be captured.
- Audio is available as PCM buffers.
- No screen recording is required.
- Permission flow works.
- Stream can be stopped and restarted.

### SP-02: Microphone capture

- Capture microphone audio using AVAudioEngine.
- Convert to canonical PCM format.
- Implement a simple input level indicator.

Acceptance criteria:

- Microphone capture works.
- Device changes are handled.
- Audio buffers are timestamped.

### SP-03: Swift ↔ Python IPC

- Start Python runtime as a child process.
- Establish authenticated local WebSocket connection.
- Send control events.
- Send binary audio chunks.
- Receive events.

Acceptance criteria:

- Stable connection for at least 30 minutes.
- Binary audio transport works.
- Disconnect and reconnect work.
- No blocking of UI thread.

### SP-04: ASR benchmark

- Test sherpa-onnx.
- Test WhisperKit where practical.
- Compare recognition quality, latency, memory, and streaming behavior.
- Evaluate English and Russian.

Acceptance criteria:

- Benchmark report exists.
- Selected ASR implementation is justified by results.

### SP-05: LLM benchmark

- Test Qwen3 4B 4-bit using MLX-LM.
- Test Qwen3 1.7B as fallback.
- Measure latency, memory, and generation quality.

Acceptance criteria:

- Benchmark report exists.
- Selected model and configuration are documented.

Deliverables:

- Technical spike code.
- Benchmark reports.
- ADRs for audio capture, ASR, LLM and IPC.
- Updated implementation plan.

Do not begin full application implementation until the critical spike results are documented.

## Phase 1 — Foundation

- Initialize monorepo.
- Create Swift macOS application.
- Create Python runtime.
- Define shared protocol.
- Implement process lifecycle.
- Implement WebSocket communication.
- Add logging.
- Add basic diagnostics.
- Add CI.

Acceptance criteria:

- Application launches.
- Python runtime starts.
- Swift connects to Python.
- Health checks work.
- Runtime can be stopped cleanly.

## Phase 2 — Audio Foundation

- Implement system audio capture.
- Implement microphone capture.
- Implement AudioChunk contract.
- Implement audio transport.
- Add bounded queues.
- Add audio diagnostics.
- Implement pause/resume.

Acceptance criteria:

- Local and remote streams are distinct.
- Audio can be transmitted to Python.
- No audio processing blocks the UI.
- Queue overflow is detectable.
- Capture can recover from interruptions.

## Phase 3 — ASR and Conversation Core

- Integrate VAD.
- Integrate selected ASR.
- Implement partial/final transcripts.
- Implement transcript aggregation.
- Implement conversation context.
- Implement context summarization.
- Add persistence configuration.

Acceptance criteria:

- Live transcript is visible in the overlay.
- Duplicate transcript segments are prevented.
- Local and remote speech are distinguished.
- Context is bounded.
- Audio is not persisted.

## Phase 4 — AI Suggestions

- Integrate local LLM.
- Implement model lifecycle.
- Implement intent detection.
- Implement response generation.
- Implement structured output validation.
- Implement cancellation and timeouts.
- Implement suggestion events.

Acceptance criteria:

- Relevant questions trigger suggestions.
- Ordinary statements do not trigger excessive suggestions.
- Suggestions use conversation context.
- Russian explanations are available.
- No personal facts are invented.
- Generation errors do not break the application.

## Phase 5 — Native Overlay

- Implement NSPanel.
- Implement non-activating behavior.
- Implement suggestion rendering.
- Implement compact and expanded modes.
- Implement dragging and resizing.
- Implement opacity.
- Implement global shortcuts.
- Implement status indicators.

Acceptance criteria:

- Overlay stays on top.
- Overlay does not steal focus during normal updates.
- Overlay can be hidden and shown.
- Shortcuts work when another application is active.
- Suggestions update without blocking the UI.

## Phase 6 — Draft Mode

- Implement manual text input.
- Implement microphone input.
- Implement Russian transcription.
- Implement Simple generation.
- Implement Professional generation.
- Implement clipboard support.
- Implement regeneration.

Acceptance criteria:

- User can express a thought in Russian.
- Both English variants are generated.
- Generated output is natural and concise.
- Copy action works.
- No text is automatically sent to other applications.

## Phase 7 — Reliability and UX

- Improve error handling.
- Test long sessions.
- Test device switching.
- Test memory pressure.
- Improve prompt quality.
- Add model configuration.
- Add privacy settings.
- Add session history.
- Add diagnostics screen.

Acceptance criteria:

- 60-minute test session completes.
- No critical memory leak.
- Runtime recovers from common failures.
- Privacy settings work.
- All core scenarios are covered by automated or documented manual tests.

## Phase 8 — Packaging

- Build native application bundle.
- Bundle Python runtime or package it as an application-managed component.
- Add model download and setup workflow.
- Add application signing where applicable.
- Add installation documentation.
- Add troubleshooting documentation.

Acceptance criteria:

- A clean installation is documented.
- Models can be downloaded separately.
- Application works offline after model installation.
- No development environment is required to run the packaged application.

---

# 21. Architecture Decision Records

Create ADRs for the following decisions:

1. Native Swift/AppKit application instead of Electron.
2. Python runtime separated from the native application.
3. ScreenCaptureKit for system audio.
4. AVAudioEngine for microphone capture.
5. Local ASR instead of cloud ASR.
6. MLX-based local LLM inference.
7. WebSocket IPC with binary audio frames.
8. SQLite for local persistence.
9. Ephemeral audio buffers.
10. NSPanel-based non-activating overlay.
11. Separate conversation and Draft Mode pipelines.
12. Single active LLM model to reduce memory pressure.

Each ADR must include:

- Context.
- Decision.
- Alternatives.
- Trade-offs.
- Consequences.
- Validation status.

---

# 22. Observability

Implement structured logs and metrics.

Suggested metrics:

```text
audio_chunks_total{source}
audio_chunks_dropped_total{source}
audio_queue_size{source}
audio_capture_restarts_total{source}

asr_processing_duration_ms
asr_finalization_duration_ms
asr_transcripts_total

llm_generation_duration_ms
llm_first_token_duration_ms
llm_generation_errors_total

suggestions_generated_total
suggestions_cancelled_total
suggestion_generation_duration_ms

runtime_memory_bytes
runtime_cpu_usage
```

Requirements:

- No transcript content in metrics.
- No raw audio in logs.
- No secrets in logs.
- Diagnostics must remain local.
- Metrics should be useful for troubleshooting latency and audio loss.

---

# 23. Definition of Done

The MVP is considered complete when all of the following are true:

1. The application runs natively on macOS.
2. The overlay works above other applications.
3. The overlay does not steal focus during normal operation.
4. System audio can be captured.
5. Microphone audio can be captured.
6. Audio streams remain separated.
7. Speech recognition works locally.
8. Conversation context is maintained.
9. Questions can trigger relevant suggestions.
10. Suggestions contain natural English responses.
11. Suggestions include Russian explanations.
12. Alternative responses are available.
13. Draft Mode converts Russian thoughts into natural English.
14. Simple and Professional variants are available.
15. Global keyboard shortcuts work.
16. Listening can be paused immediately.
17. No audio or conversation content is sent to external services.
18. Raw audio is not persisted by default.
19. The application handles common failures.
20. A 60-minute session test passes.
21. Performance is measured on the target MacBook.
22. Installation and model setup are documented.

---

# 24. Instructions for the Coding Agent

You are implementing this project as a senior macOS and ML infrastructure engineer.

Follow these rules:

## General

- Read this SPEC.md before writing code.
- Create and maintain AGENTS.md.
- Keep architecture modular.
- Prefer explicit interfaces and typed contracts.
- Use dependency injection where useful.
- Avoid unnecessary abstractions.
- Avoid premature optimization.
- Do not introduce cloud dependencies.
- Do not invent unsupported macOS APIs.
- Verify API availability against the deployment target.
- Pin dependencies.
- Write tests with every meaningful feature.
- Keep documentation synchronized with implementation.

## Implementation workflow

For every phase:

1. Inspect the existing repository.
2. Create or update an implementation plan.
3. Break work into small tasks.
4. Implement one logical task at a time.
5. Add tests.
6. Run tests.
7. Fix failures.
8. Update documentation.
9. Report completed work and remaining risks.

Do not silently skip failed tests.

Do not claim a feature is complete without validating it.

## Critical constraints

- The target is Apple Silicon M1 with 16 GB RAM.
- Do not assume M1 Max performance.
- Do not run multiple large LLMs simultaneously.
- Do not block SwiftUI's main thread.
- Do not block audio capture callbacks.
- Do not save raw audio by default.
- Do not send user data to cloud services.
- Do not generate suggestions from every partial ASR event.
- Do not allow the overlay to steal focus during normal operation.
- Do not automatically interact with third-party applications.

## First task

Do not start by implementing the complete application.

Start with Phase 0 — Technical Spike.

Create:

1. Repository structure.
2. AGENTS.md.
3. SPEC.md.
4. Technical spike implementation plan.
5. ADR templates.
6. Benchmark methodology.
7. Initial macOS project.
8. Initial Python runtime.
9. ScreenCaptureKit proof of concept.
10. Swift ↔ Python WebSocket proof of concept.

Then implement and benchmark the highest-risk components.

At the end of Phase 0, provide:

- What was implemented.
- What was tested.
- Actual benchmark results.
- Memory usage.
- Latency measurements.
- Compatibility issues.
- Recommended production ASR model.
- Recommended production LLM model.
- Updated architecture decisions.
- Remaining risks.
- Next implementation tasks.

Do not fabricate benchmark results. Clearly distinguish measured values from estimates.

**The primary goal is a working, reliable local macOS conversation assistant — not a demo UI or a collection of disconnected prototypes.**