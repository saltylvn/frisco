-- Frisco M1 schema. Postgres is the source of truth for calls, transcripts,
-- scores, proposals and trace. One row per call per stage (the primary key),
-- so a redelivered message cannot duplicate a row.

CREATE TABLE calls (
    call_id    text PRIMARY KEY,
    audio_key  text NOT NULL,
    status     text NOT NULL DEFAULT 'received',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE transcripts (
    call_id    text PRIMARY KEY REFERENCES calls (call_id),
    body       jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE scores (
    call_id    text PRIMARY KEY REFERENCES calls (call_id),
    scorer     text NOT NULL,
    body       jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE proposals (
    call_id    text PRIMARY KEY REFERENCES calls (call_id),
    status     text NOT NULL DEFAULT 'proposed',
    body       jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Trace holds ids and measurements only. There is deliberately no column for
-- transcript text; error_summary is an exception type name, never a message.
CREATE TABLE trace (
    id            bigserial PRIMARY KEY,
    run_id        text NOT NULL,
    call_id       text,
    step          text NOT NULL,
    status        text NOT NULL CHECK (status IN ('ok', 'error', 'skipped')),
    duration_ms   integer NOT NULL CHECK (duration_ms >= 0),
    tokens        integer CHECK (tokens >= 0),
    error_summary text CHECK (char_length(error_summary) <= 200),
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX trace_run_id_idx ON trace (run_id);
