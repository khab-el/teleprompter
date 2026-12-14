import Foundation

/// A validated reply suggestion from `suggestion.ready`.
public struct SuggestionSnapshot: Equatable, Sendable, Identifiable {
    public var id: String
    public var triggerTurnId: String
    public var isUpdate: Bool
    public var manual: Bool
    public var intent: String
    public var question: String
    public var russianExplanation: String
    public var primaryResponse: String
    public var alternativeResponse: String
    public var buyTimePhrase: String?
    public var generationLatencyMs: Int?
    /// The model stated facts about the user it cannot know; the overlay warns before they are said.
    public var guessesAboutUser: Bool

    public init?(payload: [String: JSONValue]) {
        guard let id = payload["id"]?.stringValue,
              let primary = payload["primary_response"]?.stringValue, !primary.isEmpty
        else { return nil }
        self.id = id
        triggerTurnId = payload["trigger_turn_id"]?.stringValue ?? ""
        isUpdate = payload["kind"]?.stringValue == "updated"
        manual = payload["manual"]?.boolValue ?? false
        intent = payload["intent"]?.stringValue ?? ""
        question = payload["question"]?.stringValue ?? ""
        russianExplanation = payload["russian_explanation"]?.stringValue ?? ""
        primaryResponse = primary
        alternativeResponse = payload["alternative_response"]?.stringValue ?? ""
        buyTimePhrase = payload["buy_time_phrase"]?.stringValue
        generationLatencyMs = payload["generation_latency_ms"]?.doubleValue.map { Int($0) }
        guessesAboutUser = payload["unverified_personal"]?.boolValue ?? false
    }
}

public struct SuggestionGeneration: Equatable, Sendable {
    public var id: String
    public var manual: Bool
    /// Primary response streamed so far.
    public var partialPrimary: String?
}

/// Client-side suggestion list: what is displayed, what is being generated, and navigation.
///
/// SPEC §3.4: an automatic suggestion never replaces one the user may still be reading.
/// A new suggestion waits until the displayed one has been visible for `holdSeconds`;
/// manual requests (Regenerate) are shown immediately. Times are injected for testability.
public struct SuggestionDeck: Equatable, Sendable {
    public private(set) var items: [SuggestionSnapshot] = []
    public private(set) var index: Int?
    public private(set) var generating: SuggestionGeneration?
    /// Reason the last manual request produced nothing ("not_needed", "timeout", …).
    public private(set) var lastManualFailure: String?
    private var shownAt: TimeInterval?
    /// False after the user navigates to an older suggestion: new ones then never jump in.
    private var followLatest = true
    public let holdSeconds: TimeInterval
    public let capacity: Int

    public init(holdSeconds: TimeInterval = 6, capacity: Int = 30) {
        self.holdSeconds = holdSeconds
        self.capacity = capacity
    }

    public var displayed: SuggestionSnapshot? { index.map { items[$0] } }
    public var position: (current: Int, total: Int)? { index.map { ($0 + 1, items.count) } }
    public var pendingCount: Int { index.map { items.count - 1 - $0 } ?? items.count }
    /// Something occupies the suggestion area that ⌥⎋ can clear.
    public var hasVisibleContent: Bool { index != nil || generating != nil || lastManualFailure != nil }

    /// Streamed primary response, when it may already take the displayed suggestion's place.
    public func visibleStream(now: TimeInterval) -> String? {
        guard let generating, let partial = generating.partialPrimary, !partial.isEmpty else { return nil }
        return generating.manual || mayReplace(now: now) ? partial : nil
    }

    private func mayReplace(now: TimeInterval) -> Bool {
        guard followLatest else { return false }
        guard index != nil, let shownAt else { return true }
        return now - shownAt >= holdSeconds
    }

    /// Applies a `suggestion.*` envelope. Returns false for other or stale events.
    @discardableResult
    public mutating func apply(_ envelope: Envelope, now: TimeInterval) -> Bool {
        let payload = envelope.payload
        switch envelope.runtimeEvent {
        case .suggestionGenerating:
            guard let id = payload["suggestion_id"]?.stringValue else { return false }
            let partial = payload["partial"]?["primary_response"]?.stringValue
            if generating?.id == id {
                guard let partial else { return false }
                generating?.partialPrimary = partial
            } else {
                // Only a start event (no partial) begins a generation; late partials of a cancelled one are dropped.
                guard partial == nil else { return false }
                // A newer generation supersedes the previous one (the runtime cancelled it).
                generating = SuggestionGeneration(id: id, manual: payload["manual"]?.boolValue ?? false, partialPrimary: partial)
                if generating?.manual == true { lastManualFailure = nil }
            }
            return true
        case .suggestionReady:
            guard let suggestion = SuggestionSnapshot(payload: payload) else { return false }
            let replace = suggestion.manual || mayReplace(now: now)
            if generating?.id == suggestion.id { generating = nil }
            items.append(suggestion)
            if items.count > capacity {
                let overflow = items.count - capacity
                items.removeFirst(overflow)
                index = index.map { max(0, $0 - overflow) }
            }
            if replace { show(items.count - 1, now: now) }
            return true
        case .suggestionFailed:
            let id = payload["suggestion_id"]?.stringValue
            let manual = payload["manual"]?.boolValue ?? false
            if let id {
                guard generating?.id == id else { return false }
                generating = nil
            }
            if manual { lastManualFailure = payload["reason"]?.stringValue ?? "failed" }
            return true
        default:
            return false
        }
    }

    /// Shows a suggestion that was held back while the user was reading, once the hold has passed.
    @discardableResult
    public mutating func promoteIfDue(now: TimeInterval) -> Bool {
        guard pendingCount > 0, mayReplace(now: now) else { return false }
        show(items.count - 1, now: now)
        return true
    }

    public mutating func showPrevious(now: TimeInterval) {
        guard !items.isEmpty else { return }
        show(max(0, (index ?? items.count) - 1), now: now)
    }

    public mutating func showNext(now: TimeInterval) {
        guard let index, index + 1 < items.count else { return }
        show(index + 1, now: now)
    }

    /// Hides the displayed suggestion (still reachable with showPrevious) and drops the pending generation.
    public mutating func dismiss() {
        index = nil
        shownAt = nil
        followLatest = true
        generating = nil
        lastManualFailure = nil
    }

    public mutating func stopGenerating() {
        generating = nil
    }

    public mutating func reset() {
        self = SuggestionDeck(holdSeconds: holdSeconds, capacity: capacity)
    }

    private mutating func show(_ newIndex: Int, now: TimeInterval) {
        index = newIndex
        shownAt = now
        followLatest = newIndex == items.count - 1
        lastManualFailure = nil
    }
}
