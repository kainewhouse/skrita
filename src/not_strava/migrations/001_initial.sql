CREATE TABLE imports (
    hash TEXT PRIMARY KEY,
    original_path TEXT NOT NULL,
    format TEXT NOT NULL,
    byte_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','ready','failed')),
    error TEXT
);
CREATE TABLE activities (
    id TEXT PRIMARY KEY,
    import_hash TEXT NOT NULL REFERENCES imports(hash),
    session_index INTEGER NOT NULL,
    name TEXT NOT NULL,
    sport TEXT NOT NULL,
    start TEXT,
    end TEXT,
    stream_path TEXT NOT NULL,
    stream_hash TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    analysis_version TEXT,
    analysis_json TEXT,
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(import_hash, session_index)
);
CREATE INDEX activities_start_sport ON activities(start, sport);
CREATE TABLE sources (
    provider TEXT NOT NULL,
    account TEXT NOT NULL,
    external_id TEXT NOT NULL,
    import_hash TEXT NOT NULL REFERENCES imports(hash),
    created_at TEXT NOT NULL,
    PRIMARY KEY(provider, account, external_id)
);
CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    dedupe_key TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 4,
    available_at REAL NOT NULL,
    lease_until REAL,
    worker_id TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX jobs_claim ON jobs(status, available_at);
CREATE TABLE routes (
    id TEXT PRIMARY KEY,
    sport TEXT NOT NULL,
    name TEXT NOT NULL,
    reference_activity_id TEXT NOT NULL REFERENCES activities(id),
    geometry_json TEXT NOT NULL,
    distance_m REAL NOT NULL,
    method_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE route_members (
    activity_id TEXT PRIMARY KEY REFERENCES activities(id),
    route_id TEXT NOT NULL REFERENCES routes(id),
    method_version TEXT NOT NULL
);
CREATE INDEX route_members_route ON route_members(route_id);
CREATE TABLE segments (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    sport TEXT NOT NULL,
    current_version INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE segment_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    segment_id TEXT NOT NULL REFERENCES segments(id),
    version INTEGER NOT NULL,
    reference_activity_id TEXT NOT NULL REFERENCES activities(id),
    geometry_json TEXT NOT NULL,
    distance_m REAL NOT NULL,
    tolerance_m REAL NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(segment_id, version)
);
CREATE VIRTUAL TABLE segment_bounds USING rtree(id, min_lat, max_lat, min_lon, max_lon);
CREATE TABLE segment_efforts (
    id TEXT PRIMARY KEY,
    segment_version_id INTEGER NOT NULL REFERENCES segment_versions(id),
    activity_id TEXT NOT NULL REFERENCES activities(id),
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    elapsed_s REAL NOT NULL,
    distance_m REAL NOT NULL,
    uncertainty_s REAL NOT NULL,
    eligible INTEGER NOT NULL,
    excluded INTEGER NOT NULL DEFAULT 0,
    diagnostics_json TEXT NOT NULL,
    method_version TEXT NOT NULL,
    UNIQUE(segment_version_id, activity_id, start, method_version)
);
CREATE INDEX segment_efforts_ranking ON segment_efforts(segment_version_id, eligible, elapsed_s);
CREATE TABLE best_efforts (
    id TEXT PRIMARY KEY,
    activity_id TEXT NOT NULL REFERENCES activities(id),
    kind TEXT NOT NULL,
    target REAL NOT NULL,
    value REAL NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    eligible INTEGER NOT NULL,
    excluded INTEGER NOT NULL DEFAULT 0,
    method TEXT NOT NULL,
    analysis_version TEXT NOT NULL,
    UNIQUE(activity_id, kind, target)
);
CREATE INDEX best_efforts_ranking ON best_efforts(kind, target, eligible, value);
CREATE TABLE sync_state (
    provider TEXT NOT NULL,
    account TEXT NOT NULL,
    cursor TEXT,
    last_success TEXT,
    last_error TEXT,
    PRIMARY KEY(provider, account)
);
CREATE TABLE inbox_files (
    path TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    modified_ns INTEGER NOT NULL,
    import_hash TEXT,
    last_error TEXT,
    last_seen TEXT NOT NULL
);
