CREATE TABLE IF NOT EXISTS device_configurations (
    device_id TEXT PRIMARY KEY NOT NULL REFERENCES devices(id),
    label TEXT NOT NULL CHECK (length(trim(label)) > 0),
    group_id TEXT NOT NULL CHECK (length(trim(group_id)) > 0),
    revision INTEGER NOT NULL CHECK (revision > 0),
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS configured_management_addresses (
    device_id TEXT NOT NULL REFERENCES device_configurations(device_id),
    address TEXT NOT NULL CHECK (length(trim(address)) > 0),
    position INTEGER NOT NULL CHECK (position >= 0),
    PRIMARY KEY (device_id, address)
);
CREATE TABLE IF NOT EXISTS configured_device_links (
    id TEXT PRIMARY KEY NOT NULL,
    device_id TEXT NOT NULL REFERENCES device_configurations(device_id),
    local_port TEXT NOT NULL CHECK (length(trim(local_port)) > 0),
    peer_device_id TEXT NOT NULL REFERENCES devices(id),
    peer_port TEXT NOT NULL CHECK (length(trim(peer_port)) > 0),
    position INTEGER NOT NULL CHECK (position >= 0),
    CHECK (device_id <> peer_device_id),
    UNIQUE (device_id, local_port, peer_device_id, peer_port)
);
