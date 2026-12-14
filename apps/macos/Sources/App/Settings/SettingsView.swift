import AppKit
import Carbon.HIToolbox
import SwiftUI
import TeleprompterCore

/// Regular (activating) window: unlike the overlay it needs keyboard input.
@MainActor
final class SettingsWindowController {
    private var window: NSWindow?
    private let model: AppModel
    private let suspendHotkeys: (Bool) -> Void

    /// `suspendHotkeys(true)` while a shortcut is being recorded, so the global
    /// hotkey does not fire instead of reaching the recorder.
    init(model: AppModel, suspendHotkeys: @escaping (Bool) -> Void) {
        self.model = model
        self.suspendHotkeys = suspendHotkeys
    }

    func show() {
        if window == nil {
            let window = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: 460, height: 520),
                styleMask: [.titled, .closable],
                backing: .buffered,
                defer: false
            )
            window.title = "AI Teleprompter Settings"
            window.isReleasedWhenClosed = false
            window.contentView = NSHostingView(rootView: SettingsView(model: model, suspendHotkeys: suspendHotkeys))
            window.center()
            self.window = window
        }
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
}

struct SettingsView: View {
    @ObservedObject var model: AppModel
    let suspendHotkeys: (Bool) -> Void
    @State private var recording: HotkeyAction?
    @State private var monitor: Any?
    @State private var errors: [HotkeyAction: String] = [:]
    @State private var name = ""

    var body: some View {
        Form {
            Section {
                ForEach(HotkeyAction.allCases, id: \.self) { action in
                    LabeledContent(action.title) {
                        VStack(alignment: .trailing, spacing: 2) {
                            Button(recording == action ? "Type shortcut…" : model.shortcuts[action].label) {
                                recording == action ? stopRecording() : startRecording(action)
                            }
                            .frame(minWidth: 110)
                            if let message = errors[action] ?? model.hotkeyFailures[action] {
                                Text(message).font(.caption).foregroundStyle(.red)
                            }
                        }
                    }
                }
                Button("Restore Defaults") {
                    stopRecording()
                    errors = [:]
                    model.resetShortcuts()
                }
            } header: {
                Text("Global shortcuts")
            } footer: {
                Text("Work while other apps are active. Click a shortcut, then press the new combination "
                    + "with ⌃, ⌥ or ⌘ (⎋ cancels).")
                    .font(.caption).foregroundStyle(.secondary)
            }

            Section("Overlay") {
                LabeledContent("Opacity") {
                    Slider(
                        value: Binding(get: { model.opacity }, set: { model.setOpacity($0) }),
                        in: AppModel.opacityRange
                    )
                    Text("\(Int(model.opacity * 100))%").monospacedDigit().frame(width: 40, alignment: .trailing)
                }
                Toggle("Compact mode", isOn: Binding(get: { model.compact }, set: { _ in model.toggleCompact() }))
            }

            Section {
                TextField("Your name", text: $name, prompt: Text("e.g. Eldar"))
                    .onSubmit { model.setUserName(name) }
            } header: {
                Text("You")
            } footer: {
                Text("Questions addressed to someone else by name get no suggestion.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
        .frame(width: 460)
        .fixedSize(horizontal: false, vertical: true)
        .onAppear { name = model.userName }
        .onDisappear {
            stopRecording()
            if name != model.userName { model.setUserName(name) }
        }
    }

    private func startRecording(_ action: HotkeyAction) {
        stopRecording()
        recording = action
        errors[action] = nil
        suspendHotkeys(true)
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            let modifiers = Self.modifiers(event.modifierFlags)
            if event.keyCode == UInt16(kVK_Escape), modifiers.isEmpty {
                stopRecording()
                return nil
            }
            do throws(ShortcutSet.UpdateError) {
                try model.setShortcut(Shortcut(keyCode: Int(event.keyCode), modifiers: modifiers), for: action)
            } catch {
                switch error {
                case .needsModifier: errors[action] = "Add ⌃, ⌥ or ⌘."
                case .usedBy(let other): errors[action] = "Already used by “\(other.title)”."
                }
            }
            stopRecording()
            return nil
        }
    }

    private func stopRecording() {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
        if recording != nil {
            recording = nil
            suspendHotkeys(false)
        }
    }

    private static func modifiers(_ flags: NSEvent.ModifierFlags) -> ShortcutModifiers {
        var result: ShortcutModifiers = []
        if flags.contains(.control) { result.insert(.control) }
        if flags.contains(.option) { result.insert(.option) }
        if flags.contains(.shift) { result.insert(.shift) }
        if flags.contains(.command) { result.insert(.command) }
        return result
    }
}
