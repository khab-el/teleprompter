import Carbon.HIToolbox
import CoreGraphics
import Foundation
import Testing
@testable import TeleprompterCore

private func modelEvent(_ name: RuntimeEventName, kind: String) -> Envelope {
    Envelope(event: name.rawValue, payload: ["kind": .string(kind)])
}

private func runtimeError(_ code: ErrorCode, _ message: String = "x") -> Envelope {
    Envelope(event: RuntimeEventName.runtimeError.rawValue, error: ErrorInfo(code: code.rawValue, message: message, recoverable: true))
}

@Suite struct RuntimeHealthTests {
    @Test func modelLifecycleIsTrackedPerComponent() {
        var health = RuntimeHealth()
        health.apply(modelEvent(.modelLoading, kind: "asr"))
        health.apply(modelEvent(.modelLoading, kind: "llm"))
        health.apply(modelEvent(.modelReady, kind: "asr"))
        #expect(health.asr == .ready)
        #expect(health.llm == .loading)
        health.apply(modelEvent(.modelReady, kind: "llm"))
        #expect(health.llm == .ready)
        do { let ok = health.apply(modelEvent(.modelReady, kind: "tts")); #expect(!ok) }
    }

    @Test func onlyLoadFailuresMarkAComponentUnavailable() {
        var health = RuntimeHealth()
        health.apply(modelEvent(.modelReady, kind: "asr"))
        do { let ok = health.apply(runtimeError(.asrFailure, "chunk failed")); #expect(!ok) }
        #expect(health.asr == .ready)
        health.apply(modelEvent(.modelReady, kind: "llm"))
        do { let ok = health.apply(runtimeError(.llmFailure)); #expect(!ok) }
        #expect(health.llm == .ready)

        var loading = RuntimeHealth()
        loading.apply(modelEvent(.modelLoading, kind: "llm"))
        loading.apply(runtimeError(.llmFailure, "load failed"))
        #expect(loading.llm == .unavailable("load failed"))
        loading.apply(runtimeError(.asrModelNotFound, "missing"))
        #expect(loading.asr == .unavailable("missing"))
    }

    @Test func captureEventsDriveTheAudioIndicator() {
        var health = RuntimeHealth()
        health.apply(CaptureEvent.started(source: .remote, detail: "48 kHz"))
        #expect(health.systemAudio == .listening)
        health.setSystemAudioPaused(true)
        #expect(health.systemAudio == .paused)
        health.apply(CaptureEvent.restarting(source: .remote, attempt: 1, delayMs: 500))
        #expect(health.systemAudio == .reconnecting)
        // Recovering from an interruption while paused must not show "listening".
        health.apply(CaptureEvent.started(source: .remote, detail: "AirPods"))
        #expect(health.systemAudio == .paused)
        health.setSystemAudioPaused(false)
        #expect(health.systemAudio == .listening)
        health.apply(CaptureEvent.permissionDenied(source: .remote))
        #expect(health.systemAudio == .unavailable("Screen & System Audio Recording permission denied"))
    }

    @Test func restartResetsModelsAndTracksLink() {
        var health = RuntimeHealth()
        health.apply(.connected(pid: 1, port: 2))
        health.apply(modelEvent(.modelReady, kind: "llm"))
        health.apply(.restarting(attempt: 2, reason: "crash"))
        #expect(health.link == .restarting(attempt: 2))
        #expect(health.llm == .idle)
    }
}

@Suite struct ShortcutTests {
    @Test func defaultsMatchSpecAndRender() {
        let set = ShortcutSet.defaults
        #expect(set[.toggleOverlay].label == "⌥Space")
        #expect(set[.regenerate].label == "⌥↩")
        #expect(Shortcut(keyCode: kVK_ANSI_K, modifiers: [.command, .shift, .control]).label == "⌃⇧⌘K")
        #expect(Shortcut(keyCode: kVK_F5, modifiers: .option).label == "⌥F5")
    }

    @Test func rejectsConflictsAndShortcutsWithoutModifier() {
        var set = ShortcutSet.defaults
        #expect(throws: ShortcutSet.UpdateError.needsModifier) {
            try set.set(Shortcut(keyCode: kVK_ANSI_K, modifiers: .shift), for: .toggleOverlay)
        }
        #expect(throws: ShortcutSet.UpdateError.usedBy(.togglePause)) {
            try set.set(ShortcutSet.defaults[.togglePause], for: .toggleOverlay)
        }
        // Re-assigning an action its own shortcut is not a conflict.
        try? set.set(ShortcutSet.defaults[.toggleOverlay], for: .toggleOverlay)
        #expect(set == .defaults)
    }

    @Test func roundTripsAndFallsBackToDefaultsOnBadData() throws {
        var set = ShortcutSet.defaults
        try set.set(Shortcut(keyCode: kVK_ANSI_O, modifiers: [.control, .option]), for: .toggleOverlay)
        #expect(ShortcutSet.decode(set.encoded()) == set)
        #expect(ShortcutSet.decode(nil) == .defaults)
        #expect(ShortcutSet.decode(Data("garbage".utf8)) == .defaults)
        let duplicate = #"{"toggleOverlay":{"keyCode":35,"modifiers":2}}"#  // ⌥P, already Pause
        #expect(ShortcutSet.decode(Data(duplicate.utf8)) == .defaults)
    }
}

@Suite struct OverlayGeometryTests {
    let main = CGRect(x: 0, y: 0, width: 1440, height: 900)
    let external = CGRect(x: 1440, y: 0, width: 1920, height: 1080)

    @Test func keepsAVisibleFrameAndClampsAPartlyOffscreenOne() {
        let inside = CGRect(x: 100, y: 100, width: 380, height: 420)
        #expect(OverlayGeometry.fit(inside, screens: [main, external], fallback: main) == inside)
        let straddling = CGRect(x: 1300, y: 600, width: 380, height: 420)
        // Mostly on the external display: moved fully onto it.
        let fitted = OverlayGeometry.fit(straddling, screens: [main, external], fallback: main)
        #expect(fitted == CGRect(x: 1440, y: 600, width: 380, height: 420))
    }

    @Test func frameOnDisconnectedDisplayMovesToFallbackTopRight() {
        let lost = CGRect(x: 2000, y: 200, width: 380, height: 420)
        let fitted = OverlayGeometry.fit(lost, screens: [main], fallback: main)
        #expect(fitted == CGRect(x: 1440 - 380 - 24, y: 900 - 420 - 24, width: 380, height: 420))
    }

    @Test func shrinksFramesLargerThanTheScreen() {
        let huge = CGRect(x: 10, y: 10, width: 3000, height: 2000)
        #expect(OverlayGeometry.fit(huge, screens: [main], fallback: main) == main)
    }

    @Test func resizeKeepsTopLeftCorner() {
        let frame = CGRect(x: 50, y: 100, width: 380, height: 420)
        #expect(OverlayGeometry.resized(frame, height: 200) == CGRect(x: 50, y: 320, width: 380, height: 200))
    }
}
