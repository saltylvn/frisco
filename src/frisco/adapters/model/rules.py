"""The rules scorer behind the model interface: keyword scoring, no model, zero tokens."""

from datetime import date

from frisco.adapters.model import ScoreResult
from frisco.domain import Rubric, Transcript, rules_score


class RulesScorer:
    def __init__(self, rubric: Rubric, call_date: date | None = None) -> None:
        self._rubric = rubric
        self._call_date = call_date  # None: stated dates stay blank (never guess)

    def score(self, transcript: Transcript) -> ScoreResult:
        score = rules_score(self._rubric, transcript, call_date=self._call_date)
        return ScoreResult(score=score, tokens=0)
