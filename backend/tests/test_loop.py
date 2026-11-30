"""Agent 闭环、任务状态机、模拟事件、演示重置（SPEC AC-1 到 AC-8、AC-13、AC-14）。"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import definitions
from app.agents import aico
from app.world.models import Conversation, Customer, Device, Event, Finding, Link, Partner, Site
from app.world.tools import Gateway, ToolDenied

# 定义, 范围, 主体, 等级, 分级, 站点数, 成员数
SEED_TASKS = {
    ("R-SEC-01", "point", "集团总部", "high", None, 1, 1),
    ("R-AVL-01", "point", "集团总部", "high", None, 1, 1),
    ("R-SEC-02", "point", "南京站点", "high", None, 1, 1),
    ("R-SEC-02", "point", "广州站点", "medium", None, 1, 1),
    ("R-VER-01", "pattern", "BIT公司", "medium", None, 6, 7),
    ("V-WIFI-01", "point", "集团总部", None, "B", 1, 1),
    ("R-SEC-01", "point", "深圳海岸城店", "high", None, 1, 1),
    ("R-AVL-01", "point", "上海南京路店", "medium", None, 1, 1),
    ("R-SEC-02", "point", "杭州湖滨社区店", "medium", None, 1, 1),
    ("R-VER-01", "pattern", "Joy公司", "medium", None, 3, 3),
    ("V-WIFI-01", "point", "深圳海岸城店", None, "B", 1, 1),
}
SEED_METRICS = {
    "open": 11,
    "processing": 0,
    "risks": 9,
    "high_risks": 4,
    "medium_risks": 5,
    "low_risks": 0,
    "value_ops": 2,
    "leads": 2,
    "tenants": 2,
    "sites": 16,
    "devices": 111,
}


def seed_rows(api):
    rows = set()
    for t in api.tasks():
        d = definitions.get(t.definition_id)
        card = next(c for c in api.get("/tasks", flow=t.flow).json() if c["id"] == t.id)
        assert t.status == "open"
        assert (t.title, t.category, t.flow) == (d.name, d.category, d.flow)
        assert (card["scope"], card["level"], card["grade"]) == (t.scope, t.level, t.grade)
        assert all(f.found_by == d.found_by and f.evaluated_by == d.flow for f in api.members(t))
        rows.add((d.id, t.scope, card["subject_name"], t.level, t.grade, card["site_count"], card["member_count"]))
    return rows


def events(api, task_id, step=None):
    with api.session() as s:
        q = select(Event).where(Event.task_id == task_id).order_by(Event.id)
        return [e for e in s.scalars(q) if step is None or e.step == step]


def member_status(api, task):
    return [f.status for f in api.members(task)]


def approve(api, task_id, site_ids=None):
    assert api.post(f"/tasks/{task_id}/start").status_code == 200
    body = {"note": "同意"}
    if site_ids:
        body["site_ids"] = site_ids
    r = api.post(f"/tasks/{task_id}/approve", body)
    assert r.status_code == 200, r.text
    return r.json()


def test_ac1_seed_tasks_are_converged_and_idempotent(api):
    assert seed_rows(api) == SEED_TASKS
    assert len(api.tasks()) == 11 and len(api.findings()) == 21
    with api.session() as s:
        result = aico.dispatch(s)
        s.commit()
    assert result.new_tasks == [] and len(api.tasks()) == 11 and len(api.findings()) == 21


def test_ac2_kanban_metrics(api):
    assert api.metrics() == SEED_METRICS
    # 指标按口径分四组，同组相邻；标签说清价值任务和线索是机会的两个阶段
    listed = api.get("/kanban").json()["metrics"]
    assert [(m["group"], m["group_label"], m["label"], m["parent"]) for m in listed] == [
        ("progress", "任务进度", "待处理", None),
        ("progress", "任务进度", "处理中", None),
        ("risk", "风险", "未完成风险", None),
        ("risk", "风险", "高", "risks"),
        ("risk", "风险", "中", "risks"),
        ("risk", "风险", "低", "risks"),
        ("value", "价值", "价值任务", None),
        ("value", "价值", "线索（待转化）", None),
        ("scope", "在管范围", "租户", None),
        ("scope", "在管范围", "站点", None),
        ("scope", "在管范围", "设备", None),
    ]
    columns = api.get("/kanban").json()["columns"]
    assert [len(columns[k]) for k in ("open", "processing", "done")] == [11, 0, 0]


JOY_SITES = [
    ("Joy总部数据中心", "dc", "core"),
    ("华南配送中心", "rdc", "important"),
    ("华东配送中心", "rdc", "important"),
    ("深圳海岸城店", "flagship", "important"),
    ("上海南京路店", "flagship", "important"),
    ("广州北京路店", "store", "general"),
    ("成都春熙路店", "store", "general"),
    ("杭州湖滨社区店", "community", "general"),
]


def test_ac28_joy_supermarket_seed(api):
    joy = api.tenant("Joy公司")
    with api.session() as s:
        customer = s.get(Customer, joy.customer_id)
        partner = s.get(Partner, customer.partner_id)
        assert (customer.name, partner.name) == ("Joy公司", "岭南智网")
        sites = list(s.scalars(select(Site).where(Site.tenant_id == joy.id).order_by(Site.id)))
        assert [(x.name, x.template) for x in sites] == [(n, t) for n, t, _ in JOY_SITES]
        ids = [x.id for x in sites]
        devices = list(s.scalars(select(Device).where(Device.site_id.in_(ids))))
        links = list(s.scalars(select(Link).where(Link.site_id.in_(ids))))
        assert (len(devices), len(links)) == (62, 59)
        assert len(list(s.scalars(select(Finding).where(Finding.site_id.in_(ids))))) == 8
    crit = {o["name"]: o["criticality"] for o in api.get("/objects", type="site").json()}
    assert {n: crit[n] for n, _, _ in JOY_SITES} == {n: c for n, _, c in JOY_SITES}
    assert len(api.uplinks("JOY-SZ-CORE")) == 2
    assert len(api.uplinks("JOY-HZ-CORE")) == 1
    assert api.device("JOY-DC-AC").kind == "ac"
    assert api.device("JOY-GD-ACC3").role == "access"
    facts = {f["key"]: f["value"] for f in api.situation("site", api.site("深圳海岸城店").id)["subject"]["facts"]}
    assert (facts["template"], facts["device_count"]) == ("旗舰店", "8")
    tenant_facts = {f["key"]: f["value"] for f in api.situation("tenant", joy.id)["subject"]["facts"]}
    assert (tenant_facts["customer"], tenant_facts["site_count"], tenant_facts["device_count"], tenant_facts["findings"]) == (
        "Joy公司",
        "8",
        "62",
        "8",
    )
    assert api.device("JOY-SZ-FW").mgmt_public_access is True
    assert api.device("JOY-HZ-ACC1").default_credential is True
    assert [l.status for l in api.uplinks("JOY-SH-CORE")] == ["up", "down"]
    assert {n: api.device(n).firmware for n in ("JOY-GD-CORE", "JOY-GZ-CORE", "JOY-CD-CORE")} == {
        "JOY-GD-CORE": "7.1.9",
        "JOY-GZ-CORE": "7.1.9",
        "JOY-CD-CORE": "7.1.9",
    }
    assert api.device("JOY-SZ-AP01").wifi_standard == "wifi5" and api.device("JOY-SZ-AP04").wifi_standard == "wifi6"
    names = {c["subject_name"]: c["tenant_name"] for c in api.get("/tasks", flow="risk").json()}
    assert names["集团总部"] == "BIT公司" and names["深圳海岸城店"] == "Joy公司" and names["Joy公司"] == "Joy公司"
    assert api.device("JOY-HZ-AP01").wifi_standard == "wifi5"
    assert {row for row in seed_rows(api) if row[2] in {"深圳海岸城店", "上海南京路店", "杭州湖滨社区店", "Joy公司"}} == {
        ("R-SEC-01", "point", "深圳海岸城店", "high", None, 1, 1),
        ("R-AVL-01", "point", "上海南京路店", "medium", None, 1, 1),
        ("R-SEC-02", "point", "杭州湖滨社区店", "medium", None, 1, 1),
        ("R-VER-01", "pattern", "Joy公司", "medium", None, 3, 3),
        ("V-WIFI-01", "point", "深圳海岸城店", None, "B", 1, 1),
    }
    joy_lead = next(f for f in api.findings() if f.task_id is None and f.site_id == api.site("杭州湖滨社区店").id)
    assert (joy_lead.definition_id, joy_lead.score, joy_lead.scoring["grade"]) == ("V-WIFI-01", 2.8, "C")
    assert len(api.findings()) == 21 and len(api.tasks()) == 11


def test_ac2_every_metric_is_clickable(api):
    data = api.get("/kanban").json()
    metrics = {m["key"]: m for m in data["metrics"]}
    cards = {c["id"]: c for col in data["columns"].values() for c in col}
    for key in ("open", "processing", "risks", "high_risks", "medium_risks", "low_risks", "value_ops"):
        m = metrics[key]
        assert m["link"] is None and len(m["item_ids"]) == m["value"] and set(m["item_ids"]) <= set(cards)
    assert {cards[i]["flow"] for i in metrics["risks"]["item_ids"]} == {"risk"}
    # 高、中、低互不重叠，合起来就是未完成风险
    levels = {k: metrics[f"{k}_risks"]["item_ids"] for k in ("high", "medium", "low")}
    for level, ids in levels.items():
        assert all(cards[i]["level"] == level for i in ids)
    assert sorted(sum(levels.values(), [])) == sorted(metrics["risks"]["item_ids"])
    assert set(metrics["value_ops"]["item_ids"]) == {
        api.task("Wi-Fi 6 改造机会", "集团总部").id,
        api.task("Wi-Fi 6 改造机会", "深圳海岸城店").id,
    }
    lead = next(f for f in api.findings() if f.task_id is None)
    links = {k: metrics[k]["link"] for k in ("leads", "tenants", "sites", "devices")}
    assert links == {
        "leads": {"world": "lead", "id": lead.id},
        "tenants": {"world": "tenant", "id": None},
        "sites": {"world": "site", "id": None},
        "devices": {"world": "device", "id": None},
    }
    assert all(metrics[k]["item_ids"] is None for k in links)
    # 线索池空了以后，线索指标进入「价值」入口
    for pending in [f for f in api.findings() if f.task_id is None]:
        api.post(f"/leads/{pending.id}/convert", user=api.li)
    after = {m["key"]: m for m in api.get("/kanban").json()["metrics"]}
    assert (after["leads"]["value"], after["leads"]["link"]) == (0, {"world": "value", "id": None})
    assert len(after["value_ops"]["item_ids"]) == 4


def check_uplink_fixed(api, task_id):
    task = next(t for t in api.tasks() if t.id == task_id)
    assert [l.status for l in api.uplinks("SW-CORE-01")] == ["up", "up"]
    assert member_status(api, task) == ["resolved"]
    assert (task.status, task.resolution) == ("done", "verified")
    steps = [(e.actor_id, e.step) for e in events(api, task_id)]
    for expected in (("fault", "execute"), ("knowledge", "update"), ("risk", "verify")):
        assert expected in steps


def test_ac3_uplink_loop(api):
    task = api.task("上联冗余失效", "集团总部")
    sit = approve(api, task.id)
    assert sit["task"]["status"] == "done"
    check_uplink_fixed(api, task.id)


def test_ac4_security_loop(api):
    task = api.task("管理面暴露在公网", "集团总部")
    approve(api, task.id)
    assert api.device("FW-EDGE-01").mgmt_public_access is False
    assert api.task("管理面暴露在公网", "集团总部").status == "done"
    assert [e.actor_id for e in events(api, task.id, "execute")] == ["security"]


def test_ac5_gateway_denies_unapproved_and_non_discoverer(api):
    task = api.task("上联冗余失效", "集团总部")
    before = api.facts()

    def denied(caller):
        with api.session() as s:
            with pytest.raises(ToolDenied):
                Gateway(s).apply_action(caller, task.id)
            s.rollback()

    denied("fault")  # 待处理
    api.post(f"/tasks/{task.id}/start")
    denied("fault")  # 处理中但未审核
    with api.session() as s:
        t = s.get(type(task), task.id)
        t.approved_by = 1
        s.commit()
    denied("fault")  # 有审核人，但没有批准任何站点
    with api.session() as s:
        t = s.get(type(task), task.id)
        t.approved_sites = [api.site("集团总部").id]
        s.commit()
    denied("security")  # 已审核，但调用者不是发现者
    denied("risk")  # 没有声明这个工具
    assert api.facts() == before


def test_ac6_reject_then_approve(api):
    task = api.task("上联冗余失效", "集团总部")
    api.post(f"/tasks/{task.id}/start")
    assert api.post(f"/tasks/{task.id}/reject", {}).status_code == 422
    assert api.post(f"/tasks/{task.id}/reject", {"reason": "  "}).status_code == 422
    r = api.post(f"/tasks/{task.id}/reject", {"reason": "先确认线路"})
    assert r.status_code == 200
    assert any("先确认线路" in s["text"] for s in r.json()["advice"]["steps"])

    t = api.task("上联冗余失效", "集团总部")
    assert (t.status, t.reject_count, t.last_reject_reason, t.assignee_id) == ("open", 1, "先确认线路", None)
    assert [l.status for l in api.uplinks("SW-CORE-01")] == ["up", "down"]
    assert member_status(api, t) == ["active"]
    assert [e.actor_type for e in events(api, t.id, "reject")] == ["user"]
    assert [e.actor_id for e in events(api, t.id, "feedback")] == ["risk"]
    card = next(c for c in api.get("/kanban").json()["columns"]["open"] if c["id"] == t.id)
    assert card["rejected"] is True

    approve(api, t.id)
    check_uplink_fixed(api, t.id)


def test_ac7_value_adopt(api):
    task = api.task("Wi-Fi 6 改造机会", "集团总部")
    api.post(f"/tasks/{task.id}/start")
    r = api.post(f"/tasks/{task.id}/decide", {"decision": "adopt", "note": "跟进"})
    assert r.status_code == 200
    t = api.task("Wi-Fi 6 改造机会", "集团总部")
    assert (t.status, t.resolution) == ("done", "adopted")
    assert member_status(api, t) == ["decided"]
    with api.session() as s:
        assert aico.dispatch(s).new_tasks == []
    assert len(api.tasks()) == 11


def test_ac8_illegal_operations(api):
    risk = api.task("上联冗余失效", "集团总部")
    value = api.task("Wi-Fi 6 改造机会", "集团总部")
    assert api.post(f"/tasks/{risk.id}/approve").status_code == 409
    assert api.post(f"/tasks/{risk.id}/reject", {"reason": "x"}).status_code == 409
    api.post(f"/tasks/{risk.id}/start")
    api.post(f"/tasks/{value.id}/start")
    assert api.post(f"/tasks/{risk.id}/start").status_code == 409
    assert api.post(f"/tasks/{risk.id}/decide", {"decision": "adopt"}).status_code == 409
    assert api.post(f"/tasks/{value.id}/approve").status_code == 409
    assert api.post(f"/tasks/{value.id}/reject", {"reason": "x"}).status_code == 409

    # 李经理是服务商的经理，任务也都能操作
    other = api.task("管理面暴露在公网", "集团总部")
    assert api.post(f"/tasks/{other.id}/start", user=api.li).status_code == 200
    assert api.post(f"/tasks/{other.id}/approve", user=api.li).status_code == 200
    assert api.post(f"/tasks/{risk.id}/reject", {"reason": "x"}, api.li).status_code == 200
    assert api.post(f"/tasks/{value.id}/decide", {"decision": "adopt"}, api.li).status_code == 200
    assert api.post(f"/tasks/{value.id}/decide", {"decision": "adopt"}, api.li).status_code == 409
    assert api.get("/kanban", {"X-User-Id": "999"}).status_code == 401
    assert api.get("/situations", world="risk", id=999).status_code == 404


def available(api):
    return {e["id"]: e["available"] for e in api.get("/demo/events").json()}


def trigger(api, event_id, user=None):
    r = api.post(f"/demo/events/{event_id}", user=user)
    assert r.status_code == 200, r.text
    return r.json()


def test_ac13_default_cred_event_makes_pattern_task(api):
    assert available(api) == {
        "E-DEFAULT-CRED": True,
        "E-MGMT-EXPOSED": True,
        "E-LINK-DOWN": False,
        "E-AP-REPLACED": True,
    }
    assert api.post("/demo/events/E-LINK-DOWN").status_code == 409
    nanjing, guangzhou = api.task("使用出厂默认口令", "南京站点"), api.task("使用出厂默认口令", "广州站点")

    out = trigger(api, "E-DEFAULT-CRED")
    assert api.device("SW-ACC-31").default_credential is True
    with api.session() as s:
        assert [e.actor_id for e in s.scalars(select(Event).where(Event.step == "sync"))] == ["knowledge"]
    # 默认口令覆盖到第 3 个站点：合成一条模式任务，两条待处理的点状任务并入后关闭
    assert [(c["title"], c["scope"], c["subject_name"], c["level"], c["site_count"], c["member_count"], c["status"]) for c in out["new_tasks"]] == [
        ("使用出厂默认口令", "pattern", "BIT公司", "high", 3, 3, "open")
    ]
    assert sorted(c["id"] for c in out["absorbed_tasks"]) == [nanjing.id, guangzhou.id]
    assert out["merged_tasks"] == []
    pattern = api.task("使用出厂默认口令", "BIT公司")
    new = next(f for f in api.members(pattern) if f.object_id == api.device("SW-ACC-31").id)
    assert (new.found_by, round(new.impact, 2), new.level) == ("security", 0.27, "medium")
    for old in (nanjing, guangzhou):
        t = next(t for t in api.tasks() if t.id == old.id)
        assert (t.status, t.resolution, t.merged_into) == ("done", "merged", pattern.id)
        assert api.members(t) == []
        assert [e.actor_id for e in events(api, t.id, "merge")] == ["aico"]
        assert api.situation("risk", t.id)["task"]["merged_into"] == {"world": "risk", "id": pattern.id}
    assert len(api.tasks()) == 12
    m = api.metrics()
    assert (m["open"], m["risks"], m["high_risks"], m["medium_risks"]) == (10, 8, 4, 4)
    assert len([f for f in api.findings() if f.status == "active"]) == 22
    assert api.post("/demo/events/E-DEFAULT-CRED").status_code == 409


def test_ac13_mgmt_exposed_event_makes_point_task(api):
    out = trigger(api, "E-MGMT-EXPOSED")
    # 只覆盖 2 个站点，不到模式的阈值
    assert [(c["title"], c["scope"], c["subject_name"], c["level"]) for c in out["new_tasks"]] == [
        ("管理面暴露在公网", "point", "南京站点", "high")
    ]
    assert out["absorbed_tasks"] == [] and out["merged_tasks"] == []
    f = api.members(api.task("管理面暴露在公网", "南京站点"))[0]
    assert (round(f.impact, 2), f.score) == (0.76, 76.0)
    assert api.task("管理面暴露在公网", "集团总部").status == "open"
    m = api.metrics()
    assert (m["open"], m["risks"], m["high_risks"], m["medium_risks"]) == (12, 10, 5, 5)


def test_ac13_link_down_after_fix(api):
    old = api.task("上联冗余失效", "集团总部")
    approve(api, old.id)
    assert available(api)["E-LINK-DOWN"] is True
    new = trigger(api, "E-LINK-DOWN", api.li)["new_tasks"]  # 李经理也可以触发
    assert len(new) == 1 and new[0]["title"] == "上联冗余失效" and new[0]["id"] != old.id
    assert next(t for t in api.tasks() if t.id == old.id).status == "done"
    assert api.task("上联冗余失效", "集团总部").status == "open"


def test_ac13_value_event_makes_pattern_task(api):
    point = api.task("Wi-Fi 6 改造机会", "集团总部")
    out = trigger(api, "E-AP-REPLACED")
    ap = api.device("AP-71-01")
    assert (ap.model, ap.wifi_standard) == ("AP-510", "wifi5")
    # 机会覆盖到第 3 个站点：集团总部的点状任务和广州的线索并入模式任务
    assert [(c["flow"], c["title"], c["scope"], c["subject_name"], c["grade"], c["score"], c["site_count"]) for c in out["new_tasks"]] == [
        ("value", "Wi-Fi 6 改造机会", "pattern", "BIT公司", "A", 4.05, 3)
    ]
    assert [c["id"] for c in out["absorbed_tasks"]] == [point.id]
    task = api.task("Wi-Fi 6 改造机会", "BIT公司")
    assert {(f.found_by, f.evaluated_by) for f in api.members(task)} == {("inspection", "value")}
    assert task.scoring["parts"] == {
        "customer_value": 4,
        "urgency": 5,
        "feasibility": 4,
        "orientation": 3,
        "ap_total": 8,
        "ap_wifi5": 6,
    }
    assert len([t for t in api.tasks() if t.flow == "risk"]) == 9  # 备件固件等于基线，没有新增风险
    m = api.metrics()
    assert (m["open"], m["value_ops"], m["leads"], m["risks"], m["high_risks"]) == (11, 2, 1, 9, 4)
    assert api.post("/demo/events/E-AP-REPLACED").status_code == 409

    api.post(f"/tasks/{task.id}/start")
    assert api.post(f"/tasks/{task.id}/decide", {"decision": "dismiss", "note": "客户暂无预算"}).status_code == 200
    t = api.task("Wi-Fi 6 改造机会", "BIT公司")
    assert (t.status, t.resolution) == ("done", "dismissed")
    assert member_status(api, t) == ["decided"] * 3
    with api.session() as s:
        assert aico.dispatch(s).new_tasks == []


def test_ac13_both_users_see_the_same_event_result(api):
    out = trigger(api, "E-AP-REPLACED", api.li)
    assert [(c["scope"], c["grade"]) for c in out["new_tasks"]] == [("pattern", "A")]
    assert len(out["absorbed_tasks"]) == 1 and out["leads"] == 0
    assert api.metrics(api.li) == api.metrics(api.chen)


def test_ac14_demo_reset(api):
    approve(api, api.task("上联冗余失效", "集团总部").id)
    api.post("/demo/events/E-DEFAULT-CRED")
    api.say("risk", api.task("管理面暴露在公网", "集团总部").id, "为什么")
    api.say("kanban", None, "只看安全风险")
    assert api.post("/demo/reset", user=api.li).status_code == 200

    assert seed_rows(api) == SEED_TASKS
    assert api.metrics() == SEED_METRICS
    with api.session() as s:
        assert list(s.scalars(select(Conversation))) == []
    for world in ("kanban", "risk"):
        assert api.get("/aico/conversations", world=world).json() == []


def test_device_list_groups_tenant_and_site(api):
    rows = api.get("/objects", type="device").json()
    core = next(row for row in rows if row["name"] == "SW-CORE-01")
    joy = next(row for row in rows if row["name"] == "JOY-SZ-CORE")
    assert (core["tenant_name"], core["parent_name"]) == ("BIT公司", "集团总部")
    assert (joy["tenant_name"], joy["parent_name"]) == ("Joy公司", "深圳海岸城店")
    places = [(row["tenant_name"], row["parent_name"]) for row in rows]
    # 同一站点的设备相邻，BIT公司 排在 Joy公司 前面
    assert len(places) == len(rows) == 111
    assert places == sorted(places, key=lambda place: (place[0], places.index(place)))
    assert places[0] == ("BIT公司", "集团总部")
    assert "Joy公司" in {tenant for tenant, _site in places}
    assert all(tenant for tenant, _site in places)
