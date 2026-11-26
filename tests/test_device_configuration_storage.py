import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from backend.storage import store


class DeviceConfigurationStorageTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DATABASE", Path(directory) / "panel.sqlite3"))
        schema = store.ROOT / "backend" / "storage"
        with store.database() as connection:
            for migration in ("001_initial.sql", "002_inventory.sql"):
                connection.executescript((schema / migration).read_text())
            connection.executemany(
                "INSERT INTO devices VALUES (?, ?, ?, ?, ?, 1)",
                [("0:1", "1", "0", "导入设备 A", "fixture.vsdx"), ("0:2", "2", "0", "导入设备 B", "fixture.vsdx")],
            )
            connection.execute(
                "INSERT INTO device_addresses VALUES (?, ?, ?, ?, ?)",
                ("0:1", "original", "192.0.2.1", 0, "position_inferred"),
            )
            connection.execute(
                "INSERT INTO observations VALUES (?, ?, ?, ?, ?)",
                ("observation", "0:1", "manual", None, '{"id":"observation"}'),
            )
        store.initialize()
        self.configuration = {
            "label": "登记设备 A", "groupId": "core", "revision": 0,
            "managementIps": ["192.0.2.11", "2001:db8::11"],
            "links": [{"localPort": "GE1", "peerDeviceId": "0:2", "peerPort": "GE2"}],
        }

    def test_migrate_legacy_and_keep_imported_data(self):
        self.assertEqual(store.read_configurations(), {})
        saved = store.save_device_configuration("0:1", self.configuration)
        store.initialize()
        self.assertEqual(store.read_configurations("0:1"), {"0:1": saved})
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(saved["managementIps"], self.configuration["managementIps"])
        imported = store.read_devices("0:1")[0]
        self.assertEqual(imported["label"], "导入设备 A")
        self.assertEqual(imported["addresses"][0]["value"], "192.0.2.1")
        self.assertEqual(store.read_observations("0:1"), [{"id": "observation"}])

    def test_link_ids_are_stable_and_settings_can_be_cleared(self):
        saved = store.save_device_configuration("0:1", self.configuration)
        edited = store.save_device_configuration("0:1", {**self.configuration, "revision": 1, "label": "改名"})
        self.assertEqual(edited["links"][0]["id"], saved["links"][0]["id"])
        cleared = store.save_device_configuration(
            "0:1", {**self.configuration, "revision": 2, "managementIps": [], "links": []},
        )
        self.assertEqual((cleared["managementIps"], cleared["links"]), ([], []))
        self.assertEqual(cleared["revision"], 3)

    def test_shared_ip_and_invalid_update_do_not_damage_saved_data(self):
        saved = store.save_device_configuration("0:1", self.configuration)
        store.save_device_configuration("0:2", {**self.configuration, "links": []})
        self.assertEqual(len(store.read_configurations()), 2)
        with self.assertRaises(store.UnknownDevice) as unknown:
            store.save_device_configuration(
                "0:1", {**self.configuration, "revision": 1, "links": [
                    {"localPort": "GE1", "peerDeviceId": "missing", "peerPort": "GE2"},
                ]},
            )
        self.assertEqual(unknown.exception.device_id, "missing")
        with self.assertRaises(sqlite3.IntegrityError):
            store.save_device_configuration(
                "0:1", {**self.configuration, "revision": 1, "managementIps": ["192.0.2.11"] * 2},
            )
        self.assertEqual(store.read_configurations("0:1"), {"0:1": saved})

    def test_concurrent_edit_uses_revision(self):
        writers = Barrier(2)

        def save(label):
            writers.wait(timeout=5)
            try:
                return store.save_device_configuration("0:1", {**self.configuration, "label": label})
            except store.ConfigurationConflict as conflict:
                return conflict.current_revision

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(save, ("写入 A", "写入 B")))
        self.assertEqual(sum(result == 1 for result in results), 1)
        self.assertEqual(store.read_configurations()["0:1"]["revision"], 1)

    def test_migrate_existing_configuration_to_nullable_ownership(self):
        with patch.object(store, "DATABASE", store.DATABASE.with_name("pre-ownership.sqlite3")):
            schema = store.ROOT / "backend" / "storage"
            with store.database() as connection:
                for migration in ("001_initial.sql", "002_inventory.sql", "003_device_configuration.sql"):
                    connection.executescript((schema / migration).read_text())
                connection.execute(
                    "INSERT INTO devices VALUES ('0:1', '1', '0', '导入设备 A', 'fixture.vsdx', 1)",
                )
                connection.execute(
                    "INSERT INTO device_configurations VALUES ('0:1', '登记设备 A', 'core', 2, 'legacy')",
                )
            store.initialize()
            store.initialize()
            saved = store.read_configurations("0:1")["0:1"]
            self.assertIsNone(saved["parentDeviceId"])
            self.assertEqual([saved[key] for key in ("hostname", "model", "softwareVersion")], [None, None, None])
            self.assertEqual((saved["label"], saved["revision"], saved["updatedAt"]), ("登记设备 A", 2, "legacy"))
            with store.database() as connection:
                self.assertFalse(connection.execute("PRAGMA foreign_key_check").fetchall())

    def test_create_device_with_parent_and_keep_historical_links_on_edit(self):
        device_id = "manual:8f9edda7-717f-44b2-a537-843bcc04944d"
        registered = {
            "label": "人工设备", "groupId": "core",
            "managementIps": ["192.0.2.11"], "parentDeviceId": "0:1",
        }
        created = store.create_registered_device(device_id, registered)
        raw = store.read_devices(device_id)[0]
        self.assertEqual(raw["shapeId"], device_id.removeprefix("manual:"))
        self.assertEqual((raw["pageId"], raw["label"], raw["source"], raw["onMap"]), ("manual", "人工设备", "人工新增", False))
        self.assertEqual((created["revision"], created["parentDeviceId"], created["links"]), (1, "0:1", []))
        linked = store.save_device_configuration(
            device_id, {**registered, "revision": 1, "links": self.configuration["links"]},
        )
        changed = store.save_device_configuration(
            device_id, {
                "label": "更正人工设备", "groupId": "edge", "managementIps": [], "revision": 2,
            },
        )
        self.assertEqual(changed["parentDeviceId"], "0:1")
        self.assertEqual(changed["links"], linked["links"])
        cleared = store.save_device_configuration(device_id, {**registered, "revision": 3, "parentDeviceId": None})
        self.assertIsNone(cleared["parentDeviceId"])
        self.assertEqual(cleared["links"], linked["links"])

    def test_invalid_parent_rejects_creation_and_ownership_cycles(self):
        registered = {"label": "人工设备", "groupId": "core", "managementIps": []}
        with self.assertRaises(store.UnknownDevice) as unknown:
            store.create_registered_device("manual:invalid", {**registered, "parentDeviceId": "missing"})
        self.assertEqual(unknown.exception.device_id, "missing")
        self.assertEqual(store.read_devices("manual:invalid"), [])
        with self.assertRaises(store.OwnershipConflict):
            store.create_registered_device("manual:self", {**registered, "parentDeviceId": "manual:self"})
        self.assertEqual(store.read_devices("manual:self"), [])
        store.create_registered_device("manual:child", {**registered, "parentDeviceId": "0:2"})
        before = store.save_device_configuration("0:2", {**registered, "parentDeviceId": "0:1", "revision": 0})
        with self.assertRaises(store.OwnershipConflict) as cycle:
            store.save_device_configuration("0:1", {**registered, "parentDeviceId": "manual:child", "revision": 0})
        self.assertEqual((cycle.exception.device_id, cycle.exception.parent_device_id), ("0:1", "manual:child"))
        self.assertEqual(store.read_configurations("0:1"), {})
        self.assertEqual(store.read_configurations("0:2")["0:2"], before)

    def test_concurrent_parent_edits_cannot_create_cycle(self):
        writers = Barrier(2)
        registered = {"label": "人工设备", "groupId": "core", "managementIps": [], "revision": 0}

        def save(ids):
            device_id, parent = ids
            writers.wait(timeout=5)
            try:
                return store.save_device_configuration(device_id, {**registered, "parentDeviceId": parent})
            except store.OwnershipConflict as conflict:
                return conflict.device_id

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(save, (("0:1", "0:2"), ("0:2", "0:1"))))
        self.assertEqual(sum(isinstance(result, str) for result in results), 1)
        self.assertEqual(len(store.read_configurations()), 1)

    def test_device_metadata_can_be_created_preserved_and_cleared(self):
        fields = {"hostname": "router-1", "model": "R1", "softwareVersion": "2.0"}
        registered = {"label": "路由器", "groupId": "core", "managementIps": []}
        created = store.create_registered_device("manual:metadata", {**registered, **fields})
        self.assertEqual({key: created[key] for key in fields}, fields)
        edited = store.save_device_configuration(
            "manual:metadata", {**registered, "revision": 1, "model": None, "softwareVersion": "2.1"},
        )
        self.assertEqual(
            {key: edited[key] for key in fields}, {"hostname": "router-1", "model": None, "softwareVersion": "2.1"},
        )
        self.assertEqual(store.read_configurations("manual:metadata")["manual:metadata"], edited)

    def test_configuration_type_change_revises_design_without_affecting_layout(self):
        initial = store.save_network_design({
            "revision": 0,
            "positions": {"0:1": {"x": 10, "y": 20}},
            "links": [{"id": "link", "fromId": "0:1", "toId": "0:2"}],
            "deviceKinds": {"0:1": "switch"},
        })
        store.save_device_configuration("0:1", {**self.configuration, "deviceKind": "router"})
        changed = store.read_network_design()
        self.assertEqual(changed, {**initial, "revision": 2, "deviceKinds": {"0:1": "router"}})
        with self.assertRaises(store.ConfigurationConflict):
            store.save_network_design(initial)
        store.save_device_configuration("0:1", {**self.configuration, "revision": 1, "deviceKind": "router"})
        self.assertEqual(store.read_network_design(), changed)
        store.save_device_configuration("0:1", {**self.configuration, "revision": 2, "deviceKind": None})
        self.assertEqual(store.read_network_design(), {**changed, "revision": 3, "deviceKinds": {}})

    def test_retired_kind_can_be_kept_but_not_assigned_by_configuration(self):
        store.create_registered_device("manual:retired", {**self.configuration, "deviceKind": "server"})
        store.save_device_types({"revision": 0, "types": []})
        before = store.read_network_design()
        store.save_device_configuration(
            "manual:retired", {**self.configuration, "revision": 1, "deviceKind": "server"},
        )
        self.assertEqual(store.read_network_design(), before)
        with self.assertRaises(store.UnknownDeviceType) as invalid:
            store.save_device_configuration("0:1", {**self.configuration, "deviceKind": "server"})
        self.assertEqual(invalid.exception.type_id, "server")
        self.assertEqual(store.read_configurations("0:1"), {})
        with self.assertRaises(store.UnknownDeviceType):
            store.create_registered_device("manual:invalid-kind", {**self.configuration, "deviceKind": "server"})
        self.assertEqual(store.read_devices("manual:invalid-kind"), [])
        self.assertEqual(store.read_network_design(), before)
