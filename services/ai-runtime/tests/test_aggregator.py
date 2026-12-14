from ai_runtime.asr.base import TranscriptEvent
from ai_runtime.conversation.aggregator import TranscriptAggregator

MS = 1_000_000


def seg(text: str, start_ms: int, end_ms: int, source: str = "remote", final: bool = True) -> TranscriptEvent:
    return TranscriptEvent("s", source, text, start_ms * MS, end_ms * MS, final, None, "en")


def make() -> TranscriptAggregator:
    counter = iter(range(1000))
    return TranscriptAggregator(id_factory=lambda: f"t{next(counter)}")


def test_merges_segment_split_on_short_pause():
    agg = make()
    first = agg.add(seg("Could you tell me more about", 0, 1500))
    second = agg.add(seg("your experience with Kafka?", 1900, 3500))
    assert first.kind == "created" and second.kind == "updated"
    assert second.turn.id == first.turn.id
    assert second.turn.text == "Could you tell me more about your experience with Kafka?"
    assert second.turn.revision == 1
    assert second.turn.end_timestamp_ns == 3500 * MS


def test_does_not_merge_after_sentence_end_long_gap_or_other_speaker():
    agg = make()
    agg.add(seg("We moved to Kafka.", 0, 1000))
    assert agg.add(seg("It was hard", 1200, 2000)).kind == "created"
    assert agg.add(seg("for everyone", 4000, 5000)).kind == "created"  # 2 s gap
    agg.add(seg("Да, понимаю", 5100, 5800, source="local"))
    assert agg.add(seg("and then", 5900, 6500)).kind == "created"


def test_partials_are_ignored():
    assert make().add(seg("Could you", 0, 500, final=False)) is None


def test_overlapping_duplicate_is_dropped_but_short_repeats_are_kept():
    agg = make()
    agg.add(seg("Yes.", 0, 400))
    assert agg.add(seg("Yes.", 3000, 3400)) is not None  # the speaker really said it twice
    agg.add(seg("Let's start with a quick update from each team.", 4000, 7000))
    assert agg.add(seg("Let's start with a quick update from each team", 6800, 7200)) is None
    assert agg.last_drop_reason == "duplicate"


def test_long_identical_text_within_window_is_duplicate():
    agg = make()
    agg.add(seg("We deploy our services to Kubernetes.", 0, 2000))
    assert agg.add(seg("We deploy our services to Kubernetes.", 5000, 7000)) is None


def test_remote_echo_of_users_own_speech_is_dropped():
    agg = make()
    agg.add(seg("I think we should postpone the release.", 0, 2500, source="local"))
    assert agg.add(seg("I think we should postpone the release", 300, 2800)) is None
    assert agg.last_drop_reason == "echo"
    assert agg.add(seg("Why do you think so?", 3500, 4500)) is not None
