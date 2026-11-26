import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.device_configuration import (
    IDENTITY_FIELDS, ConfigurationInput, NewDeviceInput, effective_inventory,
    validate_ownership, with_device_identity,
)
from backend.device_status import with_device_statuses
from backend.network_design import DeviceTypeCatalog, NetworkDesign
from backend.network_map import device_architecture, network_map
from backend.storage import store
from backend.topology import layered_topology

web = store.ROOT / "web" / "dist"
NO_CACHE = {"Cache-Control": "no-store"}


@asynccontextmanager
async def lifespan(app):
    store.initialize()
    release_file = web / "release.json"
    app.state.release = json.loads(release_file.read_text())["release"] if release_file.is_file() else None
    app.state.started_at = datetime.now(timezone.utc).isoformat()
    yield


app = FastAPI(title="水果市场网络运维", lifespan=lifespan)


@app.middleware("http")
async def protect_browser_writes(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and origin:
        if origin != f"{request.url.scheme}://{request.headers.get('host')}":
            return Response(status_code=403)
    return await call_next(request)


lan_ip = os.environ.get("VLAN_SERVICE_LAN_IP")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"] + ([lan_ip] if lan_ip else []))


@app.get("/api/health")
def health(response: Response):
    response.headers.update(NO_CACHE)
    return {
        "status": "ready", "mode": "offline", "release": app.state.release,
        "instanceId": os.environ.get("VLAN_SERVICE_INSTANCE"), "startedAt": app.state.started_at,
    }


@app.get("/api/topology")
def topology():
    diagram = store.read_diagram() or {"source": "设备台账", "pageId": "", "nodes": [], "lines": []}
    configurations = store.read_configurations()
    inventory = effective_inventory(store.read_devices(), configurations)
    maintained = [record for record in inventory if record["id"] in configurations]
    return layered_topology(diagram, store.read_observations(), maintained)


def active_inventory(configurations=None):
    if configurations is None:
        configurations = store.read_configurations()
    inventory = effective_inventory(store.read_devices(), configurations)
    return [device for device in inventory if device["onMap"] or device["id"] in configurations]


@app.get("/api/device-architecture")
def architecture():
    return device_architecture(active_inventory())


@app.get("/api/network-map")
def current_network_map():
    configurations = store.read_configurations()
    observations = store.read_observations()
    inventory = complete_inventory(active_inventory(configurations), configurations, observations)
    return network_map(inventory, observations, store.read_diagram())


@app.get("/api/network-design")
def read_network_design():
    return store.read_network_design()


@app.put("/api/network-design")
def update_network_design(design: NetworkDesign):
    try:
        return store.save_network_design(design.model_dump(mode="json", exclude_none=True), validate_types=True)
    except store.ConfigurationConflict as error:
        raise HTTPException(status_code=409, detail="拓扑设计已被更新，重新载入后再保存。") from error
    except store.UnknownDevice as error:
        raise HTTPException(status_code=422, detail=f"设计中引用的设备已不存在：{error.device_id}") from error
    except store.UnknownDeviceType as error:
        raise HTTPException(status_code=422, detail="所选设备类型已移除，请重新选择。") from error


@app.get("/api/device-types")
def device_types():
    return store.read_device_types()


@app.put("/api/device-types")
def update_device_types(catalog: DeviceTypeCatalog):
    try:
        return store.save_device_types(catalog.model_dump(mode="json"))
    except store.ConfigurationConflict as error:
        raise HTTPException(status_code=409, detail="设备类型目录已更新，请重新载入。") from error


def kind_context():
    labels = {item["id"]: item["label"] for item in store.read_device_types()["types"]}
    kinds = store.read_network_design()["deviceKinds"]
    return labels, kinds


def with_device_kinds(inventory, context=None):
    labels, kinds = context if context is not None else kind_context()
    rows = []
    for device in inventory:
        kind = kinds.get(device["id"])
        rows.append({
            **device, "deviceKind": kind if kind in labels else None,
            "deviceKindLabel": labels.get(kind) or ("类型已失效" if kind and kind != "unknown" else None),
        })
    return rows


def complete_inventory(inventory, configurations, observations, context=None):
    inventory = with_device_identity(inventory, configurations, observations)
    return with_device_kinds(with_device_statuses(inventory, observations), context)


@app.get("/api/devices")
def devices():
    configurations = store.read_configurations()
    inventory = effective_inventory(store.read_devices(), configurations)
    return complete_inventory(inventory, configurations, store.read_observations())


@app.post("/api/devices", status_code=201)
def create_device(configuration: NewDeviceInput):
    device_id = f"manual:{uuid4().hex}"
    try:
        validate_ownership(configuration, devices())
        store.create_registered_device(device_id, configuration.model_dump(mode="json", exclude_unset=True))
    except store.UnknownDeviceType as error:
        raise HTTPException(status_code=422, detail="所选设备类型已移除，请重新选择。") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return device(device_id)


@app.get("/api/devices/{device_id}")
def device(device_id: str):
    diagram = store.read_diagram()
    if ":" not in device_id and diagram:
        device_id = f"{diagram['pageId']}:{device_id}"
    records = store.read_devices()
    raw = next((record for record in records if record["id"] == device_id), None)
    if raw is None:
        raise HTTPException(status_code=404, detail="设备库没有此记录")
    configurations = store.read_configurations()
    inventory = effective_inventory(records, configurations)
    record = next(row for row in inventory if row["id"] == device_id)
    configuration = configurations.get(device_id)
    if configuration is None:
        configuration = {
            "label": raw["label"], "managementIps": list(dict.fromkeys(address["value"] for address in raw["addresses"])),
            "revision": 0, "updatedAt": None,
        }
    context = kind_context()
    configuration = {
        key: configuration[key] for key in ("label", "managementIps", "revision", "updatedAt")
    } | {key: configuration.get(key) for key in IDENTITY_FIELDS} | {
        key: record["ownership"][key] for key in ("groupId", "parentDeviceId")
    } | {"deviceKind": context[1].get(device_id)}
    observations = store.read_observations(device_id)
    record = complete_inventory([record], configurations, observations, context)[0]
    lines = []
    if diagram and raw["onMap"]:
        shape = raw["shapeId"]
        lines = [
            {"id": line["id"], "beginShapeId": line["beginShapeId"], "endShapeId": line["endShapeId"]}
            for line in diagram["lines"] if shape in (line["beginShapeId"], line["endShapeId"])
        ]
    return {
        **record, "lines": lines, "observations": observations,
        "configuration": configuration,
        "imported": None if raw["source"] == "人工新增" else {"label": raw["label"], "addresses": raw["addresses"]},
        "subordinates": [
            {"id": row["id"], "label": row["label"]} for row in inventory
            if row["ownership"]["parentDeviceId"] == device_id
        ],
    }


@app.put("/api/devices/{device_id}/configuration")
def configure_device(device_id: str, configuration: ConfigurationInput):
    try:
        validate_ownership(configuration, devices(), device_id)
        store.save_device_configuration(device_id, configuration.model_dump(mode="json", exclude_unset=True))
    except store.UnknownDevice as error:
        raise HTTPException(status_code=404, detail="设备或上级设备已不存在。") from error
    except store.ConfigurationConflict as error:
        raise HTTPException(status_code=409, detail="设备信息已更新，请重新载入后再保存。") from error
    except store.UnknownDeviceType as error:
        raise HTTPException(status_code=422, detail="所选设备类型已移除，请重新选择。") from error
    except store.OwnershipConflict as error:
        raise HTTPException(status_code=422, detail="当前归属会形成循环，请选择其他上级设备。") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return device(device_id)


if web.is_dir():
    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
    def panel():
        return FileResponse(web / "index.html", headers=NO_CACHE)

    app.mount("/", StaticFiles(directory=web, html=True), name="web")
