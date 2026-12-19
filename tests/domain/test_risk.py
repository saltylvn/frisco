from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from frisco.domain import (
    LETTER_KEYS,
    CallScore,
    Deal,
    LetterScore,
    RiskFlag,
    RiskRules,
    Segment,
    Transcript,
    load_risk_rules,
    load_rubric,
    risk_flags,
    rules_score,
)

ROOT = Path(__file__).resolve().parents[2]
RULES = load_risk_rules(ROOT / "config" / "risk.toml")


def score(**overrides: int) -> CallScore:
    """A score with every letter at 2 (total 14) unless overridden."""
    return CallScore(
        letters={k: LetterScore(evidence_quote="q", score=overrides.get(k, 2)) for k in LETTER_KEYS}
    )


def deal(stage: str = "presentationscheduled", next_step_date: date | None = date(2026, 1, 5)):
    return Deal(stage=stage, next_step_date=next_step_date)


def ids(flags: list[RiskFlag]) -> list[str]:
    return [f.rule_id for f in flags]


def test_config_loads_and_validates():
    assert RULES.stages[0] == "appointmentscheduled"
    assert RULES.economic_buyer_required_from_stage in RULES.stages
    assert RULES.champion_was_at_least == 2
    assert RULES.total_drop_points == 3


def test_config_rejects_unknown_stage(tmp_path):
    p = tmp_path / "risk.toml"
    p.write_text(
        'stages = ["a", "b"]\n[economic_buyer]\nrequired_from_stage = "z"\nmin_score = 1\n'
        "[champion]\nwas_at_least = 2\nfell_to = 0\n[total_drop]\npoints = 3\n"
    )
    with pytest.raises(ValidationError):
        load_risk_rules(p)


def test_healthy_deal_has_no_flags():
    assert risk_flags(deal(), score(), [score()], RULES) == []


def test_flag_has_rule_id_and_one_line_reason():
    flags = risk_flags(deal(next_step_date=None), score(), [], RULES)
    assert len(flags) == 1
    assert flags[0].rule_id == "no_next_step"
    assert flags[0].reason and "\n" not in flags[0].reason


# Rule 1: economic buyer
def test_no_economic_buyer_fires_at_configured_stage():
    flags = risk_flags(deal("presentationscheduled"), score(economic_buyer=0), [], RULES)
    assert ids(flags) == ["no_economic_buyer"]


def test_no_economic_buyer_fires_past_configured_stage():
    flags = risk_flags(deal("contractsent"), score(economic_buyer=0), [], RULES)
    assert ids(flags) == ["no_economic_buyer"]


def test_no_economic_buyer_quiet_before_stage():
    assert risk_flags(deal("qualifiedtobuy"), score(economic_buyer=0), [], RULES) == []


def test_no_economic_buyer_quiet_when_evidenced():
    assert risk_flags(deal("contractsent"), score(economic_buyer=1), [], RULES) == []


def test_unknown_stage_does_not_fire_stage_rule():
    assert risk_flags(deal("mystery"), score(economic_buyer=0), [], RULES) == []


# Rule 2: next step
def test_no_next_step_fires_when_date_missing():
    assert ids(risk_flags(deal(next_step_date=None), score(), [], RULES)) == ["no_next_step"]


def test_no_next_step_quiet_when_date_present():
    assert risk_flags(deal(), score(), [], RULES) == []


# Rule 3: champion quiet
def test_champion_fell_to_zero_after_two_fires():
    flags = risk_flags(deal(), score(champion=0), [score(champion=2)], RULES)
    assert ids(flags) == ["champion_quiet"]


def test_champion_fell_to_zero_after_three_fires():
    flags = risk_flags(deal(), score(champion=0), [score(champion=3)], RULES)
    assert "champion_quiet" in ids(flags)


def test_champion_quiet_not_when_previous_was_one():
    assert risk_flags(deal(), score(champion=0), [score(champion=1)], RULES) == []


def test_champion_quiet_not_when_still_above_zero():
    assert risk_flags(deal(), score(champion=1), [score(champion=3)], RULES) == []


def test_champion_quiet_not_without_history():
    assert risk_flags(deal(), score(champion=0), [], RULES) == []


# Rule 4: total drop
def test_total_drop_of_three_fires():
    flags = risk_flags(deal(), score(metrics=0, identify_pain=1), [score()], RULES)
    assert ids(flags) == ["score_dropped"]  # 14 -> 11


def test_total_drop_of_two_does_not_fire():
    assert risk_flags(deal(), score(metrics=0), [score()], RULES) == []  # 14 -> 12


def test_total_drop_compares_with_the_last_call_only():
    low = score(metrics=0, identify_pain=0, competition=0)  # 8
    assert risk_flags(deal(), low, [score(), low], RULES) == []


def test_total_drop_quiet_without_history():
    low = score(metrics=0, identify_pain=0, competition=0)
    assert risk_flags(deal(), low, [], RULES) == []


def test_several_rules_fire_together_in_stable_order():
    flags = risk_flags(
        deal("contractsent", None), score(economic_buyer=0, champion=0), [score()], RULES
    )
    assert ids(flags) == [
        "no_economic_buyer",
        "no_next_step",
        "champion_quiet",
        "score_dropped",
    ]


def test_risk_rules_is_frozen():
    assert isinstance(RULES, RiskRules)
    with pytest.raises(ValidationError):
        RULES.total_drop_points = 1  # type: ignore[misc]


# Golden calls: at most one false flag across the scripted calls that exist.
def test_golden_calls_false_flags_at_most_one():
    rubric = load_rubric(ROOT / "config" / "rubrics" / "meddicc.toml")
    scripts = sorted((ROOT / "tests" / "fixtures" / "calls").glob("*.script.txt"))
    assert scripts
    false_flags = 0
    for path in scripts:
        lines = [ln for ln in path.read_text().splitlines() if ln and not ln.startswith("#")]
        text = " ".join(ln.split(":", 1)[-1].strip() for ln in lines)
        t = Transcript(segments=[Segment(start=0, end=1, text=text)])
        # A healthy scripted deal: on its stage, next step booked, no earlier call.
        false_flags += len(risk_flags(deal(), rules_score(rubric, t), [], RULES))
    assert false_flags <= 1
