import stat

from ai_runtime.conversation.models import ConversationTurn
from ai_runtime.persistence.store import HistoryStore


def turn(i: int, text: str) -> ConversationTurn:
    return ConversationTurn(id=f"t{i}", speaker="remote", text=text, timestamp_ns=i, language="en")


async def test_history_roundtrip_and_deletion(tmp_path):
    db = tmp_path / "history.sqlite"
    store = HistoryStore(db)
    assert not store.exists()
    await store.start_session("s1")
    await store.save_utterance("s1", turn(1, "Could you"))
    await store.save_utterance("s1", turn(1, "Could you tell me more?"))  # merged turn update
    await store.save_utterance("s1", turn(2, "Sure."))
    await store.end_session("s1", "- asked about experience")
    await store.start_session("s2")

    assert stat.S_IMODE(db.stat().st_mode) == 0o600
    sessions = {s.id: s for s in await store.list_sessions()}
    assert sessions["s1"].utterance_count == 2
    assert sessions["s1"].summary == "- asked about experience"
    assert sessions["s1"].ended_at is not None
    assert [t.text for t in await store.utterances("s1")] == ["Could you tell me more?", "Sure."]

    assert await store.delete_session("s1")
    assert await store.utterances("s1") == []  # cascaded
    assert not await store.delete_session("s1")
    assert await store.delete_all() == 1
    assert await store.list_sessions() == []
    await store.close()
    assert b"Could you tell me more" not in db.read_bytes()
