"""分析 Agent：按租户模板生成租户、站点、设备的 PDF 报告（SPEC 第 9.11 节）。

报告、模板和定时任务不是网络事实，不走 `world.apply_action`。
写入仍经网关，调用者必须是本成员。
"""

from __future__ import annotations

import copy
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from fpdf import FPDF
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..services.access import ApiError
from ..services.situation import Situations
from ..world.models import Report, ReportSchedule, ReportTemplate, User
from ..world.query import CRITICALITY_LABEL, KIND_LABEL, ROLE_LABEL, World, yes_no
from .registry import AgentSpec, register

ID = "analysis"
SH = ZoneInfo("Asia/Shanghai")
CAPABILITIES = frozenset({"reports.compose", "reports.list", "reports.template", "reports.schedule"})
KINDS = ("tenant", "site", "device")
SUBJECT_LABEL = {"tenant": "租户", "site": "站点", "device": "设备"}
TRIGGER_LABEL = {"dialogue": "对话", "manual": "手动", "schedule": "定时"}

FIELDS: dict[str, dict[str, str]] = {
    "tenant": {
        "name": "名称",
        "customer": "客户",
        "site_count": "站点数",
        "device_count": "设备数",
        "core_site_count": "核心站点数",
        "below_baseline": "固件低于基线",
        "exposed_mgmt": "管理面暴露",
        "default_credentials": "出厂默认口令",
        "open_risks": "未完成风险",
        "open_values": "未完成价值",
        "leads": "线索",
    },
    "site": {
        "name": "名称",
        "tenant": "所属租户",
        "criticality": "关键性",
        "device_count": "设备数",
        "below_baseline": "固件低于基线",
        "exposed_mgmt": "管理面暴露",
        "default_credentials": "出厂默认口令",
        "open_risks": "未完成风险",
        "open_values": "未完成价值",
        "leads": "线索",
    },
    "device": {
        "name": "名称",
        "site": "所属站点",
        "tenant": "所属租户",
        "kind": "类型",
        "role": "角色",
        "firmware": "固件",
        "baseline_firmware": "基线固件",
        "mgmt_public_access": "管理面暴露在公网",
        "default_credential": "使用出厂默认口令",
        "open_risks": "未完成风险",
        "open_values": "未完成价值",
    },
}

DEFAULT_TEMPLATE: dict[str, list[dict[str, Any]]] = {
    "tenant": [
        {"title": "对象", "fields": ["name", "customer"]},
        {"title": "范围", "fields": ["site_count", "device_count", "core_site_count"]},
        {"title": "运行卫生", "fields": ["below_baseline", "exposed_mgmt", "default_credentials"]},
        {"title": "风险与机会", "fields": ["open_risks", "open_values", "leads"]},
    ],
    "site": [
        {"title": "对象", "fields": ["name", "tenant", "criticality"]},
        {"title": "范围", "fields": ["device_count"]},
        {"title": "运行卫生", "fields": ["below_baseline", "exposed_mgmt", "default_credentials"]},
        {"title": "风险与机会", "fields": ["open_risks", "open_values", "leads"]},
    ],
    "device": [
        {"title": "对象", "fields": ["name", "site", "tenant", "kind", "role"]},
        {"title": "运行卫生", "fields": ["firmware", "baseline_firmware", "mgmt_public_access", "default_credential"]},
        {"title": "风险与机会", "fields": ["open_risks", "open_values"]},
    ],
}

_FONT_CANDIDATES = (
    Path(__file__).with_name("fonts") / "NotoSansSC-Regular.otf",
    Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf"),
)

SPEC = register(
    AgentSpec(
        id=ID,
        name="分析 Agent",
        layer="business",
        description="按租户模板为租户、站点、设备生成报告，保存历史，提供下载，并处理到点的定时生成任务",
        tools=("world.query", "reports.compose", "reports.list", "reports.template", "reports.schedule"),
        order=3,
    )
)

_clock: Callable[[], datetime] | None = None


def use_clock(clock: Callable[[], datetime] | None) -> None:
    """测试换上时钟。传 None 恢复墙上时间。"""
    global _clock
    _clock = clock


def now() -> datetime:
    current = _clock() if _clock is not None else datetime.now(SH)
    if current.tzinfo is None:
        current = current.replace(tzinfo=SH)
    return current.astimezone(SH)


def _stamp(moment: datetime | None = None) -> str:
    return (moment or now()).astimezone(SH).isoformat(timespec="minutes")


def _font() -> Path:
    for path in _FONT_CANDIDATES:
        if path.is_file():
            return path
    raise ApiError(500, "缺少中文字体，无法生成 PDF")


def validate_template(body: Any) -> dict[str, list[dict[str, Any]]]:
    """章节和字段必须落在允许的表里。不能写脚本、HTML，也不能空着。"""
    if not isinstance(body, dict):
        raise ApiError(422, "模板必须按租户、站点、设备三段来写")
    out: dict[str, list[dict[str, Any]]] = {}
    for kind in KINDS:
        sections = body.get(kind)
        if not isinstance(sections, list) or not sections:
            raise ApiError(422, f"{SUBJECT_LABEL[kind]}报告至少要有一个章节")
        cleaned = []
        for section in sections:
            if not isinstance(section, dict):
                raise ApiError(422, "章节格式不对")
            title = section.get("title")
            fields = section.get("fields")
            if not isinstance(title, str) or not title.strip():
                raise ApiError(422, "章节要有标题")
            if "<" in title or "script" in title.lower():
                raise ApiError(422, "章节标题不能包含脚本或 HTML")
            if not isinstance(fields, list) or not fields:
                raise ApiError(422, f"章节「{title}」至少要有一个字段")
            allowed = FIELDS[kind]
            if any(not isinstance(field, str) or field not in allowed for field in fields):
                raise ApiError(422, f"章节「{title}」有不能使用的字段")
            cleaned.append({"title": title.strip(), "fields": list(fields)})
        out[kind] = cleaned
    return out


def ensure_templates(session: Session) -> None:
    """两家租户在没有模板时用同一份内置默认。不记事件。"""
    world = World(session)
    for tenant in world.tenants():
        exists = session.scalars(select(ReportTemplate).where(ReportTemplate.tenant_id == tenant.id)).first()
        if exists is None:
            session.add(ReportTemplate(tenant_id=tenant.id, body=copy.deepcopy(DEFAULT_TEMPLATE)))
    session.flush()


def template_of(session: Session, tenant_id: int) -> ReportTemplate:
    ensure_templates(session)
    row = session.scalars(select(ReportTemplate).where(ReportTemplate.tenant_id == tenant_id)).first()
    if row is None:
        raise ApiError(404, "没有这个租户")
    return row


def save_template(session: Session, tenant_id: int, body: Any) -> dict[str, Any]:
    cleaned = validate_template(body)
    row = template_of(session, tenant_id)
    row.body = cleaned
    session.flush()
    return cleaned


def _owner(world: World, subject_type: str, subject_id: int):
    if subject_type == "tenant":
        tenant = world.tenant(subject_id)
        return tenant, tenant.id if tenant else None
    if subject_type == "site":
        site = world.site(subject_id)
        return site, site.tenant_id if site else None
    device = world.device(subject_id)
    if device is None:
        return None, None
    site = world.site(device.site_id)
    return device, site.tenant_id if site else None


def _hygiene(world: World, devices: list) -> dict[str, str]:
    return {
        "below_baseline": str(sum(world.below_baseline(device) for device in devices)),
        "exposed_mgmt": str(sum(bool(device.mgmt_public_access) for device in devices)),
        "default_credentials": str(sum(bool(device.default_credential) for device in devices)),
    }


def _values(session: Session, subject_type: str, subject_id: int) -> tuple[str, int, dict[str, str]]:
    world = World(session)
    subject, tenant_id = _owner(world, subject_type, subject_id)
    if subject is None or tenant_id is None:
        raise ApiError(404, "没有这个对象")
    tenant = world.tenant(tenant_id)
    user = session.scalars(select(User).order_by(User.id)).first()
    sits = Situations(session, user)
    ref = [{"type": subject_type, "id": subject_id}]
    risks = len(sits.tasks_in(ref, "risk"))
    values = len(sits.tasks_in(ref, "value"))
    if subject_type == "tenant":
        sites = world.sites(subject.id)
        devices = [d for site in sites for d in world.devices(site.id)]
        site_ids = {site.id for site in sites}
        data = {
            "name": subject.name,
            "customer": world.customer(tenant.customer_id).name,
            "site_count": str(len(sites)),
            "device_count": str(len(devices)),
            "core_site_count": str(sum(world.criticality(site) == "core" for site in sites)),
            **_hygiene(world, devices),
            "open_risks": str(risks),
            "open_values": str(values),
            "leads": str(len(sits.scope.leads(site_ids))),
        }
    elif subject_type == "site":
        devices = world.devices(subject.id)
        data = {
            "name": subject.name,
            "tenant": tenant.name,
            "criticality": CRITICALITY_LABEL[world.criticality(subject)],
            "device_count": str(len(devices)),
            **_hygiene(world, devices),
            "open_risks": str(risks),
            "open_values": str(values),
            "leads": str(len(sits.scope.leads({subject.id}))),
        }
    else:
        site = world.site(subject.site_id)
        data = {
            "name": subject.name,
            "site": site.name,
            "tenant": tenant.name,
            "kind": KIND_LABEL[subject.kind],
            "role": ROLE_LABEL[subject.role],
            "firmware": subject.firmware,
            "baseline_firmware": world.baseline(subject),
            "mgmt_public_access": yes_no(subject.mgmt_public_access),
            "default_credential": yes_no(subject.default_credential),
            "open_risks": str(risks),
            "open_values": str(values),
        }
    return subject.name, tenant_id, data


def _render(name: str, sections: list[tuple[str, list[str]]]) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.add_font("cjk", fname=str(_font()))
    pdf.add_page()

    def line(size: int, height: int, text: str) -> None:
        pdf.set_font("cjk", size=size)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, height, text)

    line(18, 12, f"{name}报告")
    for title, lines in sections:
        if title:
            pdf.ln(2)
            line(14, 10, title)
        for item in lines:
            line(12, 8, item)
    return bytes(pdf.output())


def fact_sheet(session: Session, subject_type: str, subject_id: int) -> str:
    """模板章节，加上按当前事实填好的「中文名：值」。"""
    name, tenant_id, data = _values(session, subject_type, subject_id)
    template = template_of(session, tenant_id)
    labels = FIELDS[subject_type]
    lines = [name]
    for section in template.body[subject_type]:
        lines.append(section["title"])
        lines.extend(f"{labels[field]}：{data[field]}" for field in section["fields"])
    return "\n".join(lines)


def compose(session: Session, subject_type: str, subject_id: int, trigger: str, body: str | None = None) -> Report:
    if subject_type not in KINDS or trigger not in TRIGGER_LABEL:
        raise ApiError(422, "报告只覆盖租户、站点和设备")
    name, tenant_id, data = _values(session, subject_type, subject_id)
    template = template_of(session, tenant_id)
    sections = []
    labels = FIELDS[subject_type]
    for section in template.body[subject_type]:
        sections.append((section["title"], [f"{labels[field]}：{data[field]}" for field in section["fields"]]))
    if body:
        sections = [("", [line.strip() for line in body.splitlines() if line.strip()])]
    moment = now()
    filename = f"{name}-{moment.strftime('%Y-%m-%d')}.pdf".replace("/", "-")
    report = Report(
        subject_type=subject_type,
        subject_id=subject_id,
        subject_name=name,
        tenant_id=tenant_id,
        trigger=trigger,
        filename=filename,
        pdf=_render(name, sections),
        created_at=moment.astimezone(ZoneInfo("UTC")).replace(tzinfo=None),
    )
    session.add(report)
    session.flush()
    return report


def live_name(world: World, report: Report) -> str:
    subject, _ = _owner(world, report.subject_type, report.subject_id)
    return subject.name if subject is not None else "（已不存在）"


def list_reports(session: Session, subject_type: str | None = None, subject_id: int | None = None) -> list[Report]:
    q = select(Report).order_by(Report.id.desc())
    if subject_type:
        if subject_type not in KINDS:
            raise ApiError(422, "报告只覆盖租户、站点和设备")
        q = q.where(Report.subject_type == subject_type)
    if subject_id is not None:
        q = q.where(Report.subject_id == subject_id)
    return list(session.scalars(q))


def report_row(session: Session, report: Report) -> dict[str, Any]:
    world = World(session)
    tenant = world.tenant(report.tenant_id)
    return {
        "id": report.id,
        "subject_type": report.subject_type,
        "subject_id": report.subject_id,
        "subject_name": live_name(world, report),
        "tenant_name": tenant.name if tenant else "（已不存在）",
        "trigger": report.trigger,
        "trigger_label": TRIGGER_LABEL[report.trigger],
        "filename": report.filename,
        "created_at": report.created_at.isoformat() if report.created_at else "",
    }


def get_report(session: Session, report_id: int) -> Report:
    report = session.get(Report, report_id)
    if report is None:
        raise ApiError(404, "没有这份报告")
    return report


def _next_slot(cadence: str, hour: int, weekday: int | None, after: datetime) -> datetime:
    local = after.astimezone(SH).replace(minute=0, second=0, microsecond=0)
    if cadence == "daily":
        candidate = local.replace(hour=hour)
        if candidate <= after.astimezone(SH):
            candidate += timedelta(days=1)
        return candidate
    target = (weekday or 1) - 1
    candidate = local.replace(hour=hour)
    delta = (target - candidate.weekday()) % 7
    candidate += timedelta(days=delta)
    if candidate <= after.astimezone(SH):
        candidate += timedelta(days=7)
    return candidate


def _schedule_json(row: ReportSchedule) -> dict[str, Any]:
    return {
        "id": row.id,
        "subject_type": row.subject_type,
        "subject_id": row.subject_id,
        "cadence": row.cadence,
        "hour": row.hour,
        "weekday": row.weekday,
        "enabled": row.enabled,
        "next_run_at": row.next_run_at,
        "last_run_at": row.last_run_at,
        "last_report_id": row.last_report_id,
    }


def list_schedules(session: Session) -> list[dict[str, Any]]:
    rows = session.scalars(select(ReportSchedule).order_by(ReportSchedule.id)).all()
    return [_schedule_json(row) for row in rows]


def create_schedule(session: Session, subject_type: str, subject_id: int, cadence: str, hour: int, weekday: int | None) -> dict[str, Any]:
    if subject_type not in KINDS:
        raise ApiError(422, "报告只覆盖租户、站点和设备")
    if cadence not in ("daily", "weekly") or not isinstance(hour, int) or hour < 0 or hour > 23:
        raise ApiError(422, "定时要写每天或每周，以及 0 到 23 点")
    if cadence == "weekly" and weekday not in range(1, 8):
        raise ApiError(422, "每周要写周几，周一是 1")
    subject, _ = _owner(World(session), subject_type, subject_id)
    if subject is None:
        raise ApiError(404, "没有这个对象")
    exists = session.scalars(
        select(ReportSchedule).where(ReportSchedule.subject_type == subject_type, ReportSchedule.subject_id == subject_id)
    ).first()
    if exists is not None:
        raise ApiError(409, "这个主体已经有一条定时任务")
    row = ReportSchedule(
        subject_type=subject_type,
        subject_id=subject_id,
        cadence=cadence,
        hour=hour,
        weekday=weekday if cadence == "weekly" else None,
        enabled=True,
        next_run_at=_stamp(_next_slot(cadence, hour, weekday, now())),
    )
    session.add(row)
    session.flush()
    return _schedule_json(row)


def set_schedule_enabled(session: Session, schedule_id: int, enabled: bool) -> dict[str, Any]:
    row = session.get(ReportSchedule, schedule_id)
    if row is None:
        raise ApiError(404, "没有这条定时任务")
    row.enabled = enabled
    if enabled:
        row.next_run_at = _stamp(_next_slot(row.cadence, row.hour, row.weekday, now()))
    session.flush()
    return _schedule_json(row)


def due_schedules(session: Session) -> list[ReportSchedule]:
    moment = _stamp(now())
    rows = session.scalars(select(ReportSchedule).where(ReportSchedule.enabled.is_(True)).order_by(ReportSchedule.id)).all()
    return [row for row in rows if row.next_run_at <= moment]


def mark_ran(session: Session, row: ReportSchedule, report_id: int) -> None:
    moment = now()
    row.last_run_at = _stamp(moment)
    row.last_report_id = report_id
    row.next_run_at = _stamp(_next_slot(row.cadence, row.hour, row.weekday, moment))
    session.flush()


_STOP = (
    "生成一份",
    "出一份",
    "已生成",
    "一份",
    "生成",
    "报告",
    "给出",
    "历史",
    "以前",
    "定时",
    "一下",
    "看看",
    "pdf",
    "PDF",
    "给",
    "出",
    "的",
    "请",
    "帮我",
)


def residue(text: str, names: list[str]) -> str:
    """去掉报告用语和已经点到的对象名，剩下的中文就当不认识的名字。"""
    cleaned = text
    for word in _STOP:
        cleaned = cleaned.replace(word, "")
    for name in sorted(names, key=len, reverse=True):
        cleaned = cleaned.replace(name, "")
    return re.sub(r"[A-Za-z0-9\s，。！？、：:]", "", cleaned)


def named_objects(world: World, text: str, kind: str) -> list:
    if kind == "tenant":
        return [item for item in world.tenants() if item.name and item.name in text]
    if kind == "site":
        return [item for item in world.sites() if item.name and item.name in text]
    return [item for item in world.devices() if item.name and item.name in text]


def resolve_subject(sits: Situations, text: str, world: str, subject: Any) -> dict[str, Any]:
    """点名优先：唯一租户，然后站点，然后设备。没有点名就用当前页。"""
    view = sits.scope.world
    names = [item.name for item in view.tenants() + view.sites() + view.devices()]
    if len(re.findall(r"[\u4e00-\u9fff]", residue(text, names))) >= 2:
        return {"mode": "decline"}
    for kind in KINDS:
        found = named_objects(view, text, kind)
        if len(found) == 1:
            return {"mode": "one", "type": kind, "id": found[0].id, "name": found[0].name}
        if len(found) > 1:
            return {"mode": "many", "options": [(kind, item.id, item.name) for item in found]}
    if world in KINDS and subject is not None:
        return {"mode": "one", "type": world, "id": subject.id, "name": subject.name}
    return {"mode": "clarify"}
