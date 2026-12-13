import Foundation

public enum AudioSource: String, Sendable, CaseIterable {
    case local
    case remote

    var code: UInt8 { self == .local ? 0 : 1 }
}

/// One canonical audio chunk (16 kHz, mono, Float32) ready for transport.
public struct AudioChunk: Sendable, Equatable {
    public var sessionId: UUID
    public var source: AudioSource
    public var sequenceId: UInt64
    public var timestampNs: UInt64
    public var sampleRate: Int
    public var channels: Int
    public var samples: [Float]

    public var durationMs: Int { samples.count * 1000 / max(1, sampleRate * channels) }
}

/// Binary frame layout documented in packages/contracts/protocol.md (44-byte header).
public enum AudioFrameCodec {
    public static let magic: [UInt8] = Array("TPA1".utf8)
    public static let headerVersion: UInt8 = 1
    public static let headerSize = 44
    public static let canonicalSampleRate = 16_000
    public static let canonicalChannels = 1

    public static func encode(_ chunk: AudioChunk) -> Data {
        var data = Data(capacity: headerSize + chunk.samples.count * 4)
        data.append(contentsOf: magic)
        data.append(headerVersion)
        data.append(chunk.source.code)
        appendLE(&data, UInt16(chunk.channels))
        appendLE(&data, UInt32(chunk.sampleRate))
        appendLE(&data, chunk.sequenceId)
        appendLE(&data, chunk.timestampNs)
        let u = chunk.sessionId.uuid
        data.append(contentsOf: [
            u.0, u.1, u.2, u.3, u.4, u.5, u.6, u.7, u.8, u.9, u.10, u.11, u.12, u.13, u.14, u.15,
        ])
        #if _endian(little)
        chunk.samples.withUnsafeBytes { data.append(contentsOf: $0) }
        #else
        for sample in chunk.samples { appendLE(&data, sample.bitPattern) }
        #endif
        return data
    }

    public enum DecodeError: Error { case tooShort, badMagic, badVersion, badSource, misaligned }

    /// Used by tests and diagnostics; the runtime is the production decoder.
    public static func decode(_ data: Data) throws -> AudioChunk {
        let bytes = [UInt8](data)
        guard bytes.count > headerSize else { throw DecodeError.tooShort }
        guard Array(bytes[0..<4]) == magic else { throw DecodeError.badMagic }
        guard bytes[4] == headerVersion else { throw DecodeError.badVersion }
        guard let source = bytes[5] == 0 ? AudioSource.local : (bytes[5] == 1 ? .remote : nil) else {
            throw DecodeError.badSource
        }
        guard (bytes.count - headerSize) % 4 == 0 else { throw DecodeError.misaligned }
        let channels = Int(readLE(bytes, 6, as: UInt16.self))
        let rate = Int(readLE(bytes, 8, as: UInt32.self))
        let seq = readLE(bytes, 12, as: UInt64.self)
        let ts = readLE(bytes, 20, as: UInt64.self)
        let u = Array(bytes[28..<44])
        let uuid = UUID(uuid: (u[0], u[1], u[2], u[3], u[4], u[5], u[6], u[7], u[8], u[9], u[10], u[11], u[12], u[13], u[14], u[15]))
        var samples: [Float] = []
        samples.reserveCapacity((bytes.count - headerSize) / 4)
        var offset = headerSize
        while offset < bytes.count {
            samples.append(Float(bitPattern: readLE(bytes, offset, as: UInt32.self)))
            offset += 4
        }
        return AudioChunk(
            sessionId: uuid, source: source, sequenceId: seq, timestampNs: ts,
            sampleRate: rate, channels: channels, samples: samples
        )
    }

    private static func appendLE<T: FixedWidthInteger>(_ data: inout Data, _ value: T) {
        withUnsafeBytes(of: value.littleEndian) { data.append(contentsOf: $0) }
    }

    private static func readLE<T: FixedWidthInteger>(_ bytes: [UInt8], _ offset: Int, as: T.Type) -> T {
        var value: T = 0
        for i in 0..<MemoryLayout<T>.size {
            value |= T(bytes[offset + i]) << (8 * i)
        }
        return value
    }
}
