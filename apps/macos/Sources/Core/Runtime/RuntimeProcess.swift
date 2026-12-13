import Foundation
import Security

public struct RuntimeLaunchConfig: Sendable {
    public var executable: URL
    public var arguments: [String]
    public var environment: [String: String]
    public var workingDirectory: URL?
    public var handshakeTimeout: TimeInterval

    public init(
        executable: URL,
        arguments: [String] = [],
        environment: [String: String] = [:],
        workingDirectory: URL? = nil,
        handshakeTimeout: TimeInterval = 60
    ) {
        self.executable = executable
        self.arguments = arguments
        self.environment = environment
        self.workingDirectory = workingDirectory
        self.handshakeTimeout = handshakeTimeout
    }

    /// Development layout: the uv-managed virtualenv inside services/ai-runtime.
    public static func development(repoRoot: URL, extraArguments: [String] = []) -> RuntimeLaunchConfig {
        let runtimeDir = repoRoot.appendingPathComponent("services/ai-runtime")
        return RuntimeLaunchConfig(
            executable: runtimeDir.appendingPathComponent(".venv/bin/ai-runtime"),
            arguments: ["--watch-stdin"] + extraArguments,
            environment: ["TELEPROMPTER_PROMPTS_DIR": repoRoot.appendingPathComponent("prompts").path],
            workingDirectory: runtimeDir
        )
    }

    /// Finds the repository root by walking up from `start` until SPEC.md and services/ are found.
    public static func findRepoRoot(from start: URL) -> URL? {
        var url = start.standardizedFileURL
        for _ in 0..<12 {
            let fm = FileManager.default
            if fm.fileExists(atPath: url.appendingPathComponent("SPEC.md").path),
               fm.fileExists(atPath: url.appendingPathComponent("services/ai-runtime").path) {
                return url
            }
            url.deleteLastPathComponent()
        }
        return nil
    }
}

public enum RuntimeProcessError: Error, CustomStringConvertible {
    case launchFailed(String)
    case handshakeTimeout
    case exitedBeforeHandshake(Int32)
    case badHandshake(String)

    public var description: String {
        switch self {
        case .launchFailed(let m): return "Runtime launch failed: \(m)"
        case .handshakeTimeout: return "Runtime did not report its port in time"
        case .exitedBeforeHandshake(let code): return "Runtime exited with status \(code) before it was ready"
        case .badHandshake(let line): return "Unexpected runtime handshake: \(line.prefix(200))"
        }
    }
}

/// Starts the Python runtime as a child process.
///
/// The token is passed via the environment (not argv, which is visible in `ps`).
/// stdin stays open as a lifeline: when this process dies the runtime sees EOF and exits.
public final class RuntimeProcess: @unchecked Sendable {
    public let config: RuntimeLaunchConfig
    public private(set) var port: Int?
    public let token: String
    public var onExit: (@Sendable (Int32) -> Void)?
    public var onLog: (@Sendable (String) -> Void)?

    private let process = Process()
    private let stdinPipe = Pipe()
    private let stdoutPipe = Pipe()
    private let stderrPipe = Pipe()

    public init(config: RuntimeLaunchConfig) {
        self.config = config
        self.token = Self.makeToken()
    }

    public var pid: Int32 { process.processIdentifier }
    public var isRunning: Bool { process.isRunning }

    public static func makeToken() -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        precondition(SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess)
        return Data(bytes).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// Launches the runtime and waits for `{"event": "runtime.listening", "port": N}` on stdout.
    public func start() async throws -> Int {
        var env = ProcessInfo.processInfo.environment.filter { !$0.key.hasPrefix("TELEPROMPTER_RUNTIME_TOKEN") }
        env.merge(config.environment) { _, new in new }
        env["TELEPROMPTER_RUNTIME_TOKEN"] = token
        env["PYTHONUNBUFFERED"] = "1"
        process.executableURL = config.executable
        process.arguments = config.arguments
        process.environment = env
        if let wd = config.workingDirectory { process.currentDirectoryURL = wd }
        process.standardInput = stdinPipe
        process.standardOutput = stdoutPipe
        process.standardError = stderrPipe

        let lines = LineReader()
        let handshake = AsyncThrowingStream<Int, Error> { continuation in
            stdoutPipe.fileHandleForReading.readabilityHandler = { handle in
                let data = handle.availableData
                if data.isEmpty {
                    handle.readabilityHandler = nil
                    return
                }
                for line in lines.feed(data) {
                    guard let json = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any],
                          json["event"] as? String == "runtime.listening"
                    else { continue }
                    if let port = json["port"] as? Int {
                        continuation.yield(port)
                        continuation.finish()
                    } else {
                        continuation.finish(throwing: RuntimeProcessError.badHandshake(line))
                    }
                }
            }
            process.terminationHandler = { [weak self] proc in
                continuation.finish(throwing: RuntimeProcessError.exitedBeforeHandshake(proc.terminationStatus))
                self?.onExit?(proc.terminationStatus)
            }
        }
        let stderrLines = LineReader()
        stderrPipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil; return }
            for line in stderrLines.feed(data) { self?.onLog?(line) }
        }

        do {
            try process.run()
        } catch {
            throw RuntimeProcessError.launchFailed(error.localizedDescription)
        }

        let timeout = config.handshakeTimeout
        let port = try await withThrowingTaskGroup(of: Int.self) { group in
            group.addTask {
                for try await port in handshake { return port }
                throw RuntimeProcessError.handshakeTimeout
            }
            group.addTask {
                try await Task.sleep(nanoseconds: UInt64(timeout * 1_000_000_000))
                throw RuntimeProcessError.handshakeTimeout
            }
            let first = try await group.next()!
            group.cancelAll()
            return first
        }
        self.port = port
        return port
    }

    /// Graceful stop: close stdin (runtime exits on EOF), then SIGTERM, then SIGKILL.
    public func terminate(grace: TimeInterval = 3) {
        guard process.isRunning else { return }
        try? stdinPipe.fileHandleForWriting.close()
        let deadline = Date().addingTimeInterval(grace)
        while process.isRunning && Date() < deadline { usleep(50_000) }
        if process.isRunning { process.terminate() }
        let killDeadline = Date().addingTimeInterval(1)
        while process.isRunning && Date() < killDeadline { usleep(50_000) }
        if process.isRunning { kill(process.processIdentifier, SIGKILL) }
    }

    /// Simulates a crash (used by spikes and failure tests).
    public func killHard() {
        if process.isRunning { kill(process.processIdentifier, SIGKILL) }
    }
}

/// Splits a byte stream into UTF-8 lines.
final class LineReader: @unchecked Sendable {
    private var buffer = Data()
    private let lock = NSLock()

    func feed(_ data: Data) -> [String] {
        lock.lock(); defer { lock.unlock() }
        buffer.append(data)
        var lines: [String] = []
        while let idx = buffer.firstIndex(of: 0x0A) {
            let line = buffer[buffer.startIndex..<idx]
            lines.append(String(decoding: line, as: UTF8.self))
            buffer.removeSubrange(buffer.startIndex...idx)
        }
        return lines
    }
}
