"""Prompt loading and chat message construction.

Prompt text lives in the repository-level prompts/ directory, never in code.
"""

from __future__ import annotations

import os
from functools import cache
from pathlib import Path

from ai_runtime.conversation.models import ConversationTurn


def prompts_dir() -> Path:
    env = os.environ.get("TELEPROMPTER_PROMPTS_DIR")
    if env:
        return Path(env)
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "prompts"
        if (candidate / "conversation_system.md").is_file():
            return candidate
    raise FileNotFoundError("prompts directory not found; set TELEPROMPTER_PROMPTS_DIR")


@cache
def load_prompt(name: str) -> str:
    return (prompts_dir() / f"{name}.md").read_text(encoding="utf-8").strip()


def format_transcript(turns: list[ConversationTurn]) -> str:
    labels = {"remote": "REMOTE", "local": "USER", "unknown": "UNKNOWN"}
    return "\n".join(f"{labels[t.speaker]}: {t.text}" for t in turns)


def suggestion_messages(
    recent_turns: list[ConversationTurn],
    latest: ConversationTurn,
    summary: str | None = None,
    *,
    user_name: str | None = None,
    manual: bool = False,
) -> list[dict]:
    prompts = ["conversation_system", "intent_detection", "response_generation"]
    if manual:
        prompts.append("manual_request")
    system = "\n\n".join(load_prompt(name) for name in prompts)
    parts = []
    if user_name:
        parts.append(f"USER NAME: {user_name}")
    if summary:
        parts.append(f"EARLIER CONVERSATION SUMMARY:\n{summary}")
    # Only what was said before the utterance being answered; later turns would confuse "LATEST".
    ids = [t.id for t in recent_turns]
    before = recent_turns[: ids.index(latest.id)] if latest.id in ids else recent_turns
    if before:
        parts.append(f"RECENT TRANSCRIPT:\n{format_transcript(before)}")
    parts.append(f"LATEST REMOTE UTTERANCE:\n{latest.text}")
    parts.append("Return the JSON object now.")
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(parts)}]


def draft_messages(text: str, context: list[ConversationTurn] | None = None) -> list[dict]:
    system = "\n\n".join([load_prompt("draft_output"), load_prompt("draft_simple"), load_prompt("draft_professional")])
    parts = []
    if context:
        parts.append(f"CONVERSATION CONTEXT (for reference only):\n{format_transcript(context)}")
    parts.append(f"USER INPUT:\n{text}")
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(parts)}]
