"""AI runtime entry point.

The parent (macOS app) passes a per-process token in TELEPROMPTER_RUNTIME_TOKEN
and reads one JSON handshake line from stdout:

    {"event": "runtime.listening", "port": 54321, "protocol_version": 1}

With --watch-stdin the runtime exits when its stdin closes, so it never
outlives a crashed parent.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import secrets
import signal
import sys

from ai_runtime.api.server import RuntimeServer
from ai_runtime.config import RuntimeConfig
from ai_runtime.contracts.events import PROTOCOL_VERSION
from ai_runtime.diagnostics.logging import configure_logging
from ai_runtime.runtime import Runtime

TOKEN_ENV = "TELEPROMPTER_RUNTIME_TOKEN"
log = logging.getLogger("ai_runtime")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    defaults = RuntimeConfig()
    p = argparse.ArgumentParser(prog="ai-runtime")
    p.add_argument("--port", type=int, default=0, help="0 = pick a free port")
    p.add_argument("--watch-stdin", action="store_true", help="exit when stdin closes")
    p.add_argument("--log-level", default="INFO")
    p.add_argument("--remote-asr", default=defaults.remote_asr_model, help="'none' disables")
    p.add_argument("--local-asr", default=defaults.local_asr_model, help="'none' disables")
    p.add_argument(
        "--print-token",
        action="store_true",
        help="development only: generate a token and include it in the handshake line",
    )
    return p.parse_args(argv)


async def _watch_stdin(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
    while await reader.read(1024):
        pass
    log.info("stdin closed; shutting down")
    stop.set()


async def run(args: argparse.Namespace) -> None:
    token = os.environ.pop(TOKEN_ENV, None)
    handshake: dict[str, object] = {"event": "runtime.listening", "protocol_version": PROTOCOL_VERSION}
    if token is None:
        if not args.print_token:
            raise SystemExit(f"{TOKEN_ENV} is not set")
        token = secrets.token_urlsafe(32)
        handshake["token"] = token

    config = RuntimeConfig(
        remote_asr_model=None if args.remote_asr == "none" else args.remote_asr,
        local_asr_model=None if args.local_asr == "none" else args.local_asr,
    )
    runtime = Runtime(config)
    server = RuntimeServer(runtime, token, port=args.port)
    port = await server.start()
    handshake["port"] = port
    sys.stdout.write(json.dumps(handshake) + "\n")
    sys.stdout.flush()
    log.info("runtime listening", extra={"fields": {"port": port}})

    loop = asyncio.get_running_loop()
    stop = runtime.shutdown_requested
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    watcher = asyncio.create_task(_watch_stdin(stop)) if args.watch_stdin else None
    await stop.wait()
    if watcher:
        watcher.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watcher
    await server.close()
    log.info("runtime stopped")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    configure_logging(args.log_level)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
