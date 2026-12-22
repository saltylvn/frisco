"""The rules scorer behind the model interface: keyword scoring, no model, zero tokens."""

from frisco.adapters.model import ScoreResult
from frisco.domain import Rubric, Transcript, rules_score


class RulesScorer:
    def __init__(self, rubric: Rubric) -> None:
        self._rubric = rubric

    def score(self, transcript: Transcript) -> ScoreResult:
        return ScoreResult(score=rules_score(self._rubric, transcript), tokens=0)
