import AppKit
import Foundation
import TeleprompterCore

/// UI-facing model. All mutations happen on the main actor; audio and runtime
/// callbacks hop here asynchronously and never block on the UI.
@MainActor
final class AppModel: ObservableObject {
    @Published private(set) var state: AppState = .idle
    @Published var runtimeStatus = "runtime: stopped"
    @Published var captureStatus = "capture: off"
    @Published var banner: String?
    @Published var partialRemote: String?
    @Published var partialLocal: String?
    @Published private(set) var conversation = ConversationLog()
    @Published private(set) var suggestions = SuggestionDeck()
    /// Refreshed by `clock` so time-based overlay content (held suggestions) updates.
    @Published private(set) var now = Date().timeIntervalSinceReferenceDate
    @Published var userName = UserDefaults.standard.string(forKey: "userName") ?? ""
    @Published var persistHistory = UserDefaults.standard.bool(forKey: "persistHistory")
    @Published var persistTranscripts = UserDefaults.standard.bool(forKey: "persistTranscripts")
    @Published var opacity: Double = UserDefaults.standard.object(forKey: "overlayOpacity") as? Double ?? 1.0
    @Published var compact = UserDefaults.standard.bool(forKey: "overlayCompact")

    private var machine = AppStateMachine()
    private var supervisor: RuntimeSupervisor?
    private var systemCapture: SystemAudioCapture?
    private var micCapture: MicrophoneCapture?
    private var remoteChunker: AudioChunker?
    private var localChunker: AudioChunker?
    private var sessionId: UUID?
    private var clock: Timer?
    // Unlike the capture session, the displayed session survives stop and its final ASR flush.
    private var displayedSessionId: UUID?

    func send(_ event: AppEvent) {
        if machine.handle(event) {
            state = machine.state
            if state == .error { banner = machine.lastError }
        }
    }

    // MARK: Runtime

    func startRuntime() async {
        guard supervisor == nil else { return }
        if let resources = Bundle.main.resourceURL,
           FileManager.default.fileExists(atPath: resources.appendingPathComponent("runtime-src/pyproject.toml").path)
        {
            runtimeStatus = "Preparing first launch…"
            banner = "First launch needs an internet connection to install the local runtime and download several GB of models. This can take a while."
            do {
                guard let config = try await BundledRuntimeInstaller.prepare(progress: { [weak self] line in
                    Task { @MainActor in
                        self?.runtimeStatus = String(line.suffix(48))
                    }
                }) else {
                    throw RuntimeInstallError.bundleIncomplete
                }
                banner = nil
                await startRuntime(using: config)
            } catch {
                runtimeStatus = "Setup failed"
                banner = "First-run setup failed: \(error.localizedDescription)"
            }
            return
        }
        let env = ProcessInfo.processInfo.environment
        let start = env["TELEPROMPTER_REPO_ROOT"].map { URL(fileURLWithPath: $0) } ?? Bundle.main.bundleURL
        guard let root = RuntimeLaunchConfig.findRepoRoot(from: start)
            ?? RuntimeLaunchConfig.findRepoRoot(from: URL(fileURLWithPath: FileManager.default.currentDirectoryPath))
        else {
            banner = "Runtime not found. Set TELEPROMPTER_REPO_ROOT (development builds only)."
            return
        }
        await startRuntime(using: .development(repoRoot: root))
    }

    private func startRuntime(using config: RuntimeLaunchConfig) async {
        guard supervisor == nil else { return }
        let supervisor = RuntimeSupervisor(launchConfig: config)
        supervisor.onState = { [weak self] s in Task { @MainActor in self?.handleRuntimeState(s) } }
        supervisor.onEvent = { [weak self] e in Task { @MainActor in self?.handleRuntimeEvent(e) } }
        self.supervisor = supervisor
        do {
            try await supervisor.start()
        } catch {
            send(.fatalError("Runtime failed to start: \(error)"))
        }
    }

    func shutdown() {
        Task { await stopSession() }
        supervisor?.stop()
    }

    private func handleRuntimeState(_ s: RuntimeConnectionState) {
        switch s {
        case .stopped: runtimeStatus = "runtime: stopped"
        case .starting: runtimeStatus = "runtime: starting"
        case .connected(let pid, let port): runtimeStatus = "runtime: pid \(pid) :\(port)"
        case .restarting(let attempt, _):
            runtimeStatus = "runtime: restarting (\(attempt))"
            send(.runtimeLost)
        case .failed(let reason):
            runtimeStatus = "runtime: failed"
            send(.fatalError(reason))
        }
    }

    private func handleRuntimeEvent(_ e: Envelope) {
        switch e.runtimeEvent {
        case .sessionStarted:
            guard let sessionId, e.sessionId == sessionId else { return }
            send(.sessionStarted)
        case .sessionStopped:
            guard let displayedSessionId, e.sessionId == displayedSessionId else { return }
            clearPartials()
            send(.sessionStopped)
        case .transcriptPartial:
            guard let sessionId, e.sessionId == sessionId else { return }
            let text = e.payload["text"]?.stringValue ?? ""
            if e.payload["source"]?.stringValue == "local" {
                partialLocal = text
            } else {
                partialRemote = text
                send(.partialTranscript)
            }
        case .transcriptFinal:
            guard let sessionId, e.sessionId == sessionId else { return }
            if e.payload["source"]?.stringValue == "local" {
                partialLocal = nil
            } else {
                partialRemote = nil
                send(.finalTranscript)
            }
        case .conversationUpdated:
            guard let displayedSessionId, e.sessionId == displayedSessionId else { return }
            if conversation.apply(e), e.payload["kind"]?.stringValue == "cleared" {
                clearPartials()
                suggestions.reset()
            }
        case .suggestionGenerating:
            guard let sessionId, e.sessionId == sessionId, suggestions.apply(e, now: tick()) else { return }
            if e.payload["partial"]?["primary_response"] == nil { send(.suggestionGenerating) }
        case .suggestionReady:
            guard let sessionId, e.sessionId == sessionId, suggestions.apply(e, now: tick()) else { return }
            send(.suggestionReady)
        case .suggestionFailed:
            guard let sessionId, e.sessionId == sessionId, suggestions.apply(e, now: tick()) else { return }
            send(.suggestionFailed)
        case .historyDeleted:
            banner = "History deleted (\(e.payload["deleted"]?.doubleValue.map { Int($0) } ?? 0) sessions)"
        case .runtimeError:
            banner = e.error.map { "\($0.code): \($0.message)" }
        case .modelLoading: runtimeStatus = "loading \(modelKind(e))…"
        case .modelReady: runtimeStatus = "\(modelKind(e)) ready"
        default: break
        }
    }

    private func modelKind(_ e: Envelope) -> String {
        e.payload["kind"]?.stringValue == "llm" ? "LLM" : "ASR"
    }

    private func tick() -> TimeInterval {
        now = Date().timeIntervalSinceReferenceDate
        return now
    }

    // MARK: Suggestions

    func regenerate() {
        guard let supervisor, let sid = sessionId else { return }
        supervisor.send(.client(.suggestionRegenerate, sessionId: sid))
    }

    func showPreviousSuggestion() { suggestions.showPrevious(now: tick()) }
    func showNextSuggestion() { suggestions.showNext(now: tick()) }

    func setUserName(_ name: String) {
        userName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        UserDefaults.standard.set(userName, forKey: "userName")
        if sessionId != nil { supervisor?.setUserName(userName.isEmpty ? nil : userName) }
    }

    // MARK: Session & capture

    func toggleSession() async {
        if sessionId == nil { await startSession() } else { await stopSession() }
    }

    func startSession() async {
        guard let supervisor, sessionId == nil else { return }
        send(.startRequested)
        let sid = UUID()
        sessionId = sid
        displayedSessionId = sid
        conversation.reset()
        suggestions.reset()
        clearPartials()
        supervisor.startSession(.init(
            id: sid,
            persistHistory: persistHistory,
            persistTranscripts: persistHistory && persistTranscripts,
            userName: userName.isEmpty ? nil : userName
        ))
        clock?.invalidate()
        clock = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                self.suggestions.promoteIfDue(now: self.tick())
            }
        }
        let chunker = AudioChunker(source: .remote, sessionId: sid) { chunk in supervisor.sendAudio(chunk) }
        remoteChunker = chunker
        let capture = SystemAudioCapture { buffer, ts in chunker.append(buffer, timestampNs: ts) }
        capture.onEvent = { [weak self] event in Task { @MainActor in self?.captureStatus = "system audio: \(event)" } }
        systemCapture = capture
        do {
            try await capture.start()
            supervisor.setSource(.remote, active: true)
        } catch {
            banner = "System audio unavailable: \(error). Grant Screen & System Audio Recording in System Settings › Privacy & Security."
        }
    }

    func stopSession() async {
        guard sessionId != nil else { return }
        await systemCapture?.stop()
        micCapture?.stop()
        systemCapture = nil
        micCapture = nil
        remoteChunker = nil
        localChunker = nil
        supervisor?.stopSession()
        sessionId = nil
        clock?.invalidate()
        clock = nil
        suggestions.stopGenerating()
        clearPartials()
        captureStatus = "capture: off"
        send(.sessionStopped)
    }

    private func clearPartials() {
        partialRemote = nil
        partialLocal = nil
    }

    func togglePause() {
        guard let supervisor, sessionId != nil else { return }
        let pausing = state != .paused
        send(.pauseToggled)
        // Pause is immediate: the runtime discards audio for inactive sources.
        supervisor.setSource(.remote, active: !pausing)
        captureStatus = pausing ? "capture: PAUSED" : "capture: listening"
    }

    func toggleDraft() async {
        send(.draftToggled)
        guard let supervisor, let sid = sessionId else { return }
        if state == .draftMode {
            let chunker = AudioChunker(source: .local, sessionId: sid) { chunk in supervisor.sendAudio(chunk) }
            localChunker = chunker
            let mic = MicrophoneCapture { buffer, ts in chunker.append(buffer, timestampNs: ts) }
            micCapture = mic
            do {
                try await mic.start()
                supervisor.setSource(.local, active: true)
            } catch {
                banner = "Microphone unavailable: \(error)"
            }
        } else {
            micCapture?.stop()
            localChunker?.flush()
            supervisor.setSource(.local, active: false)
            micCapture = nil
        }
    }

    func setPersistence(history: Bool, transcripts: Bool) {
        persistHistory = history
        persistTranscripts = transcripts
        UserDefaults.standard.set(history, forKey: "persistHistory")
        UserDefaults.standard.set(transcripts, forKey: "persistTranscripts")
        if sessionId != nil {
            supervisor?.setPersistence(history: history, transcripts: history && transcripts)
        }
    }

    func clearConversation() {
        guard let sid = sessionId else {
            displayedSessionId = nil
            conversation.reset()
            suggestions.reset()
            clearPartials()
            return
        }
        supervisor?.send(.client(.conversationClear, sessionId: sid))
    }

    func deleteAllHistory() {
        supervisor?.send(.client(.historyClear))
    }

    func dismiss() {
        send(.dismissSuggestion)
        banner = nil
        suggestions.dismiss()
        if let sid = sessionId { supervisor?.send(.client(.suggestionDismiss, sessionId: sid)) }
    }

    func setOpacity(_ value: Double) {
        opacity = value
        UserDefaults.standard.set(value, forKey: "overlayOpacity")
    }

    func toggleCompact() {
        compact.toggle()
        UserDefaults.standard.set(compact, forKey: "overlayCompact")
    }
}
