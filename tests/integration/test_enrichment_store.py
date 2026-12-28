from datetime import UTC, datetime

import psycopg

from frisco.adapters.enrichment.cache import PostgresEnrichmentStore
from frisco.domain.enrichment import EnrichedField, EnrichmentResult

NOW = datetime(2026, 12, 28, tzinfo=UTC)


def _result(value, reason=None) -> EnrichmentResult:
    field = EnrichedField(name="website", value=value, source="fake", fetched_at=NOW, reason=reason)
    return EnrichmentResult(company_id="c1", source="fake", fields=[field])


def test_the_cache_upserts_one_row_per_company_and_source(conn):
    store = PostgresEnrichmentStore(conn)
    assert store.get("c1", "fake") is None
    failed = _result(None, "source_unavailable")
    store.put(failed)
    assert store.get("c1", "fake") == failed
    newer = _result("https://example.test'; DROP TABLE calls; --")  # stored as data only
    store.put(newer)
    store.put(newer)
    assert store.get("c1", "fake") == newer
    assert store.get("c1", "other") is None
    assert conn.execute("SELECT count(*) FROM enrichment_cache").fetchone()[0] == 1


def test_the_caller_owns_the_commit(conn, postgres_url):
    with psycopg.connect(postgres_url) as other:
        PostgresEnrichmentStore(other).put(_result("v"))
        other.rollback()
    assert PostgresEnrichmentStore(conn).get("c1", "fake") is None
