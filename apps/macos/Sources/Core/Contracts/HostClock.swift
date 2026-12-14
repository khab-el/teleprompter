import CoreMedia
import Darwin

/// Single monotonic time reference shared with the Python runtime.
///
/// CLOCK_UPTIME_RAW == mach_absolute_time() converted to nanoseconds, which is
/// also what CPython's time.monotonic_ns() and CoreMedia's host clock use on macOS.
public enum HostClock {
    private static let timebase: mach_timebase_info_data_t = {
        var info = mach_timebase_info_data_t()
        mach_timebase_info(&info)
        return info
    }()

    public static func nowNs() -> UInt64 {
        clock_gettime_nsec_np(CLOCK_UPTIME_RAW)
    }

    /// Converts mach host ticks (e.g. AVAudioTime.hostTime) to nanoseconds.
    public static func nanoseconds(fromHostTicks ticks: UInt64) -> UInt64 {
        let info = timebase
        return ticks / UInt64(info.denom) * UInt64(info.numer)
            + (ticks % UInt64(info.denom)) * UInt64(info.numer) / UInt64(info.denom)
    }

    /// Converts a CoreMedia host-clock timestamp (e.g. a ScreenCaptureKit PTS) to nanoseconds.
    public static func nanoseconds(fromHostTime time: CMTime) -> UInt64? {
        guard time.isValid, time.isNumeric else { return nil }
        let ns = CMTimeConvertScale(time, timescale: 1_000_000_000, method: .default).value
        return ns >= 0 ? UInt64(ns) : nil
    }
}
