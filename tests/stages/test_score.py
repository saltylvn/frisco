import re
from pathlib import Path

import pytest

from frisco.adapters.model import InvalidModelOutput, ScoreResult
from frisco.adapters.model.rules import RulesScorer
from frisco.domain import LETTER_KEYS, CallScore, LetterScore, Segment, Transcript, load_rubric
from frisco.stages.score import Caps, Outcome, Usage, score_call

RUBRIC = load_rubric(Path(__file__).resolve().parents[2] / "config" / "rubrics" / "meddicc.toml")
TEXT = "The budget is approved for this quarter. Our champion is Dana."
SECRET_TEXT = "ZEBRA-QUOKKA " + TEXT


class FakeStore:
    def __init__(self, usage: Usage | None = None, transcript: Transcript | None = None) -> None:
        self.usage = usage or Usage(0, 0)
        t = transcript or Transcript(segments=[Segment(start=0, end=1, text=SECRET_TEXT)])
        self.transcript = t.model_dump()
        self.scores: dict[str, tuple[str, dict]] = {}
        self.proposals: dict[str, dict] = {}
        self.payloads: dict[str, dict] = {}
        self.traces: list[dict] = []

    def get_transcript(self, call_id):
        return self.transcript

    def usage_today(self):
        return self.usage

    def insert_score(self, call_id, scorer, body):
        return self.scores.setdefault(call_id, (scorer, body)) == (scorer, body)

    def insert_proposal(self, call_id, body):
        self.proposals.setdefault(call_id, body)
        return True

    def insert_payload(self, call_id, body):
        self.payloads.setdefault(call_id, body)
        return True

    def record_trace(self, **kw):
        self.traces.append(kw)


def score_with(quote: str, n: int = 2) -> CallScore:
    return CallScore(letters={k: LetterScore(evidence_quote=quote, score=n) for k in LETTER_KEYS})


class FakeModel:
    def __init__(self, score: CallScore | None = None, error: Exception | None = None):
        self.score_value, self.error, self.calls = score, error, 0

    def score(self, transcript):
        self.calls += 1
        if self.error:
            raise self.error
        return ScoreResult(score=self.score_value, tokens=100)


CAPS = Caps(calls=10, tokens=1000)


def run(store, model, **kw):
    return score_call(
        "c1", store=store, model=model, fallback=RulesScorer(RUBRIC), caps=CAPS, run_id="r1", **kw
    )


def test_model_score_is_stored_with_a_proposal_and_traced():
    store, model = FakeStore(), FakeModel(score_with("The budget is approved for this quarter"))
    assert run(store, model) is Outcome.SCORED
    scorer, body = store.scores["c1"]
    assert scorer == "model"
    assert CallScore.model_validate(body).letters["metrics"].needs_review is False
    assert "c1" in store.proposals
    steps = {t["step"]: t for t in store.traces}
    assert steps["model"]["status"] == "ok" and steps["model"]["tokens"] == 100
    assert steps["score"]["status"] == "ok"


def test_unverifiable_quotes_are_marked_needs_review():
    store, model = FakeStore(), FakeModel(score_with("a made up quote nobody said"))
    run(store, model)
    letters = CallScore.model_validate(store.scores["c1"][1]).letters
    assert all(ls.needs_review for ls in letters.values())


def test_invalid_model_output_falls_back_to_rules_and_is_traced():
    store, model = FakeStore(), FakeModel(error=InvalidModelOutput(tokens=9))
    assert run(store, model) is Outcome.SCORED
    assert store.scores["c1"][0] == "rules"
    model_trace = next(t for t in store.traces if t["step"] == "model")
    assert model_trace["status"] == "error"
    assert model_trace["tokens"] == 9
    assert isinstance(model_trace["error"], InvalidModelOutput)


def test_other_model_errors_propagate_so_the_message_is_retried():
    store, model = FakeStore(), FakeModel(error=TimeoutError())
    with pytest.raises(TimeoutError):
        run(store, model)
    assert store.scores == {}


@pytest.mark.parametrize("usage", [Usage(10, 0), Usage(0, 1000), Usage(11, 5000)])
def test_daily_cap_stops_the_stage_and_leaves_the_message_queued(usage):
    store, model = FakeStore(usage=usage), FakeModel(score_with("x"))
    assert run(store, model) is Outcome.DEFERRED
    assert model.calls == 0
    assert store.scores == {} and store.proposals == {}
    assert [(t["step"], t["status"]) for t in store.traces] == [("score", "skipped")]


def test_under_the_cap_the_stage_runs():
    store, model = FakeStore(usage=Usage(9, 999)), FakeModel(score_with("x"))
    assert run(store, model) is Outcome.SCORED


def test_rerun_does_not_duplicate_rows():
    store, model = FakeStore(), FakeModel(score_with("The budget is approved"))
    run(store, model)
    run(store, model)
    assert len(store.scores) == 1 and len(store.proposals) == 1


def test_traces_never_contain_transcript_text():
    store, model = FakeStore(), FakeModel(error=InvalidModelOutput(tokens=1))
    run(store, model)
    assert "ZEBRA-QUOKKA" not in repr(store.traces)


def test_missing_transcript_raises():
    store = FakeStore()
    store.transcript = None
    with pytest.raises(LookupError):
        run(store, FakeModel(score_with("x")))


def test_caps_from_env():
    caps = Caps.from_env({"FRISCO_DAILY_MODEL_CALLS": "5", "FRISCO_DAILY_MODEL_TOKENS": "900"})
    assert caps == Caps(calls=5, tokens=900)
    with pytest.raises(ValueError):
        Caps.from_env({"FRISCO_DAILY_MODEL_CALLS": "x", "FRISCO_DAILY_MODEL_TOKENS": "1"})
    with pytest.raises(ValueError):
        Caps.from_env({})


def test_dropped_count_is_traced_on_the_model_step_and_no_item_text():
    store = FakeStore()
    model = FakeModel(score_with("The budget is approved"))
    model.score = lambda t: ScoreResult(score=model.score_value, tokens=5, dropped=3)
    run(store, model)
    assert next(t for t in store.traces if t["step"] == "model")["dropped"] == 3
    assert "ZEBRA-QUOKKA" not in repr(store.traces)


def test_the_dry_run_payload_is_stored_with_the_proposal_and_carries_only_quotes():
    store = FakeStore()
    run(store, FakeModel(score_with("The budget is approved for this quarter")))
    payload = store.payloads["c1"]
    assert payload["blocks"][-1]["type"] == "actions"
    dumped = str(payload)
    assert "The budget is approved for this quarter" in dumped
    assert "ZEBRA-QUOKKA" not in dumped  # transcript text outside a quote never appears
    assert len(store.proposals) == len(store.payloads) == 1
    run(store, FakeModel(score_with("The budget is approved for this quarter")))
    assert len(store.payloads) == 1  # a rerun adds nothing


def test_a_call_with_nothing_to_propose_still_stores_a_payload():
    store = FakeStore()
    run(store, FakeModel(score_with("this was never said", n=0)))
    assert "nothing to propose" in str(store.payloads["c1"]).lower()


def _shown_fields(payload):
    fields = {}
    for b in payload["blocks"]:
        if b["type"] == "section" and "\u2192" in b["text"]["text"]:
            m = re.match(r"\*(.+?)\*: .* \u2192 (.*)\Z", b["text"]["text"])
            fields[m.group(1)] = m.group(2)
    return fields


def test_the_stored_proposal_is_exactly_what_the_message_shows():
    letters = {k: LetterScore(evidence_quote="", score=0) for k in LETTER_KEYS}
    letters["metrics"] = LetterScore(evidence_quote="The budget is approved", score=2)
    sc = CallScore(
        letters=letters, next_steps=["Send a contract"], field_quotes={"next_step": "never said"}
    )
    store = FakeStore()
    run(store, FakeModel(sc))
    stored = store.proposals["c1"]["fields"]
    assert stored == {"frisco_meddicc_metrics": "2"}  # next_step has no verified quote
    assert _shown_fields(store.payloads["c1"]) == stored


def test_a_reviewed_down_letter_with_a_current_value_is_in_neither():
    letters = {k: LetterScore(evidence_quote="", score=0) for k in LETTER_KEYS}
    letters["champion"] = LetterScore(evidence_quote="never said", score=3)  # unverifiable
    store = FakeStore()
    run(
        store,
        FakeModel(CallScore(letters=letters)),
        current_deal_fields={"frisco_meddicc_champion": "2"},
    )
    assert "frisco_meddicc_champion" not in store.proposals["c1"]["fields"]
    assert "frisco_meddicc_champion" not in str(store.payloads["c1"])


def test_the_field_cap_cannot_separate_the_proposal_from_the_message(monkeypatch):
    from frisco.domain import slack_payload

    monkeypatch.setattr(slack_payload, "MAX_FIELDS", 1)
    store = FakeStore()
    run(store, FakeModel(score_with("The budget is approved for this quarter")))
    stored = store.proposals["c1"]["fields"]
    assert len(stored) == 1
    assert _shown_fields(store.payloads["c1"]) == stored
