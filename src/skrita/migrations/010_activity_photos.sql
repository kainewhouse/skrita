CREATE TABLE photo_blobs (
    hash TEXT PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    media_type TEXT NOT NULL,
    byte_count INTEGER NOT NULL,
    width INTEGER,
    height INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE activity_photos (
    id TEXT PRIMARY KEY,
    activity_id TEXT NOT NULL REFERENCES activities(id),
    original_hash TEXT NOT NULL REFERENCES photo_blobs(hash),
    display_hash TEXT REFERENCES photo_blobs(hash),
    thumbnail_hash TEXT REFERENCES photo_blobs(hash),
    position INTEGER NOT NULL,
    captured_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(activity_id, original_hash)
);
CREATE INDEX activity_photos_order ON activity_photos(activity_id, position);
CREATE INDEX activity_photos_original ON activity_photos(original_hash);
CREATE INDEX activity_photos_display ON activity_photos(display_hash);
CREATE INDEX activity_photos_thumbnail ON activity_photos(thumbnail_hash);
