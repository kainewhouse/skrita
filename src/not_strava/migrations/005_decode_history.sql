CREATE TABLE decode_runs (
    id TEXT PRIMARY KEY,
    import_hash TEXT NOT NULL REFERENCES imports(hash),
    parser_version TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    activity_count INTEGER NOT NULL
);
CREATE INDEX decode_runs_import ON decode_runs(import_hash, completed_at);
CREATE TABLE canonical_revisions (
    run_id TEXT NOT NULL REFERENCES decode_runs(id),
    activity_id TEXT NOT NULL REFERENCES activities(id),
    stream_hash TEXT NOT NULL,
    stream_path TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    PRIMARY KEY(run_id, activity_id)
);
CREATE INDEX canonical_revisions_activity ON canonical_revisions(activity_id);
INSERT INTO decode_runs
SELECT 'baseline:' || import_hash, import_hash, min(parser_version), min(created_at), count(*)
FROM activities GROUP BY import_hash;
INSERT INTO canonical_revisions
SELECT 'baseline:' || import_hash, id, stream_hash, stream_path, parser_version FROM activities;
