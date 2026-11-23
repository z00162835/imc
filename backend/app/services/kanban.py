"""Kanban 读模型（SPEC 第 8.2 节）和任务卡片。"""

from __future__ import annotations

from typing import Any

from ..world.models import Task
from ..world.query import CATEGORY_ORDER, LEVEL_ORDER, World
from .access import Scope

METRIC_FOR_FILTER = {"security": "security_risks", "high": "high_risks", "value": "value_ops"}


def task_sites(world: World, task: Task, active_only: bool = False) -> list[int]:
    """任务涉及的站点。已并入别的任务而关闭的点状任务没有成员，取它原来的主体站点。"""
    sites = list(dict.fromkeys(f.site_id for f in world.members(task, active_only)))
    if not sites and not active_only and task.subject_type == "site":
        sites = [task.subject_id]
    return sites


def card(world: World, task: Task) -> dict[str, Any]:
    members = world.members(task)
    sites = task_sites(world, task)
    return {
        "id": task.id,
        "flow": task.flow,
        "scope": task.scope,
        "category": task.category,
        "level": task.level,
        "grade": task.grade,
        "score": task.score,
        "title": task.title,
        "subject_type": task.subject_type,
        "subject_name": world.subject_name(task.subject_type, task.subject_id),
        "site_count": len(sites),
        "member_count": len(members),
        "pending_sites": len(task_sites(world, task, active_only=True)),
        "status": task.status,
        "resolution": task.resolution,
        "merged_into": task.merged_into,
        "rejected": task.status == "open" and task.reject_count > 0,
    }


def sort_tasks(tasks: list[Task]) -> list[Task]:
    """未完成的在前；再按类别（安全在前）、等级（高在前）、得分（高在前）、创建先后。"""
    return sorted(
        tasks,
        key=lambda t: (t.status == "done", CATEGORY_ORDER[t.category], LEVEL_ORDER[t.level], -(t.score or 0), t.id),
    )


def task_list(scope: Scope, flow: str) -> list[dict[str, Any]]:
    return [card(scope.world, t) for t in sort_tasks([t for t in scope.tasks() if t.flow == flow])]


def kanban(scope: Scope) -> dict[str, Any]:
    tasks = scope.tasks()
    unfinished = [t for t in tasks if t.status != "done"]
    tenants = scope.tenants()
    leads = sorted(scope.leads(), key=lambda f: (-f.score, f.id))

    def counted(key: str, label: str, matched: list[Task]) -> dict[str, Any]:
        """数任务的指标：点击后就地高亮这些卡片。"""
        return {"key": key, "label": label, "value": len(matched), "item_ids": [t.id for t in matched], "link": None}

    def entry(key: str, label: str, value: int, world: str, sid: int | None = None) -> dict[str, Any]:
        """不在看板上的指标：点击后进入一个世界；`sid` 为空是进入该入口的第一项。"""
        return {"key": key, "label": label, "value": value, "item_ids": None, "link": {"world": world, "id": sid}}

    metrics = [
        counted("open", "待处理", [t for t in tasks if t.status == "open"]),
        counted("processing", "处理中", [t for t in tasks if t.status == "processing"]),
        counted("security_risks", "安全风险", [t for t in unfinished if t.category == "security"]),
        counted("high_risks", "高风险", [t for t in unfinished if t.flow == "risk" and t.level == "high"]),
        counted("value_ops", "价值机会", [t for t in unfinished if t.flow == "value"]),
        entry("findings", "事态", len(scope.findings()), "tenant", tenants[0].id if tenants else None),
        entry("leads", "线索", len(leads), "lead", leads[0].id) if leads else entry("leads", "线索", 0, "value"),
        entry("sites", "在管站点", len(scope.sites()), "site"),
        entry("devices", "在管设备", len(scope.devices()), "device"),
    ]
    columns = {
        status: [card(scope.world, t) for t in sort_tasks(tasks) if t.status == status]
        for status in ("open", "processing", "done")
    }
    return {"metrics": metrics, "columns": columns}


def _matches(world: World, task: Task, f: dict[str, Any]) -> bool:
    if f["type"] == "category":
        return task.category == f["value"]
    if f["type"] == "high":
        return task.flow == "risk" and task.level == "high"
    if f["type"] == "value":
        return task.flow == "value"
    if f["type"] == "site":
        return f["value"] in task_sites(world, task)
    return False


def filter_emphasis(scope: Scope, filters: list[dict[str, Any]]) -> dict[str, Any]:
    """按累积的筛选条件算出要高亮的卡片和指标。筛选匹配全部状态的任务。"""
    tasks = [t for t in scope.tasks() if all(_matches(scope.world, t, f) for f in filters)]
    metric_keys: list[str] = []
    for f in filters:
        key = METRIC_FOR_FILTER.get(f["value"] if f["type"] == "category" else f["type"])
        if key and key not in metric_keys:
            metric_keys.append(key)
    return {"item_ids": [t.id for t in sort_tasks(tasks)], "metric_keys": metric_keys}
