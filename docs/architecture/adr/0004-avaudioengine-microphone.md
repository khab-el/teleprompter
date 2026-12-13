# ADR-0004: AVAudioEngine for microphone capture

- Status: Accepted (pending manual validation)
- Date: 2026-12-12
- Validation status: Partially validated (built-in mic capture; device switching pending)

## Context

Microphone audio is used for Draft Mode and must stay separate from system audio.

## Decision

`MicrophoneCapture` installs a tap on `AVAudioEngine.inputNode` (~100 ms buffers), converts to
the canonical format and timestamps with `AVAudioTime.hostTime`. On
`AVAudioEngineConfigurationChange` it rebuilds the engine (new default device) with retries.

## Alternatives

AUHAL/Core Audio directly (more control, more code); AVCaptureSession (heavier, video-oriented).

## Trade-offs

AVAudioEngine follows the system default input; explicit device selection needs
`kAudioOutputUnitProperty_CurrentDevice` on the input unit (Phase 2).

## Validation

Measured: built-in microphone, 48 kHz → 16 kHz mono, 0 sequence gaps, chunk timestamp jitter 0.00 ms
over 8 s. Pending: AirPods (HFP switch), USB mic, switching the default input while running,
first-run permission prompt.
