"""The enrichment port: one interface, one source per adapter."""

from typing import Protocol, runtime_checkable

from frisco.domain.enrichment import CompanyRef, EnrichmentResult

# Reason codes for a source that could not answer. The cache never stores these.
TEMPORARY_REASONS = frozenset(
    {"source_unavailable", "rate_limited", "user_agent_missing"}
    | {"response_too_large", "malformed_response"}
)


@runtime_checkable
class EnrichmentPort(Protocol):
    source: str

    def enrich(self, ref: CompanyRef) -> EnrichmentResult:
        """A source failure is returned as empty fields with a reason, not raised."""
        ...
