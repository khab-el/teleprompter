import Foundation

/// Per-component status shown as overlay indicators. Derived only from supervisor
/// states and runtime events, never from log text (SPEC §3.5).
public struct RuntimeHealth: Equatable, Sendable {
    public enum Link: Equatable, Sendable {
        case stopped, starting, connected, restarting(attempt: Int), failed
    }

    public enum Component: Equatable, Sendable {
        case idle, loading, ready
        case unavailable(String)
    }

    public enum Capture: Equatable, Sendable {
        case off, listening, paused, reconnecting
        case unavailable(String)
    }

    public var link: Link = .stopped
    public var asr: Component = .idle
    public var llm: Component = .idle
    public private(set) var systemAudio: Capture = .off
    public var microphone: Capture = .off
    private var systemAudioPaused = false

    public init() {}

    public mutating func apply(_ state: RuntimeConnectionState) {
        switch state {
        case .stopped: link = .stopped
        case .starting: link = .starting
        case .connected: link = .connected
        case .restarting(let attempt, _):
            link = .restarting(attempt: attempt)
            // A restarted runtime reloads its models.
            asr = .idle
            llm = .idle
        case .failed: link = .failed
        }
    }

    public mutating func setSystemAudioPaused(_ paused: Bool) {
        systemAudioPaused = paused
        if systemAudio == .listening || systemAudio == .paused { systemAudio = paused ? .paused : .listening }
    }

    /// Applies a system-audio capture event; a paused stream reports paused while it is healthy.
    public mutating func apply(_ event: CaptureEvent) {
        switch event {
        case .started, .formatChanged, .deviceChanged:
            systemAudio = systemAudioPaused ? .paused : .listening
        case .stopped:
            systemAudio = .off
            systemAudioPaused = false
        case .interrupted, .restarting: systemAudio = .reconnecting
        case .permissionDenied: systemAudio = .unavailable("Screen & System Audio Recording permission denied")
        case .failed(_, let reason): systemAudio = .unavailable(reason)
        }
    }

    /// Applies model lifecycle and model errors. Returns false for unrelated events.
    @discardableResult
    public mutating func apply(_ envelope: Envelope) -> Bool {
        switch envelope.runtimeEvent {
        case .modelLoading, .modelReady, .modelUnloaded:
            let kind = envelope.payload["kind"]?.stringValue
            let value: Component = switch envelope.runtimeEvent {
            case .modelLoading: .loading
            case .modelReady: .ready
            default: .idle
            }
            if kind == "llm" { llm = value } else if kind == "asr" { asr = value } else { return false }
            return true
        case .runtimeError:
            guard let error = envelope.error else { return false }
            switch error.knownCode {
            case .asrModelNotFound, .vadModelNotFound:
                asr = .unavailable(error.message)
            case .asrFailure where asr == .loading:
                // Only initialization failures; per-chunk ASR errors are transient.
                asr = .unavailable(error.message)
            case .llmModelNotFound:
                llm = .unavailable(error.message)
            case .llmFailure where llm == .loading:
                llm = .unavailable(error.message)
            default:
                return false
            }
            return true
        default:
            return false
        }
    }
}
