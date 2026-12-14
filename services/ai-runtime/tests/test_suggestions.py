import asyncio
import json
from pathlib import Path

import pytest

from ai_runtime.contracts.events import RuntimeEvent
from ai_runtime.conversation.context import ConversationContext
from ai_runtime.conversation.models import ConversationTurn
from ai_runtime.conversation.prompts import load_prompt
from ai_runtime.conversation.suggestions import SuggestionConfig, SuggestionEngine, gate, parse_partial
from ai_runtime.diagnostics.metrics import Metrics
from ai_runtime.llm.base import FakeLLMProvider

EVAL_CASES = Path(__file__).resolve().parents[3] / "benchmarks/llm/eval_cases.json"

RESPONSE = json.dumps(
    {
        "should_respond": True,
        "intent": "DIRECT_QUESTION",
        "primary_response": "Yes, I've used Kafka for [use case].",
        "russian_explanation": "Спрашивают, работали ли вы с Kafka.",
        "alternative_response": "I have, mostly for event streaming.",
        "question_summary": "Have you worked with Kafka?",
        "buy_time_phrase": "Good question.",
        "confidence": 0.8,
    },
    ensure_ascii=False,
)


@pytest.mark.parametrize("case", json.loads(EVAL_CASES.read_text())["conversation"], ids=lambda c: c["id"])
def test_gate_matches_eval_expectations(case):
    assert (gate(case["latest"]) is None) == case["expect_respond"]


def test_gate_lets_through_questions_addressed_to_the_user_by_name():
    assert gate("Anna, when will the hiring plan be ready?", user_name="Eldar") == "addressed_to_other"
    assert gate("Eldar, when will the hiring plan be ready?", user_name="Eldar") is None
    assert gate("What do you think, Elder?", user_name="Eldar Khabibulin") is None  # ASR spelling drift
    assert gate("So, what do you think?") is None  # discourse marker, not a name


def test_parse_partial_reads_incomplete_json():
    text = '{"should_respond": true, "intent": "DIRECT_QUESTION", "primary_response": "Yes, I\\"ve used Ka'
    partial = parse_partial(text)
    assert (partial.should_respond, partial.intent, partial.primary_response) == (
        True,
        "DIRECT_QUESTION",
        'Yes, I"ve used Ka',
    )
    assert parse_partial('{"should_respond": true, "primary_response": "a\\').primary_response == "a"


def turn(tid: str, text: str, revision: int = 0, speaker: str = "remote") -> ConversationTurn:
    return ConversationTurn(id=tid, speaker=speaker, text=text, timestamp_ns=1, language="en", revision=revision)


class Harness:
    def __init__(self, llm: FakeLLMProvider, **config) -> None:
        self.events: list[tuple[RuntimeEvent, dict]] = []
        self.context = ConversationContext()
        self.preempted = 0
        self.saved: list[dict] = []

        async def emit(event: RuntimeEvent, payload: dict) -> None:
            self.events.append((event, payload))

        async def save(payload: dict) -> None:
            self.saved.append(payload)

        def preempt() -> None:
            self.preempted += 1

        cfg = SuggestionConfig(partial_interval_ms=0, debounce_ms=50, **config)
        self.engine = SuggestionEngine(llm, self.context, emit, Metrics(), cfg, before_generate=preempt, on_ready=save)

    def say(self, t: ConversationTurn) -> None:
        self.context.upsert(t)
        self.engine.on_turn(t)

    async def settle(self) -> None:
        # A cancelled generation may be replaced by a newer one; wait until none is running.
        while (task := self.engine._task) is not None and not task.done():
            await asyncio.gather(task, return_exceptions=True)

    def of(self, event: RuntimeEvent) -> list[dict]:
        return [p for e, p in self.events if e is event]


async def test_question_streams_primary_then_emits_validated_suggestion():
    llm = FakeLLMProvider(RESPONSE, delay_s=0.001, chunk_size=12)
    h = Harness(llm)
    h.say(turn("t0", "We use Kafka for events.", speaker="local"))
    h.say(turn("t1", "Have you worked with Kafka before?"))
    await h.settle()

    generating = h.of(RuntimeEvent.SUGGESTION_GENERATING)
    assert generating[0]["partial"] is None
    partials = [g["partial"]["primary_response"] for g in generating[1:]]
    assert partials and all("Yes, I've used Kafka for [use case].".startswith(p) for p in partials)
    [ready] = h.of(RuntimeEvent.SUGGESTION_READY)
    assert ready["trigger_turn_id"] == "t1" and ready["kind"] == "new" and not ready["manual"]
    assert ready["russian_explanation"] == "Спрашивают, работали ли вы с Kafka."
    assert ready["question"] == "Have you worked with Kafka?" and ready["buy_time_phrase"] == "Good question."
    assert h.events[-1][0] is RuntimeEvent.SUGGESTION_READY  # no partial after the final event
    assert h.saved == [ready] and h.preempted == 1
    user_message = llm.calls[0][1]["content"]
    assert "USER: We use Kafka for events." in user_message
    assert user_message.endswith(
        "LATEST REMOTE UTTERANCE:\nHave you worked with Kafka before?\n\nReturn the JSON object now."
    )


@pytest.mark.parametrize(
    ("primary", "flagged"),
    [("Yes, I've used Kafka for two years.", True), ("[Yes/No], I've used Kafka for [use case].", False)],
)
async def test_personal_answers_without_placeholders_are_flagged(primary, flagged):
    response = json.loads(RESPONSE) | {
        "about_user": True,
        "primary_response": primary,
        "alternative_response": "I have.",
    }
    h = Harness(FakeLLMProvider(json.dumps(response)))
    h.say(turn("t1", "Have you worked with Kafka?"))
    await h.settle()
    [ready] = h.of(RuntimeEvent.SUGGESTION_READY)
    assert ready["unverified_personal"] is flagged


async def test_statements_fragments_and_other_addressees_never_reach_the_llm():
    llm = FakeLLMProvider(RESPONSE)
    h = Harness(llm)
    for i, text in enumerate(["Okay.", "The dashboards are now updated.", "Anna, when is the plan ready?"]):
        h.say(turn(f"t{i}", text))
    await h.settle()
    assert llm.calls == [] and h.events == []


async def test_newer_question_cancels_the_stale_generation():
    llm = FakeLLMProvider(RESPONSE, delay_s=0.01, chunk_size=10)
    h = Harness(llm)
    h.say(turn("t1", "Have you worked with Kafka?"))
    await asyncio.sleep(0.03)
    h.say(turn("t2", "And what about RabbitMQ?"))
    await h.settle()
    assert [r["trigger_turn_id"] for r in h.of(RuntimeEvent.SUGGESTION_READY)] == ["t2"]
    assert h.of(RuntimeEvent.SUGGESTION_FAILED) == []
    # Nothing from the cancelled generation arrives after the newer one started.
    second_start = next(i for i, (e, p) in enumerate(h.events) if p.get("trigger_turn_id") == "t2")
    assert all(p["trigger_turn_id"] == "t2" for _, p in h.events[second_start:])


async def test_unfinished_question_waits_for_the_merged_turn():
    llm = FakeLLMProvider(RESPONSE)
    h = Harness(llm)
    h.say(turn("t1", "Could you tell me more about"))
    await asyncio.sleep(0.01)
    h.say(turn("t1", "Could you tell me more about your role?", revision=1))
    await h.settle()
    assert len(llm.calls) == 1
    assert llm.calls[0][1]["content"].count("Could you tell me more about your role?") == 1


async def test_model_deciding_no_reply_is_needed_stops_early():
    head = '{"should_respond": false, "intent": "INFORMATIONAL", "primary_response": "'
    llm = FakeLLMProvider(head + "x" * 400 + '"}', delay_s=0.001, chunk_size=10)
    h = Harness(llm)
    h.say(turn("t1", "Do we ship on Friday?"))
    await h.settle()
    [failed] = h.of(RuntimeEvent.SUGGESTION_FAILED)
    assert failed["reason"] == "not_needed" and failed["code"] is None
    assert h.of(RuntimeEvent.SUGGESTION_READY) == []
    # Only the initial "generating" event: nothing from the discarded output was streamed.
    assert len(h.of(RuntimeEvent.SUGGESTION_GENERATING)) == 1


@pytest.mark.parametrize(
    ("llm", "config", "reason", "code"),
    [
        (FakeLLMProvider("Sure! Here is my answer: secret"), {}, "invalid_output", "INVALID_MODEL_OUTPUT"),
        (FakeLLMProvider(RESPONSE, delay_s=0.2), {"timeout_s": 0.05}, "timeout", "LLM_TIMEOUT"),
    ],
    ids=["invalid", "timeout"],
)
async def test_generation_errors_become_failed_events_without_raw_output(llm, config, reason, code):
    h = Harness(llm, **config)
    h.say(turn("t1", "Have you worked with Kafka?"))
    await h.settle()
    [failed] = h.of(RuntimeEvent.SUGGESTION_FAILED)
    assert (failed["reason"], failed["code"]) == (reason, code)
    assert "secret" not in json.dumps(h.events)


async def test_manual_regeneration_updates_the_suggestion_for_the_same_turn():
    llm = FakeLLMProvider(RESPONSE)
    h = Harness(llm)
    assert not h.engine.regenerate()
    h.say(turn("t1", "The migration finished last week."))  # a statement: no automatic suggestion
    await h.settle()
    assert h.engine.regenerate()
    await h.settle()
    assert h.engine.regenerate()
    await h.settle()
    first, second = h.of(RuntimeEvent.SUGGESTION_READY)
    assert (first["kind"], first["manual"], second["kind"], second["replaces"]) == ("new", True, "updated", first["id"])
    assert llm.temperatures == [0.7, 0.7]
    assert load_prompt("manual_request") in llm.calls[0][0]["content"]
