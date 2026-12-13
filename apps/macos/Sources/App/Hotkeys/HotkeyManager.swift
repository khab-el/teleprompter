import Carbon.HIToolbox
import Foundation

enum HotkeyAction: UInt32, CaseIterable {
    case toggleOverlay = 1
    case toggleDraft
    case regenerate
    case togglePause
    case previousSuggestion
    case nextSuggestion
    case dismiss

    /// Defaults from SPEC §4 (all with Option).
    var defaultKeyCode: Int {
        switch self {
        case .toggleOverlay: return kVK_Space
        case .toggleDraft: return kVK_ANSI_D
        case .regenerate: return kVK_Return
        case .togglePause: return kVK_ANSI_P
        case .previousSuggestion: return kVK_UpArrow
        case .nextSuggestion: return kVK_DownArrow
        case .dismiss: return kVK_Escape
        }
    }

    var label: String {
        switch self {
        case .toggleOverlay: return "⌥Space"
        case .toggleDraft: return "⌥D"
        case .regenerate: return "⌥↩"
        case .togglePause: return "⌥P"
        case .previousSuggestion: return "⌥↑"
        case .nextSuggestion: return "⌥↓"
        case .dismiss: return "⌥⎋"
        }
    }
}

/// Global shortcuts via Carbon RegisterEventHotKey: works while other apps are
/// active, needs no Accessibility permission and only lives as long as this process.
final class HotkeyManager {
    private var refs: [EventHotKeyRef] = []
    private var handlerRef: EventHandlerRef?
    private let handler: (HotkeyAction) -> Void
    private(set) var failures: [String] = []

    init(handler: @escaping (HotkeyAction) -> Void) {
        self.handler = handler
    }

    func registerDefaults() {
        installHandler()
        for action in HotkeyAction.allCases {
            var ref: EventHotKeyRef?
            let id = EventHotKeyID(signature: OSType(0x5450_524D), id: action.rawValue)  // 'TPRM'
            let status = RegisterEventHotKey(
                UInt32(action.defaultKeyCode), UInt32(optionKey), id, GetApplicationEventTarget(), 0, &ref
            )
            if status == noErr, let ref {
                refs.append(ref)
            } else {
                // eventHotKeyExistsErr (-9878) means another app already owns the combination.
                failures.append("\(action.label) (status \(status))")
            }
        }
    }

    func unregisterAll() {
        refs.forEach { UnregisterEventHotKey($0) }
        refs.removeAll()
        if let handlerRef { RemoveEventHandler(handlerRef) }
        handlerRef = nil
    }

    private func installHandler() {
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
