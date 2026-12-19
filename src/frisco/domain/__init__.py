"""Pure domain layer: no I/O (except the rubric file loader)."""

from frisco.domain.scoring import (
    ALLOWED_DEAL_FIELDS,
    LETTER_KEYS,
    CallScore,
    LetterScore,
    Rubric,
    RubricLetter,
    flag_unverified,
    load_rubric,
    proposal_diff,
    rules_score,
)
from frisco.domain.transcript import Segment, Speaker, Transcript, merge_channels, verify_quote

__all__ = [
    "ALLOWED_DEAL_FIELDS",
    "LETTER_KEYS",
    "CallScore",
    "LetterScore",
    "Rubric",
    "RubricLetter",
    "Segment",
    "Speaker",
    "Transcript",
    "flag_unverified",
    "load_rubric",
    "merge_channels",
    "proposal_diff",
    "rules_score",
    "verify_quote",
]
