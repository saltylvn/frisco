from frisco.domain import (
    LETTER_KEYS,
    CallScore,
    Segment,
    Speaker,
    Transcript,
    auto_writes,
    build_field_evidence,
    evidence_blocks,
    format_mmss,
)

T = Transcript(
    segments=[
        Segment(start=5.0, end=9.0, text="Hi there.", speaker=Speaker.REP),
        Segment(
            start=75.4,
            end=80.0,
            text="Our CFO signs off on budget.",
            speaker=Speaker.PROSPECT,
        ),
        Segment(start=100.0, end=103.0, text="We need sign-off", speaker=Speaker.PROSPECT),
        Segment(start=103.0, end=106.0, text="from legal first", speaker=Speaker.PROSPECT),
    ]
)


def score(field_quotes=None, **letters) -> CallScore:
    base = {k: {"evidence_quote": "", "score": 0} for k in LETTER_KEYS}
    base.update(letters)
    return CallScore.model_validate({"letters": base, "field_quotes": field_quotes or {}})


def test_quote_in_one_segment_has_speaker_and_start():
    s = score({"next_step": "CFO signs off on budget"})
    [ev] = build_field_evidence(s, {"next_step": "Get CFO sign-off"}, T)
    assert ev.field == "next_step"
    assert ev.value == "Get CFO sign-off"
    assert ev.quote == "CFO signs off on budget"
    assert ev.speaker is Speaker.PROSPECT
    assert ev.start == 75.4


def test_quote_spanning_a_boundary_is_verified_without_time():
    s = score({"next_step": "need sign-off from legal"})
    [ev] = build_field_evidence(s, {"next_step": "x"}, T)
    assert ev.quote == "need sign-off from legal"
    assert ev.start is None
    assert ev.speaker is None


def test_missing_quote_gets_no_evidence():
    s = score({"next_step": "we love pineapple"})
    assert build_field_evidence(s, {"next_step": "x"}, T) == []
    assert build_field_evidence(score(), {"next_step": "x"}, T) == []


def test_case_and_whitespace_differences_still_verify():
    s = score({"closedate": "  our   CFO\nSIGNS off  "})
    [ev] = build_field_evidence(s, {"closedate": "2027-01-31"}, T)
    assert ev.start == 75.4
    assert ev.speaker is Speaker.PROSPECT


def test_meddicc_field_uses_letter_quote_and_unflagged_only():
    s = score(
        economic_buyer={"evidence_quote": "CFO signs off on budget", "score": 2},
        champion={"evidence_quote": "CFO signs off on budget", "score": 1, "needs_review": True},
    )
    out = build_field_evidence(
        s,
        {"frisco_meddicc_economic_buyer": "2", "frisco_meddicc_champion": "1"},
        T,
    )
    assert [e.field for e in out] == ["frisco_meddicc_economic_buyer"]
    assert out[0].start == 75.4


def test_unproposed_fields_get_nothing_and_order_follows_proposal():
    s = score({"next_step": "Hi there", "dealstage": "CFO signs off"})
    out = build_field_evidence(s, {"dealstage": "proposal", "next_step": "x"}, T)
    assert [e.field for e in out] == ["dealstage", "next_step"]


def test_plain_string_transcript_verifies_without_time():
    s = score({"next_step": "signs off"})
    [ev] = build_field_evidence(s, {"next_step": "x"}, "The CFO signs off.")
    assert ev.start is None


def test_format_mmss():
    assert format_mmss(75.4) == "01:15"
    assert format_mmss(0) == "00:00"
    assert format_mmss(3725) == "62:05"
    assert format_mmss(None) == ""


def test_call_note_lists_fields_with_quote_and_time():
    s = score({"next_step": "CFO signs off on budget"})
    ev = build_field_evidence(s, {"next_step": "Get sign-off"}, T)
    note = auto_writes(s, ev)
    [nf] = note.fields
    assert (nf.field, nf.value, nf.quote, nf.time) == (
        "next_step",
        "Get sign-off",
        "CFO signs off on budget",
        "01:15",
    )
    assert auto_writes(s).fields == []


def test_blocks_show_quote_and_time_under_each_field():
    s = score({"next_step": "CFO signs off on budget", "dealstage": "need sign-off from legal"})
    ev = build_field_evidence(s, {"next_step": "Get sign-off", "dealstage": "proposal"}, T)
    blocks = evidence_blocks(ev)
    assert [b["type"] for b in blocks] == ["section", "context", "section", "context"]
    texts = [
        b["text"]["text"] if b["type"] == "section" else b["elements"][0]["text"] for b in blocks
    ]
    assert "next_step" in texts[0] and "Get sign-off" in texts[0]
    assert "CFO signs off on budget" in texts[1] and "01:15" in texts[1]
    assert "need sign-off from legal" in texts[3]
    assert ":" not in texts[3].split("\u201d")[-1]  # no time shown for a spanning quote
    assert evidence_blocks([]) == []
