CREATE TABLE training_settings (
    revision INTEGER PRIMARY KEY,
    plan_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
INSERT INTO training_settings VALUES (0,
    '{"timezone":"UTC","profiles":[],"zone_lower_bounds":[0.5,0.6,0.7,0.8,0.9],"zone_weights":[1,2,3,4,5],"minimum_hr_coverage":0.5,"fitness_days":42,"fatigue_days":7}',
    datetime('now'));
CREATE TABLE training_state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    revision INTEGER NOT NULL REFERENCES training_settings(revision)
);
INSERT INTO training_state VALUES (1,0);
CREATE TABLE activity_training (
    activity_id TEXT PRIMARY KEY REFERENCES activities(id),
    stream_hash TEXT NOT NULL,
    metadata_revision INTEGER NOT NULL,
    settings_revision INTEGER NOT NULL REFERENCES training_settings(revision),
    method_version TEXT NOT NULL,
    result_json TEXT NOT NULL,
    computed_at TEXT NOT NULL
);
