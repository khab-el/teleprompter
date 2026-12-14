# ADR-0010: NSPanel-based non-activating overlay

- Status: Accepted (pending manual validation)
- Date: 2026-12-12
- Validation status: Partially validated (implemented; behavior over conferencing apps unverified)

## Decision

`OverlayPanel` is an `NSPanel` with `.nonactivatingPanel`, `level = .floating`,
`hidesOnDeactivate = false`, `collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary,
.stationary, .ignoresCycle]`, `canBecomeKey/Main = false`, frame autosave, SwiftUI content via
`NSHostingView`, `sharingType = .none`. The app is an accessory (`LSUIElement`). Global shortcuts
use Carbon `RegisterEventHotKey` (no Accessibility permission; conflicts reported).

Phase 5: shortcuts are user-configurable (`ShortcutSet`, Settings window); compact and full modes
keep separate autosaved frames; the frame is refit onto an existing display on launch and on
display changes (`OverlayGeometry`); opacity is applied to the whole panel via `alphaValue`.
See [phase-5-report](../../phase-5-report.md).

## Open questions (Phase 0 checklist)

- Does the panel stay above full-screen Zoom/Teams windows and Keynote presenter mode?
- Draft Mode needs text input, which requires a key window: plan is a separate, explicitly
  activated input panel so the overlay itself never takes focus.
- Is the panel hidden from the user's screen share in Zoom, Meet (Chrome) and Teams with
  `sharingType = .none`? If not, document the limitation and rely on ⌥Space to hide.

## Alternatives

`NSWindow` with `.floating` level (activates on click); a full-screen transparent window (intrusive).
