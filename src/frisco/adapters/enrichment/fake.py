"""In-memory enrichment source for tests. No I/O."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from frisco.domain.enrichment import COMPANY_FIELDS, CompanyRef, EnrichedField, EnrichmentResult
from frisco.domain.icp import FieldValue


class InMemoryEnrichment:
    source = "fake"

    def __init__(
        self,
        records: Mapping[str, Mapping[str, FieldValue]] | None = None,
        failures: Mapping[str, str] | None = None,  # company id -> reason code
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._records = records or {}
        self._failures = failures or {}
        self._now = now
        self.calls: list[CompanyRef] = []

    def enrich(self, ref: CompanyRef) -> EnrichmentResult:
        self.calls.append(ref)
        failure = self._failures.get(ref.company_id)
        record = {} if failure else self._records.get(ref.company_id, {})
        at = self._now()
        fields = [
            EnrichedField(
                name=name,
                value=record.get(name),
                source=self.source,
                fetched_at=at,
                reason=None if name in record else failure or "not_found",
            )
            for name in sorted(COMPANY_FIELDS)
        ]
        return EnrichmentResult(company_id=ref.company_id, source=self.source, fields=fields)
