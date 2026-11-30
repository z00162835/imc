"""归并和升级、分批审核、评分、线索和可见性（SPEC AC-17 到 AC-20）。"""

from __future__ import annotations

from sqlalchemy import select

from app.world.models import Event

from conftest import labels

BASELINE = {"SW-5800": "7.2.3", "SW-3600": "6.4.1", "AC-6600": "5.1.0"}


def firmware_task(api):
    return api.task("固件低于基线", "BIT公司")


def site_ids(api, *names):
    return [api.site(n).id for n in names]


def at_baseline(api, *names):
    return [api.device(n).firmware == BASELINE[api.device(n).model] for n in names]


def merge_events(api, task_id):
    with api.session() as s:
        return [e.summary for e in s.scalars(select(Event).where(Event.task_id == task_id, Event.step == "merge").order_by(Event.id))]


# ---------------------------------------------------------------- AC-17 归并和升级


def test_ac17_new_finding_merges_into_open_point_task(api):
    task = api.task("使用出厂默认口令", "南京站点")
    result = api.change("SW-ACC-21", default_credential=True)
    assert result.new_tasks == [] and [t.id for t in result.merged_tasks] == [task.id]
    assert {f.object_id for f in api.members(task)} == {api.device("SW-CORE-21").id, api.device("SW-ACC-21").id}
    assert len(api.tasks()) == 11
    assert len(merge_events(api, task.id)) == 1 and "SW-ACC-21" in merge_events(api, task.id)[0]
    t = api.task("使用出厂默认口令", "南京站点")
    assert (t.title, t.goal, t.subject_id, t.level) == (task.title, task.goal, task.subject_id, "high")


def test_ac17_new_finding_merges_into_open_pattern_task(api):
    task = firmware_task(api)
    result = api.change("SW-CORE-51", firmware="7.1.9")
    assert result.new_tasks == [] and [t.id for t in result.merged_tasks] == [task.id]
    card = next(c for c in api.get("/tasks", flow="risk").json() if c["id"] == task.id)
    assert (card["site_count"], card["member_count"]) == (7, 8)


def test_ac17_processing_task_is_not_grown_or_absorbed(api):
    nanjing = api.task("使用出厂默认口令", "南京站点")
    api.post(f"/tasks/{nanjing.id}/start")
    # 同一站点的新事态不并入处理中的任务：另起一条点状任务
    result = api.change("SW-ACC-21", default_credential=True)
    assert [(t.scope, t.subject_id) for t in result.new_tasks] == [("point", api.site("南京站点").id)]
    assert len(api.members(nanjing)) == 1
    # 数站点时不数处理中的事态。可归并的有南京（新任务）、广州、上海，达到 3 个站点
    out = api.post("/demo/events/E-DEFAULT-CRED").json()
    assert [c["scope"] for c in out["new_tasks"]] == ["pattern"] and len(out["absorbed_tasks"]) == 2
    pattern = api.task("使用出厂默认口令", "BIT公司")
    assert len(api.members(pattern)) == 3
    t = next(t for t in api.tasks() if t.id == nanjing.id)
    assert (t.status, t.resolution) == ("processing", None) and len(api.members(t)) == 1


def test_ac17_two_sites_stay_point_tasks(api):
    nanjing = api.task("使用出厂默认口令", "南京站点")
    api.post(f"/tasks/{nanjing.id}/start")
    out = api.post("/demo/events/E-DEFAULT-CRED").json()
    # 南京在处理中，可归并的只有广州和上海两个站点
    assert [(c["scope"], c["subject_name"], c["level"]) for c in out["new_tasks"]] == [("point", "上海站点", "medium")]
    assert out["absorbed_tasks"] == []
    assert api.task("使用出厂默认口令", "广州站点").status == "open"


# ---------------------------------------------------------------- AC-18 分批审核和执行


def batches(sit):
    return [(b["site_name"], b["stage"], b["pending"], b["suggested"]) for b in sit["task"]["batches"]]


def test_ac18_batches_follow_suggested_order(api):
    task = firmware_task(api)
    sit = api.situation("risk", task.id)
    assert batches(sit) == [
        ("广州站点", 1, True, True),
        ("杭州站点", 1, True, True),
        ("武汉站点", 1, True, True),
        ("上海站点", 2, True, False),
        ("南京站点", 2, True, False),
        ("集团总部", 3, True, False),
    ]
    assert any("广州站点、杭州站点、武汉站点 → 上海站点、南京站点 → 集团总部" in s["text"] for s in sit["advice"]["steps"])
    # 动作不中断业务的任务只有一个阶段
    assert [b["stage"] for b in api.situation("risk", api.task("上联冗余失效", "集团总部").id)["task"]["batches"]] == [1]


def test_ac18_approve_executes_only_the_approved_batch(api):
    task = firmware_task(api)
    api.post(f"/tasks/{task.id}/start")
    sit = api.post(f"/tasks/{task.id}/approve", {"note": "先做分支"}).json()
    # 默认是建议顺序里的下一批：三个一般站点
    assert at_baseline(api, "SW-CORE-41", "SW-ACC-41", "SW-CORE-61", "SW-ACC-71") == [True] * 4
    assert at_baseline(api, "SW-CORE-31", "SW-CORE-21", "AC-01") == [False] * 3
    assert sit["task"]["status"] == "processing" and sit["task"]["allowed_ops"] == ["approve", "reject"]
    assert [b[2:] for b in batches(sit)] == [(False, False)] * 3 + [(True, True)] * 2 + [(True, False)]
    t = firmware_task(api)
    assert (t.approved_by, t.approved_sites) == (None, None)
    assert sorted(f.status for f in api.members(t)) == ["active"] * 3 + ["resolved"] * 4

    # 已完成的批次不能再批准；不属于这条任务的站点也不行
    for bad in (site_ids(api, "广州站点"), site_ids(api, "成都站点")):
        assert api.post(f"/tasks/{task.id}/approve", {"site_ids": bad}).status_code == 422
    # 用户可以自己选批次
    sit = api.post(f"/tasks/{task.id}/approve", {"site_ids": site_ids(api, "集团总部")}).json()
    assert at_baseline(api, "AC-01", "SW-CORE-31", "SW-CORE-21") == [True, False, False]
    assert sit["task"]["status"] == "processing"

    sit = api.post(f"/tasks/{task.id}/approve", {}).json()
    assert at_baseline(api, "SW-CORE-31", "SW-CORE-21") == [True, True]
    assert (sit["task"]["status"], sit["task"]["resolution"]) == ("done", "verified")
    assert all(not b["pending"] for b in sit["task"]["batches"])


def test_ac18_reject_keeps_finished_batches(api):
    task = firmware_task(api)
    api.post(f"/tasks/{task.id}/start")
    api.post(f"/tasks/{task.id}/approve", {})
    before = api.facts()
    assert api.post(f"/tasks/{task.id}/reject", {"reason": "区域站点等下个窗口"}).status_code == 200
    t = firmware_task(api)
    assert (t.status, t.reject_count) == ("open", 1) and api.facts() == before
    assert sorted(f.status for f in api.members(t)) == ["active"] * 3 + ["resolved"] * 4
    # 广州的事态已经不成立，站点世界里不再列这条任务
    assert labels(api.situation("site", api.site("广州站点").id), "风险") == ["使用出厂默认口令 · 广州站点"]
    assert "固件低于基线 · BIT公司" in labels(api.situation("site", api.site("南京站点").id), "风险")


# ---------------------------------------------------------------- AC-19 评分

RISK_RATINGS = {
    ("R-SEC-01", "FW-EDGE-01"): (0.94, 94.0, "high"),
    ("R-AVL-01", "SW-CORE-01"): (0.86, 68.9, "high"),
    ("R-SEC-02", "SW-CORE-21"): (0.65, 58.6, "high"),
    ("R-SEC-02", "SW-ACC-41"): (0.20, 18.0, "medium"),
    ("R-VER-01", "SW-CORE-21"): (0.65, 32.6, "medium"),
    ("R-VER-01", "SW-CORE-31"): (0.54, 26.8, "low"),
    ("R-VER-01", "AC-01"): (0.47, 23.5, "low"),
    ("R-VER-01", "SW-CORE-41"): (0.30, 15.0, "low"),
    ("R-VER-01", "SW-CORE-61"): (0.30, 15.0, "low"),
    ("R-VER-01", "SW-ACC-41"): (0.20, 10.0, "low"),
    ("R-VER-01", "SW-ACC-71"): (0.20, 10.0, "low"),
    ("R-SEC-01", "JOY-SZ-FW"): (0.62, 62.5, "high"),
    ("R-AVL-01", "JOY-SH-CORE"): (0.55, 43.8, "medium"),
    ("R-SEC-02", "JOY-HZ-ACC1"): (0.16, 14.4, "medium"),
    ("R-VER-01", "JOY-GD-CORE"): (0.68, 34.2, "medium"),
    ("R-VER-01", "JOY-GZ-CORE"): (0.32, 16.0, "low"),
    ("R-VER-01", "JOY-CD-CORE"): (0.32, 16.0, "low"),
}


def test_ac19_risk_ratings(api):
    with api.session() as s:
        names = {d.id: d.name for d in s.scalars(select(type(api.device("AC-01"))))}
    got = {
        (f.definition_id, names[f.object_id]): (round(f.impact, 2), f.score, f.level)
        for f in api.findings()
        if f.object_type == "device"
    }
    assert got == RISK_RATINGS


def test_ac19_site_criticality_and_formula_are_shown(api):
    crit = {o["name"]: o["criticality"] for o in api.get("/objects", type="site").json()}
    assert crit == {
        "集团总部": "core",
        "深圳研发中心": "core",
        "南京站点": "important",
        "上海站点": "important",
        "广州站点": "general",
        "成都站点": "general",
        "杭州站点": "general",
        "武汉站点": "general",
        "Joy总部数据中心": "core",
        "华南配送中心": "important",
        "华东配送中心": "important",
        "深圳海岸城店": "important",
        "上海南京路店": "important",
        "广州北京路店": "general",
        "成都春熙路店": "general",
        "杭州湖滨社区店": "general",
    }
    facts = {f["key"]: f["value"] for f in api.situation("site", api.site("深圳研发中心").id)["subject"]["facts"]}
    assert facts["criticality"] == "核心（BIA 80.5）"

    task = api.task("管理面暴露在公网", "集团总部")
    for user in (api.chen, api.li):  # 风险评分不读伙伴导向，两类用户看到的一样
        sit = api.situation("risk", task.id, user)
        assert "严重度 100（严重）× 影响面 0.94（大；站点 BIA 94 ÷ 100 × 影响半径 1.00）= 风险分 94.0，查矩阵为高" in sit["advice"]["explanation"]
        assert sit["task"]["level"] == "high"
    members = api.situation("risk", firmware_task(api).id)["task"]["batches"]
    assert [m["name"] for b in members for m in b["members"]] == [
        "SW-CORE-41", "SW-ACC-41", "SW-CORE-61", "SW-ACC-71", "SW-CORE-31", "SW-CORE-21", "AC-01",
    ]


def test_ac19_opportunity_score(api):
    task = api.task("Wi-Fi 6 改造机会", "集团总部")
    assert (task.score, task.grade) == (3.5, "B")
    sit = api.situation("value", task.id)
    facts = {f["key"]: f["value"] for f in sit["subject"]["facts"]}
    assert (facts["score"], facts["grade"]) == ("3.5", "B 级")
    assert "商机得分 3.5（B 级）" in sit["advice"]["summary"]
    assert "客户价值 3：集团总部的 6 台 AP 里有 4 台是 Wi-Fi 5。" in [x["text"] for x in sit["advice"]["steps"]]
    assert "商机得分 = 客户价值 3 × 30% + 紧迫度 5 × 25% + 成交可行性 3 × 25% + 伙伴导向匹配度 3 × 20% = 3.5，B 级" in sit["advice"]["explanation"]
    assert sit["task"]["batches"][0]["members"][0]["name"] == "集团总部"
    joy = api.task("Wi-Fi 6 改造机会", "深圳海岸城店")
    assert (joy.score, joy.grade) == (3.3, "B")


# ---------------------------------------------------------------- AC-20 线索和可见性


def test_ac20_c_grade_opportunity_is_a_lead(api):
    lead = next(f for f in api.findings() if f.task_id is None)
    assert (lead.definition_id, lead.object_id, lead.score, lead.scoring["grade"]) == (
        "V-WIFI-01",
        api.site("广州站点").id,
        2.8,
        "C",
    )
    assert labels(api.situation("tenant", api.tenant().id), "线索") == ["Wi-Fi 6 改造机会 · 广州站点"]
    site = api.situation("site", api.site("广州站点").id)
    assert labels(site, "线索") == ["Wi-Fi 6 改造机会 · 广州站点"] and labels(site, "价值") == []
    assert {f["key"]: f["value"] for f in site["subject"]["facts"]}["leads"] == "1"


def test_ac20_both_users_see_value_and_leads(api):
    assert api.metrics(api.li) == api.metrics(api.chen)
    assert api.get("/tasks", api.li, flow="value").json() == api.get("/tasks", flow="value").json()
    roles = {u["name"]: (u["title"], u["role"], u["org_name"]) for u in api.http.get("/api/bootstrap").json()["users"]}
    assert roles == {"陈工": ("服务工程师", "engineer", "岭南智网"), "李经理": ("服务经理", "manager", "岭南智网")}
    advice = api.situation("site", api.site("广州站点").id, api.li)["advice"]
    assert "另有 1 条线索" in advice["summary"]
    assert advice["steps"][-1]["link"] == {"world": "lead", "id": lead_of(api).id}
    # 设备上没有机会，建议里不提线索
    assert "线索" not in api.situation("device", api.device("AP-41-01").id)["advice"]["summary"]


# ---------------------------------------------------------------- AC-21 线索池和转化


def lead_of(api):
    return next(f for f in api.findings() if f.task_id is None and f.status == "active")


def pool(api, user=None):
    return api.get("/leads", user).json()


def test_ac21_lead_pool(api):
    lead = lead_of(api)
    joy = next(f for f in api.findings() if f.task_id is None and f.site_id == api.site("杭州湖滨社区店").id)
    expected = [
        {"id": lead.id, "title": "Wi-Fi 6 改造机会", "site_id": api.site("广州站点").id, "site_name": "广州站点", "tenant_name": "BIT公司", "score": 2.8, "grade": "C"},
        {"id": joy.id, "title": "Wi-Fi 6 改造机会", "site_id": joy.site_id, "site_name": "杭州湖滨社区店", "tenant_name": "Joy公司", "score": 2.8, "grade": "C"},
    ]
    assert pool(api) == expected and pool(api, api.li) == expected
    sites = {o["name"]: o["leads"] for o in api.get("/objects", type="site").json()}
    assert sites["广州站点"] == 1 and sites["杭州湖滨社区店"] == 1 and sum(sites.values()) == 2
    assert api.get("/objects", type="tenant").json()[0]["leads"] == 1

    sit = api.situation("lead", lead.id)
    assert sit["subject"]["title"] == "Wi-Fi 6 改造机会 · 广州站点" and sit["task"] is None
    assert (sit["lead"]["grade"], sit["lead"]["score"], sit["lead"]["allowed_ops"]) == ("C", 2.8, [])
    assert "商机得分 = 客户价值 4 × 30% + 紧迫度 1 × 25% + 成交可行性 3 × 25% + 伙伴导向匹配度 3 × 20% = 2.8，C 级" in sit["advice"]["explanation"]
    assert "由经理决定" in sit["advice"]["summary"]
    assert [n["label"] for n in sit["subject"]["graph"]["nodes"] if n["highlight"]] == ["AP-41-01"]
    assert api.situation("lead", lead.id, api.li)["lead"]["allowed_ops"] == ["convert", "shelve"]
    # 线索条目指向线索池里的这一条
    tenant = api.situation("tenant", api.tenant().id)
    assert [i["link"] for g in tenant["related"] if g["group"] == "线索" for i in g["items"]] == [{"world": "lead", "id": lead.id}]

    # 在线索上和 AICO 对话：只调整关注点
    tasks, facts = api.task_state(), api.facts()
    out = api.say("lead", lead.id, "为什么")
    assert out["turn"]["kind"] == "focus" and "2.8" in out["turn"]["reply"]
    assert out["situation"]["emphasis"]["node_ids"] == [f"device:{api.device('AP-41-01').id}"]
    assert api.say("lead", lead.id, "今天天气怎么样")["turn"]["kind"] == "decline"
    assert (api.task_state(), api.facts()) == (tasks, facts) and len(pool(api)) == 2


def test_ac21_engineer_cannot_convert_or_shelve(api):
    lead = lead_of(api)
    for op in ("convert", "shelve"):
        assert api.post(f"/leads/{lead.id}/{op}").status_code == 403
    assert len(pool(api)) == 2 and len(api.tasks()) == 11
    assert api.post("/leads/999/convert", user=api.li).status_code == 404
    risk_finding = next(f for f in api.findings() if f.definition_id == "R-SEC-01")
    assert api.post(f"/leads/{risk_finding.id}/convert", user=api.li).status_code == 404


def test_ac21_manager_converts_lead(api):
    lead = lead_of(api)
    r = api.post(f"/leads/{lead.id}/convert", user=api.li)
    assert r.status_code == 200, r.text
    sit = r.json()
    assert (sit["world"], sit["task"]["status"], sit["task"]["grade"], sit["task"]["scope"]) == ("value", "open", "C", "point")
    task = api.task("Wi-Fi 6 改造机会", "广州站点")
    assert [f.id for f in api.members(task)] == [lead.id] and task.score == 2.8
    with api.session() as s:
        ev = [(e.actor_type, e.step) for e in s.scalars(select(Event).where(Event.task_id == task.id).order_by(Event.id))]
    assert ev == [("agent", "push"), ("user", "convert")]
    m = api.metrics()
    assert [x["site_name"] for x in pool(api)] == ["杭州湖滨社区店"]
    assert (m["value_ops"], m["leads"], m["open"]) == (3, 1, 12)
    assert api.post(f"/leads/{lead.id}/convert", user=api.li).status_code == 409
    assert api.get("/situations", world="lead", id=lead.id).status_code == 404
    with api.session() as s:
        from app.agents import aico

        assert aico.dispatch(s).new_tasks == []

    # 工程师接手并采纳
    assert api.post(f"/tasks/{task.id}/start").status_code == 200
    assert api.post(f"/tasks/{task.id}/decide", {"decision": "adopt"}).status_code == 200
    t = api.task("Wi-Fi 6 改造机会", "广州站点")
    assert (t.status, t.resolution) == ("done", "adopted")


def test_ac21_converted_lead_joins_pattern_task(api):
    api.post(f"/leads/{lead_of(api).id}/convert", user=api.li)
    out = api.post("/demo/events/E-AP-REPLACED").json()
    assert [(c["scope"], c["grade"], c["site_count"]) for c in out["new_tasks"]] == [("pattern", "A", 3)]
    assert sorted(c["subject_name"] for c in out["absorbed_tasks"]) == ["广州站点", "集团总部"]


def test_ac21_manager_shelves_lead(api):
    lead = lead_of(api)
    assert api.post(f"/leads/{lead.id}/shelve", user=api.li).status_code == 200
    f = next(f for f in api.findings() if f.id == lead.id)
    assert (f.status, f.task_id) == ("decided", None)
    with api.session() as s:
        assert [e.actor_type for e in s.scalars(select(Event).where(Event.step == "shelve"))] == ["user"]
        from app.agents import aico

        result = aico.dispatch(s)
        assert result.new_tasks == [] and result.leads == []
    assert [x["site_name"] for x in pool(api)] == ["杭州湖滨社区店"] and api.metrics()["leads"] == 1 and len(api.tasks()) == 11
    assert api.post(f"/leads/{lead.id}/shelve", user=api.li).status_code == 409
    # 搁置的线索不再参与归并：机会只覆盖集团总部和武汉两个站点，不合成模式任务
    out = api.post("/demo/events/E-AP-REPLACED").json()
    assert (out["new_tasks"], out["absorbed_tasks"], out["leads"]) == ([], [], 1)
    assert [x["site_name"] for x in pool(api)] == ["杭州湖滨社区店", "武汉站点"]
