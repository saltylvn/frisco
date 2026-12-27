"""The `frisco score` worker (GH-315): the call date and the FRISCO_SCORER switch."""

import contextlib
import json
import logging
import sys
from datetime import date
from types import SimpleNamespace

import pytest

from frisco.adapters import db, queue, score_store
from frisco.adapters.model import InvalidModelOutput, ScoreResult
from frisco.adapters.model.gemini import GeminiScorer
from frisco.domain import LETTER_KEYS, CallScore, Segment, Speaker, Transcript
from frisco.entrypoints.cli import main
from frisco.stages.score import Usage

CALL_DATE = date(2026, 12, 1)
NEXT_STEP = "I'll send the plan by Friday."
CLOSE = "We have to decide by the end of March."
REVISIT = "Come back to us on January 15 and we can restart the review."
NO_DATE = "The committee still has to approve the budget."
TWO_DATES = "Our board can decide on January 15 or at the end of February."


LINES = (NEXT_STEP, CLOSE, REVISIT, NO_DATE, TWO_DATES)


def _transcript(texts: tuple[str, ...] = LINES) -> Transcript:
    lines = [(Speaker.REP if t == NEXT_STEP else Speaker.PROSPECT, t) for t in texts]
    return Transcript(
        segments=[Segment(start=i, end=i + 1, text=t, speaker=s) for i, (s, t) in enumerate(lines)]
    )


class Store:
    """In-memory ScoreStore; like Postgres, only `model` trace rows count as usage."""

    def __init__(
        self, call_date: date | None = CALL_DATE, used: int = 0, lines: tuple[str, ...] = LINES
    ) -> None:
        self.lines = lines
        self.proposals: list[dict] = []
        self.payloads: list[dict] = []
        self.call_date = call_date
        self.used = used
        self.scores: list[tuple[str, dict]] = []
        self.steps: list[str] = []

    def get_call_date(self, call_id):
        return self.call_date

    def get_transcript(self, call_id):
        return _transcript(self.lines).model_dump()

    def usage_today(self):
        return Usage(self.used + self.steps.count("model"), 0)

    def insert_score(self, call_id, scorer, body):
        self.scores.append((scorer, body))
        return True

    def insert_proposal(self, call_id, body):
        self.proposals.append(body)
        return True

    def insert_payload(self, call_id, body):
        self.payloads.append(body)
        return True

    def record_trace(self, **kw):
        self.steps.append(kw["step"])


class Model:
    """A model reply; by default with the dates the call states."""

    def __init__(self, close: tuple[str, str] = ("2027-03-31", CLOSE),
                 next_step: tuple[str, str] = ("2026-12-04", NEXT_STEP)) -> None:  # fmt: skip
        self.close, self.next_step = close, next_step

    def score(self, transcript):
        score = CallScore.model_validate(
            {
                "letters": {k: {"evidence_quote": CLOSE, "score": 1} for k in LETTER_KEYS},
                "next_step_date": self.next_step[0],
                "close_date": self.close[0],
                "field_quotes": {"next_step_date": self.next_step[1], "closedate": self.close[1]},
                "openings": [{"kind": "revisit", "quote": REVISIT}],
            }
        )
        return ScoreResult(score=score, tokens=10)


class BadModel:
    def score(self, transcript):
        raise InvalidModelOutput(tokens=3)


@pytest.fixture
def env(monkeypatch, caplog):
    caplog.set_level(logging.NOTSET, logger="frisco")  # restored after the test
    monkeypatch.setenv("FRISCO_RABBITMQ_URL", "amqp://guest:guest@localhost/")
    monkeypatch.setenv("FRISCO_DATABASE_URL", "postgresql://u:p@localhost/db")
    monkeypatch.setenv("FRISCO_DAILY_MODEL_CALLS", "1")
    monkeypatch.setenv("FRISCO_DAILY_MODEL_TOKENS", "1000")
    monkeypatch.delenv("FRISCO_SCORER", raising=False)
    return monkeypatch


def _run(env, store: Store, model: object = None) -> queue.HandlerResult:
    """Run `frisco score` over one message with fake broker, database and Gemini."""
    results: list[queue.HandlerResult] = []

    def consume(ch, stage, handler, **kw):
        results.append(handler("c1"))
        return 1

    if model is not None:
        env.setattr(GeminiScorer, "from_env", classmethod(lambda cls, *a, **k: model))
    env.setattr(queue, "connect", lambda: SimpleNamespace(channel=str, close=lambda: None))
    env.setattr(queue, "declare", lambda ch: None)
    env.setattr(queue, "consume", consume)
    env.setattr(db, "connect", lambda: contextlib.nullcontext())
    env.setattr(score_store, "PostgresScoreStore", lambda conn: store)
    assert main(["score"]) == 0
    return results[0]


def _rules_mode(env) -> None:
    """Rules mode with no Gemini key and no google-genai to import."""

    def never(cls, *a, **k):
        raise AssertionError("the rules scorer must not build the Gemini adapter")

    env.setenv("FRISCO_SCORER", "rules")
    env.delenv("GEMINI_API_KEY", raising=False)
    env.delenv("GEMINI_MODEL", raising=False)
    env.setitem(sys.modules, "google", None)  # any import of it now raises
    env.setitem(sys.modules, "google.genai", None)
    env.setattr(GeminiScorer, "from_env", classmethod(never))


def _dates(body: dict) -> tuple[str, str, list[str]]:
    return body["next_step_date"], body["close_date"], [o["date"] for o in body["openings"]]


def test_the_model_path_uses_the_call_date_for_the_revisit_date(env):
    store = Store()
    _run(env, store, Model())
    assert _dates(store.scores[0][1]) == ("2026-12-04", "2027-03-31", ["2027-01-15"])


def test_the_model_path_without_a_call_date_leaves_every_date_blank(env):
    store = Store(call_date=None)
    _run(env, store, Model())
    body = store.scores[0][1]
    assert _dates(body) == ("", "", [""])
    assert body["field_quotes"] == {}


@pytest.mark.parametrize(
    ("call_date", "want"),
    [(CALL_DATE, ("2026-12-04", "2027-03-31", [])), (None, ("", "", []))],
)
@pytest.mark.parametrize("mode", ["fallback", "rules"])
def test_the_rules_path_resolves_dates_only_with_a_call_date(env, mode, call_date, want):
    store = Store(call_date=call_date)
    if mode == "rules":
        _rules_mode(env)
        _run(env, store)
    else:
        _run(env, store, BadModel())
    scorer, body = store.scores[0]
    assert scorer == "rules"
    assert _dates(body) == want


def test_a_rules_run_skips_the_model_cap_and_is_stored_as_rules_not_model_usage(env):
    _rules_mode(env)
    store = Store(used=5)  # over the cap of 1
    assert _run(env, store) is queue.HandlerResult.DONE
    assert store.scores[0][0] == "rules"
    assert "model" not in store.steps and "rules" in store.steps
    assert store.usage_today() == Usage(5, 0)


@pytest.mark.parametrize("value", [None, "gemini"])
def test_a_model_run_is_stored_as_model_and_counts_usage(env, value):
    if value:
        env.setenv("FRISCO_SCORER", value)
    store = Store()
    assert _run(env, store, Model()) is queue.HandlerResult.DONE
    assert store.scores[0][0] == "model"
    assert store.usage_today().calls == 1


def test_a_model_run_still_defers_at_the_cap(env):
    store = Store(used=1)
    assert _run(env, store, Model()) is queue.HandlerResult.DEFERRED
    assert store.scores == []


@pytest.mark.parametrize("value", ["openai", "", "Rules"])
def test_an_unknown_scorer_exits_2_naming_the_variable(env, capsys, value):
    env.setenv("FRISCO_SCORER", value)
    assert main(["score"]) == 2
    err = capsys.readouterr().err
    assert "FRISCO_SCORER" in err and "Traceback" not in err


@pytest.mark.parametrize("scorer", ["gemini", "rules"])
def test_the_active_scorer_is_logged_at_start(env, caplog, scorer):
    root_level = logging.getLogger().level
    if scorer == "rules":
        _rules_mode(env)
        _run(env, Store())
    else:
        _run(env, Store(), Model())
    assert ("frisco.score", logging.INFO, f"scorer: {scorer}") in caplog.record_tuples
    assert logging.getLogger("frisco").level == logging.INFO
    assert logging.getLogger().level == root_level


@pytest.mark.parametrize(
    ("close", "want"),
    [
        (("2025-03-31", CLOSE), "2027-03-31"),  # wrong model date: the quote wins
        (("2027-03-31", NO_DATE), ""),  # a verified quote with no date in it
        (("2027-02-28", TWO_DATES), "2027-02-28"),  # one of the two stated dates
        (("2027-01-15", TWO_DATES), "2027-01-15"),
        (("2027-03-31", TWO_DATES), ""),  # neither of them: never pick one
    ],
)
def test_the_model_close_date_must_agree_with_its_quote(env, close, want):
    store = Store()
    _run(env, store, Model(close=close))
    body = store.scores[0][1]
    assert body["close_date"] == want
    assert ("closedate" in body["field_quotes"]) is bool(want)


@pytest.mark.parametrize("given", ["", "2020-01-03"])
def test_a_relative_phrase_resolves_on_the_model_path(env, given):
    store = Store()
    _run(env, store, Model(next_step=(given, NEXT_STEP)))
    assert store.scores[0][1]["next_step_date"] == "2026-12-04"


def test_the_stored_proposal_and_payload_carry_the_corrected_date(env):
    store = Store()
    _run(env, store, Model(close=("2025-03-31", CLOSE)))
    assert store.proposals[0]["fields"]["closedate"] == "2027-03-31"
    payload = json.dumps(store.payloads[0])
    assert "2027-03-31" in payload and "2025-03-31" not in payload


def test_the_rules_path_keeps_the_first_of_two_dates(env):
    _rules_mode(env)
    store = Store(lines=(TWO_DATES,))
    _run(env, store)
    assert store.scores[0][1]["close_date"] == "2027-01-15"
