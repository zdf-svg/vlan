from collections import defaultdict

from backend.topology import GROUPS, lldp_links
from backend.visio_reference import reference_notes, visio_reference


def device_architecture(inventory):
    members = defaultdict(list)
    for device in inventory:
        members[device["ownership"]["groupId"]].append(device["id"])
    choices = [{"id": group, "label": label, "tier": tier} for group, label, tier in GROUPS]
    return {
        "groups": [
            {**choice, "deviceIds": members[choice["id"]]}
            for choice in choices if choice["tier"] != "distribution" or members[choice["id"]]
        ],
        "configurationGroups": choices,
    }


def network_map(inventory, observations, diagram=None):
    properties = (
        "id", "label", "ownership", "status", "addresses", "deviceKind", "deviceKindLabel",
        "hostname", "model", "softwareVersion", "identitySources",
    )
    devices = {
        device["id"]: {key: device[key] for key in properties}
        for device in inventory
    }
    ownership = []
    for device in devices.values():
        parent = device["ownership"]["parentDeviceId"]
        if parent in devices and parent != device["id"]:
            ownership.append({
                "id": f"ownership:{device['id']}", "fromId": parent, "toId": device["id"],
                "type": "ownership", "label": "台账归属",
            })
    observations, pending = lldp_links(devices, observations)
    adjacency = [
        {"id": link["id"], "fromId": link["fromId"], "toId": link["toId"],
         "type": "lldp", "label": link["sourceRef"]}
        for link in observations
    ]
    references, reference_summary = visio_reference(diagram, devices)
    return {
        "groups": device_architecture(inventory)["groups"],
        "devices": list(devices.values()),
        "links": ownership + adjacency + references,
        "pendingNeighborCount": pending,
        "referenceSummary": reference_summary,
        "referenceNotes": reference_notes(diagram),
    }
