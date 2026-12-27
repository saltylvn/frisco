"""The score stage: transcript id in, verified score and proposal stored.

Workflow, not an agent: fixed steps in code. The model is one step and may be swapped for
the rules scorer. Ids only come in; every write is insert-if-absent, so a redelivery is safe.
The transcript is untrusted and never logged or traced.
"""

import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any, NamedTuple, Protocol

from frisco.adapters.model import InvalidModelOutput, ModelScorer
from frisco.domain import (
    CallScore,
    CompetitorConfig,
    ReleaseConfig,
    Transcript,
    build_approval_payload,
    evidenced_fields,
    find_dates,
    flag_unverified,
    proposal_diff,
    verify_quote,
)
from frisco.domain.scoring import DATE_QUOTE_KEYS


class Outcome(StrEnum):
    SCORED = "scored"
    DEFERRED = "deferred"  # daily cap hit: the caller must not ack, the message stays queued


class Usage(NamedTuple):
    calls: int
    tokens: int


@dataclass(frozen=True)
class Caps:
    calls: int
    tokens: int

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Caps":
        """Both caps are required: no silent unlimited default for a paid-risk resource."""
        try:
            return cls(
                calls=int(env["FRISCO_DAILY_MODEL_CALLS"]),
                tokens=int(env["FRISCO_DAILY_MODEL_TOKENS"]),
            )
        except (KeyError, ValueError):
            raise ValueError(
                "FRISCO_DAILY_MODEL_CALLS and FRISCO_DAILY_MODEL_TOKENS must be set to integers"
            ) from None

    def reached(self, usage: Usage) -> bool:
        return usage.calls >= self.calls or usage.tokens >= self.tokens


class ScoreStore(Protocol):
    def get_transcript(self, call_id: str) -> dict[str, Any] | None: ...
    def usage_today(self) -> Usage: ...
    def insert_score(self, call_id: str, scorer: str, body: dict[str, Any]) -> bool: ...
    def insert_proposal(self, call_id: str, body: dict[str, Any]) -> bool: ...
    def insert_payload(self, call_id: str, body: dict[str, Any]) -> bool: ...
    def record_trace(
        self,
        *,
        run_id: str,
        step: str,
        status: str,
        duration_ms: int,
        call_id: str | None = None,
        tokens: int | None = None,
        error: BaseException | None = None,
    ) -> None: ...


def _ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def _dates_from_quotes(
    score: CallScore, transcript: Transcript, call_date: date | None
) -> CallScore:
    """Keep a next-step or close date only if its verified quote resolves to it.

    A quote that resolves to one other date wins over the model. With no date, several
    dates that all differ from the model's, or no call date: blank beats a guess.
    """
    quotes = dict(score.field_quotes)
    dates: dict[str, str] = {}
    for date_field, quote_key in DATE_QUOTE_KEYS.items():
        quote = quotes.get(quote_key, "")
        found: list[str] = []
        if call_date is not None and verify_quote(quote, transcript):
            found = list(dict.fromkeys(iso for _, iso in find_dates(quote, call_date)))
        value = getattr(score, date_field)
        if value not in found:
            value = found[0] if len(found) == 1 else ""
        dates[date_field] = value
        if not value:
            quotes.pop(quote_key, None)
    return score.model_copy(update={"field_quotes": quotes, **dates})


def score_call(
    call_id: str,
    *,
    store: ScoreStore,
    model: ModelScorer,
    fallback: ModelScorer,
    caps: Caps,
    run_id: str,
    current_deal_fields: Mapping[str, str] | None = None,
    competitors: CompetitorConfig | None = None,
    call_date: date | None = None,
    releases: ReleaseConfig | None = None,
    scorer_name: str = "model",
) -> Outcome:
    """Score one call. Raises on infrastructure errors so the queue retries the message.

    `scorer_name` says what `model` is. With "rules" no model is called, so the daily cap
    does not apply and the step is not traced (or counted) as model usage.
    """
    started = time.monotonic()
    uses_model = scorer_name != "rules"
    step = "model" if uses_model else "rules"
    if uses_model and caps.reached(store.usage_today()):
        store.record_trace(
            run_id=run_id, call_id=call_id, step="score", status="skipped", duration_ms=_ms(started)
        )
        return Outcome.DEFERRED

    body = store.get_transcript(call_id)
    if body is None:
        raise LookupError(f"no transcript for call {call_id}")
    transcript = Transcript.model_validate(body)

    model_started = time.monotonic()
    try:
        result = model.score(transcript)
        store.record_trace(
            run_id=run_id, call_id=call_id, step=step, status="ok",
            duration_ms=_ms(model_started), tokens=result.tokens, dropped=result.dropped,
        )  # fmt: skip
    except InvalidModelOutput as err:
        store.record_trace(
            run_id=run_id, call_id=call_id, step=step, status="error",
            duration_ms=_ms(model_started), tokens=err.tokens, error=err,
        )  # fmt: skip
        scorer_name = "rules"
        result = fallback.score(transcript)

    score = flag_unverified(
        result.score, transcript, competitors, call_date=call_date, releases=releases
    )
    score = _dates_from_quotes(score, transcript, call_date)
    current = current_deal_fields or {}
    # One evidenced set feeds both: what is stored as the proposal is exactly what the
    # approval message shows (a field with no verified quote is in neither).
    evidence = evidenced_fields(score, transcript, proposal_diff(current, score))
    proposal = {e.field: e.value for e in evidence}
    store.insert_score(call_id, scorer_name, score.model_dump())
    store.insert_proposal(call_id, {"fields": proposal})
    # Dry run: the Slack approval message is built and stored, never sent.
    store.insert_payload(call_id, build_approval_payload(call_id, evidence, current))
    store.record_trace(
        run_id=run_id, call_id=call_id, step="score", status="ok", duration_ms=_ms(started),
        tokens=result.tokens,
    )  # fmt: skip
    return Outcome.SCORED
