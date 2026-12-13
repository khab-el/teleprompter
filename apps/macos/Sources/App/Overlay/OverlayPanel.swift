import AppKit
import SwiftUI

/// Floating, non-activating overlay. It never becomes key or main, so showing or
/// updating it does not steal keyboard focus from the conferencing app.
final class OverlayPanel: NSPanel {
    init<Content: View>(rootView: Content) {
        super.init(
            contentRect: NSRect(x: 0, y: 0, width: 380, height: 420),
            styleMask: [.nonactivatingPanel, .titled, .resizable, .fullSizeContentView, .utilityWindow],
            backing: .buffered,
            defer: false
        )
        isFloatingPanel = true
        level = .floating
        hidesOnDeactivate = false
        becomesKeyOnlyIfNeeded = true
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        isMovableByWindowBackground = true
        titleVisibility = .hidden
        titlebarAppearsTransparent = true
        standardWindowButton(.closeButton)?.isHidden = true
        standardWindowButton(.miniaturizeButton)?.isHidden = true
        standardWindowButton(.zoomButton)?.isHidden = true
        backgroundColor = NSColor.windowBackgroundColor.withAlphaComponent(0.92)
        minSize = NSSize(width: 280, height: 160)
        // Ask the window server to exclude the panel from screen capture. Whether a
        // given capture path honors this must be validated per app (see docs/permissions.md).
        sharingType = .none
        contentView = NSHostingView(rootView: rootView)
        setFrameAutosaveName("TeleprompterOverlay")
        if !setFrameUsingName("TeleprompterOverlay") {
            positionTopRight()
        }
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    func toggle() {
        if isVisible { orderOut(nil) } else { orderFrontRegardless() }
    }

    private func positionTopRight() {
        guard let screen = NSScreen.main?.visibleFrame else { return }
        setFrameOrigin(NSPoint(x: screen.maxX - frame.width - 24, y: screen.maxY - frame.height - 24))
    }
}
