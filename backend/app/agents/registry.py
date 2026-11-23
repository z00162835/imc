"""成员注册表（SPEC 第 5.1 节）。

每个成员声明式登记名称、层、职责和可用工具。工具网关按这里的登记做许可检查，
Agent 入口的列表和集群图也从这里读取。增加成员只需新增一个模块并登记。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

LAYER_LABEL = {"master": "master", "business": "业务线", "perception": "感知和处置"}


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    layer: str  # master | business | perception
    description: str
    tools: tuple[str, ...]
    order: int = 100  # 同一层内的显示顺序


_SPECS: dict[str, AgentSpec] = {}
_BEHAVIORS: dict[str, Any] = {}


def register(spec: AgentSpec, behavior: Any = None) -> AgentSpec:
    _SPECS[spec.id] = spec
    if behavior is not None:
        _BEHAVIORS[spec.id] = behavior
    return spec


def get(agent_id: str) -> AgentSpec | None:
    return _SPECS.get(agent_id)


def behavior(agent_id: str) -> Any:
    return _BEHAVIORS[agent_id]


def all_agents() -> list[AgentSpec]:
    layers = list(LAYER_LABEL)
    return sorted(_SPECS.values(), key=lambda a: (layers.index(a.layer), a.order))


def has_tool(agent_id: str, tool: str) -> bool:
    spec = _SPECS.get(agent_id)
    return spec is not None and tool in spec.tools


def name_of(agent_id: str) -> str:
    spec = _SPECS.get(agent_id)
    return spec.name if spec else agent_id
