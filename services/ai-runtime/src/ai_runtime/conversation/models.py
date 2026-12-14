"""Conversation domain models and validation of structured LLM output."""

from __future__ import annotations

import json
import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class Intent(StrEnum):
    DIRECT_QUESTION = "DIRECT_QUESTION"
    FOLLOW_UP_QUESTION = "FOLLOW_UP_QUESTION"
    REQUEST_FOR_OPINION = "REQUEST_FOR_OPINION"
    REQUEST_FOR_EXPLANATION = "REQUEST_FOR_EXPLANATION"
    REQUEST_FOR_EXAMPLE = "REQUEST_FOR_EXAMPLE"
    REQUEST_FOR_CLARIFICATION = "REQUEST_FOR_CLARIFICATION"
    AGREEMENT_EXPECTED = "AGREEMENT_EXPECTED"
    DISAGREEMENT_EXPECTED = "DISAGREEMENT_EXPECTED"
    SMALL_TALK = "SMALL_TALK"
    INFORMATIONAL = "INFORMATIONAL"
    UNCLEAR = "UNCLEAR"


NON_RESPONSE_INTENTS = {Intent.INFORMATIONAL, Intent.UNCLEAR}


class ConversationTurn(BaseModel):
    id: str
    speaker: Literal["local", "remote", "unknown"]
    text: str
    timestamp_ns: int
    language: str
    end_timestamp_ns: int | None = None
    # Incremented when later ASR segments are merged into this turn.
    revision: int = 0


class ConversationSuggestion(BaseModel):
    model_config = ConfigDict(extra="ignore")

    should_respond: bool
    intent: Intent
    # The answer depends on facts about the user; responses must then use [placeholders].
    about_user: bool = False
    question_summary: str = ""
    russian_explanation: str = ""
    primary_response: str = ""
    alternative_response: str = ""
    buy_time_phrase: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_consistency(self) -> ConversationSuggestion:
        if self.intent in NON_RESPONSE_INTENTS:
            self.should_respond = False
        if self.should_respond:
            missing = [
                name
                for name in ("primary_response", "alternative_response", "russian_explanation")
                if not getattr(self, name).strip()
            ]
            if missing:
                raise ValueError(f"missing fields for a response: {', '.join(missing)}")
        if self.buy_time_phrase is not None and not self.buy_time_phrase.strip():
            self.buy_time_phrase = None
        return self


class DraftResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    russian_meaning: str = Field(min_length=1)
    simple: str = Field(min_length=1)
    professional: str = Field(min_length=1)
    alternative: str | None = None
    notes: str | None = None


class InvalidModelOutput(Exception):
    """Raised when LLM output cannot be validated. Raw text is never surfaced to the UI."""


_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def extract_json_object(text: str) -> dict:
    cleaned = _THINK_RE.sub("", text)
    cleaned = _FENCE_RE.sub("", cleaned).strip()
    start = cleaned.find("{")
    if start < 0:
        raise InvalidModelOutput("no JSON object in model output")
    try:
        obj, _ = json.JSONDecoder().raw_decode(cleaned[start:])
    except json.JSONDecodeError as exc:
        raise InvalidModelOutput(f"malformed JSON: {exc.msg}") from None
    if not isinstance(obj, dict):
        raise InvalidModelOutput("model output is not a JSON object")
    return obj


def parse_suggestion(text: str) -> ConversationSuggestion:
    try:
        return ConversationSuggestion.model_validate(extract_json_object(text))
    except ValidationError as exc:
        raise InvalidModelOutput(f"schema violation: {exc.error_count()} errors") from None


def parse_draft(text: str) -> DraftResult:
    try:
        return DraftResult.model_validate(extract_json_object(text))
    except ValidationError as exc:
        raise InvalidModelOutput(f"schema violation: {exc.error_count()} errors") from None
