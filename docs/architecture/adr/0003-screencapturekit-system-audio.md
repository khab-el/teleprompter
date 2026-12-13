# ADR-0003: ScreenCaptureKit for system audio

- Status: Accepted (pending manual validation)
- Date: 2026-12-12
- Validation status: Partially validated (local playback captured and transcribed live; conferencing apps and device switching pending)

## Context

The remote participants' voices arrive through system audio output. macOS has no public loopback
device; options are ScreenCaptureKit (macOS 13+), Core Audio process taps (macOS 14.2+), or a
virtual driver (BlackHole).

## Decision

`SystemAudioCapture` uses `SCStream` with `capturesAudio = true`,
`excludesCurrentProcessAudio = true`, a display content filter, 48 kHz stereo (converted to the
canonical 16 kHz mono by `CanonicalAudioConverter`). Only an `.audio` stream output is
registered; video is configured at 2×2 px / 1 fps (it cannot be disabled entirely) and frames
are never delivered to the app. Stream errors trigger restart with exponential backoff; default
output device changes are observed via Core Audio for diagnostics.

## Alternatives

- **Core Audio process taps** (`AudioHardwareCreateProcessTap`, macOS 14.2+): audio-only, needs only
  the "System Audio Recording Only" permission, can target specific processes. Strong candidate if
  SCK permission UX or video overhead proves problematic — evaluate in Phase 2.
- Virtual audio driver: requires a kernel/driver install and user routing changes — rejected.

## Trade-offs

SCK requires the "Screen & System Audio Recording" permission, which users may find alarming for
an audio app; on macOS 15+ the system periodically re-confirms it.

## Consequences

Permission onboarding must explain why the permission is needed (docs/permissions.md).
The overlay sets `sharingType = .none`; whether screen sharing in each conferencing app honors it
must be checked manually.

## Validation

- Compiles against the macOS 26 SDK with deployment target 14.
- `sck-spike` implemented (stats, restarts, device changes, optional WAV dump).
- Measured (M1 Pro, macOS 26.7, built-in speakers, `afplay` playback): start 250–360 ms,
  0 sequence gaps, 0 conversion errors; forced stream restarts 197–240 ms; SCK delivers
  16 kHz mono directly when requested (no app-side resampling).
- Live end-to-end (`ipc-spike --system --asr`): 393/393 chunks delivered, speech end → final
  transcript p50 0.94 s / p95 1.25 s, transcripts correct.
- Pending (manual): Zoom / Meet / Teams / browser calls, headphones, Bluetooth (HFP), an
  output-device switch mid-stream, first-run permission prompt. See docs/phase-0-plan.md.
