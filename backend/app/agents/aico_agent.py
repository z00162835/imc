"""从 `aico.yaml` 读出 AICO 对话 Agent 的配置（SPEC 第 9.6 节）。

循环、系统提示词和模型的工具调用都在那份 YAML 里。这里只把它装成对象：
`aico_llm` 按它组请求，`aico_dialog.say` 按 `steps` 的顺序跑。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = Path(__file__).with_name("aico.yaml")


@dataclass(frozen=True)
class Tool:
    """发给模型的一个函数。`parameters` 是 JSON Schema。"""

    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)

    def as_anthropic(self) -> dict[str, Any]:
        schema = self.parameters or {"type": "object", "properties": {}}
        return {"name": self.name, "description": self.description, "input_schema": schema}


@dataclass(frozen=True)
class Completion:
    """一次 Messages 调用的参数。`max_tokens` 是 Anthropic 接口的必填项。

    不带 temperature：当前 SDK 的 messages.create 不接受这个参数。
    """

    max_tokens: int = 1024


@dataclass(frozen=True)
class Step:
    """循环里的一步：一段系统提示词，以及这一步允许模型调用的工具。"""

    id: str
    system: str
    tools: tuple[Tool, ...] = ()


@dataclass(frozen=True)
class AgentLoop:
    """一轮对话按 `steps` 的顺序各调用一次，不根据工具结果再转一圈。"""

    id: str
    completion: Completion
    steps: tuple[Step, ...]

    def step(self, step_id: str) -> Step:
        found = next((s for s in self.steps if s.id == step_id), None)
        if found is None:
            raise KeyError(step_id)
        return found

    def step_of(self, system: str) -> Step | None:
        return next((s for s in self.steps if s.system == system), None)


def _tool(raw: dict[str, Any]) -> Tool:
    if not raw.get("name"):
        raise ValueError("工具缺少 name")
    parameters = raw.get("parameters") or {}
    if not isinstance(parameters, dict):
        raise ValueError(f"工具 {raw['name']} 的 parameters 必须是对象")
    return Tool(name=str(raw["name"]), description=str(raw.get("description") or ""), parameters=parameters)


def _step(raw: dict[str, Any]) -> Step:
    system = raw.get("system")
    if not raw.get("id") or not isinstance(system, str) or not system.strip():
        raise ValueError("循环步骤需要 id 和非空的 system")
    tools = raw.get("tools") or []
    if not isinstance(tools, list):
        raise ValueError(f"步骤 {raw['id']} 的 tools 必须是列表")
    return Step(id=str(raw["id"]), system=system, tools=tuple(_tool(item) for item in tools))


def load(path: Path = CONFIG_PATH) -> AgentLoop:
    """读 YAML。缺字段或步骤重复时直接失败，避免静默退回另一套提示词。"""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} 的顶层必须是对象")
    completion = data.get("completion") or {}
    if not isinstance(completion, dict):
        raise ValueError("completion 必须是对象")
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("steps 至少要有一步")
    loaded = tuple(_step(item) for item in steps)
    ids = [s.id for s in loaded]
    if len(ids) != len(set(ids)):
        raise ValueError("steps 里的 id 不能重复")
    max_tokens = int(completion.get("max_tokens", 1024))
    if max_tokens < 1:
        raise ValueError("max_tokens 至少为 1")
    return AgentLoop(
        id=str(data.get("id") or "aico"),
        completion=Completion(max_tokens=max_tokens),
        steps=loaded,
    )


AICO = load()
ROUTE_PROMPT = AICO.step("route").system
REWRITE_PROMPT = AICO.step("rewrite").system
UNDERSTAND_PROMPT = AICO.step("understand").system
COMPOSE_PROMPT = AICO.step("compose").system
PRINCIPLE_PROMPT = AICO.step("principle").system
