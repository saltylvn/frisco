from datetime import date

from frisco.domain import (
    LETTER_KEYS,
    CallScore,
    RiskFlag,
    build_handoff_brief,
    handoff_blocks,
    handoff_note_html,
)
from frisco.domain.handoff import CallInput, HandoffKind

PROMISE = "We will deliver the Salesforce connector by March 15th"


def score(commitments=None, **letters) -> CallScore:
    base = {k: {"evidence_quote": "", "score": 0} for k in LETTER_KEYS}
    for k, (quote, n, *rest) in letters.items():
        base[k] = {"evidence_quote": quote, "score": n, "needs_review": bool(rest and rest[0])}
    return CallScore.model_validate({"letters": base, "commitments": commitments or []})


def call(cid, day, **kw) -> CallInput:
    return CallInput(call_id=cid, call_date=date(2026, 12, day), score=score(**kw))


def test_one_call_fills_sections_and_lists_the_call():
    c = call(
        "c1", 1, identify_pain=("Reports take two days", 2), metrics=("Cut it to an hour", 3),
        economic_buyer=("Dana signs the budget", 3), champion=("I will push this", 2),
        decision_criteria=("Must sync to HubSpot", 2), decision_process=("Legal then CFO", 1),
        commitments=[PROMISE],
    )  # fmt: skip
    b = build_handoff_brief(HandoffKind.SDR_TO_AE, [c], [RiskFlag(rule_id="r1", reason="No EB")])
    assert b.kind is HandoffKind.SDR_TO_AE
    assert [i.quote for i in b.pain_and_metrics] == ["Reports take two days", "Cut it to an hour"]
    assert [i.letter for i in b.people] == ["economic_buyer", "champion"]
    assert [i.letter for i in b.criteria_and_process] == ["decision_criteria", "decision_process"]
    assert b.commitments[0].quote == PROMISE and b.commitments[0].call_id == "c1"
    assert [r.rule_id for r in b.open_risks] == ["r1"]
    assert [x.call_id for x in b.calls] == ["c1"]
    assert b.gaps == []


def test_later_quote_replaces_earlier_and_input_order_does_not_matter():
    early = call("c1", 1, champion=("Maybe Sam helps", 1))
    late = call("c2", 9, champion=("Sam is our champion", 3))
    b = build_handoff_brief(HandoffKind.AE_TO_CS, [late, early], [])
    [champ] = b.people
    assert champ.quote == "Sam is our champion" and champ.call_id == "c2"
    assert [x.call_id for x in b.calls] == ["c1", "c2"]


def test_unverified_or_blank_quotes_never_appear():
    c = call("c1", 1, champion=("Made up words", 3, True), metrics=("", 2))
    b = build_handoff_brief(HandoffKind.SDR_TO_AE, [c], [])
    assert b.people == [] and b.pain_and_metrics == []
    assert "champion" in b.gaps and "metrics" in b.gaps


def test_commitments_dedupe_drop_vague_and_keep_first_call():
    a = call("c1", 1, commitments=[PROMISE, "Will do."])
    b2 = call("c2", 5, commitments=[PROMISE.lower(), "We will add SSO before the pilot starts"])
    b = build_handoff_brief(HandoffKind.AE_TO_CS, [a, b2], [])
    assert [(c.quote, c.call_id) for c in b.commitments] == [
        (PROMISE, "c1"),
        ("We will add SSO before the pilot starts", "c2"),
    ]


def test_no_commitments_says_so_in_both_renderers():
    b = build_handoff_brief(HandoffKind.SDR_TO_AE, [call("c1", 1)], [])
    assert b.commitments == []
    assert "No commitments found in recorded calls" in handoff_note_html(b)
    assert "No commitments found in recorded calls" in str(handoff_blocks(b))


def test_deal_with_no_calls_says_so():
    b = build_handoff_brief(HandoffKind.SDR_TO_AE, [], [])
    assert b.calls == [] and b.no_calls is True
    assert "No recorded calls" in handoff_note_html(b)
    assert "No recorded calls" in str(handoff_blocks(b))


def test_renderers_use_heading_escape_quotes_and_no_other_text():
    c = call("c1", 1, champion=("Sam <b>& co", 3), commitments=[PROMISE])
    b = build_handoff_brief(
        HandoffKind.AE_TO_CS, [c], [RiskFlag(rule_id="r", reason="Champion fell")]
    )
    html = handoff_note_html(b)
    assert "Commitments found in recorded calls" in html
    assert "Sam &lt;b&gt;&amp; co" in html and "<b>" not in html
    assert "Champion fell" in html
    blocks = handoff_blocks(b)
    text = str(blocks)
    assert "Commitments found in recorded calls" in text
    assert "Sam &lt;b&gt;&amp; co" in text
    assert all(x["type"] in {"header", "section", "context", "divider"} for x in blocks)


ALL_SIX = dict(
    identify_pain=("Reports take two days", 2), metrics=("Cut it to an hour", 3),
    economic_buyer=("Dana signs the budget", 3), champion=("I will push this", 2),
    decision_criteria=("Must sync to HubSpot", 2), decision_process=("Legal then CFO", 1),
)  # fmt: skip


def test_competition_is_never_a_gap_and_a_full_brief_has_none():
    b = build_handoff_brief(HandoffKind.SDR_TO_AE, [call("c1", 1, **ALL_SIX)], [])
    assert b.gaps == []
    c = call("c1", 1, competition=("We also looked at Acme", 2), **ALL_SIX)
    assert build_handoff_brief(HandoffKind.SDR_TO_AE, [c], []).gaps == []


def test_gaps_are_rendered_as_still_to_confirm():
    b = build_handoff_brief(
        HandoffKind.SDR_TO_AE, [call("c1", 1, metrics=("Cut it to an hour", 3))], []
    )
    for text in (handoff_note_html(b), str(handoff_blocks(b))):
        assert "Still to confirm" in text
        assert "Economic buyer" in text.split("Still to confirm")[1]
    full = build_handoff_brief(HandoffKind.SDR_TO_AE, [call("c1", 1, **ALL_SIX)], [])
    assert "Still to confirm" not in handoff_note_html(full)


def test_long_commitments_split_across_blocks_without_cutting_a_quote():
    quotes = [f"We will deliver feature number {i} " + "x" * 280 for i in range(40)]
    c = call("c1", 1, commitments=quotes[:10])
    cs = [call(f"c{i}", 2 + i % 20, commitments=quotes[i : i + 1]) for i in range(10, 40)]
    b = build_handoff_brief(HandoffKind.AE_TO_CS, [c, *cs], [])
    blocks = handoff_blocks(b)
    assert len(blocks) <= 50
    texts = [x["text"]["text"] for x in blocks if x["type"] == "section"]
    assert all(len(t) <= 3000 for t in texts)
    joined = "\n".join(texts)
    assert all(q in joined for q in quotes)  # whole quotes present


def test_overflow_is_cut_to_fifty_blocks_with_a_more_line():
    quotes = [f"We will deliver feature number {i} " + "y" * 900 for i in range(120)]
    b = build_handoff_brief(HandoffKind.AE_TO_CS, [call("c1", 1, commitments=quotes[:10])]
        + [call(f"c{i}", 2, commitments=[quotes[i]]) for i in range(10, 120)], [])  # fmt: skip
    blocks = handoff_blocks(b)
    texts = [x["text"]["text"] for x in blocks if x["type"] == "section"]
    assert len(blocks) <= 50 and all(len(t) <= 3000 for t in texts)
    assert any("more" in t and "+" in t for t in texts)
    import re

    for t in texts:  # a quote is whole or absent
        for line in t.split("\n"):
            if "We will deliver" in line:
                assert re.fullmatch(
                    r"\u2022 \u201cWe will deliver feature number \d+ y{900}\u201d \(.*\)", line
                )


def test_open_risks_show_even_with_no_calls():
    b = build_handoff_brief(
        HandoffKind.SDR_TO_AE, [], [RiskFlag(rule_id="r", reason="Stage stalled")]
    )
    assert "Stage stalled" in handoff_note_html(b)
    assert "Stage stalled" in str(handoff_blocks(b))
