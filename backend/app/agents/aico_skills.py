"""AICO 的技能目录（SPEC 第 9.8 节）。

技能只声明何时使用、允许哪些只读工具、要不要概念句。
选中之前，提示词里只有 id 和一句话。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_DIR = Path(__file__).with_name("skills")

# 这些说法归评估模型，先于「这是什么」和看板上的「价值」筛选。
MODEL_PHRASES = (
    "价值分析模型",
    "风险分析模型",
    "评估模型",
    "商机模型",
    "机会分析模型",
    "模型综述",
    "模型描述",
    "怎么算",
    "如何计算",
    "怎么计算",
    "怎么得出",
    "如何得出",
    "怎么来的",
    "怎么评",
    "算式",
    "公式",
)


@dataclass(frozen=True)
class Skill:
    id: str
    description: str
    kind: str
    owner: str
    tools: tuple[str, ...]
    calls: tuple[dict[str, str], ...]
    concept: bool
    prompt: str


_FORBIDDEN = frozenset(
    {
        "world.apply_action",
        "world.build",
        "world.sync",
        "world.update_fact",
        "findings.open",
        "findings.resolve",
        "tasks.push",
        "tasks.close",
        "cluster.dispatch",
    }
)


def _load(path: Path) -> Skill:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not raw.get("id") or not raw.get("description"):
        raise ValueError(f"{path.name} 需要 id 和 description")
    tools = raw.get("tools") or []
    calls = raw.get("calls") or []
    if not isinstance(tools, list) or not isinstance(calls, list):
        raise ValueError(f"{path.name} 的 tools 和 calls 必须是列表")
    description = str(raw["description"]).strip()
    if len(description) > 200:
        raise ValueError(f"{path.name} 的 description 超过 200 字")
    prompt = raw.get("prompt") or ""
    if not isinstance(prompt, str):
        raise ValueError(f"{path.name} 的 prompt 必须是文字")
    return Skill(
        id=str(raw["id"]),
        description=description,
        kind=str(raw.get("kind") or "dialogue"),
        owner=str(raw.get("owner") or "aico"),
        tools=tuple(str(t) for t in tools),
        calls=tuple({"agent": str(item["agent"]), "capability": str(item["capability"])} for item in calls),
        concept=bool(raw.get("concept")),
        prompt=prompt.strip("\n"),
    )


SKILLS: dict[str, Skill] = {}


def _read() -> dict[str, Skill]:
    loaded = [_load(p) for p in sorted(_DIR.glob("*.yaml"))]
    if len({s.id for s in loaded}) != len(loaded):
        raise ValueError("技能 id 不能重复")
    return {s.id: s for s in loaded}


def install() -> None:
    """启动时检查技能声明，并把对话技能的提示词接到循环上。"""
    from . import analysis  # noqa: F401  登记分析 Agent 及其能力
    from .aico_agent import AICO, Step
    from .aico_tools import TOOLS
    from .registry import has_tool

    global SKILLS
    SKILLS = _read()
    for skill in SKILLS.values():
        for tool in skill.tools:
            if tool not in TOOLS:
                raise ValueError(f"技能 {skill.id} 使用了对话里没有的工具 {tool}")
        if skill.kind == "dialogue" and skill.calls:
            raise ValueError(f"对话技能 {skill.id} 不能调用成员能力")
        if skill.kind == "builtin" and not skill.calls:
            raise ValueError(f"内置技能 {skill.id} 要写明调用哪个成员的哪项能力")
        for call in skill.calls:
            if call["capability"] in _FORBIDDEN:
                raise ValueError(f"技能 {skill.id} 不能调用 {call['capability']}")
            if not has_tool(call["agent"], call["capability"]):
                raise ValueError(f"技能 {skill.id} 调用的 {call['agent']}.{call['capability']} 没有登记")
            if call["capability"] not in analysis.CAPABILITIES:
                raise ValueError(f"技能 {skill.id} 的 {call['capability']} 没有处理函数")
    extra = []
    have = {step.id for step in AICO.steps}
    for skill in SKILLS.values():
        if skill.kind != "dialogue" or not skill.prompt or skill.id in have:
            continue
        extra.append(Step(skill.id, skill.prompt, tuple(TOOLS[name] for name in skill.tools)))
    if extra:
        object.__setattr__(AICO, "steps", AICO.steps + tuple(extra))


def step(skill_id: str):
    """选中之后才取出的提示词和工具。"""
    from .aico_agent import Step

    from .aico_tools import TOOLS

    skill = SKILLS[skill_id]
    if not skill.prompt:
        raise KeyError(skill_id)
    return Step(skill.id, skill.prompt, tuple(TOOLS[name] for name in skill.tools))


def catalog() -> list[dict[str, str]]:
    """选技能时交给模型的清单：只有对话技能的 id 和一句话。"""
    return [{"id": s.id, "description": s.description} for s in SKILLS.values() if s.kind == "dialogue"]


def slash_catalog() -> list[dict[str, str]]:
    """输入框里用 / 选择的内置技能。按 id 排序。"""
    rows = [{"id": s.id, "description": s.description} for s in SKILLS.values() if s.kind == "builtin"]
    return sorted(rows, key=lambda row: row["id"])


def builtin_invocation(text: str) -> str | None:
    """句首 `技能id` 或 `/技能id` 调用已登记的内置技能。大小写不限。对话技能不走这里。"""
    matched = re.match(r"^(?:/)?([A-Za-z][A-Za-z0-9_-]*)\b", text.strip())
    if matched is None:
        return None
    skill = SKILLS.get(matched.group(1).lower())
    if skill is None or skill.kind != "builtin":
        return None
    return skill.id


install()


def model_phrase(text: str) -> bool:
    """评估模型的说法。固定词，或「模型」配上解释、分析、综述、描述、机会。"""
    if any(phrase in text for phrase in MODEL_PHRASES):
        return True
    return "模型" in text and any(mark in text for mark in ("解释", "分析", "综述", "描述", "机会"))


def skill_for(world: str, text: str, understood: dict[str, Any], *, lookup: bool = False) -> str | None:
    """这一轮用哪个技能。守门和未识别没有技能。"""
    if lookup:
        return "lookup"
    if understood.get("kind") not in ("ask", "answer"):
        return None
    if model_phrase(text) or understood.get("intent") == "model_note":
        return "model"
    if understood.get("intent") == "term":
        return "term"
    if understood.get("intent") == "definition":
        return "task"
    if world == "kanban":
        return "kanban"
    return "task"
