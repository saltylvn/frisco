"""Company enrichment types and the freshness rule. Pure. Company fields only, never people.

A value may hold untrusted fetched text: never logged, never quoted by validation errors.
"""

from datetime import datetime, timedelta
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from frisco.domain.icp import FieldValue

COMPANY_FIELDS = frozenset(
    {"website", "headquarters", "employee_count", "industry_code", "last_filing_date"}
    | {"website_summary"}
)

_MODEL = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class CompanyRef(BaseModel):
    model_config = _MODEL

    company_id: str = Field(min_length=1)
    cik: str = Field(pattern=r"^[0-9]{1,10}$")  # SEC company number


class EnrichedField(BaseModel):
    """One field of one company: a value, or None with the reason why."""

    model_config = _MODEL

    name: str
    value: FieldValue | None
    source: str = Field(min_length=1)
    fetched_at: AwareDatetime
    reason: str | None = Field(default=None, pattern=r"^[a-z_]{1,40}$")  # a code, never text

    @field_validator("name")
    @classmethod
    def _allowed(cls, name: str) -> str:
        if name not in COMPANY_FIELDS:
            raise ValueError("not an allowed company field")
        return name

    @model_validator(mode="after")
    def _reason_only_when_empty(self) -> Self:
        if (self.value is None) != (self.reason is not None):
            raise ValueError("an empty field needs a reason, and only an empty field has one")
        return self


class EnrichmentResult(BaseModel):
    """What one source says about one company."""

    model_config = _MODEL

    company_id: str = Field(min_length=1)
    source: str = Field(min_length=1)
    fields: list[EnrichedField] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if len({f.name for f in self.fields}) != len(self.fields):
            raise ValueError("field names must be unique")
        if any(f.source != self.source for f in self.fields):
            raise ValueError("every field must come from the result's source")
        return self

    @property
    def fetched_at(self) -> datetime:
        return min(f.fetched_at for f in self.fields)


def is_fresh(fetched_at: datetime, max_age: timedelta, now: datetime) -> bool:
    return now - fetched_at < max_age
