# ADR-0007: WebSocket IPC with JSON control events and binary audio frames

- Status: Accepted
- Date: 2026-12-12
- Validation status: Validated (unit/integration tests + ipc-spike)

## Context

Swift and Python need a bidirectional, versioned channel carrying ~5 audio frames/s per source and
low-rate control events, robust to reconnects, local-only.

## Decision

`ws://127.0.0.1:<dynamic port>`, per-process 256-bit token in an HTTP header, JSON envelopes for
control, binary frames with a 44-byte versioned header for audio (packages/contracts/protocol.md).
Client back-pressure: bounded send window (4 in flight, 50 pending, drop-oldest, counted).
Runtime back-pressure: per-source bounded queue (50 chunks ≈ 10 s, drop-oldest, counted).

## Alternatives

- Unix domain socket with custom framing: slightly less overhead, but needs our own framing,
  reconnect and test tooling; WebSocket gives these for free and is trivial to inspect.
- XPC: Swift-native but awkward from Python.
- stdin/stdout pipes: no reconnect, mixes logs with protocol.

## Trade-offs

A TCP port on loopback is reachable by other local processes; mitigated by the token, loopback-only
bind, and size limits.

## Validation

- Python: 50 tests incl. auth rejection (401), loopback-only bind, gap detection, session mismatch,
  reconnect replacing the old connection with session preserved.
- Swift: shared fixtures (event registry, envelopes, binary frame byte-for-byte).
- ipc-spike, 60 s real-time: 300/300 chunks, 0 gaps, RTT p50 1.8 ms / p95 4.1 ms;
  producer-thread `sendAudio` ≤ 0.5 ms after moving encoding to the client queue.
- 30-minute run with ASR: 9000/9000 chunks, 0 gaps, 0 errors, no reconnects (survived system
  sleep/DarkWake cycles); latency tails disturbed by sleep — rerun on an idle machine.
