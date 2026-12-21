from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from frisco.domain.nudge import (
    NudgeDeal,
    NudgeLead,
    NudgeRules,
    load_nudge_rules,
    nudge_findings,
)

ROOT = Path(__file__).resolve().parents[2]
RULES = load_nudge_rules(ROOT / "config" / "nudge.toml")
NOW = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
TODAY = NOW.date()


def lead(**kw) -> NudgeLead:
    base = dict(lead_id="l1", owner="ana", created_at=NOW - timedelta(minutes=5), inbound=True)
    return NudgeLead(**{**base, **kw})


def deal(**kw) -> NudgeDeal:
    base = dict(
        deal_id="d1",
        owner="ana",
        stage="qualifiedtobuy",
        next_step_date=date(2026, 12, 28),
        stated_date=None,
        economic_buyer_heard=True,
    )
    return NudgeDeal(**{**base, **kw})


def kinds(result, owner="ana"):
    return [(f.kind, f.record_id) for f in result.get(owner, [])]


def test_rules_load_defaults():
    assert RULES.first_reply_minutes == 30
    assert RULES.untouched_days == 14


def test_bad_config_is_one_value_error(tmp_path):
    p = tmp_path / "nudge.toml"
    p.write_text("[leads]\nfirst_reply_minutes = 0\n")
    with pytest.raises(ValueError, match="nudge.toml"):
        load_nudge_rules(p)


def test_empty_case():
    assert nudge_findings([], [], RULES, NOW) == {}


def test_healthy_records_have_no_findings():
    assert nudge_findings([lead()], [deal()], RULES, NOW) == {}


def test_unanswered_inbound_lead():
    old = lead(created_at=NOW - timedelta(minutes=31))
    assert kinds(nudge_findings([old], [], RULES, NOW)) == [("lead_unanswered", "l1")]


def test_lead_within_window_or_replied_or_outbound_is_quiet():
    inside = lead(created_at=NOW - timedelta(minutes=30))
    replied = lead(created_at=NOW - timedelta(hours=5), first_reply_at=NOW - timedelta(hours=4))
    outbound = lead(created_at=NOW - timedelta(hours=5), inbound=False)
    assert nudge_findings([inside, replied, outbound], [], RULES, NOW) == {}


def test_good_fit_lead_untouched_14_days():
    stale = lead(
        inbound=False,
        good_fit=True,
        created_at=NOW - timedelta(days=30),
        last_touch_at=NOW - timedelta(days=15),
    )
    assert kinds(nudge_findings([stale], [], RULES, NOW)) == [("lead_untouched", "l1")]


def test_untouched_uses_created_when_never_touched_and_skips_poor_fit():
    never = lead(inbound=False, good_fit=True, created_at=NOW - timedelta(days=20))
    poor = lead(lead_id="l2", inbound=False, good_fit=False, created_at=NOW - timedelta(days=20))
    recent = lead(
        lead_id="l3",
        inbound=False,
        good_fit=True,
        created_at=NOW - timedelta(days=20),
        last_touch_at=NOW - timedelta(days=14),
    )
    assert kinds(nudge_findings([never, poor, recent], [], RULES, NOW)) == [
        ("lead_untouched", "l1")
    ]


def test_deal_with_no_next_step():
    assert kinds(nudge_findings([], [deal(next_step_date=None)], RULES, NOW)) == [
        ("deal_no_next_step", "d1")
    ]


def test_deal_stated_date_passed():
    got = nudge_findings([], [deal(stated_date=date(2026, 12, 20))], RULES, NOW)
    assert kinds(got) == [("deal_date_passed", "d1")]
    assert nudge_findings([], [deal(stated_date=TODAY)], RULES, NOW) == {}


def test_later_stage_deal_without_economic_buyer():
    late = deal(stage="contractsent", economic_buyer_heard=False)
    assert kinds(nudge_findings([], [late], RULES, NOW)) == [("deal_no_economic_buyer", "d1")]


def test_early_stage_and_unknown_stage_skip_economic_buyer():
    early = deal(stage="qualifiedtobuy", economic_buyer_heard=False)
    odd = deal(deal_id="d2", stage="custom", economic_buyer_heard=False)
    assert nudge_findings([], [early, odd], RULES, NOW) == {}


def test_closed_deals_are_skipped():
    closed = deal(stage="closedwon", next_step_date=None, economic_buyer_heard=False)
    assert nudge_findings([], [closed], RULES, NOW) == {}


def test_grouped_by_owner_in_input_order():
    got = nudge_findings(
        [lead(owner="bo", created_at=NOW - timedelta(hours=1))],
        [deal(next_step_date=None)],
        RULES,
        NOW,
    )
    assert sorted(got) == ["ana", "bo"]


def test_naive_timestamps_rejected():
    with pytest.raises(ValueError):
        lead(created_at=datetime(2026, 12, 21, 8, 0))


def test_findings_carry_ids_only():
    f = nudge_findings([lead(created_at=NOW - timedelta(hours=1))], [], RULES, NOW)["ana"][0]
    assert set(type(f).model_fields) == {"kind", "record_type", "record_id", "reason"}


def test_rules_model_validates_stage():
    with pytest.raises(ValueError):
        NudgeRules(
            first_reply_minutes=30,
            untouched_days=14,
            economic_buyer_from_stage="x",
            stages=["a"],
        )
