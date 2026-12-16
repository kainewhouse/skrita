-- Every Garmin Personal API response, unmodified. Private: never export to the repository.
CREATE TABLE garmin_data (
    dataset TEXT NOT NULL,
    key TEXT NOT NULL,        -- calendar day, first day of a 28-day window, activity ID, or '-'
    status INTEGER NOT NULL,  -- HTTP status of the last answer
    payload BLOB,             -- gzip JSON; NULL when Garmin returned no content
    fetched_at TEXT NOT NULL,
    settled INTEGER NOT NULL, -- 1 once the period is old enough that Garmin no longer revises it
    PRIMARY KEY(dataset, key)
);
CREATE INDEX garmin_data_open ON garmin_data(settled, fetched_at);
