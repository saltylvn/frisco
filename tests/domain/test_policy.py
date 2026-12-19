import pytest

from frisco.domain import (
    ALLOWED_DEAL_FIELDS,
    LETTER_KEYS,
    MEDDICC_FIELDS,
    ApprovedDiff,
    CallScore,
    NextStepTask,
    Outcome,
    PipelineStage,
    approved_diff,
    auto_writes,
    idempotency_key,
    proposal_diff,
    propose_fields,
    write_decision,
)

TEXT = (
    "We need to cut costs by thirty percent. Our CFO signs off on budget. "
    "Let us meet next Friday. Move forward to proposal please."
)
PIPELINE = [
    PipelineStage(id="appointment"),
    PipelineStage(id="qualified"),
    PipelineStage(id="proposal"),
    PipelineStage(id="won", closed=True),
    PipelineStage(id="lost", closed=True),
]
OWNERS = {"o1": "U1"}
CURRENT = {"dealstage": "qualified", "hubspot_owner_id": "o1"}
QUOTE = "cut costs by thirty percent"


def score(**kw) -> CallScore:
    letters = {k: {"evidence_quote": "", "score": 0} for k in LETTER_KEYS}
    letters.update(kw.pop("letters", {}))
    return CallScore.model_validate({"letters": letters, **kw})


def metrics(n=2, quote=QUOTE, review=False):
    return {"metrics": {"evidence_quote": quote, "score": n, "needs_review": review}}


# AC1: MEDDICC fields in the allow-list, proposed from the score
def test_ac1_allow_list_has_seven_meddicc_fields():
    assert MEDDICC_FIELDS == tuple(f"frisco_meddicc_{k}" for k in LETTER_KEYS)
    assert len(MEDDICC_FIELDS) == 7 and set(MEDDICC_FIELDS) <= set(ALLOWED_DEAL_FIELDS)


def test_ac1_proposal_diff_proposes_meddicc():
    out = proposal_diff({}, score(letters=metrics(2)))
    assert out == {"frisco_meddicc_metrics": "2"}


# AC3: accuracy rules
def test_no_verified_quote_not_proposed():
    p = propose_fields(score(letters=metrics(2, quote="made up words")), TEXT, CURRENT, PIPELINE)
    assert p.fields == {}


def test_needs_review_letter_not_proposed():
    p = propose_fields(score(letters=metrics(2, review=True)), TEXT, CURRENT, PIPELINE)
    assert p.fields == {}


def test_meddicc_proposed_when_higher_with_quote():
    cur = CURRENT | {"frisco_meddicc_metrics": "1"}
    p = propose_fields(score(letters=metrics(2)), TEXT, cur, PIPELINE)
    assert p.fields == {"frisco_meddicc_metrics": "2"}
    assert p.quotes["frisco_meddicc_metrics"] == QUOTE


def test_meddicc_lower_is_risk_signal_not_proposal():
    cur = CURRENT | {"frisco_meddicc_metrics": "3"}
    p = propose_fields(score(letters=metrics(1)), TEXT, cur, PIPELINE)
    assert p.fields == {}
    got = [(r.field, r.current, r.scored) for r in p.risk_signals]
    assert got == [("frisco_meddicc_metrics", 3, 1)]


def test_meddicc_equal_not_proposed():
    cur = CURRENT | {"frisco_meddicc_metrics": "2"}
    p = propose_fields(score(letters=metrics(2)), TEXT, cur, PIPELINE)
    assert p.fields == {} and p.risk_signals == []


def stage(new, current="qualified", quote="Move forward to proposal please"):
    return propose_fields(
        score(suggested_stage=new, field_quotes={"dealstage": quote}),
        TEXT,
        {"dealstage": current},
        PIPELINE,
    ).fields


def test_stage_forward_in_pipeline_proposed():
    assert stage("proposal") == {"dealstage": "proposal"}


def test_stage_backward_or_same_not_proposed():
    assert stage("appointment") == {}
    assert stage("qualified") == {}


def test_stage_not_in_pipeline_not_proposed():
    assert stage("invented") == {}


def test_stage_closed_never_proposed():
    assert stage("won") == {} and stage("lost") == {}


def test_stage_without_verified_quote_not_proposed():
    assert stage("proposal", quote="nobody said this") == {}


def test_stage_unknown_current_not_proposed():
    assert stage("proposal", current="legacy") == {}


def dates(**kw):
    quotes = {"next_step_date": "meet next Friday", "closedate": "meet next Friday"}
    return propose_fields(score(field_quotes=quotes, **kw), TEXT, CURRENT, PIPELINE).fields


def test_dates_only_when_score_carries_one():
    assert dates() == {}
    assert dates(next_step_date="2026-12-25", close_date="2027-01-31") == {
        "next_step_date": "2026-12-25",
        "closedate": "2027-01-31",
    }


def test_malformed_date_not_proposed():
    assert dates(next_step_date="next Friday", close_date="2027-13-40") == {}


def test_next_step_needs_quote():
    s = score(next_steps=["Send pricing"], field_quotes={"next_step": "meet next Friday"})
    assert propose_fields(s, TEXT, CURRENT, PIPELINE).fields == {"next_step": "Send pricing"}
    assert propose_fields(score(next_steps=["Send pricing"]), TEXT, CURRENT, PIPELINE).fields == {}


# AC2 / AC4: write_decision and the approved diff
def decide(fields, snapshot=None, current=None, clicker="U1", tasks=()):
    return write_decision(
        CURRENT if snapshot is None else snapshot,
        CURRENT if current is None else current,
        ApprovedDiff(fields=fields, tasks=list(tasks)),
        clicker,
        OWNERS,
    )


def test_write_when_owner_and_fresh():
    d = decide({"dealstage": "proposal"})
    assert d.outcome is Outcome.WRITE and d.fields == {"dealstage": "proposal"}


def test_refuse_non_owner():
    assert decide({"dealstage": "proposal"}, clicker="U2").outcome is Outcome.REFUSE


def test_refuse_unknown_owner_fails_closed():
    cur = {"hubspot_owner_id": "zzz", "dealstage": "qualified"}
    assert decide({"dealstage": "proposal"}, current=cur).outcome is Outcome.REFUSE


def test_refuse_field_not_allow_listed():
    d = decide({"amount": "1000000"})
    assert d.outcome is Outcome.REFUSE and "amount" in d.reason


def test_empty_diff_writes_nothing():
    d = decide({})
    assert d.outcome is Outcome.REFUSE and d.fields == {} and d.tasks == []


def test_repropose_when_field_changed_since_snapshot():
    d = decide({"dealstage": "proposal"}, current=CURRENT | {"dealstage": "appointment"})
    assert d.outcome is Outcome.REPROPOSE and d.stale_fields == ["dealstage"]
    assert d.fields == {}


def test_reps_own_edit_never_overwritten():
    snap = CURRENT | {"next_step": "Call Tuesday"}
    cur = snap | {"next_step": "Rep wrote this"}
    d = decide({"next_step": "Send pricing"}, snapshot=snap, current=cur)
    assert d.outcome is Outcome.REPROPOSE and d.stale_fields == ["next_step"]


def test_unrelated_change_does_not_make_stale():
    d = decide({"dealstage": "proposal"}, current=CURRENT | {"amount": "5"})
    assert d.outcome is Outcome.WRITE


def test_one_task_allowed_two_refused():
    t = NextStepTask(title="Send pricing", due_date="2026-12-25")
    assert decide({}, tasks=[t]).outcome is Outcome.WRITE
    assert decide({"dealstage": "proposal"}, tasks=[t, t]).outcome is Outcome.REFUSE


PROPOSED = {"dealstage": "proposal", "next_step": "Send pricing", "frisco_meddicc_metrics": "2"}


def test_unticked_field_is_dropped():
    a = approved_diff(PROPOSED, ticked=["dealstage", "frisco_meddicc_metrics"])
    assert a.fields == {"dealstage": "proposal", "frisco_meddicc_metrics": "2"}


def test_edit_modal_value_replaces_proposed():
    a = approved_diff(PROPOSED, ticked=["next_step"], edits={"next_step": "Send pricing Monday"})
    assert a.fields == {"next_step": "Send pricing Monday"}


def test_field_outside_proposal_refused():
    with pytest.raises(ValueError):
        approved_diff(PROPOSED, ticked=["amount"])
    with pytest.raises(ValueError):
        approved_diff(PROPOSED, ticked=["dealstage"], edits={"amount": "1"})


@pytest.mark.parametrize("bad", ["9", "abc", "-1", "2.5", ""])
def test_bad_meddicc_edit_refused(bad):
    with pytest.raises(ValueError):
        approved_diff(
            PROPOSED, ticked=["frisco_meddicc_metrics"], edits={"frisco_meddicc_metrics": bad}
        )


@pytest.mark.parametrize("field", ["closedate", "next_step_date"])
def test_bad_date_edit_refused(field):
    proposed = {field: "2026-12-30"}
    with pytest.raises(ValueError):
        approved_diff(proposed, ticked=[field], edits={field: "next Friday"})
    ok = approved_diff(proposed, ticked=[field], edits={field: "2027-01-05"})
    assert ok.fields == {field: "2027-01-05"}


def test_valid_meddicc_edit_accepted():
    a = approved_diff(
        PROPOSED, ticked=["frisco_meddicc_metrics"], edits={"frisco_meddicc_metrics": "3"}
    )
    assert a.fields == {"frisco_meddicc_metrics": "3"}


# AC5: auto writes
def test_auto_writes_is_one_note_never_a_deal_property():
    champ = {"evidence_quote": "cfo", "score": 1, "needs_review": True}
    s = score(letters={**metrics(2), "champion": champ}, next_steps=["Send pricing"])
    n = auto_writes(s)
    assert n.next_steps == ["Send pricing"]
    assert n.quotes == {"metrics": QUOTE}
    assert "3/21" in n.summary
    assert not set(vars(n)) & set(ALLOWED_DEAL_FIELDS)


# AC6: idempotency key
def test_same_approval_same_key_other_approval_other_key():
    a = ApprovedDiff(fields={"dealstage": "proposal", "next_step": "x"})
    b = ApprovedDiff(fields={"next_step": "x", "dealstage": "proposal"})
    assert idempotency_key("call-1", a) == idempotency_key("call-1", b)
    assert idempotency_key("call-1", a) != idempotency_key("call-2", a)
    other = ApprovedDiff(fields={"dealstage": "won"})
    assert idempotency_key("call-1", a) != idempotency_key("call-1", other)
