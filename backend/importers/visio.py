import math
import posixpath
import re
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from backend.storage import store

NS = {"v": "http://schemas.microsoft.com/office/visio/2012/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
ADDRESS = re.compile(r"(?:\d{1,3}\.){3}\d{1,3}")
PORT = re.compile(r"(?:[A-Z]+\d*[_/]\d+(?:/\d+)?|\d+ETH\d+)(?:\s|$)", re.I)


def cells(element):
    return {cell.get("N"): cell.get("V") for cell in element.findall("v:Cell", NS)}


def number(values, name, default=0):
    value = values.get(name)
    return float(value) if value not in (None, "") else default


def line_points(shape, values):
    begin = [number(values, "BeginX"), number(values, "BeginY")]
    end = [number(values, "EndX"), number(values, "EndY")]
    angle = number(values, "Angle")
    origin_x = number(values, "PinX", begin[0])
    origin_y = number(values, "PinY", begin[1])
    loc_x = number(values, "LocPinX")
    loc_y = number(values, "LocPinY")
    points = [begin]
    if not shape.get("Master") and not any(number(values, f) for f in ("FlipX", "FlipY")):
        for row in shape.findall("v:Section[@N='Geometry']/v:Row", NS):
            if row.get("T") not in ("MoveTo", "LineTo", "ArcTo"):
                continue
            coordinates = cells(row)
            x = number(coordinates, "X") - loc_x
            y = number(coordinates, "Y") - loc_y
            point = [
                origin_x + x * math.cos(angle) - y * math.sin(angle),
                origin_y + x * math.sin(angle) + y * math.cos(angle),
            ]
            if math.dist(point, points[-1]) > 0.00001:
                points.append(point)
    if math.dist(end, points[-1]) > 0.00001:
        points.append(end)
    return points


def read_topology(path):
    with ZipFile(path) as archive:
        pages = ET.fromstring(archive.read("visio/pages/pages.xml"))
        relationships = ET.fromstring(archive.read("visio/pages/_rels/pages.xml.rels"))
        page_info = pages.find("v:Page", NS)
        relationship_id = page_info.find("v:Rel", NS).get(f"{REL}id")
        target = next(r.get("Target") for r in relationships if r.get("Id") == relationship_id)
        member = posixpath.normpath(posixpath.join("visio/pages", target))
        if not member.startswith("visio/pages/"):
            raise ValueError("Unsupported Visio page reference")
        page = ET.fromstring(archive.read(member))

    page_id = page_info.get("ID")
    size = cells(page_info.find("v:PageSheet", NS))
    bindings = defaultdict(dict)
    for connection in page.findall("v:Connects/v:Connect", NS):
        bindings[connection.get("FromSheet")][connection.get("FromCell")] = connection.get("ToSheet")

    nodes, labels, lines, addresses = [], [], [], []
    for shape in page.findall("v:Shapes/v:Shape", NS):
        shape_id = shape.get("ID")
        values = cells(shape)
        text = shape.find("v:Text", NS)
        title = " ".join("".join(text.itertext()).split()) if text is not None else ""
        if "BeginX" in values and "EndX" in values:
            endpoints = bindings[shape_id]
            lines.append({
                "id": shape_id, "points": line_points(shape, values),
                "beginShapeId": endpoints.get("BeginX"), "endShapeId": endpoints.get("EndX"),
                "label": title,
            })
            continue
        if not title or "PinX" not in values or "PinY" not in values:
            continue
        record = {
            "id": shape_id, "label": title, "x": number(values, "PinX"),
            "y": number(values, "PinY"), "width": number(values, "Width"),
            "height": number(values, "Height"),
        }
        if ADDRESS.fullmatch(title):
            addresses.append(record)
        elif 0.25 <= record["height"] <= 0.9 and record["width"] < 1.6 and len(title) <= 25 and not PORT.match(title):
            nodes.append({**record, "addresses": []})
        else:
            labels.append(record)

    counts = Counter(item["label"] for item in addresses)
    for address in addresses:
        candidates = [
            node for node in nodes
            if abs(node["x"] - address["x"]) < 0.16 and 0.06 < node["y"] - address["y"] < 0.42
        ]
        if len(candidates) == 1:
            candidates[0]["addresses"].append({
                "value": address["label"], "shapeId": address["id"],
                "duplicate": counts[address["label"]] > 1, "association": "position_inferred",
            })
        else:
            labels.append(address)

    return {
        "source": Path(path).name, "pageId": page_id,
        "pageWidth": number(size, "PageWidth"), "pageHeight": number(size, "PageHeight"),
        "nodes": nodes, "labels": labels, "lines": lines,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="导入 Visio 底图")
    parser.add_argument("visio", type=Path)
    args = parser.parse_args()
    diagram = read_topology(args.visio)
    store.save_diagram(diagram)
    print(f"已导入 {len(diagram['nodes'])} 个设备候选、{len(diagram['lines'])} 条图上线段")
