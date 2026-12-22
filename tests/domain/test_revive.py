"""Closed-lost revival rules (GH-311): which lost deals are due, and why. No I/O."""

from datetime import date
from pathlib import Path

import pytest

from frisco.domain.openings import Opening, Release, ReleaseConfig
from frisco.domain.revive import (
    DealCall,
    LostDeal,
    ReviveRules,
    condition_key,
    due_revivals,
    load_revive_rules,
)

ROOT = Path(__file__).resolve().parents[2]
TODAY = date(2027, 1, 10)
CALL = date(2026, 12, 1)
RULES = ReviveRules()
RELEASES = ReleaseConfig(
    releases=[
        Release(name="Scenario Planner", shipped=date(2026, 12, 20)),
        Release(name="SSO", shipped=date(2026, 11, 1)),  # shipped before the call
        Release(name="Audit Log"),  # not shipped
        Release(name="Future Thing", shipped=date(2027, 2, 1)),  # ships after today
    ]
)


def revisit(quote="come back in January", **kw) -> Opening:
    return Opening(kind="revisit", quote=quote, **kw)


def deal(*calls: DealCall, deal_id="d1", closed_lost=True) -> LostDeal:
    return LostDeal(deal_id=deal_id, closed_lost=closed_lost, calls=list(calls))


def call(*openings: Opening, on=CALL) -> DealCall:
    return DealCall(call_date=on, openings=list(openings))


def run(deals, sent=frozenset(), today=TODAY, rules=RULES):
    return due_revivals(deals, RELEASES, sent, today, rules)


def test_empty_inputs_return_nothing():
    assert run([]) == []
    assert run([deal()]) == []
    assert run([deal(call())]) == []


def test_settings_file_loads_and_defaults_to_14():
    assert load_revive_rules(ROOT / "config" / "revive.toml").lead_days == 14
    assert ReviveRules().lead_days == 14


def test_bad_lead_days_is_rejected():
    with pytest.raises(ValueError):
        ReviveRules(lead_days=-1)


@pytest.mark.parametrize(
    ("stated", "due"),
    [
        (date(2027, 1, 24), True),  # exactly lead_days away: due
        (date(2027, 1, 25), False),  # one day beyond the window
        (date(2027, 1, 10), True),  # today
        (date(2027, 1, 9), True),  # already passed
    ],
)
def test_date_boundaries(stated, due):
    got = run([deal(call(revisit(date=stated.isoformat())))])
    assert bool(got) is due


def test_date_revival_carries_deal_quote_call_date_and_change():
    (r,) = run([deal(call(revisit("after the board meeting Jan 20", date="2027-01-20")))])
    assert (r.deal_id, r.quote, r.call_date) == ("d1", "after the board meeting Jan 20", CALL)
    assert "2027-01-20" in r.what_changed


def test_lead_days_setting_is_used():
    o = revisit(date="2027-01-24")
    assert run([deal(call(o))], rules=ReviveRules(lead_days=3)) == []
    assert run([deal(call(o))], rules=ReviveRules(lead_days=14))


def test_feature_shipped_after_the_call_is_due():
    (r,) = run([deal(call(revisit(feature="Scenario Planner")))])
    assert "Scenario Planner" in r.what_changed


@pytest.mark.parametrize("feature", ["SSO", "Audit Log", "Future Thing", "Unknown"])
def test_feature_not_shipped_after_call_and_by_today_is_not_due(feature):
    assert run([deal(call(revisit(feature=feature)))]) == []


def test_feature_shipped_on_call_day_is_not_after_the_call():
    d = date(2026, 12, 20)
    assert run([deal(call(revisit(feature="Scenario Planner"), on=d))]) == []
    assert run([deal(call(revisit(feature="Scenario Planner"), on=date(2026, 12, 19)))])


def test_feature_shipped_today_is_due():
    assert run([deal(call(revisit(feature="Future Thing")))], today=date(2027, 2, 1))


def test_revisit_without_trigger_is_never_due():
    assert run([deal(call(revisit()))]) == []


def test_date_and_feature_make_one_revival_naming_both():
    (r,) = run([deal(call(revisit(date="2027-01-10", feature="Scenario Planner")))])
    assert "2027-01-10" in r.what_changed
    assert "Scenario Planner" in r.what_changed


def test_other_kinds_are_not_revivals():
    for kind in ("expansion", "referral"):
        assert run([deal(call(Opening(kind=kind, quote="our finance team too")))]) == []


def test_deal_no_longer_closed_lost_is_skipped():
    assert run([deal(call(revisit(date="2027-01-10")), closed_lost=False)]) == []


def test_condition_already_sent_is_skipped_but_others_still_due():
    a = revisit("alpha", date="2027-01-10")
    b = revisit("beta", feature="Scenario Planner")
    sent = frozenset({condition_key("d1", CALL, a)})
    got = run([deal(call(a, b))], sent=sent)
    assert [r.quote for r in got] == ["beta"]


def test_sent_key_is_per_deal_and_call_date():
    a = revisit("alpha", date="2027-01-10")
    sent = frozenset({condition_key("d1", CALL, a)})
    assert run([deal(call(a), deal_id="d2")], sent=sent)
    assert run([deal(call(a, on=date(2026, 12, 2)))], sent=sent)


DNC = Opening(kind="do_not_contact", quote="please stop contacting me")


def test_do_not_contact_on_the_same_call_blocks_the_deal():
    assert run([deal(call(revisit(date="2027-01-10"), DNC))]) == []


def test_do_not_contact_on_an_older_call_blocks_a_newer_revisit():
    old, new = call(DNC, on=date(2026, 11, 1)), call(revisit(date="2027-01-10"), on=CALL)
    assert run([deal(old, new)]) == []


def test_do_not_contact_on_a_newer_call_blocks_an_older_revisit():
    old, new = call(revisit(date="2027-01-10"), on=date(2026, 11, 1)), call(DNC, on=CALL)
    assert run([deal(old, new)]) == []


def test_do_not_contact_blocks_only_its_own_deal():
    got = run([deal(call(DNC), deal_id="d1"), deal(call(revisit(date="2027-01-10")), deal_id="d2")])
    assert [r.deal_id for r in got] == ["d2"]


def test_output_order_is_deal_then_call_then_opening_order():
    d1 = deal(call(revisit("b", date="2027-01-10"), on=date(2026, 12, 5)), deal_id="d1")
    d2 = deal(call(revisit("a", date="2027-01-10")), deal_id="d2")
    assert [r.quote for r in run([d1, d2])] == ["b", "a"]


def test_condition_key_hides_the_quote_and_ignores_case_and_spacing():
    k = condition_key("d1", CALL, revisit("Come  Back in January"))
    assert "January" not in k
    assert k == condition_key("d1", CALL, revisit("come back in january"))
