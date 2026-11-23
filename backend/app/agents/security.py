"""安全 Agent：检查安全暴露面，执行加固动作。"""

from __future__ import annotations

from ..definitions import Observation
from ..world.tools import Gateway
from .registry import AgentSpec, register

ID = "security"


def observe(gw: Gateway) -> list[Observation]:
    world = gw.query(ID)
    found: list[Observation] = []
    for device in world.devices():
        if device.mgmt_public_access:
            found.append(
                Observation(
                    kind="mgmt_public_access",
                    object_type="device",
                    object_id=device.id,
                    found_by=ID,
                    evidence={"mgmt_public_access": True},
                    summary=f"{device.name} 的管理接口可以从公网访问",
                )
            )
        if device.default_credential:
            found.append(
                Observation(
                    kind="default_credential",
                    object_type="device",
                    object_id=device.id,
                    found_by=ID,
                    evidence={"default_credential": True},
                    summary=f"{device.name} 仍在使用出厂默认口令",
                )
            )
    return found


def execute(gw: Gateway, task_id: int) -> str:
    return gw.apply_action(ID, task_id)


SPEC = register(
    AgentSpec(
        id=ID,
        name="安全 Agent",
        layer="perception",
        description="检查安全暴露面（管理面访问、口令）；执行加固动作",
        tools=("world.query", "world.apply_action"),
        order=3,
    ),
    behavior=__import__("sys").modules[__name__],
)
