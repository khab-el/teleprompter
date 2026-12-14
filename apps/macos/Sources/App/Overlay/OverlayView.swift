import SwiftUI
import TeleprompterCore

struct OverlayView: View {
    @ObservedObject var model: AppModel
    let onHide: () -> Void
    let onOpenSettings: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                Circle().fill(statusColor).frame(width: 8, height: 8)
                Text(model.state.rawValue).font(.caption.monospaced().bold()).lineLimit(1)
                Spacer()
                StatusIndicators(health: model.health)
                headerButton(model.compact ? "rectangle.expand.vertical" : "rectangle.compress.vertical",
                             help: model.compact ? "Full mode" : "Compact mode") { model.toggleCompact() }
                headerButton("gearshape", help: "Settings") { onOpenSettings() }
                headerButton("eye.slash", help: "Hide overlay (\(key(.toggleOverlay)) shows it again)") { onHide() }
            }
            if let setup = model.setupStatus {
                Text(setup).font(.caption2.monospaced()).foregroundStyle(.secondary).lineLimit(1)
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
        }
        .font(.system(size: 13))
        .padding(14)
        .frame(minWidth: 320, minHeight: 100, alignment: .topLeading)
    }

    private func key(_ action: HotkeyAction) -> String { model.shortcuts[action].label }

    private func headerButton(_ symbol: String, help: String, action: @escaping () -> Void) -> some View {
        Button(action: action) { Image(systemName: symbol) }
            .buttonStyle(.borderless)
            .font(.caption)
            .foregroundStyle(.secondary)
            .help(help)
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
                    Text("NEW \(key(.nextSuggestion))").font(.caption2.bold()).foregroundStyle(.blue)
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
                Text(model.state == .idle ? "Start a session from the TP menu." : "Questions to you get a suggested reply here. \(key(.regenerate)) asks for one now.")
                    .font(.caption).foregroundStyle(.tertiary)
            }
            HStack(spacing: 8) {
                Button("Regenerate \(key(.regenerate))") { model.regenerate() }
                Button("Next \(key(.nextSuggestion))") { model.showNextSuggestion() }.disabled(deck.pendingCount == 0)
                Button("\(model.state == .paused ? "Resume" : "Pause") \(key(.togglePause))") { model.togglePause() }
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
        case "timeout": return "The model took too long. Try \(key(.regenerate)) again."
        default: return "Couldn't generate a suggestion. Try \(key(.regenerate)) again."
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

/// Compact per-component health dots: runtime, speech recognition, language model, system audio.
private struct StatusIndicators: View {
    let health: RuntimeHealth

    var body: some View {
        HStack(spacing: 6) {
            dot("RT", link)
            dot("ASR", component(health.asr, "speech recognition"))
            dot("LLM", component(health.llm, "reply suggestions"))
            dot("AUD", capture(health.systemAudio, "system audio"))
            if health.microphone != .off {
                dot("MIC", capture(health.microphone, "microphone"))
            }
        }
    }

    private func dot(_ label: String, _ status: (color: Color, help: String)) -> some View {
        HStack(spacing: 2) {
            Circle().fill(status.color).frame(width: 6, height: 6)
            Text(label).font(.system(size: 9, weight: .semibold).monospaced()).foregroundStyle(.secondary)
        }
        .help(status.help)
    }

    private var link: (color: Color, help: String) {
        switch health.link {
        case .stopped: return (.gray, "Runtime stopped")
        case .starting: return (.yellow, "Runtime starting")
        case .connected: return (.green, "Runtime connected")
        case .restarting(let attempt): return (.orange, "Runtime restarting (attempt \(attempt))")
        case .failed: return (.red, "Runtime failed")
        }
    }

    private func component(_ state: RuntimeHealth.Component, _ name: String) -> (color: Color, help: String) {
        switch state {
        case .idle: return (.gray, "Model for \(name) not loaded yet (loads when a session starts)")
        case .loading: return (.yellow, "Loading model for \(name)…")
        case .ready: return (.green, "Model for \(name) ready")
        case .unavailable(let reason): return (.red, "Model for \(name) unavailable: \(reason)")
        }
    }

    private func capture(_ state: RuntimeHealth.Capture, _ name: String) -> (color: Color, help: String) {
        switch state {
        case .off: return (.gray, "Capturing \(name): off")
        case .listening: return (.green, "Capturing \(name)")
        case .paused: return (.yellow, "Capturing \(name): paused")
        case .reconnecting: return (.orange, "Capturing \(name): reconnecting…")
        case .unavailable(let reason): return (.red, "Capturing \(name) failed: \(reason)")
        }
    }
}
