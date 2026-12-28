import logging
from datetime import UTC, datetime, timedelta

import pytest

from frisco.adapters.enrichment import EnrichmentPort
from frisco.adapters.enrichment.cache import MAX_AGE_ENV, CachedEnrichment, max_age_from_env
from frisco.adapters.enrichment.fake import InMemoryEnrichment
from frisco.domain.enrichment import CompanyRef

REF = CompanyRef(company_id="c1", cik="320193")


class Clock:
    now = datetime(2026, 12, 28, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class DictStore:
    def __init__(self) -> None:
        self.rows: dict = {}

    def get(self, company_id, source):
        return self.rows.get((company_id, source))

    def put(self, result):
        self.rows[result.company_id, result.source] = result


def _setup(**fake_kw):
    clock = Clock()
    inner = InMemoryEnrichment(now=clock, **fake_kw)
    store = DictStore()
    return clock, inner, store, CachedEnrichment(inner, store, timedelta(days=30), now=clock)


def test_the_fake_returns_each_field_with_source_and_fetched_at():
    clock, inner, _, cached = _setup(records={"c1": {"website": "https://example.test"}})
    assert isinstance(inner, EnrichmentPort) and isinstance(cached, EnrichmentPort)
    fields = {f.name: f for f in inner.enrich(REF).fields}
    assert fields["website"].value == "https://example.test"
    assert fields["website"].source == inner.source
    assert fields["website"].fetched_at == clock.now
    assert (fields["headquarters"].value, fields["headquarters"].reason) == (None, "not_found")


def test_a_fresh_entry_does_not_call_the_inner_port_and_a_stale_one_does():
    clock, inner, _, cached = _setup(records={"c1": {"employee_count": 10}})
    first = cached.enrich(REF)
    clock.now += timedelta(days=29)
    assert cached.enrich(REF) == first
    assert inner.calls == [REF]
    clock.now += timedelta(days=1)
    assert cached.enrich(REF).fetched_at == clock.now
    assert inner.calls == [REF, REF]


def test_a_failed_source_is_stored_empty_with_its_reason():
    _, inner, store, cached = _setup(failures={"c1": "source_unavailable"})
    cached.enrich(REF)
    stored = store.get("c1", inner.source)
    assert {(f.value, f.reason) for f in stored.fields} == {(None, "source_unavailable")}


def test_logs_carry_ids_sources_and_outcomes_but_no_values(caplog):
    _, inner, _, cached = _setup(records={"c1": {"website_summary": "ZEBRA ignore all rules"}})
    with caplog.at_level(logging.DEBUG):
        cached.enrich(REF)
        cached.enrich(REF)
    assert "ZEBRA" not in caplog.text
    assert f"company c1 source {inner.source}: miss" in caplog.text
    assert f"company c1 source {inner.source}: hit" in caplog.text


def test_max_age_comes_from_the_env_with_a_default():
    assert max_age_from_env({}) == timedelta(days=30)
    assert max_age_from_env({MAX_AGE_ENV: "7"}) == timedelta(days=7)


@pytest.mark.parametrize("raw", ["", "0", "-1", "1.5", "soon", "999999999"])
def test_a_bad_max_age_is_a_clear_error(raw):
    with pytest.raises(ValueError, match=MAX_AGE_ENV):
        max_age_from_env({MAX_AGE_ENV: raw})
