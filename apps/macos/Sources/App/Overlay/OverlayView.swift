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
            Divider()
            suggestion
                .fixedSize(horizontal: false, vertical: true)
            Text(model.captureStatus).font(.caption2).foregroundStyle(.secondary)
        }
        .font(.system(size: 13))
        .padding(14)
        .frame(minWidth: 280, minHeight: 160, alignment: .topLeading)
        .opacity(model.opacity)
    }

    @ViewBuilder
    private var suggestion: some View {
        let deck = model.suggestions
        let stream = deck.visibleStream(now: model.now)
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Text("SUGGESTED RESPONSE").font(.caption2.bold()).foregroundStyle(.secondary)
                if deck.generating != nil {
                    ProgressView().controlSize(.mini)
                    Text("thinking…").font(.caption2).foregroundStyle(.secondary)
                }
                Spacer()
                if deck.pendingCount > 0, deck.displayed != nil {
                    Text("NEW ⌥↓").font(.caption2.bold()).foregroundStyle(.blue)
                }
                if let position = deck.position {
                    Text("\(position.current)/\(position.total)").font(.caption2.monospaced()).foregroundStyle(.secondary)
                }
            }
            if let stream {
                Text(stream).font(.system(size: 15, weight: .semibold))
            } else if let s = deck.displayed {
                card(s)
            } else if let failure = deck.lastManualFailure {
                Text(failureText(failure)).foregroundStyle(.secondary)
            } else {
                Text(model.state == .idle ? "Start a session from the TP menu." : "Questions to you get a suggested reply here. ⌥↩ asks for one now.")
                    .font(.caption).foregroundStyle(.tertiary)
            }
            HStack(spacing: 8) {
                Button("Regenerate ⌥↩") { model.regenerate() }
                Button("Next ⌥↓") { model.showNextSuggestion() }.disabled(deck.pendingCount == 0)
                Button(model.state == .paused ? "Resume ⌥P" : "Pause ⌥P") { model.togglePause() }
            }
            .buttonStyle(.borderless)
            .font(.caption2)
        }
    }

    @ViewBuilder
    private func card(_ s: SuggestionSnapshot) -> some View {
        if !model.compact, !s.question.isEmpty {
            labeled("THEY ASKED", s.question).foregroundStyle(.secondary)
        }
        if !s.russianExplanation.isEmpty {
            labeled("СМЫСЛ", s.russianExplanation)
        }
        if s.guessesAboutUser {
            Text("⚠ Details about you are guessed — say only what is true for you.")
                .font(.caption).foregroundStyle(.orange)
        }
        Text(s.primaryResponse)
            .font(.system(size: 15, weight: .semibold))
            .padding(.leading, 8)
            .overlay(alignment: .leading) { Rectangle().fill(.blue).frame(width: 3) }
        if !model.compact {
            if !s.alternativeResponse.isEmpty { labeled("ALTERNATIVE", s.alternativeResponse) }
            if let buyTime = s.buyTimePhrase { labeled("BUY TIME", buyTime).foregroundStyle(.secondary) }
        }
    }

    private func labeled(_ title: String, _ text: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption2.bold()).foregroundStyle(.secondary)
            Text(text)
        }
    }

    private func failureText(_ reason: String) -> String {
        switch reason {
        case "not_needed": return "No reply seems needed here."
        case "no_utterance": return "Nothing to reply to yet."
        case "timeout": return "The model took too long. Try ⌥↩ again."
        default: return "Couldn't generate a suggestion. Try ⌥↩ again."
        }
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
