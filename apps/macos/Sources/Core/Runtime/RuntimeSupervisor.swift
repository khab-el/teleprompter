import Foundation

public enum RuntimeConnectionState: Equatable, Sendable {
    case stopped
    case starting
    case connected(pid: Int32, port: Int)
    case restarting(attempt: Int, reason: String)
    case failed(String)
}

/// Owns the runtime process + connection, restarts it after crashes and
/// restores the active session (same session id, same active sources).
public final class RuntimeSupervisor: @unchecked Sendable {
    public var onState: (@Sendable (RuntimeConnectionState) -> Void)?
    public var onEvent: (@Sendable (Envelope) -> Void)?
    public var onLog: (@Sendable (String) -> Void)?

    public let launchConfig: RuntimeLaunchConfig
    public let maxRestartAttempts: Int

    private let lock = NSLock()
    private var process: RuntimeProcess?
    private var client: RuntimeClient?
    private var wantsRunning = false
    private var restartAttempt = 0
    private var activeSession: SessionOptions?
    private var activeSources: Set<AudioSource> = []
    public private(set) var restarts = 0

    public init(launchConfig: RuntimeLaunchConfig, maxRestartAttempts: Int = 5) {
        self.launchConfig = launchConfig
        self.maxRestartAttempts = maxRestartAttempts
    }

    public var currentClient: RuntimeClient? { lock.lock(); defer { lock.unlock() }; return client }
    public var currentProcess: RuntimeProcess? { lock.lock(); defer { lock.unlock() }; return process }

    public func start() async throws {
        lock.withLock { wantsRunning = true }
        onState?(.starting)
        try await launch()
    }

    public func stop() {
        lock.lock()
        wantsRunning = false
        let client = self.client, process = self.process
        self.client = nil
        self.process = nil
        lock.unlock()
        client?.send(.client(.runtimeStop))
        client?.close()
        process?.terminate()
        onState?(.stopped)
    }

    // MARK: Session bookkeeping (replayed after a restart)

    public struct SessionOptions: Equatable, Sendable {
        public var id: UUID
        public var persistHistory = false
        public var persistTranscripts = false
        /// Lets the runtime tell questions addressed to the user by name from ones for others.
        public var userName: String?

        public init(id: UUID, persistHistory: Bool = false, persistTranscripts: Bool = false, userName: String? = nil) {
            self.id = id
            self.persistHistory = persistHistory
            self.persistTranscripts = persistTranscripts
            self.userName = userName
        }
    }

    public func startSession(_ options: SessionOptions) {
        lock.withLock { activeSession = options }
        currentClient?.send(Self.sessionStart(options))
    }

    /// Updates persistence for the active session and remembers it for session replay after a restart.
    public func setPersistence(history: Bool, transcripts: Bool) {
        lock.withLock {
            activeSession?.persistHistory = history
            activeSession?.persistTranscripts = transcripts
        }
        currentClient?.send(
            .client(.settingsUpdate, payload: ["persist_history": .bool(history), "persist_transcripts": .bool(transcripts)])
        )
    }

    public func setUserName(_ name: String?) {
        lock.withLock { activeSession?.userName = name }
        currentClient?.send(.client(.settingsUpdate, payload: ["user_name": .string(name ?? "")]))
    }

    static func sessionStart(_ options: SessionOptions) -> Envelope {
        var payload: [String: JSONValue] = [
            "persist_history": .bool(options.persistHistory), "persist_transcripts": .bool(options.persistTranscripts),
        ]
        if let name = options.userName, !name.isEmpty { payload["user_name"] = .string(name) }
        return .client(.sessionStart, sessionId: options.id, payload: payload)
    }

    public func stopSession() {
        lock.lock()
        let session = activeSession
        activeSession = nil
        activeSources.removeAll()
        lock.unlock()
        if let session { currentClient?.send(.client(.sessionStop, sessionId: session.id)) }
    }

    public func setSource(_ source: AudioSource, active: Bool) {
        lock.lock()
        if active { activeSources.insert(source) } else { activeSources.remove(source) }
        let sid = activeSession?.id
        lock.unlock()
        currentClient?.send(
            .client(active ? .audioStart : .audioStop, sessionId: sid, payload: ["source": .string(source.rawValue)])
        )
    }

    /// Returns false when no runtime connection is available (chunk is lost and should be counted).
    @discardableResult
    public func sendAudio(_ chunk: AudioChunk) -> Bool {
        guard let client = currentClient else { return false }
        client.sendAudio(chunk)
        return true
    }

    public func send(_ envelope: Envelope) {
        currentClient?.send(envelope)
    }

    // MARK: Lifecycle

    private func launch() async throws {
        let process = RuntimeProcess(config: launchConfig)
        process.onLog = { [weak self] line in self?.onLog?(line) }
        process.onExit = { [weak self] status in self?.handleExit(of: process, status: status) }
        let port = try await process.start()
        let client = RuntimeClient(port: port, token: process.token)
        client.onEvent = { [weak self] envelope in self?.onEvent?(envelope) }
        client.onDisconnect = { [weak self] reason in self?.handleDisconnect(of: client, reason: reason) }
        do {
            try await client.connect()
        } catch {
            process.terminate()
            throw error
        }
        let (session, sources) = lock.withLock {
            self.process = process
            self.client = client
            restartAttempt = 0
            return (activeSession, activeSources)
        }
        onState?(.connected(pid: process.pid, port: port))
        if let session {
            client.send(Self.sessionStart(session))
            for source in sources {
                client.send(.client(.audioStart, sessionId: session.id, payload: ["source": .string(source.rawValue)]))
            }
        }
    }

    private func handleExit(of exited: RuntimeProcess, status: Int32) {
        lock.lock()
        let isCurrent = process === exited
        lock.unlock()
        if isCurrent { scheduleRestart(reason: "runtime exited with status \(status)") }
    }

    private func handleDisconnect(of disconnected: RuntimeClient, reason: String) {
        lock.lock()
        let isCurrent = client === disconnected
        let proc = process
        lock.unlock()
        guard isCurrent else { return }
        // A live process with a dead socket is treated as hung: kill it and restart.
        proc?.killHard()
        scheduleRestart(reason: "connection lost: \(reason)")
    }

    private func scheduleRestart(reason: String) {
        lock.lock()
        guard wantsRunning else { lock.unlock(); return }
        let oldClient = client
        client = nil
        process = nil
        restartAttempt += 1
        let attempt = restartAttempt
        lock.unlock()
        oldClient?.close()
        guard attempt <= maxRestartAttempts else {
            onState?(.failed("runtime restarted too many times; last error: \(reason)"))
            return
        }
        onState?(.restarting(attempt: attempt, reason: reason))
        let delay = min(8.0, 0.5 * pow(2.0, Double(attempt - 1)))
        Task.detached { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            guard let self else { return }
            do {
                try await self.launch()
                self.lock.withLock { self.restarts += 1 }
            } catch {
                self.scheduleRestart(reason: String(describing: error))
            }
        }
    }
}
