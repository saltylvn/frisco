-- Intake (GH-255 part 1): who the call is for, what was uploaded, when it happened, and
-- whether its queue message went out. All nullable: rows from before intake stay valid.
-- (deal_id, content_hash) makes a repeated upload find the same call.
-- published_at stays NULL until the broker confirmed the message, so a repeat upload can
-- re-publish a call whose publish failed.

ALTER TABLE calls
    ADD COLUMN deal_id      text,
    ADD COLUMN content_hash text,
    ADD COLUMN call_date    date,
    ADD COLUMN published_at timestamptz;

CREATE UNIQUE INDEX calls_deal_content_idx ON calls (deal_id, content_hash);
