// SP-03: Swift <-> Python IPC spike.
//
// Starts the runtime as a child process, opens the authenticated WebSocket,
// streams real-time audio as binary frames and measures round-trip latency,
// audio loss, transcript latency and recovery after a runtime crash.
//
//   swift run ipc-spike --seconds 60
//   swift run ipc-spike --seconds 120 --wav-dir ../../benchmarks/audio/generated/english/Samantha-200 --asr
//   swift run ipc-spike --seconds 60 --kill-after 20
//   swift run ipc-spike --seconds 60 --asr --system     # live ScreenCaptureKit audio (play something)
@preconcurrency import AVFoundation
import Foundation
import TeleprompterCore

struct Options {
    var seconds: Double = 30
    var wavDir: String?
    var asr = false
    var killAfter: Double?
    var report: String?
    var chunkMs = 200
    var system = false

    static func parse() -> Options {
        var o = Options()
        var args = CommandLine.arguments.dropFirst().makeIterator()
        while let a = args.next() {
            switch a {
            case "--seconds": o.seconds = Double(args.next()!)!
            case "--wav-dir": o.wavDir = args.next()
            case "--asr": o.asr = true
            case "--kill-after": o.killAfter = Double(args.next()!)!
            case "--report": o.report = args.next()
            case "--chunk-ms": o.chunkMs = Int(args.next()!)!
            case "--system": o.system = true
            default: fatalError("unknown argument \(a)")
            }
        }
        return o
    }
}

final class Stats: @unchecked Sendable {
    let lock = NSLock()
    var rttMs: [Double] = []
    var transcriptLatencyMs: [Double] = []
    var runtimeLatencyMs: [Double] = []
    var transcripts: [String] = []
    var chunksProduced: UInt64 = 0
    var chunksNoConnection: UInt64 = 0
    var maxEnqueueUs: Double = 0
    var receivedByPid: [Int32: UInt64] = [:]
    var gapsByPid: [Int32: UInt64] = [:]
    var currentPid: Int32 = 0
    var sessionStarts = 0
    var errors: [String] = []
    var killAtNs: UInt64?
    var recoveredAfterMs: Double?
    var rssMB: [Double] = []
    var conversation = ConversationLog(capacity: 10_000)
    var conversationUpdates = 0
    var sessionStartNs: UInt64 = 0
    var asrReadyMs: Double?
    var llmReadyMs: Double?
    var suggestionsReady = 0
    var suggestionsFailed: [String: Int] = [:]
    /// From the end of the triggering utterance to suggestion.ready on the client.
    var suggestionEndToEndMs: [Double] = []
    /// Finals produced by flush() after streaming stopped are not live latency samples.
    var streamingStopped = false
}

func percentile(_ values: [Double], _ p: Double) -> Double {
    guard !values.isEmpty else { return 0 }
    let s = values.sorted()
    let k = Double(s.count - 1) * p / 100
    let lo = Int(k), hi = min(lo + 1, s.count - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - Double(lo))
}

/// Loads every wav in a directory as canonical samples, separated by 1.5 s of silence.
func loadWavLoop(_ dir: String) throws -> [Float] {
    let urls = try FileManager.default.contentsOfDirectory(at: URL(fileURLWithPath: dir), includingPropertiesForKeys: nil)
        .filter { $0.pathExtension == "wav" }
        .sorted { $0.lastPathComponent < $1.lastPathComponent }
    var all: [Float] = []
    let converter = CanonicalAudioConverter()
    for url in urls {
        let file = try AVAudioFile(forReading: url)
        let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length))!
        try file.read(into: buffer)
        all += try converter.convert(buffer)
        all += [Float](repeating: 0, count: 24_000)
    }
    return all
}

let options = Options.parse()
let cwd = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
guard let repoRoot = RuntimeLaunchConfig.findRepoRoot(from: cwd) else {
    fatalError("run from inside the repository")
}
let asrArgs = options.asr ? [] : ["--remote-asr", "none", "--local-asr", "none"]
let supervisor = RuntimeSupervisor(launchConfig: .development(repoRoot: repoRoot, extraArguments: asrArgs))
let stats = Stats()
let sessionId = UUID()

supervisor.onState = { state in
    print("[state] \(state)")
    if case .connected(let pid, _) = state { stats.lock.withLock { stats.currentPid = pid } }
}
supervisor.onLog = { line in
    if line.contains("\"ERROR\"") { print("[runtime] \(line.prefix(300))") }
}
supervisor.onEvent = { env in
    let now = HostClock.nowNs()
    switch env.runtimeEvent {
    case .runtimeHealth:
        if let sent = env.payload["ping_timestamp_ns"]?.uint64Value {
            stats.lock.withLock { stats.rttMs.append(Double(now - sent) / 1e6) }
        }
        if let rss = env.payload["rss_bytes"]?.doubleValue {
            stats.lock.withLock { stats.rssMB.append(rss / 1_048_576) }
        }
    case .audioStatus:
        if let remote = env.payload["sources"]?["remote"],
           let received = remote["received"]?.uint64Value, let gaps = remote["gaps"]?.uint64Value {
            stats.lock.withLock {
                stats.receivedByPid[stats.currentPid] = received
                stats.gapsByPid[stats.currentPid] = gaps
            }
        }
    case .sessionStarted:
        stats.lock.withLock {
            stats.sessionStarts += 1
            if let killed = stats.killAtNs, stats.recoveredAfterMs == nil {
                stats.recoveredAfterMs = Double(now - killed) / 1e6
            }
        }
    case .transcriptFinal:
        let text = env.payload["text"]?.stringValue ?? ""
        let end = env.payload["end_timestamp_ns"]?.uint64Value ?? now
        let emitted = env.payload["emitted_at_ns"]?.uint64Value ?? now
        print("[final] \(text)")
        stats.lock.withLock {
            stats.transcripts.append(text)
            guard !stats.streamingStopped else { return }
            stats.transcriptLatencyMs.append(Double(Int64(bitPattern: now &- end)) / 1e6)
            stats.runtimeLatencyMs.append(Double(Int64(bitPattern: emitted &- end)) / 1e6)
        }
    case .conversationUpdated:
        stats.lock.withLock {
            stats.conversationUpdates += 1
            stats.conversation.apply(env)
        }
    case .modelReady:
        stats.lock.withLock {
            let elapsed = Double(now - stats.sessionStartNs) / 1e6
            if env.payload["kind"]?.stringValue == "llm" {
                stats.llmReadyMs = stats.llmReadyMs ?? elapsed
            } else if stats.asrReadyMs == nil {
                stats.asrReadyMs = elapsed
            }
        }
    case .suggestionReady:
        let latency = env.payload["end_to_end_latency_ms"]?.doubleValue
        print("[suggestion] \(env.payload["intent"]?.stringValue ?? "?") e2e=\(latency.map { "\(Int($0)) ms" } ?? "?"): "
              + (env.payload["primary_response"]?.stringValue ?? ""))
        stats.lock.withLock {
            stats.suggestionsReady += 1
            if let latency { stats.suggestionEndToEndMs.append(latency) }
        }
    case .suggestionFailed:
        let reason = env.payload["reason"]?.stringValue ?? "?"
        print("[suggestion] none: \(reason)")
        stats.lock.withLock { stats.suggestionsFailed[reason, default: 0] += 1 }
    case .runtimeError:
        let message = "\(env.error?.code ?? "?"): \(env.error?.message ?? "")"
        print("[error] \(message)")
        stats.lock.withLock { stats.errors.append(message) }
    default:
        break
    }
}

let startNs = HostClock.nowNs()
do {
    try await supervisor.start()
} catch {
    fatalError("runtime start failed: \(error)")
}
print("runtime started in \(Double(HostClock.nowNs() - startNs) / 1e6) ms")
stats.lock.withLock { stats.sessionStartNs = HostClock.nowNs() }
supervisor.startSession(.init(id: sessionId))
supervisor.setSource(.remote, active: true)

let chunker = AudioChunker(source: .remote, sessionId: sessionId, chunkDurationMs: options.chunkMs) { chunk in
    let t0 = HostClock.nowNs()
    let ok = supervisor.sendAudio(chunk)
    let us = Double(HostClock.nowNs() - t0) / 1000
    stats.lock.withLock {
        stats.chunksProduced += 1
        if !ok { stats.chunksNoConnection += 1 }
        stats.maxEnqueueUs = max(stats.maxEnqueueUs, us)
    }
}

let source: [Float]
if let dir = options.wavDir {
    source = try loadWavLoop(dir)
    print("streaming \(source.count / 16_000) s of audio from \(dir) in a loop")
} else {
    source = (0..<16_000).map { 0.1 * sin(2 * Float.pi * 440 * Float($0) / 16_000) }
}

var systemCapture: SystemAudioCapture?
if options.system {
    let capture = SystemAudioCapture(requestedSampleRate: 16_000, requestedChannels: 1) { buffer, ts in
        chunker.append(buffer, timestampNs: ts)
    }
    capture.onEvent = { print("[capture] \($0)") }
    try await capture.start()
    systemCapture = capture
}

// Real-time producer: 20 ms device-like buffers on a dedicated thread.
let producer = Thread {
    if options.system { return }
    let block = 320
    var offset = 0
    let begin = HostClock.nowNs()
    var produced: UInt64 = 0
    var killed = false
    while true {
        let elapsedS = Double(HostClock.nowNs() - begin) / 1e9
        if elapsedS >= options.seconds { break }
        if let k = options.killAfter, !killed, elapsedS >= k {
            killed = true
            print("[spike] killing runtime pid \(supervisor.currentProcess?.pid ?? 0)")
            stats.lock.withLock { stats.killAtNs = HostClock.nowNs() }
            supervisor.currentProcess?.killHard()
        }
        var piece = [Float](repeating: 0, count: block)
        for i in 0..<block { piece[i] = source[(offset + i) % source.count] }
        offset = (offset + block) % source.count
        let ts = begin + produced * 1_000_000_000 / 16_000
        piece.withUnsafeBufferPointer { chunker.append($0, timestampNs: ts) }
        produced += UInt64(block)
        let due = begin + produced * 1_000_000_000 / 16_000
        let now = HostClock.nowNs()
        if due > now { usleep(UInt32((due - now) / 1000)) }
    }
}
producer.start()

// Ping once per second.
var elapsed = 0.0
while elapsed < options.seconds {
    try await Task.sleep(nanoseconds: 1_000_000_000)
    elapsed += 1
    supervisor.send(.client(.runtimePing, payload: ["client_timestamp_ns": .number(Double(HostClock.nowNs()))]))
    if Int(elapsed) % 10 == 0 {
        let s = stats.lock.withLock { (stats.chunksProduced, stats.rttMs.last ?? 0) }
        print("[spike] t=\(Int(elapsed))s chunks=\(s.0) last_rtt=\(String(format: "%.2f", s.1)) ms")
    }
}
await systemCapture?.stop()
// Give the last live utterance time to finalize (VAD silence) before excluding flushed finals.
try await Task.sleep(nanoseconds: 1_500_000_000)
stats.lock.withLock { stats.streamingStopped = true }
chunker.flush()
// Let in-flight audio, final transcripts and the last audio.status arrive.
try await Task.sleep(nanoseconds: options.asr ? 4_000_000_000 : 1_500_000_000)
let clientStats = supervisor.currentClient?.stats
supervisor.stopSession()
try await Task.sleep(nanoseconds: 500_000_000)
supervisor.stop()

let summary: [String: Any] = stats.lock.withLock {
    let received = stats.receivedByPid.values.reduce(0, +)
    let sent = stats.chunksProduced - stats.chunksNoConnection
    return [
        "seconds": options.seconds,
        "asr": options.asr,
        "kill_after_s": options.killAfter ?? NSNull(),
        "chunks_produced": stats.chunksProduced,
        "chunks_without_connection": stats.chunksNoConnection,
        "chunks_received_by_runtime": received,
        "chunks_lost_in_transport": Int64(sent) - Int64(received),
        "client_dropped_backpressure": clientStats?.audioChunksDropped ?? 0,
        "sequence_gaps_seen_by_runtime": stats.gapsByPid.values.reduce(0, +),
        "max_enqueue_us": stats.maxEnqueueUs,
        "rtt_ms_p50": percentile(stats.rttMs, 50),
        "rtt_ms_p95": percentile(stats.rttMs, 95),
        "rtt_ms_max": stats.rttMs.max() ?? 0,
        "rtt_samples": stats.rttMs.count,
        "transcripts": stats.transcripts.count,
        "conversation_updates": stats.conversationUpdates,
        "conversation_turns": stats.conversation.turns.count,
        "asr_ready_after_session_start_ms": stats.asrReadyMs ?? NSNull(),
        "llm_ready_after_session_start_ms": stats.llmReadyMs ?? NSNull(),
        "suggestions_ready": stats.suggestionsReady,
        "suggestions_failed": stats.suggestionsFailed,
        "suggestion_end_to_end_ms_p50": percentile(stats.suggestionEndToEndMs, 50),
        "suggestion_end_to_end_ms_p95": percentile(stats.suggestionEndToEndMs, 95),
        "final_latency_ms_p50": percentile(stats.transcriptLatencyMs, 50),
        "final_latency_ms_p95": percentile(stats.transcriptLatencyMs, 95),
        "final_latency_ms_all": stats.transcriptLatencyMs.map { ($0 * 10).rounded() / 10 },
        "runtime_final_latency_ms_p95": percentile(stats.runtimeLatencyMs, 95),
        "runtime_rss_mb_first": stats.rssMB.first ?? 0,
        "runtime_rss_mb_last": stats.rssMB.last ?? 0,
        "runtime_restarts": supervisor.restarts,
        "recovered_after_ms": stats.recoveredAfterMs ?? NSNull(),
        "session_starts": stats.sessionStarts,
        "errors": stats.errors,
    ]
}
let json = try JSONSerialization.data(withJSONObject: summary, options: [.prettyPrinted, .sortedKeys])
print(String(decoding: json, as: UTF8.self))
if let report = options.report {
    try json.write(to: URL(fileURLWithPath: report))
}
