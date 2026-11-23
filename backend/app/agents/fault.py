"""故障 Agent：发现已经发生的故障，定位到对象和证据；执行恢复动作。"""

from __future__ import annotations

from ..definitions import Observation
from ..world.tools import Gateway
from .registry import AgentSpec, register

ID = "fault"


def observe(gw: Gateway) -> list[Observation]:
    world = gw.query(ID)
    found: list[Observation] = []
    for device in world.devices():
        if device.role != "core":
            continue
        uplinks = world.uplinks(device.id)
        up = [l for l in uplinks if l.status == "up"]
        if len(uplinks) >= 2 and len(up) < 2:
            down_ports = "、".join(l.downstream_port for l in uplinks if l.status != "up")
            found.append(
                Observation(
                    kind="uplink_redundancy_lost",
                    object_type="device",
                    object_id=device.id,
                    found_by=ID,
                    evidence={
                        "uplinks": [
                            {"link_id": l.id, "port": l.downstream_port, "status": l.status} for l in uplinks
                        ]
                    },
                    summary=f"{device.name} 的 {len(uplinks)} 条上联里只有 {len(up)} 条可用，{down_ports} 故障",
                )
            )
    return found


def execute(gw: Gateway, task_id: int) -> str:
    return gw.apply_action(ID, task_id)


SPEC = register(
    AgentSpec(
        id=ID,
        name="故障 Agent",
        layer="perception",
        description="发现已经发生的故障，定位到对象和证据；执行恢复动作",
        tools=("world.query", "world.apply_action"),
        order=1,
    ),
    behavior=__import__("sys").modules[__name__],
)
