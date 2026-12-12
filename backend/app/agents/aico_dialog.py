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

from ..definitions import find_mentioned, get as definition_get, glossary
from ..services import kanban as kanban_service
from ..services.access import ApiError
from ..services.situation import SUBJECT_TYPE, Situations
from ..world.models import Conversation, Turn, User
from ..world.query import LEVEL_LABEL
from ..world.tools import Gateway
from . import aico, aico_llm, aico_lookup, aico_search, aico_skills, analysis, registry

ALL_WORLDS = ("kanban", "risk", "value", "lead", "tenant", "site", "device", "agent")
WORLD_NAME = {
    "kanban": "工作台",
    "risk": "风险",
    "value": "价值",
    "lead": "线索",
    "tenant": "租户",
    "site": "站点",
    "device": "设备",
    "agent": "Agent",
}
RESET_WORDS = ("恢复默认", "清除焦点")
OUT_OF_SCOPE_WORDS = ("换成", "换一个", "新建", "删除", "关闭任务", "替我执行")
CATEGORY_WORDS = {"安全": "security", "可用性": "availability", "版本": "version"}
CATEGORIES = tuple(CATEGORY_WORDS.values())

RESET_REPLY = "已恢复默认，清除了这个主体上的焦点。"
OUT_OF_SCOPE_REPLY = "我不会新建、删除或关闭任务，也不会替你执行操作。要打开已经存在的设备或租户，直接说出它的名字。"
SELF_REPLY = "我是 AICO。我把已经成立的事态归并成任务并推送给你，也可以在当前页面上回答问题。我不能新建、删除或关闭任务，也不能替你执行操作。"
_TASK_WHO = ("谁发现", "谁评估", "谁执行", "谁负责", "谁来", "谁处理", "谁审核")
_SELF_YOU = ("你是谁", "你是什么", "你叫什么", "你能做", "你是干", "你是啥", "你是哪")
_SELF_AICO = ("是什么", "什么意思", "是谁", "指什么", "什么是", "能做什么")
TITLE_PROMPT = (
    "用不超过 20 个字给这轮对话起一个标题。只使用给出的默认标题和回答里已经出现的名字和数字。"
    "输出 JSON：{\"title\":\"...\"}。"
)

# 标题里「这一问」用客户已经看见的说法，不把内部类型名露出去。
_INTENT_TITLE = {
    "what": "这是什么",
    "explain": "依据",
    "level": "定级",
    "calc": "怎么算",
    "how": "处置",
    "after": "审核之后",
    "impact": "影响",
    "order": "顺序",
    "who": "谁来做",
    "term": "术语",
    "rank": "哪个站点",
    "category": "类别",
    "value": "机会",
    "found": "发现",
    "review": "待审核",
    "collab": "协作",
    "connect": "连接",
    "risk": "风险",
    "filter": "筛选",
    "object": "对象",
}
_CATEGORY_TITLE = {"security": "安全", "availability": "可用性", "version": "版本"}
_DIRECTION_TITLE = {"up": "上联", "down": "下联", "both": "连接"}

# 各世界里的问题类型（SPEC 第 9.3 节）。类型是封闭的：模型只能从这里选，归不进去就澄清（第 9.9 节）。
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


# ----------------------------------------------------------------------
# 对话
# ----------------------------------------------------------------------
def _check_world(world: str) -> None:
    if world not in ALL_WORLDS:
        raise ApiError(404, "没有这个世界")


def conversations(session: Session, user: User, world: str) -> list[Conversation]:
    """当前用户在该世界的对话。按最后一轮的时间从新到旧；还没有轮的按创建时间。"""
    _check_world(world)
    convs = list(
        session.scalars(
            select(Conversation).where(Conversation.user_id == user.id, Conversation.world == world)
        )
    )
    if not convs:
        return []
    latest = {
        cid: (at, tid)
        for cid, at, tid in session.execute(
            select(Turn.conversation_id, func.max(Turn.created_at), func.max(Turn.id))
            .where(Turn.conversation_id.in_([c.id for c in convs]))
            .group_by(Turn.conversation_id)
        ).all()
    }

    def activity(conv: Conversation):
        at, tid = latest.get(conv.id, (None, None))
        return (at or conv.created_at, tid or 0, conv.id)

    return sorted(convs, key=activity, reverse=True)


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


def conversation_json(session: Session, conv: Conversation, sits: Situations | None = None) -> dict[str, Any]:
    if sits is None:
        owner = session.get(User, conv.user_id)
        sits = Situations(session, owner)
    title, title_from = display_title(session, sits, conv)
    last = session.scalars(select(Turn).where(Turn.conversation_id == conv.id).order_by(Turn.id.desc())).first()
    return {
        "id": conv.id,
        "world": conv.world,
        "title": title,
        "title_from": title_from,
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
    composed = turn.composed or {}
    concept = composed.get("concept") or ""
    sources = composed.get("sources") or [] if concept else []
    return {
        "id": turn.id,
        "conversation_id": conv.id,
        "world": conv.world,
        "subject_type": turn.subject_type,
        "subject_id": turn.subject_id,
        "subject_title": sits.subject_title(turn.subject_type, turn.subject_id),
        "text": turn.text,
        "reply": turn.reply,
        "principle": composed.get("principle") or "",
        "gloss": composed.get("gloss") or "",
        "rewritten": composed.get("rewritten") or [],
        "concept": concept,
        "sources": sources,
        "kind": turn.kind,
        "skill": composed.get("skill"),
        "report_id": composed.get("report_id"),
        "candidates": composed.get("candidates") or [],
        "steps": composed.get("steps") or [],
        "via": _via(turn),
        "created_at": turn.created_at.isoformat(),
    }


def journal(session: Session, user: User, q: str = "", world: str | None = None) -> list[dict[str, Any]]:
    """当前用户跨世界的问答，新的在前。空对话不出现，也不改当前对话。"""
    if world is not None and world not in ALL_WORLDS:
        raise ApiError(422, "没有这个世界")
    sits = Situations(session, user)
    stmt = (
        select(Turn, Conversation)
        .join(Conversation, Turn.conversation_id == Conversation.id)
        .where(Conversation.user_id == user.id)
        .order_by(Turn.id.desc())
    )
    if world is not None:
        stmt = stmt.where(Conversation.world == world)
    needle = q.strip().casefold()
    out = []
    shown: dict[int, str] = {}
    for turn, conv in session.execute(stmt).all():
        item = turn_json(sits, conv, turn)
        if conv.id not in shown:
            shown[conv.id] = display_title(session, sits, conv)[0]
        item["conversation_title"] = shown[conv.id]
        hay = " ".join((item["text"], item["reply"], item["subject_title"], WORLD_NAME[conv.world])).casefold()
        if needle and needle not in hay:
            continue
        out.append(item)
    return out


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
    return [text for text, _ in _fresh_pairs(pairs, asked)]


def _fresh_pairs(pairs: list[tuple[str, str]], asked: set[str]) -> list[tuple[str, str]]:
    fresh = [pair for pair in pairs if pair[1] not in asked]
    return (fresh or list(pairs))[:4]


CLARIFY_PROMPT = "请选一句，或选其他后自己写。"
DECLINE_HEAD = "这个问题不在我的业务领域里。我只回答当前网络中的租户、站点、设备，以及已经成立的风险和价值。"
_DEIXIS = ("这个", "这事", "事儿", "咋", "这儿", "这里")
_RANK_PROMPT = "你只从候选里选最接近用户那句话的一条。只输出 {\"text\":\"候选原文\"}。对不上就输出 {\"text\":\"\"}。不要改写。"


def _latest_subject_turn(session: Session, user: User, world: str, subject_type: str, subject_id: Any) -> Turn | None:
    """当前对话里针对这个主体的最近一轮。"""
    conv = current(session, user, world)
    if conv is None:
        return None
    q = select(Turn).where(Turn.conversation_id == conv.id, Turn.subject_type == subject_type)
    q = q.where(Turn.subject_id.is_(None) if subject_id is None else Turn.subject_id == str(subject_id))
    return session.scalars(q.order_by(Turn.id.desc())).first()


def _clarify_texts(session: Session, user: User, world: str, subject_type: str, subject_id: Any) -> list[str] | None:
    """最近一轮是澄清时，建议问题用那一轮存下的候选。"""
    turn = _latest_subject_turn(session, user, world, subject_type, subject_id)
    if turn is None or turn.kind != "clarify":
        return None
    texts = [item["text"] for item in (turn.composed or {}).get("candidates") or [] if item.get("text")]
    return texts or None


def fingerprint(view: dict[str, Any]) -> str:
    """一轮回答所依据的材料的指纹。事实变化后指纹不同，存下来的模型文字就不再显示。"""
    advice = view["advice"]
    parts = [view["reply"], view.get("summary"), advice["summary"], advice["explanation"], [s["text"] for s in advice["steps"]]]
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def situation_for(
    session: Session,
    user: User,
    world: str,
    sid: Any,
    default: bool = False,
    turn_id: int | None = None,
    report_type: str | None = None,
    report_subject: int | None = None,
) -> dict[str, Any]:
    """当前用户在该主体上的当前事态；焦点取自该世界的当前对话，按当前的世界事实重算。不调用模型。

    带 `turn_id` 时返回那一轮回答下的事态（按轮查看），算法相同，不改变当前焦点。
    """
    _check_world(world)
    sits = Situations(session, user)
    sits.report_filter = (report_type, report_subject)
    subject = sits.load(world, sid)
    sit = sits.default(world, subject)
    if default:
        return sit
    subject_type, subject_id = SUBJECT_TYPE[world], sit["subject"]["id"]
    sit["suggestions"] = _suggest(sits.suggestions(world, subject), _asked(session, user, world, subject_type, subject_id))
    if turn_id is None:
        texts = _clarify_texts(session, user, world, subject_type, subject_id)
        if texts:
            sit["suggestions"] = texts
    latest = current_focus(session, user, world, subject_type, subject_id)
    turn = latest if turn_id is None else viewed_turn(session, user, world, subject_type, subject_id, turn_id)
    if turn is None:
        return sit
    view = sits.focus_view(world, subject, turn.focus)
    composed = turn.composed or {}
    fresh = composed.get("fingerprint") == fingerprint(view)
    # 模型写的世界句只在材料没变时显示。概念句留下，不随事实重算（第 9.7 节）。
    written = composed if fresh and composed.get("compose") == "llm" else {}
    advice = dict(view["advice"])
    if written.get("advice"):
        advice["summary"] = written["advice"]
    summary = written.get("summary") if fresh and written.get("summary") else view["summary"]
    concept = composed.get("concept") or ""
    # 默认的说明和建议留着：界面上可以切回原文、展开完整的处置说明
    sit["default"] = {"summary": sit["subject"]["summary"], "advice": sit["advice"]}
    if summary:
        sit["subject"] = dict(sit["subject"], summary=summary)
    sit["emphasis"] = view["emphasis"]
    sit["related"] = view["related"]
    # 分析 Agent 的报告列表不随焦点换掉，和默认事态是同一组（第 9.11 节）
    if world == "agent" and sit["subject"]["id"] == "analysis":
        sit["related"] = [group for group in sit["related"] if group["group"] != "报告"] + [sits.report_group()]
    sit["advice"] = advice
    sit["focus"] = {
        "conversation_id": turn.conversation_id,
        "turn_id": turn.id,
        "text": turn.text,
        "reply": turn.reply,
        "answer": (turn.reply if composed.get("rewritten") else (written.get("reply") or view["reply"])) if fresh else view["reply"],
        "principle": composed.get("principle") or "",
        "concept": concept,
        "sources": composed.get("sources") or [] if concept else [],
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
    data["suggestions"] = _kanban_suggestions(session, user, sits, turn)
    if turn_id is None:
        texts = _clarify_texts(session, user, "kanban", "kanban", None)
        if texts:
            data["suggestions"] = texts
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


# 原因、后果、比较、处置才请模型补原理和标题。其余问法世界句已经答完。
_PROSE_INTENTS = frozenset({"explain", "level", "impact", "how", "after"})
HOW_WORDS = ("怎么处理", "怎么办", "怎么做", "怎么解决", "怎么修", "如何处理", "如何解决", "下一步", "我该", "该做什么", "要做什么", "处置", "处理方法", "怎么决定")
ORDER_WORDS = ("先处理", "先做", "先审", "先批", "先看哪", "优先", "顺序", "哪个先", "最急", "最要紧")


def _model_binding(world: str) -> dict[str, Any]:
    """评估模型技能直接取材，不进分类用的工具循环。"""
    if world == "lead":
        intent, kind = "explain", "ask"
    elif world in ("risk", "value"):
        intent, kind = "calc", "ask"
    else:
        intent, kind = "model_note", "answer"
    return {"kind": kind, "intent": intent, "params": {}, "named": []}


def _match(world: str, text: str, named: bool) -> tuple[str, dict[str, Any]] | None:
    """规则匹配：按世界把一句话归到一个问题类型。归不进去返回 None。"""
    term = _term(text)
    if term:
        return "term", {"term": term}
    # 评估模型先于「这是什么」，也先于看板上对「价值」的筛选（第 9.8 节）。
    if aico_skills.model_phrase(text):
        if world == "lead":
            return "explain", {}
        if world in ("risk", "value"):
            return "calc", {}
        return "model_note", {}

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


def _asks_self(text: str) -> bool:
    """在问正在对话的 AICO，不是在问这条任务由谁来做。"""
    if _has(text, *_TASK_WHO):
        return False
    if _has(text, *_SELF_YOU):
        return True
    return bool(re.search(r"AICO", text, re.I) and _has(text, *_SELF_AICO))


def _by_rules(world: str, text: str, candidates: list) -> dict[str, Any]:
    """确定性路径的理解：先判断重置、越界和是不是在问 AICO 自己，再按世界匹配问题类型。"""
    if _has(text, *RESET_WORDS):
        return {"kind": "reset"}
    if _has(text, *OUT_OF_SCOPE_WORDS):
        return {"kind": "out_of_scope"}
    if _asks_self(text):
        return {"kind": "self"}
    named = _named(text, candidates)
    hit = _match(world, text, bool(named))
    if hit is None:
        return {"kind": "unclear"}
    return {"kind": "ask", "intent": hit[0], "params": hit[1], "named": named}


def _by_model(model: aico_llm.Model, sits: Situations, world: str, subject: Any, text: str, candidates: list, focus: dict | None, page: str | None = None) -> dict[str, Any]:
    """模型路径的理解。模型的输出逐项校验：类型、对象、术语都只能取自后端给的表，否则算未识别。

    page 是当前页已经拼好的标题、说明和事实。有它时模型只返回封闭类型，不再为 look 进循环。
    """
    context = {
        "world": world,
        "subject": "工作台" if world == "kanban" else sits.subject_title(SUBJECT_TYPE[world], subject.id),
        "intents": [{"id": k, "meaning": v} for k, v in INTENTS[world].items()],
        "objects": [names[0] for names, _ in candidates],
        "terms": [t.name for t in glossary.TERMS],
        "focus": {"intent": focus["intent"], "scope": sits.ref_names(focus["focus_scope"])} if focus else None,
    }
    if page:
        context["page"] = page
    else:
        context["skills"] = aico_skills.catalog()
    raw = aico_llm.understand(model, text, context)
    chosen = raw.get("skill")
    if isinstance(chosen, str) and chosen:
        skill = aico_skills.SKILLS.get(chosen)
        if skill is None or skill.kind != "dialogue":
            return {"kind": "unclear"}
        return {"kind": "skill", "skill": chosen}
    return _accept(raw, sits, world, candidates)


def _accept(raw: dict[str, Any], sits: Situations, world: str, candidates: list) -> dict[str, Any]:
    """校验模型给出的问题类型。类型、对象、术语都只能取自后端给的表。"""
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


def _sha(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def _order_built(sits: Situations) -> tuple[dict, str, str] | None:
    """先做什么：焦点、模板回答、默认标题。没有未完成任务时返回 None。"""
    first = _first_task(sits)
    if first is None:
        return None
    item = sits.task_item(first)
    reply = f"建议先处理「{item['label']}」（{item['detail']}）。看板按安全优先、等级从高到低、同一等级里风险分从高到低排列。"
    return {"intent": "order", "params": {}, "scope": [], "focus_scope": []}, reply, f"先处理 · {item['label']}"


def _filter_phrase(sits: Situations, filters: list[dict[str, Any]]) -> str:
    words = []
    for item in filters:
        kind = item.get("type")
        if kind == "high":
            words.append("高风险")
        elif kind == "category":
            words.append(_CATEGORY_TITLE.get(item.get("value"), "类别"))
        elif kind == "value":
            words.append("机会")
        elif kind == "site":
            site = sits.scope.world.site(item.get("value"))
            if site is not None:
                words.append(site.name)
    return " · ".join(words) if words else "筛选"


def _short_name(world: str, subject: Any) -> str:
    if world in ("risk", "value"):
        return subject.title
    if world == "lead":
        return definition_get(subject.definition_id).name
    return subject.name


def _tail(sits: Situations, focus: dict[str, Any]) -> str:
    intent = focus.get("intent") or ""
    params = focus.get("params") or {}
    if intent in ("object", "connect"):
        direction = _DIRECTION_TITLE.get(params.get("direction") or "")
        names = []
        for ref in focus.get("scope") or []:
            obj = sits.scope.world.device(ref["id"]) if ref.get("type") == "device" else sits.scope.world.site(ref["id"]) if ref.get("type") == "site" else None
            if obj is not None:
                names.append(obj.name)
        if len(names) == 1:
            return names[0]
        if direction:
            return direction
        if names:
            return "、".join(names[:3])
        return "对象"
    if intent == "category" and params.get("category"):
        return _CATEGORY_TITLE.get(params["category"], "类别")
    if intent == "term" and params.get("term"):
        term = glossary.get(params["term"])
        return term.name if term is not None else "术语"
    return _INTENT_TITLE.get(intent, "焦点")


def _caption(sits: Situations, world: str, subject: Any, focus: dict | None) -> tuple[str, str] | None:
    """按当前焦点和当前事实得到（默认标题，材料指纹）。读不出就返回 None。"""
    if not focus or not focus.get("intent"):
        return None
    if world == "kanban":
        intent = focus["intent"]
        if intent == "order":
            built = _order_built(sits)
            if built is None:
                reply = "现在没有未完成的任务。"
                return "先处理", _sha(reply)
            _focus, reply, title = built
            return title, _sha(reply)
        if intent == "filter":
            filters = (focus.get("params") or {}).get("filters") or []
            emphasis = kanban_service.filter_emphasis(sits.scope, filters)
            phrase = _filter_phrase(sits, filters)
            reply = f"已高亮 {len(emphasis['item_ids'])} 张任务卡片。"
            return f"已高亮 {len(emphasis['item_ids'])} 张 · {phrase}", _sha(reply)
        return None
    if subject is None:
        return None
    view = sits.focus_view(world, subject, focus)
    title = f"{WORLD_NAME[world]} · {_short_name(world, subject)} · {_tail(sits, focus)}"
    # 任务状态变了（例如审核通过）也算材料变了，即使等级那句话暂时没改。
    stamp = fingerprint(view)
    if world in ("risk", "value", "lead"):
        stamp += str(getattr(subject, "status", ""))
    return title, _sha(stamp)


def _live_focus_turn(session: Session, conv: Conversation) -> Turn | None:
    """这条对话里还在的最近一轮焦点。同一主体之后若恢复默认，那一轮就不再算。"""
    cleared: set[tuple] = set()
    rows = session.scalars(select(Turn).where(Turn.conversation_id == conv.id).order_by(Turn.id.desc()))
    for turn in rows:
        key = (turn.subject_type, turn.subject_id)
        if turn.kind == "reset":
            cleared.add(key)
            continue
        if turn.kind == "focus" and turn.focus and key not in cleared:
            return turn
    return None


def display_title(session: Session, sits: Situations, conv: Conversation) -> tuple[str, str]:
    """接口上的标题，以及它从哪来：opening、default、model。"""
    turn = _live_focus_turn(session, conv)
    if turn is None:
        return conv.title, "opening"
    try:
        subject = None if conv.world == "kanban" else sits.load(conv.world, turn.subject_id)
        caption = _caption(sits, conv.world, subject, turn.focus)
    except ApiError:
        caption = None
    if caption is None:
        return conv.title, "opening"
    default, fp = caption
    composed = turn.composed or {}
    model_title = composed.get("title_model") or ""
    if isinstance(model_title, str) and model_title and composed.get("title_basis") == default and composed.get("title_fp") == fp:
        return model_title, "model"
    return default, "default"


def _model_title(model: aico_llm.Model, sits: Situations, default_title: str, reply: str) -> str:
    """让模型总结一句标题。超过 20 字、调用失败或对不上材料就丢掉。"""
    try:
        raw = model.complete(TITLE_PROMPT, json.dumps({"title": default_title, "reply": reply}, ensure_ascii=False))
    except aico_llm.LlmError:
        return ""
    value = raw.get("title") if isinstance(raw, dict) else ""
    value = value.strip() if isinstance(value, str) else ""
    if not value or len(value) > 20 or not grounded(value, f"{default_title}\n{reply}", "", _known_names(sits)):
        return ""
    return value


def _remember_title(composed: dict[str, Any], model, sits: Situations, default_title: str, reply: str, fp: str) -> None:
    if model is None or not default_title:
        return
    value = _model_title(model, sits, default_title, reply)
    if not value:
        return
    composed["title_model"] = value
    composed["title_basis"] = default_title
    composed["title_fp"] = fp


def _kanban_suggestions(session: Session, user: User, sits: Situations, turn: Turn | None) -> list[str]:
    """先做什么高亮了一张卡片时，建议换成这张卡片自己的问法。"""
    if turn is not None and turn.focus and turn.focus.get("intent") == "order":
        first = _first_task(sits)
        if first is not None:
            asked = _asked(session, user, first.flow, "task", first.id)
            return _suggest(sits.suggestions(first.flow, first), asked)
    return _suggest(KANBAN_SUGGESTIONS, set())


def _kanban_follow_target(session: Session, user: User, sits: Situations, text: str):
    """看板上接着问被高亮的那张卡片。看板自己的筛选和「先做什么」留在看板上。"""
    if _has(text, *RESET_WORDS) or _has(text, *OUT_OF_SCOPE_WORDS):
        return None
    turn = current_focus(session, user, "kanban", "kanban", None)
    if turn is None or not turn.focus or turn.focus.get("intent") != "order":
        return None
    task = _first_task(sits)
    if task is None:
        return None
    pairs = sits.suggestions(task.flow, task)
    if text.strip() in {q for q, _ in pairs}:
        return task
    named = bool(_named(text, _candidates(sits, "kanban", None)))
    if _match("kanban", text, named) is not None:
        return None
    hit = _match(task.flow, text, False)
    if hit is not None and hit[0] in {intent for _, intent in pairs}:
        return task
    return None


def _kanban_turn(sits: Situations, u: dict[str, Any], focus: dict | None) -> tuple[str, dict | None, str]:
    """Kanban 的一轮：筛选在当前已高亮的卡片里继续收窄；「先做什么」高亮排在最前的任务；术语只回答。"""
    intent, params = u["intent"], u["params"]
    if intent == "term":
        return "answer", None, glossary.get(params["term"]).text
    if intent == "order":
        built = _order_built(sits)
        if built is None:
            return "answer", None, "现在没有未完成的任务。"
        new_focus, reply, _title = built
        return "focus", new_focus, reply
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


def _definition_reply(sits: Situations, definition) -> str:
    """用定义里已有的话，加上当前能数出来的台数和未完成任务。"""
    devices = sits.scope.devices()
    observed = None
    if definition.observation == "default_credential":
        observed = sum(1 for device in devices if device.default_credential)
    elif definition.observation == "mgmt_public_access":
        observed = sum(1 for device in devices if device.mgmt_public_access)
    elif definition.observation == "firmware_below_baseline":
        observed = sum(1 for device in devices if sits.scope.world.below_baseline(device))
    open_tasks = sum(1 for task in sits.scope.tasks() if task.definition_id == definition.id and task.status != "done")
    consequence = definition.consequence or ""
    counts = f"当前有 {open_tasks} 条未完成任务。"
    if observed is not None:
        counts = f"当前有 {observed} 台设备仍是这种情况，{open_tasks} 条未完成任务。"
    return f"{definition.name}。{definition.basis}{consequence}{definition.treatment}{counts}"


def _principle_text(model: aico_llm.Model, sits: Situations, text: str, reply: str) -> str:
    """一般原理只对照世界句和问题。出错、为空或检查不过就丢掉。"""
    try:
        raw = model.complete(
            aico_llm.PRINCIPLE_PROMPT,
            json.dumps({"question": text, "reply": reply, "materials": reply}, ensure_ascii=False),
        )
    except aico_llm.LlmError:
        return ""
    value = raw.get("principle") if isinstance(raw, dict) else ""
    value = value.strip() if isinstance(value, str) else ""
    if not value or len(value) > 400 or not grounded(value, reply, text, _known_names(sits)):
        return ""
    return value


def _principle(model: aico_llm.Model, sits: Situations, world: str, subject: Any, view: dict[str, Any], text: str, reply: str) -> str:
    """默认技能补一段一般原理。出错、为空或检查不过就丢掉，世界句保留。"""
    materials = _materials(sits.default(world, subject), view)
    try:
        raw = model.complete(
            aico_llm.PRINCIPLE_PROMPT,
            json.dumps({"question": text, "reply": reply, "materials": materials}, ensure_ascii=False),
        )
    except aico_llm.LlmError:
        return ""
    value = raw.get("principle") if isinstance(raw, dict) else ""
    value = value.strip() if isinstance(value, str) else ""
    if not value or len(value) > 400 or not grounded(value, materials, text, _known_names(sits)):
        return ""
    return value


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


def _model_glossary(text: str) -> str:
    """看板上问模型时，只回答术语里的算法，不筛选卡片。"""
    term_id = "risk_score" if "风险" in text and "价值" not in text else "value_score"
    return glossary.get(term_id).text


def _tool_text(sits: Situations, world: str | None, subject: Any, tool: str, raw: dict[str, Any]) -> str:
    """执行技能允许的只读工具，返回给模型的一句观察。"""
    if tool in ("find", "describe"):
        name = str(raw.get("name") or "")
        found = aico_lookup.resolve(sits, name) if name else None
        return (found or {}).get("reply") or "没有这个名字。"
    if tool == "look":
        if world in (None, "kanban") or subject is None:
            return "当前是看板。"
        sit = sits.default(world, subject)
        facts = "；".join(f"{item['label']}：{item['value']}" for item in sit["subject"]["facts"][:8])
        return f"{sit['subject']['title']}。{sit['subject']['summary']}。{facts}"
    if tool == "glossary":
        term = glossary.find(str(raw.get("name") or "商机得分"))
        return term.text if term else "术语表里没有这个词。"
    if tool == "definition":
        definition_id = getattr(subject, "definition_id", None)
        if not definition_id:
            return "当前主体没有定义。"
        item = definition_get(definition_id)
        return f"{item.name}。{item.description}判定依据：{item.basis}建议：{item.treatment}"
    if tool == "formula":
        scoring = getattr(subject, "scoring", None)
        if subject is None or not scoring:
            return "当前主体没有算式。"
        if world == "lead" or getattr(subject, "flow", None) == "value":
            return sits.value_formula(scoring)
        members = sits.w.members(subject)
        return sits.formula(members[0]) if members else "当前主体没有算式。"
    return "这个技能不能用这个工具。"


def _skill_loop(model: aico_llm.Model, sits: Situations, world: str, subject: Any, text: str, skill_id: str, candidates: list, progress: "_Progress | None" = None) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """在该技能冻住的工具里循环，直到模型给出问题类型或预算用尽。

    第三个值表示预算已经用尽：用尽后不再为澄清候选排序。
    """
    step = aico_skills.step(skill_id)
    allowed = {tool.name for tool in step.tools}
    observations: list[str] = []
    trace: list[dict[str, Any]] = []
    web_calls = 0
    tool_calls = 0
    start = aico_search.now()
    exhausted = False
    if progress is not None:
        progress(f"skill-{skill_id}")
    for _ in range(13):
        # 次数和墙钟在下一次调用之前看。外网次数等模型真的要求再搜时再看，好让它把类型说出来。
        if tool_calls >= 12 or aico_search.now() - start >= 45:
            exhausted = True
            break
        raw = model.complete(
            step.system,
            json.dumps(
                {"world": world, "text": text, "intents": list(INTENTS[world]), "observations": observations},
                ensure_ascii=False,
            ),
        )
        tool = raw.get("tool") if isinstance(raw, dict) else None
        if tool not in allowed:
            return _accept(raw if isinstance(raw, dict) else {}, sits, world, candidates), trace, len(trace) >= 12
        if web_calls >= 8:
            exhausted = True
            break
        tool_calls += 1
        if progress is not None:
            progress(f"tool-{tool}")
        if tool == "web":
            web_calls += 1
        note = _tool_text(sits, world, subject, tool, raw)
        trace.append({"tool": tool, "ok": True, "summary": note[:80]})
        observations.append(note)
    return {"kind": "unclear"}, trace, exhausted or len(trace) >= 12


def _level_pair(task) -> tuple[str, str]:
    if task.flow == "risk":
        return f"为什么是{LEVEL_LABEL[task.level]}风险", "level"
    return f"为什么是 {task.grade} 级", "level"


def _model_pairs(world: str, subject: Any, text: str) -> list[tuple[str, str]]:
    """评估模型对不上时的候选。算式和等级跟当前主体，术语跟句子里的风险或价值。"""
    risk_word = "风险" in text and "价值" not in text
    value_word = "价值" in text and "风险" not in text
    if world in ("risk", "value"):
        level = _level_pair(subject)
        if subject.flow == "risk":
            if value_word:
                return [("什么是商机得分", "term"), ("风险分怎么算", "calc"), level]
            return [("风险分怎么算", "calc"), level, ("什么是风险分", "term")]
        if risk_word:
            return [("什么是风险分", "term"), ("商机得分怎么算", "calc"), level]
        return [("商机得分怎么算", "calc"), level, ("什么是商机得分", "term")]
    if world == "lead":
        if risk_word:
            return [("什么是风险分", "term"), ("怎么算的得分", "explain"), ("这条线索是什么", "what")]
        return [("怎么算的得分", "explain"), ("什么是商机得分", "term"), ("这条线索是什么", "what")]
    if risk_word:
        return [("什么是风险分", "term")]
    if value_word:
        return [("什么是商机得分", "term")]
    return [("什么是风险分", "term"), ("什么是商机得分", "term")]


def _pad_pairs(base: list[tuple[str, str]], extra: list[tuple[str, str]]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for text, intent in [*base, *extra]:
        if text in seen:
            continue
        seen.add(text)
        out.append((text, intent))
        if len(out) == 4:
            break
    return out


def _ref_name(sits: Situations, ref: dict[str, Any]) -> str | None:
    if ref["type"] == "device":
        device = sits.w.device(ref["id"])
        return device.name if device else None
    if ref["type"] == "site":
        site = sits.w.site(ref["id"])
        return site.name if site else None
    return None


def _watch_names(sits: Situations, world: str, subject: Any, focus: dict | None) -> list[str]:
    """可点名的对象。有焦点时先用焦点范围，否则按成员或世界里的现有顺序。"""
    names: list[str] = []
    if focus and focus.get("focus_scope"):
        for ref in focus["focus_scope"]:
            name = _ref_name(sits, ref)
            if name and name not in names:
                names.append(name)
        if names:
            return names
    if world in ("risk", "value") and subject is not None:
        for finding in sits.w.members(subject):
            name = _ref_name(sits, {"type": finding.object_type, "id": finding.object_id})
            if name and name not in names:
                names.append(name)
        return names
    if world == "tenant" and subject is not None:
        return [site.name for site in sits.scope.sites(subject.id)]
    if world == "site" and subject is not None:
        return [device.name for device in sits.scope.devices(subject.id)]
    if world == "kanban":
        return [site.name for site in sits.scope.sites()]
    return []


def _clarify_pairs(sits: Situations, session: Session, user: User, world: str, subject: Any, text: str, focus: dict | None, skill: str | None) -> tuple[list[tuple[str, str]], int]:
    """澄清候选和没列出的对象数。信号命中一条就停（第 9.9 节）。"""
    subject_type = "kanban" if world == "kanban" else SUBJECT_TYPE[world]
    sid = None if subject is None else subject.id
    asked: set[str] = set() if world == "kanban" else _asked(session, user, world, subject_type, sid)
    state = KANBAN_SUGGESTIONS if world == "kanban" else sits.suggestions(world, subject)
    if _has(text, "模型", "算式", "公式", "算法") or skill == "model":
        base = _model_pairs(world, subject, text)
        extra = [] if world in ("risk", "value", "lead") else _fresh_pairs(state, asked)
        return _pad_pairs(base, extra), 0
    if _has(text, "看", "打开", "哪个"):
        names = _watch_names(sits, world, subject, focus)
        if names:
            shown = names[:4]
            return [(f"看 {name}", "object") for name in shown], len(names) - len(shown)
    return _fresh_pairs(state, asked), 0


def _rank_pairs(model: aico_llm.Model, text: str, pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """模型只能把某一条候选原文挪到第一位。"""
    raw = model.complete(_RANK_PROMPT, json.dumps({"text": text, "candidates": [item for item, _ in pairs]}, ensure_ascii=False))
    chosen = raw.get("text") if isinstance(raw, dict) else None
    if not isinstance(chosen, str) or chosen not in {item for item, _ in pairs}:
        return pairs
    return [pair for pair in pairs if pair[0] == chosen] + [pair for pair in pairs if pair[0] != chosen]


def _clarify_reply(pairs: list[tuple[str, str]], rest: int) -> str:
    more = f"还有 {rest} 个。" if rest else ""
    return f"{CLARIFY_PROMPT}{more}"


def _belongs(text: str, candidates: list, subject_name: str) -> bool:
    """这句话还指着当前页面上的业务，对不上时澄清；否则拒答（SPEC 第 9.9、9.10 节）。"""
    if aico_skills.model_phrase(text) or _has(text, "模型", "算式", "公式", "算法"):
        return True
    if _has(text, *_DEIXIS):
        return True
    names = [name for group, _ in candidates for name in group]
    if subject_name and subject_name in text:
        return True
    if any(name and name in text for name in names):
        return True
    if any(alias in text for term in glossary.TERMS for alias in (term.name, *term.aliases)):
        return True
    if not _has(text, "看", "打开", "哪个"):
        return False
    leftover = text
    for token in ("看一下", "打开", "哪个", "看", "只", "的", "一下", "请", "帮我", subject_name, *names):
        if token:
            leftover = leftover.replace(token, "")
    return re.search(r"[\u4e00-\u9fff]{2,}", leftover) is None


def _report_loop(model: aico_llm.Model, session: Session, sits: Situations, subject_type: str, subject_id: int, text: str, progress: "_Progress | None") -> tuple[str | None, list[dict[str, Any]]]:
    """按模板写报告。检查不过或调用失败时返回空正文，调用方改用模板上的值。"""
    step = aico_skills.step("report")
    materials = analysis.fact_sheet(session, subject_type, subject_id)
    names = _known_names(sits)
    observations: list[str] = []
    trace: list[dict[str, Any]] = []
    tool_calls = 0
    start = aico_search.now()
    for _ in range(13):
        if tool_calls >= 12 or aico_search.now() - start >= 45:
            break
        try:
            raw = model.complete(step.system, json.dumps({"text": text, "observations": observations}, ensure_ascii=False))
        except aico_llm.LlmError:
            return None, trace
        if not isinstance(raw, dict):
            return None, trace
        if raw.get("tool") == "template":
            tool_calls += 1
            if progress is not None:
                progress("tool-template")
            observations.append(materials)
            trace.append({"agent": "analysis", "tool": "template", "ok": True, "summary": "读取报告模板"})
            continue
        if raw.get("tool"):
            return None, trace
        body = raw.get("body")
        body = body.strip() if isinstance(body, str) else ""
        if not body or len(body) > 4000 or not grounded(body, materials, text, names):
            return None, trace
        return body, trace
    return None, trace


def _is_report(text: str) -> bool:
    """要生成或查看报告，并且不是评估模型、命令或下发。"""
    if "报告" not in text or aico_skills.model_phrase(text):
        return False
    return "命令" not in text and "下发" not in text


def _decline_reply(world: str, title: str) -> str:
    if world == "kanban":
        where = "当前页面是工作台。"
    else:
        where = f"当前页面是{WORLD_NAME[world]}「{title}」。"
    return f"{DECLINE_HEAD}\n{where}可以改问："


_CONCEPT_PROMPT = """你是 IMC 的 AICO。世界句里的数字和对象名是事实。概念句只说明这类对象一般是什么，不要写入世界句和问题里没有的数字、设备名、站点名，也不要粘贴摘录原文。
需要外网时只输出 {"tool":"web","query":"搜索词"}。搜索词不要包含口令、凭证和地址。
需要再查世界时只输出 {"tool":"find","name":"对象名"} 或 {"tool":"describe","name":"对象名"}。
可以下结论时只输出 {"concept":"一句话"}。"""


def _concept_loop(
    model: aico_llm.Model,
    sits: Situations,
    text: str,
    reply: str,
    *,
    system: str | None = None,
    allowed: tuple[str, ...] = ("web", "find", "describe"),
    tool_calls: int = 1,
    world: str | None = None,
    subject: Any = None,
    web_limit: int = 8,
    progress: "_Progress | None" = None,
) -> tuple[str, list[dict[str, str]]]:
    """用外网摘录写概念句。外网不超过 web_limit 次，整轮工具最多 12 次，墙钟最多 45 秒。检查不过就丢掉概念句。"""
    search = aico_search.get()
    if search is None:
        return "", []
    if progress is not None:
        progress("concept")
    observations: list[str] = []
    sources: list[dict[str, str]] = []
    web_calls = 0
    start = aico_search.now()
    concept = ""
    for _ in range(13):
        if tool_calls >= 12 or aico_search.now() - start >= 45:
            break
        raw = model.complete(
            system or _CONCEPT_PROMPT,
            json.dumps({"question": text, "world": reply, "observations": observations}, ensure_ascii=False),
        )
        tool = raw.get("tool") if isinstance(raw, dict) else None
        if tool not in allowed:
            value = raw.get("concept") if isinstance(raw, dict) else ""
            concept = value.strip() if isinstance(value, str) else ""
            break
        if web_calls >= web_limit:
            break
        tool_calls += 1
        if progress is not None:
            progress(f"tool-{tool}")
        if tool == "web":
            web_calls += 1
            query = aico_search.clean_query(str(raw.get("query") or ""))
            if query is None:
                observations.append("这条搜索词不能发出。")
                continue
            try:
                hits = search.search(query)
            except Exception:
                observations.append("搜索没有结果。")
                continue
            if not hits:
                observations.append("搜索没有结果。")
            for hit in hits[:3]:
                title, url = str(hit.get("title") or ""), str(hit.get("url") or "")
                if title and url:
                    sources.append({"title": title, "url": url})
                observations.append(f"{title} {url} {hit.get('excerpt') or ''}")
            continue
        observations.append(_tool_text(sits, world, subject, tool, raw))
    if not concept or len(concept) > 400 or not grounded(concept, reply, text, _known_names(sits)):
        return "", []
    return concept, sources


def _finish_lookup(
    session: Session,
    user: User,
    sits: Situations,
    model,
    origin: str,
    subject_type: str,
    sid: Any,
    text: str,
    via: dict,
    opened: dict,
    *,
    concept_on: bool,
    progress: "_Progress | None" = None,
) -> dict[str, Any]:
    """世界检索有了结果：唯一对象打开它的页面，其余留在当前页回答。"""
    if opened["mode"] == "open":
        world, subject = opened["world"], opened["subject"]
        scope = sits.subject_refs(world, subject)
        focus = {"intent": "what", "params": {}, "scope": scope, "focus_scope": scope}
        view = sits.focus_view(world, subject, focus)
        reply = view["reply"]
        concept_ok = concept_on and aico_skills.SKILLS["lookup"].concept and model is not None and opened.get("topic")
        concept, sources = _concept_loop(model, sits, text, reply, progress=progress) if concept_ok else ("", [])
        conv = current(session, user, world) or create(session, user, world)
        composed = dict(via, skill="lookup", compose="llm" if concept else "template", fingerprint=fingerprint(view), concept=concept, sources=sources)
        caption = _caption(sits, world, subject, focus)
        if caption is not None:
            default_title, fp = caption
            _remember_title(composed, model, sits, default_title, reply, fp)
        _attach(composed, progress)
        turn = _write(session, conv, SUBJECT_TYPE[world], subject.id, text, reply, "focus", focus, composed)
        return {
            "conversation": conversation_json(session, conv),
            "turn": turn_json(sits, conv, turn),
            "situation": situation_for(session, user, world, subject.id),
            "navigate": {"world": world, "id": subject.id, "conversation_id": conv.id},
        }
    reply = opened["reply"]
    concept_ok = concept_on and aico_skills.SKILLS["lookup"].concept and model is not None and opened.get("topic")
    concept, sources = _concept_loop(model, sits, text, reply, progress=progress) if concept_ok else ("", [])
    conv = current(session, user, origin) or create(session, user, origin)
    composed = dict(via, skill="lookup", compose="llm" if concept else "template", concept=concept, sources=sources)
    _attach(composed, progress)
    turn = _write(session, conv, subject_type, sid, text, reply, "answer", None, composed)
    out = {
        "conversation": conversation_json(session, conv),
        "turn": turn_json(sits, conv, turn),
        "navigate": None,
    }
    if origin == "kanban":
        out["emphasis"] = kanban_for(session, user)["emphasis"]
    else:
        out["situation"] = situation_for(session, user, origin, sid)
    return out


_STEP_LABEL = {
    "route": "分析问题",
    "rewrite": "按当前事态改写问题",
    "rules": "对照已有问法",
    "understand": "理解这句话",
    "skill-task": "查看这个任务",
    "skill-model": "查看评估模型",
    "skill-term": "查术语",
    "skill-lookup": "查找对象",
    "skill-kanban": "看任务板",
    "skill-report": "按模板写报告",
    "tool-template": "读取报告模板",
    "tool-look": "读取页面上的事实",
    "tool-web": "搜索",
    "tool-glossary": "查术语表",
    "tool-definition": "读定义",
    "tool-formula": "读算式",
    "tool-find": "查找对象",
    "tool-describe": "读取对象",
    "compose": "组织回答",
    "principle": "补充一般原理",
    "concept": "整理外部说明",
    "rank": "排列候选问题",
    "decline": "不在回答范围内",
    "report": "生成报告",
    "answer": "根据当前事实写回答",
}


class _Progress:
    """处理步骤。进入某一步时通知界面，并用固定说法记下来。"""

    def __init__(self, on_step):
        self.steps: list[dict[str, str]] = []
        self.on_step = on_step

    def __call__(self, step_id: str) -> None:
        item = {"id": step_id, "label": _STEP_LABEL.get(step_id, step_id)}
        self.steps.append(item)
        if self.on_step is not None:
            self.on_step(dict(item))


def _attach(composed: dict[str, Any], progress: _Progress | None) -> None:
    if progress is None:
        return
    if not any(item["id"] in ("compose", "principle", "concept", "answer", "decline", "report") for item in progress.steps):
        progress("answer")
    composed["steps"] = list(progress.steps)


_PAGE_STOP = frozenset({
    "这个", "一个", "没有", "已经", "可能", "可以", "需要", "当前", "任务", "设备", "版本",
    "进行", "通过", "如果", "因为", "所以", "我们", "他们", "什么", "怎么", "问题", "情况",
    "不是", "就是", "使用", "以及", "还有", "其中", "目前", "建议", "处理", "现在", "一条",
    "这些", "那些", "时候", "之后", "之前", "不会", "不要", "不能", "应该", "还是", "或者",
    "并且", "然后", "但是", "而且", "对于", "关于", "完成", "开始", "未完成", "看板",
})
_WHERE_WORDS = ("哪里", "什么地方", "哪些设备", "在哪", "用在")


def _page_tokens(text: str) -> set[str]:
    words: set[str] = set()
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        for size in (2, 3, 4):
            words.update(run[i : i + size] for i in range(len(run) - size + 1))
    words.update(re.findall(r"[A-Za-z][A-Za-z0-9._-]{2,}", text))
    return {word for word in words if word not in _PAGE_STOP}


def _page_brief(sits: Situations, world: str, subject: Any) -> str:
    """改写时交给模型的当前页：标题、事实，任务再带上定义。"""
    if world in (None, "kanban") or subject is None:
        titles = [task.title for task in sits.scope.tasks() if task.status != "done"][:12]
        return "当前是看板。未完成的任务：" + "、".join(titles)
    sit = sits.default(world, subject)
    lines = [sit["subject"]["title"], sit["subject"]["summary"]]
    lines.extend(f"{item['label']}：{item['value']}" for item in sit["subject"]["facts"][:8])
    definition_id = getattr(subject, "definition_id", None)
    if definition_id:
        item = definition_get(definition_id)
        lines.append(f"定义：{item.name}。{item.description}依据：{item.basis}处置：{item.treatment}后果：{item.consequence or ''}")
    return "\n".join(lines)


def _page_hit(text: str, brief: str) -> bool:
    return bool(_page_tokens(brief) & _page_tokens(text))


def _on_page(world: str, text: str, brief: str, candidates: list, title: str) -> bool:
    if _belongs(text, candidates, title):
        return True
    if _page_hit(text, brief):
        return True
    return world == "kanban" and _has(text, "啥", "咋", "事", "哪")


def _meaning_not_subject(text: str) -> bool:
    """在问一个页面上的生词，不是在问「这条任务是什么」。"""
    if not _asks_what(text):
        return False
    return not _has(text, "这", "它", "什么问题", "这条", "这个任务")


def _explicit_questions(session: Session, user: User, sits: Situations, world: str, subject: Any) -> set[str]:
    if world == "kanban":
        texts = {question for question, _ in KANBAN_SUGGESTIONS}
        turn = current_focus(session, user, "kanban", "kanban", None)
        texts.update(_kanban_suggestions(session, user, sits, turn))
        return texts
    return {question for question, _ in sits.suggestions(world, subject)}


def _should_rewrite(text: str, rules: dict, mentioned, invoked: str | None, explicit: set[str], model) -> bool:
    if model is None or invoked or _is_report(text):
        return False
    if text.strip() in explicit:
        return False
    if rules.get("kind") in ("reset", "out_of_scope", "decline", "self"):
        return False
    if mentioned is not None:
        return False
    if rules.get("kind") == "unclear":
        return True
    return rules.get("intent") == "what" and not _has(text, "这", "它")


def _parse_rewrite(raw: Any) -> tuple[str, list[str]] | None:
    if not isinstance(raw, dict):
        return None
    lines = raw.get("rewritten")
    if not isinstance(lines, list):
        return None
    cleaned: list[str] = []
    for item in lines:
        if not isinstance(item, str):
            continue
        line = item.strip()
        if not line or len(line) > 40 or line in cleaned:
            continue
        cleaned.append(line)
        if len(cleaned) == 3:
            break
    if not cleaned:
        return None
    gloss = raw.get("gloss")
    gloss = gloss.strip() if isinstance(gloss, str) else ""
    if len(gloss) > 80:
        gloss = ""
    return gloss, cleaned


def _route_lines(world: str, lines: list[str], candidates: list) -> list[dict[str, Any]]:
    routed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in lines:
        named = _named(line, candidates)
        hit = _match(world, line, bool(named))
        if hit is None and _has(line, *_WHERE_WORDS):
            hit = ("what", {})
        if hit is None:
            continue
        intent, params = hit
        if intent == "what" and _meaning_not_subject(line):
            continue
        if intent in seen:
            continue
        seen.add(intent)
        routed.append({"kind": "ask", "intent": intent, "params": params, "named": named})
    return routed


def _stack_answers(sits: Situations, world: str, subject: Any, routed: list[dict[str, Any]], focus: dict | None):
    pieces: list[str] = []
    chosen_focus = None
    chosen_view = None
    for item in routed:
        if world == "kanban":
            _kind, built, reply = _kanban_turn(sits, item, focus)
            if not reply:
                continue
            pieces.append(reply)
            if built is not None and (chosen_focus is None or item["intent"] in _PROSE_INTENTS):
                chosen_focus = built
            continue
        built = _build_focus(sits, world, subject, item["intent"], item["params"], item["named"], focus)
        if built is None:
            continue
        view = sits.focus_view(world, subject, built)
        pieces.append(view["reply"])
        if chosen_focus is None or item["intent"] in _PROSE_INTENTS:
            chosen_focus = built
            chosen_view = view
    return pieces, chosen_focus, chosen_view


def say(session: Session, user: User, world: str, subject_id: Any, text: str, turn_id: int | None = None, on_step=None) -> dict[str, Any]:
    """用户在一个世界里对 AICO 说一句话。写进该世界的当前对话（没有则新建）。

    带 `turn_id` 时是在按轮查看的页面上追问：承接的是那一轮，不是当前焦点。
    """
    _check_world(world)
    text = (text or "").strip()
    if not text:
        raise ApiError(422, "请输入一句话")
    sits = Situations(session, user)
    if world == "kanban" and turn_id is None:
        target = _kanban_follow_target(session, user, sits, text)
        if target is not None:
            out = say(session, user, target.flow, target.id, text, on_step=on_step)
            if out.get("navigate") is None:
                out["navigate"] = {"world": target.flow, "id": target.id, "conversation_id": out["conversation"]["id"]}
            return out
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
    progress = _Progress(on_step)

    # ① 理解。规则没有精确命中时先改写，再对问句做规则路由。句首 /技能id 调用内置技能时不改写。
    model = aico_llm.get()
    trace: list[dict[str, Any]] = []
    chosen_skill = None
    exhausted = False
    locked_rule = False
    run_model_loop = False
    route = None
    skip_extra = False
    ready = None
    rewrite_meta: dict[str, Any] = {}
    invoked = aico_skills.builtin_invocation(text)
    rules = _by_rules(world, text, candidates)
    progress("rules")
    via = {"understand": "rule", "compose": "template"}
    page_title = "工作台" if subject is None else sits.subject_title(subject_type, sid)
    brief = _page_brief(sits, world, subject)
    on_page = _on_page(world, text, brief, candidates, page_title)
    mentioned = find_mentioned(text) if rules["kind"] == "unclear" else None
    if model is None and mentioned is None and rules.get("intent") == "what" and _meaning_not_subject(text):
        rules = {"kind": "unclear"} if on_page else {"kind": "decline"}
    rules_settled = rules["kind"] in ("ask", "reset", "out_of_scope", "self") or mentioned is not None
    explicit = _explicit_questions(session, user, sits, world, subject)
    applied = False
    u: dict[str, Any]
    if _should_rewrite(text, rules, mentioned, invoked, explicit, model):
        progress("rewrite")
        parsed = None
        try:
            raw = model.complete(aico_llm.REWRITE_PROMPT, json.dumps({"text": text, "page": brief}, ensure_ascii=False))
            parsed = _parse_rewrite(raw)
        except aico_llm.LlmError:
            parsed = None
        if parsed and not on_page:
            u = {"kind": "decline"}
            applied = True
        elif parsed:
            gloss, lines = parsed
            gloss_ok = gloss if gloss and grounded(gloss, f"{brief}\n{text}", text, _known_names(sits)) else ""
            pieces, built, built_view = _stack_answers(sits, world, subject, _route_lines(world, lines, candidates), focus)
            if gloss_ok:
                pieces = [gloss_ok, *pieces]
            if pieces:
                reply_now = "\n".join(pieces)
                if built is not None:
                    ready = ("focus", reply_now, built, built_view)
                    u = {"kind": "ask", "intent": built["intent"], "params": built.get("params") or {}, "named": []}
                else:
                    ready = ("answer", reply_now, None, None)
                    u = {"kind": "answer"}
                rewrite_meta = {"rewritten": lines, "gloss": gloss_ok}
                locked_rule = True
                skip_extra = True
                applied = True
    if not applied:
        if invoked != "report" and model is not None and not rules_settled:
            progress("route")
            try:
                routed = model.complete(aico_llm.ROUTE_PROMPT, json.dumps({"text": text}, ensure_ascii=False))
                route = "loop" if isinstance(routed, dict) and routed.get("route") == "loop" else "rule"
            except aico_llm.LlmError:
                route = "rule"
        elif invoked != "report" and model is not None:
            route = "rule"
        if mentioned is not None:
            # 规则没有类型时，定义检索先于模型改类型，也先于拒答（第 9.10 节）
            u = {"kind": "answer", "intent": "definition", "params": {"definition": mentioned.id}, "named": []}
        elif route == "loop":
            run_model_loop = True
            if rules["kind"] != "unclear":
                u = rules
                locked_rule = True
            else:
                understood = None
                progress("understand")
                page = _tool_text(sits, world, subject, "look", {}) if _belongs(text, candidates, page_title) else None
                try:
                    understood = _by_model(model, sits, world, subject, text, candidates, focus, page=page)
                except aico_llm.LlmError:
                    understood = None
                via = {"understand": "rule" if understood is None else "llm", "compose": "template"}
                u = rules if understood is None else understood
        else:
            u = rules
    direct_model = aico_skills.model_phrase(text)
    if not locked_rule and u.get("kind") == "skill" and u.get("skill") == "model":
        u = _model_binding(world)
        direct_model = True
        chosen_skill = "model"
    report_pending = invoked == "report" or _is_report(text)
    if not report_pending and not locked_rule and (u["kind"] == "unclear" or u.get("kind") == "skill"):
        # 名字检索先于技能的工具循环。对不上、又不靠当前业务，就拒答，不再 find。
        opened = aico_lookup.resolve(sits, text)
        if opened is not None:
            return _finish_lookup(
                session, user, sits, model, world, subject_type, sid, text, via, opened,
                concept_on=run_model_loop, progress=progress,
            )
        title = "工作台" if subject is None else sits.subject_title(subject_type, sid)
        if _belongs(text, candidates, title) and u.get("kind") == "skill" and model is not None and u["skill"] != "task":
            # 默认技能的页面已经放进理解；这里只循环术语、查找这类还要取观察的技能
            chosen_skill = u["skill"]
            looped, trace, exhausted = _skill_loop(model, sits, world, subject, text, u["skill"], candidates, progress)
            u = looped if looped.get("kind") == "ask" else {"kind": "unclear"}
        else:
            u = {"kind": "unclear"}

    # ② 取材：按问题类型和指代范围，由后端从当前事实拼出回答、说明、焦点和解释
    new_focus, view = None, None
    clarify: list[tuple[str, str]] | None = None

    def _offer_clarify() -> tuple[str, str]:
        nonlocal clarify
        pairs, rest = _clarify_pairs(sits, session, user, world, subject, text, focus, chosen_skill)
        if model is not None and not exhausted:
            progress("rank")
            try:
                pairs = _rank_pairs(model, text, pairs)
            except aico_llm.LlmError:
                pass
        clarify = pairs
        return "clarify", _clarify_reply(pairs, rest)

    def _offer_decline() -> tuple[str, str]:
        nonlocal clarify
        subject_type_now = "kanban" if world == "kanban" else SUBJECT_TYPE[world]
        sid_now = None if subject is None else subject.id
        asked_now: set[str] = set() if world == "kanban" else _asked(session, user, world, subject_type_now, sid_now)
        state = KANBAN_SUGGESTIONS if world == "kanban" else sits.suggestions(world, subject)
        clarify = _fresh_pairs(state, asked_now)
        progress("decline")
        title = "工作台" if world == "kanban" else sits.subject_title(subject_type_now, sid_now)
        return "decline", _decline_reply(world, title)

    def _pack(dest_world: str, dest_type: str, dest_sid: Any, reply: str, kind: str, composed: dict, navigate: dict | None):
        _attach(composed, progress)
        conv = current(session, user, dest_world) or create(session, user, dest_world)
        turn = _write(session, conv, dest_type, dest_sid, text, reply, kind, None, composed)
        out = {"conversation": conversation_json(session, conv), "turn": turn_json(sits, conv, turn), "navigate": navigate}
        if navigate is not None:
            query = navigate.get("query") or {}
            raw_subject = query.get("report_subject")
            out["navigate"] = dict(navigate, conversation_id=conv.id)
            out["situation"] = situation_for(
                session,
                user,
                dest_world,
                dest_sid,
                report_type=query.get("report_type") or None,
                report_subject=int(raw_subject) if raw_subject else None,
            )
        elif dest_world == "kanban":
            board = kanban_for(session, user)
            out["emphasis"] = board["emphasis"]
            out["suggestions"] = board["suggestions"]
        else:
            out["situation"] = situation_for(session, user, dest_world, dest_sid)
        return out

    if report_pending:
        if "定时" in text:
            return _pack(world, subject_type, sid, "定时生成在分析 Agent 上设置。", "answer", dict(via, compose="template"), None)
        picked = analysis.resolve_subject(sits, text, world, subject)
        if any(word in text for word in ("历史", "以前", "已生成")):
            if picked["mode"] == "decline":
                kind, reply = _offer_decline()
                return _pack(world, subject_type, sid, reply, kind, dict(via, compose="template", candidates=[{"text": item, "intent": intent} for item, intent in clarify]), None)
            query: dict[str, str] = {}
            if picked["mode"] == "one":
                query = {"report_type": picked["type"], "report_subject": str(picked["id"])}
            rows = analysis.list_reports(session, query.get("report_type"), int(query["report_subject"]) if query.get("report_subject") else None)
            reply = "分析 Agent 还没有为它生成过报告。" if not rows else "已打开分析 Agent 里为它生成的报告。"
            navigate = {"world": "agent", "id": "analysis", "query": query}
            conv_world = "agent"
            return _pack(conv_world, "agent", "analysis", reply, "answer", dict(via, compose="template"), navigate)
        if picked["mode"] == "decline":
            kind, reply = _offer_decline()
            return _pack(world, subject_type, sid, reply, kind, dict(via, compose="template", candidates=[{"text": item, "intent": intent} for item, intent in clarify]), None)
        if picked["mode"] != "one":
            options = picked.get("options") or [( "tenant", t.id, t.name) for t in sits.scope.world.tenants()]
            pairs = [(f"生成 {name} 的报告", "report") for _, _, name in options[:4]]
            clarify = pairs
            return _pack(world, subject_type, sid, "报告覆盖租户、站点和设备。", "clarify", dict(via, skill="report", compose="template", candidates=[{"text": item, "intent": intent} for item, intent in pairs]), None)
        progress("tool-template")
        analysis.fact_sheet(session, picked["type"], picked["id"])
        read_trace = [{"agent": "analysis", "tool": "reports.template", "ok": True, "summary": f"读取{picked['name']}的报告模板"}]
        body = None
        loop_trace: list[dict[str, Any]] = []
        if model is not None:
            progress("skill-report")
            body, loop_trace = _report_loop(model, session, sits, picked["type"], picked["id"], text, progress)
        progress("report")
        report = Gateway(session).compose_report(analysis.ID, picked["type"], picked["id"], "dialogue", body)
        when = analysis.now().strftime("%Y-%m-%d %H:%M")
        reply = f"已由分析 Agent 生成报告。{picked['name']}，{when}。可以下载。已列入分析 Agent 的报告列表。"
        composed = dict(
            via,
            skill="report",
            compose="llm" if body else "template",
            report_id=report.id,
            tool_trace=read_trace + loop_trace + [{"agent": "analysis", "tool": "reports.compose", "ok": True, "summary": f"生成{picked['name']}的报告"}],
        )
        same = world == picked["type"] and sid == picked["id"]
        navigate = None if same else {"world": picked["type"], "id": picked["id"]}
        return _pack(picked["type"] if not same else world, picked["type"], picked["id"], reply, "answer", composed, navigate)

    if ready is not None:
        kind, reply, new_focus, view = ready
    elif u["kind"] == "reset":
        kind, reply = "reset", RESET_REPLY
    elif u["kind"] == "out_of_scope":
        kind, reply = "out_of_scope", OUT_OF_SCOPE_REPLY
    elif u["kind"] == "self":
        kind, reply = "answer", SELF_REPLY
    elif u["kind"] == "decline":
        kind, reply = _offer_decline()
    elif u.get("intent") == "model_note":
        kind, reply = "answer", _model_glossary(text)
    elif u.get("intent") == "definition":
        kind, reply = "answer", _definition_reply(sits, definition_get(u["params"]["definition"]))
    elif u["kind"] == "unclear":
        title = "工作台" if subject is None else sits.subject_title(subject_type, sid)
        heard = _belongs(text, candidates, title) or (_meaning_not_subject(text) and on_page)
        kind, reply = _offer_clarify() if heard else _offer_decline()
    elif world == "kanban":
        kind, new_focus, reply = _kanban_turn(sits, u, focus)
    else:
        new_focus = _build_focus(sits, world, subject, u["intent"], u["params"], u["named"], focus)
        if new_focus is None:
            kind, reply = _offer_clarify()
        else:
            kind = "focus"
            view = sits.focus_view(world, subject, new_focus)
            reply = view["reply"]

    # ③ 措辞：有模型时由模型组织文字；检查不过或出错就用模板文字。改写成功的一轮不再补原理和标题。
    composed: dict[str, Any] = dict(via)
    composed.update(rewrite_meta)
    if route is not None:
        composed["route"] = route
    skill = "model" if direct_model else aico_skills.skill_for(world, text, u)
    if locked_rule and skill == "task":
        pass  # 页面事实已经在取材里，默认技能不再 look
    elif locked_rule and skill not in (None, "model") and model is not None and aico_skills.SKILLS[skill].tools:
        try:
            _looped, trace, exhausted = _skill_loop(model, sits, world, subject, text, skill, candidates, progress)
        except aico_llm.LlmError:
            pass
    if kind != "clarify" and skill:
        composed["skill"] = skill
    if kind in ("clarify", "decline") and clarify is not None:
        composed["candidates"] = [{"text": item, "intent": intent} for item, intent in clarify]
        composed["compose"] = "template"
        if chosen_skill:
            composed["skill"] = chosen_skill
    if trace:
        composed["tool_trace"] = trace
    if view is not None:
        composed["fingerprint"] = fingerprint(view)
    concept_on = bool(model is not None and skill and aico_skills.SKILLS[skill].concept and (run_model_loop or (rules_settled and skill == "model")))
    if concept_on:
        concept, sources = _concept_loop(
            model,
            sits,
            text,
            reply,
            system=aico_skills.SKILLS[skill].prompt,
            allowed=tuple(aico_skills.SKILLS[skill].tools),
            tool_calls=0,
            world=world,
            subject=subject,
            web_limit=1,
            progress=progress,
        )
        composed["concept"] = concept
        composed["sources"] = sources
    if model is not None and u.get("intent") == "definition" and kind == "answer":
        progress("principle")
        composed["principle"] = _principle_text(model, sits, text, reply)
    elif model is not None and not skip_extra and skill == "task" and kind in ("focus", "answer") and view is not None and u.get("intent") in _PROSE_INTENTS:
        progress("principle")
        composed["principle"] = _principle(model, sits, world, subject, view, text, reply)

    if kind == "focus" and new_focus is not None:
        caption = _caption(sits, world, subject, new_focus)
        if caption is not None and model is not None and not skip_extra and new_focus.get("intent") in _PROSE_INTENTS:
            default_title, fp = caption
            _remember_title(composed, model, sits, default_title, reply, fp)

    _attach(composed, progress)
    turn = _write(session, conv, subject_type, sid, text, reply, kind, new_focus if kind == "focus" else None, composed)
    out = {"conversation": conversation_json(session, conv), "turn": turn_json(sits, conv, turn), "navigate": None}
    # 这一轮没有改变焦点（越界、没听懂）时，返回的仍是调用前在看的事态
    keep = turn_id if kind in ("out_of_scope", "decline", "unrecognized", "clarify") else None
    if world == "kanban":
        board = kanban_for(session, user, keep)
        out["emphasis"] = board["emphasis"]
        out["suggestions"] = board["suggestions"]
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
