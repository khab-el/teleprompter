import Foundation
import Testing
@testable import TeleprompterCore

private final class Collector: @unchecked Sendable {
    private let lock = NSLock()
    private var _chunks: [AudioChunk] = []
    var chunks: [AudioChunk] { lock.lock(); defer { lock.unlock() }; return _chunks }
    func add(_ c: AudioChunk) { lock.lock(); _chunks.append(c); lock.unlock() }
}

private func feed(_ chunker: AudioChunker, count: Int, at ts: UInt64) {
    let samples = [Float](repeating: 0.1, count: count)
    samples.withUnsafeBufferPointer { chunker.append($0, timestampNs: ts) }
}

@Suite struct AudioChunkerTests {
    let sid = UUID()

    @Test func emitsFixedSizeSequencedChunksWithContinuousTimestamps() {
        let out = Collector()
        let chunker = AudioChunker(source: .remote, sessionId: sid, chunkDurationMs: 200) { out.add($0) }
        // 10 ms device buffers (160 samples) for 0.5 s.
        for i in 0..<50 { feed(chunker, count: 160, at: 1_000_000_000 + UInt64(i) * 10_000_000) }
        let chunks = out.chunks
        #expect(chunks.count == 2)
        #expect(chunks.map(\.sequenceId) == [0, 1])
        #expect(chunks.allSatisfy { $0.samples.count == 3200 && $0.source == .remote && $0.sessionId == sid })
        #expect(chunks[0].timestampNs == 1_000_000_000)
        #expect(chunks[1].timestampNs == 1_200_000_000)
        chunker.flush()
        #expect(out.chunks.last?.samples.count == 1600)
        #expect(out.chunks.last?.sequenceId == 2)
    }

    @Test func timestampJumpFlushesPartialChunkAndReanchors() {
        let out = Collector()
        let chunker = AudioChunker(source: .local, sessionId: sid, chunkDurationMs: 200) { out.add($0) }
        feed(chunker, count: 1600, at: 1_000_000_000)
        // Interruption: next buffer arrives 2 s later.
        feed(chunker, count: 3200, at: 3_100_000_000)
        let chunks = out.chunks
        #expect(chunks.count == 2)
        #expect(chunks[0].samples.count == 1600)
        #expect(chunks[1].timestampNs == 3_100_000_000)
        #expect(chunks.map(\.sequenceId) == [0, 1])
    }

    @Test func resetStartsNewSession() {
        let out = Collector()
        let chunker = AudioChunker(source: .local, sessionId: sid) { out.add($0) }
        feed(chunker, count: 3200, at: 0)
        let next = UUID()
        chunker.reset(sessionId: next)
        feed(chunker, count: 3200, at: 10_000_000_000)
        #expect(out.chunks.last?.sessionId == next)
        #expect(out.chunks.last?.sequenceId == 0)
    }

    @Test func rmsLevel() {
        #expect(rmsLevelDB([]) == -160)
        #expect(abs(rmsLevelDB([1, -1, 1, -1])) < 0.001)
    }
}
