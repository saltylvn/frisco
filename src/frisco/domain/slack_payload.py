"""The dry-run Slack approval message, as Block Kit JSON. Pure: nothing is sent.

One section per proposed field (field, old value to new value), a context line with the
buyer's verified quote and its time, then Approve, Edit and Reject. Only fields whose quote
verifies against the transcript appear, so an invented quote can never reach the message.
Every string that is not a literal here is Slack-escaped (evidence._esc) and bounded to
Block Kit's limits after escaping; a cut old value or quote says so. A proposed value too
long to show in full is not proposed at all, so the rep never approves unseen text.
Button `action_id`s are fixed names; only the button value carries
the call id.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from frisco.domain.evidence import FieldEvidence, _esc, build_field_evidence, format_mmss
from frisco.domain.scoring import CallScore
from frisco.domain.transcript import Transcript

BUTTON_ACTION_IDS = ("frisco_approve", "frisco_edit", "frisco_reject")
BUTTON_LABELS = ("Approve", "Edit", "Reject")
MAX_BLOCKS = 50  # Slack's cap per message
MAX_TEXT = 3000  # section and context text, and the notification text
MAX_BUTTON_TEXT = 75
MAX_FIELDS = 20  # two blocks per field, plus header and actions: well under 50
MAX_VALUE = 400  # a proposed value longer than this is not proposed: it must show in full
# Escaped budgets. Worst section: 100 + 500 + 5 x 400 + markers and glue < 3000.
_NAME_BUDGET = 100
_OLD_BUDGET = 500
_QUOTE_BUDGET = 2000


def _esc_cut(text: str, budget: int) -> str:
    """Slack-escape `text`, stopping before the escaped result passes `budget` characters
    (so an entity like &amp; is never cut in half) and saying how much was left out."""
    out: list[str] = []
    used = 0
    for i, ch in enumerate(text):
        piece = _esc(ch)
        if used + len(piece) > budget:
            return "".join(out) + f"\u2026 (cut, {len(text) - i} more characters)"
        out.append(piece)
        used += len(piece)
    return "".join(out)


def evidenced_fields(
    score: CallScore, transcript: Transcript, proposed: Mapping[str, str]
) -> list[FieldEvidence]:
    """The one set both the stored proposal and the message are made from: fields whose
    quote verifies, whose value shows in full, capped at MAX_FIELDS."""
    verified = build_field_evidence(score, proposed, transcript)
    return [e for e in verified if len(e.value) <= MAX_VALUE][:MAX_FIELDS]


def build_approval_payload(
    call_id: str, evidence: Sequence[FieldEvidence], current: Mapping[str, str]
) -> dict[str, Any]:
    header = {
        "type": "header",
        "text": {"type": "plain_text", "text": "Frisco: proposed deal update"},
    }
    if not evidence:
        return {
            "text": "Frisco: nothing to propose for this call",
            "blocks": [
                header,
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "Nothing to propose for this call."},
                },
            ],
        }
    blocks: list[dict[str, Any]] = [header]
    for e in evidence:
        old = _esc_cut(current.get(e.field) or "(empty)", _OLD_BUDGET)
        new = _esc_cut(e.value, 5 * MAX_VALUE)  # never cut: evidenced_fields caps the length
        diff = f"*{_esc_cut(e.field, _NAME_BUDGET)}*: {old} \u2192 {new}"
        when = format_mmss(e.start)
        quote = f"\u201c{_esc_cut(e.quote, _QUOTE_BUDGET)}\u201d" + (f" at {when}" if when else "")
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": diff}})
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": quote}]})
    blocks.append(
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": label[:MAX_BUTTON_TEXT]},
                    "action_id": action_id,
                    "value": call_id,
                }
                for label, action_id in zip(BUTTON_LABELS, BUTTON_ACTION_IDS, strict=True)
            ],
        }
    )
    return {"text": f"Frisco proposes {len(evidence)} deal update(s)", "blocks": blocks}
