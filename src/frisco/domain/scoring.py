"""MEDDICC rubric, score schema, rules scorer and proposal diff.

Pure functions; the only I/O is `load_rubric`, which reads one TOML file with stdlib tomllib.
"""

import re
import tomllib
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from frisco.domain.dates import find_dates
from frisco.domain.mentions import MAX_MENTIONS, CompetitorConfig, Mention, name_in
from frisco.domain.openings import MAX_OPENINGS, Opening, ReleaseConfig
from frisco.domain.transcript import Speaker, Transcript, verify_quote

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


SUMMARY_MAX_CHARS = 600
MAX_COMMITMENTS = 10
MIN_COMMITMENT_WORDS = 4  # "Will do." names no deliverable, so it is not a commitment
# A hedge turns a promise into a hope: such a quote never counts.
_HEDGES = (
    "maybe", "might", "perhaps", "probably", "hopefully", "i think", "we'll see",
    "try to", "look into", "see if", "possibly",
)  # fmt: skip
# CallScore date field -> the field_quotes key that must back it (the HubSpot field names).
DATE_QUOTE_KEYS = {"next_step_date": "next_step_date", "close_date": "closedate"}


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
    # 3 to 5 bullets, under 600 characters in all; empty when no summary was produced.
    summary: list[str] = Field(default_factory=list)
    # Verbatim quotes of what the rep or company committed to (feature, date, price, resource).
    commitments: list[str] = Field(default_factory=list, max_length=MAX_COMMITMENTS)
    # Competitors and objections the buyer raised, each with their verified quote.
    mentions: list[Mention] = Field(default_factory=list, max_length=MAX_MENTIONS)
    # Conditions to come back, other teams, referrals and "do not contact", each with its quote.
    openings: list[Opening] = Field(default_factory=list, max_length=MAX_OPENINGS)

    @field_validator("commitments")
    @classmethod
    def _commitments_not_blank(cls, v: list[str]) -> list[str]:
        if any(not c.strip() for c in v):
            raise ValueError("commitments must be non-blank quotes")
        return v

    @field_validator("summary")
    @classmethod
    def _summary_shape(cls, v: list[str]) -> list[str]:
        if not v:
            return v
        if not 3 <= len(v) <= 5 or any(not b.strip() for b in v):
            raise ValueError("summary must be 3 to 5 non-blank bullets")
        if sum(len(b) for b in v) >= SUMMARY_MAX_CHARS:
            raise ValueError(f"summary must be under {SUMMARY_MAX_CHARS} characters in all")
        return v

    @model_validator(mode="after")
    def _date_needs_quote(self) -> "CallScore":
        for date_field, quote_key in DATE_QUOTE_KEYS.items():
            if (
                getattr(self, date_field).strip()
                and not self.field_quotes.get(quote_key, "").strip()
            ):
                raise ValueError(f"{date_field} needs a quote in field_quotes[{quote_key!r}]")
        return self

    @field_validator("letters")
    @classmethod
    def _all_seven_letters(cls, v: dict[str, LetterScore]) -> dict[str, LetterScore]:
        if set(v) != set(LETTER_KEYS):
            raise ValueError(f"letters must be exactly {sorted(LETTER_KEYS)}")
        return v


def parse_call_score(raw: Any) -> tuple[CallScore, dict[str, int]]:
    """Validate a model reply, dropping optional list items instead of failing the whole score.

    A mention or opening that fails its own schema is dropped, then the lists are trimmed
    to their caps (first kept). Letters, summary and the rest still raise ValidationError.
    Returns the score and how many items were dropped per list (only non-zero counts); the
    counts are numbers, never item text, so they are safe to trace.
    """
    if not isinstance(raw, dict):
        return CallScore.model_validate(raw), {}
    raw = dict(raw)
    dropped: dict[str, int] = {}
    for key, cap, valid in (
        ("mentions", MAX_MENTIONS, _is_valid_mention),
        ("commitments", MAX_COMMITMENTS, _is_valid_commitment),
        ("openings", MAX_OPENINGS, _is_valid_opening),
    ):
        items = raw.get(key)
        if not isinstance(items, list):
            continue  # missing or the wrong shape: let CallScore decide
        if key == "openings":  # triggers are set by verification, never taken from the model
            items = [
                {k: v for k, v in i.items() if k not in ("date", "feature")}
                if isinstance(i, dict)
                else i
                for i in items
            ]
        kept = [i for i in items if valid(i)]
        if key == "openings":  # a "do not contact" must survive the cap
            kept = [i for i in kept if i["kind"] == "do_not_contact"] + [
                i for i in kept if i["kind"] != "do_not_contact"
            ]
        kept = kept[:cap]
        if len(kept) != len(items):
            dropped[key] = len(items) - len(kept)
        raw[key] = kept
    return CallScore.model_validate(raw), dropped


def _is_valid_mention(item: Any) -> bool:
    try:
        Mention.model_validate(item)
    except ValidationError:
        return False
    return True


def _is_valid_opening(item: Any) -> bool:
    try:
        Opening.model_validate(item)
    except ValidationError:
        return False
    return True


def _is_valid_commitment(item: Any) -> bool:
    return isinstance(item, str) and bool(item.strip())


_HEDGE_RE = re.compile(r"\b(?:" + "|".join(re.escape(h) for h in _HEDGES) + r")\b")


def is_concrete_commitment(quote: str) -> bool:
    """A promise worth carrying into a handoff: long enough to name a deliverable, not hedged.

    Hedges match whole words only ("country to" is not "try to"); curly apostrophes count as
    straight ones.
    """
    low = quote.casefold().replace("\u2019", "'")
    return len(quote.split()) >= MIN_COMMITMENT_WORDS and not _HEDGE_RE.search(low)


def _rep_view(transcript: Transcript | str) -> Transcript | str:
    """Only what the rep said, when segments carry speaker labels; else the transcript as is."""
    if isinstance(transcript, str) or not any(s.speaker for s in transcript.segments):
        return transcript
    return Transcript(segments=[s for s in transcript.segments if s.speaker == Speaker.REP])


def _prospect_view(transcript: Transcript | str) -> Transcript | str:
    """Only what the buyer said, when segments carry speaker labels; else the transcript as is."""
    if isinstance(transcript, str) or not any(s.speaker for s in transcript.segments):
        return transcript
    return Transcript(segments=[s for s in transcript.segments if s.speaker == Speaker.PROSPECT])


def _verified_mentions(
    mentions: list[Mention], transcript: Transcript | str, competitors: CompetitorConfig | None
) -> list[Mention]:
    """Mentions whose quote the buyer said (or, unlabelled, appears in the call), deduplicated.

    A competitor name must appear inside its own verified quote. A configured name counts when
    its name or any alias is in the quote, and is stored under the configured name.
    """
    buyer_said = _prospect_view(transcript)
    labelled = buyer_said is not transcript
    out: dict[tuple[str, str, str], Mention] = {}
    for m in mentions:
        if not verify_quote(m.quote, buyer_said):
            continue
        name = m.name.strip()
        if m.kind == "competitor":
            canonical = competitors.canonical(name) if competitors else None
            if canonical:
                # Configured: its name or one of its aliases must be inside the quote too.
                if competitors is None or canonical not in competitors.find_in(m.quote):
                    continue
                name = canonical
            elif not name_in(name, m.quote):
                continue
        kept = m.model_copy(
            update={
                "name": name,
                "quote": m.quote.strip(),
                "speaker": Speaker.PROSPECT if labelled else None,
            }
        )
        out.setdefault((kept.kind, _mention_key(kept), kept.quote), kept)
    return list(out.values())


def _mention_key(m: Mention) -> str:
    return (m.name if m.kind == "competitor" else str(m.type)).casefold()


def _verified_openings(
    openings: list[Opening],
    transcript: Transcript | str,
    call_date: date | None,
    releases: ReleaseConfig | None,
) -> list[Opening]:
    """Openings whose quote the buyer said, deduplicated, with triggers taken from the quote.

    A revisit gets a date only when the quote states a resolvable one (needs the call date) and
    a feature only when a configured name or alias is inside it; the model's own values are
    ignored. Other kinds carry no trigger.
    """
    buyer_said = _prospect_view(transcript)
    out: dict[tuple[str, str], Opening] = {}
    for o in openings:
        quote = o.quote.strip()
        if not verify_quote(quote, buyer_said):
            continue
        when, feature = "", ""
        if o.kind == "revisit":
            found = find_dates(quote, call_date) if call_date else []
            # Only dates after the call count; two different ones are ambiguous: no date.
            later = {iso for _, iso in found if call_date and date.fromisoformat(iso) > call_date}
            when = next(iter(later)) if len(later) == 1 else ""
            named = releases.find_in(quote) if releases else []
            feature = named[0] if named else ""
        out.setdefault(
            (o.kind, quote), Opening(kind=o.kind, quote=quote, date=when, feature=feature)
        )
    return list(out.values())


def flag_unverified(
    score: CallScore,
    transcript: Transcript | str,
    competitors: CompetitorConfig | None = None,
    call_date: date | None = None,
    releases: ReleaseConfig | None = None,
) -> CallScore:
    """Return a copy where every letter with a quote that fails verify_quote needs review.

    A letter scored 0 with a blank quote claims no evidence, so it is not flagged.
    A stated date whose quote is not in the transcript is dropped (blank beats a guess).
    A commitment is kept only if its quote verifies in the rep's own segments, is concrete
    (not vague or hedged) and is not a repeat.
    A mention is kept only if its quote verifies in the buyer's own segments and a competitor
    name (or a configured alias) is inside that quote; each kept mention records who said it.
    An opening is kept only if its quote verifies in the buyer's own segments; its date and
    feature come from the quote.
    """
    rep_said = _rep_view(transcript)
    commitments = list(
        dict.fromkeys(
            c.strip()
            for c in score.commitments
            if verify_quote(c, rep_said) and is_concrete_commitment(c)
        )
    )
    dropped: dict[str, str] = {}
    quotes = dict(score.field_quotes)
    for date_field, quote_key in DATE_QUOTE_KEYS.items():
        if getattr(score, date_field) and not verify_quote(quotes.get(quote_key, ""), transcript):
            dropped[date_field] = ""
            quotes.pop(quote_key, None)
    letters: dict[str, LetterScore] = {}
    for key, ls in score.letters.items():
        claims_evidence = bool(ls.evidence_quote.strip()) or ls.score > 0
        bad = claims_evidence and not verify_quote(ls.evidence_quote, transcript)
        letters[key] = ls.model_copy(update={"needs_review": ls.needs_review or bad})
    return score.model_copy(
        update={
            "letters": letters,
            "field_quotes": quotes,
            "commitments": commitments,
            "mentions": _verified_mentions(score.mentions, transcript, competitors),
            "openings": _verified_openings(score.openings, transcript, call_date, releases),
            **dropped,
        }
    )


def _sentences(text: str) -> list[str]:
    parts = text.replace("?", ".").replace("!", ".").split(".")
    return [" ".join(p.split()) for p in parts if p.strip()]


_NEXT_STEP_CUES = ("send", "meet", "call", "follow up", "demo", "schedule", "next step")
_CLOSE_CUES = ("decide", "decision", "sign", "close", "purchase", "contract", "go live", "live by")


def _stated_dates(sentences: list[str], call_date: date) -> tuple[dict[str, str], dict[str, str]]:
    """First cue sentence with a resolvable date phrase per date field: (dates, quotes)."""
    dates: dict[str, str] = {}
    quotes: dict[str, str] = {}
    for date_field, cues in (("next_step_date", _NEXT_STEP_CUES), ("close_date", _CLOSE_CUES)):
        for s in sentences:
            found = find_dates(s, call_date)
            if found and any(c in s.casefold() for c in cues):
                dates[date_field] = found[0][1]
                quotes[DATE_QUOTE_KEYS[date_field]] = s
                break
    return dates, quotes


def _rules_mentions(transcript: Transcript | str, competitors: CompetitorConfig) -> list[Mention]:
    """Configured competitor names in the buyer's sentences; the sentence is the quote."""
    buyer_said = _prospect_view(transcript)
    speaker = Speaker.PROSPECT if buyer_said is not transcript else None
    text = buyer_said if isinstance(buyer_said, str) else buyer_said.text
    found: dict[tuple[str, str], Mention] = {}
    for sentence in _sentences(text):
        for name in competitors.find_in(sentence):
            found.setdefault(
                (name, sentence),
                Mention(kind="competitor", name=name, quote=sentence, speaker=speaker),
            )
    return list(found.values())[:MAX_MENTIONS]


def rules_score(
    rubric: Rubric,
    transcript: Transcript | str,
    call_date: date | None = None,
    competitors: CompetitorConfig | None = None,
) -> CallScore:
    """Keyword-only fallback score: no model. Score = distinct keywords hit, capped at 3.

    The evidence quote is the first sentence containing a hit, so it always verifies.
    With a call date, stated next-step and close dates are filled from the same phrases the
    model prompt asks for; without one, they stay blank.
    With a competitor config, names and aliases found in buyer sentences become mentions.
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
    dates, quotes = _stated_dates(sentences, call_date) if call_date else ({}, {})
    return CallScore(
        letters=letters,
        next_steps=[f"Ask about {g}" for g in gaps],
        suggested_stage="",
        field_quotes=quotes,
        mentions=_rules_mentions(transcript, competitors) if competitors else [],
        **dates,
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
