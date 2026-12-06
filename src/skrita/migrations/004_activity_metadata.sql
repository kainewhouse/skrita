ALTER TABLE activities ADD COLUMN metadata_revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE activities ADD COLUMN analysis_input_json TEXT;
CREATE TABLE activity_overrides (
    activity_id TEXT PRIMARY KEY REFERENCES activities(id),
    name TEXT,
    sport TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE activity_edits (
    activity_id TEXT NOT NULL REFERENCES activities(id),
    revision INTEGER NOT NULL,
    overrides_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(activity_id, revision)
);
