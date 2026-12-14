import Foundation

/// Explicit application states (SPEC §3.5). The UI derives state only from this machine.
public enum AppState: String, Sendable, CaseIterable {
    case idle = "IDLE"
    case initializing = "INITIALIZING"
    case listening = "LISTENING"
    case transcribing = "TRANSCRIBING"
    case thinking = "THINKING"
    case suggestionReady = "SUGGESTION_READY"
    case draftMode = "DRAFT_MODE"
    case paused = "PAUSED"
    case error = "ERROR"
}

public enum AppEvent: Sendable, Equatable {
    case startRequested
    case sessionStarted
    case partialTranscript
    case finalTranscript
    case suggestionGenerating
    case suggestionReady
    case suggestionFailed
    case dismissSuggestion
    case pauseToggled
    case draftToggled
    case runtimeLost
    case fatalError(String)
    case sessionStopped
}

public struct AppStateMachine: Sendable {
    public private(set) var state: AppState = .idle
    public private(set) var lastError: String?
    /// State to return to when leaving DRAFT_MODE or PAUSED.
    private var resumeState: AppState = .idle
    /// A suggestion is on screen: a generation that ends without a new one returns to it.
    private var suggestionShown = false

    public init() {}

    private static let sessionStates: Set<AppState> = [.listening, .transcribing, .thinking, .suggestionReady]

    /// Applies an event. Returns false (and keeps the state) when the transition is not allowed.
    @discardableResult
    public mutating func handle(_ event: AppEvent) -> Bool {
        guard let next = nextState(for: event) else { return false }
        state = next
        return true
    }

    public func canHandle(_ event: AppEvent) -> Bool {
        var copy = self
        return copy.nextState(for: event) != nil
    }

    private mutating func nextState(for event: AppEvent) -> AppState? {
        switch (event, state) {
        case (.startRequested, .idle), (.startRequested, .error):
            lastError = nil
            suggestionShown = false
            return .initializing
        case (.sessionStarted, .initializing):
            return .listening
        case (.partialTranscript, .listening):
            return .transcribing
        case (.partialTranscript, .transcribing):
            return .transcribing
        // Never replace a suggestion the user may be reading (SPEC §3.4).
        case (.partialTranscript, .suggestionReady), (.partialTranscript, .thinking):
            return state
        case (.finalTranscript, .transcribing):
            return .listening
        case (.finalTranscript, .listening), (.finalTranscript, .thinking), (.finalTranscript, .suggestionReady):
            return state
        case (.suggestionGenerating, let s) where Self.sessionStates.contains(s):
            return .thinking
        case (.suggestionReady, .thinking):
            suggestionShown = true
            return .suggestionReady
        case (.suggestionFailed, .thinking):
            return suggestionShown ? .suggestionReady : .listening
        case (.dismissSuggestion, .suggestionReady), (.dismissSuggestion, .thinking):
            suggestionShown = false
            return .listening
        case (.pauseToggled, let s) where Self.sessionStates.contains(s):
            resumeState = .listening
            return .paused
        case (.pauseToggled, .paused):
            return resumeState
        case (.draftToggled, .draftMode):
            return resumeState
        case (.draftToggled, let s) where Self.sessionStates.contains(s) || s == .idle || s == .paused:
            resumeState = s == .idle || s == .paused ? s : .listening
            return .draftMode
        case (.runtimeLost, let s) where s != .idle && s != .error:
            resumeState = .listening
            return .initializing
        case (.fatalError(let message), _):
            lastError = message
            return .error
        case (.sessionStopped, _):
            resumeState = .idle
            suggestionShown = false
            return .idle
        default:
            return nil
        }
    }
}
