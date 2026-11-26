CREATE TABLE IF NOT EXISTS device_type_catalog (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    revision INTEGER NOT NULL CHECK (revision > 0),
    data TEXT NOT NULL
);
