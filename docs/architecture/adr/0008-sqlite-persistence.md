# ADR-0008: SQLite for local persistence

- Status: Proposed
- Date: 2026-12-12
- Validation status: Not validated (Phase 3/7)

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

## Consequences

Delete-session and delete-all must remove rows and run `VACUUM`. No raw audio is ever stored.
