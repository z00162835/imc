"""知识构建 Agent：构建和维护语义世界，落实事实变更，同步外部变化。

这里的函数只由工具网关调用（`world.build`、`world.sync`、`world.update_fact`）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..world import seed
from ..world.models import Device, Link
from ..world.query import WIFI_LABEL, World, yes_no
from .registry import AgentSpec, register

SPEC = register(
    AgentSpec(
        id="knowledge",
        name="知识构建 Agent",
        layer="perception",
        description="构建和维护语义世界的对象、关系、事实和预制定义；落实事实变更；把外部发生的变化同步进语义世界",
        tools=("world.query", "world.build", "world.sync", "world.update_fact"),
        order=4,
    )
)

FIELD_LABEL = {
    "mgmt_public_access": "管理面公网访问",
    "default_credential": "默认口令",
    "firmware": "固件",
    "model": "型号",
    "wifi_standard": "Wi-Fi 标准",
}


def _show(field: str, value: Any) -> str:
    if isinstance(value, bool):
        return yes_no(value)
    if field == "wifi_standard":
        return WIFI_LABEL[value]
    return str(value)


def build(session: Session) -> str:
    seed.write_seed(session)
    world = World(session)
    return f"建好语义世界：{len(world.sites())} 个站点、{len(world.devices())} 台设备、{len(world.links())} 条链路"


def apply_change(session: Session, change: dict[str, Any]) -> str:
    """把一条事实变更写进语义世界，返回对变更的描述。"""
    world = World(session)
    if change["kind"] == "set_device_facts":
        device = session.get(Device, change["device_id"])
        parts = []
        for field, value in change["fields"].items():
            setattr(device, field, value)
            parts.append(f"{FIELD_LABEL.get(field, field)}={_show(field, value)}")
        session.flush()
        return f"{device.name}：" + "，".join(parts)
    if change["kind"] == "set_link_status":
        parts = []
        for link_id in change["link_ids"]:
            link = session.get(Link, link_id)
            link.status = change["value"]
            parts.append(f"{world.link_label(link)} 状态={change['value']}")
        session.flush()
        return "；".join(parts)
    raise ValueError(f"未知的事实变更：{change['kind']}")
