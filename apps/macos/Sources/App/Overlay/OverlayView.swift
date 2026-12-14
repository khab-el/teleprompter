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
            section("CONVERSATION") {
                transcript
            }
            if model.state == .draftMode {
                Text("DRAFT (RU)").font(.caption2.bold()).foregroundStyle(.secondary)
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

    private var transcript: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 6) {
                if model.conversation.turns.isEmpty && model.partialRemote == nil && model.partialLocal == nil {
                    Text("No transcript yet.").foregroundStyle(.secondary)
                }
                ForEach(model.conversation.turns) { turn in
                    transcriptLine(turn.text, speaker: turn.speaker)
                }
                if let partial = model.partialRemote {
                    transcriptLine(partial, speaker: "remote").foregroundStyle(.secondary).italic()
                }
                if let partial = model.partialLocal {
                    transcriptLine(partial, speaker: "local").foregroundStyle(.secondary).italic()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .defaultScrollAnchor(.bottom)
        .frame(minHeight: 40, maxHeight: model.compact ? 72 : .infinity)
    }

    private func transcriptLine(_ text: String, speaker: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(speaker == "local" ? "DRAFT (RU)" : "THEY SAID")
                .font(.caption2.bold())
                .foregroundStyle(.secondary)
                .fixedSize()
            Text(text)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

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
