-- Differences between Garmin and the library, found after import. Skrita reports
-- them and the owner decides; nothing here changes an activity by itself.
CREATE TABLE provider_changes (
    provider TEXT NOT NULL,
    account TEXT NOT NULL,
    external_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('deleted','sport','edited')),
    detail_json TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    resolved_at TEXT,
    resolution TEXT CHECK(resolution IN ('accepted','ignored','cleared')),
    PRIMARY KEY(provider, account, external_id, kind)
);
ALTER TABLE sync_state ADD COLUMN last_change_listing TEXT;
