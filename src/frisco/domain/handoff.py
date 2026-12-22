"""Handoff brief: what the buyer already said, for a new owner. Pure, no I/O.

Built from call scores whose quotes were already verified (flag_unverified). Only quotes
appear, never other transcript text. The newest verified quote per letter wins.
"""

from collections.abc import Sequence
from datetime import date
from enum import StrEnum
from html import escape

from pydantic import BaseModel, ConfigDict

from frisco.domain.evidence import _esc
from frisco.domain.risk import RiskFlag
from frisco.domain.scoring import LETTER_KEYS, CallScore, is_concrete_commitment

COMMITMENTS_HEADING = "Commitments found in recorded calls"
NO_CALLS = "No recorded calls for this deal; nothing here comes from the buyer's own words."

_LABELS = {
    "identify_pain": "Pain",
    "metrics": "Metrics",
    "economic_buyer": "Economic buyer",
    "champion": "Champion",
    "decision_criteria": "Decision criteria",
    "decision_process": "Decision process",
}
_GROUPS = (
    ("Pain and metrics", ("identify_pain", "metrics")),
    ("People named", ("economic_buyer", "champion")),
    ("Decision criteria and process", ("decision_criteria", "decision_process")),
)


class HandoffKind(StrEnum):
    SDR_TO_AE = "sdr_to_ae"
    AE_TO_CS = "ae_to_cs"


class CallInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    call_id: str
    call_date: date
    score: CallScore


class BriefItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    letter: str
    quote: str
    call_id: str
    call_date: date


class BriefCommitment(BaseModel):
    model_config = ConfigDict(frozen=True)

    quote: str
    call_id: str
    call_date: date


class CallRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    call_id: str
    call_date: date


class HandoffBrief(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: HandoffKind
    pain_and_metrics: list[BriefItem]
    people: list[BriefItem]
    criteria_and_process: list[BriefItem]
    commitments: list[BriefCommitment]
    open_risks: list[RiskFlag]
    calls: list[CallRef]
    gaps: list[str]  # discussed letters with no verified quote (a gap, not a "no")
    no_calls: bool


def build_handoff_brief(
    kind: HandoffKind, calls: Sequence[CallInput], open_risks: Sequence[RiskFlag]
) -> HandoffBrief:
    ordered = sorted(calls, key=lambda c: c.call_date)  # stable: ties keep input order
    best: dict[str, BriefItem] = {}
    for c in ordered:  # later calls overwrite earlier ones
        for key in LETTER_KEYS:
            ls = c.score.letters[key]
            if (
                key in _LABELS
                and ls.score > 0
                and ls.evidence_quote.strip()
                and not ls.needs_review
            ):
                best[key] = BriefItem(
                    letter=key,
                    quote=ls.evidence_quote.strip(),
                    call_id=c.call_id,
                    call_date=c.call_date,
                )
    seen: set[str] = set()
    commitments: list[BriefCommitment] = []
    for c in ordered:
        for q in c.score.commitments:
            q = q.strip()
            if is_concrete_commitment(q) and q.casefold() not in seen:
                seen.add(q.casefold())
                commitments.append(
                    BriefCommitment(quote=q, call_id=c.call_id, call_date=c.call_date)
                )

    def group(keys: tuple[str, ...]) -> list[BriefItem]:
        return [best[k] for k in keys if k in best]

    return HandoffBrief(
        kind=kind,
        pain_and_metrics=group(_GROUPS[0][1]),
        people=group(_GROUPS[1][1]),
        criteria_and_process=group(_GROUPS[2][1]),
        commitments=commitments,
        open_risks=list(open_risks),
        calls=[CallRef(call_id=c.call_id, call_date=c.call_date) for c in ordered],
        gaps=[k for k in _LABELS if k not in best],
        no_calls=not ordered,
    )


def _title(b: HandoffBrief) -> str:
    return "Handoff: SDR to AE" if b.kind is HandoffKind.SDR_TO_AE else "Handoff: AE to CS"


def _sections(b: HandoffBrief) -> list[tuple[str, list[str]]]:
    """(heading, lines) pairs shared by both renderers; lines are raw, escaped by the caller."""
    risks = ("Open risks", [r.reason for r in b.open_risks] or ["None open"])
    if b.no_calls:
        return [("Calls", [NO_CALLS]), risks]
    items = (b.pain_and_metrics, b.people, b.criteria_and_process)
    out: list[tuple[str, list[str]]] = []
    for (title, _), found in zip(_GROUPS, items, strict=True):
        lines = [
            f"{_LABELS[i.letter]}: \u201c{i.quote}\u201d ({i.call_date.isoformat()})" for i in found
        ]
        out.append((title, lines or ["Nothing verified in recorded calls"]))
    out.append(
        (
            COMMITMENTS_HEADING,
            [f"\u201c{c.quote}\u201d ({c.call_date.isoformat()})" for c in b.commitments]
            or ["No commitments found in recorded calls"],
        )
    )
    out.append(risks)
    if b.gaps:
        out.append(("Still to confirm", [_LABELS[k] for k in b.gaps]))
    out.append(("Built from", [f"{c.call_id} ({c.call_date.isoformat()})" for c in b.calls]))
    return out


def handoff_note_html(b: HandoffBrief) -> str:
    """HubSpot note body (HTML subset), every value escaped."""
    parts = [f"<p><strong>{escape(_title(b))}</strong></p>"]
    for heading, lines in _sections(b):
        items = "".join(f"<li>{escape(x)}</li>" for x in lines)
        parts.append(f"<p><strong>{escape(heading)}</strong></p><ul>{items}</ul>")
    return "".join(parts)


SECTION_MAX_CHARS = 2900  # Slack allows 3000 per section text; margin for the heading
MAX_BLOCKS = 50


def _chunks(heading: str, lines: list[str], omitted: int) -> list[str]:
    """Pack lines into texts under the Slack limit; a line is never split."""
    shown = [f"\u2022 {_esc(x)}" for x in lines]
    if omitted:
        shown.append(f"+{omitted} more, see the HubSpot note")
    texts: list[str] = []
    cur = f"*{_esc(heading)}*"
    for line in shown:
        if len(cur) + 1 + len(line) > SECTION_MAX_CHARS and "\n" in cur:
            texts.append(cur)
            cur = f"*{_esc(heading)} (cont.)*"
        cur += "\n" + line
    texts.append(cur)
    return texts


def handoff_blocks(b: HandoffBrief) -> list[dict]:
    """Block Kit message: a header, then sections. Sections split across blocks at line
    breaks, and the message is cut to 50 blocks with a "+N more" line."""
    secs = [[h, list(lines), 0] for h, lines in _sections(b)]
    # A line too long for one block cannot be shown whole: count it as omitted.
    for sec in secs:
        keep = [x for x in sec[1] if len(_esc(x)) + 2 <= SECTION_MAX_CHARS - 100]
        sec[2] = len(sec[1]) - len(keep)
        sec[1] = keep
    while True:
        chunks = [_chunks(h, lines, om) for h, lines, om in secs]
        if 1 + sum(len(c) for c in chunks) <= MAX_BLOCKS:
            break
        big = max(range(len(secs)), key=lambda i: len(chunks[i]))
        secs[big][1].pop()
        secs[big][2] += 1
    blocks: list[dict] = [{"type": "header", "text": {"type": "plain_text", "text": _title(b)}}]
    for texts in chunks:
        blocks += [{"type": "section", "text": {"type": "mrkdwn", "text": t}} for t in texts]
    return blocks
