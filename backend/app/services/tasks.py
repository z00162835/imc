"""任务状态机（SPEC 第 7 节）。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from .. import definitions
from ..agents import aico, risk
from ..world.models import Task, User, now
from ..world.query import World
from ..world.tools import Gateway, log_event
from .access import ApiError, Scope, is_manager


def _load(session: Session, user: User, task_id: int) -> Task:
    return Scope(session, user).task(task_id)


def start(session: Session, user: User, task_id: int) -> Task:
    task = _load(session, user, task_id)
    if task.status != "open":
        raise ApiError(409, "只有待处理的任务可以接手")
    task.status = "processing"
    task.assignee_id = user.id
    log_event(session, "user", user.id, "start", task.id, f"{user.name} 接手任务")
    session.flush()
    return task


def approve(session: Session, user: User, task_id: int, note: str | None, site_ids: list[int] | None = None) -> Task:
    """审核通过一批或几批站点。不指定时是建议顺序里的下一批。"""
    task = _load(session, user, task_id)
    if task.flow != "risk" or task.status != "processing":
        raise ApiError(409, "只有处理中的风险任务可以审核")
    world = World(session)
    pending = {f.site_id for f in world.members(task, active_only=True)}
    chosen = list(dict.fromkeys(site_ids or world.next_batch(task, definitions.get(task.definition_id).disruptive)))
    if not chosen or not set(chosen) <= pending:
        raise ApiError(422, "只能批准这条任务里还没处理完的站点")
    task.approved_by = user.id
    task.approved_at = now()
    task.approved_sites = chosen
    task.note = note or None
    names = "、".join(world.site(i).name for i in chosen)
    log_event(session, "user", user.id, "approve", task.id, f"{user.name} 审核通过（{names}）" + (f"：{note}" if note else ""))
    session.flush()
    aico.execute_approved(session, task)
    return task


def reject(session: Session, user: User, task_id: int, reason: str | None) -> Task:
    task = _load(session, user, task_id)
    if task.flow != "risk" or task.status != "processing":
        raise ApiError(409, "只有处理中的风险任务可以审核")
    reason = (reason or "").strip()
    if not reason:
        raise ApiError(422, "审核不通过必须写明原因")
    task.status = "open"
    task.assignee_id = None
    task.reject_count += 1
    task.last_reject_reason = reason
    log_event(session, "user", user.id, "reject", task.id, f"{user.name} 审核不通过：{reason}")
    Gateway(session).log(risk.ID, "feedback", task.id, f"记录审核意见：{reason}。处置动作保持不变，任务退回待处理")
    session.flush()
    return task


def decide(session: Session, user: User, task_id: int, decision: str, note: str | None) -> Task:
    task = _load(session, user, task_id)
    if task.flow != "value" or task.status != "processing":
        raise ApiError(409, "只有处理中的价值任务可以做采纳决定")
    if decision not in ("adopt", "dismiss"):
        raise ApiError(422, "decision 只能是 adopt 或 dismiss")
    task.status = "done"
    task.resolution = "adopted" if decision == "adopt" else "dismissed"
    task.note = note or None
    for finding in World(session).members(task, active_only=True):
        finding.status = "decided"
        finding.closed_at = now()
    word = "采纳" if decision == "adopt" else "不采纳"
    log_event(session, "user", user.id, "decide", task.id, f"{user.name} {word}这个机会" + (f"：{note}" if note else ""))
    session.flush()
    return task


# ---- 线索池（SPEC 第 7.1 节）：转化和搁置由经理决定 ----


def _load_lead(session: Session, user: User, finding_id: int):
    finding = Scope(session, user).value_finding(finding_id)
    if not is_manager(user):
        raise ApiError(403, "线索由经理决定是否转化")
    if finding.status != "active" or finding.task_id is not None:
        raise ApiError(409, "这条线索已经不在线索池里")
    return finding


def convert(session: Session, user: User, finding_id: int) -> Task:
    """把线索转成一条待处理的点状价值任务。"""
    finding = _load_lead(session, user, finding_id)
    task = aico.push_lead(session, finding)
    log_event(session, "user", user.id, "convert", task.id, f"{user.name} 把线索转化为任务")
    session.flush()
    return task


def shelve(session: Session, user: User, finding_id: int) -> None:
    """搁置线索：以后不再提示。"""
    finding = _load_lead(session, user, finding_id)
    finding.status = "decided"
    finding.closed_at = now()
    world = World(session)
    name = f"{world.site(finding.site_id).name}的「{definitions.get(finding.definition_id).name}」"
    log_event(session, "user", user.id, "shelve", None, f"{user.name} 搁置线索：{name}")
    session.flush()
