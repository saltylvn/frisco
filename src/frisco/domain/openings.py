"""Openings a buyer gives: a condition for coming back, another team, a referral, a "no". Pure.

The only I/O is `load_releases`, which reads one TOML file with stdlib tomllib. Quote
verification and trigger resolution live in `scoring.flag_unverified`; this module holds the
schema and the release list.
"""

import tomllib
from datetime import date
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from frisco.domain.mentions import name_in

OpeningKind = Literal["revisit", "expansion", "referral", "do_not_contact"]
MAX_OPENINGS = 10


class Opening(BaseModel):
    """One door the buyer opened or closed, in their words.

    `date` and `feature` are triggers, set only by verification: a date the quote states, a
    release named inside the quote. Whatever the model sends for them is overwritten.
    """

    kind: OpeningKind
    quote: str
    date: str = ""  # ISO yyyy-mm-dd, revisit only
    feature: str = ""  # configured release name, revisit only

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if not self.quote.strip():
            raise ValueError("an opening needs a quote")
        if self.date:
            date.fromisoformat(self.date)
        return self


class Release(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)
    shipped: date | None = None  # blank until the feature ships


class ReleaseConfig(BaseModel):
    """Settings from config/releases.toml."""

    model_config = ConfigDict(frozen=True)

    releases: list[Release] = Field(default_factory=list)

    def find_in(self, text: str) -> list[str]:
        """Configured names whose name or alias appears in `text`, in config order."""
        return [
            r.name for r in self.releases if any(name_in(n, text) for n in (r.name, *r.aliases))
        ]


def load_releases(path: Path) -> ReleaseConfig:
    """Load and validate the release list from a TOML file."""
    with Path(path).open("rb") as f:
        return ReleaseConfig.model_validate(tomllib.load(f))
