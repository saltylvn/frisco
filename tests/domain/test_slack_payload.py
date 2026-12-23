import json

from frisco.domain import LETTER_KEYS, CallScore, LetterScore, Segment, Transcript
from frisco.domain.slack_payload import (
    BUTTON_ACTION_IDS,
    MAX_BLOCKS,
    MAX_BUTTON_TEXT,
    MAX_TEXT,
    build_approval_payload,
)

TEXT = "We will sign by Friday. Ping <!channel> now & then. The budget is approved for Q1."


def transcript(text: str = TEXT) -> Transcript:
    return Transcript(segments=[Segment(start=65, end=70, text=text)])


def score(quote: str = "The budget is approved for Q1", **kw) -> CallScore:
    letters = {k: LetterScore(evidence_quote="", score=0) for k in LETTER_KEYS}
    letters["metrics"] = LetterScore(evidence_quote=quote, score=2)
    return CallScore(letters=letters, **kw)


def build(sc, proposed, current=None, text=TEXT):
    return build_approval_payload("c1", sc, transcript(text), proposed, current or {})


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


def test_block_kit_limits_hold_for_huge_values_and_many_fields():
    big = "word " * 3000
    sc = score(big, next_steps=[big], field_quotes={"next_step": big})
    p = build(
        sc,
        {"frisco_meddicc_metrics": big, "next_step": big},
        {"next_step": big},
        text=big + " The budget is approved for Q1",
    )
    assert len(p["blocks"]) <= MAX_BLOCKS
    for b in p["blocks"]:
        if b["type"] == "section":
            assert len(b["text"]["text"]) <= MAX_TEXT
        if b["type"] == "context":
            assert all(len(e["text"]) <= MAX_TEXT for e in b["elements"])
        if b["type"] == "actions":
            assert all(len(e["text"]["text"]) <= MAX_BUTTON_TEXT for e in b["elements"])
            assert len({e["action_id"] for e in b["elements"]}) == len(b["elements"])
    assert len(p["text"]) <= MAX_TEXT
