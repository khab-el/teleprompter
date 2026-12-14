import SwiftUI
import TeleprompterCore

struct OverlayView: View {
    @ObservedObject var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Circle().fill(statusColor).frame(width: 8, height: 8)
                Text(model.state.rawValue).font(.caption.monospaced().bold())
                Spacer()
                Text(model.runtimeStatus).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            }
            if let banner = model.banner {
                Text(banner).font(.caption).foregroundStyle(.orange).lineLimit(3)
            }
            section("THEY SAID") {
                if let partial = model.partialRemote {
                    Text(partial).foregroundStyle(.secondary).italic()
                }
                ForEach(model.conversation.turns(for: "remote").suffix(compact ? 1 : 3)) { turn in
                    Text("“\(turn.text)”")
                }
            }
            if model.state == .draftMode || !model.conversation.turns(for: "local").isEmpty {
                section("DRAFT (RU)") {
                    if let partial = model.partialLocal { Text(partial).foregroundStyle(.secondary).italic() }
                    ForEach(model.conversation.turns(for: "local").suffix(2)) { Text($0.text) }
                }
            }
            section("SUGGESTED RESPONSE") {
                Text("Suggestions arrive in Phase 4.").foregroundStyle(.tertiary)
            }
            Spacer(minLength: 0)
            Text(model.captureStatus).font(.caption2).foregroundStyle(.secondary)
        }
        .font(.system(size: 13))
        .padding(14)
        .frame(minWidth: 280, minHeight: 160, alignment: .topLeading)
        .opacity(model.opacity)
    }

    private var compact: Bool { model.compact }

    private var statusColor: Color {
        switch model.state {
        case .listening, .transcribing: return .green
        case .thinking, .initializing: return .yellow
        case .suggestionReady: return .blue
        case .paused, .idle: return .gray
        case .draftMode: return .purple
        case .error: return .red
        }
    }

    @ViewBuilder
    private func section<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption2.bold()).foregroundStyle(.secondary)
            content()
        }
    }
}
