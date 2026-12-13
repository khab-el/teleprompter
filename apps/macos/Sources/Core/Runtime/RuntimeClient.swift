import Foundation

public struct RuntimeClientStats: Sendable, Equatable {
    public var audioChunksQueued: UInt64 = 0
    public var audioChunksSent: UInt64 = 0
    public var audioChunksDropped: UInt64 = 0
    public var controlMessagesSent: UInt64 = 0
    public var messagesReceived: UInt64 = 0
    public var pendingAudio: Int = 0
}

public enum RuntimeClientError: Error, CustomStringConvertible {
    case notConnected
    case readyTimeout
    case closed(String)

    public var description: String {
        switch self {
        case .notConnected: return "Not connected to the runtime"
        case .readyTimeout: return "Runtime did not send runtime.ready"
        case .closed(let reason): return "Runtime connection closed: \(reason)"
        }
    }
}

/// WebSocket connection to the local runtime.
///
/// Audio uses a bounded send window: at most `maxInFlight` frames are handed to
/// URLSession, and at most `maxPendingAudio` wait behind them. On overflow the
/// oldest pending chunk is dropped and counted — capture callbacks never wait.
public final class RuntimeClient: NSObject, URLSessionWebSocketDelegate, @unchecked Sendable {
    public var onEvent: (@Sendable (Envelope) -> Void)?
    public var onDisconnect: (@Sendable (String) -> Void)?

    public let port: Int
    private let token: String
    private let maxInFlight: Int
    private let maxPendingAudio: Int
    private let queue = DispatchQueue(label: "teleprompter.runtime.client")
    private var session: URLSession!
    private var task: URLSessionWebSocketTask?
    private var pendingAudio: [Data] = []
    private var inFlightAudio = 0
    private var _stats = RuntimeClientStats()
    private var readyContinuation: CheckedContinuation<Envelope, Error>?
    private var closed = false

    public init(port: Int, token: String, maxInFlight: Int = 4, maxPendingAudio: Int = 50) {
        self.port = port
        self.token = token
        self.maxInFlight = maxInFlight
        self.maxPendingAudio = maxPendingAudio
        super.init()
        let opQueue = OperationQueue()
        opQueue.underlyingQueue = queue
        opQueue.maxConcurrentOperationCount = 1
        session = URLSession(configuration: .ephemeral, delegate: self, delegateQueue: opQueue)
    }

    public var stats: RuntimeClientStats {
        queue.sync { var s = _stats; s.pendingAudio = pendingAudio.count; return s }
    }

    /// Connects and waits for runtime.ready.
    @discardableResult
    public func connect(timeout: TimeInterval = 10) async throws -> Envelope {
        var request = URLRequest(url: URL(string: "ws://127.0.0.1:\(port)")!)
        request.setValue(token, forHTTPHeaderField: ProtocolInfo.tokenHeader)
        request.timeoutInterval = timeout
        let task = session.webSocketTask(with: request)
        task.maximumMessageSize = 1 << 20
        queue.sync { self.task = task }
        let ready: Envelope = try await withCheckedThrowingContinuation { continuation in
            queue.async {
                self.readyContinuation = continuation
                task.resume()
                self.receive(on: task)
                self.queue.asyncAfter(deadline: .now() + timeout) {
                    if let c = self.readyContinuation {
                        self.readyContinuation = nil
                        c.resume(throwing: RuntimeClientError.readyTimeout)
                    }
                }
            }
        }
        return ready
    }

    public func close() {
        queue.async {
            self.closed = true
            self.task?.cancel(with: .normalClosure, reason: nil)
            self.task = nil
            self.pendingAudio.removeAll()
        }
    }

    public func send(_ envelope: Envelope) {
        guard let text = try? envelope.jsonString() else { return }
        queue.async {
            guard let task = self.task else { return }
            self._stats.controlMessagesSent += 1
            task.send(.string(text)) { [weak self] error in
                if let error { self?.handleFailure("send failed: \(error.localizedDescription)") }
            }
        }
    }

    /// Non-blocking; safe to call from audio threads.
    public func sendAudio(_ chunk: AudioChunk) {
        queue.async {
            let frame = AudioFrameCodec.encode(chunk)
            self._stats.audioChunksQueued += 1
            if self.pendingAudio.count >= self.maxPendingAudio {
                self.pendingAudio.removeFirst()
                self._stats.audioChunksDropped += 1
            }
            self.pendingAudio.append(frame)
            self.pumpAudio()
        }
    }

    private func pumpAudio() {
        guard let task else { return }
        while inFlightAudio < maxInFlight, !pendingAudio.isEmpty {
            let frame = pendingAudio.removeFirst()
            inFlightAudio += 1
            task.send(.data(frame)) { [weak self] error in
                guard let self else { return }
                self.queue.async {
                    self.inFlightAudio -= 1
                    if let error {
                        self.handleFailure("audio send failed: \(error.localizedDescription)")
                    } else {
                        self._stats.audioChunksSent += 1
                        self.pumpAudio()
                    }
                }
            }
        }
    }

    private func receive(on task: URLSessionWebSocketTask) {
        task.receive { [weak self] result in
            guard let self else { return }
            switch result {
            case .failure(let error):
                self.handleFailure(error.localizedDescription)
            case .success(let message):
                if case .string(let text) = message, let envelope = try? Envelope.decode(text) {
                    self._stats.messagesReceived += 1
                    if envelope.runtimeEvent == .runtimeReady, let c = self.readyContinuation {
                        self.readyContinuation = nil
                        c.resume(returning: envelope)
                    }
                    self.onEvent?(envelope)
                }
                if self.task === task { self.receive(on: task) }
            }
        }
    }

    private func handleFailure(_ reason: String) {
        queue.async {
            guard !self.closed, self.task != nil else { return }
            self.task?.cancel(with: .abnormalClosure, reason: nil)
            self.task = nil
            self.pendingAudio.removeAll()
            self.inFlightAudio = 0
            if let c = self.readyContinuation {
                self.readyContinuation = nil
                c.resume(throwing: RuntimeClientError.closed(reason))
            }
            self.onDisconnect?(reason)
        }
    }

    public func urlSession(
        _ session: URLSession, webSocketTask: URLSessionWebSocketTask,
        didCloseWith closeCode: URLSessionWebSocketTask.CloseCode, reason: Data?
    ) {
        handleFailure("closed with code \(closeCode.rawValue)")
    }
}
