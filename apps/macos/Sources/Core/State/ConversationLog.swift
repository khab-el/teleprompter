import Foundation

public struct ConversationTurnSnapshot: Equatable, Sendable, Identifiable {
    public var id: String
    public var speaker: String
    public var text: String
    public var revision: Int
    public var timestampNs: UInt64
}

/// Client-side view of the runtime's conversation, built only from
/// `conversation.updated` events (turns are deduplicated and merged by the runtime).
public struct ConversationLog: Sendable, Equatable {
    public private(set) var turns: [ConversationTurnSnapshot] = []
    public let capacity: Int?

    public init(capacity: Int? = nil) {
        self.capacity = capacity
    }

    public func turns(for speaker: String) -> [ConversationTurnSnapshot] {
        turns.filter { $0.speaker == speaker }
    }

    /// Applies a `conversation.updated` envelope. Returns false for other events or stale revisions.
    @discardableResult
    public mutating func apply(_ envelope: Envelope) -> Bool {
        guard envelope.runtimeEvent == .conversationUpdated else { return false }
        if envelope.payload["kind"]?.stringValue == "cleared" {
            turns.removeAll()
            return true
        }
        guard let turn = envelope.payload["turn"],
              let id = turn["id"]?.stringValue,
              let speaker = turn["speaker"]?.stringValue,
              let text = turn["text"]?.stringValue
        else { return false }
        let snapshot = ConversationTurnSnapshot(
            id: id,
            speaker: speaker,
            text: text,
            revision: Int(turn["revision"]?.doubleValue ?? 0),
            timestampNs: turn["timestamp_ns"]?.uint64Value ?? 0
        )
        if let index = turns.lastIndex(where: { $0.id == id }) {
            guard snapshot.revision >= turns[index].revision else { return false }
            turns[index] = snapshot
        } else {
            turns.append(snapshot)
            if let capacity, turns.count > capacity { turns.removeFirst(turns.count - capacity) }
        }
        return true
    }

    public mutating func reset() {
        turns.removeAll()
    }
}
