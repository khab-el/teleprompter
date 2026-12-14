import Foundation
import TeleprompterCore

enum BundledRuntimeInstaller {
    static func prepare(progress: @escaping @Sendable (String) -> Void) async throws -> RuntimeLaunchConfig? {
        guard let resources = Bundle.main.resourceURL else { return nil }
        let project = resources.appendingPathComponent("runtime-src")
        let uv = resources.appendingPathComponent("uv")
        let prompts = resources.appendingPathComponent("prompts")
        let modelScript = resources.appendingPathComponent("scripts/download_models.sh")
        let fileManager = FileManager.default
        guard fileManager.fileExists(atPath: project.appendingPathComponent("pyproject.toml").path),
              fileManager.isExecutableFile(atPath: uv.path),
              fileManager.fileExists(atPath: prompts.appendingPathComponent("conversation_system.md").path),
              fileManager.isExecutableFile(atPath: modelScript.path)
        else {
            return nil
        }

        let support = try fileManager.url(
            for: .applicationSupportDirectory,
            in: .userDomainMask,
            appropriateFor: nil,
            create: true
        ).appendingPathComponent("AITeleprompter", isDirectory: true)
        let runtime = support.appendingPathComponent("runtime", isDirectory: true)
        let pythonInstall = support.appendingPathComponent("python", isDirectory: true)
        let models = support.appendingPathComponent("models", isDirectory: true)
        try fileManager.createDirectory(at: support, withIntermediateDirectories: true)

        var environment = ProcessInfo.processInfo.environment
        environment["UV_PROJECT_ENVIRONMENT"] = runtime.path
        environment["UV_PYTHON_INSTALL_DIR"] = pythonInstall.path
        environment["TELEPROMPTER_MODELS_DIR"] = models.path
        let python = runtime.appendingPathComponent("bin/python")

        progress("Installing local runtime and speech engines…")
        try await run(
            uv,
            arguments: [
                "--managed-python", "sync", "--project", project.path, "--python", "3.12",
                "--extra", "asr", "--extra", "llm", "--no-dev", "--no-editable",
            ],
            environment: environment,
            progress: progress
        )

        progress("Downloading speech and language models (several GB)…")
        environment["TELEPROMPTER_PYTHON"] = python.path
        try await run(
            URL(fileURLWithPath: "/bin/bash"),
            arguments: [modelScript.path, "app"],
            environment: environment,
            progress: progress
        )

        return RuntimeLaunchConfig(
            executable: runtime.appendingPathComponent("bin/ai-runtime"),
            arguments: ["--watch-stdin"],
            environment: [
                "TELEPROMPTER_PROMPTS_DIR": prompts.path,
                "TELEPROMPTER_MODELS_DIR": models.path,
            ],
            workingDirectory: support
        )
    }

    private static func run(
        _ executable: URL,
        arguments: [String],
        environment: [String: String],
        progress: @escaping @Sendable (String) -> Void
    ) async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            let process = Process()
            let output = Pipe()
            let captured = LockedOutput()
            process.executableURL = executable
            process.arguments = arguments
            process.environment = environment
            process.standardOutput = output
            process.standardError = output
            output.fileHandleForReading.readabilityHandler = { handle in
                let data = handle.availableData
                guard !data.isEmpty else {
                    handle.readabilityHandler = nil
                    return
                }
                captured.append(data)
                for line in String(decoding: data, as: UTF8.self).split(whereSeparator: \.isNewline) {
                    progress(String(line))
                }
            }
            process.terminationHandler = { process in
                output.fileHandleForReading.readabilityHandler = nil
                let remaining = output.fileHandleForReading.readDataToEndOfFile()
                captured.append(remaining)
                guard process.terminationStatus == 0 else {
                    let details = captured.tail
                    continuation.resume(
                        throwing: RuntimeInstallError.commandFailed(
                            executable.lastPathComponent,
                            process.terminationStatus,
                            details
                        )
                    )
                    return
                }
                continuation.resume()
            }
            do {
                try process.run()
            } catch {
                output.fileHandleForReading.readabilityHandler = nil
                continuation.resume(throwing: error)
            }
        }
    }
}

private final class LockedOutput: @unchecked Sendable {
    private let lock = NSLock()
    private var data = Data()

    func append(_ value: Data) {
        lock.withLock { data.append(value) }
    }

    var tail: String {
        lock.withLock { String(decoding: data.suffix(2000), as: UTF8.self) }
    }
}

enum RuntimeInstallError: Error, LocalizedError {
    case bundleIncomplete
    case commandFailed(String, Int32, String)

    var errorDescription: String? {
        switch self {
        case .bundleIncomplete:
            return "The app is missing its bundled runtime installer."
        case .commandFailed(let name, let status, let output):
            return "\(name) exited with status \(status): \(output)"
        }
    }
}
