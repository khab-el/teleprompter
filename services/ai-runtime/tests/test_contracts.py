import json
import struct
import uuid
from pathlib import Path

import pytest

from ai_runtime.contracts.audio_frame import (
    HEADER_SIZE,
    MAX_FRAME_BYTES,
    decode_audio_frame,
    encode_audio_frame,
)
from ai_runtime.contracts.events import (
    PROTOCOL_VERSION,
    ClientEvent,
    Envelope,
    ErrorCode,
    ProtocolError,
    RuntimeEvent,
    parse_inbound,
)

CONTRACTS = Path(__file__).resolve().parents[3] / "packages" / "contracts"
FRAME_FIXTURE = (CONTRACTS / "fixtures/audio_frame_v1.bin").read_bytes()


def load(name: str):
    return json.loads((CONTRACTS / name).read_text())


def test_registry_matches_python_enums():
    registry = load("events/registry.json")
    assert registry["protocol_version"] == PROTOCOL_VERSION
    assert registry["client_events"] == [e.value for e in ClientEvent]
    assert registry["runtime_events"] == [e.value for e in RuntimeEvent]
    assert registry["error_codes"] == [e.value for e in ErrorCode]


@pytest.mark.parametrize("message", load("fixtures/client_messages_valid.json"))
def test_valid_client_messages_parse(message):
    parsed = parse_inbound(json.dumps(message))
    assert parsed.event.value == message["event"]


@pytest.mark.parametrize("case", load("fixtures/client_messages_invalid.json"))
def test_invalid_client_messages_are_rejected(case):
    with pytest.raises(ProtocolError) as exc:
        parse_inbound(json.dumps(case["message"]))
    assert exc.value.info.code.value == case["expected_code"]


@pytest.mark.parametrize("message", load("fixtures/runtime_messages.json"))
def test_runtime_message_fixtures_match_envelope(message):
    envelope = Envelope.model_validate(message)
    assert RuntimeEvent(envelope.event)


def test_oversized_control_message_rejected():
    big = json.dumps(
        {"protocol_version": 1, "event": "draft.submit", "timestamp_ns": 1, "payload": {"text": "x" * 70000}}
    )
    with pytest.raises(ProtocolError) as exc:
        parse_inbound(big)
    assert exc.value.info.code is ErrorCode.MESSAGE_TOO_LARGE


def test_audio_frame_matches_shared_fixture():
    meta = load("fixtures/audio_frame_v1.json")
    frame = encode_audio_frame(
        session_id=uuid.UUID(meta["session_id"]),
        source=meta["source"],
        sequence_id=meta["sequence_id"],
        timestamp_ns=meta["timestamp_ns"],
        samples=struct.pack(f"<{len(meta['samples'])}f", *meta["samples"]),
    )
    assert frame == FRAME_FIXTURE
    chunk = decode_audio_frame(FRAME_FIXTURE)
    assert chunk.session_id == meta["session_id"]
    assert chunk.source == "remote"
    assert chunk.sequence_id == 42
    assert chunk.timestamp_ns == meta["timestamp_ns"]
    assert list(struct.unpack("<4f", chunk.samples)) == meta["samples"]


def _patched(offset: int, fmt: str, value: int) -> bytes:
    frame = bytearray(FRAME_FIXTURE)
    struct.pack_into(fmt, frame, offset, value)
    return bytes(frame)


@pytest.mark.parametrize(
    "frame",
    [
        b"",
        b"XXXX" + FRAME_FIXTURE[4:],
        _patched(4, "<B", 9),
        _patched(5, "<B", 7),
        _patched(6, "<H", 2),
        _patched(8, "<I", 48000),
        FRAME_FIXTURE[:HEADER_SIZE],
        FRAME_FIXTURE + b"\x00",
        bytes(MAX_FRAME_BYTES + 1),
    ],
    ids=["empty", "magic", "version", "source", "channels", "rate", "no-samples", "misaligned", "too-large"],
)
def test_invalid_audio_frames_rejected(frame):
    with pytest.raises(ProtocolError):
        decode_audio_frame(frame)
