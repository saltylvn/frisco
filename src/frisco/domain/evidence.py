"""Evidence per proposed field: the buyer's verified words and when they said them. Pure."""

from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from frisco.domain.scoring import MEDDICC_FIELD_PREFIX, CallScore
from frisco.domain.transcript import (
    Speaker,
    Transcript,
    find_quote_segment,
    verify_quote,
)


class FieldEvidence(BaseModel):
    """Proof for one proposed value. `speaker` and `start` are None when the quote spans a
    segment boundary (still verified) or the transcript is plain text."""

    model_config = ConfigDict(frozen=True)

    field: str
    value: str
    quote: str
    speaker: Speaker | None = None
    start: float | None = None


@dataclass(frozen=True)
class NoteField:
    """One line of the call note: field, value, quote and mm:ss ('' when no time)."""

    field: str
    value: str
    quote: str
    time: str


def format_mmss(seconds: float | None) -> str:
    if seconds is None:
        return ""
    total = int(seconds)
    return f"{total // 60:02d}:{total % 60:02d}"


def _quote_for(score: CallScore, name: str) -> str:
    if name.startswith(MEDDICC_FIELD_PREFIX):
        letter = score.letters.get(name.removeprefix(MEDDICC_FIELD_PREFIX))
        return "" if letter is None or letter.needs_review else letter.evidence_quote
    return score.field_quotes.get(name, "")


def build_field_evidence(
    score: CallScore, proposed: Mapping[str, str], transcript: Transcript | str
) -> list[FieldEvidence]:
    """One FieldEvidence per proposed field, in proposal order.

    A field whose quote fails verify_quote gets none (and so is not proposed).
    """
    out: list[FieldEvidence] = []
    for name, value in proposed.items():
        quote = _quote_for(score, name)
        if not verify_quote(quote, transcript):
            continue
        seg = None if isinstance(transcript, str) else find_quote_segment(quote, transcript)
        out.append(
            FieldEvidence(
                field=name,
                value=value,
                quote=quote.strip(),
                speaker=seg.speaker if seg else None,
                start=seg.start if seg else None,
            )
        )
    return out


def note_fields(evidence: list[FieldEvidence]) -> list[NoteField]:
    return [NoteField(e.field, e.value, e.quote, format_mmss(e.start)) for e in evidence]


def _esc(text: str) -> str:
    """Slack mrkdwn control characters."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def evidence_blocks(evidence: list[FieldEvidence]) -> list[dict]:
    """Block Kit blocks: per field a section (field and value), then a context line with the
    quote and its time. Quotes only, never other transcript text."""
    blocks: list[dict] = []
    for e in evidence:
        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*{_esc(e.field)}*: {_esc(e.value)}"},
            }
        )
        when = format_mmss(e.start)
        line = f"\u201c{_esc(e.quote)}\u201d" + (f" at {when}" if when else "")
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": line}]})
    return blocks
