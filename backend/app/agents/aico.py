"""AICO：master agent。对内调度其他成员，统一向用户推送和关闭任务。

导入本模块会登记全部成员。对话部分在 `aico_dialog.py`。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from .. import definitions
from ..definitions import Definition
from ..world.models import Finding, Task
from ..world.query import BAND_LABEL, CATEGORY_LABEL, LEVEL_LABEL, LEVEL_ORDER, PATTERN_SITES, SCOPE_LABEL, World, num
from ..world.tools import Gateway
from . import analysis, aico_skills, fault, inspection, knowledge, registry, risk, security, value  # noqa: F401  登记成员并装入技能
from .registry import AgentSpec, register
from .risk import Assessment

ID = "aico"

SPEC = register(
    AgentSpec(
        id=ID,
        name="AICO",
        layer="master",
        description="统一面向用户：把事态归并成任务并推送、在各个世界里对话；对内调度其他成员",
        tools=("world.query", "cluster.dispatch", "tasks.push", "tasks.close", "turns.write"),
    )
)

PERCEPTION = (fault, inspection, security)


@dataclass
class RoundResult:
    new_tasks: list[Task] = field(default_factory=list)  # 新推送的任务
    merged_tasks: list[Task] = field(default_factory=list)  # 并入了新事态的已有任务
    absorbed_tasks: list[Task] = field(default_factory=list)  # 并入模式任务后关闭的点状任务
    closed_tasks: list[Task] = field(default_factory=list)  # 复评通过而完成的任务
    leads: list[Finding] = field(default_factory=list)  # 只列为线索、没有推送的机会


def build_world(session: Session) -> None:
    """首次启动或演示重置：知识构建 Agent 建好种子世界，然后跑首轮。"""
    Gateway(session).build("knowledge")
    dispatch(session)


def _rate(gw: Gateway, world: World, task: Task) -> None:
    """按成员重写任务的等级和得分。还成立的成员优先；都不成立了就按全部成员。"""
    members = world.members(task, active_only=True) or world.members(task)
    if not members:
        return
    if task.flow == "risk":
        top = min(members, key=lambda f: LEVEL_ORDER[f.level])
        gw.rate_task(ID, task, level=top.level, score=max(f.score for f in members))
    else:
        definition = definitions.get(task.definition_id)
        rating = value.score(world, definition, sorted({f.site_id for f in members}), task.scope)
        gw.rate_task(ID, task, score=rating["total"], grade=rating["grade"], scoring=rating)


def _log_new(gw: Gateway, world: World, a: Assessment, task_id: int | None) -> None:
    """一条新事态的来历：发现、评估、提出动作。线索没有任务，`task_id` 为空。"""
    f, d = a.finding, a.definition
    gw.log(a.observation.found_by, "observe", task_id, f"发现：{a.observation.summary}")
    if d.flow == "risk":
        gw.log(
            risk.ID,
            "evaluate",
            task_id,
            f"按定义 {d.id} 评估为{CATEGORY_LABEL[d.category]}风险「{d.name}」："
            f"影响面 {f.impact:.2f}（{BAND_LABEL[f.scoring['impact_band']]}），风险分 {f.score:.1f}，等级{LEVEL_LABEL[f.level]}",
        )
        gw.log(risk.ID, "propose", task_id, f"提出处置动作：{d.propose(world, f.object_id)['label']}")
    else:
        own = f.scoring
        gw.log(
            value.ID,
            "evaluate",
            task_id,
            f"按定义 {d.id} 评估为商业机会「{d.name}」：{world.site(f.site_id).name}单独的商机得分 {num(own['total'])}，{own['grade']} 级",
        )


def _converge(gw: Gateway, world: World, definition: Definition, tenant_id: int, new: list[Assessment], result: RoundResult) -> None:
    """把一条定义在一个租户里的新事态归并进任务（SPEC 第 5.3 节）。"""
    site_ids = {s.id for s in world.sites(tenant_id)}
    tasks = {t.id: t for t in world.tasks() if t.definition_id == definition.id and t.tenant_id == tenant_id}
    # 可以归并的事态：成立，并且还没有进入处理中（没有任务的线索，或所属任务待处理）
    pool = [
        f
        for f in world.findings("active")
        if f.definition_id == definition.id
        and f.site_id in site_ids
        and (f.task_id is None or tasks[f.task_id].status == "open")
    ]
    new_by_id = {a.finding.id: a for a in new}
    pattern = next((t for t in tasks.values() if t.scope == "pattern" and t.status == "open"), None)
    created: list[Task] = []
    grown: dict[int, list[Finding]] = {}

    def join(finding: Finding, task: Task) -> None:
        gw.attach(ID, finding, task)
        if finding.id in new_by_id:
            _log_new(gw, world, new_by_id[finding.id], task.id)
            if task not in created:
                grown.setdefault(task.id, []).append(finding)

    if pattern is None and len({f.site_id for f in pool}) >= PATTERN_SITES:
        pattern = gw.push_task(ID, definition, "pattern", tenant_id, tenant_id)
        created.append(pattern)

    if pattern is not None:
        # 模式任务：可归并的事态全部归入；待处理的同类点状任务并入后关闭
        absorbed: dict[int, Task] = {}
        for f in pool:
            if f.task_id == pattern.id:
                continue
            if f.task_id is not None:
                absorbed[f.task_id] = tasks[f.task_id]
            elif f.id not in new_by_id:
                gw.log(ID, "merge", pattern.id, f"线索并入：{world.site(f.site_id).name}的「{definition.name}」")
            join(f, pattern)
        for old in absorbed.values():
            name = world.subject_name(old.subject_type, old.subject_id)
            gw.close_task(ID, old, "merged", pattern.id)
            gw.log(ID, "merge", old.id, f"并入模式任务「{pattern.title} · {world.subject_name('tenant', tenant_id)}」后关闭")
            gw.log(ID, "merge", pattern.id, f"点状任务「{old.title} · {name}」并入")
            result.absorbed_tasks.append(old)
    else:
        # 不到 3 个站点：每个站点一条点状任务
        for a in new:
            f = a.finding
            point = next(
                (t for t in tasks.values() if t.scope == "point" and t.status == "open" and t.subject_id == f.site_id),
                None,
            )
            if point is None and definition.flow == "value" and f.scoring["grade"] == "C":
                # C 级的机会不推送，只列为线索
                _log_new(gw, world, a, None)
                result.leads.append(f)
                continue
            if point is None:
                point = gw.push_task(ID, definition, "point", tenant_id, f.site_id)
                tasks[point.id] = point
                created.append(point)
            join(f, point)

    for task in created:
        _rate(gw, world, task)
        subject = world.subject_name(task.subject_type, task.subject_id)
        gw.log(ID, "push", task.id, f"推送{SCOPE_LABEL[task.scope]}任务「{task.title}」（{subject}，{_extent(world, task)}）")
        result.new_tasks.append(task)
    for task_id, findings in grown.items():
        task = tasks[task_id]
        _rate(gw, world, task)
        names = "、".join(world.subject_name(f.object_type, f.object_id) for f in findings)
        gw.log(ID, "merge", task.id, f"新事态并入：{names}。现在是{_extent(world, task)}")
        result.merged_tasks.append(task)


def push_lead(session: Session, finding: Finding) -> Task:
    """经理决定转化后：把线索推送成一条点状价值任务，主体是线索所在的站点（SPEC 第 7.1 节）。"""
    gw = Gateway(session)
    world = World(session)
    definition = definitions.get(finding.definition_id)
    site = world.site(finding.site_id)
    task = gw.push_task(ID, definition, "point", site.tenant_id, site.id)
    gw.attach(ID, finding, task)
    _rate(gw, world, task)
    gw.log(ID, "push", task.id, f"线索转化：推送点状任务「{task.title}」（{site.name}，{_extent(world, task)}）")
    session.flush()
    return task


def _extent(world: World, task: Task) -> str:
    members = world.members(task)
    sites = len({f.site_id for f in members})
    return f"{sites} 个站点" if task.flow == "value" else f"{sites} 个站点、{len(members)} 台设备"


def dispatch(session: Session) -> RoundResult:
    """一轮发现和评估（SPEC 第 5.3 节）。重复触发不会产生重复任务。"""
    gw = Gateway(session)
    gw.require(ID, "cluster.dispatch")
    world = World(session)
    result = RoundResult()

    observations = [obs for agent in PERCEPTION for obs in agent.observe(gw)]
    new_risks, resolved = risk.evaluate(gw, observations)
    new_values = value.evaluate(gw, observations)

    # 新事态按（定义，租户）分组，逐组归并
    groups: dict[tuple[str, int], list[Assessment]] = {}
    for a in new_risks + new_values:
        tenant_id = world.site(a.finding.site_id).tenant_id
        groups.setdefault((a.definition.id, tenant_id), []).append(a)
    for (definition_id, tenant_id), new in groups.items():
        _converge(gw, world, definitions.get(definition_id), tenant_id, new, result)

    # 复评通过的事态：成员全部不再成立，任务才完成
    touched: dict[int, Task] = {}
    for finding in resolved:
        if finding.task_id is None:
            continue
        task = world.task(finding.task_id)
        name = world.subject_name(finding.object_type, finding.object_id)
        gw.log(risk.ID, "verify", task.id, f"复评通过：{name} 上的事态不再成立")
        touched[task.id] = task
    for task in touched.values():
        if task.status != "done" and not world.members(task, active_only=True):
            gw.close_task(ID, task, "verified")
            result.closed_tasks.append(task)
        _rate(gw, world, task)

    session.flush()
    return result


def execute_approved(session: Session, task: Task) -> None:
    """审核通过后：调度发现者对批准的批次执行动作，再触发一轮让风险 Agent 复评（SPEC 第 5.4 节）。"""
    gw = Gateway(session)
    gw.require(ID, "cluster.dispatch")
    world = World(session)
    approved = list(task.approved_sites or [])
    registry.behavior(definitions.get(task.definition_id).found_by).execute(gw, task.id)
    dispatch(session)
    session.refresh(task)
    if task.status == "done":
        return
    # 还有成员成立：清掉这次的审核记录，等用户审核下一批
    failed = [f for f in world.members(task, active_only=True) if f.site_id in approved]
    left = {f.site_id for f in world.members(task, active_only=True)}
    task.approved_by = None
    task.approved_at = None
    task.approved_sites = None
    if failed:
        names = "、".join(world.subject_name(f.object_type, f.object_id) for f in failed)
        gw.log(risk.ID, "verify", task.id, f"复评未通过：{names} 上的事态仍然成立，请再次审核")
    else:
        gw.log(risk.ID, "verify", task.id, f"这一批复评通过，还有 {len(left)} 个站点待处理，请审核下一批")
    session.flush()
