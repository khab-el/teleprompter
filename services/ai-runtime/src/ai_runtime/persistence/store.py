"""Local session history in SQLite (SPEC §12). Never stores audio.

All sqlite calls run on one dedicated thread so the event loop is never blocked.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ai_runtime.conversation.models import ConversationTurn

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    title TEXT,
    summary TEXT
);
CREATE TABLE IF NOT EXISTS utterances (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    speaker TEXT NOT NULL,
    text TEXT NOT NULL,
    timestamp_ns INTEGER NOT NULL,
    language TEXT,
    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS suggestions (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    trigger_turn_id TEXT,
    intent TEXT,
    question TEXT,
    primary_response TEXT,
    alternative_response TEXT,
    russian_explanation TEXT,
    created_at_ns INTEGER NOT NULL,
    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS utterances_session ON utterances(session_id, timestamp_ns);
CREATE INDEX IF NOT EXISTS suggestions_session ON suggestions(session_id, created_at_ns);
"""


def default_history_path() -> Path:
    env = os.environ.get("TELEPROMPTER_HISTORY_DB")
    if env:
        return Path(env)
    return Path.home() / "Library/Application Support/AITeleprompter/history.sqlite"


@dataclass(frozen=True, slots=True)
class SessionRecord:
    id: str
    started_at: str
    ended_at: str | None
    title: str | None
    summary: str | None
    utterance_count: int


def _compact(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.execute("VACUUM")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class HistoryStore:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else default_history_path()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="history")
        self._conn: sqlite3.Connection | None = None

    def exists(self) -> bool:
        return self.path.exists()

    async def _run(self, fn, *args) -> Any:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, fn, *args)

    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new_file = not self.path.exists()
            conn = sqlite3.connect(self.path, check_same_thread=False)
            if new_file:
                os.chmod(self.path, 0o600)
            conn.execute("PRAGMA foreign_keys = ON")
            # Deleted history is overwritten, not just unlinked from the b-tree.
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            self._conn = conn
        return self._conn

    async def start_session(self, session_id: str, title: str | None = None) -> None:
        def op() -> None:
            db = self._db()
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO sessions(id, started_at, title) VALUES (?, ?, ?)",
                    (session_id, _now(), title),
                )

        await self._run(op)

    async def end_session(self, session_id: str, summary: str | None) -> None:
        def op() -> None:
            db = self._db()
            with db:
                db.execute(
                    "UPDATE sessions SET ended_at = ?, summary = COALESCE(?, summary) WHERE id = ?",
                    (_now(), summary, session_id),
                )

        await self._run(op)

    async def save_utterance(self, session_id: str, turn: ConversationTurn) -> None:
        def op() -> None:
            db = self._db()
            with db:
                db.execute(
                    "INSERT INTO utterances(id, session_id, speaker, text, timestamp_ns, language) "
                    "VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET text = excluded.text",
                    (turn.id, session_id, turn.speaker, turn.text, turn.timestamp_ns, turn.language),
                )

        await self._run(op)

    async def save_suggestion(self, session_id: str, suggestion: dict[str, Any]) -> None:
        def op() -> None:
            db = self._db()
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO suggestions(id, session_id, trigger_turn_id, intent, question, "
                    "primary_response, alternative_response, russian_explanation, created_at_ns) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        suggestion["id"],
                        session_id,
                        suggestion.get("trigger_turn_id"),
                        suggestion.get("intent"),
                        suggestion.get("question"),
                        suggestion.get("primary_response"),
                        suggestion.get("alternative_response"),
                        suggestion.get("russian_explanation"),
                        suggestion["created_at_ns"],
                    ),
                )

        await self._run(op)

    async def suggestions(self, session_id: str) -> list[dict[str, Any]]:
        def op() -> list[dict[str, Any]]:
            cursor = self._db().execute(
                "SELECT id, trigger_turn_id, intent, question, primary_response, alternative_response, "
                "russian_explanation, created_at_ns FROM suggestions WHERE session_id = ? ORDER BY created_at_ns",
                (session_id,),
            )
            columns = [c[0] for c in cursor.description]
            return [dict(zip(columns, row, strict=True)) for row in cursor]

        return await self._run(op)

    async def list_sessions(self) -> list[SessionRecord]:
        def op() -> list[SessionRecord]:
            rows = self._db().execute(
                "SELECT s.id, s.started_at, s.ended_at, s.title, s.summary, COUNT(u.id) "
                "FROM sessions s LEFT JOIN utterances u ON u.session_id = s.id "
                "GROUP BY s.id ORDER BY s.started_at DESC"
            )
            return [SessionRecord(*row) for row in rows]

        return await self._run(op)

    async def utterances(self, session_id: str) -> list[ConversationTurn]:
        def op() -> list[ConversationTurn]:
            rows = self._db().execute(
                "SELECT id, speaker, text, timestamp_ns, language FROM utterances "
                "WHERE session_id = ? ORDER BY timestamp_ns",
                (session_id,),
            )
            return [
                ConversationTurn(id=r[0], speaker=r[1], text=r[2], timestamp_ns=r[3], language=r[4] or "unknown")
                for r in rows
            ]

        return await self._run(op)

    async def delete_session(self, session_id: str) -> bool:
        def op() -> bool:
            db = self._db()
            with db:
                deleted = db.execute("DELETE FROM sessions WHERE id = ?", (session_id,)).rowcount
            _compact(db)
            return deleted > 0

        return await self._run(op)

    async def delete_all(self) -> int:
        def op() -> int:
            db = self._db()
            with db:
                count = db.execute("DELETE FROM sessions").rowcount
                db.execute("DELETE FROM utterances")
                db.execute("DELETE FROM suggestions")
            _compact(db)
            return count

        return await self._run(op)

    async def close(self) -> None:
        def op() -> None:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

        await self._run(op)
        self._executor.shutdown(wait=True)
