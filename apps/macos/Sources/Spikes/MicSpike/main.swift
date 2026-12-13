// SP-02: microphone capture spike (AVAudioEngine -> canonical 16 kHz mono chunks).
//
//   swift run mic-spike --seconds 20
// Switch the default input device in System Settings while it runs to test recovery.
import Foundation
import TeleprompterCore

var seconds = 15.0
var it = CommandLine.arguments.dropFirst().makeIterator()
while let a = it.next() {
    switch a {
    case "--seconds": seconds = Double(it.next()!)!
    default: fatalError("unknown argument \(a)")
    }
}

print("Microphone permission: \(MicrophoneCapture.authorizationStatus.rawValue) (0=notDetermined 1=restricted 2=denied 3=authorized)")
print("Default input device: \(defaultInputDeviceName() ?? "unknown")")

final class Counter: @unchecked Sendable {
    let lock = NSLock()
    var chunks = 0
    var gaps = 0
    var lastSeq: UInt64?
    var maxTsJitterMs = 0.0
    var lastTs: UInt64?
}
let counter = Counter()
let chunker = AudioChunker(source: .local, sessionId: UUID()) { chunk in
    counter.lock.withLock {
        if let last = counter.lastSeq, chunk.sequenceId != last + 1 { counter.gaps += 1 }
        if let lastTs = counter.lastTs {
            let delta = Double(Int64(chunk.timestampNs) - Int64(lastTs)) / 1e6
            counter.maxTsJitterMs = max(counter.maxTsJitterMs, abs(delta - 200))
        }
        counter.lastTs = chunk.timestampNs
        counter.lastSeq = chunk.sequenceId
        counter.chunks += 1
    }
}
let mic = MicrophoneCapture { buffer, ts in chunker.append(buffer, timestampNs: ts) }
mic.onEvent = { print("[event] \($0)") }

do {
    try await mic.start()
} catch {
    print("FAILED to start microphone: \(error)")
    exit(2)
}

for second in 1...Int(seconds) {
    try await Task.sleep(nanoseconds: 1_000_000_000)
    let c = mic.counters
    let level = max(-60, c.lastLevelDB)
    let bar = String(repeating: "#", count: Int((level + 60) / 2))
    let chunks = counter.lock.withLock { counter.chunks }
    print(String(format: "t=%3ds chunks=%4d level=%6.1f dBFS %@", second, chunks, c.lastLevelDB, bar))
}
mic.stop()
let c = mic.counters
counter.lock.withLock {
    print("""
    {"seconds": \(seconds), "chunks": \(counter.chunks), "coverage_ratio": \(String(format: "%.3f", Double(counter.chunks) * 0.2 / seconds)), \
    "sequence_gaps": \(counter.gaps), "max_timestamp_jitter_ms": \(String(format: "%.2f", counter.maxTsJitterMs)), \
    "device_changes": \(c.deviceChanges), "restarts": \(c.restarts), "conversion_errors": \(c.conversionErrors)}
    """)
}
