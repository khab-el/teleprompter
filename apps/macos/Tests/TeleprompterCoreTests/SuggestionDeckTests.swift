import Foundation
import Testing
@testable import TeleprompterCore

private func event(_ name: RuntimeEventName, _ payload: [String: JSONValue]) -> Envelope {
    Envelope(event: name.rawValue, payload: payload)
}

private func generating(_ id: String, manual: Bool = false, partial: String? = nil) -> Envelope {
    event(.suggestionGenerating, [
        "suggestion_id": .string(id), "trigger_turn_id": .string("t"), "manual": .bool(manual),
        "partial": partial.map { .object(["primary_response": .string($0)]) } ?? .null,
    ])
}

private func ready(_ id: String, manual: Bool = false) -> Envelope {
    event(.suggestionReady, [
        "suggestion_id": .string(id), "id": .string(id), "trigger_turn_id": .string("t"), "manual": .bool(manual),
        "kind": .string("new"), "primary_response": .string("Answer \(id)"), "russian_explanation": .string("Смысл"),
    ])
}

@Suite struct SuggestionDeckTests {
    @Test func readyFixtureParses() throws {
        let url = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("packages/contracts/fixtures/runtime_messages.json")
        let messages = try #require(try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [[String: Any]])
        let fixture = try #require(messages.first { $0["event"] as? String == "suggestion.ready" })
        let envelope = try Envelope.decode(String(decoding: try JSONSerialization.data(withJSONObject: fixture), as: UTF8.self))
        let s = try #require(SuggestionSnapshot(payload: envelope.payload))
        #expect(s.russianExplanation == "Спрашивают, работали ли вы с Kafka.")
        #expect(s.buyTimePhrase == "Good question." && s.generationLatencyMs == 2400 && !s.isUpdate)
        #expect(!s.guessesAboutUser)
    }

    @Test func newSuggestionWaitsWhileTheVisibleOneIsBeingRead() {
        var deck = SuggestionDeck(holdSeconds: 6)
        deck.apply(generating("a"), now: 0)
        deck.apply(ready("a"), now: 1)
        #expect(deck.displayed?.id == "a" && deck.generating == nil)

        deck.apply(generating("b"), now: 2)
        deck.apply(generating("b", partial: "Ans"), now: 2)
        #expect(deck.visibleStream(now: 2) == nil)  // streaming must not cover "a" yet
        deck.apply(ready("b"), now: 3)
        #expect(deck.displayed?.id == "a" && deck.pendingCount == 1)
        do { let promoted = deck.promoteIfDue(now: 6.9); #expect(!promoted) }
        do { let promoted = deck.promoteIfDue(now: 7); #expect(promoted) }
        #expect(deck.displayed?.id == "b" && deck.pendingCount == 0)

        deck.apply(generating("c"), now: 20)
        deck.apply(generating("c", partial: "Answer"), now: 20)
        #expect(deck.visibleStream(now: 20) == "Answer")  // "b" was read long enough
    }

    @Test func manualRequestShowsImmediatelyAndReportsFailures() {
        var deck = SuggestionDeck(holdSeconds: 6)
        deck.apply(ready("a"), now: 0)
        deck.apply(generating("b", manual: true), now: 1)
        deck.apply(generating("b", manual: true, partial: "Ans"), now: 1)
        #expect(deck.visibleStream(now: 1) == "Ans")
        deck.apply(ready("b", manual: true), now: 2)
        #expect(deck.displayed?.id == "b")

        deck.apply(generating("c", manual: true), now: 3)
        let failed = event(.suggestionFailed, [
            "suggestion_id": .string("c"), "manual": .bool(true), "reason": .string("not_needed"),
        ])
        do { let ok = deck.apply(failed, now: 4); #expect(ok) }
        #expect(deck.generating == nil && deck.lastManualFailure == "not_needed" && deck.displayed?.id == "b")
    }

    @Test func navigatingBackStopsAutoJumpUntilTheUserReturns() {
        var deck = SuggestionDeck(holdSeconds: 0)
        deck.apply(ready("a"), now: 0)
        deck.apply(ready("b"), now: 1)
        deck.showPrevious(now: 2)
        #expect(deck.displayed?.id == "a" && deck.position! == (1, 2))
        deck.apply(ready("c"), now: 100)
        deck.promoteIfDue(now: 200)
        #expect(deck.displayed?.id == "a" && deck.pendingCount == 2)
        deck.showNext(now: 201)
        deck.showNext(now: 202)
        deck.apply(ready("d"), now: 300)
        #expect(deck.displayed?.id == "d")

        deck.dismiss()
        #expect(deck.displayed == nil)
        deck.showPrevious(now: 301)
        #expect(deck.displayed?.id == "d")
    }

    @Test func staleEventsAreIgnoredAndNewerGenerationSupersedes() {
        var deck = SuggestionDeck()
        deck.apply(generating("a"), now: 0)
        deck.apply(generating("b"), now: 1)
        #expect(deck.generating?.id == "b")
        let staleFailure = event(.suggestionFailed, ["suggestion_id": .string("a"), "reason": .string("timeout")])
        do { let ok = deck.apply(staleFailure, now: 2); #expect(!ok) }
        #expect(deck.generating?.id == "b")
        do { let ok = deck.apply(generating("b"), now: 3); #expect(!ok) }  // duplicate start without partial
        do { let ok = deck.apply(generating("a", partial: "late"), now: 4); #expect(!ok) }
        #expect(deck.generating?.id == "b" && deck.generating?.partialPrimary == nil)
    }
}
