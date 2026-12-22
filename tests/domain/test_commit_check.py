from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from frisco.domain import LETTER_KEYS, CallScore, LetterScore, RiskFlag
from frisco.domain.commit_check import (
    CommitCheckRules,
    CommitDeal,
    DealInputs,
    commit_check,
    load_commit_check_rules,
)

ROOT = Path(__file__).resolve().parents[2]
RULES = load_commit_check_rules(ROOT / "config" / "commit_check.toml")
TODAY = date(2026, 12, 21)  # Q4 2026


def score(close_date: str = "2026-12-30", **overrides: int) -> CallScore:
    return CallScore(
        letters={
            k: LetterScore(evidence_quote="q", score=overrides.get(k, 2)) for k in LETTER_KEYS
        },
        close_date=close_date,
        field_quotes={"closedate": "we sign by year end"} if close_date else {},
    )


def deal(
    deal_id: str = "d1",
    stage: str = "contractsent",
    close_date: date | None = date(2026, 12, 30),
    category: str | None = "commit",
    owner: str = "ana",
) -> CommitDeal:
    return CommitDeal(
        deal_id=deal_id,
        stage=stage,
        close_date=close_date,
        amount=10000,
        owner=owner,
        forecast_category=category,
    )


def inputs(
    d: CommitDeal | None = None,
    latest: CallScore | None = None,
    flags: list[RiskFlag] | None = None,
    evidence: list[date] | None = None,
) -> DealInputs:
    return DealInputs(
        deal=d or deal(),
        latest_score=latest if latest is not None else score(),
        open_flags=flags or [],
        evidence_dates=[date(2026, 12, 15)] if evidence is None else evidence,
    )


def kinds(result, deal_id: str = "d1") -> list[str]:
    return [f.kind for r in result.flagged if r.deal_id == deal_id for f in r.findings]


# --- config (AC1) ---
def test_shipped_config_defaults():
    assert RULES.forecast_categories == ["commit", "bestcase"]
    assert RULES.evidence_max_age_days == 21
    assert RULES.fallback_min_stage == "decisionmakerboughtin"


# --- findings (AC2) ---
def test_clear_deal_has_no_findings():
    r = commit_check([inputs()], RULES, TODAY)
    assert r.flagged == []
    assert [c.deal_id for c in r.clear] == ["d1"]


def test_letters_at_zero_named_per_letter():
    r = commit_check([inputs(latest=score(champion=0, metrics=0))], RULES, TODAY)
    zero = [f for f in r.flagged[0].findings if f.kind == "letter_zero"]
    assert sorted(f.detail for f in zero) == ["champion", "metrics"]


def test_open_risk_flag_becomes_finding():
    flag = RiskFlag(rule_id="no_next_step", reason="The deal has no next-step date.")
    r = commit_check([inputs(flags=[flag])], RULES, TODAY)
    f = r.flagged[0].findings[0]
    assert (f.kind, f.detail) == ("risk_flag", "no_next_step")
    assert "next-step" in f.reason


def test_no_evidence_at_all():
    r = commit_check([inputs(evidence=[])], RULES, TODAY)
    assert kinds(r) == ["no_recent_evidence"]


def test_evidence_age_boundary():
    ok = commit_check([inputs(evidence=[date(2026, 11, 30)])], RULES, TODAY)  # exactly 21 days
    stale = commit_check([inputs(evidence=[date(2026, 11, 29)])], RULES, TODAY)  # 22 days
    assert kinds(ok) == []
    assert kinds(stale) == ["no_recent_evidence"]


def test_latest_of_several_evidence_dates_counts():
    r = commit_check([inputs(evidence=[date(2026, 10, 1), date(2026, 12, 20)])], RULES, TODAY)
    assert kinds(r) == []


def test_close_date_never_stated_by_buyer():
    r = commit_check([inputs(latest=score(close_date=""))], RULES, TODAY)
    assert kinds(r) == ["close_date_not_stated"]


def test_deal_with_no_scored_call_is_flagged_not_clear():
    i = DealInputs(deal=deal(), latest_score=None, open_flags=[], evidence_dates=[])
    r = commit_check([i], RULES, TODAY)
    assert set(kinds(r)) == {"no_recent_evidence", "close_date_not_stated"}
    assert r.clear == []


def test_every_deal_in_scope_is_listed_once():
    a = inputs(deal("a"), latest=score(champion=0))
    b = inputs(deal("b"))
    r = commit_check([a, b], RULES, TODAY)
    assert [x.deal_id for x in r.flagged] == ["a"]
    assert [x.deal_id for x in r.clear] == ["b"]


# --- scope: forecast category (AC1/AC3) ---
def test_only_configured_categories_count():
    deals = [
        inputs(deal("a", category="commit")),
        inputs(deal("b", category="Best Case")),
        inputs(deal("c", category="pipeline")),
    ]
    r = commit_check(deals, RULES, TODAY)
    assert sorted(x.deal_id for x in r.clear) == ["a", "b"]


# --- fallback and quarter boundaries (AC4) ---
def fb(d_id: str, stage: str, close: date | None) -> DealInputs:
    return inputs(deal(d_id, stage=stage, close_date=close, category=None))


def test_fallback_when_no_deal_has_a_category():
    deals = [
        fb("in", "decisionmakerboughtin", date(2026, 12, 1)),
        fb("early", "qualifiedtobuy", date(2026, 12, 1)),
        fb("later", "contractsent", date(2026, 12, 1)),
    ]
    r = commit_check(deals, RULES, TODAY)
    assert sorted(x.deal_id for x in r.clear + r.flagged) == ["in", "later"]


def test_fallback_not_used_when_any_deal_has_a_category():
    deals = [inputs(deal("a", category="commit")), fb("b", "contractsent", date(2026, 12, 1))]
    r = commit_check(deals, RULES, TODAY)
    assert [x.deal_id for x in r.clear + r.flagged] == ["a"]


@pytest.mark.parametrize(
    ("close", "today", "in_scope"),
    [
        (date(2026, 10, 1), date(2026, 12, 31), True),  # first day of Q4
        (date(2026, 12, 31), date(2026, 10, 1), True),  # last day of Q4
        (date(2026, 9, 30), date(2026, 10, 1), False),  # last day of Q3
        (date(2027, 1, 1), date(2026, 12, 31), False),  # first day of next Q1
        (date(2026, 3, 31), date(2026, 1, 1), True),  # Q1 end
        (date(2026, 4, 1), date(2026, 3, 31), False),  # Q2 start
        (date(2025, 12, 15), date(2026, 12, 15), False),  # same quarter, other year
        (None, date(2026, 12, 15), False),  # no close date
    ],
)
def test_fallback_quarter_boundaries(close, today, in_scope):
    r = commit_check([fb("x", "contractsent", close)], RULES, today)
    assert bool(r.clear + r.flagged) is in_scope


def test_fallback_unknown_stage_is_out_of_scope():
    r = commit_check([fb("x", "mystery", date(2026, 12, 1))], RULES, TODAY)
    assert r.clear == [] and r.flagged == []


# --- malformed config (AC4) ---
def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "c.toml"
    p.write_text(text)
    return p


GOOD = """
forecast_categories = ["commit"]
[fallback]
stages = ["a", "b"]
min_stage = "b"
[evidence]
max_age_days = 10
"""


def test_good_config_loads(tmp_path):
    assert load_commit_check_rules(write(tmp_path, GOOD)).evidence_max_age_days == 10


@pytest.mark.parametrize(
    "text",
    [
        GOOD.replace('min_stage = "b"', 'min_stage = "zzz"'),
        GOOD.replace("max_age_days = 10", "max_age_days = 0"),
        GOOD.replace('["commit"]', "[]"),
        GOOD.replace("[evidence]\nmax_age_days = 10", ""),
        GOOD.replace('["commit"]', "[1]"),
        "forecast_categories = 5",
    ],
)
def test_malformed_config_is_a_validation_error(tmp_path, text):
    with pytest.raises(ValueError, match="commit_check config"):
        load_commit_check_rules(write(tmp_path, text))


def test_rules_model_rejects_unknown_min_stage():
    with pytest.raises(ValidationError):
        CommitCheckRules(
            forecast_categories=["commit"],
            fallback_stages=["a"],
            fallback_min_stage="b",
            evidence_max_age_days=21,
        )
