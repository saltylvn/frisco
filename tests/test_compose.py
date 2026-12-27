"""The compose stack's safety properties. No containers are started."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "docker-compose.yml"
WORKERS = ("api", "scorer", "transcriber")
CONF_TARGET = "/etc/rabbitmq/rabbitmq.conf"
DUMMY_ENV = {
    "FRISCO_POSTGRES_PASSWORD": "dummy",
    "FRISCO_RABBITMQ_PASSWORD": "dummy",
    "FRISCO_DAILY_MODEL_CALLS": "1",
    "FRISCO_DAILY_MODEL_TOKENS": "1",
}


@pytest.fixture(scope="module")
def services():
    """The stack as compose resolves it, without any .env file or FRISCO_ setting."""
    if shutil.which("docker") is None:
        pytest.skip("docker is not on PATH")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FRISCO_", "COMPOSE_"))}
    result = subprocess.run(
        ["docker", "compose", "--env-file", os.devnull, "config", "--format", "json"],
        cwd=ROOT,
        env=env | DUMMY_ENV,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)["services"]


def test_compose_file_holds_no_literal_password():
    raw = COMPOSE.read_text()
    settings = re.findall(r"(?:PASSWORD|_PASS): (.+)", raw)
    in_urls = re.findall(r"://frisco:([^@]+)@", raw)
    assert settings and in_urls
    for value in settings + in_urls:
        assert value.startswith("${FRISCO_") and ":?" in value


def test_rabbitmq_consumer_timeout_is_three_hours():
    conf = (ROOT / "deploy/rabbitmq/rabbitmq.conf").read_text()
    assert "consumer_timeout = 10800000" in conf.splitlines()


def test_api_is_published_on_localhost_only(services):
    ports = services["api"]["ports"]
    assert [(p["host_ip"], p["published"], p["target"]) for p in ports] == [
        ("127.0.0.1", "8000", 8000)
    ]


def test_long_running_services_restart_on_failure_only(services):
    # No retry count: a broker restart can outlast any small one and leave a worker down.
    assert {services[name]["restart"] for name in WORKERS} == {"on-failure"}


def test_services_wait_for_migrations(services):
    assert services["migrate"]["restart"] == "no"
    for name in WORKERS:
        depends = services[name]["depends_on"]
        assert depends["migrate"]["condition"] == "service_completed_successfully"
        assert depends["postgres"]["condition"] == "service_healthy"
        assert depends["rabbitmq"]["condition"] == "service_healthy"


def test_audio_volume_is_shared_and_read_only_for_the_transcriber(services):
    api, transcriber = (services[name]["volumes"][0] for name in ("api", "transcriber"))
    assert api["source"] == transcriber["source"]
    assert api["target"] == transcriber["target"] == "/data/audio"
    assert not api.get("read_only")
    assert transcriber["read_only"]


def test_rabbitmq_mounts_the_config_read_only(services):
    mounts = [v for v in services["rabbitmq"]["volumes"] if v["type"] == "bind"]
    assert [(v["target"], v["read_only"]) for v in mounts] == [(CONF_TARGET, True)]


def test_scorer_defaults_to_the_rules_scorer(services):
    assert services["scorer"]["environment"]["FRISCO_SCORER"] == "rules"
