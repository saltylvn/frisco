"""Rule-based at-risk checks for a deal after an approved update.

Pure functions; the only I/O is `load_risk_rules`, which reads one TOML file with tomllib.
Flag reasons are built from scores and stage names only, never transcript text.
"""

import tomllib
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from frisco.domain.scoring import CallScore


class Deal(BaseModel):
    """The deal facts the risk rules need (read from the CRM by an adapter)."""

    model_config = ConfigDict(frozen=True)

    stage: str
    next_step_date: date | None = None


class RiskFlag(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule_id: str
    reason: str


class RiskRules(BaseModel):
    """Thresholds and stage names from config/risk.toml."""

    model_config = ConfigDict(frozen=True)

    stages: list[str] = Field(min_length=1)
    economic_buyer_required_from_stage: str
    economic_buyer_min_score: int = Field(ge=0, le=3)
    champion_was_at_least: int = Field(ge=0, le=3)
    champion_fell_to: int = Field(ge=0, le=3)
    total_drop_points: int = Field(ge=1)

    @model_validator(mode="after")
    def _stage_is_known(self) -> Self:
        if self.economic_buyer_required_from_stage not in self.stages:
            raise ValueError("economic_buyer.required_from_stage must be one of stages")
        return self


def load_risk_rules(path: Path) -> RiskRules:
    """Load and validate the risk rules from a TOML file."""
    with Path(path).open("rb") as f:
        raw = tomllib.load(f)
    return RiskRules(
        stages=raw["stages"],
        economic_buyer_required_from_stage=raw["economic_buyer"]["required_from_stage"],
        economic_buyer_min_score=raw["economic_buyer"]["min_score"],
        champion_was_at_least=raw["champion"]["was_at_least"],
        champion_fell_to=raw["champion"]["fell_to"],
        total_drop_points=raw["total_drop"]["points"],
    )


def _total(score: CallScore) -> int:
    return sum(ls.score for ls in score.letters.values())


def risk_flags(
    deal: Deal,
    score: CallScore,
    previous_scores: Sequence[CallScore],
    rules: RiskRules,
) -> list[RiskFlag]:
    """Flags for one deal. `previous_scores` is oldest first; the last item is the last call.

    A stage not in the configured list never fires the stage rule (unknown is not risky).
    """
    flags: list[RiskFlag] = []

    if deal.stage in rules.stages:
        threshold = rules.stages.index(rules.economic_buyer_required_from_stage)
        eb = score.letters["economic_buyer"].score
        if rules.stages.index(deal.stage) >= threshold and eb < rules.economic_buyer_min_score:
            flags.append(
                RiskFlag(
                    rule_id="no_economic_buyer",
                    reason=(
                        f"No economic buyer evidence at stage {deal.stage} "
                        f"(needs {rules.economic_buyer_min_score}+, scored {eb})."
                    ),
                )
            )

    if deal.next_step_date is None:
        flags.append(RiskFlag(rule_id="no_next_step", reason="The deal has no next-step date."))

    if previous_scores:
        last = previous_scores[-1]
        before = last.letters["champion"].score
        now = score.letters["champion"].score
        if before >= rules.champion_was_at_least and now <= rules.champion_fell_to:
            flags.append(
                RiskFlag(
                    rule_id="champion_quiet",
                    reason=f"Champion score fell from {before} to {now} since the last call.",
                )
            )
        drop = _total(last) - _total(score)
        if drop >= rules.total_drop_points:
            flags.append(
                RiskFlag(
                    rule_id="score_dropped",
                    reason=(
                        f"Total MEDDICC score dropped {drop} points "
                        f"({_total(last)} to {_total(score)}) since the last call."
                    ),
                )
            )

    return flags
