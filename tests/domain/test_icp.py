from pathlib import Path

import pytest
from pydantic import ValidationError

from frisco.domain import (
    AccountScore,
    CriterionScore,
    IcpRubric,
    load_icp_rubric,
    rules_account_score,
    tier_for,
    verify_reasons,
)

ROOT = Path(__file__).resolve().parents[2]
RUBRIC = load_icp_rubric(ROOT / "config" / "icp.toml")

GOOD = {
    "industry_code": "7372",
    "country": "US",
    "filings_recent": True,
    "employee_count": 250,
}


def raw(**overrides):
    base = {
        "name": "T",
        "default_segment": "other",
        "tiers": {"a_min": 70, "b_min": 40},
        "segments": [{"key": "s", "name": "S", "rules": [{"field": "x", "op": "gte", "value": 1}]}],
        "criteria": [
            {"key": "c", "name": "C", "field": "x", "op": "eq", "value": 1, "weight": 100}
        ],
    }
    base.update(overrides)
    return base


def crit(**kw):
    return {"key": "c", "name": "C", "field": "x", "op": "eq", "value": 1, "weight": 100, **kw}


def test_config_loads_with_segments_criteria_and_tiers():
    assert RUBRIC.tiers.a_min == 70 and RUBRIC.tiers.b_min == 40
    assert sum(c.weight for c in RUBRIC.criteria) == 100
    assert {s.key for s in RUBRIC.segments} >= {"enterprise", "mid_market", "smb"}


def test_rules_score_full_fit_is_tier_a_with_segment():
    s = rules_account_score(RUBRIC, GOOD)
    assert s.score == 100 and s.tier == "A" and s.segment == "mid_market"
    assert all(c.field and c.value and not c.unverified for c in s.criteria)


@pytest.mark.parametrize(
    ("score", "tier"), [(100, "A"), (70, "A"), (69, "B"), (40, "B"), (39, "C"), (0, "C")]
)
def test_tier_boundaries(score, tier):
    assert tier_for(score, RUBRIC) == tier


def test_tiers_through_the_scorer():
    b = rules_account_score(RUBRIC, {**GOOD, "filings_recent": False})
    assert b.score == 80 and b.tier == "A"
    mid = rules_account_score(RUBRIC, {**GOOD, "filings_recent": False, "country": "CA"})
    assert mid.score == 60 and mid.tier == "B"
    low = rules_account_score(RUBRIC, {**GOOD, "industry_code": "0", "country": "CA"})
    assert low.score == 40 and low.tier == "B"
    none = rules_account_score(
        RUBRIC, {**GOOD, "industry_code": "0", "country": "CA", "filings_recent": False}
    )
    assert none.score == 20 and none.tier == "C"


@pytest.mark.parametrize(
    ("code", "points"), [("7372", 40), ("6022", 40), ("8062", 40), ("6324", 40), ("5141", 0)]
)
def test_target_market_is_software_banks_and_healthcare(code, points):
    s = rules_account_score(RUBRIC, {**GOOD, "industry_code": code})
    assert next(c for c in s.criteria if c.key == "industry_fit").points == points


def test_missing_field_scores_zero_and_is_not_flagged():
    s = rules_account_score(RUBRIC, {"country": "US"})
    by = {c.key: c for c in s.criteria}
    assert by["industry_fit"].points == 0 and by["industry_fit"].value == ""
    assert not by["industry_fit"].unverified
    assert s.segment == "other"
    assert s.score == 20


def test_verified_claim_stands():
    claimed = rules_account_score(RUBRIC, GOOD)
    assert verify_reasons(claimed, RUBRIC, GOOD) == claimed


def test_invented_reason_drops_to_rules_and_is_unverified():
    enrichment = {**GOOD, "industry_code": "9999"}
    claimed = AccountScore(
        score=100,
        tier="A",
        segment="mid_market",
        criteria=[
            CriterionScore(
                key=c.key,
                points=c.weight,
                field=c.field,
                value="7372" if c.key == "industry_fit" else str(enrichment[c.field]).casefold(),
            )
            for c in RUBRIC.criteria
        ],
    )
    out = verify_reasons(claimed, RUBRIC, enrichment)
    by = {c.key: c for c in out.criteria}
    assert by["industry_fit"].points == 0 and by["industry_fit"].unverified
    assert by["industry_fit"].value == "9999"
    assert by["us_territory"].points == 20 and not by["us_territory"].unverified
    assert out.score == 60 and out.tier == "B"


def test_claim_citing_absent_field_or_missing_criterion_is_unverified():
    claimed = AccountScore(
        score=40,
        tier="B",
        segment="smb",
        criteria=[
            CriterionScore(key="industry_fit", points=40, field="industry_code", value="7372")
        ],
    )
    out = verify_reasons(claimed, RUBRIC, {"country": "US"})
    by = {c.key: c for c in out.criteria}
    assert by["industry_fit"].points == 0 and by["industry_fit"].unverified
    assert by["us_territory"].unverified and by["us_territory"].points == 20
    assert out.segment == "other"  # a claimed segment is never trusted


def test_inflated_points_on_a_real_field_are_not_trusted():
    claimed = rules_account_score(RUBRIC, GOOD)
    inflated = claimed.model_copy(
        update={
            "criteria": [
                c.model_copy(update={"points": 100}) if c.key == "us_territory" else c
                for c in claimed.criteria
            ]
        }
    )
    out = verify_reasons(inflated, RUBRIC, GOOD)
    assert out.score == 100 and {c.key for c in out.criteria if c.unverified} == {"us_territory"}


def test_real_value_the_rule_does_not_reward_earns_no_points():
    canada = {**GOOD, "country": "CA"}
    claimed = rules_account_score(RUBRIC, GOOD).model_copy()
    claimed = claimed.model_copy(
        update={
            "criteria": [
                c.model_copy(update={"value": "ca"}) if c.key == "us_territory" else c
                for c in claimed.criteria
            ]
        }
    )
    out = verify_reasons(claimed, RUBRIC, canada)
    us = next(c for c in out.criteria if c.key == "us_territory")
    assert us.points == 0 and us.unverified
    assert out.score == rules_account_score(RUBRIC, canada).score


def test_malformed_rubric_gives_validation_error_not_keyerror(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('name = "x"\n')
    with pytest.raises(ValidationError):
        load_icp_rubric(bad)


@pytest.mark.parametrize(
    "overrides",
    [
        {"criteria": [crit(weight=50)]},
        {"tiers": {"a_min": 40, "b_min": 70}},
        {"criteria": [crit(op="in", value=1)]},
        {"criteria": [crit(op="gte", value="a")]},
        {"segments": []},
    ],
)
def test_invalid_rubric_shapes_raise_validation_error(overrides):
    with pytest.raises(ValidationError):
        IcpRubric.model_validate(raw(**overrides))
