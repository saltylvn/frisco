"""Transcript models, stereo channel merge and the quote verifier. Pure: no I/O."""

import math
import re
from collections.abc import Sequence
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, model_validator


class Speaker(StrEnum):
    REP = "rep"
    PROSPECT = "prospect"


class Segment(BaseModel):
    """One transcribed span. `speaker` is None until the channel merge labels it."""

    model_config = ConfigDict(frozen=True)

    start: float
    end: float
    text: str
    speaker: Speaker | None = None

    @model_validator(mode="after")
    def _end_not_before_start(self) -> "Segment":
        if not (math.isfinite(self.start) and math.isfinite(self.end)):
            raise ValueError("segment times must be finite")
        if self.start < 0 or self.end < self.start:
            raise ValueError("segment needs 0 <= start <= end")
        return self


class Transcript(BaseModel):
    segments: list[Segment]

    @property
    def text(self) -> str:
        """Plain text of all segments (no speaker labels), space-joined."""
        return " ".join(s.text for s in self.segments)


def merge_channels(
    rep_segments: Sequence[Segment], prospect_segments: Sequence[Segment]
) -> Transcript:
    """Label each channel (left = rep, right = prospect) and order all segments by start.

    Overlapping segments are all kept. Ties sort by end, then rep before prospect, so the
    result is deterministic. Inputs are not mutated.
    """
    labelled = [s.model_copy(update={"speaker": Speaker.REP}) for s in rep_segments]
    labelled += [s.model_copy(update={"speaker": Speaker.PROSPECT}) for s in prospect_segments]
    labelled.sort(key=lambda s: (s.start, s.end, s.speaker is Speaker.PROSPECT))
    return Transcript(segments=labelled)


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def _whole_word(needle: str, text: str) -> bool:
    # Whole-word match: the quote may not start or end inside a longer word.
    pattern = rf"(?<!\w){re.escape(needle)}(?!\w)"
    return re.search(pattern, _normalize(text)) is not None


def find_quote_segment(quote: str, transcript: Transcript) -> Segment | None:
    """The first segment that contains the whole quote (same matching as verify_quote).

    None when the quote is blank, absent, or spans a segment boundary.
    """
    needle = _normalize(quote)
    if not needle:
        return None
    return next((s for s in transcript.segments if _whole_word(needle, s.text)), None)


def verify_quote(quote: str, transcript: Transcript | str) -> bool:
    """True only if `quote` appears verbatim in the transcript, ignoring case and whitespace runs,
    and only on whole words ("interested" does not verify inside "uninterested").

    A blank quote never verifies.
    """
    needle = _normalize(quote)
    if not needle:
        return False
    text = transcript if isinstance(transcript, str) else transcript.text
    return _whole_word(needle, text)
