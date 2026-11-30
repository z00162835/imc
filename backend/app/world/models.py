"""语义世界的表（SPEC 第 4 节）。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


# ---- 对象与关系（4.1） ----


class Partner(Base):
    __tablename__ = "partner"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    # 伙伴的导向档案：机会类型 -> 匹配分（1-5）。只对伙伴用户可见，不影响风险评估
    orientation: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Customer(Base):
    __tablename__ = "customer"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partner.id"))


class User(Base):
    __tablename__ = "user"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    org_type: Mapped[str] = mapped_column(String)  # partner：原型里的用户都是服务商一侧的角色
    org_id: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)  # engineer | manager：经理另外负责线索池


class Tenant(Base):
    __tablename__ = "tenant"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"))


class Site(Base):
    __tablename__ = "site"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenant.id"))
    template: Mapped[str] = mapped_column(String)  # hq | regional | branch | dc | rdc | flagship | store | community
    # 站点业务画像的四个 BIA 因子，各取 100 / 70 / 40 / 0
    biz_level: Mapped[int] = mapped_column(Integer)  # 业务承载等级
    outage_radius: Mapped[int] = mapped_column(Integer)  # 故障影响半径
    compliance: Mapped[int] = mapped_column(Integer)  # 监管与合规属性
    redundancy: Mapped[int] = mapped_column(Integer)  # 冗余角色


class DeviceModel(Base):
    __tablename__ = "device_model"
    model: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String)
    baseline_firmware: Mapped[str] = mapped_column(String)


class Device(Base):
    __tablename__ = "device"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("site.id"))
    kind: Mapped[str] = mapped_column(String)  # firewall | switch | ac | ap
    role: Mapped[str] = mapped_column(String)  # edge | core | access | controller
    model: Mapped[str] = mapped_column(ForeignKey("device_model.model"))
    firmware: Mapped[str] = mapped_column(String)
    wifi_standard: Mapped[str | None] = mapped_column(String, nullable=True)  # wifi5 | wifi6
    mgmt_public_access: Mapped[bool] = mapped_column(Boolean, default=False)
    default_credential: Mapped[bool] = mapped_column(Boolean, default=False)


class Link(Base):
    """方向从下游设备指向更靠近出口的上游设备。"""

    __tablename__ = "link"
    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("site.id"))
    upstream_device_id: Mapped[int] = mapped_column(ForeignKey("device.id"))
    upstream_port: Mapped[str] = mapped_column(String)
    downstream_device_id: Mapped[int] = mapped_column(ForeignKey("device.id"))
    downstream_port: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)  # up | down


# ---- 事态、任务、事件、对话（4.2） ----


class Finding(Base):
    __tablename__ = "finding"
    id: Mapped[int] = mapped_column(primary_key=True)
    definition_id: Mapped[str] = mapped_column(String)
    object_type: Mapped[str] = mapped_column(String)  # device | site
    object_id: Mapped[int] = mapped_column(Integer)
    site_id: Mapped[int] = mapped_column(ForeignKey("site.id"))  # 对象所在的站点
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 所属任务；线索没有任务
    impact: Mapped[float | None] = mapped_column(Float, nullable=True)  # 影响面，风险事态才有
    score: Mapped[float | None] = mapped_column(Float, nullable=True)  # 风险事态是风险分；价值事态是这个站点单独算的商机得分
    level: Mapped[str | None] = mapped_column(String, nullable=True)  # high | medium | low
    scoring: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # 评分时用到的各项，用来写出算式
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON)
    found_by: Mapped[str] = mapped_column(String)
    evaluated_by: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="active")  # active | resolved | decided
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Task(Base):
    __tablename__ = "task"
    id: Mapped[int] = mapped_column(primary_key=True)
    definition_id: Mapped[str] = mapped_column(String)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenant.id"))
    flow: Mapped[str] = mapped_column(String)  # risk | value
    scope: Mapped[str] = mapped_column(String)  # point（主体是站点）| pattern（主体是租户）
    category: Mapped[str | None] = mapped_column(String, nullable=True)  # security | availability | version
    level: Mapped[str | None] = mapped_column(String, nullable=True)  # 成员里最高的等级：high | medium | low
    score: Mapped[float | None] = mapped_column(Float, nullable=True)  # 风险任务：成员里最高的风险分；价值任务：商机得分
    grade: Mapped[str | None] = mapped_column(String, nullable=True)  # 价值任务的分级：A | B
    scoring: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # 价值任务：商机得分的四项
    title: Mapped[str] = mapped_column(String)
    goal: Mapped[str] = mapped_column(String)
    subject_type: Mapped[str] = mapped_column(String)  # site | tenant
    subject_id: Mapped[int] = mapped_column(Integer)
    proposed_action: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)  # { label }
    status: Mapped[str] = mapped_column(String, default="open")  # open | processing | done
    resolution: Mapped[str | None] = mapped_column(String, nullable=True)  # verified | adopted | dismissed | merged
    merged_into: Mapped[int | None] = mapped_column(Integer, nullable=True)
    assignee_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_sites: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)  # 这次审核通过的站点批次
    reject_count: Mapped[int] = mapped_column(Integer, default=0)
    last_reject_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Event(Base):
    __tablename__ = "event"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor_type: Mapped[str] = mapped_column(String)  # agent | user
    actor_id: Mapped[str] = mapped_column(String)
    step: Mapped[str] = mapped_column(String)
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Conversation(Base):
    __tablename__ = "conversation"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"))
    world: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String, default="新对话")
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Turn(Base):
    __tablename__ = "turn"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversation.id"))
    subject_type: Mapped[str] = mapped_column(String)
    subject_id: Mapped[str | None] = mapped_column(String, nullable=True)  # Kanban 为空
    text: Mapped[str] = mapped_column(Text)
    reply: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String)  # focus | answer | out_of_scope | decline | clarify | unrecognized | reset
    focus: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # 这一轮是怎么得出的：理解和措辞各走的哪条路径、材料的指纹、模型写的文字（SPEC 第 9.6 节）
    composed: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ReportTemplate(Base):
    """租户的报告模板。站点报告和设备报告用所属租户的这份。"""

    __tablename__ = "report_template"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenant.id"), unique=True)
    body: Mapped[dict[str, Any]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Report(Base):
    """分析 Agent 生成并保存的 PDF。再生成一份不覆盖上一份。"""

    __tablename__ = "report"
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_type: Mapped[str] = mapped_column(String)  # tenant | site | device
    subject_id: Mapped[int] = mapped_column(Integer)
    subject_name: Mapped[str] = mapped_column(String)
    tenant_id: Mapped[int] = mapped_column(Integer)
    trigger: Mapped[str] = mapped_column(String)  # dialogue | manual | schedule
    filename: Mapped[str] = mapped_column(String)
    pdf: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ReportSchedule(Base):
    """一个主体最多一条定时生成任务。"""

    __tablename__ = "report_schedule"
    id: Mapped[int] = mapped_column(primary_key=True)
    subject_type: Mapped[str] = mapped_column(String)
    subject_id: Mapped[int] = mapped_column(Integer)
    cadence: Mapped[str] = mapped_column(String)  # daily | weekly
    hour: Mapped[int] = mapped_column(Integer)
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 周一为 1
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[str] = mapped_column(String)
    last_run_at: Mapped[str | None] = mapped_column(String, nullable=True)
    last_report_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
