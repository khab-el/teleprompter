import Carbon.HIToolbox
import Foundation

public enum HotkeyAction: UInt32, CaseIterable, Codable, Sendable {
    case toggleOverlay = 1
    case toggleDraft
    case regenerate
    case togglePause
    case previousSuggestion
    case nextSuggestion
    case dismiss

    public var title: String {
        switch self {
        case .toggleOverlay: return "Show / hide overlay"
        case .toggleDraft: return "Toggle Draft Mode"
        case .regenerate: return "Regenerate suggestion"
        case .togglePause: return "Pause / resume listening"
        case .previousSuggestion: return "Previous suggestion"
        case .nextSuggestion: return "Next suggestion"
        case .dismiss: return "Clear suggestion / hide overlay"
        }
    }
}

public struct ShortcutModifiers: OptionSet, Codable, Hashable, Sendable {
    public let rawValue: Int
    public init(rawValue: Int) { self.rawValue = rawValue }

    public static let control = ShortcutModifiers(rawValue: 1 << 0)
    public static let option = ShortcutModifiers(rawValue: 1 << 1)
    public static let shift = ShortcutModifiers(rawValue: 1 << 2)
    public static let command = ShortcutModifiers(rawValue: 1 << 3)

    /// Apple's canonical order: ⌃⌥⇧⌘.
    public var symbols: String {
        [(Self.control, "⌃"), (.option, "⌥"), (.shift, "⇧"), (.command, "⌘")]
            .filter { contains($0.0) }
            .map(\.1)
            .joined()
    }
}

public struct Shortcut: Codable, Hashable, Sendable {
    /// Virtual key code (`kVK_*`), layout-independent.
    public var keyCode: Int
    public var modifiers: ShortcutModifiers

    public init(keyCode: Int, modifiers: ShortcutModifiers) {
        self.keyCode = keyCode
        self.modifiers = modifiers
    }

    public var label: String { modifiers.symbols + Self.keyName(keyCode) }

    /// Global shortcuts need ⌃, ⌥ or ⌘; with only ⇧ (or nothing) they would swallow ordinary typing.
    public var isValidGlobalShortcut: Bool {
        !modifiers.isDisjoint(with: [.control, .option, .command])
    }

    public static func keyName(_ keyCode: Int) -> String {
        if let name = specialKeys[keyCode] { return name }
        if let index = letterCodes.firstIndex(of: keyCode) {
            return String(UnicodeScalar(UInt8(ascii: "A") + UInt8(index)))
        }
        if let index = digitCodes.firstIndex(of: keyCode) { return String(index) }
        if let index = functionCodes.firstIndex(of: keyCode) { return "F\(index + 1)" }
        return "Key \(keyCode)"
    }

    private static let letterCodes = [
        kVK_ANSI_A, kVK_ANSI_B, kVK_ANSI_C, kVK_ANSI_D, kVK_ANSI_E, kVK_ANSI_F, kVK_ANSI_G, kVK_ANSI_H, kVK_ANSI_I,
        kVK_ANSI_J, kVK_ANSI_K, kVK_ANSI_L, kVK_ANSI_M, kVK_ANSI_N, kVK_ANSI_O, kVK_ANSI_P, kVK_ANSI_Q, kVK_ANSI_R,
        kVK_ANSI_S, kVK_ANSI_T, kVK_ANSI_U, kVK_ANSI_V, kVK_ANSI_W, kVK_ANSI_X, kVK_ANSI_Y, kVK_ANSI_Z,
    ]
    private static let digitCodes = [
        kVK_ANSI_0, kVK_ANSI_1, kVK_ANSI_2, kVK_ANSI_3, kVK_ANSI_4,
        kVK_ANSI_5, kVK_ANSI_6, kVK_ANSI_7, kVK_ANSI_8, kVK_ANSI_9,
    ]
    private static let functionCodes = [
        kVK_F1, kVK_F2, kVK_F3, kVK_F4, kVK_F5, kVK_F6, kVK_F7, kVK_F8, kVK_F9, kVK_F10, kVK_F11, kVK_F12,
    ]
    private static let specialKeys: [Int: String] = [
        kVK_Space: "Space", kVK_Return: "↩", kVK_Escape: "⎋", kVK_Tab: "⇥", kVK_Delete: "⌫",
        kVK_ForwardDelete: "⌦", kVK_UpArrow: "↑", kVK_DownArrow: "↓", kVK_LeftArrow: "←", kVK_RightArrow: "→",
        kVK_Home: "↖", kVK_End: "↘", kVK_PageUp: "⇞", kVK_PageDown: "⇟", kVK_ANSI_Minus: "-", kVK_ANSI_Equal: "=",
        kVK_ANSI_LeftBracket: "[", kVK_ANSI_RightBracket: "]", kVK_ANSI_Semicolon: ";", kVK_ANSI_Quote: "'",
        kVK_ANSI_Comma: ",", kVK_ANSI_Period: ".", kVK_ANSI_Slash: "/", kVK_ANSI_Backslash: "\\", kVK_ANSI_Grave: "`",
    ]
}

/// User-configurable global shortcuts (SPEC §4), persisted as JSON.
public struct ShortcutSet: Equatable, Sendable {
    public private(set) var bindings: [HotkeyAction: Shortcut]

    public static let defaults = ShortcutSet(bindings: [
        .toggleOverlay: Shortcut(keyCode: kVK_Space, modifiers: .option),
        .toggleDraft: Shortcut(keyCode: kVK_ANSI_D, modifiers: .option),
        .regenerate: Shortcut(keyCode: kVK_Return, modifiers: .option),
        .togglePause: Shortcut(keyCode: kVK_ANSI_P, modifiers: .option),
        .previousSuggestion: Shortcut(keyCode: kVK_UpArrow, modifiers: .option),
        .nextSuggestion: Shortcut(keyCode: kVK_DownArrow, modifiers: .option),
        .dismiss: Shortcut(keyCode: kVK_Escape, modifiers: .option),
    ])

    private init(bindings: [HotkeyAction: Shortcut]) {
        self.bindings = bindings
    }

    public subscript(action: HotkeyAction) -> Shortcut {
        bindings[action] ?? Self.defaults.bindings[action]!
    }

    public enum UpdateError: Error, Equatable {
        case needsModifier
        case usedBy(HotkeyAction)
    }

    public mutating func set(_ shortcut: Shortcut, for action: HotkeyAction) throws(UpdateError) {
        guard shortcut.isValidGlobalShortcut else { throw .needsModifier }
        if let other = HotkeyAction.allCases.first(where: { $0 != action && self[$0] == shortcut }) {
            throw .usedBy(other)
        }
        bindings[action] = shortcut
    }

    public func encoded() -> Data {
        let byName = Dictionary(uniqueKeysWithValues: bindings.map { ("\($0.key)", $0.value) })
        return (try? JSONEncoder().encode(byName)) ?? Data()
    }

    /// A stored set that is unreadable, has an invalid shortcut or duplicates falls back to the
    /// defaults, so a bad preference never leaves the app without working hotkeys.
    public static func decode(_ data: Data?) -> ShortcutSet {
        guard let data, let byName = try? JSONDecoder().decode([String: Shortcut].self, from: data) else {
            return defaults
        }
        var candidate = defaults.bindings
        for action in HotkeyAction.allCases {
            if let shortcut = byName["\(action)"] { candidate[action] = shortcut }
        }
        let values = Array(candidate.values)
        guard values.allSatisfy(\.isValidGlobalShortcut), Set(values).count == values.count else {
            return defaults
        }
        return ShortcutSet(bindings: candidate)
    }
}
