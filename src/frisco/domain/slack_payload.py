"""The dry-run Slack approval message, as Block Kit JSON. Pure: nothing is sent.

One section per proposed field (field, old value to new value), a context line with the
buyer's verified quote and its time, then Approve, Edit and Reject. Only fields whose quote
verifies against the transcript appear, so an invented quote can never reach the message.
Every string that is not a literal here is Slack-escaped (evidence._esc) and clipped to
Block Kit's limits. Button `action_id`s are fixed names; only the button value carries the
call id.
"""

from collections.abc import Mapping
from typing import Any

from frisco.domain.evidence import _esc, build_field_evidence, format_mmss
from frisco.domain.scoring import CallScore
from frisco.domain.transcript import Transcript

BUTTON_ACTION_IDS = ("frisco_approve", "frisco_edit", "frisco_reject")
BUTTON_LABELS = ("Approve", "Edit", "Reject")
MAX_BLOCKS = 50  # Slack's cap per message
MAX_TEXT = 3000  # section and context text, and the notification text
MAX_BUTTON_TEXT = 75
MAX_FIELDS = 20  # two blocks per field, plus header and actions: well under 50
_CLIP = 500  # characters per raw value; escaping can grow a string at most 5x


def _clip(text: str) -> str:
    return text if len(text) <= _CLIP else text[: _CLIP - 1] + "\u2026"


def _safe(text: str) -> str:
    return _esc(_clip(text))


def build_approval_payload(
    call_id: str,
    score: CallScore,
    transcript: Transcript,
    proposed: Mapping[str, str],
    current: Mapping[str, str],
) -> dict[str, Any]:
    evidence = build_field_evidence(score, proposed, transcript)[:MAX_FIELDS]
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
        old = current.get(e.field) or "(empty)"
        diff = f"*{_safe(e.field)}*: {_safe(old)} \u2192 {_safe(e.value)}"
        when = format_mmss(e.start)
        quote = f"\u201c{_safe(e.quote)}\u201d" + (f" at {when}" if when else "")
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
