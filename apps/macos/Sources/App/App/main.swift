import AppKit
import SwiftUI
import TeleprompterCore

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    let model = AppModel()
    private var panel: OverlayPanel!
    private var statusItem: NSStatusItem!
    private var hotkeys: HotkeyManager!
    private var historyItem: NSMenuItem!
    private var transcriptsItem: NSMenuItem!

    func applicationDidFinishLaunching(_ notification: Notification) {
        panel = OverlayPanel(rootView: OverlayView(model: model))
        panel.orderFrontRegardless()
        setupStatusItem()
        hotkeys = HotkeyManager { [weak self] action in
            Task { @MainActor in self?.handle(action) }
        }
        hotkeys.registerDefaults()
        if !hotkeys.failures.isEmpty {
            model.banner = "Shortcut conflicts: \(hotkeys.failures.joined(separator: ", "))"
        }
        Task { await model.startRuntime() }
    }

    func applicationWillTerminate(_ notification: Notification) {
        hotkeys.unregisterAll()
        model.shutdown()
    }

    private func handle(_ action: HotkeyAction) {
        switch action {
        case .toggleOverlay: panel.toggle()
        case .togglePause: model.togglePause()
        case .toggleDraft: Task { await model.toggleDraft() }
        case .dismiss: model.dismiss()
        case .regenerate: model.regenerate()
        case .previousSuggestion: model.showPreviousSuggestion()
        case .nextSuggestion: model.showNextSuggestion()
        }
    }

    private func setupStatusItem() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.button?.title = "TP"
        let menu = NSMenu()
        menu.addItem(item("Start / Stop Session", #selector(toggleSession), "s"))
        menu.addItem(item("Pause / Resume (⌥P)", #selector(togglePause), ""))
        menu.addItem(item("Show / Hide Overlay (⌥Space)", #selector(toggleOverlay), ""))
        menu.addItem(item("Compact Mode", #selector(toggleCompact), ""))
        menu.addItem(item("Clear Conversation", #selector(clearConversation), ""))
        menu.addItem(item("Suggest Reply (⌥↩)", #selector(regenerate), ""))
        menu.addItem(item("Your Name…", #selector(editUserName), ""))
        menu.addItem(.separator())
        historyItem = item("Save Session History", #selector(toggleHistory), "")
        transcriptsItem = item("Save Transcripts in History", #selector(toggleTranscripts), "")
        menu.addItem(historyItem)
        menu.addItem(transcriptsItem)
        menu.addItem(item("Delete All History…", #selector(deleteAllHistory), ""))
        refreshPrivacyItems()
        let opacity = NSMenuItem(title: "Opacity", action: nil, keyEquivalent: "")
        let sub = NSMenu()
        for value in [1.0, 0.85, 0.7, 0.5] {
            let i = item("\(Int(value * 100))%", #selector(setOpacity(_:)), "")
            i.representedObject = value
            sub.addItem(i)
        }
        opacity.submenu = sub
        menu.addItem(opacity)
        menu.addItem(.separator())
        menu.addItem(item("Quit", #selector(quit), "q"))
        statusItem.menu = menu
    }

    private func item(_ title: String, _ action: Selector, _ key: String) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
        i.target = self
        return i
    }

    @objc private func toggleSession() { Task { await model.toggleSession() } }
    @objc private func togglePause() { model.togglePause() }
    @objc private func toggleOverlay() { panel.toggle() }
    @objc private func toggleCompact() { model.toggleCompact() }
    @objc private func setOpacity(_ sender: NSMenuItem) { model.setOpacity(sender.representedObject as? Double ?? 1) }
    @objc private func quit() { NSApp.terminate(nil) }
    @objc private func clearConversation() { model.clearConversation() }
    @objc private func regenerate() { model.regenerate() }

    @objc private func editUserName() {
        let alert = NSAlert()
        alert.messageText = "Your name"
        alert.informativeText = "Questions addressed to someone else by name (\"Anna, …?\") get no suggestion. "
            + "Enter your name as colleagues say it, so questions addressed to you still do."
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 240, height: 24))
        field.stringValue = model.userName
        field.placeholderString = "e.g. Eldar"
        alert.accessoryView = field
        alert.addButton(withTitle: "Save")
        alert.addButton(withTitle: "Cancel")
        // A menu-bar accessory app must activate to receive keyboard input in the alert.
        NSApp.activate(ignoringOtherApps: true)
        alert.window.initialFirstResponder = field
        if alert.runModal() == .alertFirstButtonReturn { model.setUserName(field.stringValue) }
    }

    @objc private func toggleHistory() {
        model.setPersistence(history: !model.persistHistory, transcripts: model.persistTranscripts)
        refreshPrivacyItems()
    }

    @objc private func toggleTranscripts() {
        model.setPersistence(history: model.persistHistory, transcripts: !model.persistTranscripts)
        refreshPrivacyItems()
    }

    @objc private func deleteAllHistory() {
        let alert = NSAlert()
        alert.messageText = "Delete all saved sessions?"
        alert.informativeText = "This permanently removes every saved session, transcript and suggestion from this Mac."
        alert.addButton(withTitle: "Delete")
        alert.addButton(withTitle: "Cancel")
        alert.alertStyle = .warning
        if alert.runModal() == .alertFirstButtonReturn { model.deleteAllHistory() }
    }

    private func refreshPrivacyItems() {
        historyItem.state = model.persistHistory ? .on : .off
        transcriptsItem.state = model.persistTranscripts ? .on : .off
        transcriptsItem.isEnabled = model.persistHistory
    }
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    let delegate = AppDelegate()
    app.delegate = delegate
    // Menu-bar accessory: no Dock icon, never activates over the conferencing app.
    app.setActivationPolicy(.accessory)
    app.run()
}
