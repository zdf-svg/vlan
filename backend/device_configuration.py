from collections import Counter, defaultdict
from functools import cache
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress, StringConstraints, field_validator

from backend.network_design import DeviceKind
from backend.topology import GROUPS, diagram_group


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
GROUP_METADATA = {group: (label, tier) for group, label, tier in GROUPS}
TIER_RANK = {tier: index for index, tier in enumerate(("edge", "core", "distribution", "access", "services"))}


class NewDeviceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Text
    managementIps: list[IPvAnyAddress] = Field(max_length=32)
    groupId: Text
    parentDeviceId: Text | None = None
    deviceKind: DeviceKind | None = None
    hostname: Text | None = None
    model: Text | None = None
    softwareVersion: Text | None = None

    @field_validator("managementIps", mode="before")
    @classmethod
    def validate_ip_inputs(cls, values):
        if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
            raise ValueError("管理 IP 必须是 IPv4 或 IPv6 地址列表。")
        return values

    @field_validator("managementIps")
    @classmethod
    def validate_unique_ips(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("同一设备的管理 IP 不能重复。")
        return values

    @field_validator("groupId")
    @classmethod
    def validate_group(cls, group):
        if group not in GROUP_METADATA:
            raise ValueError("请选择有效的网络分区。")
        return group


class ConfigurationInput(NewDeviceInput):
    revision: int = Field(ge=0, strict=True)


def ownerships(records, configurations):
    declared = {}
    parents = {}
    for record in records:
        device_id = record["id"]
        configuration = configurations.get(device_id)
        if configuration is None:
            group = diagram_group(
                record["source"], record["pageId"],
                {"id": record["shapeId"], "label": record["label"]},
            ) if record["onMap"] else "unknown"
        else:
            group = configuration["groupId"]
            parents[device_id] = configuration["parentDeviceId"]
        declared[device_id] = group

    @cache
    def effective_group(device_id):
        group = declared[device_id]
        parent_group = declared.get(parents.get(device_id))
        if parent_group and GROUP_METADATA[parent_group][1] == GROUP_METADATA[group][1]:
            return effective_group(parents[device_id])
        return group

    result = {}
    for device_id in declared:
        group = effective_group(device_id)
        label, tier = GROUP_METADATA[group]
        result[device_id] = {
            "groupId": group, "groupLabel": label, "tier": tier, "parentDeviceId": parents.get(device_id),
        }
    return result


def validate_ownership(configuration, inventory, device_id=None):
    parent_id = configuration.parentDeviceId
    group = configuration.groupId
    tier = GROUP_METADATA[group][1]
    rank = TIER_RANK.get(tier)
    if parent_id is not None:
        if parent_id == device_id:
            raise ValueError("上级设备不能是本设备。")
        parent = next((record["ownership"] for record in inventory if record["id"] == parent_id), None)
        if parent is None:
            raise ValueError("所选上级设备已不存在。")
        parent_rank = TIER_RANK.get(parent["tier"])
        if rank is None or parent_rank is None or not (parent_rank < rank or parent["groupId"] == group):
            raise ValueError("请选择同分区或更高层级的上级设备。")

    if device_id is not None:
        children = [record["ownership"] for record in inventory if record["ownership"]["parentDeviceId"] == device_id]
        if children and (rank is None or any(TIER_RANK.get(child["tier"], -1) < rank for child in children)):
            raise ValueError("设备不能移到下属设备的层级以下，请先调整下属归属。")


def effective_inventory(records, configurations):
    affiliations = ownerships(records, configurations)
    devices = []
    for record in records:
        device_id = record["id"]
        data = {**record, "ownership": affiliations[device_id]}
        config = configurations.get(device_id)
        if config is None:
            data["addresses"] = [dict(address) for address in record["addresses"]]
        else:
            data["label"] = config["label"]
            data["addresses"] = [
                {"shapeId": f"manual:{address}", "value": address, "association": "manual_config"}
                for address in config["managementIps"]
            ]
        devices.append(data)
    counts = Counter(address for device in devices for address in {row["value"] for row in device["addresses"]})
    for device in devices:
        for address in device["addresses"]:
            address["duplicate"] = counts[address["value"]] > 1
    return devices


IDENTITY_FIELDS = ("hostname", "model", "softwareVersion")


def with_device_identity(inventory, configurations, observations):
    observed = defaultdict(dict)
    for record in observations:
        identity = record.get("identity") or {}
        fields = observed[record["deviceId"]]
        for field in IDENTITY_FIELDS:
            value = identity.get("version" if field == "softwareVersion" else field)
            if value:
                fields.setdefault(field, (value, record.get("source")))

    devices = []
    for device in inventory:
        device_id = device["id"]
        configuration = configurations.get(device_id, {})
        data, sources = {}, {}
        for field in IDENTITY_FIELDS:
            manual = configuration.get(field)
            data[field], sources[field] = (
                (manual, "人工登记") if manual else observed[device_id].get(field, (None, None))
            )
        devices.append({**device, **data, "identitySources": sources})
    return devices
