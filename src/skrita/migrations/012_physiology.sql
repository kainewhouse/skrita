-- Thresholds the recording device was using, read from archived FIT originals.
CREATE TABLE device_thresholds (
    import_hash TEXT PRIMARY KEY REFERENCES imports(hash),
    reader_version TEXT NOT NULL,
    ftp_w REAL,
    threshold_bpm REAL,
    maximum_bpm REAL,
    computed_at TEXT NOT NULL
);
-- Garmin's resting heart rate per calendar day; NULL when the watch was not worn.
CREATE TABLE daily_resting_hr (
    day TEXT PRIMARY KEY,
    resting_bpm REAL,
    fetched_at TEXT NOT NULL
);
-- maximum_bpm is the owner's choice; automatic updates run only once it is set.
CREATE TABLE physiology_state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    auto INTEGER NOT NULL DEFAULT 0,
    maximum_bpm REAL,
    checked_at TEXT,
    resting_from TEXT -- earliest day already requested from Garmin
);
INSERT INTO physiology_state VALUES (1,0,NULL,NULL,NULL);
