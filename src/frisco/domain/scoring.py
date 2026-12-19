"""MEDDICC rubric, score schema, rules scorer and proposal diff.

Pure functions; the only I/O is `load_rubric`, which reads one TOML file with stdlib tomllib.
"""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from frisco.domain.transcript import Transcript, verify_quote

LETTER_KEYS = (
    "metrics",
    "economic_buyer",
    "decision_criteria",
    "decision_process",
    "identify_pain",
    "champion",
    "competition",
)

# The only HubSpot deal fields Frisco may ever propose to change.
MEDDICC_FIELD_PREFIX = "frisco_meddicc_"
MEDDICC_FIELDS = tuple(f"{MEDDICC_FIELD_PREFIX}{k}" for k in LETTER_KEYS)
ALLOWED_DEAL_FIELDS = ("dealstage", "next_step", "closedate", "next_step_date", *MEDDICC_FIELDS)


class RubricLetter(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    name: str
    description: str = Field(min_length=1)
    keywords: list[str] = Field(min_length=1)


class Rubric(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    letters: list[RubricLetter] = Field(min_length=1)


def load_rubric(path: Path) -> Rubric:
    """Load and validate a rubric from a TOML file."""
    with Path(path).open("rb") as f:
        return Rubric.model_validate(tomllib.load(f))


class LetterScore(BaseModel):
    evidence_quote: str
    score: Annotated[int, Field(ge=0, le=3)]
    gap: str = ""
    needs_review: bool = False


class CallScore(BaseModel):
    letters: dict[str, LetterScore]
    next_steps: list[str] = Field(default_factory=list)
    suggested_stage: str = ""
    # Dates the call states outright, as ISO yyyy-mm-dd; blank when the call gave none.
    next_step_date: str = ""
    close_date: str = ""
    # Verbatim quote backing each non-MEDDICC field (dealstage, next_step, ...); verified later.
    field_quotes: dict[str, str] = Field(default_factory=dict)

    @field_validator("letters")
    @classmethod
    def _all_seven_letters(cls, v: dict[str, LetterScore]) -> dict[str, LetterScore]:
        if set(v) != set(LETTER_KEYS):
            raise ValueError(f"letters must be exactly {sorted(LETTER_KEYS)}")
        return v


def flag_unverified(score: CallScore, transcript: Transcript | str) -> CallScore:
    """Return a copy where every letter with a quote that fails verify_quote needs review.

    A letter scored 0 with a blank quote claims no evidence, so it is not flagged.
    """
    letters: dict[str, LetterScore] = {}
    for key, ls in score.letters.items():
        claims_evidence = bool(ls.evidence_quote.strip()) or ls.score > 0
        bad = claims_evidence and not verify_quote(ls.evidence_quote, transcript)
        letters[key] = ls.model_copy(update={"needs_review": ls.needs_review or bad})
    return score.model_copy(update={"letters": letters})


def _sentences(text: str) -> list[str]:
    parts = text.replace("?", ".").replace("!", ".").split(".")
    return [" ".join(p.split()) for p in parts if p.strip()]


def rules_score(rubric: Rubric, transcript: Transcript | str) -> CallScore:
    """Keyword-only fallback score: no model. Score = distinct keywords hit, capped at 3.

    The evidence quote is the first sentence containing a hit, so it always verifies.
    """
    text = transcript if isinstance(transcript, str) else transcript.text
    sentences = _sentences(text)
    letters: dict[str, LetterScore] = {}
    for rl in rubric.letters:
        kws = [k.casefold() for k in rl.keywords]
        hits = {k for k in kws if any(k in s.casefold() for s in sentences)}
        quote = next((s for s in sentences if any(k in s.casefold() for k in kws)), "")
        if hits:
            letters[rl.key] = LetterScore(
                evidence_quote=quote,
                score=min(3, len(hits)),
                gap="" if len(hits) >= 3 else f"{rl.name}: thin evidence, confirm with the buyer",
            )
        else:
            letters[rl.key] = LetterScore(
                evidence_quote="", score=0, gap=f"{rl.name}: not discussed"
            )
    gaps = [rl.name for rl in rubric.letters if letters[rl.key].score == 0]
    return CallScore(
        letters=letters,
        next_steps=[f"Ask about {g}" for g in gaps],
        suggested_stage="",
    )


def proposal_diff(current_deal_fields: Mapping[str, str], score: CallScore) -> dict[str, str]:
    """Allow-listed deal fields whose proposed value differs from the current one.

    An empty proposed value (no suggestion) never overwrites a field.
    """
    proposed = {
        "dealstage": score.suggested_stage,
        "next_step": score.next_steps[0] if score.next_steps else "",
        "closedate": score.close_date,
        "next_step_date": score.next_step_date,
    }
    for key in LETTER_KEYS:
        value = str(score.letters[key].score)
        if value == "0" and not current_deal_fields.get(f"{MEDDICC_FIELD_PREFIX}{key}"):
            continue  # a letter not discussed and never set: nothing to propose
        proposed[f"{MEDDICC_FIELD_PREFIX}{key}"] = value
    return {
        field: value
        for field, value in proposed.items()
        if field in ALLOWED_DEAL_FIELDS and value and current_deal_fields.get(field) != value
    }
