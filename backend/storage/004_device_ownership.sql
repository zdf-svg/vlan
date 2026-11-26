ALTER TABLE device_configurations
ADD COLUMN parent_device_id TEXT REFERENCES devices(id);
