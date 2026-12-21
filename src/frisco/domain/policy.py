"""CRM write policy: what Frisco may propose and write. Pure functions, no I/O.

A wrong CRM field costs more than a missing one, so Frisco proposes less and only what it can
prove: every field needs a verified quote, stages come from the real pipeline and only move
forward, MEDDICC scores only go up, dates only when the call states one. A write needs the deal
owner's approval, allow-listed fields only, a fresh re-read (stale check) and an idempotency key.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from frisco.domain.evidence import FieldEvidence, NoteField, note_fields
from frisco.domain.scoring import (
    ALLOWED_DEAL_FIELDS,
    LETTER_KEYS,
    MEDDICC_FIELD_PREFIX,
    CallScore,
    proposal_diff,
)
from frisco.domain.transcript import Transcript, verify_quote

OWNER_FIELD = "hubspot_owner_id"


class PipelineStage(BaseModel):
    """One stage of the account's real pipeline. The pipeline is a list in display order."""

    model_config = ConfigDict(frozen=True)

    id: str
    closed: bool = False


@dataclass(frozen=True)
class RiskSignal:
    """A MEDDICC letter scored lower than the deal's current value: flagged, never written."""

    field: str
    current: int
    scored: int
    quote: str


@dataclass(frozen=True)
class Proposal:
    fields: dict[str, str]
    quotes: dict[str, str]
    risk_signals: list[RiskSignal] = field(default_factory=list)


def _valid_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _int_or_none(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


def propose_fields(
    score: CallScore,
    transcript: Transcript | str,
    current: Mapping[str, str],
    pipeline: Sequence[PipelineStage],
) -> Proposal:
    """Apply the accuracy rules to the raw diff; return only fields Frisco can prove."""
    raw = proposal_diff(current, score)
    fields: dict[str, str] = {}
    quotes: dict[str, str] = {}
    risks: list[RiskSignal] = []

    for name, value in raw.items():
        if name.startswith(MEDDICC_FIELD_PREFIX):
            letter = score.letters[name.removeprefix(MEDDICC_FIELD_PREFIX)]
            quote = letter.evidence_quote
            if letter.needs_review or not verify_quote(quote, transcript):
                continue
            new, old = int(value), _int_or_none(current.get(name))
            if old is not None and new < old:
                risks.append(RiskSignal(field=name, current=old, scored=new, quote=quote))
                continue
            if old is not None and new == old:
                continue
        else:
            quote = score.field_quotes.get(name, "")
            if not verify_quote(quote, transcript):
                continue
            if name == "dealstage" and not _stage_may_move(value, current.get(name), pipeline):
                continue
            if name in ("closedate", "next_step_date") and not _valid_date(value):
                continue
        fields[name] = value
        quotes[name] = quote
    return Proposal(fields=fields, quotes=quotes, risk_signals=risks)


def _stage_may_move(new: str, current: str | None, pipeline: Sequence[PipelineStage]) -> bool:
    by_id = {s.id: i for i, s in enumerate(pipeline)}
    if new not in by_id or pipeline[by_id[new]].closed:
        return False
    if current not in by_id:  # cannot prove the move goes forward
        return False
    return by_id[new] > by_id[current]


class NextStepTask(BaseModel):
    model_config = ConfigDict(frozen=True)

    title: str = Field(min_length=1)
    due_date: str = ""


class ApprovedDiff(BaseModel):
    """What the rep approved: the ticked fields (with Edit-modal values) and at most one task."""

    model_config = ConfigDict(frozen=True)

    fields: dict[str, str] = Field(default_factory=dict)
    tasks: list[NextStepTask] = Field(default_factory=list)


def _check_value(name: str, value: str) -> None:
    """Edit-modal input is untrusted: MEDDICC is an int 0-3, dates are ISO dates."""
    if name.startswith(MEDDICC_FIELD_PREFIX):
        if value not in ("0", "1", "2", "3"):
            raise ValueError(f"{name}: expected an integer 0 to 3")
    elif name in ("closedate", "next_step_date") and not _valid_date(value):
        raise ValueError(f"{name}: expected an ISO date (YYYY-MM-DD)")


def approved_diff(
    proposed: Mapping[str, str],
    ticked: Sequence[str],
    edits: Mapping[str, str] | None = None,
    task: NextStepTask | None = None,
) -> ApprovedDiff:
    """Build the approval from the ticked subset of the proposal; unticked fields are dropped.

    An edited value from the Edit modal replaces the proposed one. Ticking or editing a field
    that was never proposed, or an edited value that is not valid for its field, raises
    ValueError: anything else is refused.
    """
    edits = edits or {}
    stray = (set(ticked) | set(edits)) - set(proposed)
    if stray:
        raise ValueError(f"not in the proposal: {sorted(stray)}")
    chosen = {f: edits.get(f, proposed[f]) for f in proposed if f in set(ticked)}
    for name, value in chosen.items():
        _check_value(name, value)
    return ApprovedDiff(fields=chosen, tasks=[task] if task else [])


class Outcome(StrEnum):
    WRITE = "write"
    REPROPOSE = "re-propose"
    REFUSE = "refuse"


@dataclass(frozen=True)
class WriteDecision:
    outcome: Outcome
    reason: str = ""
    fields: dict[str, str] = field(default_factory=dict)
    tasks: list[NextStepTask] = field(default_factory=list)
    stale_fields: list[str] = field(default_factory=list)


def _refuse(reason: str) -> WriteDecision:
    return WriteDecision(Outcome.REFUSE, reason=reason)


def write_decision(
    snapshot: Mapping[str, str],
    current: Mapping[str, str],
    approved: ApprovedDiff,
    clicker: str,
    owner_map: Mapping[str, str],
) -> WriteDecision:
    """Decide: write the approved diff, re-propose (a field changed since the snapshot), or refuse.

    `snapshot` is the deal as proposed, `current` the deal just re-read, `clicker` the Slack user
    who clicked, `owner_map` HubSpot owner id to Slack user id. Fails closed: an unknown owner
    refuses.
    """
    bad = sorted(set(approved.fields) - set(ALLOWED_DEAL_FIELDS))
    if bad:
        return _refuse(f"not allow-listed: {', '.join(bad)}")
    if len(approved.tasks) > 1:
        return _refuse("more than one next-step task")
    if not approved.fields and not approved.tasks:
        return _refuse("empty diff: nothing to write")
    owner = owner_map.get(current.get(OWNER_FIELD, ""))
    if not owner or owner != clicker:
        return _refuse("clicker is not the deal owner")
    stale = sorted(f for f in approved.fields if snapshot.get(f) != current.get(f))
    if stale:
        return WriteDecision(
            Outcome.REPROPOSE,
            reason=f"changed since proposed: {', '.join(stale)}",
            stale_fields=stale,
        )
    return WriteDecision(Outcome.WRITE, fields=dict(approved.fields), tasks=list(approved.tasks))


@dataclass(frozen=True)
class CallNote:
    """The one timeline note per call. It records what was said and changes no deal field."""

    summary: str
    next_steps: list[str]
    quotes: dict[str, str]
    fields: list[NoteField] = field(default_factory=list)


def auto_writes(score: CallScore, evidence: Sequence[FieldEvidence] = ()) -> CallNote:
    """Facts that need no approval: one call note (summary, next steps, verified quotes).

    Quotes are only those not flagged for review. `evidence` adds a per-field list (field, value,
    quote, mm:ss). Never returns a deal property.
    """
    total = sum(ls.score for ls in score.letters.values())
    gaps = [k for k in LETTER_KEYS if score.letters[k].score == 0]
    summary = f"MEDDICC {total}/{3 * len(LETTER_KEYS)}."
    if gaps:
        summary += f" Not covered: {', '.join(g.replace('_', ' ') for g in gaps)}."
    quotes = {
        k: ls.evidence_quote
        for k, ls in score.letters.items()
        if ls.evidence_quote.strip() and not ls.needs_review
    }
    return CallNote(
        summary=summary,
        next_steps=list(score.next_steps),
        quotes=quotes,
        fields=note_fields(list(evidence)),
    )


def idempotency_key(call_id: str, approved: ApprovedDiff) -> str:
    """Same call and same approved diff, same key, whatever the field order."""
    canon = json.dumps(
        {"call": call_id, "diff": approved.model_dump(mode="json")},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canon.encode()).hexdigest()
