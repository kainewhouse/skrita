ALTER TABLE sync_state ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1;
ALTER TABLE sync_state ADD COLUMN last_attempt TEXT;
CREATE TABLE provider_failures (
    provider TEXT NOT NULL,
    account TEXT NOT NULL,
    external_id TEXT NOT NULL,
    attempts INTEGER NOT NULL,
    error TEXT NOT NULL,
    last_attempt TEXT NOT NULL,
    PRIMARY KEY(provider, account, external_id)
);
