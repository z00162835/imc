"""模拟事件（SPEC 第 5.6 节）：让语义世界里的事实发生变化，演示 Agent 推送新任务、并入已有任务、合成模式任务。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from sqlalchemy.orm import Session

from ..agents import aico
from ..world.query import World
from ..world.tools import Gateway


@dataclass(frozen=True)
class DemoEvent:
    id: str
    name: str
    flow: str
    change: Callable[[World], dict[str, Any] | None]  # 返回 None 表示不会改变事实，事件不可用


def _device_change(name: str, fields: dict[str, Any]) -> Callable[[World], dict[str, Any] | None]:
    def change(world: World) -> dict[str, Any] | None:
        device = world.device_by_name(name)
        if device is None or all(getattr(device, k) == v for k, v in fields.items()):
            return None
        return {"kind": "set_device_facts", "device_id": device.id, "fields": fields}

    return change


def _backup_uplink_down(world: World) -> dict[str, Any] | None:
    device = world.device_by_name("SW-CORE-01")
    link = next((l for l in world.uplinks(device.id) if l.downstream_port == "GE0/0/2"), None) if device else None
    if link is None or link.status == "down":
        return None
    return {"kind": "set_link_status", "link_ids": [link.id], "value": "down"}


EVENTS: list[DemoEvent] = [
    DemoEvent(
        "E-DEFAULT-CRED",
        "上海站点 SW-ACC-31 被恢复出厂设置",
        "risk",
        _device_change("SW-ACC-31", {"default_credential": True}),
    ),
    DemoEvent(
        "E-MGMT-EXPOSED",
        "南京站点 FW-EDGE-21 的管理接口被开放到公网",
        "risk",
        _device_change("FW-EDGE-21", {"mgmt_public_access": True}),
    ),
    DemoEvent("E-LINK-DOWN", "集团总部 SW-CORE-01 的备用上联 GE0/0/2 故障", "risk", _backup_uplink_down),
    DemoEvent(
        "E-AP-REPLACED",
        "武汉站点 AP-71-01 故障，现场用库存的 Wi-Fi 5 备件替换",
        "value",
        _device_change("AP-71-01", {"model": "AP-510", "wifi_standard": "wifi5"}),
    ),
]


def list_events(session: Session) -> list[dict[str, Any]]:
    world = World(session)
    return [{"id": e.id, "name": e.name, "flow": e.flow, "available": e.change(world) is not None} for e in EVENTS]


def trigger(session: Session, event_id: str) -> aico.RoundResult | None:
    """触发事件，返回这一轮的结果。事件不存在返回 None；不可用抛 ValueError。"""
    event = next((e for e in EVENTS if e.id == event_id), None)
    if event is None:
        return None
    change = event.change(World(session))
    if change is None:
        raise ValueError("这个事件现在不会改变任何事实")
    Gateway(session).sync("knowledge", change, event.name)
    return aico.dispatch(session)
