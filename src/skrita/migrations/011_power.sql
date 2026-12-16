CREATE TABLE power_settings (
    revision INTEGER PRIMARY KEY,
    plan_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
INSERT INTO power_settings VALUES (0,
    '{"profiles":[],"zone_lower_bounds":[0,0.55,0.75,0.9,1.05,1.2,1.5],"minimum_power_coverage":0.5}',
    datetime('now'));
CREATE TABLE power_state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    revision INTEGER NOT NULL REFERENCES power_settings(revision)
);
INSERT INTO power_state VALUES (1,0);
-- FTP-independent measurements: valid while the stream and method are unchanged.
CREATE TABLE activity_power (
    activity_id TEXT PRIMARY KEY REFERENCES activities(id),
    stream_hash TEXT NOT NULL,
    method_version TEXT NOT NULL,
    has_power INTEGER NOT NULL,
    result_json TEXT NOT NULL,
    computed_at TEXT NOT NULL
);
CREATE INDEX activity_power_present ON activity_power(has_power);
