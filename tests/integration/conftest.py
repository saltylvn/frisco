"""Integration tests run against a real Postgres in a Testcontainers container.

No Docker (for example a laptop without it): the tests skip with a clear reason. In CI
(CI=true) a missing Docker is a failure, so the tests can never skip silently there.
"""

import os
import warnings
from collections.abc import Iterator

import psycopg
import pytest

from frisco.adapters.db import migrate

# Pinned tag: tests must not drift with "latest".
POSTGRES_IMAGE = "postgres:16.6-alpine"
TABLES = "trace, slack_payloads, proposals, scores, transcripts, calls, enrichment_cache"


def _docker_available() -> bool:
    try:
        import docker

        docker.from_env().ping()
    except Exception:  # any failure means no usable Docker daemon
        return False
    return True


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    if not _docker_available():
        reason = "Docker is not available; Testcontainers integration tests need it"
        if os.environ.get("CI") == "true":
            pytest.fail(reason + " (CI must run these tests, not skip them)")
        pytest.skip(reason)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer(POSTGRES_IMAGE, driver=None) as pg:
        url = pg.get_connection_url(driver=None)
        with psycopg.connect(url, autocommit=True) as c:
            migrate(c)
        yield url


@pytest.fixture
def conn(postgres_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(postgres_url, autocommit=True) as c:
        c.execute(f"TRUNCATE {TABLES} RESTART IDENTITY")  # type: ignore[arg-type]
        yield c
