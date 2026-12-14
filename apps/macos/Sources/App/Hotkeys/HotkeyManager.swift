import Carbon.HIToolbox
import Foundation
import TeleprompterCore

/// Global shortcuts via Carbon RegisterEventHotKey: works while other apps are
/// active, needs no Accessibility permission and only lives as long as this process.
final class HotkeyManager {
    private var refs: [EventHotKeyRef] = []
    private var handlerRef: EventHandlerRef?
    private let handler: (HotkeyAction) -> Void
    /// Actions whose shortcut could not be registered, with the Carbon status.
    private(set) var failures: [HotkeyAction: OSStatus] = [:]

    init(handler: @escaping (HotkeyAction) -> Void) {
        self.handler = handler
    }

    /// Replaces all registrations with `shortcuts`.
    func register(_ shortcuts: ShortcutSet) {
        installHandler()
        unregisterHotkeys()
        failures = [:]
        for action in HotkeyAction.allCases {
            let shortcut = shortcuts[action]
            var ref: EventHotKeyRef?
            let id = EventHotKeyID(signature: OSType(0x5450_524D), id: action.rawValue)  // 'TPRM'
            let status = RegisterEventHotKey(
                UInt32(shortcut.keyCode), Self.carbonModifiers(shortcut.modifiers), id, GetApplicationEventTarget(), 0, &ref
            )
            if status == noErr, let ref {
                refs.append(ref)
            } else {
                // eventHotKeyExistsErr (-9878) means another app already owns the combination.
                failures[action] = status
            }
        }
    }

    /// Suspends shortcuts (e.g. while recording a new one) without removing the event handler.
    func unregisterHotkeys() {
        refs.forEach { UnregisterEventHotKey($0) }
        refs.removeAll()
    }

    func unregisterAll() {
        unregisterHotkeys()
        if let handlerRef { RemoveEventHandler(handlerRef) }
        handlerRef = nil
    }

    static func describe(_ status: OSStatus) -> String {
        status == OSStatus(eventHotKeyExistsErr) ? "taken by another app" : "unavailable (status \(status))"
    }

    private static func carbonModifiers(_ modifiers: ShortcutModifiers) -> UInt32 {
        var flags = 0
        if modifiers.contains(.command) { flags |= cmdKey }
        if modifiers.contains(.option) { flags |= optionKey }
        if modifiers.contains(.control) { flags |= controlKey }
        if modifiers.contains(.shift) { flags |= shiftKey }
        return UInt32(flags)
    }

    private func installHandler() {
        guard handlerRef == nil else { return }
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let context = Unmanaged.passUnretained(self).toOpaque()
        InstallEventHandler(GetApplicationEventTarget(), { _, event, context in
            guard let event, let context else { return OSStatus(eventNotHandledErr) }
            var id = EventHotKeyID()
            GetEventParameter(
                event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                nil, MemoryLayout<EventHotKeyID>.size, nil, &id
            )
            let manager = Unmanaged<HotkeyManager>.fromOpaque(context).takeUnretainedValue()
            if let action = HotkeyAction(rawValue: id.id) { manager.handler(action) }
            return noErr
        }, 1, &spec, context, &handlerRef)
    }
}
