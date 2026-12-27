"""A model that invents a quote: it must reach neither the stored proposal nor the message.

The real score path (`score_handler`, `score_call`, `PostgresScoreStore`) on real Postgres.
"""

import json
import warnings
from pathlib import Path

import psycopg

from frisco.adapters import repository as repo
from frisco.adapters.db import migrate
from frisco.adapters.model import ScoreResult
from frisco.adapters.model.rules import RulesScorer
from frisco.adapters.score_store import PostgresScoreStore
from frisco.domain import LETTER_KEYS, CallScore, LetterScore, Segment, Transcript, load_rubric
from frisco.entrypoints.cli import score_handler
from frisco.stages.score import Caps

RUBRIC = Path(__file__).resolve().parents[2] / "config" / "rubrics" / "meddicc.toml"
REAL = "The budget is approved for this quarter."
INVENTED = "We will sign the contract on Monday."


class InventingModel:
    """One honest field (metrics) and two backed only by words nobody said."""

    def score(self, transcript: Transcript) -> ScoreResult:
        letters = {k: LetterScore(evidence_quote="", score=0) for k in LETTER_KEYS}
        letters["metrics"] = LetterScore(evidence_quote=REAL, score=2)
        letters["champion"] = LetterScore(evidence_quote=INVENTED, score=3)
        score = CallScore(
            letters=letters,
            next_steps=["Countersign on Monday"],
            field_quotes={"next_step": INVENTED},
        )
        return ScoreResult(score=score, tokens=1)


def test_an_invented_quote_never_reaches_the_proposal_or_the_message() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        from testcontainers.community.postgres import PostgresContainer

    said = Transcript(segments=[Segment(start=0, end=1, text=REAL, speaker="prospect")])
    # The same pinned image as tests/integration.
    with PostgresContainer("postgres:16.6-alpine", driver=None) as pg:
        with psycopg.connect(pg.get_connection_url(driver=None), autocommit=True) as conn:
            migrate(conn)
            repo.insert_call(conn, "c1", "calls/c1.wav")
            repo.insert_transcript(conn, "c1", said.model_dump(mode="json"))
            score_handler(
                "c1",
                store=PostgresScoreStore(conn),
                model=InventingModel(),
                fallback=RulesScorer(load_rubric(RUBRIC)),
                caps=Caps(calls=10, tokens=1000),
            )
            proposal = conn.execute("SELECT body FROM proposals").fetchone()[0]
            payload = json.dumps(conn.execute("SELECT body FROM slack_payloads").fetchone()[0])

    assert proposal == {"fields": {"frisco_meddicc_metrics": "2"}}
    assert REAL in payload  # the message was built, so the absences below mean something
    for invented in (INVENTED, "Countersign on Monday", "frisco_meddicc_champion"):
        assert invented not in payload
