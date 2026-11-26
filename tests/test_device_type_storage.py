import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.storage import store


class DeviceTypeStorageTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DATABASE", Path(directory) / "panel.sqlite3"))
        schema = store.ROOT / "backend" / "storage"
        with store.database() as connection:
            for name in (
                "001_initial.sql", "002_inventory.sql", "003_device_configuration.sql",
                "004_device_ownership.sql", "005_network_design.sql",
            ):
                connection.executescript((schema / name).read_text())
            connection.executemany(
                "INSERT INTO devices VALUES (?, ?, '0', ?, 'fixture.vsdx', 1)",
                [("0:1", "1", "核心"), ("0:2", "2", "接入")],
            )
            connection.execute(
                "INSERT INTO network_design VALUES (1, 3, ?)",
                ('{"positions":{},"links":[],"deviceKinds":{"0:1":"switch"}}',),
            )
        store.initialize()

    def test_migration_supplies_ordered_defaults_and_keeps_historical_kind(self):
        initial = store.read_device_types()
        self.assertEqual(initial["revision"], 0)
        self.assertEqual(
            [(kind["id"], kind["label"]) for kind in initial["types"]],
            [("switch", "交换机"), ("router", "路由器"), ("firewall", "防火墙"),
             ("access_point", "无线 AP"), ("server", "服务器")],
        )
        design = store.read_network_design()
        saved = store.save_device_types({"revision": 0, "types": initial["types"][1:]})
        store.initialize()
        self.assertEqual(store.read_device_types(), saved)
        self.assertEqual(store.read_network_design(), design)
        self.assertEqual(store.save_network_design(design, validate_types=True)["deviceKinds"], {"0:1": "switch"})
        self.assertEqual({device["id"] for device in store.read_devices()}, {"0:1", "0:2"})

    def test_keeps_order_ids_and_empty_catalog_and_rejects_stale_revision(self):
        types = [{"id": "server", "label": "应用服务器"}, {"id": "nas", "label": "NAS"}]
        first = store.save_device_types({"revision": 0, "types": types})
        self.assertEqual(first, {"revision": 1, "types": types})
        self.assertEqual(store.read_device_types(), first)
        with self.assertRaises(store.ConfigurationConflict) as stale:
            store.save_device_types({"revision": 0, "types": []})
        self.assertEqual(stale.exception.current_revision, 1)
        with self.assertRaises(ValueError):
            store.save_device_types({"revision": 1, "types": [{"id": "unknown", "label": "其他"}]})
        self.assertEqual(store.read_device_types(), first)
        store.save_device_types({"revision": 1, "types": []})
        self.assertEqual(store.read_device_types(), {"revision": 2, "types": []})

    def test_design_saves_validate_changed_types_against_current_catalog(self):
        store.save_device_types({"revision": 0, "types": []})
        design = store.read_network_design()
        with self.assertRaises(store.UnknownDeviceType) as invalid:
            store.save_network_design(
                {**design, "deviceKinds": {"0:1": "switch", "0:2": "switch"}}, validate_types=True,
            )
        self.assertEqual(invalid.exception.type_id, "switch")
        self.assertEqual(store.read_network_design(), design)
        saved = store.save_network_design(
            {**design, "deviceKinds": {"0:1": "switch", "0:2": "unknown"}}, validate_types=True,
        )
        self.assertEqual(saved["deviceKinds"], {"0:1": "switch", "0:2": "unknown"})
