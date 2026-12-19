import json
import tomllib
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
    proposal_diff,
    rules_score,
)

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
