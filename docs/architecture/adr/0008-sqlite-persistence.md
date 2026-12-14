# ADR-0008: SQLite for local persistence

- Status: Accepted
- Date: 2026-12-12
- Validation status: Validated by tests (Phase 3); history UI pending (Phase 7)

## Context

Session history (sessions, utterances, suggestions) is optional, local, deletable.

## Decision

SQLite owned by the Python runtime (schema from SPEC §12), stored under
`~/Library/Application Support/AITeleprompter/history.sqlite`. Persistence is **off by default**
(`persist_history=false` in `session.start`); when off, data lives only in memory and is dropped
at session end. Settings live in `UserDefaults` on the Swift side; secrets (none yet) would go to
Keychain.

## Alternatives

Core Data/SwiftData on the Swift side (would require sending all transcripts back for storage);
JSON files (no queries, harder deletion guarantees).

## Implementation (Phase 3)

- `HistoryStore` (`persistence/store.py`): schema from SPEC §12, one dedicated thread, WAL,
  `secure_delete = ON`, file mode 0600, `ON DELETE CASCADE`.
- Two independent flags: `persist_history` (session metadata) and `persist_transcripts`
  (utterances and the context summary, which is derived from transcript text). Both default to
  `false`; the database file is not even created unless persistence is enabled.
- Deletion: `history.delete` / `history.clear` remove rows, truncate the WAL and `VACUUM`;
  a test asserts deleted text is no longer present in the database file.
- History failures never stop live transcription (`HISTORY_UNAVAILABLE` error, session continues in memory).

## Consequences

No raw audio is ever stored. Suggestions are stored under the same flags as transcripts (both must be on).
