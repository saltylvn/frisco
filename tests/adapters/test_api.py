import asyncio
import logging
import threading
import time
import urllib.error
import urllib.request
from datetime import date

import pytest
from fastapi.testclient import TestClient

from frisco.adapters.storage import LocalFolderStorage
from frisco.entrypoints import api as api_module
from frisco.entrypoints.api import IntakeSettings, create_app, server_config
from frisco.stages.intake import CallRecord

TODAY = date(2026, 12, 22)
OCTET = {"content-type": "application/octet-stream"}


class MemStore:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], list] = {}

    def find(self, deal_id, content_hash):
        row = self.rows.get((deal_id, content_hash))
        return CallRecord(row[0], row[1], row[2]) if row else None

    def create(self, call_id, audio_key, deal_id, content_hash, call_date):
        row = self.rows.setdefault((deal_id, content_hash), [call_id, False, call_date])
        return CallRecord(row[0], row[1], row[2])

    def mark_published(self, call_id):
        for row in self.rows.values():
            if row[0] == call_id:
                row[1] = True


class Pub:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.fail = False

    def publish(self, call_id):
        if self.fail:
            raise ConnectionError("down")
        self.sent.append(call_id)


@pytest.fixture
def pub():
    return Pub()


def build(tmp_path, pub, **settings):
    return create_app(
        storage=LocalFolderStorage(tmp_path),
        store=MemStore(),
        publisher=pub,
        settings=IntakeSettings(**settings) if settings else None,
        today=lambda: TODAY,
    )


@pytest.fixture
def client(tmp_path, pub):
    return TestClient(build(tmp_path, pub))


def test_upload_creates_a_call_and_publishes_its_id(client, pub, make_wav):
    r = client.post("/calls?deal_id=D1", content=make_wav(), headers=OCTET)
    assert r.status_code == 201
    assert r.json()["status"] == "queued"
    assert pub.sent == [r.json()["call_id"]]


def test_audio_wav_content_type_is_accepted(client, make_wav):
    r = client.post("/calls?deal_id=D1", content=make_wav(), headers={"content-type": "audio/wav"})
    assert r.status_code == 201


def test_repeat_upload_returns_the_same_call_with_200(client, pub, make_wav):
    data = make_wav()
    first = client.post("/calls?deal_id=D1", content=data, headers=OCTET)
    again = client.post("/calls?deal_id=D1", content=data, headers=OCTET)
    assert again.status_code == 200
    assert again.json()["call_id"] == first.json()["call_id"]
    assert len(pub.sent) == 1


def test_publish_failure_is_503_and_repeating_recovers_it(client, pub, make_wav):
    data = make_wav()
    pub.fail = True
    r = client.post("/calls?deal_id=D1", content=data, headers=OCTET)
    assert r.status_code == 503
    assert "again" in r.json()["error"]
    pub.fail = False
    ok = client.post("/calls?deal_id=D1", content=data, headers=OCTET)
    assert ok.status_code == 200
    assert pub.sent == [ok.json()["call_id"]]


@pytest.mark.parametrize(
    ("query", "status", "word"),
    [
        ("", 400, "deal_id"),
        ("deal_id=bad%20id", 400, "deal_id"),
        ("deal_id=D1&call_date=2026-12-24", 400, "future"),
        ("deal_id=D1&call_date=nope", 400, "call_date"),
    ],
)
def test_bad_query_is_a_clear_4xx(client, pub, make_wav, query, status, word):
    r = client.post(f"/calls?{query}", content=make_wav(), headers=OCTET)
    assert r.status_code == status
    assert word in r.json()["error"]
    assert pub.sent == []


def test_mono_is_rejected_with_a_clear_message(client, make_wav):
    r = client.post("/calls?deal_id=D1", content=make_wav(channels=1), headers=OCTET)
    assert r.status_code == 422
    assert "stereo" in r.json()["error"]


def test_wrong_content_type_is_415(client, make_wav):
    r = client.post(
        "/calls?deal_id=D1", content=make_wav(), headers={"content-type": "application/json"}
    )
    assert r.status_code == 415


def test_over_the_minutes_limit_is_413(tmp_path, pub, make_wav):
    c = TestClient(build(tmp_path, pub, max_minutes=1))
    r = c.post("/calls?deal_id=D1", content=make_wav(seconds=61), headers=OCTET)
    assert r.status_code == 413
    assert "1 minutes" in r.json()["error"]


def test_over_the_byte_limit_is_413_before_the_body_is_read_in_full(tmp_path, pub):
    """Drives the ASGI app directly (the test client buffers a body before sending it)."""
    app = build(tmp_path, pub, max_bytes=1000)
    pulled = []
    sent = []

    async def receive():
        pulled.append(1)  # the app asks for the next 1 KB chunk; 100 KB are on offer
        return {"type": "http.request", "body": b"x" * 1024, "more_body": len(pulled) < 100}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "path": "/calls",
        "raw_path": b"/calls",
        "root_path": "",
        "scheme": "http",
        "query_string": b"deal_id=D1",
        "headers": [(b"content-type", b"application/octet-stream")],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 8000),
    }
    asyncio.run(app(scope, receive, send))
    assert sent[0]["status"] == 413
    assert len(pulled) < 5  # stopped reading right after passing the limit


def test_declared_content_length_over_the_limit_is_413_at_once(tmp_path, pub):
    c = TestClient(build(tmp_path, pub, max_bytes=10))
    r = c.post("/calls?deal_id=D1", content=b"x" * 11, headers=OCTET)
    assert r.status_code == 413


def test_settings_from_env_validate():
    assert IntakeSettings.from_env({"FRISCO_MAX_AUDIO_MINUTES": "30"}).max_minutes == 30
    assert IntakeSettings.from_env({}).max_minutes == 60
    with pytest.raises(ValueError, match="FRISCO_MAX_AUDIO_MINUTES"):
        IntakeSettings.from_env({"FRISCO_MAX_AUDIO_MINUTES": "0"})


def test_server_config_is_local_h11_asyncio_without_access_log(tmp_path, pub):
    cfg = server_config(build(tmp_path, pub), "127.0.0.1", 8000)
    assert (cfg.http, cfg.loop, cfg.host) == ("h11", "asyncio", "127.0.0.1")
    assert cfg.server_header is False
    assert cfg.access_log is False


def test_default_bind_is_loopback(monkeypatch, tmp_path, pub):
    captured = {}
    monkeypatch.setattr(
        api_module.uvicorn,
        "Server",
        lambda cfg: type("S", (), {"run": lambda self: captured.update(h=cfg.host)})(),
    )
    api_module.serve(build(tmp_path, pub), {})
    assert captured["h"] == "127.0.0.1"


def test_the_deal_id_never_reaches_the_server_log(tmp_path, pub, make_wav, capfd, caplog):
    """Runs the real uvicorn with the production config and checks every log stream."""
    import uvicorn

    secret = "DEAL-SECRET-4242"
    config = server_config(build(tmp_path, pub), "127.0.0.1", 0)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    with caplog.at_level(logging.DEBUG):
        thread.start()
        deadline = time.monotonic() + 10
        while not (server.started and server.servers) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started
        port = server.servers[0].sockets[0].getsockname()[1]
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/calls?deal_id={secret}",
            data=make_wav(),
            headers=OCTET,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 201
            assert resp.headers.get("server") is None
        server.should_exit = True
        thread.join(timeout=10)
    out = capfd.readouterr()
    assert secret not in out.out + out.err
    assert secret not in caplog.text
    assert "intake: call" in caplog.text  # Frisco's own logger did record the call id


def _asgi_post(app, query: bytes, pulled: list):
    sent = []

    async def receive():
        pulled.append(1)
        return {"type": "http.request", "body": b"x" * 1024, "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "path": "/calls",
        "raw_path": b"/calls",
        "root_path": "",
        "scheme": "http",
        "query_string": query,
        "headers": [(b"content-type", b"application/octet-stream")],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 8000),
    }
    asyncio.run(app(scope, receive, send))
    return sent[0]["status"]


@pytest.mark.parametrize(
    "query",
    [b"", b"deal_id=bad%20id", b"deal_id=D1&call_date=nope", b"deal_id=D1&call_date=2027-01-05"],
)
def test_a_bad_query_is_refused_before_any_body_byte_is_read(tmp_path, pub, query):
    pulled: list = []
    assert _asgi_post(build(tmp_path, pub), query, pulled) == 400
    assert pulled == []


def test_a_sample_rate_other_than_16khz_is_a_422(client, make_wav):
    r = client.post("/calls?deal_id=D1", content=make_wav(rate=44100), headers=OCTET)
    assert r.status_code == 422
    assert "16 kHz" in r.json()["error"]


def test_a_repeat_with_a_different_call_date_is_a_409(client, pub, make_wav):
    data = make_wav()
    ok = client.post("/calls?deal_id=D1&call_date=2026-12-01", content=data, headers=OCTET)
    assert ok.status_code == 201
    r = client.post("/calls?deal_id=D1&call_date=2026-12-02", content=data, headers=OCTET)
    assert r.status_code == 409
    assert "call_date" in r.json()["error"]
    again = client.post("/calls?deal_id=D1", content=data, headers=OCTET)
    assert again.status_code == 200
    assert again.json()["call_id"] == ok.json()["call_id"]


def test_a_bad_port_names_the_variable():
    assert api_module.api_port({}) == 8000
    assert api_module.api_port({"FRISCO_API_PORT": "9000"}) == 9000
    for bad in ("abc", "0", "70000", ""):
        with pytest.raises(ValueError, match="FRISCO_API_PORT"):
            api_module.api_port({"FRISCO_API_PORT": bad})
