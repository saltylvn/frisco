"""Golden call 1 through the whole Compose stack: real images, real Whisper, rules scorer.

Prints ids, counts, field names and step times only. Transcript and quote text stay in
memory: assertions compare booleans or names, so a failure cannot print them.
"""

import html
import json
import os
import re
import secrets
import socket
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx2
import pytest

ROOT = Path(__file__).resolve().parents[2]
WAV = ROOT / "tests" / "fixtures" / "calls" / "golden-call-1.wav"
CALL_DATE = "2026-06-10"  # the date in golden-call-1.expected.md
PROJECT = "frisco-e2e"  # never the default project: `down -v` deletes this project's volumes
PORT = 18000
API = f"http://127.0.0.1:{PORT}"
SERVICES = ("postgres", "rabbitmq", "migrate", "api", "scorer", "transcriber")
TABLES = ("calls", "transcripts", "scores", "proposals", "slack_payloads")
MIN_COMPOSE = (2, 24, 4)

Compose = Callable[..., str]


def check_docker() -> None:
    try:
        out = subprocess.run(
            ["docker", "compose", "version", "--short"], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.fail("make e2e needs Docker with the Compose plugin", pytrace=False)
    found = re.search(r"(\d+)\.(\d+)\.(\d+)", out)
    if not found or tuple(map(int, found.groups())) < MIN_COMPOSE:
        pytest.fail("make e2e needs docker compose 2.24.4 or newer", pytrace=False)


def check_port() -> None:
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", PORT))
        except OSError:
            pytest.fail(f"port {PORT} is taken; make e2e needs it free", pytrace=False)


def print_diagnostics(compose: Compose) -> None:
    print(compose("ps", "-a", check=False))
    for service in SERVICES:
        logs = compose("logs", "--no-color", "--tail", "50", service, check=False)
        # Postgres error detail can quote row values: drop those lines.
        safe = [s for s in logs.splitlines() if "DETAIL:" not in s and "STATEMENT:" not in s]
        print("\n".join(safe))


@pytest.fixture(scope="module")
def compose(request: pytest.FixtureRequest) -> Iterator[Compose]:
    check_docker()
    check_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FRISCO_", "COMPOSE_"))}
    env |= {
        "FRISCO_POSTGRES_PASSWORD": secrets.token_hex(16),
        "FRISCO_RABBITMQ_PASSWORD": secrets.token_hex(16),
        "FRISCO_DAILY_MODEL_CALLS": "10",
        "FRISCO_DAILY_MODEL_TOKENS": "10000",
        "FRISCO_SCORER": "rules",
    }
    # --env-file: a developer's .env must not change the run.
    base = ["docker", "compose", "-p", PROJECT, "--env-file", os.devnull]
    base += ["-f", "docker-compose.yml", "-f", "tests/e2e/compose.e2e.yml"]

    def run(*args: str, timeout: int = 120, check: bool = True, stream: bool = False) -> str:
        done = subprocess.run(
            [*base, *args], cwd=ROOT, env=env, text=True, timeout=timeout, check=check,
            capture_output=not stream,
        )  # fmt: skip
        return done.stdout or ""

    passed = False
    try:
        run("down", "-v", "--remove-orphans")  # leftovers of an interrupted run
        with step("build images"):
            run("build", timeout=1800, stream=True)
        with step("start stack"):
            run("up", "-d", timeout=600, stream=True)
        yield run
        passed = not request.session.testsfailed
    finally:
        try:
            if not passed:
                print_diagnostics(run)
        finally:
            run("down", "-v", "--remove-orphans", timeout=300, check=False, stream=True)


@contextmanager
def step(name: str) -> Iterator[None]:
    start = time.monotonic()
    yield
    print(f"e2e step: {name}: {time.monotonic() - start:.1f}s", flush=True)


def wait_for(what: str, ready: Callable[[], bool], seconds: int) -> None:
    deadline = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > deadline:
            pytest.fail(f"timed out after {seconds}s waiting for {what}", pytrace=False)
        time.sleep(2)


def workers_ready(compose: Compose) -> bool:
    """The API answers, both workers run, and both queues have a consumer."""
    try:
        httpx2.get(f"{API}/health", timeout=5, trust_env=False).raise_for_status()
        queues = compose(
            "exec", "-T", "rabbitmq", "rabbitmqctl", "-q", "list_queues", "name", "consumers",
            "--no-table-headers",
        )  # fmt: skip
    except (httpx2.HTTPError, subprocess.CalledProcessError):
        return False
    consumed = {line.split()[0] for line in queues.splitlines() if not line.endswith("\t0")}
    running = compose("ps", "--status", "running", "--services").split()
    return {"frisco.transcribe", "frisco.score"} <= consumed and {
        "scorer",
        "transcriber",
    } <= set(running)


def sql(compose: Compose, query: str) -> str:
    return compose(
        "exec", "-T", "postgres", "psql", "-U", "frisco", "-d", "frisco",
        "-v", "ON_ERROR_STOP=1", "-At", "-c", query,
    ).strip()  # fmt: skip


def totals(compose: Compose) -> str:
    return sql(compose, "SELECT " + ", ".join(f"(SELECT count(*) FROM {t})" for t in TABLES))


def upload(deal_id: str) -> tuple[int, str]:
    response = httpx2.post(
        f"{API}/calls",
        params={"deal_id": deal_id, "call_date": CALL_DATE},
        content=WAV.read_bytes(),
        headers={"content-type": "audio/wav"},
        timeout=120,
        trust_env=False,
    )
    response.raise_for_status()
    call_id = response.json()["call_id"]
    assert re.fullmatch(r"[0-9a-f]{32}", call_id), "unexpected call_id shape"  # it goes into SQL
    return response.status_code, call_id


def wait_until_scored(compose: Compose, call_id: str) -> None:
    query = "SELECT " + ", ".join(
        f"(SELECT count(*) FROM {t} WHERE call_id = '{call_id}')" for t in TABLES[1:]
    )
    wait_for(f"call {call_id} to be scored", lambda: sql(compose, query) == "1|1|1|1", 900)


def shown_fields(payload: dict) -> dict[str, str]:
    """Field to value as the message shows it (same parsing as tests/stages/test_score.py)."""
    fields = {}
    for block in payload["blocks"]:
        if block["type"] == "section" and "\u2192" in block["text"]["text"]:
            m = re.match(r"\*(.+?)\*: .* \u2192 (.*)\Z", block["text"]["text"], re.DOTALL)
            fields[m.group(1)] = html.unescape(m.group(2))  # Slack escapes & < >
    return fields


def test_golden_call_end_to_end(compose: Compose) -> None:
    with step("workers ready"):
        wait_for("the API and workers", lambda: workers_ready(compose), 300)

    with step("first call"):
        status, call_id = upload("E2E-1")
        assert status == 201
        wait_until_scored(compose, call_id)
    where = f"WHERE call_id = '{call_id}'"

    segments = json.loads(sql(compose, f"SELECT body->'segments' FROM transcripts {where}"))
    spoken = [s for s in segments if s["text"].strip()]
    speakers = sorted({s["speaker"] for s in spoken})
    print(f"call {call_id}: {len(spoken)} segments, speakers {speakers}")
    assert speakers == ["prospect", "rep"]
    assert sql(compose, f"SELECT scorer FROM scores {where}") == "rules"
    assert sql(compose, f"SELECT status FROM slack_payloads {where}") == "dry_run"

    proposal = json.loads(sql(compose, f"SELECT body->'fields' FROM proposals {where}"))
    shown = shown_fields(json.loads(sql(compose, f"SELECT body FROM slack_payloads {where}")))
    print(f"proposed fields: {sorted(proposal)}; shown fields: {sorted(shown)}")
    assert proposal, "nothing was proposed for the golden call"
    same = shown == proposal
    assert same, "the stored proposal differs from what the message shows"

    logs = compose("logs", "--no-color")
    leaked = sum(1 for s in spoken if len(s["text"].strip()) >= 20 and s["text"].strip() in logs)
    assert leaked == 0, f"{leaked} transcript segment(s) found in service logs"

    with step("repeat upload"):
        before = totals(compose)
        status, repeat_id = upload("E2E-1")
        assert (status, repeat_id) == (200, call_id)
        assert totals(compose) == before
    print(f"rows ({', '.join(TABLES)}): {before}")

    environment = compose("exec", "-T", "rabbitmq", "rabbitmqctl", "environment")
    timeout = re.search(r"\{consumer_timeout,\s*(\d+)\}", environment)
    assert timeout and timeout.group(1) == "10800000", "consumer_timeout is not 3 hours"

    with step("broker restart"):
        compose("restart", "rabbitmq", timeout=300)
        wait_for("the workers to reconnect", lambda: workers_ready(compose), 300)

    with step("call after restart"):
        status, second_id = upload("E2E-2")  # a new deal id makes the same audio a new call
        assert status == 201 and second_id != call_id
        wait_until_scored(compose, second_id)
    print(f"call {second_id}: scored after the broker restart")
