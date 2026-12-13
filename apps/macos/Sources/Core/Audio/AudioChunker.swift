import Foundation

/// Accumulates canonical (16 kHz mono Float32) samples and emits fixed-size,
/// timestamped, sequence-numbered chunks. Called from realtime audio threads:
/// it never blocks on I/O, only takes a short lock.
public final class AudioChunker: @unchecked Sendable {
    public let source: AudioSource
    public let chunkSamples: Int
    public let sampleRate: Int
    /// A timestamp jump larger than this starts a new run (e.g. after an interruption).
    public let discontinuityThresholdNs: UInt64

    private let lock = NSLock()
    private var sessionId: UUID
    private var nextSequence: UInt64 = 0
    private var pending: [Float] = []
    private var pendingStartNs: UInt64 = 0
    private let sink: @Sendable (AudioChunk) -> Void

    public init(
        source: AudioSource,
        sessionId: UUID,
        chunkDurationMs: Int = 200,
        sampleRate: Int = AudioFrameCodec.canonicalSampleRate,
        discontinuityThresholdMs: Int = 100,
        sink: @escaping @Sendable (AudioChunk) -> Void
    ) {
        precondition((100...250).contains(chunkDurationMs), "chunk duration must be 100–250 ms")
        self.source = source
        self.sessionId = sessionId
        self.sampleRate = sampleRate
        self.chunkSamples = sampleRate * chunkDurationMs / 1000
        self.discontinuityThresholdNs = UInt64(discontinuityThresholdMs) * 1_000_000
        self.sink = sink
        pending.reserveCapacity(chunkSamples * 2)
    }

    /// Starts a new session: sequence numbers restart at 0 and pending audio is discarded.
    public func reset(sessionId: UUID) {
        lock.lock()
        self.sessionId = sessionId
        nextSequence = 0
        pending.removeAll(keepingCapacity: true)
        lock.unlock()
    }

    public func append(_ samples: UnsafeBufferPointer<Float>, timestampNs: UInt64) {
        guard !samples.isEmpty else { return }
        var ready: [AudioChunk] = []
        lock.lock()
        if pending.isEmpty {
            pendingStartNs = timestampNs
        } else {
            let expected = pendingStartNs + nanoseconds(forSamples: pending.count)
            let drift = timestampNs > expected ? timestampNs - expected : expected - timestampNs
            if drift > discontinuityThresholdNs {
                ready.append(makeChunk(pending))
                pending.removeAll(keepingCapacity: true)
                pendingStartNs = timestampNs
            }
        }
        pending.append(contentsOf: samples)
        while pending.count >= chunkSamples {
            ready.append(makeChunk(Array(pending[0..<chunkSamples])))
            pending.removeFirst(chunkSamples)
            pendingStartNs += nanoseconds(forSamples: chunkSamples)
        }
        lock.unlock()
        ready.forEach(sink)
    }

    /// Emits any buffered partial chunk (used when a source stops).
    public func flush() {
        lock.lock()
        let chunk = pending.isEmpty ? nil : makeChunk(pending)
        pending.removeAll(keepingCapacity: true)
        lock.unlock()
        if let chunk { sink(chunk) }
    }

    private func makeChunk(_ samples: [Float]) -> AudioChunk {
        defer { nextSequence += 1 }
        return AudioChunk(
            sessionId: sessionId, source: source, sequenceId: nextSequence, timestampNs: pendingStartNs,
            sampleRate: sampleRate, channels: 1, samples: samples
        )
    }

    private func nanoseconds(forSamples n: Int) -> UInt64 {
        UInt64(n) * 1_000_000_000 / UInt64(sampleRate)
    }
}
