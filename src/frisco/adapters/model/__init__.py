"""The model port: one interface the score stage depends on.

Adapters: `rules.RulesScorer` (no model, the fallback) and `gemini.GeminiScorer`.
"""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from frisco.domain import CallScore, Transcript


@dataclass(frozen=True)
class ScoreResult:
    score: CallScore
    tokens: int
    dropped: int = 0  # optional items dropped from the reply: a count, never their text


class InvalidModelOutput(Exception):  # noqa: N818 - reads better than ...Error in the trace
    """The model replied, but not with a schema-valid score.

    Carries only the token count; never the reply or the transcript, so the message
    can be traced safely.
    """

    def __init__(self, tokens: int = 0) -> None:
        super().__init__("model output failed schema validation")
        self.tokens = tokens


@runtime_checkable
class ModelScorer(Protocol):
    def score(self, transcript: Transcript) -> ScoreResult: ...
