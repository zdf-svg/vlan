CREATE TABLE IF NOT EXISTS network_design (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    revision INTEGER NOT NULL CHECK (revision > 0),
    data TEXT NOT NULL
);
