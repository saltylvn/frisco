"""Commit check: findings per commit deal before the forecast call.

Pure functions; the only I/O is `load_commit_check_rules`, which reads one TOML file with
tomllib. Findings are built from scores, flag ids, stage names and dates only, never
transcript text.
"""

import tomllib
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from frisco.domain.risk import RiskFlag
from frisco.domain.scoring import CallScore


def _norm(category: str) -> str:
    return "".join(ch for ch in category.lower() if ch.isalnum())


class CommitCheckRules(BaseModel):
    """Settings from config/commit_check.toml."""

    model_config = ConfigDict(frozen=True)

    forecast_categories: list[str] = Field(min_length=1)
    fallback_stages: list[str] = Field(min_length=1)
    fallback_min_stage: str
    evidence_max_age_days: int = Field(ge=1)

    @model_validator(mode="after")
    def _min_stage_is_known(self) -> Self:
        if self.fallback_min_stage not in self.fallback_stages:
            raise ValueError("fallback.min_stage must be one of fallback.stages")
        return self


def load_commit_check_rules(path: Path) -> CommitCheckRules:
    """Load and validate the rules; any problem is one ValueError naming the file."""
    try:
        with Path(path).open("rb") as f:
            raw = tomllib.load(f)
        return CommitCheckRules(
            forecast_categories=raw["forecast_categories"],
            fallback_stages=raw["fallback"]["stages"],
            fallback_min_stage=raw["fallback"]["min_stage"],
            evidence_max_age_days=raw["evidence"]["max_age_days"],
        )
    except (tomllib.TOMLDecodeError, KeyError, TypeError, ValidationError) as e:
        raise ValueError(f"commit_check config {Path(path).name} is invalid: {e}") from e


class CommitDeal(BaseModel):
    """An open deal as read from the CRM by an adapter."""

    model_config = ConfigDict(frozen=True)

    deal_id: str
    stage: str
    close_date: date | None = None
    amount: float | None = None
    owner: str
    forecast_category: str | None = None


class DealInputs(BaseModel):
    """One deal with what Frisco knows about it. `evidence_dates` are verified-quote dates."""

    model_config = ConfigDict(frozen=True)

    deal: CommitDeal
    latest_score: CallScore | None = None
    open_flags: list[RiskFlag] = Field(default_factory=list)
    evidence_dates: list[date] = Field(default_factory=list)


class Finding(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: str  # letter_zero | risk_flag | no_recent_evidence | close_date_not_stated
    detail: str  # the letter key or the risk rule id; blank otherwise
    reason: str


class DealCheck(BaseModel):
    model_config = ConfigDict(frozen=True)

    deal_id: str
    owner: str
    stage: str
    amount: float | None
    close_date: date | None
    findings: list[Finding]


class CommitCheckResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    flagged: list[DealCheck]
    clear: list[DealCheck]  # in scope with no findings, so the whole commit list is visible
    used_fallback: bool


def _quarter(d: date) -> tuple[int, int]:
    return d.year, (d.month - 1) // 3


def _in_scope(i: DealInputs, rules: CommitCheckRules, today: date, fallback: bool) -> bool:
    d = i.deal
    if not fallback:
        wanted = {_norm(c) for c in rules.forecast_categories}
        return d.forecast_category is not None and _norm(d.forecast_category) in wanted
    if d.stage not in rules.fallback_stages or d.close_date is None:
        return False
    at_or_past = rules.fallback_stages.index(d.stage) >= rules.fallback_stages.index(
        rules.fallback_min_stage
    )
    return at_or_past and _quarter(d.close_date) == _quarter(today)


def _findings(i: DealInputs, rules: CommitCheckRules, today: date) -> list[Finding]:
    out: list[Finding] = []
    score = i.latest_score
    if score is not None:
        for key, ls in score.letters.items():
            if ls.score == 0:
                out.append(Finding(kind="letter_zero", detail=key, reason=f"{key} is at 0."))
    out.extend(Finding(kind="risk_flag", detail=f.rule_id, reason=f.reason) for f in i.open_flags)

    if not i.evidence_dates:
        out.append(
            Finding(kind="no_recent_evidence", detail="", reason="No verified evidence on record.")
        )
    else:
        age = (today - max(i.evidence_dates)).days
        if age > rules.evidence_max_age_days:
            out.append(
                Finding(
                    kind="no_recent_evidence",
                    detail="",
                    reason=(
                        f"Latest verified evidence is {age} days old "
                        f"(limit {rules.evidence_max_age_days})."
                    ),
                )
            )

    if score is None or not score.close_date.strip():
        out.append(
            Finding(
                kind="close_date_not_stated",
                detail="",
                reason="The buyer never stated the close date on a call.",
            )
        )
    return out


def commit_check(
    deals: Sequence[DealInputs], rules: CommitCheckRules, today: date
) -> CommitCheckResult:
    """Findings for every commit deal. Input order is kept in both lists.

    The forecast category decides scope when any open deal carries one; otherwise the
    fallback (stage at or past min_stage, close date in today's calendar quarter) does.
    """
    fallback = not any(i.deal.forecast_category for i in deals)
    flagged: list[DealCheck] = []
    clear: list[DealCheck] = []
    for i in deals:
        if not _in_scope(i, rules, today, fallback):
            continue
        d = i.deal
        check = DealCheck(
            deal_id=d.deal_id,
            owner=d.owner,
            stage=d.stage,
            amount=d.amount,
            close_date=d.close_date,
            findings=_findings(i, rules, today),
        )
        (flagged if check.findings else clear).append(check)
    return CommitCheckResult(flagged=flagged, clear=clear, used_fallback=fallback)
