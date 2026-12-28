"""Postgres cache and wrapper. Temporary failures are never stored. Logs never carry values."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Protocol

import psycopg
from psycopg.types.json import Jsonb

from frisco.adapters.enrichment import TEMPORARY_REASONS, EnrichmentPort
from frisco.domain.enrichment import CompanyRef, EnrichmentResult, is_fresh

log = logging.getLogger(__name__)

MAX_AGE_ENV = "FRISCO_ENRICHMENT_MAX_AGE_DAYS"


def max_age_from_env(env: Mapping[str, str]) -> timedelta:
    raw = env.get(MAX_AGE_ENV, "30")
    try:
        days = int(raw)
    except ValueError:
        days = 0
    if not 1 <= days <= 3650:
        raise ValueError(f"{MAX_AGE_ENV} must be a whole number of days from 1 to 3650")
    return timedelta(days=days)


class EnrichmentStore(Protocol):
    def get(self, company_id: str, source: str) -> EnrichmentResult | None: ...

    def put(self, result: EnrichmentResult) -> None: ...


class PostgresEnrichmentStore:
    """The caller owns the commit."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def get(self, company_id: str, source: str) -> EnrichmentResult | None:
        row = self._conn.execute(
            "SELECT fields FROM enrichment_cache WHERE company_id = %s AND source = %s",
            (company_id, source),
        ).fetchone()
        if row is None:
            return None
        return EnrichmentResult.model_validate(
            {"company_id": company_id, "source": source, "fields": row[0]}
        )

    def put(self, result: EnrichmentResult) -> None:
        fields = [f.model_dump(mode="json") for f in result.fields]
        self._conn.execute(
            "INSERT INTO enrichment_cache (company_id, source, fields) VALUES (%s, %s, %s)"
            " ON CONFLICT (company_id, source)"
            " DO UPDATE SET fields = excluded.fields, updated_at = now()",
            (result.company_id, result.source, Jsonb(fields)),
        )


class CachedEnrichment:
    """An EnrichmentPort that reuses a stored result until it reaches `max_age`."""

    def __init__(
        self,
        inner: EnrichmentPort,
        store: EnrichmentStore,
        max_age: timedelta,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.source = inner.source
        self._inner = inner
        self._store = store
        self._max_age = max_age
        self._now = now

    def enrich(self, ref: CompanyRef) -> EnrichmentResult:
        cached = self._store.get(ref.company_id, self.source)
        if cached is not None and is_fresh(cached.fetched_at, self._max_age, self._now()):
            self._log(ref, "hit")
            return cached
        self._log(ref, "miss" if cached is None else "stale")
        result = self._inner.enrich(ref)
        if any(f.reason in TEMPORARY_REASONS for f in result.fields):
            self._log(ref, "unavailable")
            return result if cached is None else cached  # its fetched_at shows its age
        self._store.put(result)
        return result

    def _log(self, ref: CompanyRef, outcome: str) -> None:
        log.info("company %s source %s: %s", ref.company_id, self.source, outcome)
