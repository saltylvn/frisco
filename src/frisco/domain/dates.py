"""Turn a stated date phrase into an ISO date. Pure: no I/O, no clock.

Accuracy rule: a guess is worse than a blank. Anything ambiguous ("next Friday", "next week",
"soon", a bare weekday said on that weekday) returns None.
"""

import calendar
import re
from datetime import date, timedelta

_MONTHS = {name.casefold(): i for i, name in enumerate(calendar.month_name) if name} | {
    name.casefold(): i for i, name in enumerate(calendar.month_abbr) if name
}
_WEEKDAYS = {name.casefold(): i for i, name in enumerate(calendar.day_name)}

_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_WEEKDAY = "|".join(_WEEKDAYS)
_DAY = r"(?P<day>\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(?P<year>\d{4}))?"

_RELATIVE = re.compile(r"(?P<rel>today|tomorrow)")
_WEEKDAY_RE = re.compile(rf"(?:(?:by|on|this|this coming)\s+)?(?P<wd>{_WEEKDAY})")
_END_MONTH = re.compile(rf"end of (?:the month of\s+)?(?P<month>{_MONTH})")
_END_QUARTER = re.compile(r"end of q(?P<q>\d)")
_MONTH_DAY = re.compile(rf"(?P<month>{_MONTH})\.?\s+{_DAY}{_YEAR}")
_DAY_MONTH = re.compile(rf"{_DAY}\s+(?P<month>{_MONTH}){_YEAR}")


def _anon(p: re.Pattern[str]) -> str:
    return f"(?:{re.sub(r'\?P<\w+>', '', p.pattern)})"


# Longest alternatives first so "end of August" is not read as a bare month.
_FIND = re.compile(
    r"(?<!\w)(?:"
    + "|".join(_anon(p) for p in (_END_MONTH, _END_QUARTER, _MONTH_DAY, _DAY_MONTH, _WEEKDAY_RE))
    + "|today|tomorrow"
    + r")(?!\w)",
    re.IGNORECASE,
)


def _on_or_after(call: date, month: int, day: int, year: int | None) -> date | None:
    """The date in `year`, or its next occurrence on or after the call date when no year."""
    try:
        if year is not None:
            d = date(year, month, day)
            return d if d >= call else None
        d = date(call.year, month, day)
        return d if d >= call else date(call.year + 1, month, day)
    except ValueError:  # February 30 and friends; the leap-day roll to a non-leap year
        if year is None:
            try:
                return date(call.year + 1, month, day)
            except ValueError:
                return None
        return None


def _last_day(call: date, month: int) -> date | None:
    for year in (call.year, call.year + 1):
        d = date(year, month, calendar.monthrange(year, month)[1])
        if d >= call:
            return d
    return None  # unreachable: next year's month end is always after the call


def resolve_date(phrase: str, call_date: date) -> str | None:
    """ISO date for a stated phrase, relative to the call date, or None when ambiguous."""
    text = " ".join(phrase.casefold().split())
    if not text:
        return None
    if m := _RELATIVE.fullmatch(text):
        return (call_date + timedelta(days=m["rel"] == "tomorrow")).isoformat()
    if m := _WEEKDAY_RE.fullmatch(text):
        ahead = (_WEEKDAYS[m["wd"]] - call_date.weekday()) % 7
        return None if ahead == 0 else (call_date + timedelta(days=ahead)).isoformat()
    if m := _END_MONTH.fullmatch(text):
        d = _last_day(call_date, _MONTHS[m["month"]])
        return d.isoformat() if d else None
    if m := _END_QUARTER.fullmatch(text):
        q = int(m["q"])
        d = _last_day(call_date, 3 * q) if 1 <= q <= 4 else None
        return d.isoformat() if d else None
    for pattern in (_MONTH_DAY, _DAY_MONTH):
        if m := pattern.fullmatch(text):
            year = int(m["year"]) if m["year"] else None
            d = _on_or_after(call_date, _MONTHS[m["month"]], int(m["day"]), year)
            return d.isoformat() if d else None
    return None


def find_dates(text: str, call_date: date) -> list[tuple[str, str]]:
    """Every resolvable date phrase in `text`, in order, as (phrase as written, ISO date)."""
    found: list[tuple[str, str]] = []
    for m in _FIND.finditer(text):
        if text[: m.start()].casefold().rstrip().endswith("next"):
            continue  # "next Friday" is ambiguous; never read it as "Friday"
        iso = resolve_date(m.group(0), call_date)
        if iso:
            found.append((m.group(0), iso))
    return found
