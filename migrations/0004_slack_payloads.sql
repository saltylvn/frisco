-- The dry-run Slack approval message (GH-255). Built after scoring and stored; M1 never
-- sends it. One row per call, written in the same transaction as the proposal.
CREATE TABLE slack_payloads (
    call_id    text PRIMARY KEY REFERENCES calls (call_id),
    status     text NOT NULL DEFAULT 'dry_run',
    body       jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
