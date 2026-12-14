# Phase 5 report — Native overlay

Branch: `phase-5-native-overlay`. Machine: Apple M1 Pro 16 GB, macOS 26.7, single built-in display.

Most of the overlay shell (non-activating `NSPanel`, Carbon hotkeys, compact flag, opacity presets)
existed since Phase 0. This phase completes SPEC §3.2, §4 and the Phase 5 task list.

## Implemented

| SPEC item | Implementation |
|---|---|
| NSPanel, non-activating | `OverlayPanel` (`Overlay/OverlayController.swift`): `.nonactivatingPanel`, `level = .floating`, `hidesOnDeactivate = false`, `canJoinAllSpaces + fullScreenAuxiliary`, `canBecomeKey/Main = false`, `sharingType = .none`. Unchanged from Phase 0 |
| Suggestion rendering | Unchanged from Phase 4 (`SuggestionDeck`); shortcut hints in buttons and messages now show the user's configured shortcuts |
| Compact and full modes | Header button, menu item and Settings toggle. Each mode remembers its own frame (`TeleprompterOverlay`, `TeleprompterOverlay.compact`); a mode used for the first time keeps the top-left corner and takes its default height (230 / 420 pt). Compact hides THEY ASKED / ALTERNATIVE / BUY TIME and limits the transcript |
| Dragging and resizing | Drag by background, resize by edges; min 320×120 (compact) / 320×200 (full) |
| Multiple displays | `OverlayGeometry.fit` (TeleprompterCore): on launch, mode switch and `didChangeScreenParametersNotification`, the frame is moved (and shrunk if needed) fully onto the display it overlaps most; a frame left on a disconnected display goes to the top-right of the main display |
| Opacity | Applied to the whole panel (`alphaValue`), including the background; 30–100 % slider in Settings, presets in the menu |
| Global shortcuts | Configurable in **Settings…** (⌘, in the TP menu): click a shortcut, press a new combination. `ShortcutSet` (TeleprompterCore) rejects shortcuts without ⌃/⌥/⌘ and duplicates; a corrupted preference falls back to the defaults. Global hotkeys are suspended while recording. Shortcuts the system refuses (taken by another app) are shown in Settings and in the overlay banner |
| ⌥⎋ | Clears the current suggestion / message; when nothing is shown, hides the overlay (SPEC §4 "Clear current suggestion / dismiss overlay") |
| Status indicators | `RuntimeHealth` (TeleprompterCore) derives per-component status only from supervisor states and runtime events: **RT** (runtime link), **ASR**, **LLM** (loading / ready / unavailable — only load failures, not per-chunk errors), **AUD** (system audio: listening / paused / reconnecting / permission denied), **MIC** in Draft Mode. Hover shows details. The menu-bar title is a listening indicator: `TP ●` listening, `TP ❚❚` paused, `TP ✎` draft, `TP ⚠` error. First-launch setup progress has its own line |
| Overlay hide/show | ⌥Space, header button (eye), menu |

## Tests

- Swift **37** (was 26): `RuntimeHealthTests` (model lifecycle per component, only load failures mark a
  model unavailable, capture events incl. recovery while paused, runtime restart), `ShortcutTests`
  (SPEC defaults and labels, missing modifier and conflict rejection, JSON round trip and fallback on
  bad data), `OverlayGeometryTests` (visible frame kept, straddling frame moved to the dominant
  display, frame on a disconnected display, oversize frame, compact resize anchor).
- Python 118 — unchanged.

## Verified on this Mac

| Check | Result |
|---|---|
| Overlay window level / capture exclusion | `CGWindowListCopyWindowInfo`: layer 3 (floating), `kCGWindowSharingState = 0` (excluded from capture) |
| Opacity | preference 0.5 → window alpha 0.5 |
| First launch position | top-right, 24 pt margin |
| Frame saved on a missing display | restored on screen (compact frame at −3000,−900 → visible) |
| Per-mode frames | found and fixed during testing: the first switch to compact overwrote the full frame, because the autosave name was changed after resizing |

## Acceptance criteria

| Criterion | Status |
|---|---|
| Overlay stays on top | ✅ floating level; above full-screen conferencing apps — manual check pending |
| Overlay does not steal focus during normal updates | ✅ by design (`canBecomeKey = false`, non-activating); typing in Zoom/Meet while it updates — manual check pending |
| Overlay can be hidden and shown | ✅ ⌥Space, ⌥⎋ when empty, header button, menu |
| Shortcuts work when another application is active | ✅ Carbon hot keys (system-wide, no Accessibility permission) |
| Suggestions update without blocking the UI | ✅ events hop to the main actor asynchronously; generation and ASR run in the runtime process |

## Known limitations

- Not yet validated in Zoom / Meet / Teams: staying above their full-screen windows, and whether
  their screen share honors `sharingType = .none` (see [permissions](permissions.md)).
- Multi-display behavior is unit-tested; tested on hardware only with a single display.
- Shortcuts are layout-independent key codes; the label shows the US key name (e.g. ⌥D on a
  Russian layout is the key labelled В).
