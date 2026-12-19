"""Pure domain layer: no I/O (except the rubric file loader)."""

from frisco.domain.risk import Deal, RiskFlag, RiskRules, load_risk_rules, risk_flags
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
    "Deal",
    "LetterScore",
    "RiskFlag",
    "RiskRules",
    "Rubric",
    "RubricLetter",
    "Segment",
    "Speaker",
    "Transcript",
    "flag_unverified",
    "load_risk_rules",
    "load_rubric",
    "merge_channels",
    "proposal_diff",
    "risk_flags",
    "rules_score",
    "verify_quote",
]
