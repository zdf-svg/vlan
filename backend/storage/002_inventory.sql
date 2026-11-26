CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    shape_id TEXT NOT NULL,
    page_id TEXT NOT NULL,
    label TEXT NOT NULL,
    source TEXT NOT NULL,
    on_map INTEGER NOT NULL CHECK (on_map IN (0, 1))
);
CREATE TABLE IF NOT EXISTS device_addresses (
    device_id TEXT NOT NULL REFERENCES devices(id),
    shape_id TEXT NOT NULL,
    address TEXT NOT NULL,
    duplicate INTEGER NOT NULL CHECK (duplicate IN (0, 1)),
    association TEXT NOT NULL,
    PRIMARY KEY (device_id, shape_id)
);
CREATE INDEX IF NOT EXISTS device_addresses_by_address ON device_addresses (address);
