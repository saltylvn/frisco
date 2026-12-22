"""Competitor and objection mentions: schema, config and name matching. Pure.

The only I/O is `load_competitors`, which reads one TOML file with stdlib tomllib. Quote
verification lives in `scoring.flag_unverified`; this module only knows names.
"""

import re
import tomllib
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from frisco.domain.transcript import Speaker

ObjectionType = Literal["price", "security", "timing", "build_in_house", "other"]
MAX_MENTIONS = 20


def norm(text: str) -> str:
    """Case, whitespace and curly-apostrophe insensitive form used for name matching."""
    return " ".join(text.casefold().replace("\u2019", "'").split())


def name_in(name: str, text: str) -> bool:
    """True when `name` appears in `text` on word boundaries ("Nga" is not inside "Angara")."""
    needle = norm(name)
    return bool(needle) and re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", norm(text)) is not None


class Mention(BaseModel):
    """What a buyer said about a competitor or raised as an objection, in their words."""

    kind: Literal["competitor", "objection"]
    name: str = ""  # competitor only
    type: ObjectionType | None = None  # objection only
    quote: str
    speaker: Speaker | None = None  # who said the quote; None when the transcript has no labels

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if not self.quote.strip():
            raise ValueError("a mention needs a quote")
        if self.kind == "competitor" and (not self.name.strip() or self.type is not None):
            raise ValueError("a competitor mention needs a name and no type")
        if self.kind == "objection" and (self.type is None or self.name.strip()):
            raise ValueError("an objection mention needs a type and no name")
        return self


class Competitor(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)


class CompetitorConfig(BaseModel):
    """Settings from config/competitors.toml."""

    model_config = ConfigDict(frozen=True)

    competitors: list[Competitor] = Field(default_factory=list)

    def canonical(self, name: str) -> str | None:
        """The configured name for an exact name or alias, else None."""
        key = norm(name)
        for c in self.competitors:
            if key in {norm(c.name), *(norm(a) for a in c.aliases)}:
                return c.name
        return None

    def find_in(self, text: str) -> list[str]:
        """Configured names whose name or alias appears in `text`, in config order."""
        return [
            c.name for c in self.competitors if any(name_in(n, text) for n in (c.name, *c.aliases))
        ]


def load_competitors(path: Path) -> CompetitorConfig:
    """Load and validate the competitor list from a TOML file."""
    with Path(path).open("rb") as f:
        return CompetitorConfig.model_validate(tomllib.load(f))
