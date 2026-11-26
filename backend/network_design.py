from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Coordinate = Annotated[float, Field(ge=-100000, le=100000, allow_inf_nan=False)]
VlanId = Annotated[int, Field(strict=True, ge=1, le=4094)]
DeviceKind = Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")]


class DeviceType(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: DeviceKind
    label: Name


class DeviceTypeCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0, strict=True)
    types: list[DeviceType] = Field(max_length=100)

    @model_validator(mode="after")
    def unique_types(self):
        ids = {kind.id for kind in self.types}
        labels = {kind.label.casefold() for kind in self.types}
        if "unknown" in ids or len(ids) != len(self.types) or len(labels) != len(self.types):
            raise ValueError("设备类型名称和标识必须唯一，「未分类」标识不可更改。")
        return self


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: Coordinate
    y: Coordinate


class DesignLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Name
    fromId: Name
    toId: Name
    fromPort: Name
    toPort: Name
    mode: Literal["access", "trunk", "routed", "unknown"]
    medium: Literal["copper", "fiber", "virtual", "unknown"]
    vlans: list[VlanId] = Field(max_length=4094)

    @model_validator(mode="after")
    def validate_link(self):
        if self.fromId == self.toId:
            raise ValueError("设计连线需要选择两台不同设备。")
        if len(set(self.vlans)) != len(self.vlans):
            raise ValueError("同一条设计链路的 VLAN 不能重复。")
        if self.mode == "access" and len(self.vlans) > 1:
            raise ValueError("Access 链路最多填写一个数据 VLAN。")
        if self.mode in ("routed", "unknown") and self.vlans:
            raise ValueError("当前链路模式不接受 VLAN 列表。")
        return self


class NetworkDesign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0, strict=True)
    positions: dict[Name, Position] = Field(max_length=2000)
    links: list[DesignLink] = Field(max_length=2000)
    deviceKinds: dict[Name, DeviceKind] | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def unique_links_and_ports(self):
        if len({link.id for link in self.links}) != len(self.links):
            raise ValueError("设计链路 ID 重复。")
        ports = set()
        for link in self.links:
            for device, port in ((link.fromId, link.fromPort), (link.toId, link.toPort)):
                endpoint = (device, port.casefold())
                if endpoint in ports:
                    raise ValueError(f"端口 {port} 已用于另一条设计连线。")
                ports.add(endpoint)
        return self
