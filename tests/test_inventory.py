import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from backend import api
from backend.device_configuration import ConfigurationInput, NewDeviceInput
from backend.device_status import with_device_statuses
from backend.network_design import DeviceTypeCatalog, NetworkDesign
from backend.storage import store
from backend.topology import layered_topology
from backend.visio_reference import visio_reference


class InventoryTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(store, "DATABASE", Path(directory) / "panel.sqlite3"))
        self.diagram = {
            "source": "fixture.vsdx", "pageId": "0", "pageWidth": 8, "pageHeight": 6,
            "nodes": [
                self.node("7", "设备 A", 2),
                self.node("8", "设备 B", 3),
            ],
            "lines": [{"id": "12", "points": [[2, 1], [3, 1]], "beginShapeId": "7", "endShapeId": "8"}],
        }

    def node(self, shape_id, label, x):
        return {
            "id": shape_id, "label": label, "x": x, "y": 1,
            "addresses": [{
                "value": "192.0.2.3", "shapeId": f"label-{shape_id}", "duplicate": True,
                "association": "position_inferred",
            }],
        }

    def test_existing_diagram_backfills_device_library_without_exposing_details_on_canvas(self):
        with store.database() as connection:
            connection.executescript((store.ROOT / "backend/storage/001_initial.sql").read_text())
            connection.execute("INSERT INTO diagram VALUES (1, ?)", (json.dumps(self.diagram),))

        store.initialize()
        store.initialize()

        records = api.devices()
        self.assertEqual([record["id"] for record in records], ["0:7", "0:8"])
        self.assertTrue(all(record["addresses"][0]["duplicate"] for record in records))
        topology = api.topology()
        self.assertEqual(next(group for group in topology["groups"] if group["id"] == "unknown")["deviceIds"], ["0:7", "0:8"])
        self.assertNotIn("nodes", topology)
        self.assertEqual(api.device("0:7")["addresses"][0]["value"], "192.0.2.3")

    def test_reimport_keeps_detached_device_and_observation(self):
        store.save_diagram(self.diagram)
        store.save_observation({"id": "measurement", "deviceId": "0:8", "source": "manual", "observedAt": None})
        store.save_diagram({**self.diagram, "nodes": self.diagram["nodes"][:1], "lines": []})

        detail = api.device("0:8")
        self.assertFalse(detail["onMap"])
        self.assertEqual(detail["observations"][0]["id"], "measurement")
        self.assertEqual(
            [device_id for group in api.topology()["groups"] for device_id in group["deviceIds"]],
            ["0:7"],
        )

    def test_link_projection_requires_two_bound_shapes_or_a_unique_lldp_peer(self):
        nodes = self.diagram["nodes"] + [self.node("9", "设备 B", 4), self.node("10", "3楼接入", 5)]
        lines = self.diagram["lines"] + [
            {"id": "13", "beginShapeId": "7", "endShapeId": None},
            {"id": "14", "beginShapeId": "7", "endShapeId": "missing"},
        ]
        observations = [
            {"id": "target", "deviceId": "0:10", "identity": {"hostname": "floor-3"}},
            {
                "id": "neighbor", "deviceId": "0:7", "observedAt": None,
                "neighbors": [
                    {"remoteName": "设备 B"},
                    {"remoteName": "unknown"},
                    {"remoteName": " FLOOR-3 ", "localPort": "GE1/0/1", "remotePort": "GE1/0/2"},
                ],
            },
        ]
        topology = layered_topology({**self.diagram, "nodes": nodes, "lines": lines}, observations)

        self.assertEqual(topology["pendingLineCount"], 2)
        self.assertEqual(topology["pendingNeighborCount"], 2)
        self.assertEqual(
            [(link["fromId"], link["toId"], link["sourceType"]) for link in topology["links"]],
            [("0:7", "0:8", "visio_binding"), ("0:7", "0:10", "manual_lldp")],
        )
        self.assertIn("采集时间未知", topology["links"][1]["sourceRef"])

    def test_device_configuration_updates_inventory_and_topology_without_replacing_import(self):
        store.save_diagram(self.diagram)
        initial = api.device("0:7")
        self.assertEqual(initial["configuration"]["revision"], 0)
        values = ConfigurationInput(
            label="实测设备", managementIps=["2001:0db8::1"], groupId="distribution", revision=0,
        )
        saved = api.configure_device("0:7", values)
        self.assertEqual(saved["label"], "实测设备")
        self.assertEqual(saved["imported"]["label"], "设备 A")
        self.assertEqual(saved["configuration"]["revision"], 1)
        self.assertEqual(saved["addresses"][0]["value"], "2001:db8::1")
        self.assertFalse(api.device("0:8")["addresses"][0]["duplicate"])
        topology = api.topology()
        self.assertEqual(next(group for group in topology["groups"] if group["id"] == "distribution")["deviceIds"], ["0:7"])
        self.assertEqual([edge["sourceType"] for edge in topology["links"]], ["visio_binding"])
        self.assertEqual(store.read_diagram(), self.diagram)
        with self.assertRaises(HTTPException) as conflict:
            api.configure_device("0:7", values)
        self.assertEqual(conflict.exception.status_code, 409)

    def test_configuration_validates_ip_before_persisting(self):
        with self.assertRaises(ValidationError):
            ConfigurationInput(label="device", managementIps=["invalid"], groupId="gates", revision=0)
        with self.assertRaises(ValidationError):
            ConfigurationInput(label="device", managementIps=[5], groupId="gates", revision=0)

    def test_manual_device_and_same_tier_subordinates_follow_ownership(self):
        store.initialize()
        parent = api.create_device(NewDeviceInput(label="上级接入", managementIps=[], groupId="gates"))
        child = api.create_device(NewDeviceInput(
            label="下属接入", managementIps=["192.0.2.150"], groupId="gates", parentDeviceId=parent["id"],
        ))
        leaf = api.create_device(NewDeviceInput(
            label="下属服务", managementIps=[], groupId="wireless", parentDeviceId=child["id"],
        ))
        self.assertEqual(child["source"], "人工新增")
        self.assertIsNone(child["imported"])
        self.assertEqual(api.device(parent["id"])["subordinates"], [{"id": child["id"], "label": "下属接入"}])

        api.configure_device(parent["id"], ConfigurationInput(
            label="上级接入", managementIps=[], groupId="office", revision=1,
        ))
        self.assertEqual(api.device(child["id"])["ownership"]["groupId"], "office")
        self.assertEqual(api.device(leaf["id"])["ownership"]["groupId"], "wireless")
        topology = api.topology()
        office = next(group for group in topology["groups"] if group["id"] == "office")
        self.assertEqual(set(office["deviceIds"]), {child["id"], parent["id"]})
        self.assertEqual(topology["links"], [])

    def test_historical_manual_links_remain_in_database_but_not_in_topology(self):
        store.save_diagram(self.diagram)
        store.save_device_configuration("0:7", {
            "label": "设备 A", "managementIps": [], "groupId": "gates", "revision": 0,
            "links": [{"localPort": "GE1/0/1", "peerDeviceId": "0:8", "peerPort": "GE1/0/3"}],
        })
        api.configure_device("0:7", ConfigurationInput(
            label="设备 A", managementIps=[], groupId="office", revision=1,
        ))
        self.assertEqual(len(store.read_configurations("0:7")["0:7"]["links"]), 1)
        self.assertNotIn("links", api.device("0:7")["configuration"])
        self.assertEqual([edge["sourceType"] for edge in api.topology()["links"]], ["visio_binding"])

    def test_network_map_uses_same_inventory_as_home_and_labels_reference_edges(self):
        store.save_diagram(self.diagram)
        self.assertEqual(api.topology()["links"][0]["sourceType"], "visio_binding")
        self.assertEqual(api.current_network_map()["links"][0]["type"], "visio_reference")

        parent = api.create_device(NewDeviceInput(label="汇聚", managementIps=[], groupId="distribution"))
        child = api.create_device(NewDeviceInput(
            label="接入甲", managementIps=[], groupId="gates", parentDeviceId=parent["id"],
        ))
        store.save_observation({
            "id": "lldp-1", "deviceId": child["id"], "source": "手工 SSH", "observedAt": None,
            "neighbors": [
                {"remoteName": "汇聚", "localPort": "GE1/0/1", "remotePort": "GE1/0/2"},
                {"remoteName": "未登记设备"},
            ],
        })
        with patch.object(store, "read_diagram", side_effect=AssertionError("管理和拓扑不得读取旧图")):
            overview = api.architecture()
        graph = api.current_network_map()
        self.assertEqual(overview["groups"], graph["groups"])
        self.assertEqual(sum(len(group["deviceIds"]) for group in graph["groups"]), 4)
        self.assertEqual(
            [(edge["fromId"], edge["toId"], edge["type"]) for edge in graph["links"]],
            [(parent["id"], child["id"], "ownership"), (child["id"], parent["id"], "lldp"), ("0:7", "0:8", "visio_reference")],
        )
        self.assertEqual(graph["pendingNeighborCount"], 1)

    def test_visio_reference_requires_unique_device_endpoints_and_distinguishes_source(self):
        nodes = [
            {"id": "a", "x": 1, "y": 1, "width": 0.6, "height": 0.5},
            {"id": "b", "x": 4, "y": 1, "width": 0.6, "height": 0.5},
        ]
        diagram = {"source": "fixture.vsdx", "pageId": "0", "nodes": nodes, "lines": [
            {"id": "1", "beginShapeId": None, "endShapeId": None, "points": [[1.3, 1], [3.7, 1]]},
            {"id": "2", "beginShapeId": None, "endShapeId": None, "points": [[1.3, 1], [2.5, 1]]},
            {"id": "3", "beginShapeId": "a", "endShapeId": "b", "points": [[1.3, 1], [3.7, 1]]},
        ]}
        links, summary = visio_reference(diagram, {"0:a", "0:b"})
        self.assertEqual([link["type"] for link in links], ["visio_inferred", "visio_reference"])
        self.assertEqual(summary, {"bound": 1, "inferred": 1, "pending": 1})

    def test_management_status_matches_graph_inventory_and_detail(self):
        store.save_diagram(self.diagram)
        old_light = {
            "id": "historical", "deviceId": "0:8", "source": "历史 LLDP", "observedAt": None, "neighbors": [],
        }
        check = {
            "id": "check", "deviceId": "0:7", "source": "管理网段探针",
            "observedAt": datetime.now(timezone.utc).isoformat(), "reachability": "unreachable",
        }
        store.save_observation(old_light)
        store.save_observation(check)
        mapped = {item["id"]: item["status"] for item in api.current_network_map()["devices"]}
        for device in api.devices():
            self.assertEqual(device["status"], mapped[device["id"]])
            self.assertEqual(api.device(device["id"])["status"], mapped[device["id"]])
        self.assertEqual(mapped["0:7"]["state"], "unreachable")
        self.assertEqual(mapped["0:7"]["observationId"], "check")
        self.assertEqual(mapped["0:8"]["state"], "unknown")
        self.assertEqual(mapped["0:8"]["source"], "历史 LLDP")

    def test_status_uses_latest_explicit_reachability_and_marks_expired_data(self):
        now = datetime.now(timezone.utc)
        observations = [
            {"id": "still-fresh", "deviceId": "recent", "reachability": "reachable",
             "observedAt": (now - timedelta(minutes=2)).isoformat()},
            {"id": "old", "deviceId": "old", "reachability": "unreachable",
             "observedAt": (now - timedelta(minutes=16)).isoformat()},
            {"id": "just-lldp", "deviceId": "old", "observedAt": now.isoformat(), "neighbors": []},
            {"id": "future", "deviceId": "recent", "reachability": "unreachable",
             "observedAt": (now + timedelta(minutes=2)).isoformat()},
        ]
        devices = [{"id": name} for name in ("recent", "old", "missing")]
        statuses = [record["status"] for record in with_device_statuses(devices, observations, now)]
        self.assertEqual([item["state"] for item in statuses], ["reachable", "stale", "unknown"])
        self.assertEqual(statuses[1]["observationId"], "old")

    def test_design_revision_keeps_planned_links_out_of_current_network(self):
        store.save_diagram(self.diagram)
        draft = NetworkDesign(
            revision=0, positions={"0:7": {"x": 42, "y": 86}}, deviceKinds={"0:7": "switch"},
            links=[{
                "id": "draft-1", "fromId": "0:7", "toId": "0:8", "fromPort": "GE1/0/1", "toPort": "GE1/0/2",
                "mode": "trunk", "medium": "fiber", "vlans": [10, 20],
            }],
        )
        saved = api.update_network_design(draft)
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(api.read_network_design(), saved)
        self.assertEqual([link["type"] for link in api.current_network_map()["links"]], ["visio_reference"])
        with self.assertRaises(HTTPException) as conflict:
            api.update_network_design(draft)
        self.assertEqual(conflict.exception.status_code, 409)

    def test_design_checks_vlan_modes_and_port_reuse(self):
        link = {
            "id": "one", "fromId": "a", "toId": "b", "fromPort": "GE1/0/1", "toPort": "GE1/0/2",
            "mode": "access", "medium": "copper", "vlans": [10],
        }
        for invalid in (
            [{**link, "vlans": [10, 20]}],
            [{**link, "mode": "routed"}],
            [{**link, "vlans": [4095]}],
            [link, {**link, "id": "two", "toId": "c", "fromPort": "ge1/0/1"}],
        ):
            with self.subTest(links=invalid), self.assertRaises(ValidationError):
                NetworkDesign(revision=0, positions={}, links=invalid)

    def test_device_type_catalog_order_and_removal_preserve_design(self):
        store.save_diagram(self.diagram)
        catalog = api.device_types()
        updated = api.update_device_types(DeviceTypeCatalog(
            revision=catalog["revision"],
            types=[{"id": "camera", "label": "摄像机"}, *reversed(catalog["types"])],
        ))
        self.assertEqual(updated["types"][0], {"id": "camera", "label": "摄像机"})
        self.assertEqual(updated["types"][1:], catalog["types"][::-1])
        saved = api.update_network_design(NetworkDesign(
            revision=0, positions={}, links=[], deviceKinds={"0:7": "camera"},
        ))
        self.assertEqual(api.device("0:7")["deviceKindLabel"], "摄像机")
        self.assertEqual(api.current_network_map()["devices"][0]["deviceKind"], "camera")

        api.update_device_types(DeviceTypeCatalog(revision=updated["revision"], types=updated["types"][1:]))
        removed = api.device("0:7")
        self.assertIsNone(removed["deviceKind"])
        self.assertEqual(removed["deviceKindLabel"], "类型已失效")
        self.assertEqual(api.read_network_design(), saved)
        with self.assertRaises(HTTPException) as invalid:
            api.update_network_design(NetworkDesign(
                revision=saved["revision"], positions={}, links=[], deviceKinds={"0:8": "camera"},
            ))
        self.assertEqual(invalid.exception.status_code, 422)

    def test_device_edits_share_attributes_with_map_and_keep_observation_evidence(self):
        store.save_diagram(self.diagram)
        observed = {
            "id": "identity", "deviceId": "0:7", "source": "手工 SSH", "observedAt": None,
            "identity": {"hostname": "old-name", "model": "原型号", "version": "原版本"},
        }
        store.save_observation(observed)
        payload = ConfigurationInput(
            revision=0, label="新名称", groupId="office", managementIps=["192.0.2.42"],
            deviceKind="switch", hostname="new-name", model="新型号", softwareVersion="新版本",
        )
        detail = api.configure_device("0:7", payload)
        mapped = next(row for row in api.current_network_map()["devices"] if row["id"] == detail["id"])
        listed = next(row for row in api.devices() if row["id"] == detail["id"])
        self.assertEqual({field: detail[field] for field in mapped}, mapped)
        self.assertEqual({field: listed[field] for field in mapped}, mapped)
        self.assertEqual(mapped["addresses"][0]["value"], "192.0.2.42")
        self.assertEqual(mapped["model"], "新型号")
        self.assertEqual(mapped["deviceKind"], "switch")
        self.assertEqual(detail["observations"], [observed])

        draft = api.read_network_design()
        api.update_network_design(NetworkDesign(**{**draft, "deviceKinds": {"0:7": "router"}}))
        updated = api.configure_device("0:7", ConfigurationInput(
            revision=1, label="新名称", groupId="office", managementIps=[], hostname=None,
        ))
        self.assertEqual(updated["deviceKind"], "router")
        self.assertEqual(updated["hostname"], "old-name")
        self.assertEqual(updated["identitySources"]["hostname"], "手工 SSH")
        self.assertEqual(updated["model"], "新型号")


if __name__ == "__main__":
    unittest.main()
