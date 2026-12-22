"""Gemini adapter (free Developer API). The SDK import is isolated in `from_env`.

Rules: always `vertexai=False` (Vertex AI is paid); the key comes from the environment
only and is never logged, repr'd or put in an error; the model gets no tools.
"""

import json
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from frisco.adapters.model import InvalidModelOutput, ScoreResult
from frisco.adapters.model.prompt import build_prompt
from frisco.domain import CompetitorConfig, Rubric, Transcript, parse_call_score


class ModelConfigError(Exception):
    """A required setting is missing. Names the variable, never a value."""


class GeminiScorer:
    def __init__(
        self,
        client: Any,
        model: str,
        rubric: Rubric,
        competitors: CompetitorConfig | None = None,
    ) -> None:
        self._client = client
        self._model = model
        self._rubric = rubric
        self._competitors = competitors

    def __repr__(self) -> str:
        return f"GeminiScorer(model={self._model!r})"

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str],
        rubric: Rubric,
        competitors: CompetitorConfig | None = None,
    ) -> "GeminiScorer":
        key, model = env.get("GEMINI_API_KEY", ""), env.get("GEMINI_MODEL", "")
        for name, value in (("GEMINI_API_KEY", key), ("GEMINI_MODEL", model)):
            if not value:
                raise ModelConfigError(f"{name} is not set")
        from google import genai  # isolated: only this adapter needs the SDK

        return cls(genai.Client(api_key=key, vertexai=False), model, rubric, competitors)

    def score(self, transcript: Transcript) -> ScoreResult:
        response = self._client.models.generate_content(
            model=self._model,
            contents=build_prompt(self._rubric, transcript, self._competitors),
            config={"response_mime_type": "application/json", "temperature": 0},
        )
        usage = getattr(response, "usage_metadata", None)
        tokens = int(getattr(usage, "total_token_count", 0) or 0)
        try:
            score, dropped = parse_call_score(json.loads(response.text or ""))
        except (ValidationError, ValueError):
            # Drop the cause: pydantic errors can quote the model's (transcript-derived) reply.
            raise InvalidModelOutput(tokens=tokens) from None
        return ScoreResult(score=score, tokens=tokens, dropped=sum(dropped.values()))
