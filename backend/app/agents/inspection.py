"""巡检 Agent：巡检版本、配置、容量等状况；执行处置动作。"""

from __future__ import annotations

from ..definitions import Observation
from ..world.tools import Gateway
from .registry import AgentSpec, register

ID = "inspection"


def observe(gw: Gateway) -> list[Observation]:
    world = gw.query(ID)
    found: list[Observation] = []
    for device in world.devices():
        if world.below_baseline(device):
            baseline = world.baseline(device)
            found.append(
                Observation(
                    kind="firmware_below_baseline",
                    object_type="device",
                    object_id=device.id,
                    found_by=ID,
                    evidence={"firmware": device.firmware, "baseline": baseline},
                    summary=f"{device.name} 的固件 {device.firmware} 低于基线 {baseline}",
                )
            )
    for site in world.sites():
        aps = [d for d in world.devices(site.id) if d.kind == "ap"]
        wifi5 = [d for d in aps if d.wifi_standard == "wifi5"]
        if aps and len(wifi5) * 2 >= len(aps):
            found.append(
                Observation(
                    kind="wifi5_majority",
                    object_type="site",
                    object_id=site.id,
                    found_by=ID,
                    evidence={"ap_total": len(aps), "ap_wifi5": len(wifi5)},
                    summary=f"{site.name} 的 {len(aps)} 台 AP 里有 {len(wifi5)} 台是 Wi-Fi 5",
                )
            )
    return found


def execute(gw: Gateway, task_id: int) -> str:
    return gw.apply_action(ID, task_id)


SPEC = register(
    AgentSpec(
        id=ID,
        name="巡检 Agent",
        layer="perception",
        description="巡检版本、配置、容量等状况；执行处置动作",
        tools=("world.query", "world.apply_action"),
        order=2,
    ),
    behavior=__import__("sys").modules[__name__],
)
