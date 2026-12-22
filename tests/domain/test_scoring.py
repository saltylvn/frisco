import json
import re
import tomllib
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from frisco.domain import (
    ALLOWED_DEAL_FIELDS,
    LETTER_KEYS,
    MEDDICC_FIELDS,
    CallScore,
    LetterScore,
    Rubric,
    Segment,
    Transcript,
    flag_unverified,
    load_rubric,
    parse_call_score,
    proposal_diff,
    rules_score,
    verify_quote,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "calls"
RUBRIC_PATH = Path(__file__).resolve().parents[2] / "config" / "rubrics" / "meddicc.toml"


MEDDICC_ONE = {f: "1" for f in MEDDICC_FIELDS}  # current deal values matching valid_payload


def letter(score: int = 1, quote: str = "q", gap: str = "") -> dict:
    return {"evidence_quote": quote, "score": score, "gap": gap}


def valid_payload() -> dict:
    return {
        "letters": {k: letter() for k in LETTER_KEYS},
        "next_steps": ["Send pricing"],
        "suggested_stage": "qualifiedtobuy",
    }


def transcript(text: str) -> Transcript:
    return Transcript(segments=[Segment(start=0, end=1, text=text)])


# rubric
def test_rubric_loads_with_seven_letters():
    r = load_rubric(RUBRIC_PATH)
    assert r.name == "MEDDICC"
    assert [x.key for x in r.letters] == list(LETTER_KEYS)
    assert len(r.letters) == 7
    assert all(x.description and x.keywords for x in r.letters)


def test_rubric_uses_stdlib_toml_only():
    assert tomllib.loads(RUBRIC_PATH.read_text())["name"] == "MEDDICC"


def test_rubric_rejects_letter_without_keywords():
    with pytest.raises(ValidationError):
        Rubric.model_validate(
            {
                "name": "x",
                "letters": [{"key": "a", "name": "A", "description": "d", "keywords": []}],
            }
        )


# schema
def test_valid_score_parses():
    s = CallScore.model_validate(valid_payload())
    assert s.letters["metrics"].score == 1
    assert not s.letters["metrics"].needs_review


def test_bad_json_rejected():
    with pytest.raises(ValidationError):
        CallScore.model_validate_json("{not json")


def test_missing_letter_rejected():
    p = valid_payload()
    del p["letters"]["champion"]
    with pytest.raises(ValidationError):
        CallScore.model_validate(p)


def test_unknown_letter_rejected():
    p = valid_payload()
    p["letters"]["bant_need"] = letter()
    with pytest.raises(ValidationError):
        CallScore.model_validate(p)


@pytest.mark.parametrize("bad", [-1, 4, 100])
def test_score_out_of_range_rejected(bad):
    p = valid_payload()
    p["letters"]["metrics"]["score"] = bad
    with pytest.raises(ValidationError):
        CallScore.model_validate_json(json.dumps(p))


# verify quotes
def test_failed_quote_marked_needs_review():
    s = CallScore.model_validate(valid_payload())
    s.letters["metrics"] = LetterScore(evidence_quote="we save forty percent", score=3)
    s.letters["champion"] = LetterScore(evidence_quote="made up words", score=2)
    out = flag_unverified(s, transcript("yes we save forty percent a year"))
    assert not out.letters["metrics"].needs_review
    assert out.letters["champion"].needs_review


def test_blank_quote_with_zero_score_is_not_flagged():
    p = valid_payload()
    p["letters"]["metrics"] = letter(score=0, quote="", gap="never discussed")
    out = flag_unverified(CallScore.model_validate(p), transcript("hello"))
    assert not out.letters["metrics"].needs_review


def test_flag_does_not_mutate_input():
    s = CallScore.model_validate(valid_payload())
    flag_unverified(s, transcript("nothing"))
    assert not s.letters["metrics"].needs_review


# rules scorer
def test_rules_scorer_is_schema_valid_with_keywords():
    t = transcript("Our budget needs the CFO to approve. The problem is manual and slow.")
    s = rules_score(load_rubric(RUBRIC_PATH), t)
    CallScore.model_validate(s.model_dump())
    assert s.letters["economic_buyer"].score > 0
    assert s.letters["identify_pain"].score > 0
    assert s.letters["economic_buyer"].evidence_quote
    assert not s.letters["economic_buyer"].needs_review
    assert s.letters["competition"].score == 0
    assert s.letters["competition"].gap


def test_rules_scorer_empty_transcript_all_zero():
    s = rules_score(load_rubric(RUBRIC_PATH), Transcript(segments=[]))
    assert {x.score for x in s.letters.values()} == {0}


# proposal diff
def test_diff_no_change_is_empty():
    s = CallScore.model_validate(valid_payload())
    current = {"dealstage": "qualifiedtobuy", "next_step": "Send pricing", **MEDDICC_ONE}
    assert proposal_diff(current, s) == {}


def test_diff_returns_only_changes():
    s = CallScore.model_validate(valid_payload())
    current = {"dealstage": "appointmentscheduled", "next_step": "Send pricing", **MEDDICC_ONE}
    out = proposal_diff(current, s)
    assert out == {"dealstage": "qualifiedtobuy"}


def test_diff_only_allow_listed_fields():
    s = CallScore.model_validate(valid_payload())
    out = proposal_diff({"amount": "5", "hubspot_owner_id": "9"}, s)
    assert set(out) <= set(ALLOWED_DEAL_FIELDS)
    assert "amount" not in out and "hubspot_owner_id" not in out


# stated dates and summary
def test_date_without_quote_rejected():
    p = valid_payload() | {"next_step_date": "2026-06-11"}
    with pytest.raises(ValidationError):
        CallScore.model_validate(p)
    p = valid_payload() | {"close_date": "2026-08-31", "field_quotes": {"next_step_date": "x"}}
    with pytest.raises(ValidationError):
        CallScore.model_validate(p)


def test_date_with_quote_accepted_and_dates_optional():
    assert CallScore.model_validate(valid_payload()).next_step_date == ""
    p = valid_payload() | {
        "next_step_date": "2026-06-11",
        "close_date": "2026-08-31",
        "field_quotes": {"next_step_date": "tomorrow", "closedate": "end of August"},
    }
    assert CallScore.model_validate(p).close_date == "2026-08-31"


def test_summary_is_three_to_five_bullets_under_600_chars():
    assert CallScore.model_validate(valid_payload()).summary == []
    ok = ["a", "b", "c"]
    assert CallScore.model_validate(valid_payload() | {"summary": ok}).summary == ok
    for bad in (["a", "b"], list("abcdef"), ["a", "b", " "], ["x" * 200] * 3):
        with pytest.raises(ValidationError):
            CallScore.model_validate(valid_payload() | {"summary": bad})


def test_unverified_date_is_dropped():
    p = valid_payload() | {
        "next_step_date": "2026-06-11",
        "close_date": "2026-08-31",
        "field_quotes": {"next_step_date": "send it tomorrow", "closedate": "made up words"},
    }
    out = flag_unverified(CallScore.model_validate(p), transcript("I will send it tomorrow."))
    assert out.next_step_date == "2026-06-11"
    assert out.close_date == ""
    assert "closedate" not in out.field_quotes


def test_rules_scorer_fills_dates_only_with_a_call_date():
    rubric = load_rubric(RUBRIC_PATH)
    t = transcript("I'll send the plan by Friday. We have to decide by the end of August.")
    assert rules_score(rubric, t).next_step_date == ""
    s = rules_score(rubric, t, call_date=date(2026, 6, 10))
    assert (s.next_step_date, s.close_date) == ("2026-06-12", "2026-08-31")
    assert flag_unverified(s, t).close_date == "2026-08-31"


def test_rules_scorer_ignores_ambiguous_dates():
    rubric = load_rubric(RUBRIC_PATH)
    t = transcript("I'll send the plan next Friday. We decide soon.")
    s = rules_score(rubric, t, call_date=date(2026, 6, 10))
    assert (s.next_step_date, s.close_date) == ("", "")


def test_golden_call_1_expected_next_step_date():
    expected = (FIXTURES / "golden-call-1.expected.md").read_text()
    call = date.fromisoformat(re.search(r"^Call date: (\S+)", expected, re.M)[1])
    want = re.search(r"^Next-step date: (\S+)\nQuote[^:]*: (.+)\n", expected, re.M)
    script = (FIXTURES / "golden-call-1.script.txt").read_text()
    spoken = [
        ln.split(": ", 1)[1] for ln in script.splitlines() if ln.startswith(("rep:", "prospect:"))
    ]
    s = rules_score(load_rubric(RUBRIC_PATH), transcript(" ".join(spoken)), call_date=call)
    assert s.next_step_date == want[1]
    assert s.field_quotes["next_step_date"] == want[2].rstrip(".")


# commitments
CLEAR = "I'll send a pilot plan tomorrow."
VAGUE = "Will do."


def _golden_spoken() -> str:
    script = (FIXTURES / "golden-call-1.script.txt").read_text()
    return " ".join(
        ln.split(": ", 1)[1] for ln in script.splitlines() if ln.startswith(("rep:", "prospect:"))
    )


def test_commitments_default_empty_and_schema_rejects_bad_shapes():
    assert CallScore.model_validate(valid_payload()).commitments == []
    ok = CallScore.model_validate(valid_payload() | {"commitments": [CLEAR]})
    assert ok.commitments == [CLEAR]
    for bad in ([" "], [""], [1], "send it", [CLEAR] * 11):
        with pytest.raises(ValidationError):
            CallScore.model_validate(valid_payload() | {"commitments": bad})


def test_unverified_commitment_is_dropped():
    p = valid_payload() | {"commitments": [CLEAR, "I'll give you a ten percent discount."]}
    out = flag_unverified(CallScore.model_validate(p), transcript(_golden_spoken()))
    assert out.commitments == [CLEAR]


def test_golden_call_vague_statement_does_not_count():
    expected = (FIXTURES / "golden-call-1.expected.md").read_text()
    assert CLEAR in expected and VAGUE in expected
    spoken = _golden_spoken()
    assert CLEAR in spoken and VAGUE in spoken  # both verbatim: only the vague one is dropped
    p = valid_payload() | {"commitments": [VAGUE, CLEAR]}
    assert flag_unverified(CallScore.model_validate(p), spoken).commitments == [CLEAR]


@pytest.mark.parametrize(
    "hedged", ["Maybe I'll send the plan tomorrow.", "We'll try to have it by Friday, hopefully."]
)
def test_hedged_commitment_does_not_count(hedged):
    p = valid_payload() | {"commitments": [hedged]}
    assert flag_unverified(CallScore.model_validate(p), transcript(hedged)).commitments == []


def test_duplicate_commitments_collapse():
    p = valid_payload() | {"commitments": [CLEAR, CLEAR]}
    assert flag_unverified(CallScore.model_validate(p), transcript(CLEAR)).commitments == [CLEAR]


def test_rules_fallback_returns_no_commitments():
    rubric = load_rubric(RUBRIC_PATH)
    t = transcript(_golden_spoken())
    assert rules_score(rubric, t, call_date=date(2026, 6, 10)).commitments == []


# review round 1: speaker check and hedge word boundaries
def _two_party() -> Transcript:
    from frisco.domain import Speaker

    return Transcript(
        segments=[
            Segment(start=0, end=1, text=CLEAR, speaker=Speaker.REP),
            Segment(
                start=1,
                end=2,
                text="We will sign the contract on Friday.",
                speaker=Speaker.PROSPECT,
            ),
        ]
    )


def test_prospect_line_is_not_a_rep_commitment():
    prospect_line = "We will sign the contract on Friday."
    p = valid_payload() | {"commitments": [CLEAR, prospect_line]}
    out = flag_unverified(CallScore.model_validate(p), _two_party())
    assert out.commitments == [CLEAR]


def test_unlabelled_transcript_still_verifies_whole_text():
    p = valid_payload() | {"commitments": [CLEAR]}
    assert flag_unverified(CallScore.model_validate(p), transcript(CLEAR)).commitments == [CLEAR]


def test_hedge_matches_whole_words_only():
    kept = "We'll extend the pilot in your country to twenty seats."
    p = valid_payload() | {"commitments": [kept]}
    assert flag_unverified(CallScore.model_validate(p), transcript(kept)).commitments == [kept]


@pytest.mark.parametrize(
    "hedged",
    ["Well, we’ll see about the pilot plan on Friday.", "We'll try to ship the plan Friday."],
)
def test_curly_apostrophe_hedge_counts(hedged):
    p = valid_payload() | {"commitments": [hedged]}
    assert flag_unverified(CallScore.model_validate(p), transcript(hedged)).commitments == []


# mentions (GH-293)
COMPETITORS_PATH = Path(__file__).resolve().parents[2] / "config" / "competitors.toml"
NAMED = "We're also looking at Northgate Analytics, but their reporting is clumsy for our planners."
ALIAS = "NGA is the other name on the list, and the board likes the brand."
PRICE = "Honestly your price is too high for what we budgeted this year."
REP_SAID = "We beat Northgate on accuracy in the last benchmark."


def _call2() -> Transcript:
    from frisco.domain import Speaker

    script = (FIXTURES / "golden-call-2.script.txt").read_text()
    segs = []
    for i, ln in enumerate(x for x in script.splitlines() if x.startswith(("rep:", "prospect:"))):
        who, text = ln.split(": ", 1)
        segs.append(Segment(start=i, end=i + 1, text=text, speaker=Speaker(who.rstrip(":"))))
    return Transcript(segments=segs)


def _mention(**kw) -> dict:
    return {"kind": "competitor", "name": "Northgate Analytics", "quote": NAMED} | kw


def _flag(mentions: list[dict], t: Transcript | str | None = None, cfg=True) -> list:
    from frisco.domain import load_competitors

    score = CallScore.model_validate(valid_payload() | {"mentions": mentions})
    out = flag_unverified(score, t or _call2(), load_competitors(COMPETITORS_PATH) if cfg else None)
    return out.mentions


def test_mentions_default_empty_and_schema_rejects_bad_shapes():
    assert CallScore.model_validate(valid_payload()).mentions == []
    bad = [
        {"kind": "competitor", "quote": NAMED},  # no name
        {"kind": "competitor", "name": "X", "type": "price", "quote": NAMED},
        {"kind": "objection", "quote": PRICE},  # no type
        {"kind": "objection", "type": "weather", "quote": PRICE},
        {"kind": "objection", "type": "price", "name": "X", "quote": PRICE},
        {"kind": "objection", "type": "price", "quote": " "},
        {"kind": "other", "quote": PRICE},
    ]
    for m in bad:
        with pytest.raises(ValidationError):
            CallScore.model_validate(valid_payload() | {"mentions": [m]})


def test_golden_call_2_expected_quotes_are_in_the_script():
    expected = (FIXTURES / "golden-call-2.expected.md").read_text()
    spoken = _call2().text
    for q in (NAMED, ALIAS, PRICE, REP_SAID):
        assert q in expected and q in spoken


def test_prospect_mentions_are_kept_with_speaker():
    from frisco.domain import Speaker

    got = _flag(
        [
            _mention(),
            _mention(name="NGA", quote=ALIAS),
            {"kind": "objection", "type": "price", "quote": PRICE},
        ]
    )
    assert [(m.kind, m.name, m.type) for m in got] == [
        ("competitor", "Northgate Analytics", None),
        ("competitor", "Northgate Analytics", None),  # alias stored under the configured name
        ("objection", "", "price"),
    ]
    assert {m.speaker for m in got} == {Speaker.PROSPECT}


def test_rep_spoken_competitor_mention_is_dropped():
    got = _flag([_mention(quote=REP_SAID), _mention()])
    assert [m.quote for m in got] == [NAMED]


def test_unverified_quote_is_dropped():
    assert _flag([_mention(quote="We are also looking at Northgate Analytics.")]) == []


def test_unknown_competitor_name_needs_to_be_inside_its_quote():
    assert _flag([_mention(name="Zenith")]) == []  # not configured, not in the quote
    q = "We also talked to Zenith Forecasting last week."
    t = transcript(q)
    got = _flag([_mention(name="Zenith Forecasting", quote=q)], t)
    assert [m.name for m in got] == ["Zenith Forecasting"]
    assert got[0].speaker is None  # no labels: speaker unknown
    assert _flag([_mention(name="Zenith Forecasting", quote=q)], t, cfg=False)


def test_configured_name_not_in_its_quote_is_dropped():
    # The model may pin a configured name on a quote that never names it ("price is too high").
    assert _flag([_mention(quote=PRICE)]) == []
    assert _flag([_mention(name="NGA", quote=PRICE)]) == []


def test_alias_in_quote_maps_to_the_configured_name():
    got = _flag([_mention(name="Northgate Analytics", quote=ALIAS)])
    assert [m.name for m in got] == ["Northgate Analytics"]


def test_competitor_name_matches_on_word_boundaries():
    q = "Our Angara rollout is the priority."  # "nga" sits inside "Angara"
    assert _flag([_mention(name="Nga", quote=q)], transcript(q), cfg=False) == []


def test_curly_apostrophe_in_name_and_quote():
    q = "We’re comparing you with O’Neil Forecasting."
    got = _flag([_mention(name="O'Neil Forecasting", quote=q)], transcript(q))
    assert len(got) == 1


def test_duplicate_mentions_collapse():
    assert len(_flag([_mention(), _mention(name="Northgate")])) == 1


def test_rules_fallback_finds_configured_names_in_buyer_sentences_only():
    from frisco.domain import load_competitors

    cfg = load_competitors(COMPETITORS_PATH)
    got = rules_score(load_rubric(RUBRIC_PATH), _call2(), competitors=cfg).mentions
    assert [(m.name, m.speaker.value) for m in got] == [
        ("Northgate Analytics", "prospect"),
        ("Northgate Analytics", "prospect"),
    ]
    assert all(verify_quote(m.quote, _call2()) for m in got)
    assert all("beat" not in m.quote for m in got)  # the rep's line is not buyer evidence
    assert rules_score(load_rubric(RUBRIC_PATH), _call2()).mentions == []


def test_competitors_config_loads():
    from frisco.domain import load_competitors

    cfg = load_competitors(COMPETITORS_PATH)
    assert cfg.canonical("nga") == "Northgate Analytics"
    assert cfg.find_in("Is Northgate cheaper?") == ["Northgate Analytics"]


def _raw(**extra) -> dict:
    letters = {k: {"evidence_quote": "q", "score": 1} for k in LETTER_KEYS}
    return {"letters": letters, **extra}


def _comp(i: int) -> dict:
    return {"kind": "competitor", "name": f"Rival{i}", "quote": f"we use Rival{i}"}


def test_parse_trims_mentions_to_the_cap_keeping_the_first():
    score, dropped = parse_call_score(_raw(mentions=[_comp(i) for i in range(21)]))
    assert [m.name for m in score.mentions] == [f"Rival{i}" for i in range(20)]
    assert dropped == {"mentions": 1}


def test_parse_trims_commitments_to_the_cap_keeping_the_first():
    score, dropped = parse_call_score(
        _raw(commitments=[f"we will ship thing {i}" for i in range(11)])
    )
    assert score.commitments == [f"we will ship thing {i}" for i in range(10)]
    assert dropped == {"commitments": 1}


def test_parse_drops_an_objection_with_a_name_and_keeps_the_rest():
    bad = {"kind": "objection", "type": "price", "name": "Rival", "quote": "too dear"}
    score, dropped = parse_call_score(_raw(mentions=[_comp(1), bad, _comp(2)]))
    assert [m.name for m in score.mentions] == ["Rival1", "Rival2"]
    assert set(score.letters) == set(LETTER_KEYS)
    assert dropped == {"mentions": 1}


def test_parse_drops_non_dict_mentions_and_blank_commitments():
    score, dropped = parse_call_score(_raw(mentions=["x", 3, None], commitments=["  ", 5]))
    assert score.mentions == [] and score.commitments == []
    assert dropped == {"mentions": 3, "commitments": 2}


def test_parse_clean_reply_drops_nothing_and_does_not_mutate_input():
    raw = _raw(mentions=[_comp(1)])
    _, dropped = parse_call_score(raw)
    assert dropped == {} and len(raw["mentions"]) == 1


@pytest.mark.parametrize("raw", [[], "x", {"letters": {}}, _raw(summary=["only one"])])
def test_parse_still_fails_on_a_bad_required_field(raw):
    with pytest.raises(ValidationError):
        parse_call_score(raw)
