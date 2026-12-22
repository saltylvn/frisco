"""Pipeline nudge: what each seller should look at this morning. Pure.

Inputs are ids, owner and timestamps only: no names, emails or transcript text. The only
I/O is `load_nudge_rules`, which reads one TOML file with tomllib.
"""

import tomllib
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

CLOSED_STAGES = frozenset({"closedwon", "closedlost"})


class NudgeRules(BaseModel):
    """Settings from config/nudge.toml."""

    model_config = ConfigDict(frozen=True)

    first_reply_minutes: int = Field(ge=1)
    untouched_days: int = Field(ge=1)
    economic_buyer_from_stage: str
    stages: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _stage_is_known(self) -> Self:
        if self.economic_buyer_from_stage not in self.stages:
            raise ValueError("economic_buyer_from_stage must be one of stages")
        return self


def load_nudge_rules(path: Path) -> NudgeRules:
    """Load and validate the rules; any problem is one ValueError naming the file."""
    try:
        with Path(path).open("rb") as f:
            raw = tomllib.load(f)
        return NudgeRules(
            first_reply_minutes=raw["leads"]["first_reply_minutes"],
            untouched_days=raw["leads"]["untouched_days"],
            economic_buyer_from_stage=raw["deals"]["economic_buyer_from_stage"],
            stages=raw["deals"]["stages"],
        )
    except (tomllib.TOMLDecodeError, KeyError, TypeError, ValidationError) as e:
        raise ValueError(f"nudge config {Path(path).name} is invalid: {e}") from e


def _aware(v: datetime | None) -> datetime | None:
    if v is not None and v.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return v


class NudgeLead(BaseModel):
    """A lead as read from the CRM: ids, owner and timestamps only."""

    model_config = ConfigDict(frozen=True)

    lead_id: str
    owner: str
    created_at: datetime
    inbound: bool = False
    good_fit: bool = False
    first_reply_at: datetime | None = None
    last_touch_at: datetime | None = None

    @field_validator("created_at", "first_reply_at", "last_touch_at")
    @classmethod
    def _tz(cls, v: datetime | None) -> datetime | None:
        return _aware(v)


class NudgeDeal(BaseModel):
    """An open deal. `economic_buyer_heard` is true when the economic buyer spoke on a call."""

    model_config = ConfigDict(frozen=True)

    deal_id: str
    owner: str
    stage: str
    next_step_date: date | None = None
    stated_date: date | None = None
    economic_buyer_heard: bool = False


class NudgeFinding(BaseModel):
    model_config = ConfigDict(frozen=True)

    # lead_unanswered | lead_untouched | deal_no_next_step | deal_date_passed
    # | deal_no_economic_buyer
    kind: str
    record_type: str  # lead | deal
    record_id: str
    reason: str


def _lead_findings(lead: NudgeLead, rules: NudgeRules, now: datetime) -> list[NudgeFinding]:
    out: list[NudgeFinding] = []
    if lead.inbound and lead.first_reply_at is None:
        waited = now - lead.created_at
        if waited > timedelta(minutes=rules.first_reply_minutes):
            out.append(
                NudgeFinding(
                    kind="lead_unanswered",
                    record_type="lead",
                    record_id=lead.lead_id,
                    reason=(
                        f"Inbound lead unanswered for {int(waited.total_seconds() // 60)} "
                        f"minutes (limit {rules.first_reply_minutes})."
                    ),
                )
            )
    if lead.good_fit:
        age = (now - (lead.last_touch_at or lead.created_at)).days
        if age > rules.untouched_days:
            out.append(
                NudgeFinding(
                    kind="lead_untouched",
                    record_type="lead",
                    record_id=lead.lead_id,
                    reason=(
                        f"Good-fit lead untouched for {age} days (limit {rules.untouched_days})."
                    ),
                )
            )
    return out


def _deal_findings(deal: NudgeDeal, rules: NudgeRules, today: date) -> list[NudgeFinding]:
    if deal.stage in CLOSED_STAGES:
        return []

    def make(kind: str, reason: str) -> NudgeFinding:
        return NudgeFinding(kind=kind, record_type="deal", record_id=deal.deal_id, reason=reason)

    out: list[NudgeFinding] = []
    if deal.next_step_date is None:
        out.append(make("deal_no_next_step", "Open deal has no next step."))
    if deal.stated_date is not None and deal.stated_date < today:
        out.append(
            make("deal_date_passed", f"The date the buyer stated ({deal.stated_date}) has passed.")
        )
    if (
        deal.stage in rules.stages
        and rules.stages.index(deal.stage) >= rules.stages.index(rules.economic_buyer_from_stage)
        and not deal.economic_buyer_heard
    ):
        out.append(
            make("deal_no_economic_buyer", "No economic buyer heard on a call at this stage.")
        )
    return out


def nudge_findings(
    leads: Sequence[NudgeLead],
    deals: Sequence[NudgeDeal],
    rules: NudgeRules,
    now: datetime,
) -> dict[str, list[NudgeFinding]]:
    """Findings per owner; owners with none are absent. Leads first, then deals, input order."""
    _aware(now)
    out: dict[str, list[NudgeFinding]] = {}
    for lead in leads:
        for f in _lead_findings(lead, rules, now):
            out.setdefault(lead.owner, []).append(f)
    for deal in deals:
        for f in _deal_findings(deal, rules, now.date()):
            out.setdefault(deal.owner, []).append(f)
    return out
