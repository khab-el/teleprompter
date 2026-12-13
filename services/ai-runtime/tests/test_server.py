import asyncio
import json
import uuid

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from ai_runtime.api.server import TOKEN_HEADER, RuntimeServer
from ai_runtime.asr.base import TranscriptEvent
from ai_runtime.config import RuntimeConfig
from ai_runtime.contracts.audio_frame import encode_audio_frame
from ai_runtime.runtime import Runtime

TOKEN = "t" * 40
SAMPLES = b"\x00\x00\x00\x00" * 1600


class EchoRecognizer:
    """Emits one final transcript per 3 chunks so the pipeline can be observed."""

    def __init__(self, session_id: str, source: str) -> None:
        self.session_id = session_id
        self.source = source
        self.seen = 0

    async def start(self) -> None:
        pass

    async def process_audio(self, chunk):
        self.seen += 1
        if self.seen % 3:
            return []
        return [TranscriptEvent(self.session_id, self.source, f"utterance {self.seen // 3}", 0, 1, True, None, "en")]

    async def flush(self):
        return []

    async def close(self) -> None:
        pass


@pytest.fixture
async def server():
    config = RuntimeConfig(audio_status_interval_s=0.05, health_interval_s=60)
    runtime = Runtime(config, recognizer_factory=lambda sid, src: EchoRecognizer(sid, src))
    srv = RuntimeServer(runtime, TOKEN)
    await srv.start()
    yield srv
    await srv.close()


def msg(event: str, session_id=None, **payload) -> str:
    data = {"protocol_version": 1, "event": event, "timestamp_ns": 1, "payload": payload}
    if session_id:
        data["session_id"] = str(session_id)
    return json.dumps(data)


async def recv_until(ws, event: str, wait_s: float = 2.0) -> dict:
    async def _loop():
        while True:
            data = json.loads(await ws.recv())
            if data["event"] == event:
                return data

    return await asyncio.wait_for(_loop(), wait_s)


def url(srv: RuntimeServer) -> str:
    return f"ws://127.0.0.1:{srv.port}"


async def test_rejects_missing_or_wrong_token(server):
    for headers in ({}, {TOKEN_HEADER: "wrong"}):
        with pytest.raises(InvalidStatus) as exc:
            async with connect(url(server), additional_headers=headers):
                pass
        assert exc.value.response.status_code == 401


def test_refuses_non_loopback_bind():
    with pytest.raises(ValueError):
        RuntimeServer(Runtime(), TOKEN, host="0.0.0.0")


async def test_audio_pipeline_end_to_end(server):
    sid = uuid.uuid4()
    async with connect(url(server), additional_headers={TOKEN_HEADER: TOKEN}) as ws:
        ready = await recv_until(ws, "runtime.ready")
        assert ready["payload"]["protocol_version"] == 1

        await ws.send(msg("session.start", sid))
        await recv_until(ws, "session.started")
        await ws.send(msg("audio.start", sid, source="remote"))
        for seq in (0, 1, 2, 5):  # 3 and 4 are lost
            await ws.send(
                encode_audio_frame(session_id=sid, source="remote", sequence_id=seq, timestamp_ns=seq, samples=SAMPLES)
            )

        final = await recv_until(ws, "transcript.final")
        assert final["payload"] == final["payload"] | {"source": "remote", "text": "utterance 1", "is_final": True}

        await ws.send(msg("session.stop", sid))
        stopped = await recv_until(ws, "session.stopped")
        remote = stopped["payload"]["stats"]["remote"]
        assert remote["received"] == 4
        assert remote["processed"] == 4
        assert remote["gaps"] == 1
        assert remote["missing_chunks"] == 2


async def test_errors_are_reported_without_closing_connection(server):
    sid = uuid.uuid4()
    async with connect(url(server), additional_headers={TOKEN_HEADER: TOKEN}) as ws:
        await recv_until(ws, "runtime.ready")
        await ws.send("not json")
        assert (await recv_until(ws, "runtime.error"))["error"]["code"] == "INVALID_MESSAGE"
        await ws.send(
            encode_audio_frame(session_id=sid, source="remote", sequence_id=0, timestamp_ns=0, samples=SAMPLES)
        )
        assert (await recv_until(ws, "runtime.error"))["error"]["code"] == "NO_ACTIVE_SESSION"
        await ws.send(msg("session.start", sid))
        await recv_until(ws, "session.started")
        other = uuid.uuid4()
        await ws.send(
            encode_audio_frame(session_id=other, source="remote", sequence_id=0, timestamp_ns=0, samples=SAMPLES)
        )
        assert (await recv_until(ws, "runtime.error"))["error"]["code"] == "SESSION_MISMATCH"
        await ws.send(msg("runtime.ping", client_timestamp_ns=77))
        assert (await recv_until(ws, "runtime.health"))["payload"]["ping_timestamp_ns"] == 77


async def test_paused_source_audio_is_discarded(server):
    sid = uuid.uuid4()
    async with connect(url(server), additional_headers={TOKEN_HEADER: TOKEN}) as ws:
        await recv_until(ws, "runtime.ready")
        await ws.send(msg("session.start", sid))
        await recv_until(ws, "session.started")
        # audio.start was never sent for "local": chunks are counted and dropped.
        await ws.send(
            encode_audio_frame(session_id=sid, source="local", sequence_id=0, timestamp_ns=0, samples=SAMPLES)
        )
        await ws.send(msg("session.stop", sid))
        local = (await recv_until(ws, "session.stopped"))["payload"]["stats"]["local"]
        assert local["received"] == 1 and local["dropped"] == 1 and local["processed"] == 0


async def test_reconnect_keeps_session(server):
    sid = uuid.uuid4()
    first = await connect(url(server), additional_headers={TOKEN_HEADER: TOKEN})
    await recv_until(first, "runtime.ready")
    await first.send(msg("session.start", sid))
    await recv_until(first, "session.started")

    async with connect(url(server), additional_headers={TOKEN_HEADER: TOKEN}) as second:
        ready = await recv_until(second, "runtime.ready")
        assert ready["payload"]["active_session"] == str(sid)
        await asyncio.wait_for(first.wait_closed(), 2)
        assert first.close_code == 4000
