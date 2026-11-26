import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from backend.storage import store


class NetworkDesignStorageTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DATABASE", Path(directory) / "panel.sqlite3"))
        schema = store.ROOT / "backend" / "storage"
        with store.database() as connection:
            for name in (
                "001_initial.sql", "002_inventory.sql", "003_device_configuration.sql", "004_device_ownership.sql",
            ):
                connection.executescript((schema / name).read_text())
            connection.executemany(
                "INSERT INTO devices VALUES (?, ?, '0', ?, 'fixture.vsdx', 1)",
                [("0:1", "1", "核心"), ("0:2", "2", "接入")],
            )
            connection.execute(
                "INSERT INTO observations VALUES ('original', '0:1', 'manual', NULL, '{\"id\":\"original\"}')",
            )
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("SELECT * FROM network_design")
        store.initialize()
        self.design = {
            "revision": 0,
            "positions": {"0:1": {"x": 10, "y": 20}},
            "links": [
                {
                    "id": "planned-1", "fromId": "0:1", "toId": "0:2", "fromPort": "GE1",
                    "toPort": "GE2", "mode": "trunk", "medium": "fiber", "vlans": [10, 20],
                },
            ],
            "deviceKinds": {"0:1": "switch"},
        }

    def test_migration_preserves_inventory_and_observations(self):
        self.assertEqual(store.read_network_design(), {"revision": 0, "positions": {}, "links": [], "deviceKinds": {}})
        devices = store.read_devices()
        saved = store.save_network_design(self.design)
        store.initialize()
        self.assertEqual(saved, {**self.design, "revision": 1})
        self.assertEqual(store.read_network_design(), saved)
        self.assertEqual(store.read_devices(), devices)
        self.assertEqual(store.read_observations("0:1"), [{"id": "original"}])

    def test_omitted_kinds_preserve_and_explicit_empty_clears(self):
        store.save_network_design(self.design)
        blank = {"revision": 1, "positions": {}, "links": []}
        saved = store.save_network_design(blank)
        self.assertEqual(saved["deviceKinds"], self.design["deviceKinds"])
        self.assertEqual(saved["links"], [])
        cleared = store.save_network_design({**blank, "revision": 2, "deviceKinds": {}})
        self.assertEqual(store.read_network_design(), cleared)
        self.assertEqual(cleared["deviceKinds"], {})

    def test_unknown_devices_and_stale_versions_leave_snapshot_intact(self):
        saved = store.save_network_design(self.design)
        with self.assertRaises(store.ConfigurationConflict) as conflict:
            store.save_network_design(self.design)
        self.assertEqual(conflict.exception.current_revision, 1)
        for update in (
            {"positions": {"unknown": {"x": 0, "y": 0}}},
            {"deviceKinds": {"unknown": "switch"}},
            {"links": [{**self.design["links"][0], "fromId": "unknown"}]},
            {"links": [{**self.design["links"][0], "toId": "unknown"}]},
        ):
            with self.subTest(update=update), self.assertRaises(store.UnknownDevice) as error:
                store.save_network_design({**saved, **update})
            self.assertEqual(error.exception.device_id, "unknown")
            self.assertEqual(store.read_network_design(), saved)

    def test_concurrent_saves_use_one_revision(self):
        writers = Barrier(2)

        def save(x):
            writers.wait(timeout=5)
            try:
                return store.save_network_design({**self.design, "positions": {"0:1": {"x": x, "y": 0}}})
            except store.ConfigurationConflict as conflict:
                return conflict.current_revision

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(save, (25, 50)))
        self.assertEqual(sum(result == 1 for result in results), 1)
        self.assertIn(store.read_network_design(), results)
