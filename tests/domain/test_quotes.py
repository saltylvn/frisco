from frisco.domain import Segment, Speaker, Transcript, verify_quote


def make_transcript(*texts: str) -> Transcript:
    return Transcript(
        segments=[
            Segment(start=float(i), end=float(i) + 0.9, speaker=Speaker.PROSPECT, text=t)
            for i, t in enumerate(texts)
        ]
    )


def test_exact_quote_verifies():
    t = make_transcript("Our budget is fifty thousand dollars this year.")
    assert verify_quote("budget is fifty thousand dollars", t)


def test_case_is_ignored():
    t = make_transcript("Our Budget is Fifty Thousand")
    assert verify_quote("our BUDGET is fifty thousand", t)


def test_whitespace_runs_are_ignored():
    t = make_transcript("Our budget   is\n fifty\tthousand")
    assert verify_quote("budget is   fifty thousand", t)


def test_quote_may_span_segments():
    t = make_transcript("We need sign-off", "from the CFO first")
    assert verify_quote("sign-off from the CFO", t)


def test_invented_quote_fails():
    t = make_transcript("We are evaluating two vendors.")
    assert not verify_quote("the CEO approved the deal", t)


def test_partial_quote_fails():
    t = make_transcript("We are evaluating two vendors.")
    assert not verify_quote("evaluating two vendors and picking one", t)


def test_empty_or_blank_quote_fails():
    t = make_transcript("anything")
    assert not verify_quote("", t)
    assert not verify_quote("  \n ", t)


def test_speaker_labels_are_not_searchable():
    t = make_transcript("hello there")
    assert not verify_quote("prospect hello", t)


def test_accepts_plain_string_transcript():
    assert verify_quote("Hello  World", "hello world")


def test_negated_word_does_not_verify():
    t = make_transcript("We are uninterested in the product.")
    assert not verify_quote("interested in the product", t)


def test_partial_trailing_word_does_not_verify():
    t = make_transcript("The budgets are approved.")
    assert not verify_quote("the budget", t)


def test_quote_with_punctuation_edges_still_verifies():
    t = make_transcript("Honestly, we're interested in the product.")
    assert verify_quote("interested in the product", t)
    assert verify_quote("we're interested", t)
