"""Openings in the call score (GH-310): schema, verification, triggers, drop-and-trim."""

from datetime import date
from pathlib import Path

import pytest

from frisco.domain import (
    LETTER_KEYS,
    CallScore,
    Segment,
    Speaker,
    Transcript,
    flag_unverified,
    load_releases,
    load_rubric,
    parse_call_score,
    rules_score,
)

ROOT = Path(__file__).resolve().parents[2]
RELEASES = load_releases(ROOT / "config" / "releases.toml")
CALL_DATE = date(2026, 12, 1)

DATED = "Come back to us on January 15 and we can restart the review."
VAGUE = "Maybe next year we will have the budget to look again."
FEATURE = "If you ship Scenario Planning we would take another look."
EXPAND = "Our finance team has the same forecasting problem."
REFER = "A partner of ours, Harbor Freight Co, struggles with this too."
DNC = "Please do not contact me again about this."
REP_SAID = "Call me back on January 15 if you want to talk about it."


def _call() -> Transcript:
    lines = [
        (Speaker.REP, "Thanks for the time today."),
        (Speaker.PROSPECT, DATED),
        (Speaker.PROSPECT, VAGUE),
        (Speaker.PROSPECT, FEATURE),
        (Speaker.PROSPECT, EXPAND),
        (Speaker.PROSPECT, REFER),
        (Speaker.PROSPECT, DNC),
        (Speaker.REP, REP_SAID),
    ]
    return Transcript(
        segments=[Segment(start=i, end=i + 1, text=t, speaker=s) for i, (s, t) in enumerate(lines)]
    )


def _payload() -> dict:
    return {"letters": {k: {"evidence_quote": "q", "score": 1} for k in LETTER_KEYS}}


def _opening(kind: str, quote: str, **kw) -> dict:
    return {"kind": kind, "quote": quote} | kw


def _flag(openings: list[dict], call_date: date | None = CALL_DATE, releases=RELEASES) -> list:
    score = CallScore.model_validate(_payload() | {"openings": openings})
    return flag_unverified(score, _call(), call_date=call_date, releases=releases).openings


def test_releases_config_loads_names_aliases_and_optional_shipped_date():
    assert [r.name for r in RELEASES.releases] == ["Scenario Planner", "SSO"]
    assert RELEASES.releases[0].aliases and RELEASES.releases[0].shipped is None


def test_openings_default_empty_and_schema_rejects_bad_shapes():
    assert CallScore.model_validate(_payload()).openings == []
    for bad in (
        _opening("maybe", DATED),  # unknown kind
        _opening("revisit", "  "),  # blank quote
        _opening("revisit", DATED, date="next Friday"),  # not an ISO date
    ):
        with pytest.raises(ValueError):
            CallScore.model_validate(_payload() | {"openings": [bad]})


def test_stated_date_is_resolved_from_the_call_date():
    (got,) = _flag([_opening("revisit", DATED)])
    assert got.date == "2027-01-15" and got.feature == "" and got.quote == DATED


def test_vague_quote_keeps_no_date_even_if_the_model_sends_one():
    (got,) = _flag([_opening("revisit", VAGUE, date="2027-12-01")])
    assert got.date == "" and got.quote == VAGUE
    (got,) = _flag([_opening("revisit", DATED)], call_date=None)
    assert got.date == ""


def test_named_feature_is_kept_only_when_the_name_is_in_the_quote():
    (got,) = _flag([_opening("revisit", FEATURE, feature="Scenario Planner")])
    assert got.feature == "Scenario Planner" and got.date == ""
    (got,) = _flag([_opening("revisit", VAGUE, feature="SSO")])
    assert got.feature == ""  # the model named a feature the buyer did not
    (got,) = _flag([_opening("revisit", FEATURE)], releases=None)
    assert got.feature == ""


def test_rep_spoken_opening_is_dropped():
    assert _flag([_opening("revisit", REP_SAID)]) == []


def test_unverified_quote_is_dropped():
    assert _flag([_opening("referral", "Talk to our CEO about it.")]) == []


def test_do_not_contact_expansion_and_referral_keep_quotes_and_no_trigger():
    got = _flag(
        [
            _opening("do_not_contact", DNC),
            _opening("expansion", EXPAND, feature="SSO"),
            _opening("referral", REFER),
        ]
    )
    assert [o.kind for o in got] == ["do_not_contact", "expansion", "referral"]
    assert all(o.date == "" and o.feature == "" for o in got)


def test_duplicate_openings_collapse():
    assert len(_flag([_opening("revisit", DATED), _opening("revisit", DATED)])) == 1


def test_parse_drops_a_bad_opening_and_keeps_the_rest_and_the_score():
    bad = [_opening("nope", "x"), "x", 3, _opening("revisit", " ")]
    raw = _payload() | {"openings": [_opening("revisit", DATED), *bad, _opening("referral", REFER)]}
    score, dropped = parse_call_score(raw)
    assert [o.kind for o in score.openings] == ["revisit", "referral"]
    assert set(score.letters) == set(LETTER_KEYS)
    assert dropped == {"openings": 4}


def test_parse_trims_openings_to_the_cap_keeping_the_first():
    raw = _payload() | {"openings": [_opening("revisit", f"quote {i}") for i in range(11)]}
    score, dropped = parse_call_score(raw)
    assert [o.quote for o in score.openings] == [f"quote {i}" for i in range(10)]
    assert dropped == {"openings": 1}


def test_rules_fallback_returns_no_openings():
    rubric = load_rubric(ROOT / "config" / "rubrics" / "meddicc.toml")
    assert rules_score(rubric, _call(), call_date=CALL_DATE).openings == []


def _flag_text(kind: str, quote: str, call_date: date = CALL_DATE) -> list:
    t = Transcript(segments=[Segment(start=0, end=1, text=quote, speaker=Speaker.PROSPECT)])
    score = CallScore.model_validate(_payload() | {"openings": [_opening(kind, quote)]})
    return flag_unverified(score, t, call_date=call_date, releases=RELEASES).openings


def test_parse_ignores_model_date_and_feature_so_no_opening_is_lost_to_them():
    items = [
        _opening("do_not_contact", DNC, date=None),
        _opening("revisit", DATED, date="January 15", feature=7),
    ]
    score, dropped = parse_call_score(_payload() | {"openings": items})
    assert [o.kind for o in score.openings] == ["do_not_contact", "revisit"]
    assert all(o.date == "" and o.feature == "" for o in score.openings) and dropped == {}


def test_quote_with_two_distinct_dates_gets_no_date():
    q = "We signed with Northgate on March 3, so come back at the end of June."
    (got,) = _flag_text("revisit", q)
    assert got.date == "" and got.quote == q


def test_dates_not_after_the_call_are_ignored_for_a_revisit():
    q = "We can't decide today, so come back on January 15."
    (got,) = _flag_text("revisit", q)
    assert got.date == "2027-01-15"
    (got,) = _flag_text("revisit", "Let's talk today.")
    assert got.date == ""


def test_trim_keeps_every_do_not_contact_then_fills_in_order():
    items = [_opening("revisit", f"quote {i}") for i in range(10)]
    items.append(_opening("do_not_contact", DNC))
    score, dropped = parse_call_score(_payload() | {"openings": items})
    assert [o.quote for o in score.openings] == [DNC, *(f"quote {i}" for i in range(9))]
    assert dropped == {"openings": 1}
