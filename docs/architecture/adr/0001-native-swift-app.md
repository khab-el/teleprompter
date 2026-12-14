# ADR-0001: Native Swift/AppKit application instead of Electron

- Status: Accepted
- Date: 2026-12-12
- Validation status: Partially validated (app builds and runs as a menu-bar accessory with an NSPanel overlay; focus behavior with conferencing apps not yet validated)

## Context

The overlay must float above conferencing apps without stealing focus, capture system audio via
ScreenCaptureKit and microphone via AVAudioEngine, register global shortcuts and stay light on a
16 GB machine that also runs a 4B LLM and ASR.

## Decision

Swift + SwiftUI for views, AppKit (`NSPanel`) for window behavior, built with SwiftPM
(`apps/macos`). The app runs as an accessory (`LSUIElement`, no Dock icon).

## Alternatives

- Electron/Tauri: extra 200–400 MB RSS, indirect access to ScreenCaptureKit/AVAudioEngine through
  native modules, weaker control over non-activating panels.
- Python UI (PyObjC/Qt): poor native integration, fragile packaging.

## Trade-offs

macOS-only (acceptable per SPEC §2.2). Two languages in the repo (Swift + Python).

## Consequences

SwiftPM is used instead of an `.xcodeproj` so the project builds with Command Line Tools only;
`scripts/build_app.sh` assembles and ad-hoc signs the `.app`. An Xcode project can be added in
Phase 8 for notarization if needed.

## Validation

- `swift build` with CLT 6.3.3 succeeds; 15 Swift tests pass.
- Pending: focus/overlay behavior with Zoom, Meet (browser), Teams — Phase 0 checklist.
