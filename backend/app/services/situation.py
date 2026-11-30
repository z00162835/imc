"""六个世界的默认事态，以及按焦点重算（SPEC 第 8、9 节）。

事态每次都按当前的世界事实算出，不保存。焦点只提供意图、参数和指代范围。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import definitions
from ..definitions import glossary
from ..agents import registry
from ..agents.registry import LAYER_LABEL, AgentSpec
from ..world.models import Device, Event, Finding, Link, Site, Task, Tenant, User
from ..world.query import (
    BAND_LABEL,
    CATEGORY_LABEL,
    CRITICALITY_LABEL,
    KIND_LABEL,
    LEVEL_LABEL,
    ROLE_LABEL,
    SCOPE_LABEL,
    SEVERITY_LABEL,
    STATUS_LABEL,
    TEMPLATE_LABEL,
    WIFI_LABEL,
    num,
    yes_no,
)
from .access import ApiError, Scope, is_manager
from .kanban import sort_tasks, task_sites

WORLDS = ("risk", "value", "lead", "tenant", "site", "device", "agent")
SUBJECT_TYPE = {"risk": "task", "value": "task", "lead": "lead", "tenant": "tenant", "site": "site", "device": "device", "agent": "agent"}
RESOLUTION_LABEL = {"verified": "已验证", "adopted": "已采纳", "dismissed": "不采纳", "merged": "已并入"}
MEMBER_STATUS = {"active": "仍成立", "resolved": "已验证", "decided": "已决定"}
EVALUATOR = {"risk": "risk", "value": "value"}
DIRECTION_LABEL = {"up": "上联", "down": "下联", "both": "链路"}

Ref = dict[str, Any]


def emph(fact_keys=(), node_ids=(), edge_ids=(), item_ids=()) -> dict[str, list]:
    return {
        "fact_keys": list(dict.fromkeys(fact_keys)),
        "node_ids": list(dict.fromkeys(node_ids)),
        "edge_ids": list(dict.fromkeys(edge_ids)),
        "item_ids": list(dict.fromkeys(item_ids)),
    }


def fact(key: str, label: str, value: Any) -> dict[str, Any]:
    return {"key": key, "label": label, "value": str(value)}


def unique(items: list) -> list:
    seen, out = set(), []
    for item in items:
        if item.id not in seen:
            seen.add(item.id)
            out.append(item)
    return out


class Situations:
    def __init__(self, session: Session, user: User):
        self.s = session
        self.user = user
        self.scope = Scope(session, user)
        self.w = self.scope.world

    # ------------------------------------------------------------------
    # 主体
    # ------------------------------------------------------------------
    def load(self, world: str, sid: Any) -> Any:
        """取出主体。不可见或不存在返回 404。"""
        if world not in WORLDS:
            raise ApiError(404, "没有这个世界")
        if world == "agent":
            spec = registry.get(str(sid))
            if spec is None:
                raise ApiError(404, "成员不存在")
            return spec
        try:
            oid = int(sid)
        except (TypeError, ValueError):
            raise ApiError(404, "对象不存在")
        if world in ("risk", "value"):
            task = self.scope.task(oid)
            if task.flow != world:
                raise ApiError(404, "任务不存在")
            return task
        if world == "lead":
            # 线索池里的一条线索；转化、搁置或被归并吸收后就不在了
            finding = self.scope.value_finding(oid)
            if finding.status != "active" or finding.task_id is not None:
                raise ApiError(404, "这条线索已经不在线索池里")
            return finding
        if world == "tenant":
            obj = self.w.tenant(oid)
            ok = obj is not None and obj.id in self.scope.tenant_ids
        elif world == "site":
            obj = self.w.site(oid)
            ok = obj is not None and obj.id in self.scope.site_ids
        else:
            obj = self.w.device(oid)
            ok = obj is not None and obj.site_id in self.scope.site_ids
        if not ok:
            raise ApiError(404, "对象不存在")
        return obj

    def subject_refs(self, world: str, subject: Any) -> list[Ref]:
        """主体本身作为指代范围时的对象引用。

        风险任务的指代范围是它的成员设备，价值任务是它的成员站点；
        还成立的成员优先，都不成立了就取全部成员。
        """
        if world == "lead":
            return [{"type": "site", "id": subject.site_id}]
        if world not in ("risk", "value"):
            return [{"type": world, "id": subject.id}]
        members = self.w.members(subject, active_only=True) or self.w.members(subject)
        if not members:
            return [{"type": subject.subject_type, "id": subject.subject_id}]
        if subject.flow == "risk":
            return [{"type": "device", "id": f.object_id} for f in members]
        return [{"type": "site", "id": i} for i in dict.fromkeys(f.site_id for f in members)]

    def member_refs(self, task: Task, site_id: int) -> list[Ref]:
        """在任务里点名一个站点时的指代范围：风险任务是这个站点里的成员设备，价值任务是站点本身。"""
        if task.flow == "value":
            return [{"type": "site", "id": site_id}]
        members = [f for f in self.w.members(task) if f.site_id == site_id]
        return [{"type": "device", "id": f.object_id} for f in members]

    def task_site_list(self, task: Task) -> list[Site]:
        return [self.w.site(i) for i in task_sites(self.w, task)]

    def subject_title(self, subject_type: str, subject_id: Any) -> str:
        if subject_type == "kanban":
            return "工作台"
        if subject_type == "agent":
            return registry.name_of(str(subject_id))
        model = {"task": Task, "tenant": Tenant, "site": Site, "device": Device, "lead": Finding}[subject_type]
        obj = self.s.get(model, int(subject_id))
        if obj is None:
            return "（已不存在）"
        if subject_type == "lead":
            return self.lead_title(obj)
        if subject_type == "task":
            return f"{obj.title} · {self.w.subject_name(obj.subject_type, obj.subject_id)}"
        return obj.name

    # ------------------------------------------------------------------
    # 条目
    # ------------------------------------------------------------------
    def dev_item(self, d: Device) -> dict[str, Any]:
        return {
            "id": f"device:{d.id}",
            "label": d.name,
            "detail": f"{ROLE_LABEL[d.role]}{KIND_LABEL[d.kind]} · {d.model} · 固件 {d.firmware}",
            "link": {"world": "device", "id": d.id},
        }

    def link_item(self, l: Link) -> dict[str, Any]:
        return {
            "id": f"link:{l.id}",
            "label": self.w.link_label(l),
            "detail": "正常" if l.status == "up" else "故障",
            "link": None,
        }

    def extent(self, t: Task) -> str:
        """任务的范围：几个站点、几台设备。"""
        members = self.w.members(t)
        sites = len(task_sites(self.w, t))
        if t.flow == "value" or not members:
            return f"{SCOPE_LABEL[t.scope]} · {sites} 个站点"
        return f"{SCOPE_LABEL[t.scope]} · {sites} 个站点 {len(members)} 台设备"

    def task_item(self, t: Task) -> dict[str, Any]:
        if t.flow == "risk":
            kind = f"{CATEGORY_LABEL[t.category]}风险 · 等级{LEVEL_LABEL[t.level]}"
        else:
            kind = f"价值机会 · {t.grade} 级"
        kind = f"{kind} · {self.extent(t)}"
        return {
            "id": f"task:{t.id}",
            "label": f"{t.title} · {self.w.subject_name(t.subject_type, t.subject_id)}",
            "detail": f"{kind} · {STATUS_LABEL[t.status]}",
            "link": {"world": t.flow, "id": t.id},
        }

    def site_item(self, s: Site) -> dict[str, Any]:
        risks = len(self.tasks_in([{"type": "site", "id": s.id}], "risk"))
        return {
            "id": f"site:{s.id}",
            "label": s.name,
            "detail": f"{CRITICALITY_LABEL[self.w.criticality(s)]}站点 · {len(self.scope.devices(s.id))} 台设备 · {risks} 条未完成风险",
            "link": {"world": "site", "id": s.id},
        }

    def tenant_item(self, t: Tenant) -> dict[str, Any]:
        return {
            "id": f"tenant:{t.id}",
            "label": t.name,
            "detail": f"{len(self.scope.sites(t.id))} 个站点",
            "link": {"world": "tenant", "id": t.id},
        }

    def lead_title(self, f: Finding) -> str:
        return f"{definitions.get(f.definition_id).name} · {self.w.site(f.site_id).name}"

    def lead_item(self, f: Finding) -> dict[str, Any]:
        return {
            "id": f"lead:{f.id}",
            "label": self.lead_title(f),
            "detail": f"线索 · 商机得分 {num(f.score)}（{f.scoring['grade']} 级）· 等经理决定是否转化",
            "link": {"world": "lead", "id": f.id},
        }

    def finding_item(self, f: Finding) -> dict[str, Any]:
        """租户相关信息里的一条成立事态（SPEC 第 8.4 节）。"""
        d = definitions.get(f.definition_id)
        obj = self.w.subject_name(f.object_type, f.object_id)
        if d.flow == "risk":
            detail = f"{obj} · 等级{LEVEL_LABEL[f.level]} · 风险分 {f.score:.1f}"
            belong = f"属任务：{self.w.task(f.task_id).title}" if f.task_id else "未归入任务"
            link = {"world": "risk", "id": f.task_id} if f.task_id else None
        else:
            detail = f"{obj} · 商机得分 {num(f.score)}（{f.scoring['grade']} 级）"
            if f.task_id is None:
                belong, link = "线索", {"world": "lead", "id": f.id}
            else:
                belong = f"属任务：{self.w.task(f.task_id).title}"
                link = {"world": "value", "id": f.task_id}
        return {
            "id": f"finding:{f.id}",
            "label": d.name,
            "detail": f"{detail} · {belong}",
            "link": link,
        }

    def findings_for(self, tenant: Tenant) -> list[Finding]:
        """租户范围内还成立的事态：风险优先，再按得分。"""
        site_ids = {s.id for s in self.scope.sites(tenant.id)}
        items = [f for f in self.scope.findings() if f.site_id in site_ids]

        def key(f: Finding) -> tuple:
            d = definitions.get(f.definition_id)
            return (0 if d.flow == "risk" else 1, -f.score, f.id)

        return sorted(items, key=key)

    def lead_row(self, f: Finding) -> dict[str, Any]:
        """线索池列表里的一项。"""
        site = self.w.site(f.site_id)
        return {
            "id": f.id,
            "title": definitions.get(f.definition_id).name,
            "site_id": f.site_id,
            "site_name": site.name,
            "tenant_name": self.w.tenant(site.tenant_id).name,
            "score": f.score,
            "grade": f.scoring["grade"],
        }

    def value_groups(self, refs: list[Ref]) -> list[dict[str, Any]]:
        """价值任务和线索两组。"""
        _, site_ids = self._expand(refs)
        return [
            {"group": "价值", "items": [self.task_item(x) for x in self.tasks_in(refs, "value")]},
            {"group": "线索", "items": [self.lead_item(f) for f in self.scope.leads(site_ids)]},
        ]

    def agent_item(self, a: AgentSpec) -> dict[str, Any]:
        return {
            "id": f"agent:{a.id}",
            "label": a.name,
            "detail": f"{LAYER_LABEL[a.layer]} · {a.description}",
            "link": {"world": "agent", "id": a.id},
        }

    def def_item(self, d: definitions.Definition) -> dict[str, Any]:
        return {"id": f"definition:{d.id}", "label": f"{d.id} {d.name}", "detail": d.description, "link": None}

    def event_item(self, e: Event) -> dict[str, Any]:
        link = None
        if e.task_id is not None:
            task = self.w.task(e.task_id)
            link = {"world": task.flow, "id": task.id}
        return {"id": f"event:{e.id}", "label": e.summary, "detail": e.step, "link": link}

    def task_step(self, t: Task) -> dict[str, Any]:
        item = self.task_item(t)
        return {"text": f"{item['label']}（{item['detail']}）", "link": item["link"]}

    # ------------------------------------------------------------------
    # 事实
    # ------------------------------------------------------------------
    def device_facts(self, d: Device) -> list[dict[str, Any]]:
        facts = [
            fact("kind", "类型", KIND_LABEL[d.kind]),
            fact("role", "角色", ROLE_LABEL[d.role]),
            fact("model", "型号", d.model),
            fact("firmware", "固件", d.firmware),
            fact("baseline", "固件基线", self.w.baseline(d)),
            fact("wifi_standard", "Wi-Fi 标准", WIFI_LABEL[d.wifi_standard]),
            fact("mgmt_public_access", "管理面公网访问", yes_no(d.mgmt_public_access)),
            fact("default_credential", "默认口令", yes_no(d.default_credential)),
            fact("radius", "影响半径", f"{self.w.radius(d):.2f}"),
        ]
        for l in self.w.uplinks(d.id):
            up = self.w.device(l.upstream_device_id)
            facts.append(
                fact(
                    f"uplink:{l.id}",
                    f"上联 {l.downstream_port} → {up.name}:{l.upstream_port}",
                    "正常" if l.status == "up" else "故障",
                )
            )
        return facts

    def site_facts(self, s: Site) -> list[dict[str, Any]]:
        devices = self.scope.devices(s.id)
        aps = [d for d in devices if d.kind == "ap"]
        ref = [{"type": "site", "id": s.id}]
        facts = [
            fact("tenant", "所属租户", self.w.tenant(s.tenant_id).name),
            fact("criticality", "关键性", f"{CRITICALITY_LABEL[self.w.criticality(s)]}（BIA {num(self.w.bia(s))}）"),
            fact("template", "组网", TEMPLATE_LABEL[s.template]),
            fact("device_count", "设备数", len(devices)),
            fact("ap_total", "AP 数", len(aps)),
            fact("ap_wifi5", "Wi-Fi 5 的 AP", sum(d.wifi_standard == "wifi5" for d in aps)),
            fact("ap_wifi6", "Wi-Fi 6 的 AP", sum(d.wifi_standard == "wifi6" for d in aps)),
            fact("open_risks", "未完成风险", len(self.tasks_in(ref, "risk"))),
        ]
        facts.append(fact("value_ops", "未完成机会", len(self.tasks_in(ref, "value"))))
        facts.append(fact("leads", "线索", len(self.scope.leads({s.id}))))
        return facts

    def tenant_facts(self, t: Tenant) -> list[dict[str, Any]]:
        customer = self.w.customer(t.customer_id)
        ref = [{"type": "tenant", "id": t.id}]
        risks = self.tasks_in(ref, "risk")
        sites = self.scope.sites(t.id)
        site_ids = {s.id for s in sites}
        facts = [
            fact("customer", "所属客户", customer.name),
            fact("partner", "服务伙伴", self.w.partner(customer.partner_id).name),
            fact("site_count", "站点数", len(sites)),
            fact("device_count", "设备数", sum(len(self.scope.devices(s.id)) for s in sites)),
            fact("findings", "成立的事态", sum(f.site_id in site_ids for f in self.scope.findings())),
        ]
        for code, label in CATEGORY_LABEL.items():
            facts.append(fact(f"risk_{code}", f"未完成{label}风险", sum(r.category == code for r in risks)))
        facts.append(fact("value_ops", "未完成机会", len(self.tasks_in(ref, "value"))))
        facts.append(fact("leads", "线索", len(self.scope.leads(site_ids))))
        return facts

    def evidence_keys(self, f: Finding) -> list[str]:
        """一条事态在它的对象（设备或站点）的事实里对应哪几项。"""
        if f.definition_id == "R-AVL-01":
            return [f"uplink:{l.id}" for l in self.w.uplinks(f.object_id)]
        return {
            "R-SEC-01": ["mgmt_public_access"],
            "R-SEC-02": ["default_credential"],
            "R-VER-01": ["firmware", "baseline"],
            "V-WIFI-01": ["ap_total", "ap_wifi5"],
        }[f.definition_id]

    def formula(self, f: Finding) -> str:
        """风险事态的定级算式（SPEC 第 6.2 节）。"""
        sc = f.scoring
        return (
            f"严重度 {sc['severity']}（{SEVERITY_LABEL[sc['severity_band']]}）× 影响面 {sc['impact']:.2f}"
            f"（{BAND_LABEL[sc['impact_band']]}；站点 BIA {num(sc['bia'])} ÷ 100 × 影响半径 {sc['radius']:.2f}）"
            f"= 风险分 {f.score:.1f}，查矩阵为{LEVEL_LABEL[f.level]}"
        )

    @staticmethod
    def value_formula(rating: dict[str, Any]) -> str:
        """商机得分的算式（SPEC 第 6.3 节）。"""
        p = rating["parts"]
        return (
            f"商机得分 = 客户价值 {p['customer_value']} × 30% + 紧迫度 {p['urgency']} × 25% "
            f"+ 成交可行性 {p['feasibility']} × 25% + 伙伴导向匹配度 {p['orientation']} × 20% "
            f"= {num(rating['total'])}，{rating['grade']} 级"
        )

    def member_row(self, f: Finding) -> dict[str, Any]:
        """任务里的一个成员：对象、证据、评分、是否还成立。"""
        row = {
            "id": f.id,
            "name": self.w.subject_name(f.object_type, f.object_id),
            "link": {"world": f.object_type, "id": f.object_id},
            "summary": f.evidence["summary"],
            "status": f.status,
            "status_label": MEMBER_STATUS[f.status],
            "level": f.level,
            "score": f.score,
        }
        if f.impact is not None:
            row["rating"] = f"影响面 {f.impact:.2f}（{BAND_LABEL[f.scoring['impact_band']]}）· 风险分 {f.score:.1f} · 等级{LEVEL_LABEL[f.level]}"
        else:
            row["rating"] = f"单独的商机得分 {num(f.score)}（{f.scoring['grade']} 级）"
        return row

    def member_fact(self, f: Finding) -> dict[str, Any]:
        row = self.member_row(f)
        return fact(f"member:{f.id}", row["name"], f"{row['rating']} · {row['status_label']}")

    def batches(self, task: Task) -> list[dict[str, Any]]:
        """任务的批次，按建议顺序。每个站点的成员是一批；批次是否完成由成员是否还成立算出。"""
        d = definitions.get(task.definition_id)
        suggested = set(self.w.next_batch(task, d.disruptive)) if task.flow == "risk" else set()
        out = []
        for stage_no, stage in enumerate(self.w.stages(task, d.disruptive), start=1):
            for b in stage:
                out.append(
                    {
                        "site_id": b["site"].id,
                        "site_name": b["site"].name,
                        "criticality": b["criticality"],
                        "criticality_label": CRITICALITY_LABEL[b["criticality"]],
                        "stage": stage_no,
                        "pending": b["pending"],
                        "suggested": b["site"].id in suggested,
                        "members": [self.member_row(f) for f in b["findings"]],
                    }
                )
        return out

    def order_text(self, task: Task) -> str:
        d = definitions.get(task.definition_id)
        return " → ".join("、".join(b["site"].name for b in stage) for stage in self.w.stages(task, d.disruptive))

    # ------------------------------------------------------------------
    # 范围
    # ------------------------------------------------------------------
    def ref_names(self, refs: list[Ref]) -> str:
        names = []
        for r in refs:
            if r["type"] == "device":
                names.append(self.w.device(r["id"]).name)
            elif r["type"] == "site":
                names.append(self.w.site(r["id"]).name)
            elif r["type"] == "tenant":
                names.append(self.w.tenant(r["id"]).name)
        return "、".join(names)

    def _expand(self, refs: list[Ref]) -> tuple[set[int], set[int]]:
        """把指代范围展开成（设备 id，站点 id）。"""
        device_ids: set[int] = set()
        site_ids: set[int] = set()
        for r in refs:
            if r["type"] == "device":
                device_ids.add(r["id"])
                site_ids.add(self.w.device(r["id"]).site_id)
            else:
                sites = [self.w.site(r["id"])] if r["type"] == "site" else self.scope.sites(r["id"])
                for s in sites:
                    site_ids.add(s.id)
                    device_ids.update(d.id for d in self.scope.devices(s.id))
        return device_ids, site_ids

    @staticmethod
    def _touches(ref: Ref, task: Task, members: list[Finding]) -> bool:
        if ref["type"] == "tenant":
            return task.tenant_id == ref["id"]
        if ref["type"] == "site":
            return any(f.site_id == ref["id"] for f in members)
        return any(f.object_type == "device" and f.object_id == ref["id"] for f in members)

    def tasks_in(self, refs: list[Ref], flow: str, category: str | None = None, open_only: bool = True) -> list[Task]:
        """范围内的任务：有成员落在范围里。只看未完成的任务时，只算还成立的成员。"""
        out = []
        for t in self.scope.tasks():
            if t.flow != flow or t.resolution == "merged" or (open_only and t.status == "done"):
                continue
            if category and t.category != category:
                continue
            members = self.w.members(t, active_only=open_only)
            if any(self._touches(r, t, members) for r in refs):
                out.append(t)
        return sort_tasks(out)

    def nodes_of(self, devices: list[Device]) -> list[str]:
        """任务世界里图上要加强的节点：设备本身，以及它所在的站点（模式任务的图上节点是站点）。"""
        return [f"device:{d.id}" for d in devices] + [f"site:{i}" for i in dict.fromkeys(d.site_id for d in devices)]

    # ------------------------------------------------------------------
    # 图
    # ------------------------------------------------------------------
    def topology(self, site_id: int, highlight: tuple[int, ...] = ()) -> dict[str, Any]:
        nodes = [
            {
                "id": f"device:{d.id}",
                "label": d.name,
                "kind": d.kind,
                "role": d.role,
                "highlight": d.id in highlight,
            }
            for d in self.w.devices(site_id)
        ]
        edges = [
            {
                "id": f"link:{l.id}",
                "source": f"device:{l.upstream_device_id}",
                "target": f"device:{l.downstream_device_id}",
                "label": f"{l.upstream_port} ↔ {l.downstream_port}",
                "status": l.status,
            }
            for l in self.w.links(site_id)
        ]
        return {"nodes": nodes, "edges": edges}

    def tenant_graph(self, tenant_id: int, highlight: tuple[int, ...] = ()) -> dict[str, Any]:
        """租户和它的站点。模式任务的主体是租户，图上高亮有成员的站点。"""
        tenant = self.w.tenant(tenant_id)
        nodes = [{"id": f"tenant:{tenant.id}", "label": tenant.name, "kind": "tenant", "highlight": False}]
        edges = []
        for s in self.scope.sites(tenant_id):
            nodes.append(
                {
                    "id": f"site:{s.id}",
                    "label": s.name,
                    "kind": "site",
                    "role": self.w.criticality(s),
                    "highlight": s.id in highlight,
                }
            )
            edges.append(
                {"id": f"member:{s.id}", "source": f"tenant:{tenant.id}", "target": f"site:{s.id}", "label": "", "status": "up"}
            )
        return {"nodes": nodes, "edges": edges}

    def cluster_edges(self) -> list[tuple[str, str, str]]:
        """集群图的边，从注册表里各成员声明的工具推出。节点 id：成员是 `agent:<id>`，另有 `world` 和 `user`。"""
        agents = registry.all_agents()
        business = [a for a in agents if a.id in ("risk", "value")]
        builders = [a for a in agents if "world.build" in a.tools]
        edges: list[tuple[str, str, str]] = []
        for a in builders:
            edges.append((f"agent:{a.id}", "world", "构建并更新"))
        for a in agents:
            if "world.apply_action" not in a.tools:
                continue
            edges.append(("world", f"agent:{a.id}", "感知"))
            for b in business:
                flow = "risk" if b.id == "risk" else "value"
                if any(d.flow == flow for d in definitions.found_by(a.id)):
                    edges.append((f"agent:{a.id}", f"agent:{b.id}", "发现"))
        for b in business:
            edges.append((f"agent:{b.id}", "agent:aico", "事态"))
        if any(a.id == "analysis" for a in agents):
            edges.append(("agent:analysis", "world", "报告"))
            edges.append(("agent:aico", "agent:analysis", "报告"))
        edges.append(("agent:aico", "user", "推送与对话"))
        edges.append(("user", "agent:aico", "审核"))
        for a in agents:
            if "world.apply_action" in a.tools:
                edges.append(("agent:aico", f"agent:{a.id}", "调度执行"))
                for k in builders:
                    edges.append((f"agent:{a.id}", f"agent:{k.id}", "事实变更"))
        return edges

    @staticmethod
    def edge_id(src: str, dst: str) -> str:
        return f"e:{src}>{dst}"

    def cluster_graph(self, highlight: str) -> dict[str, Any]:
        nodes = [
            {"id": f"agent:{a.id}", "label": a.name, "kind": a.layer, "highlight": a.id == highlight}
            for a in registry.all_agents()
        ]
        nodes.append({"id": "world", "label": "语义世界", "kind": "world", "highlight": False})
        nodes.append({"id": "user", "label": "用户", "kind": "user", "highlight": False})
        edges = [
            {"id": self.edge_id(s, t), "source": s, "target": t, "label": label, "status": "up"}
            for s, t, label in self.cluster_edges()
        ]
        return {"nodes": nodes, "edges": edges}

    # ------------------------------------------------------------------
    # 默认事态
    # ------------------------------------------------------------------
    def default(self, world: str, subject: Any) -> dict[str, Any]:
        build = {
            "risk": self._task_default,
            "value": self._task_default,
            "lead": self._lead_default,
            "tenant": self._tenant_default,
            "site": self._site_default,
            "device": self._device_default,
            "agent": self._agent_default,
        }[world]
        sit = build(subject)
        sit["world"] = world
        sit.setdefault("task", None)
        sit.setdefault("lead", None)
        sit["focus"] = None
        sit["emphasis"] = None
        sit["default"] = None
        sit["suggestions"] = [text for text, _ in self.suggestions(world, subject)][:4]
        return sit

    def suggestions(self, world: str, subject: Any) -> list[tuple[str, str]]:
        """这个主体上可以问的问题（SPEC 第 9.4 节）：（问法，问题类型）。按主体的状态给出，是确定性的。"""
        if world in ("risk", "value"):
            task = subject
            if task.flow == "risk":
                out = [
                    ("这是什么问题", "what"),
                    (f"为什么是{LEVEL_LABEL[task.level]}风险", "level"),
                    ("怎么处理", "how"),
                    ("审核通过后会发生什么", "after"),
                    ("不处理会怎样", "impact"),
                ]
                if len(self.task_site_list(task)) > 1:
                    out.append(("为什么分批", "order"))
            else:
                out = [
                    ("这个机会是什么", "what"),
                    (f"为什么是 {task.grade} 级", "level"),
                    ("怎么处理", "how"),
                    ("采纳后会怎样", "after"),
                ]
            out.append(("谁发现的", "who"))
            if task.status == "processing":
                # 处理中最想知道的是审核的后果
                out.sort(key=lambda x: x[1] not in ("after", "level"))
            return out
        return {
            "lead": [("这条线索是什么", "what"), ("得分是怎么算的", "explain"), ("怎么处理", "how"), ("谁发现的", "who")],
            "tenant": [("先处理哪个", "order"), ("哪个站点最需要关注", "rank"), ("只看安全", "category"), ("看机会", "value"), ("BIA 是什么", "term")],
            "site": [("先处理哪个", "order"), ("只看安全", "category"), ("看机会", "value"), ("BIA 是什么", "term")],
            "device": [("它出问题会影响什么", "impact"), ("看上联", "connect"), ("有什么风险", "risk"), ("影响半径是什么", "term")],
            "agent": [("它是做什么的", "what"), ("它发现了什么", "found"), ("哪些在等审核", "review"), ("它和谁协作", "collab")],
        }[world]

    def _order_advice(self, name: str, refs: list[Ref]) -> dict[str, Any]:
        risks = self.tasks_in(refs, "risk")
        values = self.tasks_in(refs, "value")
        # 线索是站点上的机会：只在租户和站点的范围里提
        leads = [] if any(r["type"] == "device" for r in refs) else self.scope.leads(self._expand(refs)[1])
        if not risks and not values:
            summary = f"{name}范围内没有未完成的风险和机会"
        else:
            summary = f"{name}范围内有 {len(risks)} 条未完成的风险、{len(values)} 个未决定的机会"
        summary += f"，另有 {len(leads)} 条线索等经理决定是否转化。" if leads else "。"
        lead_steps = []
        for f in leads:
            item = self.lead_item(f)
            lead_steps.append({"text": f"{item['label']}（{item['detail']}）", "link": item["link"]})
        return {
            "summary": summary,
            "explanation": "处理顺序按安全优先、等级从高到低、同一等级里风险分从高到低排列；机会排在风险之后，线索排在最后。",
            "steps": [self.task_step(t) for t in risks + values] + lead_steps,
        }

    # ---- 任务 ----
    def _task_block(self, task: Task) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        events = self.s.scalars(select(Event).where(Event.task_id == task.id).order_by(Event.id))
        timeline = []
        for e in events:
            if e.actor_type == "agent":
                actor = registry.name_of(e.actor_id)
            else:
                user = self.s.get(User, int(e.actor_id))
                actor = user.name if user else "用户"
            timeline.append(
                {
                    "id": e.id,
                    "actor_type": e.actor_type,
                    "actor_name": actor,
                    "step": e.step,
                    "summary": e.summary,
                    "created_at": e.created_at.isoformat(),
                }
            )
        ops: list[str] = []
        if task.status == "open":
            ops = ["start"]
        elif task.status == "processing":
            ops = ["approve", "reject"] if task.flow == "risk" else ["decide"]
        merged = self.w.task(task.merged_into) if task.merged_into else None
        return {
            "id": task.id,
            "flow": task.flow,
            "scope": task.scope,
            "category": task.category,
            "level": task.level,
            "score": task.score,
            "grade": task.grade,
            "title": task.title,
            "goal": task.goal,
            "status": task.status,
            "resolution": task.resolution,
            "merged_into": {"world": merged.flow, "id": merged.id} if merged else None,
            "found_by": registry.name_of(d.found_by),
            "evaluated_by": registry.name_of(EVALUATOR[task.flow]),
            "reject_count": task.reject_count,
            "last_reject_reason": task.last_reject_reason,
            "note": task.note,
            "proposed_action": {"label": d.action, "disruptive": d.disruptive} if d.action else None,
            "batches": self.batches(task),
            "timeline": timeline,
            "allowed_ops": ops,
        }

    def _task_default(self, task: Task) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        members = self.w.members(task)
        sites = self.task_site_list(task)
        subject_name = self.w.subject_name(task.subject_type, task.subject_id)
        facts = [
            fact("goal", "目标", task.goal),
            fact("target", "主体", subject_name),
            fact("extent", "范围", self.extent(task)),
        ]
        if task.flow == "value" and task.scoring:
            facts += [
                fact("score", "商机得分", num(task.score)),
                fact("grade", "分级", f"{task.grade} 级"),
            ]
        facts += [self.member_fact(f) for f in members]

        refs = [{"type": "site", "id": s.id} for s in sites]
        related: list[dict[str, Any]] = []
        if task.merged_into:
            related.append({"group": "并入的任务", "items": [self.task_item(self.w.task(task.merged_into))]})
        related.append({"group": "所属站点" if task.scope == "point" else "涉及站点", "items": [self.site_item(s) for s in sites]})
        if task.flow == "risk":
            devices = [self.w.device(f.object_id) for f in members]
            related.append({"group": "成员设备", "items": [self.dev_item(x) for x in devices]})
            if task.scope == "point":
                ids = {x.id for x in devices}
                neighbors, links = [], []
                for x in devices:
                    ns, ls = self._neighbors(x)
                    neighbors += [n for n in ns if n.id not in ids]
                    links += ls
                related.append(
                    {
                        "group": "相邻设备和链路",
                        "items": [self.dev_item(x) for x in unique(neighbors)] + [self.link_item(l) for l in unique(links)],
                    }
                )
            highlight = tuple(x.id for x in devices)
        else:
            aps = [x for s in sites for x in self.scope.devices(s.id) if x.kind == "ap"]
            related.append({"group": "站点内的 AP", "items": [self.dev_item(x) for x in aps]})
            highlight = tuple(x.id for x in aps)
        others = [t for t in self.tasks_in(refs, "risk") if t.id != task.id]
        related.append({"group": "这些站点上未完成的风险" if task.scope == "pattern" else "站点内未完成的风险", "items": [self.task_item(t) for t in others]})

        if task.scope == "pattern":
            graph = self.tenant_graph(task.tenant_id, tuple(s.id for s in sites))
        else:
            graph = self.topology(sites[0].id, highlight)

        steps = [{"text": f"{d.treatment_label}：{d.treatment}", "link": None}]
        if d.consequence:
            steps.append({"text": f"不处置的后果：{d.consequence}", "link": None})
        steps.append({"text": f"{d.review_label}：{d.review}", "link": None})
        if task.flow == "risk" and len(sites) > 1:
            why = "动作会中断业务，先一般站点、后重要站点、最后核心站点，前一批验证通过再做下一批" if d.disruptive else "动作不中断业务，按风险分从高到低"
            steps.append({"text": f"建议的批次顺序：{self.order_text(task)}（{why}）。", "link": None})
        if task.flow == "value" and task.scoring:
            where = subject_name if task.scope == "point" else "成员站点"
            steps = [{"text": line, "link": None} for line in self._value_parts(SCOPE_LABEL[task.scope], task.scoring, where)] + steps
        if task.last_reject_reason:
            steps.append({"text": f"上次不通过的原因：{task.last_reject_reason}", "link": None})

        executor = registry.name_of(d.found_by)
        if task.resolution == "merged":
            summary = "这条任务已并入模式任务，由那条任务继续处理。"
        elif task.flow == "risk":
            pending = [s for s in sites if any(f.status == "active" and f.site_id == s.id for f in members)]
            nxt = "、".join(self.w.site(i).name for i in self.w.next_batch(task, d.disruptive))
            if task.status == "done":
                summary = f"动作「{d.action}」已对全部成员执行，复评通过。"
            elif len(sites) == 1:
                summary = f"待审核的动作：{d.action}。审核通过后由 {executor} 执行，风险 Agent 复评。"
            else:
                summary = (
                    f"待审核的动作：{d.action}。按站点分批审核，还有 {len(pending)} 个站点待处理，建议下一批：{nxt}。"
                    f"审核通过后由 {executor} 只对批准的站点执行，风险 Agent 复评。"
                )
        else:
            score = f"商机得分 {num(task.score)}（{task.grade} 级）。" if task.scoring else ""
            summary = f"机会说明：{score}{d.description}由你决定采纳或不采纳。"
            if task.status == "done":
                summary = f"这个机会已决定：{RESOLUTION_LABEL[task.resolution]}。"

        if task.flow == "risk" and members:
            top = min(members, key=lambda f: (f.status != "active", -f.score, f.id))
            name = self.w.subject_name(top.object_type, top.object_id)
            rating = f"定级：等级 = 定义的严重度 × 对象的影响面，查矩阵得出。{name}：{self.formula(top)}。"
            if len(members) > 1:
                rating += "任务的等级取成员里最高的。"
        elif task.flow == "value" and task.scoring:
            rating = f"评分：{self.value_formula(task.scoring)}。"
        else:
            rating = ""
        return {
            "subject": {
                "type": "task",
                "id": task.id,
                "title": f"{task.title} · {subject_name}",
                "summary": d.description,
                "facts": facts,
                "graph": graph,
            },
            "task": self._task_block(task),
            "related": related,
            "advice": {"summary": summary, "explanation": f"判定依据：{d.basis}{rating}", "steps": steps},
        }

    # ---- 线索 ----
    def _lead_default(self, f: Finding) -> dict[str, Any]:
        """线索池里的一条线索：和价值任务同形，但还没有任务（SPEC 第 8.3 节）。"""
        d = definitions.get(f.definition_id)
        site = self.w.site(f.site_id)
        ref = [{"type": "site", "id": site.id}]
        aps = [x for x in self.scope.devices(site.id) if x.kind == "ap"]
        grade = f.scoring["grade"]
        same = [t for t in self.scope.tasks() if t.definition_id == d.id and t.status != "done"]
        manager = is_manager(self.user)
        return {
            "subject": {
                "type": "lead",
                "id": f.id,
                "title": self.lead_title(f),
                "summary": d.description,
                "facts": [
                    fact("stage", "阶段", "线索（还没有转化为任务）"),
                    fact("target", "站点", site.name),
                    fact("criticality", "关键性", f"{CRITICALITY_LABEL[self.w.criticality(site)]}（BIA {num(self.w.bia(site))}）"),
                    fact("evidence", "证据", f.evidence["summary"]),
                    fact("score", "商机得分", num(f.score)),
                    fact("grade", "分级", f"{grade} 级"),
                ],
                "graph": self.topology(site.id, tuple(x.id for x in aps)),
            },
            "lead": {
                "id": f.id,
                "site_id": site.id,
                "site_name": site.name,
                "score": f.score,
                "grade": grade,
                "found_by": registry.name_of(d.found_by),
                "evaluated_by": registry.name_of(EVALUATOR[d.flow]),
                "allowed_ops": ["convert", "shelve"] if manager else [],
            },
            "related": [
                {"group": "所属站点", "items": [self.site_item(site)]},
                {"group": "站点内的 AP", "items": [self.dev_item(x) for x in aps]},
                {"group": "同类的价值任务", "items": [self.task_item(t) for t in sort_tasks(same)]},
                {"group": "站点内未完成的风险", "items": [self.task_item(t) for t in self.tasks_in(ref, "risk")]},
            ],
            "advice": {
                "summary": f"这条线索的商机得分是 {num(f.score)}（{grade} 级），没有自动推送任务。"
                + ("由你决定转化为任务还是搁置。" if manager else "由经理决定转化为任务还是搁置。"),
                "explanation": f"判定依据：{d.basis}评分：{self.value_formula(f.scoring)}。",
                "steps": [
                    {"text": f"{d.treatment_label}：{d.treatment}", "link": None},
                    {"text": "转化：成为一条待处理的价值任务，由工程师接手跟进；以后同类机会覆盖到 3 个站点时会并入模式任务。", "link": None},
                    {"text": "搁置：从线索池移走，以后不再提示。", "link": None},
                ],
            },
        }

    def _f_lead_explain(self, f: Finding) -> dict[str, Any]:
        d = definitions.get(f.definition_id)
        p = f.scoring["parts"]
        site = self.w.site(f.site_id)
        aps = [x for x in self.scope.devices(site.id) if x.kind == "ap"]
        items = [self.dev_item(x) for x in aps if x.wifi_standard == "wifi5"]
        steps = [
            f"客户价值 {p['customer_value']}：{site.name}的 {p['ap_total']} 台 AP 里有 {p['ap_wifi5']} 台是 Wi-Fi 5",
            f"紧迫度 {p['urgency']}：站点关键性是{CRITICALITY_LABEL[self.w.criticality(site)]}",
            f"成交可行性 {p['feasibility']}：单个站点的机会",
            f"伙伴导向匹配度 {p['orientation']}：取自伙伴的导向档案",
        ]
        return {
            "emphasis": emph(
                fact_keys=["evidence", "score", "grade", "criticality"],
                node_ids=[f"device:{x.id}" for x in aps if x.wifi_standard == "wifi5"],
                item_ids=[i["id"] for i in items],
            ),
            "related": [{"group": "证据", "items": items}, {"group": "所用定义", "items": [self.def_item(d)]}],
            "advice": {
                "summary": f"分级为 {f.scoring['grade']}，所以只进线索池，没有推送任务。{self.value_formula(f.scoring)}。",
                "explanation": f"定义 {d.id}「{d.name}」：{d.description}",
                "steps": [{"text": s, "link": None} for s in steps],
            },
            "summary": f"{d.description}{self.value_formula(f.scoring)}。",
            "reply": f"这条线索是 {f.scoring['grade']} 级：{self.value_formula(f.scoring)}。{f.scoring['grade']} 级的机会只进线索池，不自动推送任务。",
        }

    # ---- 租户、站点、设备 ----
    def _tenant_default(self, t: Tenant) -> dict[str, Any]:
        ref = [{"type": "tenant", "id": t.id}]
        sites = self.scope.sites(t.id)
        return {
            "subject": {
                "type": "tenant",
                "id": t.id,
                "title": t.name,
                "summary": f"分给客户「{self.w.customer(t.customer_id).name}」的设备管理空间。",
                "facts": self.tenant_facts(t),
                "graph": self.tenant_graph(t.id),
            },
            "related": [
                {"group": "站点", "items": [self.site_item(s) for s in sites]},
                {"group": "成立的事态", "items": [self.finding_item(f) for f in self.findings_for(t)]},
                {"group": "风险", "items": [self.task_item(x) for x in self.tasks_in(ref, "risk")]},
            ]
            + self.value_groups(ref),
            "advice": self._order_advice(t.name, ref),
        }

    def _site_default(self, s: Site) -> dict[str, Any]:
        ref = [{"type": "site", "id": s.id}]
        return {
            "subject": {
                "type": "site",
                "id": s.id,
                "title": s.name,
                "summary": f"租户「{self.w.tenant(s.tenant_id).name}」下的{CRITICALITY_LABEL[self.w.criticality(s)]}站点。",
                "facts": self.site_facts(s),
                "graph": self.topology(s.id),
            },
            "related": [
                {"group": "所属租户", "items": [self.tenant_item(self.w.tenant(s.tenant_id))]},
                {"group": "设备", "items": [self.dev_item(d) for d in self.scope.devices(s.id)]},
                {"group": "风险", "items": [self.task_item(x) for x in self.tasks_in(ref, "risk")]},
            ]
            + self.value_groups(ref),
            "advice": self._order_advice(s.name, ref),
        }

    def _neighbors(self, d: Device) -> tuple[list[Device], list[Link]]:
        devices, links = [], []
        for l in self.w.uplinks(d.id):
            links.append(l)
            devices.append(self.w.device(l.upstream_device_id))
        for l in self.w.downlinks(d.id):
            links.append(l)
            devices.append(self.w.device(l.downstream_device_id))
        return unique(devices), links

    def _device_default(self, d: Device) -> dict[str, Any]:
        ref = [{"type": "device", "id": d.id}]
        site = self.w.site(d.site_id)
        neighbors, links = self._neighbors(d)
        return {
            "subject": {
                "type": "device",
                "id": d.id,
                "title": d.name,
                "summary": f"{site.name}的{ROLE_LABEL[d.role]}{KIND_LABEL[d.kind]}。",
                "facts": self.device_facts(d),
                "graph": self.topology(site.id, (d.id,)),
            },
            "related": [
                {"group": "所属站点", "items": [self.site_item(site)]},
                {
                    "group": "相邻设备和链路",
                    "items": [self.dev_item(x) for x in neighbors] + [self.link_item(l) for l in links],
                },
                {"group": "风险", "items": [self.task_item(x) for x in self.tasks_in(ref, "risk")]},
            ],
            "advice": self._order_advice(d.name, ref),
        }

    # ---- Agent ----
    def agent_tasks(self, a: AgentSpec, open_only: bool = False) -> list[Task]:
        tasks = self.scope.tasks()
        if a.id != "aico":
            touched = set(
                self.s.scalars(
                    select(Event.task_id).where(Event.actor_type == "agent", Event.actor_id == a.id, Event.task_id.is_not(None))
                )
            )
            tasks = [
                t
                for t in tasks
                if definitions.get(t.definition_id).found_by == a.id or EVALUATOR[t.flow] == a.id or t.id in touched
            ]
        if open_only:
            tasks = [t for t in tasks if t.status != "done"]
        return sort_tasks(tasks)

    def agent_definitions(self, a: AgentSpec) -> list[definitions.Definition]:
        if a.layer == "business":
            return definitions.for_flow("risk" if a.id == "risk" else "value")
        if "world.build" in a.tools:
            return list(definitions.DEFINITIONS)
        return definitions.found_by(a.id)

    def report_group(self) -> dict[str, Any]:
        """分析 Agent 已生成的报告，新的在前。主体不在时名字写成（已不存在）。"""
        from ..agents import analysis

        kind, subject_id = getattr(self, "report_filter", (None, None))
        items = []
        for report in analysis.list_reports(self.s, kind, subject_id):
            row = analysis.report_row(self.s, report)
            items.append(
                {
                    "id": f"report:{report.id}",
                    "label": f"{analysis.SUBJECT_LABEL[report.subject_type]} · {row['subject_name']}",
                    "detail": f"{row['tenant_name']} · {row['trigger_label']}",
                    "link": None,
                    "report_id": report.id,
                }
            )
        return {"group": "报告", "items": items}

    def agent_neighbors(self, a: AgentSpec) -> tuple[list[AgentSpec], list[str], list[str]]:
        """与它相连的成员、节点 id 和边 id。"""
        me = f"agent:{a.id}"
        nodes, edges = [], []
        for s, t, _ in self.cluster_edges():
            if me in (s, t):
                edges.append(self.edge_id(s, t))
                nodes.append(t if s == me else s)
        nodes = list(dict.fromkeys(nodes))
        members = [registry.get(n.split(":", 1)[1]) for n in nodes if n.startswith("agent:")]
        return members, nodes, edges

    def _agent_default(self, a: AgentSpec) -> dict[str, Any]:
        tasks = self.agent_tasks(a)
        events = list(
            self.s.scalars(
                select(Event).where(Event.actor_type == "agent", Event.actor_id == a.id).order_by(Event.id.desc()).limit(10)
            )
        )
        members, _, _ = self.agent_neighbors(a)
        waiting = [t for t in tasks if t.status != "done"]
        if events:
            summary = f"{a.name} 最近做的事：{events[0].summary}。"
        else:
            summary = f"{a.name}还没有留下事件。"
        return {
            "subject": {
                "type": "agent",
                "id": a.id,
                "title": a.name,
                "summary": a.description,
                "facts": [
                    fact("layer", "层", LAYER_LABEL[a.layer]),
                    fact("description", "职责", a.description),
                    fact("tools", "可用工具", "、".join(a.tools)),
                ],
                "graph": self.cluster_graph(a.id),
            },
            "related": [
                {"group": "定义", "items": [self.def_item(d) for d in self.agent_definitions(a)]},
                {"group": "任务", "items": [self.task_item(t) for t in tasks]},
                {"group": "事件", "items": [self.event_item(e) for e in events]},
                {"group": "协作成员", "items": [self.agent_item(m) for m in members]},
            ]
            + ([self.report_group()] if a.id == "analysis" else []),
            "advice": {
                "summary": summary,
                "explanation": f"它这么做是因为它的职责是：{a.description}。它只能用登记的工具：{'、'.join(a.tools)}。",
                "steps": [
                    {"text": f"等用户处理：{self.task_step(t)['text']}", "link": {"world": t.flow, "id": t.id}}
                    for t in waiting
                ],
            },
        }

    # ------------------------------------------------------------------
    # 按焦点重算：返回 emphasis、related、advice 和一句回答
    # ------------------------------------------------------------------
    def focus_view(self, world: str, subject: Any, focus: dict[str, Any]) -> dict[str, Any]:
        view = self._focus_view(world, subject, focus["intent"], focus.get("params") or {}, focus["scope"])
        view.setdefault("summary", None)  # 按问题改写的说明；没有则沿用主体原来的说明
        return view

    def _focus_view(self, world: str, subject: Any, intent: str, params: dict, refs: list[Ref]) -> dict[str, Any]:
        if intent == "term":
            return self._f_term(world, subject, params)
        if world in ("risk", "value"):
            view = {
                "what": self._f_what,
                "explain": self._f_explain,
                "level": self._f_level,
                "calc": self._f_level,
                "how": self._f_how,
                "after": self._f_after,
                "impact": self._f_task_impact,
                "order": self._f_task_order,
                "who": self._f_who,
                "object": self._f_task_object,
            }[intent]
            return view(subject, dict(params, detail=intent == "calc"), refs)
        if world == "lead":
            view = {"explain": self._f_lead_explain, "what": self._f_lead_what, "how": self._f_lead_how, "who": self._f_lead_who}[intent]
            return view(subject)
        if world in ("tenant", "site"):
            view = {
                "what": self._f_overview,
                "order": self._f_dim_order,
                "rank": self._f_rank,
                "category": self._f_category,
                "value": self._f_value,
                "object": self._f_dim_object,
            }[intent]
            return view(world, subject, params, refs)
        if world == "device":
            if intent == "what":
                return self._f_overview(world, subject, params, refs)
            view = {"impact": self._f_device_impact, "connect": self._f_connect, "risk": self._f_device_risk}[intent]
            return view(subject, params)
        if intent == "what":
            return self._f_overview(world, subject, params, refs)
        view = {"found": self._f_found, "review": self._f_review, "collab": self._f_collab}[intent]
        return view(subject)

    # ---- 任务世界 ----
    def _f_explain(self, task: Task, params: dict, refs: list[Ref]) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        members = self.w.members(task)
        facts = [self.member_fact(f) for f in members]
        items = self._evidence_items(members)
        if task.flow == "risk":
            rated = f"等级定为{LEVEL_LABEL[task.level]}。"
            steps = [{"text": f"{self.w.subject_name(f.object_type, f.object_id)}：{self.formula(f)}", "link": None} for f in members]
        else:
            rated = f"分级为 {task.grade}。"
            steps = [{"text": self.value_formula(task.scoring), "link": None}] if task.scoring else []
        devices = [self.w.device(f.object_id) for f in members if f.object_type == "device"]
        return {
            "emphasis": emph(
                fact_keys=[f["key"] for f in facts],
                node_ids=self.nodes_of(devices) + [f"site:{f.site_id}" for f in members],
                item_ids=[i["id"] for i in items],
            ),
            "related": [{"group": "证据", "items": items}, {"group": "所用定义", "items": [self.def_item(d)]}],
            "advice": {
                "summary": f"{rated}判定依据：{d.basis}",
                "explanation": f"定义 {d.id}「{d.name}」：{d.description}",
                "steps": steps + [{"text": f"{d.review_label}：{d.review}", "link": None}],
            },
            "summary": f"{d.description}成立的依据：{self._evidence_text(members)}。",
            "reply": f"原因是：{self._evidence_text(members)}。{d.basis}",
        }

    # ---- 任务世界里的问题（SPEC 第 9.3 节）----
    def _scoped(self, task: Task, refs: list[Ref]) -> list[Finding]:
        """指代范围里的成员；范围里没有成员（例如刚看过一台不是成员的设备）就取全部成员。"""
        members = self.w.members(task)
        hit = [
            f
            for f in members
            if {"type": f.object_type, "id": f.object_id} in refs or {"type": "site", "id": f.site_id} in refs
        ]
        return hit or members

    def _name(self, f: Finding) -> str:
        return self.w.subject_name(f.object_type, f.object_id)

    @staticmethod
    def _evidence_text(members: list[Finding]) -> str:
        if len(members) <= 3:
            return "；".join(f.evidence["summary"] for f in members)
        sites = len({f.site_id for f in members})
        return f"{sites} 个站点上共 {len(members)} 处，例如{members[0].evidence['summary']}"

    def _evidence_items(self, members: list[Finding]) -> list[dict[str, Any]]:
        return [
            {"id": f"fact:member:{f.id}", "label": f.evidence["summary"], "detail": self.member_row(f)["rating"], "link": None}
            for f in members
        ]

    def _member_emphasis(self, members: list[Finding], extra_facts: tuple[str, ...] = (), items: list[dict] | None = None) -> dict:
        devices = [self.w.device(f.object_id) for f in members if f.object_type == "device"]
        return emph(
            fact_keys=list(extra_facts) + [f"member:{f.id}" for f in members],
            node_ids=self.nodes_of(devices) + [f"site:{f.site_id}" for f in members],
            item_ids=[i["id"] for i in items or []],
        )

    def _f_what(self, task: Task, params: dict, refs: list[Ref]) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        members = self._scoped(task, refs)
        here = f"在这条任务里：{self._evidence_text(members)}。"
        items = self._evidence_items(members)
        return {
            "emphasis": self._member_emphasis(members, ("goal",), items),
            "related": [{"group": "证据", "items": items}, {"group": "所用定义", "items": [self.def_item(d)]}],
            "advice": {
                "summary": f"这条任务要做的是：{task.goal}。",
                "explanation": f"判定依据：{d.basis}",
                "steps": [
                    {"text": f"由 {registry.name_of(d.found_by)} 发现，{registry.name_of(EVALUATOR[task.flow])} 评估，AICO 推送。", "link": None},
                    {"text": f"现在的状态：{STATUS_LABEL[task.status]}。", "link": None},
                ],
            },
            "summary": f"{d.description}{here}",
            "reply": f"这是「{d.name}」：{d.description}{here}",
        }

    def _value_parts(self, task_or_scope: str, scoring: dict[str, Any], where: str) -> list[str]:
        p = scoring["parts"]
        return [
            f"客户价值 {p['customer_value']}：{where}的 {p['ap_total']} 台 AP 里有 {p['ap_wifi5']} 台是 Wi-Fi 5。",
            f"紧迫度 {p['urgency']}：取{where}里最高的关键性，核心 5、重要 3、一般 1。",
            f"成交可行性 {p['feasibility']}：{task_or_scope}的机会。",
            f"伙伴导向匹配度 {p['orientation']}：取自伙伴的导向档案。",
        ]

    def _f_level(self, task: Task, params: dict, refs: list[Ref]) -> dict[str, Any]:
        """为什么是这个等级（分级），以及它是怎么算的。`detail` 时把算式里每一项的来历也列出来。"""
        d = definitions.get(task.definition_id)
        everyone = self.w.members(task)
        if task.flow == "value":
            formula = self.value_formula(task.scoring) if task.scoring else "这条任务还没有评分"
            parts = self._value_parts(SCOPE_LABEL[task.scope], task.scoring, "成员站点") if task.scoring else []
            items = self._evidence_items(everyone)
            lead = f"分级是 {task.grade}：{formula}。"
            return {
                "emphasis": self._member_emphasis(everyone, (), items),
                "related": [{"group": "证据", "items": items}, {"group": "所用定义", "items": [self.def_item(d)]}],
                "advice": {
                    "summary": lead,
                    "explanation": "四项各 1 到 5 分，加权得出商机得分；不低于 4.0 是 A，3.0 到 4.0 是 B，低于 3.0 是 C。任务的得分按它的全部成员站点算。",
                    "steps": [{"text": x, "link": None} for x in parts],
                },
                "summary": f"{d.description}{lead}",
                "reply": lead,
            }
        members = self._scoped(task, refs)
        top = min(members, key=lambda f: (f.status != "active", -f.score, f.id))
        if len(members) == 1:
            lead = f"{self._name(top)} 的等级是{LEVEL_LABEL[top.level]}：{self.formula(top)}。"
        elif len(members) == len(everyone):
            lead = f"任务的等级是{LEVEL_LABEL[task.level]}，取成员里最高的。{self._name(top)}：{self.formula(top)}。"
        else:
            lead = f"这 {len(members)} 个成员里最高的是 {self._name(top)}，等级{LEVEL_LABEL[top.level]}：{self.formula(top)}。"
        reply = lead
        steps = []
        if params.get("detail"):
            reply = f"风险分 = 严重度 × 影响面，等级由这两项查矩阵得出。{self._name(top)}：{self.formula(top)}。"
        sc = top.scoring
        if params.get("detail") or len(members) == 1:
            # 算式里每一项的来历
            site = self.w.site(top.site_id)
            steps += [
                f"严重度 {sc['severity']}（{SEVERITY_LABEL[sc['severity_band']]}）：定义 {d.id}「{d.name}」声明的，和对象无关。",
                f"站点 BIA {num(sc['bia'])}：{site.name}是{CRITICALITY_LABEL[self.w.criticality(site)]}站点。",
                f"影响半径 {sc['radius']:.2f}：{self._name(top)} 加上它的下游设备，占站点设备的比例。",
                f"影响面 {sc['impact']:.2f}（{BAND_LABEL[sc['impact_band']]}）：站点 BIA ÷ 100 × 影响半径。",
                f"查矩阵：严重度{SEVERITY_LABEL[sc['severity_band']]}、影响面{BAND_LABEL[sc['impact_band']]}，等级为{LEVEL_LABEL[top.level]}。风险分只用来排序。",
            ]
        if len(members) > 1:
            steps += [f"{self._name(f)}：{self.formula(f)}" for f in members]
        items = self._evidence_items(members)
        sites = unique([self.w.site(f.site_id) for f in members])
        return {
            "emphasis": self._member_emphasis(members, (), items),
            "related": [{"group": "成员的定级", "items": items}, {"group": "所在站点", "items": [self.site_item(x) for x in sites]}],
            "advice": {
                "summary": lead,
                "explanation": "等级 = 定义的严重度 × 对象的影响面，查矩阵得出，不按分数线划。同一类问题落在不同的站点和设备上，等级可以不同。",
                "steps": [{"text": x, "link": None} for x in steps],
            },
            "summary": f"{d.description}{self._name(top)} 上定为{LEVEL_LABEL[top.level]}："
            f"严重度{SEVERITY_LABEL[sc['severity_band']]}，影响面{BAND_LABEL[sc['impact_band']]}。",
            "reply": reply,
        }

    def _next_op(self, task: Task) -> str:
        """当前状态下用户接下来能做什么。"""
        d = definitions.get(task.definition_id)
        if task.resolution == "merged":
            return "这条任务已并入模式任务，到那条任务里处理。"
        if task.status == "done":
            return "这条任务已经完成，不需要再操作。"
        if task.status == "open":
            return "现在是待处理：先点「接手」，再" + ("审核。" if task.flow == "risk" else "决定。")
        if task.flow == "value":
            return "现在是处理中：可以决定采纳或不采纳，不采纳要写明原因。"
        text = f"现在是处理中：可以审核，通过后由 {registry.name_of(d.found_by)} 执行「{d.action}」，不通过要写明原因。"
        nxt = "、".join(self.w.site(i).name for i in self.w.next_batch(task, d.disruptive))
        if len(self.task_site_list(task)) > 1 and nxt:
            text += f"建议先批准这一批：{nxt}。"
        return text

    def _order_step(self, task: Task) -> str:
        d = definitions.get(task.definition_id)
        why = "动作会中断业务，先一般站点、后重要站点、最后核心站点，前一批验证通过再做下一批" if d.disruptive else "动作不中断业务，按风险分从高到低"
        return f"建议的批次顺序：{self.order_text(task)}（{why}）。"

    def _f_how(self, task: Task, params: dict, refs: list[Ref]) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        sites = self.task_site_list(task)
        active = self.w.members(task, active_only=True)
        batch = set(self.w.next_batch(task, d.disruptive)) if task.flow == "risk" else set()
        todo = [f for f in active if f.site_id in batch] or active
        op = self._next_op(task)
        steps = [f"{d.treatment_label}：{d.treatment}", f"{d.review_label}：{d.review}"]
        if task.flow == "risk" and len(sites) > 1:
            steps.append(self._order_step(task))
        if task.last_reject_reason:
            steps.append(f"上次不通过的原因：{task.last_reject_reason}")
        items = self._evidence_items(todo)
        return {
            "emphasis": self._member_emphasis(todo, ("goal",), items),
            "related": [
                {"group": "接下来要处理的成员", "items": items},
                {"group": "涉及站点", "items": [self.site_item(x) for x in sites]},
            ],
            "advice": {
                "summary": op,
                "explanation": f"{d.treatment_label}：{d.treatment}",
                "steps": [{"text": x, "link": None} for x in steps[1:]],
            },
            "summary": f"{d.description}处理方法：{d.treatment}",
            "reply": f"{d.treatment}{op}",
        }

    def _f_after(self, task: Task, params: dict, refs: list[Ref]) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        if task.flow == "value":
            members = self.w.members(task)
            reply = "采纳表示伙伴会跟进这个机会，任务完成并记为已采纳；不采纳要写明原因，任务完成并记为不采纳。两种决定都不会改动任何设备。"
            return {
                "emphasis": self._member_emphasis(members),
                "related": [{"group": "涉及站点", "items": [self.site_item(x) for x in self.task_site_list(task)]}],
                "advice": {
                    "summary": reply,
                    "explanation": f"{d.review_label}：{d.review}",
                    "steps": [{"text": f"{d.treatment_label}：{d.treatment}", "link": None}],
                },
                "summary": f"{d.description}{reply}",
                "reply": reply,
            }
        executor = registry.name_of(d.found_by)
        active = [f for f in self._scoped(task, refs) if f.status == "active"]
        disrupt = "这个动作会中断业务，要安排在业务低峰" if d.disruptive else "这个动作不中断业务"
        if task.status == "done" or not active:
            reply = f"动作「{d.action}」已经执行，复评通过，不会再执行。"
        else:
            reply = (
                f"审核通过后，{executor} 只对批准的站点执行「{d.action}」。{disrupt}。"
                "执行后知识构建 Agent 把结果写入语义世界，风险 Agent 复评；复评通过的成员标为已验证，全部成员验证后任务完成。"
            )
        actions = [
            {"id": f"action:{f.id}", "label": d.propose(self.w, f.object_id)["label"], "detail": self.w.site(f.site_id).name, "link": None}
            for f in active
        ]
        steps = [f"将要执行：{a['label']}（{a['detail']}）" for a in actions[:8]]
        if len(actions) > 8:
            steps.append(f"其余 {len(actions) - 8} 个动作见相关信息。")
        steps += [f"{d.review_label}：{d.review}", "审核不通过：任务退回待处理，要写明原因。"]
        return {
            "emphasis": self._member_emphasis(active, (), actions),
            "related": [{"group": "将要执行的动作", "items": actions}],
            "advice": {
                "summary": reply,
                "explanation": f"{disrupt}。动作只改变批准范围内的事实，并且只能由发现者通过工具网关执行。",
                "steps": [{"text": x, "link": None} for x in steps],
            },
            "summary": f"{d.description}审核通过后由 {executor} 执行「{d.action}」，{disrupt}。" if active else None,
            "reply": reply,
        }

    def _f_task_order(self, task: Task, params: dict, refs: list[Ref]) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        sites = self.task_site_list(task)
        site_refs = [{"type": "site", "id": x.id} for x in sites]
        queue = self.tasks_in(site_refs, "risk") + self.tasks_in(site_refs, "value")
        items = [self.task_item(t) for t in queue]
        rule = "排序按安全优先、等级从高到低、同一等级里风险分从高到低，机会排在风险之后"
        if task.flow == "risk" and len(sites) > 1 and task.status != "done":
            batch = set(self.w.next_batch(task, d.disruptive))
            nxt = "、".join(x.name for x in sites if x.id in batch)
            reply = self._order_step(task) + (f"建议下一批：{nxt}。" if nxt else "")
            todo = [f for f in self.w.members(task, active_only=True) if f.site_id in batch]
            summary = f"{d.description}按站点分批处理" + (f"，建议下一批：{nxt}。" if nxt else "。")
        else:
            summary = None
            todo = self.w.members(task)
            place = next((i for i, t in enumerate(queue, start=1) if t.id == task.id), None)
            if place is None:
                reply = "这条任务已经完成，不在待处理的顺序里。"
            else:
                reply = f"这条任务只涉及一个站点，不分批。在同一站点未完成的 {len(queue)} 条任务里它排第 {place}：{rule}。"
        return {
            "emphasis": self._member_emphasis(todo, (), [i for i in items if i["id"] == f"task:{task.id}"]),
            "related": [{"group": "同范围内未完成的任务", "items": items}],
            "advice": {
                "summary": reply,
                "explanation": f"{rule}。",
                "steps": [self.task_step(t) for t in queue],
            },
            "summary": summary,
            "reply": reply,
        }

    def _f_who(self, task: Task, params: dict, refs: list[Ref]) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        finder, evaluator = registry.get(d.found_by), registry.get(EVALUATOR[task.flow])
        reply = f"{finder.name} 发现，{evaluator.name} 评估，AICO 推送成任务。"
        if task.flow == "risk":
            reply += f"审核通过后由 {finder.name} 执行，知识构建 Agent 写入事实，风险 Agent 复评。"
        else:
            reply += "机会由你决定采纳或不采纳，不执行动作。"
        agents = unique([finder, evaluator, registry.get("aico")] + ([registry.get("knowledge")] if task.flow == "risk" else []))
        timeline = self._task_block(task)["timeline"]
        return {
            "emphasis": emph(item_ids=[f"agent:{a.id}" for a in agents]),
            "related": [{"group": "经手的成员", "items": [self.agent_item(a) for a in agents]}],
            "advice": {
                "summary": reply,
                "explanation": "动作只能由发现者执行，并且只在用户审核通过之后；每一步都记在时间线里。",
                "steps": [{"text": f"{e['actor_name']}：{e['summary']}", "link": None} for e in timeline],
            },
            "reply": reply,
        }

    # ---- 术语 ----
    def _term_here(self, world: str, subject: Any, term: glossary.Term) -> tuple[str | None, list[str], list[str]]:
        """术语在当前主体上的取值：一句话、要加强的事实、要加强的节点。没有对应的取值返回 None。"""
        task = subject if world in ("risk", "value") else None
        lead = subject if world == "lead" else None
        device = subject if world == "device" else None
        site_ids: list[int] = []
        if world != "agent":
            site_ids = sorted(self._expand(self.subject_refs(world, subject))[1])
        sites = [self.w.site(i) for i in site_ids]
        members = self.w.members(task) if task is not None else []
        risk_members = [f for f in members if f.impact is not None]
        member_keys = [f"member:{f.id}" for f in members]

        if term.id in ("bia", "criticality"):
            if not sites:
                return None, [], []
            if len(sites) <= 4:
                text = "、".join(f"{x.name} BIA {num(self.w.bia(x))}（{CRITICALITY_LABEL[self.w.criticality(x)]}）" for x in sites)
            else:
                count = {c: sum(self.w.criticality(x) == c for x in sites) for c in CRITICALITY_LABEL}
                text = f"{len(sites)} 个站点里" + "、".join(f"{CRITICALITY_LABEL[c]} {n} 个" for c, n in count.items() if n)
            return text, ["criticality"], [f"site:{x.id}" for x in sites]
        if term.id == "radius":
            if device is not None:
                return f"{device.name} 的影响半径是 {self.w.radius(device):.2f}", ["radius"], [f"device:{device.id}"]
            if risk_members:
                text = "、".join(f"{self._name(f)} {f.scoring['radius']:.2f}" for f in risk_members[:4])
                return text + ("等" if len(risk_members) > 4 else ""), member_keys, []
            return None, [], []
        if term.id in ("impact", "severity", "risk_score", "level"):
            if device is not None:
                risk_members = [f for f in self.scope.findings() if f.object_type == "device" and f.object_id == device.id and f.impact is not None]
            if not risk_members:
                return None, [], []
            top = min(risk_members, key=lambda f: (f.status != "active", -f.score, f.id))
            return f"{self._name(top)}：{self.formula(top)}", member_keys, []
        if term.id in ("scope", "batch"):
            if task is None:
                return None, [], []
            text = f"这条是{SCOPE_LABEL[task.scope]}任务，{self.extent(task)}"
            if term.id == "batch" and task.flow == "risk" and len(sites) > 1:
                text += f"；{self._order_step(task)[:-1]}"
            return text, ["extent"], []
        if term.id in ("value_score", "grade"):
            if task is not None and task.flow == "value" and task.scoring:
                return self.value_formula(task.scoring), member_keys, []
            if lead is not None:
                return self.value_formula(lead.scoring), ["score", "grade"], []
            return None, [], []
        if term.id == "lead":
            if lead is not None:
                return f"这一条的商机得分是 {num(lead.score)}（{lead.scoring['grade']} 级）", ["stage", "score", "grade"], []
            if world in ("tenant", "site"):
                return f"{subject.name}范围内现在有 {len(self.scope.leads(set(site_ids)))} 条线索", ["leads"], []
            return None, [], []
        if term.id == "uplink_redundancy":
            if device is not None:
                links = self.w.uplinks(device.id)
                if not links:
                    return None, [], []
                bad = sum(l.status != "up" for l in links)
                return f"{device.name} 有 {len(links)} 条上联，{bad} 条故障", [f"uplink:{l.id}" for l in links], []
            if task is not None and task.definition_id == "R-AVL-01":
                return self._evidence_text(members), member_keys, []
            return None, [], []
        if term.id == "baseline":
            if device is not None:
                return f"{device.name} 的固件是 {device.firmware}，基线是 {self.w.baseline(device)}", ["firmware", "baseline"], []
            if task is not None and task.definition_id == "R-VER-01":
                return self._evidence_text(members), member_keys, []
        return None, [], []

    def _f_term(self, world: str, subject: Any, params: dict) -> dict[str, Any]:
        term = glossary.get(params["term"])
        here, fact_keys, node_ids = self._term_here(world, subject, term)
        item = {"id": f"term:{term.id}", "label": term.name, "detail": term.text, "link": None}
        return {
            "emphasis": emph(fact_keys=fact_keys, node_ids=node_ids, item_ids=[item["id"]]),
            "related": [{"group": "术语", "items": [item]}],
            "advice": {
                "summary": term.text,
                "explanation": f"在当前主体上：{here}。" if here else "这个术语在当前主体上没有对应的取值。",
                "steps": [{"text": f"出处：设计说明{term.source}。", "link": None}],
            },
            "reply": term.text + (f"在当前主体上：{here}。" if here else ""),
        }

    # ---- 线索 ----
    def _f_lead_what(self, f: Finding) -> dict[str, Any]:
        d = definitions.get(f.definition_id)
        sit = self._lead_default(f)
        here = f"在这里：{f.evidence['summary']}。"
        tail = f"商机得分 {num(f.score)}（{f.scoring['grade']} 级），没有自动推送任务，由经理决定转化还是搁置。"
        return {
            "emphasis": emph(fact_keys=["stage", "target", "evidence"]),
            "related": sit["related"],
            "advice": sit["advice"],
            "summary": f"{d.description}{here}",
            "reply": f"这是一条线索，定义是「{d.name}」：{d.description}{here}{tail}",
        }

    def _f_lead_how(self, f: Finding) -> dict[str, Any]:
        d = definitions.get(f.definition_id)
        sit = self._lead_default(f)
        who = "由你决定" if is_manager(self.user) else "由经理决定"
        reply = f"{who}：转化，它成为一条待处理的价值任务，由工程师接手跟进；搁置，它从线索池移走，以后不再提示。"
        return {
            "emphasis": emph(fact_keys=["stage", "score", "grade"]),
            "related": sit["related"],
            "advice": {"summary": reply, "explanation": f"{d.review_label}：{d.review}", "steps": sit["advice"]["steps"]},
            "summary": f"{d.description}{reply}",
            "reply": reply,
        }

    def _f_lead_who(self, f: Finding) -> dict[str, Any]:
        d = definitions.get(f.definition_id)
        finder, evaluator = registry.get(d.found_by), registry.get(EVALUATOR[d.flow])
        reply = f"{finder.name} 发现，{evaluator.name} 评估。分级是 {f.scoring['grade']}，所以 AICO 没有推送任务，留在线索池里等经理决定。"
        agents = [finder, evaluator, registry.get("aico")]
        return {
            "emphasis": emph(item_ids=[f"agent:{a.id}" for a in agents]),
            "related": [{"group": "经手的成员", "items": [self.agent_item(a) for a in agents]}],
            "advice": {
                "summary": reply,
                "explanation": "A、B 级的机会自动推送成任务，C 级留作线索。",
                "steps": [{"text": f"{a.name}：{a.description}", "link": {"world": "agent", "id": a.id}} for a in agents],
            },
            "reply": reply,
        }

    # ---- 维度世界和 Agent 世界：这是什么、先做哪个 ----
    def _f_overview(self, world: str, subject: Any, params: dict, refs: list[Ref]) -> dict[str, Any]:
        sit = self.default(world, subject)
        if world == "device":
            ups, downs = self.w.uplinks(subject.id), self.w.downstream(subject.id)[0]
            risks = self.tasks_in([{"type": "device", "id": subject.id}], "risk")
            reply = (
                f"{subject.name} 是{sit['subject']['summary'][:-1]}，型号 {subject.model}，固件 {subject.firmware}；"
                f"有 {len(ups)} 条上联、{len(downs)} 台下游设备，{len(risks)} 条未完成的风险。"
            )
            keys, nodes = ["kind", "role", "model", "firmware"], [f"device:{subject.id}"]
        elif world == "agent":
            reply = f"{subject.name}：{subject.description}。它只能用登记的工具：{'、'.join(subject.tools)}。"
            keys, nodes = ["layer", "description", "tools"], [f"agent:{subject.id}"]
        else:
            reply = f"{subject.name}是{sit['subject']['summary']}{sit['advice']['summary']}"
            keys = [f["key"] for f in sit["subject"]["facts"] if f["key"] not in ("tenant", "customer", "partner", "template")]
            nodes = []
        return {
            "emphasis": emph(fact_keys=keys, node_ids=nodes),
            "related": sit["related"],
            "advice": sit["advice"],
            "reply": reply,
        }

    def _f_dim_order(self, world: str, subject: Any, params: dict, refs: list[Ref]) -> dict[str, Any]:
        names = self.ref_names(refs)
        advice = self._order_advice(names, refs)
        risks, values = self.tasks_in(refs, "risk"), self.tasks_in(refs, "value")
        queue = risks + values
        if queue:
            first = self.task_item(queue[0])
            reply = f"建议先处理「{first['label']}」（{first['detail']}）。{advice['explanation']}"
        else:
            reply = f"{names}范围内没有未完成的风险和机会，没有要先处理的。"
        return {
            "emphasis": emph(item_ids=[f"task:{t.id}" for t in queue[:1]]),
            "related": [
                {"group": "风险", "items": [self.task_item(t) for t in risks]},
                {"group": "价值", "items": [self.task_item(t) for t in values]},
            ],
            "advice": dict(advice, summary=reply),
            "reply": reply,
        }

    def _downstream_of(self, refs: list[Ref]) -> tuple[list[Device], list[Link]]:
        devices: list[Device] = []
        links: list[Link] = []
        for r in refs:
            if r["type"] == "device":
                ds, ls = self.w.downstream(r["id"])
            else:
                device_ids, site_ids = self._expand([r])
                ds = [self.w.device(i) for i in sorted(device_ids)]
                ls = [l for sid in sorted(site_ids) for l in self.w.links(sid)]
            devices += ds
            links += ls
        return unique(devices), unique(links)

    def _impact(self, refs: list[Ref], with_sites: bool = False) -> tuple[dict, list[dict], str, list[Device]]:
        devices, links = self._downstream_of(refs)
        items = [self.dev_item(x) for x in devices]
        emphasis = emph(
            node_ids=self.nodes_of(devices) if with_sites else [f"device:{x.id}" for x in devices],
            edge_ids=[f"link:{l.id}" for l in links],
            item_ids=[i["id"] for i in items],
        )
        names = self.ref_names(refs)
        wide = any(r["type"] != "device" for r in refs)
        if len(refs) > 4:
            names = f"{len(refs)} 个对象"
        if not devices:
            reply = f"{names} 没有下游设备，影响只在它自身。"
        elif wide:
            reply = f"{names} 内共有 {len(devices)} 台设备。"
        else:
            reply = f"{names} 的下游有 {len(devices)} 台设备：{'、'.join(x.name for x in devices)}。"
        return emphasis, [{"group": "下游设备" if not wide else "范围内的设备", "items": items}], reply, devices

    def _f_task_impact(self, task: Task, params: dict, refs: list[Ref]) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        emphasis, related, reply, devices = self._impact(refs, with_sites=task.scope == "pattern")
        if d.flow == "risk":
            timing = {
                "high": "等级为高，建议尽快审核处理。",
                "medium": "等级为中，可以安排在业务低峰处理。",
                "low": "等级为低，可以排进例行的维护窗口。",
            }[task.level]
            summary = f"不处置的后果：{d.consequence}"
        else:
            timing = "这是商业机会，不影响当前业务，可以结合客户的预算周期决定。"
            summary = f"机会的依据：{d.basis}"
        if d.flow == "risk":
            reply = f"{summary}{reply}"
        return {
            "emphasis": emphasis,
            "related": related,
            "summary": f"{d.description}{summary}",
            "advice": {
                "summary": summary,
                "explanation": f"处理时机：{timing}",
                "steps": [{"text": f"受影响：{x.name}", "link": {"world": "device", "id": x.id}} for x in devices],
            },
            "reply": reply,
        }

    def _links_of(self, refs: list[Ref], direction: str) -> list[Link]:
        links: list[Link] = []
        for r in refs:
            if r["type"] == "device":
                if direction in ("up", "both"):
                    links += self.w.uplinks(r["id"])
                if direction in ("down", "both"):
                    links += self.w.downlinks(r["id"])
            else:
                _, site_ids = self._expand([r])
                links += [l for sid in sorted(site_ids) for l in self.w.links(sid)]
        return unique(links)

    def _f_task_object(self, task: Task, params: dict, refs: list[Ref]) -> dict[str, Any]:
        d = definitions.get(task.definition_id)
        direction = params.get("direction")
        names = self.ref_names(refs)
        treatment = {"text": f"{d.treatment_label}：{d.treatment}", "link": None}
        if direction:
            links = self._links_of(refs, direction)
            down = [l for l in links if l.status != "up"]
            ends = unique(
                [self.w.device(l.upstream_device_id) for l in links] + [self.w.device(l.downstream_device_id) for l in links]
            )
            ref_ids = {r["id"] for r in refs if r["type"] == "device"}
            peers = [x for x in ends if x.id not in ref_ids]
            word = DIRECTION_LABEL[direction]
            if down:
                state = "其中 " + "、".join(self.w.link_label(l) for l in down) + " 处于故障状态"
            else:
                state = "全部正常"
            items = [self.link_item(l) for l in links]
            return {
                "emphasis": emph(
                    fact_keys=[f"uplink:{l.id}" for l in links],
                    node_ids=self.nodes_of([self.w.device(i) for i in ref_ids]),
                    edge_ids=[f"link:{l.id}" for l in links],
                    item_ids=[i["id"] for i in items],
                ),
                "related": [
                    {"group": word, "items": items},
                    {"group": "对端设备", "items": [self.dev_item(x) for x in peers]},
                ],
                "advice": {
                    "summary": f"{names} 有 {len(links)} 条{word}，{state}。",
                    "explanation": "链路状态取自语义世界里当前的事实。",
                    "steps": [{"text": f"{self.w.link_label(l)}：{'正常' if l.status == 'up' else '故障'}", "link": None} for l in links]
                    + [treatment],
                },
                "reply": f"已聚焦 {names} 的 {len(links)} 条{word}，{state}。",
            }
        devices = [self.w.device(r["id"]) for r in refs if r["type"] == "device"]
        sites = [self.w.site(r["id"]) for r in refs if r["type"] == "site"]
        fact_items, link_items = [self.site_item(x) for x in sites], []
        for x in sites:
            fact_items += [self.dev_item(a) for a in self.scope.devices(x.id) if a.kind == "ap"]
        for x in devices:
            fact_items.append(self.dev_item(x))
            for f in self.device_facts(x):
                if f["key"] in ("firmware", "baseline", "mgmt_public_access", "default_credential"):
                    fact_items.append({"id": f"fact:{x.id}:{f['key']}", "label": f"{x.name} · {f['label']}", "detail": f["value"], "link": None})
            link_items += [self.link_item(l) for l in self._neighbors(x)[1]]
        risks = self.tasks_in(refs, "risk")
        return {
            "emphasis": emph(
                fact_keys=[f"member:{f.id}" for f in self.w.members(task) if {"type": f.object_type, "id": f.object_id} in refs],
                node_ids=self.nodes_of(devices) + [f"site:{x.id}" for x in sites],
                item_ids=[self.dev_item(x)["id"] for x in devices] + [f"site:{x.id}" for x in sites],
            ),
            "related": [{"group": "对象事实", "items": fact_items}, {"group": "相邻关系", "items": link_items}],
            "advice": {
                "summary": f"{names} 上有 {len(risks)} 条未完成的风险。",
                "explanation": "当前任务的目标和处置动作不变，这里只说明它与所关注对象的关系。",
                "steps": [self.task_step(t) for t in risks] + [treatment],
            },
            "reply": f"已聚焦 {names}，它上面有 {len(risks)} 条未完成的风险。",
        }

    # ---- 租户、站点 ----
    def _f_rank(self, world: str, subject: Any, params: dict, refs: list[Ref]) -> dict[str, Any]:
        site = self.w.site(params["site_id"])
        ref = [{"type": "site", "id": site.id}]
        risks = self.tasks_in(ref, "risk")
        security = sum(t.category == "security" for t in risks)
        items = [self.task_item(t) for t in risks]
        return {
            "emphasis": emph(item_ids=[f"site:{site.id}"] + [i["id"] for i in items]),
            "related": [{"group": "站点", "items": [self.site_item(site)]}, {"group": "风险", "items": items}],
            "advice": {
                "summary": f"{site.name}现在有 {len(risks)} 条未完成的风险。",
                "explanation": "处理顺序按安全优先、等级从高到低排列。",
                "steps": [self.task_step(t) for t in risks],
            },
            "reply": f"{site.name}的未完成风险最多，共 {len(risks)} 条，其中 {security} 条是安全风险。",
        }

    def rank_sites(self, tenant: Tenant) -> Site:
        """未完成风险数从多到少；并列时高等级风险多的在前；仍并列按创建先后。"""
        def key(s: Site):
            risks = self.tasks_in([{"type": "site", "id": s.id}], "risk")
            return (-len(risks), -sum(t.level == "high" for t in risks), s.id)

        return sorted(self.scope.sites(tenant.id), key=key)[0]

    def _f_category(self, world: str, subject: Any, params: dict, refs: list[Ref]) -> dict[str, Any]:
        category = params["category"]
        label = CATEGORY_LABEL[category]
        risks = self.tasks_in(refs, "risk", category)
        items = [self.task_item(t) for t in risks]
        names = self.ref_names(refs)
        fact_keys = [f"risk_{category}"] if world == "tenant" else ["open_risks"]
        return {
            "emphasis": emph(fact_keys=fact_keys, item_ids=[i["id"] for i in items]),
            "related": [{"group": f"{label}风险", "items": items}],
            "advice": {
                "summary": f"{names} 有 {len(risks)} 条未完成的{label}风险。",
                "explanation": f"只看{label}类；同一类里等级高的先处理。",
                "steps": [self.task_step(t) for t in risks],
            },
            "reply": f"{names} 有 {len(risks)} 条未完成的{label}风险"
            + (f"：{'、'.join(i['label'] for i in items)}。" if items else "。"),
        }

    def _f_value(self, world: str, subject: Any, params: dict, refs: list[Ref]) -> dict[str, Any]:
        values = self.tasks_in(refs, "value")
        items = [self.task_item(t) for t in values]
        names = self.ref_names(refs)
        steps = []
        for t in values:
            d = definitions.get(t.definition_id)
            steps.append({"text": f"{self.task_item(t)['label']}：{d.description}{d.treatment}", "link": {"world": "value", "id": t.id}})
        _, site_ids = self._expand(refs)
        leads = [self.lead_item(f) for f in self.scope.leads(site_ids)]
        return {
            "emphasis": emph(fact_keys=["value_ops", "leads"], item_ids=[i["id"] for i in items + leads]),
            "related": [{"group": "价值", "items": items}, {"group": "线索", "items": leads}],
            "advice": {
                "summary": f"{names} 有 {len(values)} 个未决定的机会"
                + (f"，另有 {len(leads)} 条线索等经理决定是否转化。" if leads else "。"),
                "explanation": "机会由价值 Agent 按价值定义评估得出，由你决定采纳或不采纳。",
                "steps": steps,
            },
            "reply": f"{names} 有 {len(values)} 个未决定的机会"
            + (f"：{'、'.join(i['label'] for i in items)}。" if items else "。"),
        }

    def _f_dim_object(self, world: str, subject: Any, params: dict, refs: list[Ref]) -> dict[str, Any]:
        names = self.ref_names(refs)
        risks = self.tasks_in(refs, "risk")
        risk_items = [self.task_item(t) for t in risks]
        if world == "tenant":
            sites = [self.w.site(r["id"]) for r in refs if r["type"] == "site"]
            devices = [d for s in sites for d in self.scope.devices(s.id)]
            emphasis = emph(item_ids=[f"site:{s.id}" for s in sites] + [i["id"] for i in risk_items])
            related = [
                {"group": "站点", "items": [self.site_item(s) for s in sites]},
                {"group": "设备", "items": [self.dev_item(d) for d in devices]},
                {"group": "风险", "items": risk_items},
            ]
        else:
            devices = [self.w.device(r["id"]) for r in refs if r["type"] == "device"]
            links = unique([l for d in devices for l in self._neighbors(d)[1]])
            fact_items = []
            for d in devices:
                fact_items.append(self.dev_item(d))
                for f in self.device_facts(d):
                    if f["key"] in ("firmware", "baseline", "mgmt_public_access", "default_credential"):
                        fact_items.append({"id": f"fact:{d.id}:{f['key']}", "label": f"{d.name} · {f['label']}", "detail": f["value"], "link": None})
            emphasis = emph(
                node_ids=[f"device:{d.id}" for d in devices],
                edge_ids=[f"link:{l.id}" for l in links],
                item_ids=[f"device:{d.id}" for d in devices] + [i["id"] for i in risk_items],
            )
            related = [{"group": "设备事实", "items": fact_items}, {"group": "风险", "items": risk_items}]
        return {
            "emphasis": emphasis,
            "related": related,
            "advice": {
                "summary": f"{names} 有 {len(risks)} 条未完成的风险。",
                "explanation": "处理顺序按安全优先、等级从高到低排列。",
                "steps": [self.task_step(t) for t in risks],
            },
            "reply": f"已聚焦 {names}，它有 {len(risks)} 条未完成的风险。",
        }

    # ---- 设备 ----
    def _f_device_impact(self, d: Device, params: dict) -> dict[str, Any]:
        emphasis, related, reply, devices = self._impact([{"type": "device", "id": d.id}])
        if devices:
            summary = f"{d.name} 出问题时，它下游的 {len(devices)} 台设备都会受影响。"
        else:
            summary = f"{d.name} 没有下游设备，出问题时只影响它自己承载的业务。"
        return {
            "emphasis": emphasis,
            "related": related,
            "advice": {
                "summary": summary,
                "explanation": "下游设备是沿链路向下能到达的全部设备。",
                "steps": [{"text": f"受影响：{x.name}", "link": {"world": "device", "id": x.id}} for x in devices],
            },
            "reply": f"{summary}{reply}" if devices else summary,
        }

    def _f_connect(self, d: Device, params: dict) -> dict[str, Any]:
        direction = params.get("direction") or "both"
        links = self._links_of([{"type": "device", "id": d.id}], direction)
        peers = unique(
            [x for l in links for x in (self.w.device(l.upstream_device_id), self.w.device(l.downstream_device_id)) if x.id != d.id]
        )
        down = [l for l in links if l.status != "up"]
        word = DIRECTION_LABEL[direction]
        state = ("其中 " + "、".join(self.w.link_label(l) for l in down) + " 处于故障状态") if down else "全部正常"
        items = [self.dev_item(x) for x in peers] + [self.link_item(l) for l in links]
        uplinks = self.w.uplinks(d.id)
        steps = [{"text": f"{self.w.link_label(l)}：{'正常' if l.status == 'up' else '故障'}", "link": None} for l in links]
        if len(uplinks) == 1:
            steps.append({"text": f"{d.name} 只有一条上联，这条链路故障时它和下游都会中断。", "link": None})
        return {
            "emphasis": emph(
                fact_keys=[f"uplink:{l.id}" for l in links],
                node_ids=[f"device:{x.id}" for x in peers],
                edge_ids=[f"link:{l.id}" for l in links],
                item_ids=[i["id"] for i in items],
            ),
            "related": [{"group": f"相邻设备和{word}", "items": items}],
            "advice": {
                "summary": f"{d.name} 有 {len(links)} 条{word}，{state}。",
                "explanation": "连接上的注意点：故障的链路和没有冗余的上联。",
                "steps": steps,
            },
            "reply": f"已聚焦 {d.name} 的 {len(links)} 条{word}，{state}。",
        }

    def _f_device_risk(self, d: Device, params: dict) -> dict[str, Any]:
        risks = self.tasks_in([{"type": "device", "id": d.id}], "risk")
        keys = [
            k
            for f in self.scope.findings()
            if f.object_type == "device" and f.object_id == d.id
            for k in self.evidence_keys(f)
        ]
        items = [self.task_item(t) for t in risks]
        return {
            "emphasis": emph(fact_keys=keys, node_ids=[f"device:{d.id}"], item_ids=[i["id"] for i in items]),
            "related": [{"group": "风险", "items": items}],
            "advice": {
                "summary": f"{d.name} 有 {len(risks)} 条未完成的风险。",
                "explanation": "处理顺序按安全优先、等级从高到低排列。",
                "steps": [self.task_step(t) for t in risks],
            },
            "reply": f"{d.name} 有 {len(risks)} 条未完成的风险"
            + (f"：{'、'.join(t.title for t in risks)}。" if risks else "。"),
        }

    # ---- Agent ----
    def _waiting_steps(self, tasks: list[Task]) -> list[dict[str, Any]]:
        return [self.task_step(t) for t in tasks if t.status != "done"]

    def _f_found(self, a: AgentSpec) -> dict[str, Any]:
        me = f"agent:{a.id}"
        edges = [self.edge_id(s, t) for s, t, label in self.cluster_edges() if me in (s, t) and label in ("感知", "发现", "事态", "构建并更新")]
        tasks = self.agent_tasks(a)
        items = [self.task_item(t) for t in tasks]
        waiting = [t for t in tasks if t.status != "done"]
        return {
            "emphasis": emph(node_ids=[me], edge_ids=edges, item_ids=[i["id"] for i in items]),
            "related": [{"group": "它经手的任务", "items": items}],
            "advice": {
                "summary": f"{a.name}经手的 {len(tasks)} 条任务里，有 {len(waiting)} 条还在等用户处理。",
                "explanation": "发现由感知 Agent 得出，经业务线 Agent 评估成事态，再由 AICO 推送成任务。",
                "steps": self._waiting_steps(tasks),
            },
            "reply": f"{a.name}经手了 {len(tasks)} 条任务，其中 {len(waiting)} 条还在等用户处理。",
        }

    def _path_to_user(self, a: AgentSpec) -> tuple[list[str], list[str]]:
        start = f"agent:{a.id}"
        edges = self.cluster_edges()
        prev: dict[str, str] = {start: ""}
        queue = [start]
        while queue:
            current = queue.pop(0)
            if current == "user":
                break
            for s, t, _ in edges:
                if s == current and t not in prev:
                    prev[t] = current
                    queue.append(t)
        if "user" not in prev:
            return [start], []
        nodes, edge_ids = ["user"], []
        while nodes[-1] != start:
            parent = prev[nodes[-1]]
            edge_ids.append(self.edge_id(parent, nodes[-1]))
            nodes.append(parent)
        return nodes, edge_ids

    def _f_review(self, a: AgentSpec) -> dict[str, Any]:
        nodes, edges = self._path_to_user(a)
        tasks = self.agent_tasks(a, open_only=True)
        items = [self.task_item(t) for t in tasks]
        first = f"建议先处理「{items[0]['label']}」。" if items else "现在没有等用户处理的任务。"
        return {
            "emphasis": emph(node_ids=nodes, edge_ids=edges, item_ids=[i["id"] for i in items]),
            "related": [{"group": "未完成的任务", "items": items}],
            "advice": {
                "summary": first,
                "explanation": "顺序按安全优先、等级从高到低排列。",
                "steps": [self.task_step(t) for t in tasks],
            },
            "reply": f"{a.name}经手的任务里有 {len(tasks)} 条未完成。{first}",
        }

    def _f_collab(self, a: AgentSpec) -> dict[str, Any]:
        members, nodes, edges = self.agent_neighbors(a)
        items = [self.agent_item(m) for m in members]
        return {
            "emphasis": emph(node_ids=nodes + [f"agent:{a.id}"], edge_ids=edges, item_ids=[i["id"] for i in items]),
            "related": [{"group": "协作成员", "items": items}],
            "advice": {
                "summary": f"{a.name}与 {len(members)} 个成员直接协作。",
                "explanation": "一条任务的流转：知识构建 Agent 维护语义世界；故障、巡检、安全 Agent 得到发现；"
                "风险、价值 Agent 评估成事态；AICO 推送给用户；用户审核通过后，发现者执行，知识构建 Agent 写入事实，风险 Agent 复评。",
                "steps": [{"text": f"{m.name}：{m.description}", "link": {"world": "agent", "id": m.id}} for m in members],
            },
            "reply": f"{a.name}与 {'、'.join(m.name for m in members)} 直接协作。",
        }
