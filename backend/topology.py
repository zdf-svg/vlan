from collections import defaultdict


MARKET_DIAGRAM = "水果市场网络拓扑 2025-07-28.vsdx"
GROUPS = (
    ("edge", "出口与安全", "edge"),
    ("core", "核心骨干", "core"),
    ("distribution", "汇聚设备", "distribution"),
    ("gates", "道闸接入", "access"),
    ("office", "办公与无线接入", "access"),
    ("wireless", "无线管理", "services"),
    ("platform", "超融合与存储", "services"),
    ("unknown", "待确认", "unknown"),
)

# These shape IDs are specific to page 0 of the dated Visio source. They
# describe drawing sections and do not establish physical links or uplinks.
MARKET_ZONES = {
    "gates": {
        "11", "80", "84", "87", "90", "93", "96", "99", "105", "108", "111", "114", "117",
        "120", "122", "123", "125", "132", "136", "139", "142", "145", "148", "151", "154",
        "157", "160", "163", "166", "169", "172", "175", "177", "178", "179",
    },
    "office": {
        "66", "477", "478", "479", "480", "481", "482", "486", "487", "488", "495",
        "496", "497", "498", "507", "508", "509", "514", "515", "516", "517", "523", "526",
    },
}
MARKET_ZONE_BY_SHAPE = {
    shape: group for group, shapes in MARKET_ZONES.items() for shape in shapes
}
GROUP_BY_LABEL = {
    "办公外网": "edge", "移动外网": "edge", "电信外网": "edge",
    "主防火墙": "edge", "备防火墙": "edge", "WAF": "edge",
    "主核心交换机": "core", "备核心交换机": "core",
    "AC": "wireless",
    "华为存储": "platform", "存储交换机": "platform", "数据通信交换机": "platform",
    "超融合1": "platform", "超融合2": "platform", "超融合3": "platform",
}


def name_key(label):
    return " ".join(label.split()).casefold()


def diagram_group(source, page, node):
    source_zones = MARKET_ZONE_BY_SHAPE if (source, page) == (MARKET_DIAGRAM, "0") else {}
    return GROUP_BY_LABEL.get(node["label"]) or source_zones.get(node["id"], "unknown")


def lldp_links(devices, observations):
    by_name = defaultdict(set)
    for device_id, node in devices.items():
        key = name_key(node["label"])
        if key:
            by_name[key].add(device_id)
    for observation in observations:
        key = name_key((observation.get("identity") or {}).get("hostname") or "")
        if observation["deviceId"] in devices and key:
            by_name[key].add(observation["deviceId"])

    links = []
    pending = 0
    for observation in observations:
        origin = observation["deviceId"]
        if origin not in devices:
            continue
        for index, neighbor in enumerate(observation.get("neighbors", [])):
            targets = by_name[name_key(neighbor.get("remoteName") or "")]
            if len(targets) != 1 or origin in targets:
                pending += 1
                continue
            ports = f"{neighbor.get('localPort', '?')} ↔ {neighbor.get('remotePort', '?')}"
            evidence_time = observation.get("observedAt") or "采集时间未知"
            links.append({
                "id": f"lldp:{observation['id']}:{index}",
                "fromId": origin,
                "toId": next(iter(targets)),
                "sourceType": "manual_lldp",
                "sourceRef": f"手工 LLDP · {ports} · {evidence_time}",
            })
    return links, pending


def layered_topology(diagram, observations, maintained=()):
    page = diagram["pageId"]
    source = diagram["source"]
    imported = {f"{page}:{node['id']}": node for node in diagram["nodes"]}
    records = {record["id"]: record for record in maintained}
    devices = dict(imported)
    for device_id, record in records.items():
        devices.setdefault(device_id, {"id": record["shapeId"], "label": record["label"]})
    memberships = defaultdict(list)
    for device_id, node in devices.items():
        record = records.get(device_id)
        group = record["ownership"]["groupId"] if record else diagram_group(source, page, node)
        memberships[group].append(device_id)

    links = []
    for line in diagram["lines"]:
        if not line["beginShapeId"] or not line["endShapeId"]:
            continue
        start = f"{page}:{line['beginShapeId']}"
        end = f"{page}:{line['endShapeId']}"
        if start == end or start not in imported or end not in imported:
            continue
        links.append({
            "id": f"visio:{page}:{line['id']}", "fromId": start, "toId": end,
            "sourceType": "visio_binding", "sourceRef": f"Visio · 页 {page} · 图元 {line['id']}",
        })

    pending_lines = len(diagram["lines"]) - len(links)
    observed_links, pending_neighbors = lldp_links(devices, observations)
    return {
        "source": source,
        "groups": [
            {"id": group, "label": label, "tier": tier, "deviceIds": memberships[group]}
            for group, label, tier in GROUPS if group != "distribution" or memberships[group]
        ],
        "configurationGroups": [
            {"id": group, "label": label, "tier": tier} for group, label, tier in GROUPS
        ],
        "links": links + observed_links,
        "pendingLineCount": pending_lines,
        "pendingNeighborCount": pending_neighbors,
    }
