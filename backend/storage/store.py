import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
DATABASE = Path(os.environ.get("VLAN_DATABASE", ROOT / ".runtime" / "panel.sqlite3"))
DEFAULT_DEVICE_TYPES = (
    ("switch", "交换机"),
    ("router", "路由器"),
    ("firewall", "防火墙"),
    ("access_point", "无线 AP"),
    ("server", "服务器"),
)


class ConfigurationConflict(ValueError):
    def __init__(self, current_revision):
        self.current_revision = current_revision
        super().__init__(f"Device configuration revision is {current_revision}")


class UnknownDevice(ValueError):
    def __init__(self, device_id):
        self.device_id = device_id
        super().__init__(f"Unknown device: {device_id}")


class UnknownDeviceType(ValueError):
    def __init__(self, type_id):
        self.type_id = type_id
        super().__init__(f"Unknown device type: {type_id}")


class OwnershipConflict(ValueError):
    def __init__(self, device_id, parent_device_id):
        self.device_id = device_id
        self.parent_device_id = parent_device_id
        super().__init__(f"Device ownership would create a cycle: {device_id} -> {parent_device_id}")


@contextmanager
def database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _sync_inventory(connection, diagram):
    page_id = diagram["pageId"]
    connection.execute("UPDATE devices SET on_map=0 WHERE on_map=1")
    for node in diagram["nodes"]:
        device_id = f"{page_id}:{node['id']}"
        connection.execute(
            """INSERT INTO devices VALUES (?, ?, ?, ?, ?, 1)
               ON CONFLICT(id) DO UPDATE SET
                   label=excluded.label, source=excluded.source, on_map=1""",
            (device_id, node["id"], page_id, node["label"], diagram["source"]),
        )
        connection.execute("DELETE FROM device_addresses WHERE device_id=?", (device_id,))
        connection.executemany(
            "INSERT INTO device_addresses VALUES (?, ?, ?, ?, ?)",
            [
                (device_id, address["shapeId"], address["value"],
                 address["duplicate"], address["association"])
                for address in node["addresses"]
            ],
        )


def initialize():
    schema = Path(__file__).parent
    with database() as connection:
        for migration in ("001_initial.sql", "002_inventory.sql", "003_device_configuration.sql"):
            connection.executescript((schema / migration).read_text())
        connection.execute("BEGIN IMMEDIATE")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(device_configurations)")}
        if "parent_device_id" not in columns:
            connection.execute((schema / "004_device_ownership.sql").read_text())
        connection.execute((schema / "005_network_design.sql").read_text())
        connection.execute((schema / "006_device_types.sql").read_text())
        metadata_migration = (schema / "007_device_metadata.sql").read_text().strip().rstrip(";")
        for column, statement in zip(("hostname", "model", "software_version"), metadata_migration.split(";"), strict=True):
            if column not in columns:
                connection.execute(statement)
        if connection.execute("SELECT 1 FROM devices LIMIT 1").fetchone() is None:
            row = connection.execute("SELECT data FROM diagram WHERE id=1").fetchone()
            if row:
                _sync_inventory(connection, json.loads(row["data"]))


def save_diagram(diagram):
    initialize()
    with database() as connection:
        connection.execute(
            "INSERT INTO diagram VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET data = excluded.data",
            (json.dumps(diagram, ensure_ascii=False),),
        )
        _sync_inventory(connection, diagram)


def read_diagram():
    with database() as connection:
        row = connection.execute("SELECT data FROM diagram WHERE id=1").fetchone()
    return json.loads(row["data"]) if row else None


def read_devices(device_id=None):
    query = """
        SELECT d.*, a.shape_id AS address_shape, a.address, a.duplicate, a.association
        FROM devices d LEFT JOIN device_addresses a ON a.device_id=d.id
    """
    parameters = ()
    if device_id is not None:
        query += " WHERE d.id=?"
        parameters = (device_id,)
    query += " ORDER BY d.label, d.id, a.shape_id"
    devices = {}
    with database() as connection:
        for row in connection.execute(query, parameters):
            device = devices.get(row["id"])
            if device is None:
                device = {
                    "id": row["id"], "shapeId": row["shape_id"], "pageId": row["page_id"],
                    "label": row["label"], "source": row["source"], "onMap": bool(row["on_map"]),
                    "addresses": [],
                }
                devices[row["id"]] = device
            if row["address_shape"] is not None:
                device["addresses"].append({
                    "shapeId": row["address_shape"], "value": row["address"],
                    "duplicate": bool(row["duplicate"]), "association": row["association"],
                })
    return list(devices.values())


def _read_configurations(connection, device_id=None):
    where = " WHERE device_id=?" if device_id is not None else ""
    arguments = (device_id,) if device_id is not None else ()
    configurations = {
        row["device_id"]: {
            "label": row["label"], "groupId": row["group_id"], "revision": row["revision"],
            "updatedAt": row["updated_at"], "managementIps": [], "links": [],
            "parentDeviceId": row["parent_device_id"],
            "hostname": row["hostname"], "model": row["model"], "softwareVersion": row["software_version"],
        }
        for row in connection.execute("SELECT * FROM device_configurations" + where, arguments)
    }
    for row in connection.execute(
        "SELECT device_id, address FROM configured_management_addresses"
        + where + " ORDER BY position", arguments,
    ):
        configurations[row["device_id"]]["managementIps"].append(row["address"])
    for row in connection.execute(
        "SELECT * FROM configured_device_links" + where + " ORDER BY position", arguments,
    ):
        configurations[row["device_id"]]["links"].append({
            "id": row["id"], "localPort": row["local_port"],
            "peerDeviceId": row["peer_device_id"], "peerPort": row["peer_port"],
        })
    return configurations


def read_configurations(device_id=None):
    with database() as connection:
        connection.execute("BEGIN")
        return _read_configurations(connection, device_id)


def _link_key(link):
    return link["localPort"], link["peerDeviceId"], link["peerPort"]


def _check_parent(connection, device_id, parent_device_id):
    if parent_device_id is None:
        return
    if connection.execute("SELECT 1 FROM devices WHERE id=?", (parent_device_id,)).fetchone() is None:
        raise UnknownDevice(parent_device_id)
    if connection.execute(
        """WITH RECURSIVE ancestors(id) AS (
               SELECT ?
               UNION
               SELECT d.parent_device_id FROM device_configurations d
               JOIN ancestors a ON a.id=d.device_id
               WHERE d.parent_device_id IS NOT NULL
           )
           SELECT 1 FROM ancestors WHERE id=?""",
        (parent_device_id, device_id),
    ).fetchone():
        raise OwnershipConflict(device_id, parent_device_id)


def _replace_links(connection, device_id, links, existing_links):
    for peer_id in dict.fromkeys(link["peerDeviceId"] for link in links):
        if connection.execute("SELECT 1 FROM devices WHERE id=?", (peer_id,)).fetchone() is None:
            raise UnknownDevice(peer_id)
    existing_ids = {_link_key(link): link["id"] for link in existing_links}
    connection.execute("DELETE FROM configured_device_links WHERE device_id=?", (device_id,))
    rows = []
    for position, link in enumerate(links):
        key = _link_key(link)
        link_id = existing_ids.get(key) or uuid4().hex
        rows.append((link_id, device_id, *key, position))
    connection.executemany("INSERT INTO configured_device_links VALUES (?, ?, ?, ?, ?, ?)", rows)


def _write_configuration(connection, device_id, configuration, current):
    revision = current["revision"] if current else 0
    if configuration["revision"] != revision:
        raise ConfigurationConflict(revision)
    parent_device_id = configuration.get("parentDeviceId", current["parentDeviceId"] if current else None)
    _check_parent(connection, device_id, parent_device_id)
    previous = current or {}
    metadata = tuple(configuration.get(field, previous.get(field)) for field in ("hostname", "model", "softwareVersion"))
    updated_at = datetime.now(timezone.utc).isoformat()
    connection.execute(
        """INSERT INTO device_configurations
               (device_id, label, group_id, revision, updated_at, parent_device_id, hostname, model, software_version)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(device_id) DO UPDATE SET label=excluded.label, group_id=excluded.group_id,
               revision=excluded.revision, updated_at=excluded.updated_at,
               parent_device_id=excluded.parent_device_id, hostname=excluded.hostname,
               model=excluded.model, software_version=excluded.software_version""",
        (device_id, configuration["label"], configuration["groupId"], revision + 1, updated_at, parent_device_id, *metadata),
    )
    connection.execute("DELETE FROM configured_management_addresses WHERE device_id=?", (device_id,))
    connection.executemany(
        "INSERT INTO configured_management_addresses VALUES (?, ?, ?)",
        [(device_id, address, position) for position, address in enumerate(configuration["managementIps"])],
    )
    if "links" in configuration:
        _replace_links(connection, device_id, configuration["links"], current["links"] if current else [])
    if "deviceKind" in configuration:
        _write_device_kind(connection, device_id, configuration["deviceKind"])
    return _read_configurations(connection, device_id)[device_id]


def save_device_configuration(device_id, configuration):
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("SELECT 1 FROM devices WHERE id=?", (device_id,)).fetchone() is None:
            raise UnknownDevice(device_id)
        current = _read_configurations(connection, device_id).get(device_id)
        return _write_configuration(connection, device_id, configuration, current)


def create_registered_device(device_id, configuration):
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "INSERT INTO devices (id, shape_id, page_id, label, source, on_map) VALUES (?, ?, 'manual', ?, '人工新增', 0)",
            (device_id, device_id.removeprefix("manual:"), configuration["label"]),
        )
        return _write_configuration(connection, device_id, {**configuration, "revision": 0}, None)


def _read_network_design(connection):
    row = connection.execute("SELECT revision, data FROM network_design WHERE id=1").fetchone()
    design = {"positions": {}, "links": [], "deviceKinds": {}}
    if row is None:
        return {"revision": 0, **design}
    design.update(json.loads(row["data"]))
    return {**design, "revision": row["revision"]}


def read_network_design():
    with database() as connection:
        return _read_network_design(connection)


def _write_network_design(connection, revision, snapshot):
    connection.execute(
        """INSERT INTO network_design (id, revision, data) VALUES (1, ?, ?)
           ON CONFLICT(id) DO UPDATE SET revision=excluded.revision, data=excluded.data""",
        (revision + 1, json.dumps(snapshot, ensure_ascii=False, allow_nan=False)),
    )
    return {"revision": revision + 1, **snapshot}


def _device_kind_ids(connection):
    return {kind["id"] for kind in _read_device_types(connection)["types"]} | {"unknown"}


def _write_device_kind(connection, device_id, kind):
    snapshot = _read_network_design(connection)
    kinds = snapshot["deviceKinds"]
    if kinds.get(device_id) == kind:
        return
    if kind is None:
        del kinds[device_id]
    else:
        if kind not in _device_kind_ids(connection):
            raise UnknownDeviceType(kind)
        kinds[device_id] = kind
    _write_network_design(connection, snapshot.pop("revision"), snapshot)


def save_network_design(design, validate_types=False):
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = _read_network_design(connection)
        revision = current["revision"]
        if design["revision"] != revision:
            raise ConfigurationConflict(revision)

        snapshot = {
            "positions": design["positions"],
            "links": design["links"],
            "deviceKinds": design.get("deviceKinds", current["deviceKinds"]),
        }
        device_ids = set(snapshot["positions"]) | set(snapshot["deviceKinds"])
        for link in snapshot["links"]:
            device_ids.update((link["fromId"], link["toId"]))
        for device_id in sorted(device_ids):
            if connection.execute("SELECT 1 FROM devices WHERE id=?", (device_id,)).fetchone() is None:
                raise UnknownDevice(device_id)
        if validate_types:
            valid_types = _device_kind_ids(connection)
            for device_id, kind in snapshot["deviceKinds"].items():
                if kind != current["deviceKinds"].get(device_id) and kind not in valid_types:
                    raise UnknownDeviceType(kind)

        return _write_network_design(connection, revision, snapshot)


def _read_device_types(connection):
    row = connection.execute("SELECT revision, data FROM device_type_catalog WHERE id=1").fetchone()
    if row is None:
        return {"revision": 0, "types": [{"id": id_, "label": label} for id_, label in DEFAULT_DEVICE_TYPES]}
    return {"revision": row["revision"], "types": json.loads(row["data"])}


def read_device_types():
    with database() as connection:
        return _read_device_types(connection)


def save_device_types(catalog):
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT revision FROM device_type_catalog WHERE id=1").fetchone()
        revision = row["revision"] if row is not None else 0
        if catalog["revision"] != revision:
            raise ConfigurationConflict(revision)
        types = catalog["types"]
        if any(kind["id"] == "unknown" for kind in types):
            raise ValueError("The unknown device type is reserved")
        connection.execute(
            """INSERT INTO device_type_catalog (id, revision, data) VALUES (1, ?, ?)
               ON CONFLICT(id) DO UPDATE SET revision=excluded.revision, data=excluded.data""",
            (revision + 1, json.dumps(types, ensure_ascii=False)),
        )
        return {"revision": revision + 1, "types": types}


def save_observation(observation):
    initialize()
    with database() as connection:
        connection.execute(
            """INSERT INTO observations VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET device_id=excluded.device_id,
               source=excluded.source, observed_at=excluded.observed_at, data=excluded.data""",
            (observation["id"], observation["deviceId"], observation["source"],
             observation["observedAt"], json.dumps(observation, ensure_ascii=False)),
        )


def read_observations(device_id=None):
    query = "SELECT data FROM observations"
    parameters = ()
    if device_id is not None:
        query += " WHERE device_id=?"
        parameters = (device_id,)
    query += " ORDER BY observed_at DESC, id"
    with database() as connection:
        rows = connection.execute(query, parameters).fetchall()
    return [json.loads(row["data"]) for row in rows]
