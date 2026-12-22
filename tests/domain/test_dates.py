from datetime import date

import pytest

from frisco.domain.dates import find_dates, resolve_date

WED = date(2026, 6, 10)  # a Wednesday


@pytest.mark.parametrize(
    ("phrase", "call", "want"),
    [
        ("tomorrow", WED, "2026-06-11"),
        ("today", WED, "2026-06-10"),
        ("by Friday", WED, "2026-06-12"),
        ("on Monday", WED, "2026-06-15"),
        ("this Friday", WED, "2026-06-12"),
        ("Friday", date(2026, 12, 29), "2027-01-01"),  # week and year boundary
        ("by Wednesday", WED, None),  # same weekday as the call: today or next week?
        ("next Friday", WED, None),  # ambiguous
        ("next week", WED, None),
        ("soon", WED, None),
        ("", WED, None),
        ("end of August", WED, "2026-08-31"),
        ("end of February", date(2027, 3, 1), "2028-02-29"),  # rolls to next year, leap year
        ("end of June", WED, "2026-06-30"),
        ("end of May", WED, "2027-05-31"),  # already past this year
        ("end of Q1", date(2026, 12, 21), "2027-03-31"),
        ("end of Q4", date(2026, 12, 21), "2026-12-31"),
        ("end of Q2", WED, "2026-06-30"),
        ("end of Q5", WED, None),
        ("January 15", date(2026, 12, 21), "2027-01-15"),
        ("January 15th", WED, "2027-01-15"),
        ("15 January", date(2026, 12, 21), "2027-01-15"),
        ("June 10", WED, "2026-06-10"),  # the call day itself
        ("June 9", WED, "2027-06-09"),
        ("Jan 15, 2028", WED, "2028-01-15"),
        ("February 30", WED, None),
        ("Jan 15, 2020", WED, None),  # explicit year in the past
    ],
)
def test_resolve_date(phrase, call, want):
    assert resolve_date(phrase, call) == want


def test_find_dates_returns_phrase_and_iso():
    text = "I will send it tomorrow and we decide by the end of August, maybe soon."
    assert find_dates(text, WED) == [("tomorrow", "2026-06-11"), ("end of August", "2026-08-31")]


def test_find_dates_skips_ambiguous():
    assert find_dates("let us talk next Friday or next week", WED) == []
