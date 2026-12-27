-- GH-316: set once the broker confirmed the call's id on frisco.score; while NULL, a
-- redelivery publishes it. Transcripts from before this migration are NULL: one redelivery
-- publishes them once, which is harmless because scoring is idempotent.
ALTER TABLE transcripts ADD COLUMN score_published_at timestamptz;
