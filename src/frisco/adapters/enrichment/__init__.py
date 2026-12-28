"""The enrichment port: one interface, one source per adapter."""

from typing import Protocol, runtime_checkable

from frisco.domain.enrichment import CompanyRef, EnrichmentResult


@runtime_checkable
class EnrichmentPort(Protocol):
    source: str

    def enrich(self, ref: CompanyRef) -> EnrichmentResult:
        """A source failure is returned as empty fields with a reason, not raised."""
        ...
