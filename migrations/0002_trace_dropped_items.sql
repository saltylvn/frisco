-- How many optional model-reply items (mentions, commitments) were dropped before the
-- score was validated. A count only: never the item text, which is transcript-derived.
ALTER TABLE trace ADD COLUMN dropped_items integer CHECK (dropped_items >= 0);
