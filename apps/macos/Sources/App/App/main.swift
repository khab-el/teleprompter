import AppKit
import Combine
import SwiftUI
import TeleprompterCore

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let model = AppModel()
    private var overlay: OverlayController!
    private var settings: SettingsWindowController!
    private var statusItem: NSStatusItem!
    private var hotkeys: HotkeyManager!
    private var historyItem: NSMenuItem!
    private var transcriptsItem: NSMenuItem!
    /// Menu items whose title shows the current shortcut of an action.
    private var shortcutItems: [(NSMenuItem, String, HotkeyAction)] = []
    private var subscriptions: Set<AnyCancellable> = []

    func applicationDidFinishLaunching(_ notification: Notification) {
        overlay = OverlayController(model: model) { [weak self] in self?.settings.show() }
        overlay.show()
        hotkeys = HotkeyManager { [weak self] action in
            Task { @MainActor in self?.handle(action) }
        }
        settings = SettingsWindowController(model: model) { [weak self] suspended in
            guard let self else { return }
            if suspended { hotkeys.unregisterHotkeys() } else { registerHotkeys() }
        }
        setupStatusItem()
        registerHotkeys()
        model.$shortcuts.dropFirst().sink { [weak self] _ in
            // Published values change before they are stored; read the new set on the next turn.
            Task { @MainActor in self?.registerHotkeys() }
        }.store(in: &subscriptions)
        model.$state.sink { [weak self] state in self?.updateStatusTitle(state) }.store(in: &subscriptions)
        Task { await model.startRuntime() }
    }

    private func registerHotkeys() {
        hotkeys.register(model.shortcuts)
        model.hotkeyFailures = hotkeys.failures.mapValues(HotkeyManager.describe)
        if !hotkeys.failures.isEmpty {
            let list = hotkeys.failures.keys
                .sorted { $0.rawValue < $1.rawValue }
                .map { model.shortcuts[$0].label }
                .joined(separator: ", ")
            model.banner = "Shortcuts unavailable: \(list). Change them in Settings."
        }
    }

    /// Menu-bar title doubles as a listening indicator (docs/permissions.md).
    private func updateStatusTitle(_ state: AppState) {
        let suffix: String
        switch state {
        case .idle: suffix = ""
        case .initializing: suffix = " …"
        case .listening, .transcribing, .thinking, .suggestionReady: suffix = " ●"
        case .draftMode: suffix = " ✎"
        case .paused: suffix = " ❚❚"
        case .error: suffix = " ⚠"
        }
        statusItem.button?.title = "TP" + suffix
        statusItem.button?.toolTip = "AI Teleprompter — \(state.rawValue)"
    }

    func applicationWillTerminate(_ notification: Notification) {
        hotkeys.unregisterAll()
        model.shutdown()
    }

    private func handle(_ action: HotkeyAction) {
        switch action {
        case .toggleOverlay: overlay.toggle()
        case .togglePause: model.togglePause()
        case .toggleDraft: Task { await model.toggleDraft() }
        case .dismiss: if !model.dismiss() { overlay.hide() }
        case .regenerate: model.regenerate()
        case .previousSuggestion: model.showPreviousSuggestion()
        case .nextSuggestion: model.showNextSuggestion()
        }
    }

    private func setupStatusItem() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.button?.title = "TP"
        let menu = NSMenu()
        menu.delegate = self
        menu.addItem(item("Start / Stop Session", #selector(toggleSession), "s"))
        menu.addItem(shortcutItem("Pause / Resume", .togglePause, #selector(togglePause)))
        menu.addItem(shortcutItem("Show / Hide Overlay", .toggleOverlay, #selector(toggleOverlay)))
        compactItem = item("Compact Mode", #selector(toggleCompact), "")
        menu.addItem(compactItem)
        menu.addItem(item("Clear Conversation", #selector(clearConversation), ""))
        menu.addItem(shortcutItem("Suggest Reply", .regenerate, #selector(regenerate)))
        menu.addItem(item("Your Name…", #selector(editUserName), ""))
        menu.addItem(item("Settings…", #selector(openSettings), ","))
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
            opacityItems.append(i)
            sub.addItem(i)
        }
        opacity.submenu = sub
        menu.addItem(opacity)
        menu.addItem(.separator())
        menu.addItem(item("Quit", #selector(quit), "q"))
        statusItem.menu = menu
    }

    private var compactItem: NSMenuItem!

    private func shortcutItem(_ title: String, _ hotkey: HotkeyAction, _ action: Selector) -> NSMenuItem {
        let i = item(title, action, "")
        shortcutItems.append((i, title, hotkey))
        return i
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        for (menuItem, title, action) in shortcutItems {
            menuItem.title = "\(title) (\(model.shortcuts[action].label))"
        }
        compactItem.state = model.compact ? .on : .off
        opacityItems.forEach { $0.state = abs(($0.representedObject as? Double ?? 0) - model.opacity) < 0.01 ? .on : .off }
    }

    private var opacityItems: [NSMenuItem] = []

    private func item(_ title: String, _ action: Selector, _ key: String) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
        i.target = self
        return i
    }

    @objc private func toggleSession() { Task { await model.toggleSession() } }
    @objc private func togglePause() { model.togglePause() }
    @objc private func toggleOverlay() { overlay.toggle() }
    @objc private func openSettings() { settings.show() }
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
