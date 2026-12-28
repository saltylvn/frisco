-- GH-282: cached enrichment, one row per company and source. `fields` holds untrusted data.
-- No foreign key on company_id yet: GH-281 creates the companies table and adds it.
CREATE TABLE enrichment_cache (
    company_id text NOT NULL,
    source     text NOT NULL,
    fields     jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, source)
);
