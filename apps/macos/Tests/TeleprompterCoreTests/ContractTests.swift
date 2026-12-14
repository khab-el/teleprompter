import Foundation
import Testing
@testable import TeleprompterCore

private let contractsDir = URL(fileURLWithPath: #filePath)
    .deletingLastPathComponent()  // TeleprompterCoreTests
    .deletingLastPathComponent()  // Tests
    .deletingLastPathComponent()  // macos
    .deletingLastPathComponent()  // apps
    .deletingLastPathComponent()  // repo root
    .appendingPathComponent("packages/contracts")

private func loadJSON(_ path: String) throws -> Any {
    try JSONSerialization.jsonObject(with: Data(contentsOf: contractsDir.appendingPathComponent(path)))
}

@Suite struct ContractTests {
    @Test func registryMatchesSwiftEnums() throws {
        let registry = try #require(try loadJSON("events/registry.json") as? [String: Any])
        #expect(registry["protocol_version"] as? Int == ProtocolInfo.version)
        #expect(registry["client_events"] as? [String] == ClientEvent.allCases.map(\.rawValue))
        #expect(registry["runtime_events"] as? [String] == RuntimeEventName.allCases.map(\.rawValue))
        #expect(registry["error_codes"] as? [String] == ErrorCode.allCases.map(\.rawValue))
    }

    @Test func runtimeMessageFixturesDecode() throws {
        let messages = try #require(try loadJSON("fixtures/runtime_messages.json") as? [[String: Any]])
        for message in messages {
            let text = String(decoding: try JSONSerialization.data(withJSONObject: message), as: UTF8.self)
            let envelope = try Envelope.decode(text)
            #expect(envelope.runtimeEvent != nil)
        }
        let errorText = String(decoding: try JSONSerialization.data(withJSONObject: messages[1]), as: UTF8.self)
        #expect(try Envelope.decode(errorText).error?.knownCode == .asrModelNotFound)
        let health = String(decoding: try JSONSerialization.data(withJSONObject: messages[3]), as: UTF8.self)
        #expect(try Envelope.decode(health).payload["ping_timestamp_ns"]?.uint64Value == 1000)
    }

    @Test func conversationUpdatedFixtureFeedsConversationLog() throws {
        let messages = try #require(try loadJSON("fixtures/runtime_messages.json") as? [[String: Any]])
        let fixture = try #require(messages.first { $0["event"] as? String == "conversation.updated" })
        let text = String(decoding: try JSONSerialization.data(withJSONObject: fixture), as: UTF8.self)
        var log = ConversationLog()
        do { let ok = log.apply(try Envelope.decode(text)); #expect(ok) }
        #expect(log.turns.first?.revision == 1)
    }

    @Test func rejectsUnknownProtocolVersion() {
        let text = #"{"protocol_version": 2, "event": "runtime.ready", "timestamp_ns": 1}"#
        #expect(throws: ProtocolDecodingError.unsupportedVersion(2)) { try Envelope.decode(text) }
    }

    @Test func clientEnvelopeEncodesSnakeCaseAndLowercaseUUID() throws {
        let sid = UUID(uuidString: "6F1C2B7E-3D4A-4F5B-9C8D-0E1F2A3B4C5D")!
        let text = try Envelope.client(.audioStart, sessionId: sid, payload: ["source": .string("remote")]).jsonString()
        let json = try #require(try JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any])
        #expect(json["protocol_version"] as? Int == 1)
        #expect(json["session_id"] as? String == "6f1c2b7e-3d4a-4f5b-9c8d-0e1f2a3b4c5d")
        #expect((json["payload"] as? [String: String])?["source"] == "remote")
        #expect(json["timestamp_ns"] is NSNumber)
    }

    @Test func audioFrameMatchesSharedFixture() throws {
        let meta = try #require(try loadJSON("fixtures/audio_frame_v1.json") as? [String: Any])
        let expected = try Data(contentsOf: contractsDir.appendingPathComponent("fixtures/audio_frame_v1.bin"))
        let chunk = AudioChunk(
            sessionId: UUID(uuidString: meta["session_id"] as! String)!,
            source: .remote,
            sequenceId: UInt64(meta["sequence_id"] as! Int),
            timestampNs: UInt64(meta["timestamp_ns"] as! Int),
            sampleRate: 16_000,
            channels: 1,
            samples: (meta["samples"] as! [Double]).map(Float.init)
        )
        #expect(AudioFrameCodec.encode(chunk) == expected)
        #expect(try AudioFrameCodec.decode(expected) == chunk)
    }
}
