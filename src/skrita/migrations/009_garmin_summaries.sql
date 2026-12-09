ALTER TABLE sync_state ADD COLUMN key_expires_on TEXT;
CREATE TABLE provider_summaries (
    provider TEXT NOT NULL,
    account TEXT NOT NULL,
    external_id TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY(provider, account, external_id)
);
