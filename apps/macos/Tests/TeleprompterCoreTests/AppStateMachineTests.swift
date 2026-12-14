import Testing
@testable import TeleprompterCore

@Suite struct AppStateMachineTests {
    private func listening() -> AppStateMachine {
        var m = AppStateMachine()
        m.handle(.startRequested)
        m.handle(.sessionStarted)
        return m
    }

    @Test func happyPathThroughSuggestion() {
        var m = AppStateMachine()
        #expect(m.state == .idle)
        do { let ok = m.handle(.startRequested); #expect(ok && m.state == .initializing) }
        do { let ok = m.handle(.sessionStarted); #expect(ok && m.state == .listening) }
        do { let ok = m.handle(.partialTranscript); #expect(ok && m.state == .transcribing) }
        do { let ok = m.handle(.finalTranscript); #expect(ok && m.state == .listening) }
        do { let ok = m.handle(.suggestionGenerating); #expect(ok && m.state == .thinking) }
        do { let ok = m.handle(.suggestionReady); #expect(ok && m.state == .suggestionReady) }
        do { let ok = m.handle(.dismissSuggestion); #expect(ok && m.state == .listening) }
    }

    @Test func newSpeechDoesNotReplaceVisibleSuggestion() {
        var m = listening()
        m.handle(.suggestionGenerating)
        m.handle(.suggestionReady)
        m.handle(.partialTranscript)
        m.handle(.finalTranscript)
        #expect(m.state == .suggestionReady)
    }

    @Test func generationWithoutNewSuggestionKeepsTheVisibleOne() {
        var m = listening()
        m.handle(.suggestionGenerating)
        do { let ok = m.handle(.suggestionFailed); #expect(ok && m.state == .listening) }
        m.handle(.suggestionGenerating)
        m.handle(.suggestionReady)
        m.handle(.suggestionGenerating)
        do { let ok = m.handle(.suggestionFailed); #expect(ok && m.state == .suggestionReady) }
        m.handle(.suggestionGenerating)
        do { let ok = m.handle(.dismissSuggestion); #expect(ok && m.state == .listening) }
        m.handle(.suggestionGenerating)
        m.handle(.suggestionFailed)
        #expect(m.state == .listening)
    }

    @Test func pauseAndResume() {
        var m = listening()
        m.handle(.partialTranscript)
        do { let ok = m.handle(.pauseToggled); #expect(ok && m.state == .paused) }
        do { let ok = m.handle(.partialTranscript); #expect(!ok) }
        #expect(m.state == .paused)
        do { let ok = m.handle(.pauseToggled); #expect(ok && m.state == .listening) }
    }

    @Test func draftModeReturnsToPreviousContext() {
        var idle = AppStateMachine()
        do { let ok = idle.handle(.draftToggled); #expect(ok && idle.state == .draftMode) }
        do { let ok = idle.handle(.draftToggled); #expect(ok && idle.state == .idle) }

        var m = listening()
        m.handle(.suggestionGenerating)
        m.handle(.draftToggled)
        #expect(m.state == .draftMode)
        m.handle(.draftToggled)
        #expect(m.state == .listening)
    }

    @Test func invalidTransitionsAreRejected() {
        var m = AppStateMachine()
        do { let ok = m.handle(.sessionStarted); #expect(!ok) }
        do { let ok = m.handle(.suggestionReady); #expect(!ok) }
        do { let ok = m.handle(.pauseToggled); #expect(!ok) }
        do { let ok = m.handle(.runtimeLost); #expect(!ok) }
        #expect(m.state == .idle)
    }

    @Test func runtimeLossAndFatalErrors() {
        var m = listening()
        do { let ok = m.handle(.runtimeLost); #expect(ok && m.state == .initializing) }
        do { let ok = m.handle(.sessionStarted); #expect(ok && m.state == .listening) }
        do { let ok = m.handle(.fatalError("boom")); #expect(ok && m.state == .error && m.lastError == "boom") }
        do { let ok = m.handle(.startRequested); #expect(ok && m.state == .initializing && m.lastError == nil) }
        do { let ok = m.handle(.sessionStopped); #expect(ok && m.state == .idle) }
    }
}
