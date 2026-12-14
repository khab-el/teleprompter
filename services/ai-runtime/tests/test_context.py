import pytest

from ai_runtime.conversation.context import ContextConfig, ConversationContext, TruncatingSummarizer
from ai_runtime.conversation.models import ConversationTurn


def turn(i: int, text: str | None = None) -> ConversationTurn:
    return ConversationTurn(
        id=f"t{i}", speaker="remote", text=text or f"utterance number {i}", timestamp_ns=i, language="en"
    )


class RecordingSummarizer:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[str | None, list[str]]] = []
        self.fail = fail

    async def summarize(self, previous, turns):
        self.calls.append((previous, [t.id for t in turns]))
        if self.fail:
            raise RuntimeError("model unavailable")
        return f"- summary of {len(turns)} turns"


def test_window_keeps_last_n_turns_and_preserves_full_transcript():
    ctx = ConversationContext(ContextConfig(recent_turns=10))
    for i in range(25):
        ctx.upsert(turn(i))
    window = ctx.window()
    assert [t.id for t in window.recent] == [f"t{i}" for i in range(15, 25)]
    assert len(ctx.turns) == 25


def test_window_respects_token_budget_but_keeps_latest_turn():
    ctx = ConversationContext(ContextConfig(recent_turns=10, token_budget=30))
    for i in range(5):
        ctx.upsert(turn(i, "x" * 60))  # 15 tokens + 2 overhead each
    window = ctx.window()
    assert [t.id for t in window.recent] == ["t4"]
    assert window.tokens == 17
    ctx.upsert(turn(9, "y" * 400))
    assert [t.id for t in ctx.window().recent] == ["t9"]


def test_upsert_replaces_merged_turn():
    ctx = ConversationContext()
    ctx.upsert(turn(1, "Could you"))
    ctx.upsert(turn(1, "Could you tell me"))
    assert [t.text for t in ctx.turns] == ["Could you tell me"]


async def test_older_turns_are_folded_into_summary_incrementally():
    summarizer = RecordingSummarizer()
    ctx = ConversationContext(ContextConfig(recent_turns=3, summarize_after_turns=2), summarizer=summarizer)
    for i in range(4):
        ctx.upsert(turn(i))
    assert not await ctx.maybe_summarize()  # only 1 turn left the window
    ctx.upsert(turn(4))
    assert await ctx.maybe_summarize()
    assert summarizer.calls == [(None, ["t0", "t1"])]
    for i in range(5, 7):
        ctx.upsert(turn(i))
    assert await ctx.maybe_summarize()
    assert summarizer.calls[1] == ("- summary of 2 turns", ["t2", "t3"])
    assert ctx.window().summary == "- summary of 2 turns"


async def test_summarizer_failure_falls_back_to_truncation():
    ctx = ConversationContext(
        ContextConfig(recent_turns=1, summarize_after_turns=1), summarizer=RecordingSummarizer(fail=True)
    )
    ctx.upsert(turn(0, "We moved to Kafka last year."))
    ctx.upsert(turn(1))
    assert await ctx.maybe_summarize()
    assert ctx.summary == "REMOTE: We moved to Kafka last year."


@pytest.mark.parametrize(
    ("budget", "expected"),
    [(6, "REMOTE: newest line here"), (12, "REMOTE: old line\nREMOTE: newest line here")],
)
async def test_truncating_summarizer_keeps_newest_lines_within_budget(budget, expected):
    out = await TruncatingSummarizer(max_tokens=budget).summarize("REMOTE: old line", [turn(1, "newest line here")])
    assert out == expected


def test_clear():
    ctx = ConversationContext()
    ctx.upsert(turn(1))
    ctx.summary = "x"
    ctx.clear()
    assert ctx.turns == [] and ctx.window().summary is None
