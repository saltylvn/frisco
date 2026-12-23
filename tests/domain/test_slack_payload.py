import json
import re

from frisco.domain import LETTER_KEYS, CallScore, LetterScore, Segment, Transcript
from frisco.domain.slack_payload import (
    BUTTON_ACTION_IDS,
    MAX_BLOCKS,
    MAX_BUTTON_TEXT,
    MAX_TEXT,
    build_approval_payload,
    evidenced_fields,
)

TEXT = "We will sign by Friday. Ping <!channel> now & then. The budget is approved for Q1."


def transcript(text: str = TEXT) -> Transcript:
    return Transcript(segments=[Segment(start=65, end=70, text=text)])


def score(quote: str = "The budget is approved for Q1", **kw) -> CallScore:
    letters = {k: LetterScore(evidence_quote="", score=0) for k in LETTER_KEYS}
    letters["metrics"] = LetterScore(evidence_quote=quote, score=2)
    return CallScore(letters=letters, **kw)


def build(sc, proposed, current=None, text=TEXT):
    evidence = evidenced_fields(sc, transcript(text), proposed)
    return build_approval_payload("c1", evidence, current or {})


def blocks_of(payload, kind):
    return [b for b in payload["blocks"] if b["type"] == kind]


def test_payload_has_the_diff_the_quote_and_three_buttons():
    p = build(score(), {"frisco_meddicc_metrics": "2"}, {"frisco_meddicc_metrics": "1"})
    section = blocks_of(p, "section")[0]["text"]["text"]
    assert "frisco_meddicc_metrics" in section
    assert "1" in section
    assert "2" in section
    context = json.dumps(blocks_of(p, "context"))
    assert "The budget is approved for Q1" in context
    assert "01:05" in context
    buttons = blocks_of(p, "actions")[0]["elements"]
    assert [b["text"]["text"] for b in buttons] == ["Approve", "Edit", "Reject"]
    assert [b["action_id"] for b in buttons] == list(BUTTON_ACTION_IDS)
    assert len(set(BUTTON_ACTION_IDS)) == 3
    assert {b["value"] for b in buttons} == {"c1"}  # only the call id travels in the value


def test_every_non_literal_string_is_escaped():
    sc = score(
        "Ping <!channel> now & then",
        next_steps=["Call <!here> & <b>Bob</b>"],
        field_quotes={"next_step": "We will sign by Friday"},
    )
    p = build(sc, {"frisco_meddicc_metrics": "2", "next_step": "Call <!here> & <b>Bob</b>"})
    dumped = json.dumps(p)
    for raw in ("<!channel>", "<!here>", "<b>"):
        assert raw not in dumped
    assert "&lt;!channel&gt;" in dumped
    assert "&amp;" in dumped
    odd = build(
        score(),
        {"frisco_meddicc_metrics": "2"},
        {"frisco_meddicc_metrics": "<!everyone> & >"},
    )
    assert "<!everyone>" not in json.dumps(odd)
    assert "&lt;!everyone&gt; &amp; &gt;" in json.dumps(odd)


def test_an_invented_quote_never_reaches_the_payload():
    invented = "We will triple the contract tomorrow"
    p = build(score(invented), {"frisco_meddicc_metrics": "2"})
    dumped = json.dumps(p)
    assert invented not in dumped
    assert "frisco_meddicc_metrics" not in dumped
    assert blocks_of(p, "actions") == []


def test_an_empty_proposal_says_nothing_to_propose_and_has_no_buttons():
    p = build(score(), {})
    assert "nothing to propose" in json.dumps(p).lower()
    assert blocks_of(p, "actions") == []
    assert p["blocks"]


def test_block_kit_limits_hold_for_a_huge_quote_and_old_value():
    big = "word " * 3000
    p = build(
        score(big),
        {"frisco_meddicc_metrics": "2"},
        {"frisco_meddicc_metrics": big},
        text=big,
    )
    assert len(p["blocks"]) <= MAX_BLOCKS
    assert all(len(t) <= MAX_TEXT for t in texts(p))
    buttons = blocks_of(p, "actions")[0]["elements"]
    assert all(len(b["text"]["text"]) <= MAX_BUTTON_TEXT for b in buttons)
    assert len({b["action_id"] for b in buttons}) == len(buttons)
    assert len(p["text"]) <= MAX_TEXT


BARE_AMP = re.compile(r"&(?!amp;|lt;|gt;)")


def texts(payload):
    out = []
    for b in payload["blocks"]:
        if b["type"] == "section":
            out.append(b["text"]["text"])
        if b["type"] == "context":
            out += [e["text"] for e in b["elements"]]
    return out


def test_escaped_text_stays_under_3000_and_never_splits_an_entity():
    amp = "&" * 900  # 5 characters each once escaped
    p = build(
        score(f"Budget {amp} approved"),
        {"frisco_meddicc_metrics": "&" * 400},
        {"frisco_meddicc_metrics": amp},
        text=f"Budget {amp} approved",
    )
    for t in texts(p):
        assert len(t) <= MAX_TEXT
        assert not BARE_AMP.search(t)
    lt = build(
        score("<" * 900),
        {"frisco_meddicc_metrics": "<" * 400},
        {"frisco_meddicc_metrics": "<" * 900},
        text="<" * 900,
    )
    for t in texts(lt):
        assert len(t) <= MAX_TEXT
        assert "<" not in t


def test_a_cut_old_value_or_quote_is_marked_as_cut():
    p = build(
        score("x" * 900),
        {"frisco_meddicc_metrics": "2"},
        {"frisco_meddicc_metrics": "y" * 900},
        text="x" * 900,
    )
    joined = " ".join(texts(p))
    assert "(cut, " in joined
    assert "more characters)" in joined


def test_a_value_too_long_to_show_in_full_is_not_proposed_at_all():
    long_value = "n" * 600
    sc = score(next_steps=[long_value], field_quotes={"next_step": "We will sign by Friday"})
    p = build(sc, {"frisco_meddicc_metrics": "2", "next_step": long_value})
    dumped = json.dumps(p)
    assert long_value not in dumped
    assert "next_step" not in dumped
    assert "frisco_meddicc_metrics" in dumped
