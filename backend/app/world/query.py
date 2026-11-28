"""`world.query`：对语义世界的只读视图。Agent 和界面都通过它读世界。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Customer, Device, DeviceModel, Finding, Link, Partner, Site, Task, Tenant, User

KIND_LABEL = {"firewall": "防火墙", "switch": "交换机", "ac": "无线控制器", "ap": "AP"}
ROLE_LABEL = {"edge": "出口", "core": "核心", "access": "接入", "controller": "控制器"}
WIFI_LABEL = {"wifi5": "Wi-Fi 5", "wifi6": "Wi-Fi 6", None: "无"}
CATEGORY_LABEL = {"security": "安全", "availability": "可用性", "version": "版本"}
CATEGORY_ORDER = {"security": 0, "availability": 1, "version": 2, None: 3}
LEVEL_LABEL = {"high": "高", "medium": "中", "low": "低"}
LEVEL_ORDER = {"high": 0, "medium": 1, "low": 2, None: 3}
SCOPE_LABEL = {"point": "点状", "pattern": "模式"}
TEMPLATE_LABEL = {
    "hq": "总部型",
    "regional": "区域型",
    "branch": "分支型",
    "dc": "总部数据中心",
    "rdc": "区域配送中心",
    "flagship": "旗舰店",
    "store": "标准门店",
    "community": "社区店",
}
CRITICALITY_LABEL = {"core": "核心", "important": "重要", "general": "一般"}
CRITICALITY_ORDER = {"general": 0, "important": 1, "core": 2}
BAND_LABEL = {"large": "大", "medium": "中", "small": "小"}
SEVERITY_LABEL = {"critical": "严重", "major": "较重", "minor": "一般"}

# 站点 BIA 四因子的权重（VIBE 3.5 节）
BIA_WEIGHTS = (("biz_level", 0.35), ("outage_radius", 0.25), ("compliance", 0.20), ("redundancy", 0.20))
CONTROLLER_MIN_RADIUS = 0.5  # 无线控制器不在转发路径上，但它故障时全站 Wi-Fi 受影响
PATTERN_SITES = 3  # 一条定义覆盖不少于这么多个站点时，合成模式任务

# 定级矩阵（VIBE 9.6 节）：严重度档 × 影响面档 -> 等级
LEVEL_MATRIX = {
    "critical": {"large": "high", "medium": "high", "small": "medium"},
    "major": {"large": "high", "medium": "medium", "small": "low"},
    "minor": {"large": "medium", "medium": "low", "small": "low"},
}


def severity_band(severity: int) -> str:
    return "critical" if severity >= 90 else "major" if severity >= 70 else "minor"


def impact_band(impact: float) -> str:
    return "large" if impact >= 0.6 else "medium" if impact >= 0.3 else "small"


def num(v: float) -> str:
    """去掉多余的 0：94.0 -> 94，80.5 -> 80.5。"""
    return f"{v:g}"
STATUS_LABEL = {"open": "待处理", "processing": "处理中", "done": "已完成"}


def version_tuple(v: str) -> tuple[int, ...]:
    """固件版本是点分数字，按数字段逐段比较。"""
    return tuple(int(p) for p in v.split("."))


def yes_no(v: bool) -> str:
    return "是" if v else "否"


class World:
    def __init__(self, session: Session):
        self.s = session

    # ---- 对象 ----
    def tenants(self) -> list[Tenant]:
        return list(self.s.scalars(select(Tenant).order_by(Tenant.id)))

    def tenant(self, tenant_id: int) -> Tenant | None:
        return self.s.get(Tenant, tenant_id)

    def customer(self, customer_id: int) -> Customer | None:
        return self.s.get(Customer, customer_id)

    def partner(self, partner_id: int) -> Partner | None:
        return self.s.get(Partner, partner_id)

    def sites(self, tenant_id: int | None = None) -> list[Site]:
        q = select(Site).order_by(Site.id)
        if tenant_id is not None:
            q = q.where(Site.tenant_id == tenant_id)
        return list(self.s.scalars(q))

    def site(self, site_id: int) -> Site | None:
        return self.s.get(Site, site_id)

    def devices(self, site_id: int | None = None) -> list[Device]:
        q = select(Device).order_by(Device.id)
        if site_id is not None:
            q = q.where(Device.site_id == site_id)
        return list(self.s.scalars(q))

    def device(self, device_id: int) -> Device | None:
        return self.s.get(Device, device_id)

    def device_by_name(self, name: str) -> Device | None:
        return self.s.scalars(select(Device).where(Device.name == name)).first()

    def baseline(self, device: Device) -> str:
        return self.s.get(DeviceModel, device.model).baseline_firmware

    def below_baseline(self, device: Device) -> bool:
        return version_tuple(device.firmware) < version_tuple(self.baseline(device))

    def users(self) -> list[User]:
        return list(self.s.scalars(select(User).order_by(User.id)))

    # ---- 关系 ----
    def links(self, site_id: int | None = None) -> list[Link]:
        q = select(Link).order_by(Link.id)
        if site_id is not None:
            q = q.where(Link.site_id == site_id)
        return list(self.s.scalars(q))

    def link(self, link_id: int) -> Link | None:
        return self.s.get(Link, link_id)

    def uplinks(self, device_id: int) -> list[Link]:
        """设备作为下游的链路。"""
        return list(self.s.scalars(select(Link).where(Link.downstream_device_id == device_id).order_by(Link.id)))

    def downlinks(self, device_id: int) -> list[Link]:
        """设备作为上游的链路。"""
        return list(self.s.scalars(select(Link).where(Link.upstream_device_id == device_id).order_by(Link.id)))

    def downstream(self, device_id: int) -> tuple[list[Device], list[Link]]:
        """沿链路向下能到达的全部设备，以及经过的链路。"""
        devices: list[Device] = []
        links: list[Link] = []
        seen = {device_id}
        queue = [device_id]
        while queue:
            current = queue.pop(0)
            for link in self.downlinks(current):
                links.append(link)
                if link.downstream_device_id not in seen:
                    seen.add(link.downstream_device_id)
                    devices.append(self.device(link.downstream_device_id))
                    queue.append(link.downstream_device_id)
        return devices, links

    def link_label(self, link: Link) -> str:
        down = self.device(link.downstream_device_id)
        up = self.device(link.upstream_device_id)
        return f"{down.name}:{link.downstream_port} → {up.name}:{link.upstream_port}"

    # ---- 事态与任务 ----
    def findings(self, status: str | None = None) -> list[Finding]:
        q = select(Finding).order_by(Finding.id)
        if status:
            q = q.where(Finding.status == status)
        return list(self.s.scalars(q))

    def finding(self, finding_id: int) -> Finding | None:
        return self.s.get(Finding, finding_id)

    def tasks(self) -> list[Task]:
        return list(self.s.scalars(select(Task).order_by(Task.id)))

    def task(self, task_id: int) -> Task | None:
        return self.s.get(Task, task_id)

    def members(self, task: Task, active_only: bool = False) -> list[Finding]:
        """任务的成员事态，按风险分从高到低。"""
        q = select(Finding).where(Finding.task_id == task.id)
        if active_only:
            q = q.where(Finding.status == "active")
        return sorted(self.s.scalars(q), key=lambda f: (-(f.score or 0), f.id))

    def leads(self) -> list[Finding]:
        """线索：成立但没有推送成任务的价值事态。"""
        return [f for f in self.findings("active") if f.task_id is None]

    def subject_name(self, object_type: str, object_id: int) -> str:
        model = {"device": Device, "site": Site, "tenant": Tenant}[object_type]
        return self.s.get(model, object_id).name

    # ---- 评估用的读数（SPEC 第 6.2 节） ----
    def bia(self, site: Site) -> float:
        return round(sum(getattr(site, field) * weight for field, weight in BIA_WEIGHTS), 4)

    def criticality(self, site: Site) -> str:
        score = self.bia(site)
        return "core" if score >= 80 else "important" if score >= 50 else "general"

    def radius(self, device: Device) -> float:
        """设备影响半径：它出问题时，站点里多大比例的设备跟着受影响。"""
        reach = 1 + len(self.downstream(device.id)[0])
        value = reach / len(self.devices(device.site_id))
        if device.kind == "ac":
            value = max(value, CONTROLLER_MIN_RADIUS)
        return round(value, 4)

    def impact(self, device: Device) -> float:
        """影响面 = 站点 BIA 得分 ÷ 100 × 设备影响半径。取 4 位小数，避免分档线上的浮点误差。"""
        return round(self.bia(self.site(device.site_id)) / 100 * self.radius(device), 4)

    def stages(self, task: Task, disruptive: bool) -> list[list[dict]]:
        """任务的批次，按建议顺序分成阶段。每个站点的成员是一批。

        动作会中断业务：按站点关键性从低到高，同一档关键性是一个阶段。
        动作不中断业务：只有一个阶段，按风险分从高到低。
        """
        by_site: dict[int, list[Finding]] = {}
        for f in self.members(task):
            by_site.setdefault(f.site_id, []).append(f)
        batches = []
        for site_id, findings in by_site.items():
            site = self.site(site_id)
            batches.append(
                {
                    "site": site,
                    "criticality": self.criticality(site),
                    "bia": self.bia(site),
                    "findings": findings,
                    "pending": any(f.status == "active" for f in findings),
                    "score": max(f.score or 0 for f in findings),
                }
            )
        if not disruptive:
            return [sorted(batches, key=lambda b: (-b["score"], b["site"].id))] if batches else []
        batches.sort(key=lambda b: (b["bia"], b["site"].id))
        stages: list[list[dict]] = []
        for b in batches:
            if stages and stages[-1][0]["criticality"] == b["criticality"]:
                stages[-1].append(b)
            else:
                stages.append([b])
        return stages

    def next_batch(self, task: Task, disruptive: bool) -> list[int]:
        """建议顺序里的下一批：第一个还有未完成站点的阶段里，全部未完成的站点。"""
        for stage in self.stages(task, disruptive):
            pending = [b["site"].id for b in stage if b["pending"]]
            if pending:
                return pending
        return []
