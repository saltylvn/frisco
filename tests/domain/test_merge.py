import pytest
from pydantic import ValidationError

from frisco.domain import Segment, Speaker, merge_channels


def seg(start: float, end: float, text: str) -> Segment:
    return Segment(start=start, end=end, text=text)


def test_orders_by_start_and_labels_speakers():
    rep = [seg(0, 2, "Hi"), seg(5, 7, "Sure")]
    prospect = [seg(2.5, 4, "Hello")]
    out = merge_channels(rep, prospect)
    assert [(s.speaker, s.text) for s in out.segments] == [
        (Speaker.REP, "Hi"),
        (Speaker.PROSPECT, "Hello"),
        (Speaker.REP, "Sure"),
    ]


def test_overlap_keeps_both_ordered_by_start():
    rep = [seg(0, 5, "long rep turn")]
    prospect = [seg(2, 3, "interjection")]
    out = merge_channels(rep, prospect)
    assert [s.text for s in out.segments] == ["long rep turn", "interjection"]


def test_equal_start_is_deterministic_rep_first():
    out = merge_channels([seg(1, 2, "r")], [seg(1, 2, "p")])
    assert [s.speaker for s in out.segments] == [Speaker.REP, Speaker.PROSPECT]


def test_unsorted_input_is_sorted():
    out = merge_channels([seg(5, 6, "b"), seg(0, 1, "a")], [])
    assert [s.text for s in out.segments] == ["a", "b"]


def test_empty_rep_channel():
    out = merge_channels([], [seg(0, 1, "x")])
    assert [(s.speaker, s.text) for s in out.segments] == [(Speaker.PROSPECT, "x")]


def test_empty_prospect_channel():
    out = merge_channels([seg(0, 1, "x")], [])
    assert [(s.speaker, s.text) for s in out.segments] == [(Speaker.REP, "x")]


def test_both_empty():
    assert merge_channels([], []).segments == []


def test_inputs_not_mutated():
    rep = [seg(0, 1, "x")]
    merge_channels(rep, [])
    assert rep[0].speaker is None


def test_segment_rejects_end_before_start():
    with pytest.raises(ValidationError):
        seg(3, 1, "bad")


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_segment_rejects_non_finite_times(bad):
    with pytest.raises(ValidationError):
        Segment(start=bad, end=1.0, text="x")
    with pytest.raises(ValidationError):
        Segment(start=0.0, end=bad, text="x")


def test_segment_rejects_negative_start():
    with pytest.raises(ValidationError):
        Segment(start=-0.1, end=1.0, text="x")
