// SP-01: ScreenCaptureKit system-audio spike.
//
//   swift run sck-spike --seconds 30
//   swift run sck-spike --seconds 60 --restart-every 15     # stop/start recovery
//   swift run sck-spike --seconds 10 --wav /tmp/sck.wav     # explicit opt-in debug dump
//   swift run sck-spike --rate 16000 --channels 1           # let SCK resample
//
// Play audio in any app (browser call, Zoom, Music) while it runs.
import AVFoundation
import Foundation
import TeleprompterCore

var seconds = 20.0
var restartEvery: Double?
var wavPath: String?
var rate = 48_000
var channels = 2
var it = CommandLine.arguments.dropFirst().makeIterator()
while let a = it.next() {
    switch a {
    case "--seconds": seconds = Double(it.next()!)!
    case "--restart-every": restartEvery = Double(it.next()!)!
    case "--wav": wavPath = it.next()
    case "--rate": rate = Int(it.next()!)!
    case "--channels": channels = Int(it.next()!)!
    default: fatalError("unknown argument \(a)")
    }
}

print("Screen & System Audio Recording permission: \(SystemAudioCapture.hasPermission() ? "granted" : "NOT granted")")
print("Default output device: \(defaultOutputDeviceName() ?? "unknown")")
if !SystemAudioCapture.hasPermission() {
    SystemAudioCapture.requestPermission()
}

final class Recorder: @unchecked Sendable {
    let lock = NSLock()
    var chunks = 0
    var lastSeq: UInt64?
    var gaps = 0
    var samples: [Float] = []
    var keepSamples: Bool
    var firstTs: UInt64?
    var lastTs: UInt64 = 0
    var events: [String] = []
    init(keepSamples: Bool) { self.keepSamples = keepSamples }
}
let rec = Recorder(keepSamples: wavPath != nil)
let sid = UUID()
let chunker = AudioChunker(source: .remote, sessionId: sid) { chunk in
    rec.lock.withLock {
        if let last = rec.lastSeq, chunk.sequenceId != last + 1 { rec.gaps += 1 }
        rec.lastSeq = chunk.sequenceId
        rec.chunks += 1
        if rec.firstTs == nil { rec.firstTs = chunk.timestampNs }
        rec.lastTs = chunk.timestampNs
        if rec.keepSamples { rec.samples += chunk.samples }
    }
}
let capture = SystemAudioCapture(requestedSampleRate: rate, requestedChannels: channels) { buffer, ts in
    chunker.append(buffer, timestampNs: ts)
}
capture.onEvent = { event in
    let line = "\(String(format: "%.3f", Double(HostClock.nowNs()) / 1e9)) \(event)"
    print("[event] \(line)")
    rec.lock.withLock { rec.events.append(line) }
}

let startNs = HostClock.nowNs()
do {
    try await capture.start()
} catch {
    print("FAILED to start capture: \(error)")
    exit(2)
}
print("capture started in \(Double(HostClock.nowNs() - startNs) / 1e6) ms")

var restartTimes: [Double] = []
var lastRestart = 0.0
for second in 1...Int(seconds) {
    try await Task.sleep(nanoseconds: 1_000_000_000)
    let c = capture.counters
    let chunks = rec.lock.withLock { rec.chunks }
    print(String(format: "t=%3ds buffers=%6llu chunks=%5d level=%6.1f dBFS restarts=%llu interruptions=%llu devchanges=%llu",
                 second, c.buffers, chunks, c.lastLevelDB, c.restarts, c.interruptions, c.deviceChanges))
    if let every = restartEvery, Double(second) - lastRestart >= every, Double(second) < seconds {
        lastRestart = Double(second)
        let t0 = HostClock.nowNs()
        do {
            try await capture.restartNow()
            restartTimes.append(Double(HostClock.nowNs() - t0) / 1e6)
            print("[spike] restart took \(restartTimes.last!) ms")
        } catch {
            print("[spike] restart FAILED: \(error)")
        }
    }
}
await capture.stop()
chunker.flush()

let c = capture.counters
let summary: [String: Any] = rec.lock.withLock {
    let capturedS = Double(rec.chunks) * 0.2
    return [
        "requested_format": "\(rate) Hz x \(channels)",
        "seconds": seconds,
        "buffers": c.buffers,
        "chunks": rec.chunks,
        "captured_audio_s": capturedS,
        "coverage_ratio": capturedS / seconds,
        "sequence_gaps": rec.gaps,
        "conversion_errors": c.conversionErrors,
        "restarts": c.restarts,
        "restart_ms": restartTimes,
        "interruptions": c.interruptions,
        "device_changes": c.deviceChanges,
        "events": rec.events,
    ]
}
print(String(decoding: try JSONSerialization.data(withJSONObject: summary, options: [.prettyPrinted, .sortedKeys]), as: UTF8.self))

if let wavPath {
    let samples = rec.lock.withLock { rec.samples }
    let format = CanonicalAudioConverter.canonicalFormat
    let file = try AVAudioFile(forWriting: URL(fileURLWithPath: wavPath), settings: format.settings)
    let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(samples.count))!
    buffer.frameLength = AVAudioFrameCount(samples.count)
    samples.withUnsafeBufferPointer { buffer.floatChannelData![0].update(from: $0.baseAddress!, count: samples.count) }
    try file.write(from: buffer)
    print("debug WAV written to \(wavPath) (delete it after inspection)")
}
