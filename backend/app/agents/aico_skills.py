"""AICO 的技能目录（SPEC 第 9.8 节）。

技能只声明何时使用、允许哪些只读工具、要不要概念句。
选中之前，提示词里只有 id 和一句话。
"""

from __future__ import annotations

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
    tools: tuple[str, ...]
    concept: bool


def _load(path: Path) -> Skill:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not raw.get("id") or not raw.get("description"):
        raise ValueError(f"{path.name} 需要 id 和 description")
    tools = raw.get("tools") or []
    if not isinstance(tools, list):
        raise ValueError(f"{path.name} 的 tools 必须是列表")
    return Skill(id=str(raw["id"]), description=str(raw["description"]).strip(), tools=tuple(str(t) for t in tools), concept=bool(raw.get("concept")))


SKILLS: dict[str, Skill] = {s.id: s for s in (_load(p) for p in sorted(_DIR.glob("*.yaml")))}


def catalog() -> list[dict[str, str]]:
    """选技能时交给模型的清单：只有 id 和一句话。"""
    return [{"id": s.id, "description": s.description} for s in SKILLS.values()]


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
    if world == "kanban":
        return "kanban"
    return "task"
