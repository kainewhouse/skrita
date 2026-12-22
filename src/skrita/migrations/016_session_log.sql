-- What the owner writes themself: sessions the watch missed, plans, and standing background.
CREATE TABLE session_log (
    id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    text TEXT NOT NULL,
    strength INTEGER NOT NULL CHECK(strength IN (0,1)),
    minutes INTEGER CHECK(minutes BETWEEN 1 AND 1440),
    pain INTEGER CHECK(pain BETWEEN 0 AND 10),
    created_at TEXT NOT NULL
);
CREATE INDEX session_log_day ON session_log(day);
CREATE TABLE about_owner (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    text TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
