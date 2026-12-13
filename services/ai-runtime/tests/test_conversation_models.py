import pytest

from ai_runtime.conversation.models import (
    ConversationTurn,
    Intent,
    InvalidModelOutput,
    parse_draft,
    parse_suggestion,
)
from ai_runtime.conversation.prompts import draft_messages, load_prompt, suggestion_messages

GOOD = """{"should_respond": true, "intent": "DIRECT_QUESTION", "question_summary": "Kubernetes experience",
"russian_explanation": "Вы работали с Kubernetes?", "primary_response": "Yes, for about [N years].",
"alternative_response": "I have, mostly for deployments.", "buy_time_phrase": "", "confidence": 0.8}"""


def test_parse_suggestion_handles_think_blocks_and_fences():
    s = parse_suggestion("<think>hmm</think>\n```json\n" + GOOD + "\n```")
    assert s.intent is Intent.DIRECT_QUESTION
    assert s.should_respond
    assert s.buy_time_phrase is None


def test_informational_intent_forces_no_response():
    s = parse_suggestion('{"should_respond": true, "intent": "INFORMATIONAL", "confidence": 0.9}')
    assert not s.should_respond


@pytest.mark.parametrize(
    "text",
    [
        "Sure! Here is my answer.",
        '{"should_respond": true, "intent": "DIRECT_QUESTION", "confidence": 0.5}',
        '{"should_respond": false, "intent": "NOT_AN_INTENT", "confidence": 0.5}',
        '{"should_respond": false, "intent": "SMALL_TALK", "confidence": 3}',
        '{"should_respond": true, "intent": "DIRECT_QUESTION", "primary_response": "Yes',
    ],
    ids=["no-json", "missing-response-fields", "bad-intent", "bad-confidence", "truncated"],
)
def test_invalid_suggestions_raise(text):
    with pytest.raises(InvalidModelOutput):
        parse_suggestion(text)


def test_parse_draft_requires_both_variants():
    ok = parse_draft('{"russian_meaning": "a", "simple": "b", "professional": "c"}')
    assert ok.alternative is None
    with pytest.raises(InvalidModelOutput):
        parse_draft('{"russian_meaning": "a", "simple": "b"}')


def test_suggestion_messages_use_prompt_files_and_context():
    assert "JSON" in load_prompt("response_generation")
    turn = ConversationTurn(id="2", speaker="remote", text="What do you think?", timestamp_ns=2, language="en")
    prev = ConversationTurn(id="1", speaker="remote", text="We moved to Kafka.", timestamp_ns=1, language="en")
    messages = suggestion_messages([prev, turn], turn, summary="- talked about queues")
    user = messages[1]["content"]
    assert "We moved to Kafka." in user
    assert user.count("What do you think?") == 1
    assert "SUMMARY" in user
    assert "PROFESSIONAL" in draft_messages("Привет")[0]["content"]
