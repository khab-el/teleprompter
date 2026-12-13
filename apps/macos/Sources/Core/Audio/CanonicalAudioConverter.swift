@preconcurrency import AVFoundation
import Foundation

/// Converts arbitrary PCM input into the canonical 16 kHz mono Float32 format.
/// Not thread-safe: each capture pipeline owns one converter on its own thread.
public final class CanonicalAudioConverter {
    public static let canonicalFormat = AVAudioFormat(
        commonFormat: .pcmFormatFloat32,
        sampleRate: Double(AudioFrameCodec.canonicalSampleRate),
        channels: 1,
        interleaved: false
    )!

    public private(set) var inputFormat: AVAudioFormat?
    private var converter: AVAudioConverter?

    public init() {}

    /// Returns canonical samples for `buffer`. Recreates the converter when the input format changes
    /// (for example after an output/input device switch).
    public func convert(_ buffer: AVAudioPCMBuffer) throws -> [Float] {
        let format = buffer.format
        if inputFormat == nil || !format.isEqual(inputFormat!) || converter == nil {
            guard let newConverter = AVAudioConverter(from: format, to: Self.canonicalFormat) else {
                throw AudioCaptureError.unsupportedFormat(String(describing: format))
            }
            // Mix all input channels into mono instead of dropping all but the first one.
            newConverter.downmix = format.channelCount > 1
            converter = newConverter
            inputFormat = format
        }
        guard let converter else { return [] }
        if format.sampleRate == Self.canonicalFormat.sampleRate,
           format.channelCount == 1,
           format.commonFormat == .pcmFormatFloat32,
           let data = buffer.floatChannelData {
            return Array(UnsafeBufferPointer(start: data[0], count: Int(buffer.frameLength)))
        }
        let ratio = Self.canonicalFormat.sampleRate / format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 32
        guard let out = AVAudioPCMBuffer(pcmFormat: Self.canonicalFormat, frameCapacity: capacity) else { return [] }
        var consumed = false
        var error: NSError?
        let status = converter.convert(to: out, error: &error) { _, inputStatus in
            if consumed {
                inputStatus.pointee = .noDataNow
                return nil
            }
            consumed = true
            inputStatus.pointee = .haveData
            return buffer
        }
        if status == .error {
            throw AudioCaptureError.conversionFailed(error?.localizedDescription ?? "unknown")
        }
        guard let data = out.floatChannelData else { return [] }
        return Array(UnsafeBufferPointer(start: data[0], count: Int(out.frameLength)))
    }

    public func reset() {
        converter?.reset()
    }
}

public enum AudioCaptureError: Error, CustomStringConvertible, Sendable {
    case permissionDenied(String)
    case unsupportedFormat(String)
    case conversionFailed(String)
    case noDisplay
    case engineFailed(String)

    public var description: String {
        switch self {
        case .permissionDenied(let what): return "Permission denied: \(what)"
        case .unsupportedFormat(let f): return "Unsupported audio format: \(f)"
        case .conversionFailed(let m): return "Audio conversion failed: \(m)"
        case .noDisplay: return "No display available for ScreenCaptureKit content filter"
        case .engineFailed(let m): return "Audio engine failed: \(m)"
        }
    }
}

/// Simple RMS level in dBFS for level meters.
public func rmsLevelDB(_ samples: [Float]) -> Float {
    guard !samples.isEmpty else { return -160 }
    var sum: Float = 0
    for s in samples { sum += s * s }
    let rms = (sum / Float(samples.count)).squareRoot()
    return rms > 0 ? max(-160, 20 * log10(rms)) : -160
}
