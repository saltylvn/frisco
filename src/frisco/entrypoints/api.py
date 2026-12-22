"""The intake API (FastAPI under uvicorn): `POST /calls`, plus `GET /health`.

Upload: the raw WAV as the request body (`application/octet-stream` or `audio/wav`),
`deal_id` and optional `call_date` as query parameters. The body is read as a stream and
refused the moment it passes the byte limit.

Protection: none yet. There is no sign-in, so the server binds to 127.0.0.1 unless
FRISCO_API_HOST says otherwise. Do not expose it before auth exists.

Logging: Frisco's own logger records call ids and outcomes only. uvicorn's access log is
off, because it prints the query string (the deal id). Never log audio or query strings.
"""

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime

import uvicorn
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from frisco.adapters.storage import Storage
from frisco.stages.intake import (
    CallStore,
    IntakeError,
    Publisher,
    PublishFailed,
    parse_call_date,
    receive_call,
    validate_deal_id,
)

log = logging.getLogger(__name__)

HOST_ENV = "FRISCO_API_HOST"
PORT_ENV = "FRISCO_API_PORT"
MAX_MINUTES_ENV = "FRISCO_MAX_AUDIO_MINUTES"
MAX_BYTES_ENV = "FRISCO_MAX_AUDIO_BYTES"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_MAX_MINUTES = 60
DEFAULT_MAX_BYTES = 256 * 1024 * 1024
ACCEPTED_TYPES = ("application/octet-stream", "audio/wav", "audio/x-wav", "audio/wave")


@dataclass(frozen=True)
class IntakeSettings:
    max_bytes: int = DEFAULT_MAX_BYTES
    max_minutes: int = DEFAULT_MAX_MINUTES

    @classmethod
    def from_env(cls, env: dict[str, str] | os._Environ[str]) -> "IntakeSettings":
        def positive(name: str, default: int) -> int:
            raw = env.get(name)
            if raw is None:
                return default
            if not raw.isdigit() or int(raw) <= 0:
                raise ValueError(f"{name} must be a positive whole number")
            return int(raw)

        return cls(
            max_bytes=positive(MAX_BYTES_ENV, DEFAULT_MAX_BYTES),
            max_minutes=positive(MAX_MINUTES_ENV, DEFAULT_MAX_MINUTES),
        )


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def create_app(
    *,
    storage: Storage,
    store: CallStore,
    publisher: Publisher,
    settings: IntakeSettings | None = None,
    today: Callable[[], date] = lambda: datetime.now(UTC).date(),
) -> FastAPI:
    cfg = settings or IntakeSettings()
    app = FastAPI(title="Frisco intake", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/calls")
    async def upload(request: Request) -> JSONResponse:
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type not in ACCEPTED_TYPES:
            return _error(415, "send the WAV as the raw body (application/octet-stream)")
        params = request.query_params
        try:  # cheap checks first: a bad query never costs a body read
            validate_deal_id(params.get("deal_id"))
            parse_call_date(params.get("call_date"), today())
        except IntakeError as err:
            return _error(err.status, err.message)
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > cfg.max_bytes:
            return _error(413, f"the file is larger than {cfg.max_bytes} bytes")
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > cfg.max_bytes:  # stop reading as soon as the limit is passed
                return _error(413, f"the file is larger than {cfg.max_bytes} bytes")
        try:
            receipt = await run_in_threadpool(
                receive_call,
                bytes(body),
                deal_id=params.get("deal_id"),
                call_date=params.get("call_date"),
                today=today(),
                max_minutes=cfg.max_minutes,
                storage=storage,
                store=store,
                publisher=publisher,
            )
        except IntakeError as err:
            return _error(err.status, err.message)
        except PublishFailed as err:
            log.error("intake: publish failed (%s); the same upload recovers it", err)
            return _error(503, "the call is saved but not queued; send the same upload again")
        except Exception as err:  # never let the text (it may quote data) reach a log
            log.error("intake: failed (%s)", type(err).__name__)
            return _error(500, "internal error")
        log.info("intake: call %s %s", receipt.call_id, "stored" if receipt.created else "repeat")
        return JSONResponse(
            {"call_id": receipt.call_id, "status": "queued"},
            status_code=201 if receipt.created else 200,
        )

    return app


def server_config(app: FastAPI, host: str, port: int) -> uvicorn.Config:
    """h11 and asyncio (no extras, nothing compiled); no Server header; no access log."""
    return uvicorn.Config(
        app,
        host=host,
        port=port,
        http="h11",
        loop="asyncio",
        server_header=False,
        access_log=False,
    )


def api_port(env: dict[str, str] | os._Environ[str]) -> int:
    raw = env.get(PORT_ENV, str(DEFAULT_PORT))
    if not raw.isdigit() or not 1 <= int(raw) <= 65535:
        raise ValueError(f"{PORT_ENV} must be a port number from 1 to 65535")
    return int(raw)


def serve(app: FastAPI, env: dict[str, str] | os._Environ[str] = os.environ) -> None:
    host = env.get(HOST_ENV, DEFAULT_HOST)
    uvicorn.Server(server_config(app, host, api_port(env))).run()
