"""工具网关与许可检查（SPEC 第 5.2 节）。

Agent 只能通过这里读写语义世界。网关按注册表检查调用者是否声明了该工具；
`world.apply_action` 是业务动作改变世界事实的唯一入口，只在任务审核通过后放行，
并且只对批准的站点批次里的成员执行。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import definitions
from ..agents import knowledge, registry
from ..definitions import Definition, Observation
from .models import Event, Finding, Task, Turn, now
from .query import World


class ToolDenied(Exception):
    """工具调用不满足许可条件。世界事实不变。"""


def log_event(session: Session, actor_type: str, actor_id: Any, step: str, task_id: int | None, summary: str) -> Event:
    event = Event(actor_type=actor_type, actor_id=str(actor_id), step=step, task_id=task_id, summary=summary)
    session.add(event)
    session.flush()
    return event


class Gateway:
    def __init__(self, session: Session):
        self.session = session

    def require(self, caller: str, tool: str) -> None:
        if not registry.has_tool(caller, tool):
            raise ToolDenied(f"{registry.name_of(caller)} 没有声明工具 {tool}")

    def log(self, caller: str, step: str, task_id: int | None, summary: str) -> Event:
        return log_event(self.session, "agent", caller, step, task_id, summary)

    # ---- 只读 ----
    def query(self, caller: str) -> World:
        self.require(caller, "world.query")
        return World(self.session)

    # ---- 写世界事实：种子构建、模拟事件、审核通过后的动作 ----
    def build(self, caller: str) -> str:
        self.require(caller, "world.build")
        summary = knowledge.build(self.session)
        self.log(caller, "build", None, summary)
        return summary

    def sync(self, caller: str, change: dict[str, Any], reason: str) -> str:
        self.require(caller, "world.sync")
        summary = knowledge.apply_change(self.session, change)
        self.log(caller, "sync", None, f"同步外部变化「{reason}」：{summary}")
        return summary

    def apply_action(self, caller: str, task_id: int) -> list[str]:
        """对任务里已批准的站点批次执行处置动作。只动批准范围内还成立的成员。"""
        self.require(caller, "world.apply_action")
        task = self.session.get(Task, task_id)
        if task is None:
            raise ToolDenied("任务不存在")
        if task.flow != "risk" or task.status != "processing":
            raise ToolDenied("只有处理中的风险任务可以执行动作")
        if task.approved_by is None or not task.approved_sites:
            raise ToolDenied("任务还没有经用户审核通过")
        definition = definitions.get(task.definition_id)
        if definition.found_by != caller:
            raise ToolDenied("只有这类事态的发现者可以执行动作")
        world = World(self.session)
        # world.update_fact 只对知识构建 Agent 开放，由网关在放行后调用
        self.require("knowledge", "world.update_fact")
        done: list[str] = []
        for finding in world.members(task, active_only=True):
            if finding.site_id not in task.approved_sites:
                continue
            action = definition.propose(world, finding.object_id)
            self.log(caller, "execute", task.id, f"执行动作：{action['label']}")
            summary = knowledge.apply_change(self.session, action)
            self.log("knowledge", "update", task.id, f"写入事实变更：{summary}")
            done.append(summary)
        return done

    # ---- 事态 ----
    def open_finding(self, caller: str, definition: Definition, obs: Observation, site_id: int, **rating: Any) -> Finding:
        self.require(caller, "findings.open")
        finding = Finding(
            definition_id=definition.id,
            object_type=obs.object_type,
            object_id=obs.object_id,
            site_id=site_id,
            evidence={**obs.evidence, "summary": obs.summary},
            found_by=obs.found_by,
            evaluated_by=caller,
            status="active",
            **rating,
        )
        self.session.add(finding)
        self.session.flush()
        return finding

    def resolve_finding(self, caller: str, finding: Finding) -> None:
        self.require(caller, "findings.resolve")
        finding.status = "resolved"
        finding.closed_at = now()
        self.session.flush()

    def existing_finding(self, definition_id: str, object_type: str, object_id: int) -> Finding | None:
        """同一（定义，对象）上 `active` 或 `decided` 的事态。"""
        return self.session.scalars(
            select(Finding).where(
                Finding.definition_id == definition_id,
                Finding.object_type == object_type,
                Finding.object_id == object_id,
                Finding.status.in_(("active", "decided")),
            )
        ).first()

    # ---- 任务：只有 AICO 推送、归并和关闭 ----
    def push_task(self, caller: str, definition: Definition, scope: str, tenant_id: int, subject_id: int) -> Task:
        """推送一条任务。点状任务的主体是站点，模式任务的主体是租户。成员随后用 `attach` 归入。"""
        self.require(caller, "tasks.push")
        subject_type = "tenant" if scope == "pattern" else "site"
        task = Task(
            definition_id=definition.id,
            tenant_id=tenant_id,
            flow=definition.flow,
            scope=scope,
            category=definition.category,
            title=definition.name,
            goal=definition.goal_for(scope, World(self.session).subject_name(subject_type, subject_id)),
            subject_type=subject_type,
            subject_id=subject_id,
            proposed_action={"label": definition.action} if definition.action else None,
            status="open",
        )
        self.session.add(task)
        self.session.flush()
        return task

    def attach(self, caller: str, finding: Finding, task: Task) -> None:
        """把事态归入任务。一条事态只属于一条任务。"""
        self.require(caller, "tasks.push")
        finding.task_id = task.id
        self.session.flush()

    def rate_task(self, caller: str, task: Task, **rating: Any) -> None:
        """成员变化后，按成员重写任务的等级、得分和分级。标题、目标和主体不动。"""
        self.require(caller, "tasks.push")
        for field in ("level", "score", "grade", "scoring"):
            if field in rating:
                setattr(task, field, rating[field])
        self.session.flush()

    def close_task(self, caller: str, task: Task, resolution: str, merged_into: int | None = None) -> None:
        self.require(caller, "tasks.close")
        task.status = "done"
        task.resolution = resolution
        task.merged_into = merged_into
        task.assignee_id = None
        self.session.flush()

    # ---- AICO 的对话记录 ----
    def write_turn(self, caller: str, **fields: Any) -> Turn:
        self.require(caller, "turns.write")
        turn = Turn(**fields)
        self.session.add(turn)
        self.session.flush()
        return turn

    # ---- 分析 Agent 的报告。不是网络事实，不走 world.apply_action ----
    def compose_report(self, caller: str, subject_type: str, subject_id: int, trigger: str, body: str | None = None):
        self.require(caller, "reports.compose")
        from ..agents import analysis

        report = analysis.compose(self.session, subject_type, subject_id, trigger, body)
        self.log(caller, "report", None, f"生成报告：{report.subject_name}")
        return report

    def save_report_template(self, caller: str, tenant_id: int, body: Any) -> dict[str, Any]:
        self.require(caller, "reports.template")
        from ..agents import analysis

        saved = analysis.save_template(self.session, tenant_id, body)
        tenant = analysis.World(self.session).tenant(tenant_id)
        name = tenant.name if tenant else str(tenant_id)
        self.log(caller, "template", None, f"更新报告模板：{name}")
        return saved

    def create_report_schedule(self, caller: str, subject_type: str, subject_id: int, cadence: str, hour: int, weekday: int | None):
        self.require(caller, "reports.schedule")
        from ..agents import analysis

        row = analysis.create_schedule(self.session, subject_type, subject_id, cadence, hour, weekday)
        self.log(caller, "schedule", None, f"设置定时生成：{row['subject_type']} {row['subject_id']} {row['cadence']} {row['hour']} 点")
        return row

    def set_report_schedule(self, caller: str, schedule_id: int, enabled: bool):
        self.require(caller, "reports.schedule")
        from ..agents import analysis

        row = analysis.set_schedule_enabled(self.session, schedule_id, enabled)
        word = "恢复" if enabled else "暂停"
        self.log(caller, "schedule", None, f"{word}定时生成：{row['subject_type']} {row['subject_id']}")
        return row

    def run_due_reports(self, caller: str) -> list[int]:
        self.require(caller, "reports.schedule")
        from ..agents import analysis

        generated: list[int] = []
        for row in analysis.due_schedules(self.session):
            report = self.compose_report(caller, row.subject_type, row.subject_id, "schedule")
            analysis.mark_ran(self.session, row, report.id)
            generated.append(report.id)
        return generated
