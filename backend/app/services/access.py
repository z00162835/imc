"""身份与可见性（SPEC 第 4.3 节）。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import definitions
from ..world.models import Customer, Device, Finding, Site, Task, Tenant, User
from ..world.query import World


class ApiError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def is_manager(user: User) -> bool:
    """经理负责线索池：决定线索转化还是搁置。"""
    return user.role == "manager"


def org_name(session: Session, user: User) -> str:
    world = World(session)
    return world.partner(user.org_id).name


class Scope:
    """当前用户能看到的租户、站点、设备、任务和线索。"""

    def __init__(self, session: Session, user: User):
        self.session = session
        self.user = user
        self.world = World(session)
        # 原型里的用户都是服务商一侧的角色：看得到本伙伴所服务客户的全部对象
        customers = select(Customer.id).where(Customer.partner_id == user.org_id)
        self.tenant_ids = set(session.scalars(select(Tenant.id).where(Tenant.customer_id.in_(customers))))
        self.site_ids = set(session.scalars(select(Site.id).where(Site.tenant_id.in_(self.tenant_ids))))

    def tenants(self) -> list[Tenant]:
        return [t for t in self.world.tenants() if t.id in self.tenant_ids]

    def sites(self, tenant_id: int | None = None) -> list[Site]:
        return [s for s in self.world.sites(tenant_id) if s.id in self.site_ids]

    def devices(self, site_id: int | None = None) -> list[Device]:
        return [d for d in self.world.devices(site_id) if d.site_id in self.site_ids]

    def _visible(self, task: Task) -> bool:
        return task.tenant_id in self.tenant_ids

    def tasks(self) -> list[Task]:
        return [t for t in self.world.tasks() if self._visible(t)]

    def task(self, task_id: int) -> Task:
        task = self.world.task(task_id)
        if task is None or not self._visible(task):
            raise ApiError(404, "任务不存在")
        return task

    def findings(self) -> list[Finding]:
        """还成立的事态。"""
        return [f for f in self.world.findings("active") if f.site_id in self.site_ids]

    def leads(self, site_ids: set[int] | None = None) -> list[Finding]:
        """线索池：成立但没有推送成任务的机会。"""
        ids = self.site_ids if site_ids is None else site_ids & self.site_ids
        return [f for f in self.world.leads() if f.site_id in ids]

    def value_finding(self, finding_id: int) -> Finding:
        """按 id 取一条价值事态（线索或曾经的线索）。不可见或不存在返回 404。"""
        f = self.world.finding(finding_id)
        if f is None or f.site_id not in self.site_ids or definitions.get(f.definition_id).flow != "value":
            raise ApiError(404, "线索不存在")
        return f
