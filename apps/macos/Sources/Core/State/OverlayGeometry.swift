import CoreGraphics

/// Keeps the overlay reachable on the current display layout (SPEC §3.2: multiple displays,
/// remembered position). Frames use AppKit screen coordinates (origin bottom-left).
public enum OverlayGeometry {
    /// Moves (and if needed shrinks) `frame` fully onto the display it overlaps most.
    /// A frame left on a disconnected display goes to the top-right corner of `fallback`.
    public static func fit(_ frame: CGRect, screens: [CGRect], fallback: CGRect, margin: CGFloat = 24) -> CGRect {
        func overlap(_ screen: CGRect) -> CGFloat {
            let shared = screen.intersection(frame)
            return shared.isNull ? 0 : shared.width * shared.height
        }
        let best = screens.filter { overlap($0) > 0 }.max { overlap($0) < overlap($1) }
        guard let screen = best else {
            let size = CGSize(width: min(frame.width, fallback.width), height: min(frame.height, fallback.height))
            return CGRect(
                x: fallback.maxX - size.width - min(margin, fallback.width - size.width),
                y: fallback.maxY - size.height - min(margin, fallback.height - size.height),
                width: size.width,
                height: size.height
            )
        }
        let width = min(frame.width, screen.width)
        let height = min(frame.height, screen.height)
        return CGRect(
            x: min(max(frame.minX, screen.minX), screen.maxX - width),
            y: min(max(frame.minY, screen.minY), screen.maxY - height),
            width: width,
            height: height
        )
    }

    /// Frame for switching between compact and full mode when the target mode has no saved frame:
    /// keeps the top-left corner in place (the title area stays under the cursor) and changes the height.
    public static func resized(_ frame: CGRect, height: CGFloat) -> CGRect {
        CGRect(x: frame.minX, y: frame.maxY - height, width: frame.width, height: height)
    }
}
