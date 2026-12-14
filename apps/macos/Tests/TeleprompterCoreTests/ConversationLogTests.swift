import Foundation
import Testing
@testable import TeleprompterCore

private func update(_ kind: String, id: String, text: String, revision: Int = 0, speaker: String = "remote") -> Envelope {
    Envelope(
        event: RuntimeEventName.conversationUpdated.rawValue,
        payload: [
            "kind": .string(kind),
            "turn": .object([
                "id": .string(id), "speaker": .string(speaker), "text": .string(text),
                "revision": .number(Double(revision)), "timestamp_ns": .number(1),
            ]),
        ]
    )
}

@Suite struct ConversationLogTests {
    @Test func createsUpdatesAndClears() {
        var log = ConversationLog()
        do { let ok = log.apply(update("created", id: "a", text: "Could you")); #expect(ok) }
        do { let ok = log.apply(update("updated", id: "a", text: "Could you tell me more?", revision: 1)); #expect(ok) }
        do { let ok = log.apply(update("created", id: "b", text: "Да", speaker: "local")); #expect(ok) }
        #expect(log.turns.map(\.text) == ["Could you tell me more?", "Да"])
        #expect(log.turns(for: "remote").map(\.id) == ["a"])
        do { let ok = log.apply(Envelope(event: "conversation.updated", payload: ["kind": .string("cleared")])); #expect(ok) }
        #expect(log.turns.isEmpty)
    }

    @Test func ignoresStaleRevisionsAndOtherEvents() {
        var log = ConversationLog()
        log.apply(update("updated", id: "a", text: "new", revision: 2))
        do { let ok = log.apply(update("updated", id: "a", text: "old", revision: 1)); #expect(!ok) }
        #expect(log.turns.first?.text == "new")
        do { let ok = log.apply(Envelope(event: "transcript.final", payload: ["text": .string("x")])); #expect(!ok) }
    }

    @Test func retainsBothSpeakersForTheEntireSession() {
        var log = ConversationLog()
        for i in 0..<120 {
            log.apply(update("created", id: "\(i)", text: "Turn \(i)", speaker: i.isMultiple(of: 2) ? "remote" : "local"))
        }
        log.apply(update("updated", id: "119", text: "Last turn, revised", revision: 1, speaker: "local"))
        #expect(log.turns.map(\.id) == (0..<120).map(String.init))
        #expect(log.turns.prefix(2).map(\.speaker) == ["remote", "local"])
        #expect(log.turns.last?.text == "Last turn, revised")

        log.reset()
        #expect(log.turns.isEmpty)
    }

    @Test func boundedCapacity() {
        var log = ConversationLog(capacity: 3)
        for i in 0..<5 { log.apply(update("created", id: "\(i)", text: "t\(i)")) }
        #expect(log.turns.map(\.id) == ["2", "3", "4"])
    }
}
