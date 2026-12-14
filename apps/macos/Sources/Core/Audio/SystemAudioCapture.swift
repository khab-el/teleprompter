@preconcurrency import AVFoundation
import CoreAudio
import CoreMedia
import Foundation
@preconcurrency import ScreenCaptureKit

public enum CaptureEvent: Sendable, Equatable {
    case started(source: AudioSource, detail: String)
    case stopped(source: AudioSource)
    case interrupted(source: AudioSource, reason: String)
    case restarting(source: AudioSource, attempt: Int, delayMs: Int)
    case formatChanged(source: AudioSource, format: String)
    case deviceChanged(source: AudioSource, detail: String)
    case permissionDenied(source: AudioSource)
    case failed(source: AudioSource, reason: String)
}

public struct CaptureCounters: Sendable, Equatable {
    public var buffers: UInt64 = 0
    public var canonicalSamples: UInt64 = 0
    public var restarts: UInt64 = 0
    public var interruptions: UInt64 = 0
    public var deviceChanges: UInt64 = 0
    public var conversionErrors: UInt64 = 0
    public var lastLevelDB: Float = -160
}

/// Captures system audio output (all apps except this one) with ScreenCaptureKit.
/// Only an audio stream output is registered; video frames are configured at the
/// minimum size/rate and are never delivered to the app.
public final class SystemAudioCapture: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    public typealias SampleHandler = @Sendable (UnsafeBufferPointer<Float>, UInt64) -> Void

    public var onEvent: (@Sendable (CaptureEvent) -> Void)?
    public let requestedSampleRate: Int
    public let requestedChannels: Int

    private let onSamples: SampleHandler
    private let sampleQueue = DispatchQueue(label: "teleprompter.sck.audio", qos: .userInteractive)
    private let controlQueue = DispatchQueue(label: "teleprompter.sck.control")
    private let converter = CanonicalAudioConverter()
    private let lock = NSLock()
    private var stream: SCStream?
    private var wantsRunning = false
    private var restartAttempt = 0
    private var _counters = CaptureCounters()
    private var outputDeviceListener: AudioObjectPropertyListenerBlock?

    public init(requestedSampleRate: Int = 48_000, requestedChannels: Int = 2, onSamples: @escaping SampleHandler) {
        self.requestedSampleRate = requestedSampleRate
        self.requestedChannels = requestedChannels
        self.onSamples = onSamples
    }

    public var counters: CaptureCounters {
        lock.lock(); defer { lock.unlock() }
        return _counters
    }

    /// True if Screen & System Audio Recording permission is already granted.
    public static func hasPermission() -> Bool { CGPreflightScreenCaptureAccess() }

    /// Shows the system permission prompt (once); the user must grant access in System Settings.
    @discardableResult
    public static func requestPermission() -> Bool { CGRequestScreenCaptureAccess() }

    public func start() async throws {
        lock.withLock { wantsRunning = true }
        installOutputDeviceListener()
        try await startStream()
    }

    public func stop() async {
        let current: SCStream? = lock.withLock {
            wantsRunning = false
            defer { stream = nil }
            return stream
        }
        removeOutputDeviceListener()
        if let current {
            try? await current.stopCapture()
        }
        onEvent?(.stopped(source: .remote))
    }

    private func startStream() async throws {
        let content: SCShareableContent
        do {
            content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        } catch {
            if !Self.hasPermission() {
                onEvent?(.permissionDenied(source: .remote))
                throw AudioCaptureError.permissionDenied("Screen & System Audio Recording")
            }
            throw error
        }
        guard let display = content.displays.first else { throw AudioCaptureError.noDisplay }
        let filter = SCContentFilter(display: display, excludingApplications: [], exceptingWindows: [])
        let config = SCStreamConfiguration()
        config.capturesAudio = true
        config.excludesCurrentProcessAudio = true
        config.sampleRate = requestedSampleRate
        config.channelCount = requestedChannels
        // Video cannot be disabled entirely; keep it as cheap as possible.
        config.width = 2
        config.height = 2
        config.minimumFrameInterval = CMTime(value: 1, timescale: 1)
        config.showsCursor = false
        config.queueDepth = 3

        let newStream = SCStream(filter: filter, configuration: config, delegate: self)
        try newStream.addStreamOutput(self, type: .audio, sampleHandlerQueue: sampleQueue)
        try await newStream.startCapture()
        lock.withLock {
            stream = newStream
            restartAttempt = 0
        }
        onEvent?(.started(source: .remote, detail: "ScreenCaptureKit \(requestedSampleRate) Hz x \(requestedChannels)"))
    }

    // MARK: SCStreamOutput

    public func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, sampleBuffer.isValid, sampleBuffer.numSamples > 0 else { return }
        guard let description = sampleBuffer.formatDescription,
              let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(description),
              let format = AVAudioFormat(streamDescription: asbd)
        else { return }
        let timestamp = HostClock.nanoseconds(fromHostTime: sampleBuffer.presentationTimeStamp) ?? HostClock.nowNs()
        let previousFormat = converter.inputFormat
        do {
            try sampleBuffer.withAudioBufferList { audioBufferList, _ in
                guard let pcm = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: audioBufferList.unsafePointer) else {
                    return
                }
                let samples = try converter.convert(pcm)
                if previousFormat == nil || !(previousFormat!.isEqual(format)) {
                    onEvent?(.formatChanged(source: .remote, format: "\(format.sampleRate) Hz x \(format.channelCount)"))
                }
                lock.lock()
                _counters.buffers += 1
                _counters.canonicalSamples += UInt64(samples.count)
                _counters.lastLevelDB = rmsLevelDB(samples)
                lock.unlock()
                samples.withUnsafeBufferPointer { onSamples($0, timestamp) }
            }
        } catch {
            lock.withLock { _counters.conversionErrors += 1 }
        }
    }

    // MARK: SCStreamDelegate

    public func stream(_ stream: SCStream, didStopWithError error: Error) {
        lock.lock()
        let shouldRestart = wantsRunning
        self.stream = nil
        _counters.interruptions += 1
        restartAttempt += 1
        let attempt = restartAttempt
        lock.unlock()
        onEvent?(.interrupted(source: .remote, reason: error.localizedDescription))
        guard shouldRestart else { return }
        scheduleRestart(attempt: attempt)
    }

    private func scheduleRestart(attempt: Int) {
        let delayMs = min(10_000, 250 * (1 << min(attempt, 6)))
        onEvent?(.restarting(source: .remote, attempt: attempt, delayMs: delayMs))
        controlQueue.asyncAfter(deadline: .now() + .milliseconds(delayMs)) { [weak self] in
            guard let self else { return }
            Task {
                let stillWanted = self.lock.withLock { self.wantsRunning && self.stream == nil }
                guard stillWanted else { return }
                do {
                    try await self.startStream()
                    self.lock.withLock { self._counters.restarts += 1 }
                } catch {
                    self.onEvent?(.failed(source: .remote, reason: String(describing: error)))
                    let next = self.lock.withLock {
                        self.restartAttempt += 1
                        return self.restartAttempt
                    }
                    self.scheduleRestart(attempt: next)
                }
            }
        }
    }

    /// Forces a stream restart, e.g. to validate recovery behavior in the spike.
    public func restartNow() async throws {
        let current: SCStream? = lock.withLock {
            defer { stream = nil }
            return stream
        }
        try? await current?.stopCapture()
        try await startStream()
        lock.withLock { _counters.restarts += 1 }
    }

    // MARK: Output device changes (diagnostics; SCK keeps capturing the system mix)

    private func installOutputDeviceListener() {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultOutputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        let listener: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
            guard let self else { return }
            self.lock.withLock { self._counters.deviceChanges += 1 }
            self.onEvent?(.deviceChanged(source: .remote, detail: "default output -> \(defaultOutputDeviceName() ?? "unknown")"))
        }
        if AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &address, controlQueue, listener) == noErr {
            outputDeviceListener = listener
        }
    }

    private func removeOutputDeviceListener() {
        guard let listener = outputDeviceListener else { return }
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultOutputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        AudioObjectRemovePropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &address, controlQueue, listener)
        outputDeviceListener = nil
    }
}

public func defaultOutputDeviceName() -> String? {
    defaultDeviceName(selector: kAudioHardwarePropertyDefaultOutputDevice)
}

public func defaultInputDeviceName() -> String? {
    defaultDeviceName(selector: kAudioHardwarePropertyDefaultInputDevice)
}

private func defaultDeviceName(selector: AudioObjectPropertySelector) -> String? {
    var deviceID = AudioDeviceID(0)
    var size = UInt32(MemoryLayout<AudioDeviceID>.size)
    var address = AudioObjectPropertyAddress(
        mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain
    )
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &deviceID) == noErr
    else { return nil }
    var name: Unmanaged<CFString>?
    size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    address.mSelector = kAudioObjectPropertyName
    guard AudioObjectGetPropertyData(deviceID, &address, 0, nil, &size, &name) == noErr, let name else { return nil }
    return name.takeRetainedValue() as String
}
