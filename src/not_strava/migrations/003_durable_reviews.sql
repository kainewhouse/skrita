CREATE TABLE record_reviews (
    activity_id TEXT NOT NULL REFERENCES activities(id),
    kind TEXT NOT NULL,
    target REAL NOT NULL,
    excluded INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(activity_id,kind,target)
);
CREATE TABLE segment_reviews (
    id TEXT PRIMARY KEY,
    activity_id TEXT NOT NULL REFERENCES activities(id),
    segment_version_id INTEGER NOT NULL REFERENCES segment_versions(id),
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    excluded INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX segment_reviews_activity ON segment_reviews(activity_id,segment_version_id);
INSERT INTO record_reviews SELECT activity_id,kind,target,excluded,datetime('now') FROM best_efforts WHERE excluded=1;
INSERT INTO segment_reviews SELECT id,activity_id,segment_version_id,start,end,excluded,datetime('now') FROM segment_efforts WHERE excluded=1;
