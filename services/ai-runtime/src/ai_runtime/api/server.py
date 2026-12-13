"""Loopback-only, token-authenticated WebSocket transport for the runtime."""

from __future__ import annotations

import asyncio
import hmac
import logging
from http import HTTPStatus

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

from ai_runtime.contracts.audio_frame import MAX_FRAME_BYTES
from ai_runtime.contracts.events import ErrorCode, ProtocolError, parse_inbound
from ai_runtime.runtime import Runtime

log = logging.getLogger(__name__)

TOKEN_HEADER = "X-Teleprompter-Token"
LOOPBACK_HOST = "127.0.0.1"


class RuntimeServer:
    def __init__(self, runtime: Runtime, token: str, host: str = LOOPBACK_HOST, port: int = 0) -> None:
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("The runtime must only bind to a loopback interface")
        if len(token) < 32:
            raise ValueError("Authentication token is too short")
        self.runtime = runtime
        self._token = token.encode()
        self.host = host
        self.port = port
        self._server: Server | None = None
        self._active: ServerConnection | None = None

    async def start(self) -> int:
        self._server = await serve(
            self._handle,
            self.host,
            self.port,
            process_request=self._authenticate,
            max_size=MAX_FRAME_BYTES,
            max_queue=64,
            ping_interval=10,
            ping_timeout=20,
            compression=None,
        )
        self.port = self._server.sockets[0].getsockname()[1]
        return self.port

    def _authenticate(self, connection: ServerConnection, request: Request) -> Response | None:
        supplied = request.headers.get(TOKEN_HEADER, "").encode()
        if not hmac.compare_digest(supplied, self._token):
            log.warning("rejected connection with invalid token")
            return connection.respond(HTTPStatus.UNAUTHORIZED, "Unauthorized\n")
        return None

    async def _handle(self, connection: ServerConnection) -> None:
        previous = self._active
        if previous is not None:
            # Newest authenticated client wins (e.g. app reconnect after a hang).
            await previous.close(code=4000, reason="replaced by a newer connection")
        self._active = connection

        async def emit(text: str) -> None:
            await connection.send(text)

        await self.runtime.attach(emit)
        try:
            async for message in connection:
                await self._dispatch(message)
        except ConnectionClosed:
            pass
        finally:
            self.runtime.detach(emit)
            if self._active is connection:
                self._active = None

    async def _dispatch(self, message: str | bytes) -> None:
        try:
            if isinstance(message, bytes):
                self.runtime.handle_audio_frame(message)
            else:
                await self.runtime.handle_control(parse_inbound(message))
        except ProtocolError as exc:
            self.runtime.metrics.inc("protocol_errors_total", code=exc.info.code.value)
            await self.runtime.send_error(exc.info.code, exc.info.message, exc.info.recoverable)
        except Exception:  # noqa: BLE001
            log.exception("unhandled error while handling a message")
            await self.runtime.send_error(ErrorCode.INTERNAL_ERROR, "Internal runtime error")

    async def serve_until_shutdown(self) -> None:
        await self.runtime.shutdown_requested.wait()

    async def close(self) -> None:
        await self.runtime.close()
        if self._server is not None:
            self._server.close()
            await asyncio.wait_for(self._server.wait_closed(), timeout=5)
