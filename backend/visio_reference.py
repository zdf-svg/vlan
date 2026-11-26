import math
import re


ENDPOINT_TOLERANCE = 0.045
PORT = re.compile(r"(?:[A-Z]{1,10}\d*(?:[/_.]\d+){1,3}|GE\d+|\d+ETH\d+)", re.I)
MARKET_SOURCE = "水果市场网络拓扑 2025-07-28.vsdx"


def reference_notes(diagram):
    if not diagram or (diagram["source"], diagram["pageId"]) != (MARKET_SOURCE, "0"):
        return []
    topics = {"77": "道闸接入说明", "200": "备核心超融合端口标注", "201": "主核心超融合端口标注"}
    notes = [
        {"id": note["id"], "text": f"{topics[note['id']]}（原图图元 {note['id']}）：{note['label']}"}
        for note in diagram.get("labels", []) if note["id"] in topics
    ]
    addresses = {label["id"]: label["label"] for label in diagram.get("labels", [])}
    if "456" in addresses and any(line["id"] == "103" for line in diagram["lines"]):
        notes.append({
            "id": "gate-unlabeled-102",
            "text": f"主核心 G0/0/10 的道闸支线末端为无标题图元 102，邻近地址标注 {addresses['456']}，设备身份待核。",
        })
    return notes


def near_device(point, nodes):
    x, y = point
    matches = []
    for node in nodes:
        if not node.get("width") or not node.get("height"):
            continue
        dx = max(0, abs(x - node["x"]) - node["width"] / 2)
        dy = max(0, abs(y - node["y"]) - node["height"] / 2)
        if math.hypot(dx, dy) <= ENDPOINT_TOLERANCE:
            matches.append(node["id"])
    return matches[0] if len(matches) == 1 else None


def nearby_port(point, labels):
    ranked = sorted(
        (math.dist(point, (label["x"], label["y"])), label["label"])
        for label in labels if PORT.fullmatch(label["label"])
    )
    if not ranked or ranked[0][0] > 0.28:
        return None
    if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < 0.08:
        return None
    return ranked[0][1]


def gate_references(diagram, allowed, used):
    if (diagram["source"], diagram["pageId"]) != (MARKET_SOURCE, "0"):
        return []
    shapes = {line["id"]: line for line in diagram["lines"]}
    labels = {label["id"]: label for label in diagram.get("labels", [])}
    if "77" not in labels:
        return []

    # These trunks were traced in the original Visio connector geometry. The
    # imported endpoints alone omit the bends of master-based connectors.
    trunks = (
        ("8", "54", ("346", "229"), range(402, 417)),
        ("9", "133", ("347", "230"), range(423, 438)),
    )
    result = []
    for core, bus, guides, port_ids in trunks:
        core_id = f"0:{core}"
        if core_id not in allowed or not all(shape in shapes for shape in (bus, *guides)):
            continue
        points = shapes[bus]["points"]
        if len(points) < 2:
            continue
        (left, height), (right, _) = sorted((points[0], points[-1]), key=lambda point: point[0])
        ports = [labels[str(port)] for port in port_ids if str(port) in labels]
        for branch in diagram["lines"]:
            if branch["id"] in used or len(branch["points"]) != 2:
                continue
            top, tip = sorted(branch["points"], key=lambda point: point[1], reverse=True)
            if (
                abs(top[1] - height) > 0.02 or not left <= top[0] <= right
                or abs(top[0] - tip[0]) > 0.02 or not 0.5 <= top[1] - tip[1] <= 0.9
            ):
                continue
            peer = near_device(tip, diagram["nodes"])
            candidates = [port for port in ports if abs(port["x"] - top[0]) <= 0.25]
            if peer is None or peer == core or f"0:{peer}" not in allowed or len(candidates) != 1:
                continue
            port = candidates[0]
            path = "、".join((bus, *guides, branch["id"], port["id"], "77"))
            result.append({
                "id": f"reference:0:gate:{branch['id']}", "fromId": core_id, "toId": f"0:{peer}",
                "type": "visio_inferred",
                "label": (
                    f"{diagram['source']} · 页 0 · 道闸接入支线推断 · 图元 {path}"
                    f" · 原图核心端口 {port['label']}（待核） · 对端端口未标注"
                ),
            })
            used.add(branch["id"])
    return result


def hyperconverged_references(diagram, allowed, used):
    if (diagram["source"], diagram["pageId"]) != (MARKET_SOURCE, "0"):
        return []
    labels = {label["id"]: label["label"] for label in diagram.get("labels", [])}
    shapes = {line["id"] for line in diagram["lines"]}
    nodes = {"1": "0:29", "2": "0:206", "3": "0:211"}
    groups = (
        ("0:9", "200", ("230", "215"), {"1ETH0": "217", "2ETH0": "221", "1ETH2": "219", "3ETH2": "223", "2ETH2": "222"}),
        ("0:8", "201", ("229", "216"), {"3ETH0": "227", "1ETH3": "225", "2ETH3": "226", "3ETH3": "228"}),
    )
    links = []
    for core, note, guides, branches in groups:
        if core not in allowed or not all(guide in shapes for guide in guides):
            continue
        for core_port, node, peer_port in re.findall(r"(TG0/0/\d+)\s*---\s*超融合\s*([123])(ETH\d+)", labels.get(note, "")):
            branch = branches.get(node + peer_port)
            target = nodes[node]
            if branch not in shapes or branch in used or target not in allowed:
                continue
            evidence = "、".join((*guides, branch, note))
            links.append({
                "id": f"reference:0:cluster:{branch}", "fromId": core, "toId": target, "type": "visio_inferred",
                "label": (
                    f"{diagram['source']} · 页 0 · 超融合分支和图注 · 图元 {evidence}"
                    f" · 原图端口 {core_port} ↔ {peer_port}（待核）"
                ),
            })
            used.add(branch)
    return links


def visio_reference(diagram, allowed):
    if diagram is None:
        return [], {"bound": 0, "inferred": 0, "pending": 0}
    page = diagram["pageId"]
    nodes = diagram["nodes"]
    labels = diagram.get("labels", [])
    lines = diagram["lines"]
    links = []
    used = set()
    bound_count = 0
    for line in lines:
        points = line.get("points", [])
        explicit = bool(line["beginShapeId"] and line["endShapeId"])
        begin = line["beginShapeId"] or (near_device(points[0], nodes) if points else None)
        end = line["endShapeId"] or (near_device(points[-1], nodes) if points else None)
        if begin is None or end is None or begin == end:
            continue
        start_id, end_id = f"{page}:{begin}", f"{page}:{end}"
        if start_id not in allowed or end_id not in allowed:
            continue
        reference_type = "visio_reference" if explicit else "visio_inferred"
        method = "原图端点绑定" if explicit else "原图线端与设备外框位置推断"
        prefix = f"{diagram['source']} · 页 {page} · 图元 {line['id']} · {method}"
        annotations = []
        if points:
            for label, point in (("起点", points[0]), ("终点", points[-1])):
                port = nearby_port(point, labels)
                if port:
                    annotations.append(f"{label}邻近标注 {port}（待核）")
        if line.get("label"):
            annotations.append(line["label"])
        links.append({
            "id": f"reference:{page}:{line['id']}", "fromId": start_id, "toId": end_id,
            "type": reference_type, "label": " · ".join([prefix, *annotations]),
        })
        used.add(line["id"])
        bound_count += int(explicit)
    links.extend(gate_references(diagram, allowed, used))
    links.extend(hyperconverged_references(diagram, allowed, used))
    return links, {"bound": bound_count, "inferred": len(links) - bound_count, "pending": len(lines) - len(used)}
