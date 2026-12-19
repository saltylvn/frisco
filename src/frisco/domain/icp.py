"""ICP rubric, account score schema, rules scorer and reason check.

Pure functions; the only I/O is `load_icp_rubric`, which reads one TOML file with tomllib.
A criterion's points stand only if the field it cites exists on the enrichment record and holds
the value it claims (the account version of the quote check).
"""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

FieldValue = str | int | float | bool
Enrichment = Mapping[str, FieldValue]
Op = Literal["eq", "in", "gte", "lte"]
Tier = Literal["A", "B", "C"]


class Rule(BaseModel):
    """One test of one enrichment field."""

    model_config = ConfigDict(frozen=True)

    field: str = Field(min_length=1)
    op: Op
    value: FieldValue | list[FieldValue]

    @model_validator(mode="after")
    def _value_fits_op(self) -> Self:
        if self.op == "in":
            if not isinstance(self.value, list) or not self.value:
                raise ValueError("op 'in' needs a non-empty list value")
        elif isinstance(self.value, list):
            raise ValueError(f"op '{self.op}' needs a single value, not a list")
        elif self.op in ("gte", "lte") and (
            isinstance(self.value, bool) or not isinstance(self.value, int | float)
        ):
            raise ValueError(f"op '{self.op}' needs a number")
        return self


class IcpSegment(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str = Field(min_length=1)
    name: str = Field(min_length=1)
    rules: list[Rule] = Field(min_length=1)


class IcpCriterion(Rule):
    key: str = Field(min_length=1)
    name: str = Field(min_length=1)
    weight: int = Field(ge=1, le=100)


class Tiers(BaseModel):
    model_config = ConfigDict(frozen=True)

    a_min: int = Field(ge=1, le=100)
    b_min: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.b_min >= self.a_min:
            raise ValueError("tiers.b_min must be below tiers.a_min")
        return self


class IcpRubric(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1)
    default_segment: str = Field(min_length=1)
    tiers: Tiers
    segments: list[IcpSegment] = Field(min_length=1)
    criteria: list[IcpCriterion] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        total = sum(c.weight for c in self.criteria)
        if total != 100:
            raise ValueError(f"criteria weights must sum to 100, got {total}")
        keys = [c.key for c in self.criteria]
        if len(set(keys)) != len(keys):
            raise ValueError("criteria keys must be unique")
        segment_keys = [s.key for s in self.segments]
        if len(set(segment_keys)) != len(segment_keys):
            raise ValueError("segment keys must be unique")
        return self


def load_icp_rubric(path: Path) -> IcpRubric:
    """Load and validate the ICP rubric from a TOML file (ValidationError on a bad shape)."""
    with Path(path).open("rb") as f:
        return IcpRubric.model_validate(tomllib.load(f))


class CriterionScore(BaseModel):
    key: str
    points: Annotated[int, Field(ge=0, le=100)]
    field: str
    value: str = ""
    unverified: bool = False


class AccountScore(BaseModel):
    score: Annotated[int, Field(ge=0, le=100)]
    tier: Tier
    segment: str
    criteria: list[CriterionScore]


def _matches(rule: Rule, enrichment: Enrichment) -> bool:
    if rule.field not in enrichment:
        return False
    actual = enrichment[rule.field]
    expected = rule.value
    if rule.op == "eq":
        return actual == expected
    if rule.op == "in":
        return isinstance(expected, list) and actual in expected
    if isinstance(actual, bool) or not isinstance(actual, int | float):
        return False
    if not isinstance(expected, int | float):  # unreachable: Rule validates it
        return False
    return actual >= expected if rule.op == "gte" else actual <= expected


def _text(value: FieldValue) -> str:
    return str(value).casefold()


def tier_for(score: int, rubric: IcpRubric) -> Tier:
    if score >= rubric.tiers.a_min:
        return "A"
    return "B" if score >= rubric.tiers.b_min else "C"


def segment_for(rubric: IcpRubric, enrichment: Enrichment) -> str:
    for seg in rubric.segments:
        if all(_matches(r, enrichment) for r in seg.rules):
            return seg.key
    return rubric.default_segment


def _rules_points(c: IcpCriterion, enrichment: Enrichment) -> int:
    return c.weight if _matches(c, enrichment) else 0


def _rules_criterion(
    c: IcpCriterion, enrichment: Enrichment, *, unverified: bool
) -> CriterionScore:
    return CriterionScore(
        key=c.key,
        points=_rules_points(c, enrichment),
        field=c.field,
        value=_text(enrichment[c.field]) if c.field in enrichment else "",
        unverified=unverified,
    )


def _assemble(
    rubric: IcpRubric, enrichment: Enrichment, criteria: list[CriterionScore]
) -> AccountScore:
    total = min(100, sum(c.points for c in criteria))
    return AccountScore(
        score=total,
        tier=tier_for(total, rubric),
        segment=segment_for(rubric, enrichment),
        criteria=criteria,
    )


def rules_account_score(rubric: IcpRubric, enrichment: Enrichment) -> AccountScore:
    """Offline fallback: a full AccountScore from enrichment fields alone, no model.

    A missing field scores 0 and cites an empty value; it is not an unverified claim.
    """
    criteria = [_rules_criterion(c, enrichment, unverified=False) for c in rubric.criteria]
    return _assemble(rubric, enrichment, criteria)


def verify_reasons(
    claimed: AccountScore, rubric: IcpRubric, enrichment: Enrichment
) -> AccountScore:
    """Return a copy where every criterion that fails the reason check takes the rules result.

    Points stand only if the claim cites the criterion's field, the field exists on the record,
    it holds the claimed value, and the points do not exceed what the rubric gives that value (so a
    real field whose value the rule does not reward cannot earn points). A failing or missing
    criterion takes the rules result and is marked unverified. A claim of 0 points needs no
    evidence. Total and tier are recomputed; the segment is always the rules segment, so a
    claimed one cannot be invented.
    """
    by_key = {c.key: c for c in claimed.criteria}
    criteria: list[CriterionScore] = []
    for rc in rubric.criteria:
        claim = by_key.get(rc.key)
        if claim is not None and claim.points == 0:
            criteria.append(claim.model_copy(update={"unverified": False}))
            continue
        cites_real = (
            claim is not None
            and claim.field == rc.field
            and rc.field in enrichment
            and _text(enrichment[rc.field]) == claim.value.casefold()
            and claim.points <= _rules_points(rc, enrichment)
        )
        if claim is not None and cites_real:
            criteria.append(claim.model_copy(update={"unverified": False}))
        else:
            criteria.append(_rules_criterion(rc, enrichment, unverified=True))
    return _assemble(rubric, enrichment, criteria)
