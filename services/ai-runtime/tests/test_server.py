import asyncio
import json
import uuid

import pytest
from test_suggestions import RESPONSE
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from ai_runtime.api.server import TOKEN_HEADER, RuntimeServer
from ai_runtime.asr.base import TranscriptEvent
from ai_runtime.config import RuntimeConfig
from ai_runtime.contracts.audio_frame import encode_audio_frame
from ai_runtime.llm.base import FakeLLMProvider
from ai_runtime.persistence.store import HistoryStore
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


class ScriptedRecognizer:
    """Emits the next scripted final segment for every audio chunk."""

    def __init__(self, session_id: str, source: str, script: list[tuple[str, int, int]]) -> None:
        self.session_id = session_id
        self.source = source
        self.script = list(script)

    async def start(self) -> None:
        pass

    async def process_audio(self, chunk):
        if not self.script:
            return []
        text, start_ms, end_ms = self.script.pop(0)
        return [TranscriptEvent(self.session_id, self.source, text, start_ms * 10**6, end_ms * 10**6, True, None, "en")]

    async def flush(self):
        return []

    async def close(self) -> None:
        pass


def make_config() -> RuntimeConfig:
    # llm_model=None: tests never load the real MLX model; suggestion tests inject FakeLLMProvider.
    return RuntimeConfig(audio_status_interval_s=0.05, health_interval_s=60, summarizer="truncate", llm_model=None)


@pytest.fixture
async def server(tmp_path):
    runtime = Runtime(
        make_config(),
        recognizer_factory=lambda sid, src: EchoRecognizer(sid, src),
        history_store=HistoryStore(tmp_path / "history.sqlite"),
    )
    srv = RuntimeServer(runtime, TOKEN)
    await srv.start()
    yield srv
    await srv.close()


@pytest.fixture
async def scripted(tmp_path):
    script = [
        ("Could you tell me more about", 0, 1500),
        ("your experience with Kafka?", 1800, 3000),
        ("your experience with Kafka?", 2900, 3100),  # overlapping duplicate
        ("Sure.", 5000, 5500),
    ]
    runtime = Runtime(
        make_config(),
        recognizer_factory=lambda sid, src: ScriptedRecognizer(sid, src, script),
        history_store=HistoryStore(tmp_path / "history.sqlite"),
    )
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
        RuntimeServer(Runtime(make_config()), TOKEN, host="0.0.0.0")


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


async def collect(ws, until: str, wait_s: float = 2.0) -> list[dict]:
    out = []

    async def _loop():
        while True:
            data = json.loads(await ws.recv())
            out.append(data)
            if data["event"] == until:
                return

    await asyncio.wait_for(_loop(), wait_s)
    return out


async def stream_chunks(ws, sid, n: int, source: str = "remote") -> None:
    for seq in range(n):
        await ws.send(
            encode_audio_frame(session_id=sid, source=source, sequence_id=seq, timestamp_ns=seq, samples=SAMPLES)
        )


async def test_conversation_turns_are_merged_and_deduplicated(scripted):
    sid = uuid.uuid4()
    async with connect(url(scripted), additional_headers={TOKEN_HEADER: TOKEN}) as ws:
        await recv_until(ws, "runtime.ready")
        await ws.send(msg("session.start", sid))
        await ws.send(msg("audio.start", sid, source="remote"))
        await stream_chunks(ws, sid, 4)
        await ws.send(msg("session.stop", sid))
        events = await collect(ws, "session.stopped")

    finals = [e["payload"]["text"] for e in events if e["event"] == "transcript.final"]
    assert finals == ["Could you tell me more about", "your experience with Kafka?", "Sure."]
    updates = [e["payload"] for e in events if e["event"] == "conversation.updated"]
    assert [u["kind"] for u in updates] == ["created", "updated", "created"]
    assert updates[1]["turn"]["text"] == "Could you tell me more about your experience with Kafka?"
    assert updates[1]["turn"]["id"] == updates[0]["turn"]["id"]
    assert updates[2]["context"]["turns"] == 2
    final_turn_ids = [e["payload"]["turn_id"] for e in events if e["event"] == "transcript.final"]
    assert final_turn_ids[0] == final_turn_ids[1] != final_turn_ids[2]


async def test_history_is_not_written_unless_enabled(scripted, tmp_path):
    db = tmp_path / "history.sqlite"
    sid = uuid.uuid4()
    async with connect(url(scripted), additional_headers={TOKEN_HEADER: TOKEN}) as ws:
        await recv_until(ws, "runtime.ready")
        await ws.send(msg("session.start", sid))
        await ws.send(msg("audio.start", sid, source="remote"))
        await stream_chunks(ws, sid, 4)
        await ws.send(msg("session.stop", sid))
        await recv_until(ws, "session.stopped")
        await ws.send(msg("history.list"))
        assert (await recv_until(ws, "history.listed"))["payload"]["sessions"] == []
    assert not db.exists()


async def test_history_persistence_list_and_delete(scripted):
    sid = uuid.uuid4()
    async with connect(url(scripted), additional_headers={TOKEN_HEADER: TOKEN}) as ws:
        await recv_until(ws, "runtime.ready")
        await ws.send(msg("session.start", sid, persist_history=True, persist_transcripts=True))
        started = await recv_until(ws, "session.started")
        assert started["payload"] == {"persist_history": True, "persist_transcripts": True}
        await ws.send(msg("audio.start", sid, source="remote"))
        await stream_chunks(ws, sid, 4)
        await ws.send(msg("session.stop", sid))
        await recv_until(ws, "session.stopped")

        store = scripted.runtime.history
        texts = [t.text for t in await store.utterances(str(sid))]
        assert texts == ["Could you tell me more about your experience with Kafka?", "Sure."]

        await ws.send(msg("history.list"))
        sessions = (await recv_until(ws, "history.listed"))["payload"]["sessions"]
        assert [(s["id"], s["utterance_count"]) for s in sessions] == [(str(sid), 2)]

        await ws.send(
            json.dumps(
                {
                    "protocol_version": 1,
                    "event": "history.delete",
                    "timestamp_ns": 1,
                    "payload": {"session_id": str(sid)},
                }
            )
        )
        assert (await recv_until(ws, "history.deleted"))["payload"] == {"session_id": str(sid), "deleted": 1}
        await ws.send(msg("history.clear"))
        assert (await recv_until(ws, "history.deleted"))["payload"]["deleted"] == 0


async def test_history_without_transcripts_keeps_only_session_metadata(scripted):
    sid = uuid.uuid4()
    async with connect(url(scripted), additional_headers={TOKEN_HEADER: TOKEN}) as ws:
        await recv_until(ws, "runtime.ready")
        await ws.send(msg("session.start", sid, persist_history=True))
        await ws.send(msg("audio.start", sid, source="remote"))
        await stream_chunks(ws, sid, 4)
        await ws.send(msg("session.stop", sid))
        await recv_until(ws, "session.stopped")
    sessions = await scripted.runtime.history.list_sessions()
    assert [(s.id, s.utterance_count, s.summary) for s in sessions] == [(str(sid), 0, None)]


async def test_conversation_clear_and_asr_preload(scripted):
    sid = uuid.uuid4()
    async with connect(url(scripted), additional_headers={TOKEN_HEADER: TOKEN}) as ws:
        await recv_until(ws, "runtime.ready")
        await ws.send(msg("session.start", sid))
        # The remote recognizer is ready before any audio arrives.
        ready = await recv_until(ws, "model.ready")
        assert ready["payload"] == {"kind": "asr", "source": "remote"}
        await ws.send(msg("conversation.clear", sid))
        cleared = await recv_until(ws, "conversation.updated")
        assert cleared["payload"] == {"kind": "cleared"}


async def test_question_produces_suggestion_regeneration_and_history(tmp_path):
    script = [
        ("Could you tell me more about", 0, 1500),
        ("your experience with Kafka?", 1800, 3000),
        ("Sure.", 5000, 5500),
    ]
    llm = FakeLLMProvider(RESPONSE)
    runtime = Runtime(
        make_config(),
        recognizer_factory=lambda sid, src: ScriptedRecognizer(sid, src, script),
        history_store=HistoryStore(tmp_path / "history.sqlite"),
        llm_provider=llm,
    )
    srv = RuntimeServer(runtime, TOKEN)
    await srv.start()
    sid = uuid.uuid4()
    try:
        async with connect(url(srv), additional_headers={TOKEN_HEADER: TOKEN}) as ws:
            await recv_until(ws, "runtime.ready")
            await ws.send(msg("session.start", sid, persist_history=True, persist_transcripts=True, user_name="Eldar"))
            await ws.send(msg("audio.start", sid, source="remote"))
            await stream_chunks(ws, sid, 3)
            ready = (await recv_until(ws, "suggestion.ready", 3.0))["payload"]
            assert ready["kind"] == "new" and not ready["manual"]
            question_turn = ready["trigger_turn_id"]

            await ws.send(msg("suggestion.regenerate", sid))
            again = (await recv_until(ws, "suggestion.ready"))["payload"]
            # "Sure." is the latest remote turn now; a manual request answers it even though it is short.
            assert again["manual"] and again["trigger_turn_id"] != question_turn
            await ws.send(msg("suggestion.dismiss", sid))
            await ws.send(msg("session.stop", sid))
            events = await collect(ws, "session.stopped")
            assert not [e for e in events if e["event"] == "runtime.error"]
    finally:
        await srv.close()

    assert len(llm.calls) == 2  # "Sure." alone never triggers an automatic suggestion
    assert "USER NAME: Eldar" in llm.calls[0][1]["content"]
    saved = await HistoryStore(tmp_path / "history.sqlite").suggestions(str(sid))
    assert [s["trigger_turn_id"] for s in saved] == [question_turn, again["trigger_turn_id"]]
