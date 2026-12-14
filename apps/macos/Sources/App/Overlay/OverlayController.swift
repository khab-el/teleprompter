import AppKit
import Combine
import SwiftUI
import TeleprompterCore

/// Floating, non-activating overlay. It never becomes key or main, so showing or
/// updating it does not steal keyboard focus from the conferencing app.
final class OverlayPanel: NSPanel {
    init<Content: View>(rootView: Content) {
        super.init(
            contentRect: NSRect(x: 0, y: 0, width: 380, height: OverlayController.fullHeight),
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
        // Ask the window server to exclude the panel from screen capture. Whether a
        // given capture path honors this must be validated per app (see docs/permissions.md).
        sharingType = .none
        contentView = NSHostingView(rootView: rootView)
    }

    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

/// Owns the overlay panel: visibility, opacity, per-mode frames and display changes.
@MainActor
final class OverlayController {
    static let fullHeight: CGFloat = 420
    static let compactHeight: CGFloat = 230
    private static let fullFrameName = "TeleprompterOverlay"
    private static let compactFrameName = "TeleprompterOverlay.compact"

    let panel: OverlayPanel
    private let model: AppModel
    private var subscriptions: Set<AnyCancellable> = []

    init(model: AppModel, onOpenSettings: @escaping () -> Void) {
        self.model = model
        panel = OverlayPanel(rootView: EmptyView())
        panel.contentView = NSHostingView(rootView: OverlayView(
            model: model,
            onHide: { [weak self] in self?.hide() },
            onOpenSettings: onOpenSettings
        ))
        applyMode(model.compact, initial: true)
        model.$opacity
            .sink { [weak self] value in self?.panel.alphaValue = value }
            .store(in: &subscriptions)
        model.$compact
            .dropFirst()
            .removeDuplicates()
            .sink { [weak self] compact in self?.applyMode(compact, initial: false) }
            .store(in: &subscriptions)
        NotificationCenter.default
            .publisher(for: NSApplication.didChangeScreenParametersNotification)
            .sink { [weak self] _ in self?.keepOnScreen() }
            .store(in: &subscriptions)
    }

    var isVisible: Bool { panel.isVisible }

    func show() { panel.orderFrontRegardless() }
    func hide() { panel.orderOut(nil) }
    func toggle() { if panel.isVisible { hide() } else { show() } }

    /// Each mode remembers its own frame; a mode used for the first time keeps the
    /// current top-left corner and switches to its default height.
    private func applyMode(_ compact: Bool, initial: Bool) {
        let name = compact ? Self.compactFrameName : Self.fullFrameName
        // Detach the previous mode's autosave name first, or the resize below would overwrite its frame.
        panel.setFrameAutosaveName("")
        panel.minSize = NSSize(width: 320, height: compact ? 120 : 200)
        if !panel.setFrameUsingName(name) {
            if initial {
                panel.setContentSize(NSSize(width: 380, height: compact ? Self.compactHeight : Self.fullHeight))
                positionTopRight()
            } else {
                let height = compact ? Self.compactHeight : Self.fullHeight
                panel.setFrame(OverlayGeometry.resized(panel.frame, height: height), display: true)
            }
        }
        // Set after restoring: assigning an autosave name saves the current frame under it.
        panel.setFrameAutosaveName(name)
        keepOnScreen()
    }

    private func keepOnScreen() {
        let screens = NSScreen.screens.map(\.visibleFrame)
        guard let fallback = NSScreen.main?.visibleFrame ?? screens.first else { return }
        let fitted = OverlayGeometry.fit(panel.frame, screens: screens, fallback: fallback)
        if fitted != panel.frame { panel.setFrame(fitted, display: true) }
    }

    private func positionTopRight() {
        guard let screen = NSScreen.main?.visibleFrame else { return }
        panel.setFrameOrigin(NSPoint(x: screen.maxX - panel.frame.width - 24, y: screen.maxY - panel.frame.height - 24))
    }
}
