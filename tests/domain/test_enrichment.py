from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from frisco.domain.enrichment import CompanyRef, EnrichedField, EnrichmentResult, is_fresh

NOW = datetime(2026, 12, 28, tzinfo=UTC)


def _field(name="website", value="https://example.test", **kw) -> EnrichedField:
    return EnrichedField(**{"name": name, "value": value, "source": "s", "fetched_at": NOW} | kw)


@pytest.mark.parametrize(("days", "fresh"), [(0, True), (29, True), (30, False), (31, False)])
def test_a_field_is_fresh_until_it_reaches_the_max_age(days, fresh):
    assert is_fresh(NOW - timedelta(days=days), timedelta(days=30), NOW) is fresh


def test_fields_are_company_level_only():
    for person_field in ("ceo", "email", "phone", "contact_name"):
        with pytest.raises(ValidationError):
            _field(name=person_field)


def test_an_empty_field_needs_a_reason_code_and_errors_never_quote_the_input():
    assert _field(value=None, reason="source_unavailable").value is None
    for bad in ({"value": None}, {"reason": "not_found"}):
        with pytest.raises(ValidationError):
            _field(**bad)
    with pytest.raises(ValidationError) as err:
        _field(value=None, reason="ZEBRA fetched page text")
    assert "ZEBRA" not in str(err.value)


def test_a_result_takes_its_age_from_the_oldest_field_and_rejects_mixed_sources():
    old = _field(name="headquarters", fetched_at=NOW - timedelta(days=2))
    result = EnrichmentResult(company_id="c1", source="s", fields=[_field(), old])
    assert result.fetched_at == old.fetched_at
    for fields in ([], [_field(), _field()], [_field(source="other")]):
        with pytest.raises(ValidationError):
            EnrichmentResult(company_id="c1", source="s", fields=fields)


def test_a_company_ref_needs_a_numeric_cik():
    assert CompanyRef(company_id="c1", cik="0000320193").cik == "0000320193"
    with pytest.raises(ValidationError):
        CompanyRef(company_id="c1", cik="AAPL")
