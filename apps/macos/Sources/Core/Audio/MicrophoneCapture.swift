@preconcurrency import AVFoundation
import Foundation

/// Captures the default microphone with AVAudioEngine and delivers canonical samples.
/// Reinstalls the tap and restarts the engine when the hardware configuration changes.
public final class MicrophoneCapture: @unchecked Sendable {
    public typealias SampleHandler = @Sendable (UnsafeBufferPointer<Float>, UInt64) -> Void

    public var onEvent: (@Sendable (CaptureEvent) -> Void)?
    public var onLevel: (@Sendable (Float) -> Void)?

    private let onSamples: SampleHandler
    private var engine = AVAudioEngine()
    private let converter = CanonicalAudioConverter()
    private let lock = NSLock()
    private let controlQueue = DispatchQueue(label: "teleprompter.mic.control")
    private var running = false
    private var configObserver: NSObjectProtocol?
    private var _counters = CaptureCounters()

    public init(onSamples: @escaping SampleHandler) {
        self.onSamples = onSamples
    }

    public var counters: CaptureCounters {
        lock.lock(); defer { lock.unlock() }
        return _counters
    }

    public static var authorizationStatus: AVAuthorizationStatus {
        AVCaptureDevice.authorizationStatus(for: .audio)
    }

    public static func requestPermission() async -> Bool {
        await AVCaptureDevice.requestAccess(for: .audio)
    }

    public func start() async throws {
        switch Self.authorizationStatus {
        case .authorized: break
        case .notDetermined:
            guard await Self.requestPermission() else {
                onEvent?(.permissionDenied(source: .local))
                throw AudioCaptureError.permissionDenied("Microphone")
            }
        default:
            onEvent?(.permissionDenied(source: .local))
            throw AudioCaptureError.permissionDenied("Microphone")
        }
        try controlQueue.sync {
            running = true
            try startEngine()
            configObserver = NotificationCenter.default.addObserver(
                forName: .AVAudioEngineConfigurationChange, object: nil, queue: nil
            ) { [weak self] _ in
                self?.controlQueue.async { self?.handleConfigurationChange() }
            }
        }
    }

    public func stop() {
        controlQueue.sync {
            running = false
            if let configObserver { NotificationCenter.default.removeObserver(configObserver) }
            configObserver = nil
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
        }
        onEvent?(.stopped(source: .local))
    }

    private func startEngine() throws {
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            throw AudioCaptureError.engineFailed("No input device available")
        }
        // ~100 ms of hardware frames per callback.
        let bufferSize = AVAudioFrameCount(format.sampleRate / 10)
        input.installTap(onBus: 0, bufferSize: bufferSize, format: format) { [weak self] buffer, time in
            self?.handle(buffer: buffer, time: time)
        }
        engine.prepare()
        do {
            try engine.start()
        } catch {
            input.removeTap(onBus: 0)
            throw AudioCaptureError.engineFailed(error.localizedDescription)
        }
        onEvent?(.started(source: .local, detail: "\(defaultInputDeviceName() ?? "input") \(format.sampleRate) Hz x \(format.channelCount)"))
    }

    private func handle(buffer: AVAudioPCMBuffer, time: AVAudioTime) {
        let timestamp = time.isHostTimeValid ? HostClock.nanoseconds(fromHostTicks: time.hostTime) : HostClock.nowNs()
        do {
            let samples = try converter.convert(buffer)
            let level = rmsLevelDB(samples)
            lock.lock()
            _counters.buffers += 1
            _counters.canonicalSamples += UInt64(samples.count)
            _counters.lastLevelDB = level
            lock.unlock()
            onLevel?(level)
            samples.withUnsafeBufferPointer { onSamples($0, timestamp) }
        } catch {
            lock.withLock { _counters.conversionErrors += 1 }
        }
    }

    private func handleConfigurationChange() {
        guard running else { return }
        lock.withLock { _counters.deviceChanges += 1; _counters.restarts += 1 }
        onEvent?(.deviceChanged(source: .local, detail: "input -> \(defaultInputDeviceName() ?? "unknown")"))
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        // A fresh engine picks up the new default input device reliably.
        engine = AVAudioEngine()
        converter.reset()
        for attempt in 1...5 {
            do {
                try startEngine()
                return
            } catch {
                onEvent?(.restarting(source: .local, attempt: attempt, delayMs: 200 * attempt))
                Thread.sleep(forTimeInterval: 0.2 * Double(attempt))
            }
        }
        onEvent?(.failed(source: .local, reason: "microphone could not be restarted after a device change"))
    }
}
