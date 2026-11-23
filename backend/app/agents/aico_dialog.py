"""AICO 的对话：对话与当前对话、指代范围、问题类型、焦点（SPEC 第 9 节）。

契约：AICO 不改变任务的标题、目标、成员、状态和世界事实，只通过 `turns.write` 写自己的对话记录。
一轮分三步：理解（模型，或规则匹配）→ 取材（后端按当前事实拼出回答、说明、焦点和解释）→ 措辞（模型，或模板文字）。
没有配置模型、调用出错、模型的文字里出现材料之外的数字或对象名时，退到确定性路径。读取事态时不调用模型。
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..definitions import glossary
from ..services import kanban as kanban_service
from ..services.access import ApiError
from ..services.situation import SUBJECT_TYPE, Situations
from ..world.models import Conversation, Turn, User
from ..world.tools import Gateway
from . import aico, aico_llm, registry

ALL_WORLDS = ("kanban", "risk", "value", "lead", "tenant", "site", "device", "agent")
RESET_WORDS = ("恢复默认", "清除焦点")
OUT_OF_SCOPE_WORDS = ("换成", "换一个", "切换到", "新建", "删除", "关闭任务")
CATEGORY_WORDS = {"安全": "security", "可用性": "availability", "版本": "version"}
CATEGORIES = tuple(CATEGORY_WORDS.values())

RESET_REPLY = "已恢复默认，清除了这个主体上的焦点。"
OUT_OF_SCOPE_REPLY = "我只回答当前主体上的问题、调整关注点，不会更换、新建或关闭主体，也不会替你执行操作。要换主体，请在左侧列表里选择。"

# 各世界里的问题类型（SPEC 第 9.3 节）。类型是封闭的：模型只能从这里选，归不进去就是未识别。
_TASK_INTENTS = {
    "what": "这是什么问题、这条任务说的是什么",
    "explain": "为什么成立，依据和证据是什么",
    "level": "为什么是这个等级或分级；可以点名某个站点或设备",
    "calc": "风险分、等级、商机得分是怎么算出来的",
    "how": "怎么处理、下一步该做什么",
    "after": "审核通过或采纳之后会发生什么、会不会中断业务",
    "impact": "不处理会怎样、影响哪些设备",
    "order": "先处理哪个、为什么分批、批次的顺序",
    "who": "谁发现的、谁评估、谁来执行",
    "object": "只是想看某台设备、某个站点，或它们的上联、下联、端口、链路",
    "term": "问一个术语是什么意思",
}
INTENTS: dict[str, dict[str, str]] = {
    "risk": _TASK_INTENTS,
    "value": _TASK_INTENTS,
    "lead": {
        "what": "这条线索是什么",
        "explain": "为什么是这个分级、得分是怎么算的",
        "how": "怎么处理，转化还是搁置",
        "who": "谁发现的、谁评估",
        "term": "问一个术语是什么意思",
    },
    "tenant": {
        "what": "这个租户是什么情况",
        "order": "先处理哪条任务",
        "rank": "哪个站点最需要关注",
        "category": "只看某一类风险：安全、可用性或版本",
        "value": "看机会和线索",
        "object": "只是想看某个站点",
        "term": "问一个术语是什么意思",
    },
    "site": {
        "what": "这个站点是什么情况",
        "order": "先处理哪条任务",
        "category": "只看某一类风险：安全、可用性或版本",
        "value": "看机会和线索",
        "object": "只是想看某台设备",
        "term": "问一个术语是什么意思",
    },
    "device": {
        "what": "这台设备是什么、做什么用",
        "impact": "它出问题会影响哪些设备",
        "connect": "它的上联、下联、相邻设备",
        "risk": "它有什么风险",
        "term": "问一个术语是什么意思",
    },
    "agent": {
        "what": "这个成员是做什么的",
        "found": "它发现了什么",
        "review": "哪些任务在等审核",
        "collab": "它和谁协作",
        "term": "问一个术语是什么意思",
    },
    "kanban": {
        "filter": "按类别、高风险、价值机会或站点筛选任务卡片",
        "order": "今天先做什么、先处理哪条任务",
        "term": "问一个术语是什么意思",
    },
}
KANBAN_SUGGESTIONS = [("今天先做什么", "order"), ("只看高风险", "filter"), ("只看安全", "filter"), ("看机会", "filter")]


def _try(texts: list[str]) -> str:
    return "可以试试：" + "".join(f"「{t}」" for t in texts[:3]) + "。" if texts else ""


# ----------------------------------------------------------------------
# 对话
# ----------------------------------------------------------------------
def _check_world(world: str) -> None:
    if world not in ALL_WORLDS:
        raise ApiError(404, "没有这个世界")


def conversations(session: Session, user: User, world: str) -> list[Conversation]:
    _check_world(world)
    return list(
        session.scalars(
            select(Conversation)
            .where(Conversation.user_id == user.id, Conversation.world == world)
            .order_by(Conversation.id.desc())
        )
    )


def current(session: Session, user: User, world: str) -> Conversation | None:
    return session.scalars(
        select(Conversation).where(
            Conversation.user_id == user.id, Conversation.world == world, Conversation.is_current.is_(True)
        )
    ).first()


def turn_count(session: Session, conv: Conversation) -> int:
    return session.scalar(select(func.count(Turn.id)).where(Turn.conversation_id == conv.id)) or 0


def create(session: Session, user: User, world: str) -> Conversation:
    """新建对话并设为当前。当前对话还没有轮时，仍返回它，不堆出多条空对话。"""
    _check_world(world)
    cur = current(session, user, world)
    if cur is not None:
        if turn_count(session, cur) == 0:
            return cur
        cur.is_current = False
    conv = Conversation(user_id=user.id, world=world, title="新对话", is_current=True)
    session.add(conv)
    session.flush()
    return conv


def get_own(session: Session, user: User, conversation_id: int) -> Conversation:
    conv = session.get(Conversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise ApiError(404, "对话不存在")
    return conv


def select_conversation(session: Session, user: User, conversation_id: int) -> Conversation:
    conv = get_own(session, user, conversation_id)
    for other in conversations(session, user, conv.world):
        other.is_current = other.id == conv.id
    session.flush()
    return conv


def turns(session: Session, conv: Conversation) -> list[Turn]:
    return list(session.scalars(select(Turn).where(Turn.conversation_id == conv.id).order_by(Turn.id)))


def conversation_json(session: Session, conv: Conversation) -> dict[str, Any]:
    last = session.scalars(select(Turn).where(Turn.conversation_id == conv.id).order_by(Turn.id.desc())).first()
    return {
        "id": conv.id,
        "world": conv.world,
        "title": conv.title,
        "is_current": conv.is_current,
        "turn_count": turn_count(session, conv),
        "created_at": conv.created_at.isoformat(),
        "last_turn_at": last.created_at.isoformat() if last else None,
    }


def _via(turn: Turn) -> dict[str, str] | None:
    """这一轮的理解和措辞各走的哪条路径：`llm`、`rule`（规则匹配）、`template`（模板文字）。"""
    c = turn.composed
    return {"understand": c["understand"], "compose": c["compose"]} if c else None


def turn_json(sits: Situations, conv: Conversation, turn: Turn) -> dict[str, Any]:
    return {
        "id": turn.id,
        "conversation_id": conv.id,
        "world": conv.world,
        "subject_type": turn.subject_type,
        "subject_id": turn.subject_id,
        "subject_title": sits.subject_title(turn.subject_type, turn.subject_id),
        "text": turn.text,
        "reply": turn.reply,
        "kind": turn.kind,
        "via": _via(turn),
        "created_at": turn.created_at.isoformat(),
    }


# ----------------------------------------------------------------------
# 焦点
# ----------------------------------------------------------------------
def current_focus(session: Session, user: User, world: str, subject_type: str, subject_id: Any) -> Turn | None:
    """主体的当前焦点：当前对话里针对它的最近一轮 focus；最近一轮是 reset 或没有则无焦点。"""
    conv = current(session, user, world)
    if conv is None:
        return None
    q = select(Turn).where(
        Turn.conversation_id == conv.id, Turn.subject_type == subject_type, Turn.kind.in_(("focus", "reset"))
    )
    q = q.where(Turn.subject_id.is_(None) if subject_id is None else Turn.subject_id == str(subject_id))
    turn = session.scalars(q.order_by(Turn.id.desc())).first()
    return turn if turn is not None and turn.kind == "focus" else None


def viewed_turn(session: Session, user: User, world: str, subject_type: str, subject_id: Any, turn_id: int) -> Turn:
    """按轮查看（SPEC 第 9.2 节）：只能是当前对话里针对这个主体的一轮 focus，否则 404。只读。"""
    conv = current(session, user, world)
    turn = session.get(Turn, turn_id)
    sid = None if subject_id is None else str(subject_id)
    if (
        conv is None
        or turn is None
        or turn.conversation_id != conv.id
        or turn.kind != "focus"
        or turn.subject_type != subject_type
        or turn.subject_id != sid
    ):
        raise ApiError(404, "这一轮不在当前对话里，或者不是针对这个主体的回答")
    return turn


def _focus_turn(session: Session, user: User, world: str, subject_type: str, subject_id: Any, turn_id: int | None) -> Turn | None:
    """带轮号时是指定的那一轮，否则是主体的当前焦点。"""
    if turn_id is None:
        return current_focus(session, user, world, subject_type, subject_id)
    return viewed_turn(session, user, world, subject_type, subject_id, turn_id)


def _asked(session: Session, user: User, world: str, subject_type: str, subject_id: Any) -> set[str]:
    """当前对话里已经对这个主体问过的问题类型。"""
    conv = current(session, user, world)
    if conv is None:
        return set()
    q = select(Turn).where(Turn.conversation_id == conv.id, Turn.subject_type == subject_type, Turn.kind == "focus")
    q = q.where(Turn.subject_id.is_(None) if subject_id is None else Turn.subject_id == str(subject_id))
    return {t.focus["intent"] for t in session.scalars(q)}


def _suggest(pairs: list[tuple[str, str]], asked: set[str]) -> list[str]:
    """建议问题：还没问过的类型在前；都问过了就原样给。"""
    fresh = [text for text, intent in pairs if intent not in asked]
    return (fresh or [text for text, _ in pairs])[:4]


def fingerprint(view: dict[str, Any]) -> str:
    """一轮回答所依据的材料的指纹。事实变化后指纹不同，存下来的模型文字就不再显示。"""
    advice = view["advice"]
    parts = [view["reply"], view.get("summary"), advice["summary"], advice["explanation"], [s["text"] for s in advice["steps"]]]
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def situation_for(session: Session, user: User, world: str, sid: Any, default: bool = False, turn_id: int | None = None) -> dict[str, Any]:
    """当前用户在该主体上的当前事态；焦点取自该世界的当前对话，按当前的世界事实重算。不调用模型。

    带 `turn_id` 时返回那一轮回答下的事态（按轮查看），算法相同，不改变当前焦点。
    """
    _check_world(world)
    sits = Situations(session, user)
    subject = sits.load(world, sid)
    sit = sits.default(world, subject)
    if default:
        return sit
    subject_type, subject_id = SUBJECT_TYPE[world], sit["subject"]["id"]
    sit["suggestions"] = _suggest(sits.suggestions(world, subject), _asked(session, user, world, subject_type, subject_id))
    latest = current_focus(session, user, world, subject_type, subject_id)
    turn = latest if turn_id is None else viewed_turn(session, user, world, subject_type, subject_id, turn_id)
    if turn is None:
        return sit
    view = sits.focus_view(world, subject, turn.focus)
    composed = turn.composed or {}
    fresh = composed.get("fingerprint") == fingerprint(view)
    # 模型写的文字只在材料没变时显示；事实变了就用按当前材料拼出的模板文字
    written = composed if fresh and composed.get("compose") == "llm" else {}
    advice = dict(view["advice"])
    if written.get("advice"):
        advice["summary"] = written["advice"]
    summary = written.get("summary") or view["summary"]
    # 默认的说明和建议留着：界面上可以切回原文、展开完整的处置说明
    sit["default"] = {"summary": sit["subject"]["summary"], "advice": sit["advice"]}
    if summary:
        sit["subject"] = dict(sit["subject"], summary=summary)
    sit["emphasis"] = view["emphasis"]
    sit["related"] = view["related"]
    sit["advice"] = advice
    sit["focus"] = {
        "conversation_id": turn.conversation_id,
        "turn_id": turn.id,
        "text": turn.text,
        "reply": turn.reply,
        "answer": written.get("reply") or view["reply"],
        "changed": bool(composed.get("fingerprint")) and not fresh,
        "latest": latest is not None and latest.id == turn.id,
        "intent": turn.focus["intent"],
    }
    return sit


def _kanban_emphasis(sits: Situations, focus: dict[str, Any]) -> dict[str, Any]:
    if focus["intent"] == "order":
        first = _first_task(sits)
        return {"item_ids": [first.id] if first else [], "metric_keys": []}
    return kanban_service.filter_emphasis(sits.scope, focus["params"]["filters"])


def kanban_for(session: Session, user: User, turn_id: int | None = None) -> dict[str, Any]:
    """看板和当前的筛选；带 `turn_id` 时按那一轮的筛选高亮。"""
    sits = Situations(session, user)
    data = kanban_service.kanban(sits.scope)
    turn = _focus_turn(session, user, "kanban", "kanban", None, turn_id)
    data["emphasis"] = None if turn is None else _kanban_emphasis(sits, turn.focus)
    data["suggestions"] = _suggest(KANBAN_SUGGESTIONS, set())
    return data


# ----------------------------------------------------------------------
# 理解：这句话在问什么
# ----------------------------------------------------------------------
def _has(text: str, *words: str) -> bool:
    return any(w in text for w in words)


def _site_names(name: str) -> list[str]:
    names = [name]
    for affix in ("站点", "集团"):
        short = name.replace(affix, "")
        if short and short != name:
            names.append(short)
    return names


def _candidates(sits: Situations, world: str, subject: Any) -> list[tuple[list[str], list[dict[str, Any]]]]:
    """这个世界里能被点名的对象：只有设备和站点。一个候选可以展开成几个对象（模式任务里点名站点，指的是它里面的成员）。"""
    if world in ("risk", "value"):
        # 任务涉及的站点里的设备；模式任务还可以点名站点
        sites = sits.task_site_list(subject)
        out = [([d.name], [{"type": "device", "id": d.id}]) for s in sites for d in sits.scope.devices(s.id)]
        if subject.scope == "pattern":
            out += [(_site_names(s.name), sits.member_refs(subject, s.id)) for s in sites]
        return out
    if world == "tenant":
        return [(_site_names(s.name), [{"type": "site", "id": s.id}]) for s in sits.scope.sites(subject.id)]
    if world == "site":
        return [([d.name], [{"type": "device", "id": d.id}]) for d in sits.scope.devices(subject.id)]
    if world == "kanban":
        return [(_site_names(s.name), [{"type": "site", "id": s.id}]) for s in sits.scope.sites()]
    return []


def _named(text: str, candidates: list[tuple[list[str], list[dict[str, Any]]]], exact: bool = False) -> list[dict[str, Any]]:
    """句子里点名的对象。`exact` 用于模型给出的对象名：要和候选的名字完全一致。"""
    lowered = text.lower()
    out: list[dict[str, Any]] = []
    for names, refs in candidates:
        if any((n.lower() == lowered) if exact else (n.lower() in lowered) for n in names):
            out += [r for r in refs if r not in out]
    return out


def _direction(text: str) -> str | None:
    up, down = "上联" in text, "下联" in text
    if up and not down:
        return "up"
    if down and not up:
        return "down"
    if up or down or _has(text, "端口", "链路", "连接", "邻居"):
        return "both"
    return None


def _category(text: str) -> str | None:
    return next((code for word, code in CATEGORY_WORDS.items() if word in text), None)


def _why(text: str) -> bool:
    return _has(text, "为什么", "为何", "凭什么", "怎么是", "怎么会是")


def _asks_what(text: str) -> bool:
    if _has(text, "为什么", "为何", "凭什么", "怎么"):
        return False
    return _has(text, "是什么", "什么是", "什么意思", "指什么", "什么叫", "啥意思", "啥是", "是啥", "解释一下")


def _term(text: str) -> str | None:
    """在问一个术语：「BIA 是什么」「什么是上联冗余」。「这是什么问题」问的是主体，不是术语。"""
    if not _asks_what(text) or _has(text, "这", "它"):
        return None
    term = glossary.find(text)
    return term.id if term else None


HOW_WORDS = ("怎么处理", "怎么办", "怎么做", "怎么解决", "怎么修", "如何处理", "如何解决", "下一步", "我该", "该做什么", "要做什么", "处置", "处理方法", "怎么决定")
ORDER_WORDS = ("先处理", "先做", "先审", "先批", "先看哪", "优先", "顺序", "哪个先", "最急", "最要紧")


def _match(world: str, text: str, named: bool) -> tuple[str, dict[str, Any]] | None:
    """规则匹配：按世界把一句话归到一个问题类型。归不进去返回 None。"""
    term = _term(text)
    if term:
        return "term", {"term": term}

    if world in ("risk", "value"):
        if _has(text, "怎么算", "如何计算", "怎么计算", "怎么得出", "如何得出", "怎么来的", "怎么评", "算式", "公式"):
            return "calc", {}
        if _has(text, "分批", "批次", "下一批", *ORDER_WORDS):
            return "order", {}
        if _has(text, "通过后", "通过之后", "审核后", "批准后", "执行后", "采纳后", "采纳之后", "采纳会", "会发生什么", "中断业务", "会不会中断", "会中断"):
            return "after", {}
        if _why(text) and (
            _has(text, "等级", "级别", "分级", "评级", "定级", "得分", "评分", "风险分", "高风险", "中风险", "低风险")
            or re.search(r"(是|算|为|成)\s*(高|中|低|[ABCabc])", text)
        ):
            return "level", {}
        if _has(text, "影响", "波及", "不处理", "不处置", "不管", "放着", "后果", "会怎样", "会怎么样"):
            return "impact", {}
        if _has(text, *HOW_WORDS):
            return "how", {}
        if "谁" in text:
            return "who", {}
        if _why(text) or _has(text, "原因", "依据", "证据", "怎么回事"):
            return "explain", {}
        if _asks_what(text) or _has(text, "什么问题", "什么情况", "什么机会", "讲讲", "说明一下", "介绍"):
            return "what", {}
        direction = _direction(text) if _has(text, "上联", "下联", "端口", "链路") else None
        if named or direction:
            return "object", {"direction": direction}
        return None

    if world == "lead":
        if _why(text) or _has(text, "原因", "依据", "评分", "得分", "分级", "怎么算", "怎么来的"):
            return "explain", {}
        if _has(text, "转化", "搁置", *HOW_WORDS):
            return "how", {}
        if "谁" in text:
            return "who", {}
        if _asks_what(text) or _has(text, "什么情况", "什么机会", "讲讲", "介绍"):
            return "what", {}
        return None

    if world in ("tenant", "site"):
        if world == "tenant" and "哪个站点" in text:
            return "rank", {}
        if _has(text, *ORDER_WORDS):
            return "order", {}
        category = _category(text)
        if category:
            return "category", {"category": category}
        if _has(text, "机会", "价值"):
            return "value", {}
        if _asks_what(text) or _has(text, "什么情况", "概况", "总体", "整体情况", "介绍"):
            return "what", {}
        if named:
            return "object", {}
        return None

    if world == "device":
        if _has(text, "影响", "波及", "出问题", "挂了", "宕机", "坏了"):
            return "impact", {}
        if _has(text, "上联", "下联", "连接", "邻居"):
            return "connect", {"direction": _direction(text)}
        if _has(text, "风险", "问题"):
            return "risk", {}
        if _asks_what(text) or _has(text, "做什么", "干什么", "什么设备", "介绍"):
            return "what", {}
        return None

    if world == "agent":
        if "发现" in text:
            return "found", {}
        if "审核" in text:
            return "review", {}
        if _asks_what(text) or _has(text, "做什么", "干什么", "职责", "负责", "介绍"):
            return "what", {}
        if _has(text, "协作", "配合", "谁"):
            return "collab", {}
        return None

    # Kanban
    if _has(text, "先做", "先处理", "优先", "最急", "最要紧", "先审"):
        return "order", {}
    params = {"category": _category(text), "high": "高风险" in text, "value": _has(text, "价值", "机会")}
    if named or params["category"] or params["high"] or params["value"]:
        return "filter", params
    return None


def _by_rules(world: str, text: str, candidates: list) -> dict[str, Any]:
    """确定性路径的理解：先判断重置和越界，再按世界匹配问题类型。"""
    if _has(text, *RESET_WORDS):
        return {"kind": "reset"}
    if _has(text, *OUT_OF_SCOPE_WORDS):
        return {"kind": "out_of_scope"}
    named = _named(text, candidates)
    hit = _match(world, text, bool(named))
    if hit is None:
        return {"kind": "unclear"}
    return {"kind": "ask", "intent": hit[0], "params": hit[1], "named": named}


def _by_model(model: aico_llm.Model, sits: Situations, world: str, subject: Any, text: str, candidates: list, focus: dict | None) -> dict[str, Any]:
    """模型路径的理解。模型的输出逐项校验：类型、对象、术语都只能取自后端给的表，否则算未识别。"""
    context = {
        "world": world,
        "subject": "工作台" if world == "kanban" else sits.subject_title(SUBJECT_TYPE[world], subject.id),
        "intents": [{"id": k, "meaning": v} for k, v in INTENTS[world].items()],
        "objects": [names[0] for names, _ in candidates],
        "terms": [t.name for t in glossary.TERMS],
        "focus": {"intent": focus["intent"], "scope": sits.ref_names(focus["focus_scope"])} if focus else None,
    }
    raw = aico_llm.understand(model, text, context)
    kind = raw.get("kind")
    if kind in ("reset", "out_of_scope"):
        return {"kind": kind}
    intent = raw.get("intent")
    if kind != "ask" or intent not in INTENTS[world]:
        return {"kind": "unclear"}
    objects = raw.get("objects") if isinstance(raw.get("objects"), list) else []
    named: list[dict[str, Any]] = []
    for name in objects:
        named += [r for r in _named(str(name), candidates, exact=True) if r not in named]
    params: dict[str, Any] = {
        "direction": raw.get("direction") if raw.get("direction") in ("up", "down", "both") else None,
        "category": raw.get("category") if raw.get("category") in CATEGORIES else None,
        "high": raw.get("high") is True,
        "value": raw.get("value") is True,
    }
    if intent == "term":
        term = next((t for t in glossary.TERMS if t.name == raw.get("term")), None)
        if term is None:
            return {"kind": "unclear"}
        params["term"] = term.id
    return {"kind": "ask", "intent": intent, "params": params, "named": named}


def _build_focus(sits: Situations, world: str, subject: Any, intent: str, params: dict, named: list, focus: dict | None) -> dict[str, Any] | None:
    """由问题类型、参数和点名的对象得到新的焦点（类型、参数、指代范围、轮后焦点范围）。条件不全返回 None。"""
    # 指代范围：点名的对象 > 当前焦点的焦点范围 > 主体本身
    if named:
        scope = named
    elif focus and world not in ("device", "agent"):
        scope = focus["focus_scope"]
    else:
        scope = sits.subject_refs(world, subject)
    focus_scope = scope
    keep: dict[str, Any] = {}
    if intent == "term":
        keep = {"term": params["term"]}
    elif intent == "object":
        direction = params.get("direction") if world in ("risk", "value") else None
        if not named and not direction:
            return None
        if world in ("risk", "value"):
            keep = {"direction": direction}
    elif intent == "connect":
        keep = {"direction": params.get("direction")}
    elif intent == "category":
        if params.get("category") not in CATEGORIES:
            return None
        keep = {"category": params["category"]}
    elif intent == "rank":
        top = sits.rank_sites(subject)
        keep, focus_scope = {"site_id": top.id}, [{"type": "site", "id": top.id}]
    return {"intent": intent, "params": keep, "scope": scope, "focus_scope": focus_scope}


# ----------------------------------------------------------------------
# Kanban
# ----------------------------------------------------------------------
def _first_task(sits: Situations):
    todo = [t for t in sits.scope.tasks() if t.status != "done"]
    return kanban_service.sort_tasks(todo)[0] if todo else None


def _kanban_turn(sits: Situations, u: dict[str, Any], focus: dict | None) -> tuple[str, dict | None, str]:
    """Kanban 的一轮：筛选在当前已高亮的卡片里继续收窄；「先做什么」高亮排在最前的任务；术语只回答。"""
    intent, params = u["intent"], u["params"]
    if intent == "term":
        return "answer", None, glossary.get(params["term"]).text
    if intent == "order":
        first = _first_task(sits)
        if first is None:
            return "answer", None, "现在没有未完成的任务。"
        item = sits.task_item(first)
        new_focus = {"intent": "order", "params": {}, "scope": [], "focus_scope": []}
        return "focus", new_focus, f"建议先处理「{item['label']}」（{item['detail']}）。看板按安全优先、等级从高到低、同一等级里风险分从高到低排列。"
    terms: list[dict[str, Any]] = []
    if params.get("category"):
        terms.append({"type": "category", "value": params["category"]})
    if params.get("high"):
        terms.append({"type": "high", "value": True})
    if params.get("value"):
        terms.append({"type": "value", "value": True})
    terms += [{"type": "site", "value": r["id"]} for r in u["named"]]
    if not terms:
        return "unrecognized", None, "没有识别到筛选条件。可以按类别、高风险、价值机会或站点名筛选。"
    previous = focus["params"].get("filters", []) if focus else []
    merged = previous + [t for t in terms if t not in previous]
    emphasis = kanban_service.filter_emphasis(sits.scope, merged)
    if not emphasis["item_ids"]:
        if previous:
            return "focus", dict(focus), "在当前高亮的卡片里没有匹配的任务，保持原来的高亮。"
        return "unrecognized", None, "没有匹配这些条件的任务卡片。"
    new_focus = {"intent": "filter", "params": {"filters": merged}, "scope": [], "focus_scope": []}
    return "focus", new_focus, f"已高亮 {len(emphasis['item_ids'])} 张任务卡片。"


# ----------------------------------------------------------------------
# 措辞：模型把材料组织成文字，后端检查
# ----------------------------------------------------------------------
def _materials(sit: dict[str, Any], view: dict[str, Any]) -> str:
    """交给模型的材料：主体、事实，以及后端按问题取出的回答要点、说明要点、解释和相关信息。"""
    subject, advice = sit["subject"], view["advice"]
    lines = [f"主体：{subject['title']}", f"原来的说明：{subject['summary']}", "事实："]
    lines += [f"- {f['label']}：{f['value']}" for f in subject["facts"][:16]]
    lines.append(f"回答要点：{view['reply']}")
    if view.get("summary"):
        lines.append(f"说明要点：{view['summary']}")
    lines += [f"解释：{advice['summary']}", f"依据：{advice['explanation']}"]
    if advice["steps"]:
        lines.append("要点：")
        lines += [f"- {s['text']}" for s in advice["steps"][:12]]
    for group in view["related"]:
        if group["items"]:
            lines.append(f"相关信息 · {group['group']}：")
            lines += [f"- {i['label']}（{i['detail']}）" for i in group["items"][:10]]
    return "\n".join(lines)


def _numbers(text: str) -> set[float]:
    # 「Wi-Fi 6」里的数字是名字的一部分，不算事实里的数字
    cleaned = re.sub(r"wi-?fi\s*\d", "", text, flags=re.IGNORECASE)
    return {float(n) for n in re.findall(r"\d+(?:\.\d+)?", cleaned)}


def _known_names(sits: Situations) -> list[str]:
    names = [d.name for d in sits.scope.devices()] + [s.name for s in sits.scope.sites()]
    return names + [a.name for a in registry.all_agents()]


def grounded(text: str, materials: str, question: str, names: list[str]) -> bool:
    """模型的文字里的数字和对象名，是不是都能在材料（或用户的问题）里找到。"""
    source = materials + "\n" + question
    if not _numbers(text) <= _numbers(source):
        return False
    return all(name in source for name in names if name in text)


def _compose(model: aico_llm.Model, sits: Situations, sit: dict[str, Any], view: dict[str, Any], text: str) -> dict[str, str] | None:
    """让模型把材料组织成回答、说明和解释。调用出错或没通过检查返回 None，这一轮改用模板文字。"""
    materials = _materials(sit, view)
    try:
        raw = aico_llm.compose(model, text, materials)
    except aico_llm.LlmError:
        return None
    out: dict[str, str] = {}
    names = _known_names(sits)
    for key in ("reply", "summary", "advice"):
        value = raw.get(key)
        value = value.strip() if isinstance(value, str) else ""
        if len(value) > 400 or (value and not grounded(value, materials, text, names)):
            return None
        out[key] = value
    if not out["reply"]:
        return None
    if not view.get("summary"):
        out["summary"] = ""  # 这类问题不改写说明
    return out


# ----------------------------------------------------------------------
# 一轮对话
# ----------------------------------------------------------------------
def _write(session: Session, conv: Conversation, subject_type: str, subject_id: Any, text: str, reply: str, kind: str, focus: dict | None, composed: dict | None = None) -> Turn:
    if turn_count(session, conv) == 0:
        conv.title = text[:20]
    return Gateway(session).write_turn(
        aico.ID,
        conversation_id=conv.id,
        subject_type=subject_type,
        subject_id=None if subject_id is None else str(subject_id),
        text=text,
        reply=reply,
        kind=kind,
        focus=focus,
        composed=composed,
    )


def say(session: Session, user: User, world: str, subject_id: Any, text: str, turn_id: int | None = None) -> dict[str, Any]:
    """用户在一个世界里对 AICO 说一句话。写进该世界的当前对话（没有则新建）。

    带 `turn_id` 时是在按轮查看的页面上追问：承接的是那一轮，不是当前焦点。
    """
    _check_world(world)
    text = (text or "").strip()
    if not text:
        raise ApiError(422, "请输入一句话")
    sits = Situations(session, user)
    if world == "kanban":
        subject, subject_type, sid = None, "kanban", None
    else:
        subject = sits.load(world, subject_id)
        subject_type, sid = SUBJECT_TYPE[world], subject.id

    # 轮号无效时在写任何东西之前就返回 404
    focus_turn = _focus_turn(session, user, world, subject_type, sid, turn_id)
    conv = current(session, user, world) or create(session, user, world)
    focus = focus_turn.focus if focus_turn else None
    candidates = _candidates(sits, world, subject)

    # ① 理解：有模型用模型，没有或出错用规则
    model = aico_llm.get()
    understood = None
    if model is not None:
        try:
            understood = _by_model(model, sits, world, subject, text, candidates, focus)
        except aico_llm.LlmError:
            understood = None
    via = {"understand": "rule" if understood is None else "llm", "compose": "template"}
    u = understood or _by_rules(world, text, candidates)

    # ② 取材：按问题类型和指代范围，由后端从当前事实拼出回答、说明、焦点和解释
    new_focus, view = None, None
    if u["kind"] == "reset":
        kind, reply = "reset", RESET_REPLY
    elif u["kind"] == "out_of_scope":
        kind, reply = "out_of_scope", OUT_OF_SCOPE_REPLY
    elif u["kind"] == "unclear":
        pairs = KANBAN_SUGGESTIONS if world == "kanban" else sits.suggestions(world, subject)
        asked = set() if world == "kanban" else _asked(session, user, world, subject_type, sid)
        kind, reply = "unrecognized", "没听明白这句话想问什么。" + _try(_suggest(pairs, asked))
    elif world == "kanban":
        kind, new_focus, reply = _kanban_turn(sits, u, focus)
    else:
        new_focus = _build_focus(sits, world, subject, u["intent"], u["params"], u["named"], focus)
        if new_focus is None:
            kind, reply = "unrecognized", "没听明白这句话想看哪个对象。" + _try(_suggest(sits.suggestions(world, subject), set()))
        else:
            kind = "focus"
            view = sits.focus_view(world, subject, new_focus)
            reply = view["reply"]

    # ③ 措辞：有模型时由模型组织文字；检查不过或出错就用模板文字
    composed: dict[str, Any] = dict(via)
    if view is not None:
        composed["fingerprint"] = fingerprint(view)
        if model is not None:
            written = _compose(model, sits, sits.default(world, subject), view, text)
            if written:
                composed.update(written, compose="llm")
                reply = written["reply"]

    turn = _write(session, conv, subject_type, sid, text, reply, kind, new_focus if kind == "focus" else None, composed)
    out = {"conversation": conversation_json(session, conv), "turn": turn_json(sits, conv, turn)}
    # 这一轮没有改变焦点（越界、没听懂）时，返回的仍是调用前在看的事态
    keep = turn_id if kind in ("out_of_scope", "unrecognized") else None
    if world == "kanban":
        out["emphasis"] = kanban_for(session, user, keep)["emphasis"]
    else:
        out["situation"] = situation_for(session, user, world, sid, turn_id=keep)
    return out


def reset(session: Session, user: User, world: str, subject_id: Any) -> dict[str, Any]:
    """点「恢复默认」。主体在当前对话里有焦点时记一轮 reset；本来没有焦点则不记轮。"""
    _check_world(world)
    sits = Situations(session, user)
    if world == "kanban":
        subject_type, sid = "kanban", None
    else:
        subject = sits.load(world, subject_id)
        subject_type, sid = SUBJECT_TYPE[world], subject.id
    if current_focus(session, user, world, subject_type, sid) is not None:
        conv = current(session, user, world)
        _write(session, conv, subject_type, sid, "恢复默认", RESET_REPLY, "reset", None)
    if world == "kanban":
        return {"emphasis": None}
    return {"situation": situation_for(session, user, world, sid)}
