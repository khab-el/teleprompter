import Foundation

/// Mirrors services/ai-runtime/src/ai_runtime/contracts/events.py.
/// packages/contracts/events/registry.json is the shared source of truth and
/// is checked by tests on both sides.
public enum ProtocolInfo {
    public static let version = 1
    public static let tokenHeader = "X-Teleprompter-Token"
}

public enum ClientEvent: String, CaseIterable, Sendable {
    case runtimeStart = "runtime.start"
    case runtimeStop = "runtime.stop"
    case runtimePing = "runtime.ping"
    case sessionStart = "session.start"
    case sessionStop = "session.stop"
    case audioStart = "audio.start"
    case audioStop = "audio.stop"
    case audioChunk = "audio.chunk"
    case draftStart = "draft.start"
    case draftStop = "draft.stop"
    case draftSubmit = "draft.submit"
    case draftRegenerate = "draft.regenerate"
    case suggestionRegenerate = "suggestion.regenerate"
    case suggestionDismiss = "suggestion.dismiss"
    case suggestionSelect = "suggestion.select"
    case settingsUpdate = "settings.update"
    case conversationClear = "conversation.clear"
    case historyList = "history.list"
    case historyDelete = "history.delete"
    case historyClear = "history.clear"
}

public enum RuntimeEventName: String, CaseIterable, Sendable {
    case runtimeReady = "runtime.ready"
    case runtimeError = "runtime.error"
    case runtimeHealth = "runtime.health"
    case sessionStarted = "session.started"
    case sessionStopped = "session.stopped"
    case audioStatus = "audio.status"
    case transcriptPartial = "transcript.partial"
    case transcriptFinal = "transcript.final"
    case conversationUpdated = "conversation.updated"
    case suggestionGenerating = "suggestion.generating"
    case suggestionReady = "suggestion.ready"
    case suggestionFailed = "suggestion.failed"
    case draftGenerating = "draft.generating"
    case draftReady = "draft.ready"
    case draftFailed = "draft.failed"
    case modelLoading = "model.loading"
    case modelReady = "model.ready"
    case modelUnloaded = "model.unloaded"
    case diagnosticsUpdated = "diagnostics.updated"
    case historyListed = "history.listed"
    case historyDeleted = "history.deleted"
}

public enum ErrorCode: String, CaseIterable, Sendable {
    case invalidMessage = "INVALID_MESSAGE"
    case unsupportedProtocolVersion = "UNSUPPORTED_PROTOCOL_VERSION"
    case unknownEvent = "UNKNOWN_EVENT"
    case messageTooLarge = "MESSAGE_TOO_LARGE"
    case invalidAudioFrame = "INVALID_AUDIO_FRAME"
    case noActiveSession = "NO_ACTIVE_SESSION"
    case sessionMismatch = "SESSION_MISMATCH"
    case audioSequenceGap = "AUDIO_SEQUENCE_GAP"
    case audioQueueOverflow = "AUDIO_QUEUE_OVERFLOW"
    case asrModelNotFound = "ASR_MODEL_NOT_FOUND"
    case asrFailure = "ASR_FAILURE"
    case vadModelNotFound = "VAD_MODEL_NOT_FOUND"
    case llmModelNotFound = "LLM_MODEL_NOT_FOUND"
    case llmFailure = "LLM_FAILURE"
    case llmTimeout = "LLM_TIMEOUT"
    case invalidModelOutput = "INVALID_MODEL_OUTPUT"
    case internalError = "INTERNAL_ERROR"
    case historyUnavailable = "HISTORY_UNAVAILABLE"
}

/// Minimal JSON value used for event payloads.
public enum JSONValue: Codable, Equatable, Sendable {
    case null
    case bool(Bool)
    case number(Double)
    case string(String)
    case array([JSONValue])
    case object([String: JSONValue])

    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let b = try? c.decode(Bool.self) { self = .bool(b) }
        else if let n = try? c.decode(Double.self) { self = .number(n) }
        else if let s = try? c.decode(String.self) { self = .string(s) }
        else if let a = try? c.decode([JSONValue].self) { self = .array(a) }
        else { self = .object(try c.decode([String: JSONValue].self)) }
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .null: try c.encodeNil()
        case .bool(let b): try c.encode(b)
        case .number(let n):
            if n.rounded() == n, abs(n) < 9.0e15 { try c.encode(Int64(n)) } else { try c.encode(n) }
        case .string(let s): try c.encode(s)
        case .array(let a): try c.encode(a)
        case .object(let o): try c.encode(o)
        }
    }

    public subscript(key: String) -> JSONValue? {
        if case .object(let o) = self { return o[key] }
        return nil
    }

    public var stringValue: String? { if case .string(let s) = self { return s }; return nil }
    public var doubleValue: Double? { if case .number(let n) = self { return n }; return nil }
    public var boolValue: Bool? { if case .bool(let b) = self { return b }; return nil }
    public var uint64Value: UInt64? { doubleValue.map { UInt64(max(0, $0)) } }
}

public struct ErrorInfo: Codable, Equatable, Sendable {
    /// Kept as a string so newer runtimes can add codes without breaking decoding.
    public var code: String
    public var message: String
    public var recoverable: Bool

    public var knownCode: ErrorCode? { ErrorCode(rawValue: code) }
}

public struct Envelope: Codable, Equatable, Sendable {
    public var protocolVersion: Int
    public var event: String
    public var sessionId: UUID?
    public var timestampNs: UInt64
    public var payload: [String: JSONValue]
    public var error: ErrorInfo?

    enum CodingKeys: String, CodingKey {
        case protocolVersion = "protocol_version"
        case event
        case sessionId = "session_id"
        case timestampNs = "timestamp_ns"
        case payload
        case error
    }

    public init(
        event: String,
        sessionId: UUID? = nil,
        timestampNs: UInt64 = HostClock.nowNs(),
        payload: [String: JSONValue] = [:],
        error: ErrorInfo? = nil,
        protocolVersion: Int = ProtocolInfo.version
    ) {
        self.protocolVersion = protocolVersion
        self.event = event
        self.sessionId = sessionId
        self.timestampNs = timestampNs
        self.payload = payload
        self.error = error
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        protocolVersion = try c.decode(Int.self, forKey: .protocolVersion)
        event = try c.decode(String.self, forKey: .event)
        sessionId = try c.decodeIfPresent(UUID.self, forKey: .sessionId)
        timestampNs = try c.decode(UInt64.self, forKey: .timestampNs)
        payload = try c.decodeIfPresent([String: JSONValue].self, forKey: .payload) ?? [:]
        error = try c.decodeIfPresent(ErrorInfo.self, forKey: .error)
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(protocolVersion, forKey: .protocolVersion)
        try c.encode(event, forKey: .event)
        try c.encodeIfPresent(sessionId.map { $0.uuidString.lowercased() }, forKey: .sessionId)
        try c.encode(timestampNs, forKey: .timestampNs)
        if !payload.isEmpty { try c.encode(payload, forKey: .payload) }
        try c.encodeIfPresent(error, forKey: .error)
    }

    public static func client(
        _ event: ClientEvent, sessionId: UUID? = nil, payload: [String: JSONValue] = [:]
    ) -> Envelope {
        Envelope(event: event.rawValue, sessionId: sessionId, payload: payload)
    }

    public var runtimeEvent: RuntimeEventName? { RuntimeEventName(rawValue: event) }

    public func jsonString() throws -> String {
        let data = try JSONEncoder().encode(self)
        return String(decoding: data, as: UTF8.self)
    }

    public static func decode(_ text: String) throws -> Envelope {
        let envelope = try JSONDecoder().decode(Envelope.self, from: Data(text.utf8))
        guard envelope.protocolVersion == ProtocolInfo.version else {
            throw ProtocolDecodingError.unsupportedVersion(envelope.protocolVersion)
        }
        return envelope
    }
}

public enum ProtocolDecodingError: Error, Equatable {
    case unsupportedVersion(Int)
}
