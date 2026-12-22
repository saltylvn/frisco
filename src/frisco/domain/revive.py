"""Closed-lost revival: which lost deals are due, and why. Pure.

The caller passes in the deals (with the openings found on each of their calls), the release
list, the condition keys already sent and today's date. Nothing here reads a clock, a database
or a network. The only I/O is `load_revive_rules`, one TOML file read with stdlib tomllib.

Quotes are the buyer's own words from the verified opening; they are returned for the deal
owner and never logged here.
"""

import hashlib
import tomllib
from collections.abc import Collection, Sequence
from datetime import date, timedelta
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from frisco.domain.openings import Opening, ReleaseConfig


class ReviveRules(BaseModel):
    """Settings from config/revive.toml."""

    model_config = ConfigDict(frozen=True)

    lead_days: int = Field(default=14, ge=0)


def load_revive_rules(path: Path) -> ReviveRules:
    """Load and validate the settings; any problem is one ValueError naming the file."""
    try:
        with Path(path).open("rb") as f:
            return ReviveRules.model_validate(tomllib.load(f))
    except (tomllib.TOMLDecodeError, ValidationError) as e:
        raise ValueError(f"revive config {Path(path).name} is invalid: {e}") from e


class DealCall(BaseModel):
    """One scored call on a deal: when it happened and the openings found on it."""

    model_config = ConfigDict(frozen=True)

    call_date: date
    openings: list[Opening] = Field(default_factory=list)


class LostDeal(BaseModel):
    """A deal and every scored call on it. `closed_lost` is its stage today."""

    model_config = ConfigDict(frozen=True)

    deal_id: str = Field(min_length=1)
    closed_lost: bool
    calls: list[DealCall] = Field(default_factory=list)


class Revival(BaseModel):
    """A lost deal that is due: the buyer's quote, the call it came from, what changed."""

    model_config = ConfigDict(frozen=True)

    deal_id: str
    quote: str
    call_date: date
    what_changed: str
    key: str  # condition_key, for the once-only record


def condition_key(deal_id: str, call_date: date, opening: Opening) -> str:
    """Stable id of one condition on one deal; holds no quote text (a hash of it)."""
    quote = " ".join(opening.quote.lower().split())
    digest = hashlib.sha256(quote.encode()).hexdigest()[:16]
    return f"{deal_id}:{call_date.isoformat()}:{digest}"


def _what_changed(
    o: Opening, call_date: date, releases: ReleaseConfig, today: date, rules: ReviveRules
) -> str | None:
    """Why this revisit is due today, or None when it is not."""
    reasons: list[str] = []
    if o.date:
        stated = date.fromisoformat(o.date)
        if today >= stated - timedelta(days=rules.lead_days):
            reasons.append(f"stated date {o.date} is {'here' if today >= stated else 'near'}")
    if o.feature:
        for r in releases.releases:
            if r.name == o.feature and r.shipped and call_date < r.shipped <= today:
                reasons.append(f"{r.name} shipped {r.shipped.isoformat()}")
    return "; ".join(reasons) or None


def due_revivals(
    deals: Sequence[LostDeal],
    releases: ReleaseConfig,
    sent: Collection[str],
    today: date,
    rules: ReviveRules,
) -> list[Revival]:
    """Revivals due today, in deal, call-date and opening order.

    A revisit is due when its stated date is within `lead_days` (or past), or its named
    feature shipped after the call and by today. Skipped: deals no longer closed-lost, keys in
    `sent`, and any deal with a do_not_contact opening on any of its calls.
    """
    due: list[Revival] = []
    for deal in deals:
        if not deal.closed_lost:
            continue
        if any(o.kind == "do_not_contact" for c in deal.calls for o in c.openings):
            continue
        for c in sorted(deal.calls, key=lambda c: c.call_date):
            for o in c.openings:
                if o.kind != "revisit":
                    continue
                key = condition_key(deal.deal_id, c.call_date, o)
                if key in sent:
                    continue
                change = _what_changed(o, c.call_date, releases, today, rules)
                if change:
                    due.append(
                        Revival(
                            deal_id=deal.deal_id,
                            quote=o.quote,
                            call_date=c.call_date,
                            what_changed=change,
                            key=key,
                        )
                    )
    return due
