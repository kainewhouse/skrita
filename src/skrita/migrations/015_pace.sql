CREATE TABLE pace_settings (
    revision INTEGER PRIMARY KEY,
    plan_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
INSERT INTO pace_settings VALUES (0,
    '{"thresholds":[],"zone_lower_bounds":[0,0.78,0.88,0.95,1.01,1.11],"use_estimate":true}',
    datetime('now'));
CREATE TABLE pace_state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    revision INTEGER NOT NULL REFERENCES pace_settings(revision)
);
INSERT INTO pace_state VALUES (1,0);
-- Threshold-independent measurements of runs: valid while stream, sport and method are unchanged.
CREATE TABLE activity_pace (
    activity_id TEXT PRIMARY KEY REFERENCES activities(id),
    stream_hash TEXT NOT NULL,
    sport TEXT NOT NULL,
    method_version TEXT NOT NULL,
    result_json TEXT NOT NULL,
    computed_at TEXT NOT NULL
);
