"""HTTP 接口（SPEC 第 11 节）。"""

from __future__ import annotations

import json
import queue
import threading
from typing import Any, Iterator

from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..agents import aico_dialog, aico_llm, aico_skills, analysis, registry
from ..world.tools import Gateway
from ..agents.registry import LAYER_LABEL
from ..db import reset_world
from ..demo import events as demo_events
from ..services import kanban as kanban_service
from ..services import tasks as task_service
from ..services.access import ApiError, Scope, org_name
from ..services.situation import Situations
from ..world.models import User
from ..world.query import World

router = APIRouter(prefix="/api")


def get_session(request: Request) -> Iterator[Session]:
    session: Session = request.app.state.sessions()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_user(x_user_id: str | None = Header(default=None), session: Session = Depends(get_session)) -> User:
    try:
        user = session.get(User, int(x_user_id)) if x_user_id else None
    except ValueError:
        user = None
    if user is None:
        raise ApiError(401, "缺少或未知的 X-User-Id")
    return user


class AicoIn(BaseModel):
    world: str
    subject_id: Any = None
    text: str = ""
    turn_id: int | None = None  # 在按轮查看的页面上追问时，正在看的那一轮


class AicoResetIn(BaseModel):
    world: str
    subject_id: Any = None


class ConversationIn(BaseModel):
    world: str


class ApproveIn(BaseModel):
    note: str | None = None
    site_ids: list[int] | None = None  # 批准的站点批次；不带时是建议顺序里的下一批


class RejectIn(BaseModel):
    reason: str | None = None


class DecideIn(BaseModel):
    decision: str
    note: str | None = None


# ---- 身份与列表 ----


@router.get("/bootstrap")
def bootstrap(session: Session = Depends(get_session)) -> dict[str, Any]:
    users = World(session).users()
    default = users[0]
    return {
        "users": [
            {
                "id": u.id,
                "name": u.name,
                "title": u.title,
                "role": u.role,
                "org_name": org_name(session, u),
            }
            for u in users
        ],
        "default_user_id": default.id,
        # AICO 对话有没有接模型；没有时走确定性路径（SPEC 第 9.6 节）。只给模型名，不给密钥
        "aico_model": model.name if (model := aico_llm.get()) else None,
    }


@router.get("/kanban")
def kanban(turn_id: int | None = None, user: User = Depends(get_user), session: Session = Depends(get_session)) -> dict[str, Any]:
    return aico_dialog.kanban_for(session, user, turn_id)


@router.get("/tasks")
def tasks(flow: str, user: User = Depends(get_user), session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    if flow not in ("risk", "value"):
        raise ApiError(422, "flow 只能是 risk 或 value")
    return kanban_service.task_list(Scope(session, user), flow)


@router.get("/objects")
def objects(type: str, user: User = Depends(get_user), session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    sits = Situations(session, user)
    scope, w = sits.scope, sits.w
    tenant_of: dict[int, str] = {}
    if type == "tenant":
        rows = [(t, w.customer(t.customer_id).name) for t in scope.tenants()]
    elif type == "site":
        rows = [(s, w.tenant(s.tenant_id).name) for s in scope.sites()]
    elif type == "device":
        # 段与段按租户名、站点既有顺序；段内保持设备的既有顺序
        packed = []
        for device in scope.devices():
            site = w.site(device.site_id)
            tenant_name = w.tenant(site.tenant_id).name
            packed.append((device, site.name, tenant_name, site.id))
        packed.sort(key=lambda item: (item[2], item[3], item[0].id))
        rows = [(device, site_name) for device, site_name, _tenant_name, _site_id in packed]
        tenant_of = {device.id: tenant_name for device, _site_name, tenant_name, _site_id in packed}
    else:
        raise ApiError(422, "type 只能是 tenant、site 或 device")
    out = []
    for obj, parent in rows:
        ref = [{"type": type, "id": obj.id}]
        item = {
            "id": obj.id,
            "type": type,
            "name": obj.name,
            "parent_name": parent,
            "criticality": w.criticality(obj) if type == "site" else None,
            "open_risks": len(sits.tasks_in(ref, "risk")),
            "open_values": len(sits.tasks_in(ref, "value")),
            "leads": 0 if type == "device" else len(scope.leads(sits._expand(ref)[1])),
        }
        if type == "device":
            item["tenant_name"] = tenant_of[obj.id]
        out.append(item)
    return out


@router.get("/leads")
def leads(user: User = Depends(get_user), session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    """线索池：没有推送成任务的机会，得分高的在前。"""
    sits = Situations(session, user)
    return [sits.lead_row(f) for f in sorted(sits.scope.leads(), key=lambda f: (-f.score, f.id))]


@router.get("/agents")
def agents(user: User = Depends(get_user)) -> list[dict[str, Any]]:
    return [
        {
            "id": a.id,
            "name": a.name,
            "layer": a.layer,
            "layer_label": LAYER_LABEL[a.layer],
            "description": a.description,
            "tools": list(a.tools),
        }
        for a in registry.all_agents()
    ]


@router.get("/situations")
def situation(
    world: str,
    id: str,
    default: bool = False,
    turn_id: int | None = None,
    report_type: str | None = None,
    report_subject: int | None = None,
    user: User = Depends(get_user),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return aico_dialog.situation_for(
        session, user, world, id, default, turn_id, report_type=report_type, report_subject=report_subject
    )


class TemplateIn(BaseModel):
    tenant: list[dict[str, Any]]
    site: list[dict[str, Any]]
    device: list[dict[str, Any]]


class ScheduleIn(BaseModel):
    subject_type: str
    subject_id: int
    cadence: str
    hour: int
    weekday: int | None = None


class ReportIn(BaseModel):
    subject_type: str
    subject_id: int


@router.get("/agents/analysis/template")
def default_report_template(user: User = Depends(get_user)) -> dict[str, Any]:
    return analysis.DEFAULT_TEMPLATE


@router.get("/agents/analysis/templates/{tenant_id}")
def report_template(tenant_id: int, user: User = Depends(get_user), session: Session = Depends(get_session)) -> dict[str, Any]:
    return analysis.template_of(session, tenant_id).body


@router.put("/agents/analysis/templates/{tenant_id}")
def save_report_template(
    tenant_id: int, body: TemplateIn, user: User = Depends(get_user), session: Session = Depends(get_session)
) -> dict[str, Any]:
    return Gateway(session).save_report_template(analysis.ID, tenant_id, body.model_dump())


@router.get("/agents/analysis/reports")
def report_list(
    subject_type: str | None = None,
    subject_id: int | None = None,
    user: User = Depends(get_user),
    session: Session = Depends(get_session),
) -> list[dict[str, Any]]:
    Gateway(session).require(analysis.ID, "reports.list")
    return [analysis.report_row(session, row) for row in analysis.list_reports(session, subject_type, subject_id)]


@router.post("/agents/analysis/reports")
def report_now(body: ReportIn, user: User = Depends(get_user), session: Session = Depends(get_session)) -> dict[str, Any]:
    report = Gateway(session).compose_report(analysis.ID, body.subject_type, body.subject_id, "manual")
    return analysis.report_row(session, report)


@router.get("/agents/analysis/reports/{report_id}/file")
def report_file(report_id: int, user: User = Depends(get_user), session: Session = Depends(get_session)) -> Response:
    Gateway(session).require(analysis.ID, "reports.list")
    report = analysis.get_report(session, report_id)
    return Response(
        content=report.pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(report.filename)}"},
    )


@router.get("/agents/analysis/schedules")
def report_schedules(user: User = Depends(get_user), session: Session = Depends(get_session)) -> list[dict[str, Any]]:
    Gateway(session).require(analysis.ID, "reports.schedule")
    return analysis.list_schedules(session)


@router.post("/agents/analysis/schedules")
def report_schedule_create(body: ScheduleIn, user: User = Depends(get_user), session: Session = Depends(get_session)) -> dict[str, Any]:
    return Gateway(session).create_report_schedule(analysis.ID, body.subject_type, body.subject_id, body.cadence, body.hour, body.weekday)


@router.post("/agents/analysis/schedules/{schedule_id}/pause")
def report_schedule_pause(schedule_id: int, user: User = Depends(get_user), session: Session = Depends(get_session)) -> dict[str, Any]:
    return Gateway(session).set_report_schedule(analysis.ID, schedule_id, False)


@router.post("/agents/analysis/schedules/{schedule_id}/resume")
def report_schedule_resume(schedule_id: int, user: User = Depends(get_user), session: Session = Depends(get_session)) -> dict[str, Any]:
    return Gateway(session).set_report_schedule(analysis.ID, schedule_id, True)


@router.post("/agents/analysis/schedules/run")
def report_schedule_run(user: User = Depends(get_user), session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"generated": Gateway(session).run_due_reports(analysis.ID)}


# ---- AICO ----


@router.get("/aico/skills")
def aico_skills_menu(user: User = Depends(get_user)) -> list[dict[str, str]]:
    return aico_skills.slash_catalog()


@router.get("/aico/conversations")
def list_conversations(world: str, user: User = Depends(get_user), session: Session = Depends(get_session)):
    return [aico_dialog.conversation_json(session, c) for c in aico_dialog.conversations(session, user, world)]


@router.post("/aico/conversations")
def new_conversation(body: ConversationIn, user: User = Depends(get_user), session: Session = Depends(get_session)):
    return aico_dialog.conversation_json(session, aico_dialog.create(session, user, body.world))


@router.post("/aico/conversations/{conversation_id}/select")
def select_conversation(conversation_id: int, user: User = Depends(get_user), session: Session = Depends(get_session)):
    return aico_dialog.conversation_json(session, aico_dialog.select_conversation(session, user, conversation_id))


@router.get("/aico/conversations/{conversation_id}/turns")
def conversation_turns(conversation_id: int, user: User = Depends(get_user), session: Session = Depends(get_session)):
    conv = aico_dialog.get_own(session, user, conversation_id)
    sits = Situations(session, user)
    return [aico_dialog.turn_json(sits, conv, t) for t in aico_dialog.turns(session, conv)]


@router.get("/aico/log")
def aico_log(q: str = "", world: str = "", user: User = Depends(get_user), session: Session = Depends(get_session)):
    return aico_dialog.journal(session, user, q, world or None)


@router.post("/aico")
def aico_say(body: AicoIn, user: User = Depends(get_user), session: Session = Depends(get_session)):
    return aico_dialog.say(session, user, body.world, body.subject_id, body.text, body.turn_id)


@router.post("/aico/stream")
def aico_stream(body: AicoIn, request: Request, user: User = Depends(get_user)):
    """边做边把步骤推给界面。最后一条是和 POST /aico 相同的结果。"""
    user_id = user.id
    sessions = request.app.state.sessions

    def generate():
        box: queue.Queue = queue.Queue()

        def on_step(item: dict[str, str]) -> None:
            box.put({"event": "step", "step": item})

        def work() -> None:
            session = sessions()
            try:
                who = session.get(User, user_id)
                out = aico_dialog.say(session, who, body.world, body.subject_id, body.text, body.turn_id, on_step=on_step)
                session.commit()
                box.put({"event": "done", "result": out})
            except ApiError as exc:
                session.rollback()
                box.put({"event": "error", "status": exc.status, "message": exc.detail})
            except Exception:
                session.rollback()
                box.put({"event": "error", "status": 500, "message": "回答失败"})
            finally:
                session.close()
                box.put(None)

        threading.Thread(target=work, daemon=True).start()
        while True:
            item = box.get()
            if item is None:
                break
            yield json.dumps(item, ensure_ascii=False) + "\n"

    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/aico/reset")
def aico_reset(body: AicoResetIn, user: User = Depends(get_user), session: Session = Depends(get_session)):
    return aico_dialog.reset(session, user, body.world, body.subject_id)


# ---- 任务操作 ----


def _task_situation(session: Session, user: User, task) -> dict[str, Any]:
    return aico_dialog.situation_for(session, user, task.flow, task.id)


@router.post("/tasks/{task_id}/start")
def start_task(task_id: int, user: User = Depends(get_user), session: Session = Depends(get_session)):
    return _task_situation(session, user, task_service.start(session, user, task_id))


@router.post("/tasks/{task_id}/approve")
def approve_task(task_id: int, body: ApproveIn | None = None, user: User = Depends(get_user), session: Session = Depends(get_session)):
    task = task_service.approve(session, user, task_id, body.note if body else None, body.site_ids if body else None)
    return _task_situation(session, user, task)


@router.post("/tasks/{task_id}/reject")
def reject_task(task_id: int, body: RejectIn | None = None, user: User = Depends(get_user), session: Session = Depends(get_session)):
    task = task_service.reject(session, user, task_id, body.reason if body else None)
    return _task_situation(session, user, task)


@router.post("/tasks/{task_id}/decide")
def decide_task(task_id: int, body: DecideIn, user: User = Depends(get_user), session: Session = Depends(get_session)):
    task = task_service.decide(session, user, task_id, body.decision, body.note)
    return _task_situation(session, user, task)


# ---- 线索池：转化和搁置由经理决定 ----


@router.post("/leads/{lead_id}/convert")
def convert_lead(lead_id: int, user: User = Depends(get_user), session: Session = Depends(get_session)):
    return _task_situation(session, user, task_service.convert(session, user, lead_id))


@router.post("/leads/{lead_id}/shelve")
def shelve_lead(lead_id: int, user: User = Depends(get_user), session: Session = Depends(get_session)):
    task_service.shelve(session, user, lead_id)
    return {"ok": True}


# ---- 演示控制：任何身份都可以用 ----


@router.get("/demo/events")
def list_demo_events(user: User = Depends(get_user), session: Session = Depends(get_session)):
    return demo_events.list_events(session)


@router.post("/demo/events/{event_id}")
def trigger_demo_event(event_id: str, user: User = Depends(get_user), session: Session = Depends(get_session)):
    try:
        result = demo_events.trigger(session, event_id)
    except ValueError as e:
        raise ApiError(409, str(e))
    if result is None:
        raise ApiError(404, "没有这个模拟事件")
    # 只返回当前用户看得到的任务
    scope = Scope(session, user)
    visible = {t.id for t in scope.tasks()}

    def cards(tasks):
        return [kanban_service.card(scope.world, t) for t in tasks if t.id in visible]

    return {
        "new_tasks": cards(result.new_tasks),
        "merged_tasks": cards(result.merged_tasks),
        "absorbed_tasks": cards(result.absorbed_tasks),
        "leads": len(result.leads),
    }


@router.post("/demo/reset")
def demo_reset(request: Request, user: User = Depends(get_user), session: Session = Depends(get_session)):
    session.close()
    reset_world(request.app.state.engine, request.app.state.sessions)
    return {"ok": True}
