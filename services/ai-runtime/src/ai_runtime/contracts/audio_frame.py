"""Binary WebSocket frame carrying one AudioChunk (client -> runtime).

Layout (little-endian), header is 44 bytes:

    offset size field
    0      4    magic          b"TPA1"
    4      1    header_version 1
    5      1    source         0 = local (microphone), 1 = remote (system audio)
    6      2    channels       u16, must be 1
    8      4    sample_rate    u32, must be 16000
    12     8    sequence_id    u64, monotonically increasing per (session, source)
    20     8    timestamp_ns   u64, host monotonic clock (mach_absolute_time in ns)
    28     16   session_id     UUID bytes (RFC 4122 order)
    44     ...  samples        float32 PCM, interleaved
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from ai_runtime.contracts.events import ErrorCode, ProtocolError

MAGIC = b"TPA1"
HEADER_VERSION = 1
HEADER = struct.Struct("<4sBBHIQQ16s")
HEADER_SIZE = HEADER.size
CANONICAL_SAMPLE_RATE = 16_000
CANONICAL_CHANNELS = 1
BYTES_PER_SAMPLE = 4
# 1 s of canonical audio per frame is far above the 100–250 ms target chunk size.
MAX_SAMPLES_PER_FRAME = CANONICAL_SAMPLE_RATE
MAX_FRAME_BYTES = HEADER_SIZE + MAX_SAMPLES_PER_FRAME * BYTES_PER_SAMPLE

Source = Literal["local", "remote"]
_SOURCE_TO_CODE: dict[str, int] = {"local": 0, "remote": 1}
_CODE_TO_SOURCE: dict[int, Source] = {0: "local", 1: "remote"}

assert HEADER_SIZE == 44


@dataclass(frozen=True, slots=True)
class AudioChunk:
    session_id: str
    source: Source
    sequence_id: int
    timestamp_ns: int
    sample_rate: int
    channels: int
    samples: bytes
    duration_ms: int

    @property
    def sample_count(self) -> int:
        return len(self.samples) // BYTES_PER_SAMPLE


def encode_audio_frame(
    *,
    session_id: UUID,
    source: Source,
    sequence_id: int,
    timestamp_ns: int,
    samples: bytes,
    sample_rate: int = CANONICAL_SAMPLE_RATE,
    channels: int = CANONICAL_CHANNELS,
) -> bytes:
    header = HEADER.pack(
        MAGIC,
        HEADER_VERSION,
        _SOURCE_TO_CODE[source],
        channels,
        sample_rate,
        sequence_id,
        timestamp_ns,
        session_id.bytes,
    )
    return header + samples


def decode_audio_frame(frame: bytes) -> AudioChunk:
    if len(frame) > MAX_FRAME_BYTES:
        raise ProtocolError(ErrorCode.MESSAGE_TOO_LARGE, "Audio frame exceeds size limit")
    if len(frame) < HEADER_SIZE:
        raise ProtocolError(ErrorCode.INVALID_AUDIO_FRAME, "Audio frame shorter than header")
    magic, version, source_code, channels, sample_rate, seq, ts, session = HEADER.unpack_from(frame)
    if magic != MAGIC:
        raise ProtocolError(ErrorCode.INVALID_AUDIO_FRAME, "Bad audio frame magic")
    if version != HEADER_VERSION:
        raise ProtocolError(ErrorCode.INVALID_AUDIO_FRAME, f"Unsupported audio header version {version}")
    source = _CODE_TO_SOURCE.get(source_code)
    if source is None:
        raise ProtocolError(ErrorCode.INVALID_AUDIO_FRAME, f"Unknown audio source {source_code}")
    if sample_rate != CANONICAL_SAMPLE_RATE or channels != CANONICAL_CHANNELS:
        raise ProtocolError(
            ErrorCode.INVALID_AUDIO_FRAME,
            f"Non-canonical audio format {sample_rate} Hz x {channels} ch",
        )
    samples = frame[HEADER_SIZE:]
    if len(samples) == 0 or len(samples) % (BYTES_PER_SAMPLE * channels):
        raise ProtocolError(ErrorCode.INVALID_AUDIO_FRAME, "Audio payload is empty or misaligned")
    frames = len(samples) // (BYTES_PER_SAMPLE * channels)
    return AudioChunk(
        session_id=str(UUID(bytes=session)),
        source=source,
        sequence_id=seq,
        timestamp_ns=ts,
        sample_rate=sample_rate,
        channels=channels,
        samples=samples,
        duration_ms=frames * 1000 // sample_rate,
    )
