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

## Open questions (Phase 0 checklist)

- Does the panel stay above full-screen Zoom/Teams windows and Keynote presenter mode?
- Draft Mode needs text input, which requires a key window: plan is a separate, explicitly
  activated input panel so the overlay itself never takes focus.
- Is the panel hidden from the user's screen share in Zoom, Meet (Chrome) and Teams with
  `sharingType = .none`? If not, document the limitation and rely on ⌥Space to hide.

## Alternatives

`NSWindow` with `.floating` level (activates on click); a full-screen transparent window (intrusive).
