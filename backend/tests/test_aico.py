"""AICO 的契约、状态、多条对话，以及事态内容（SPEC AC-9 到 AC-12）。"""

from __future__ import annotations

from app import definitions

from conftest import item_ids, labels

HQ_DOWNSTREAM = ("AC-01", "SW-ACC-01", "SW-ACC-02", "SW-ACC-03") + tuple(f"AP-01-0{i}" for i in range(1, 7))
ACC_01_APS = ("AP-01-01", "AP-01-02")


def dev(api, *names):
    return [f"device:{api.device(n).id}" for n in names]


def uplink_task(api):
    return api.task("上联冗余失效", "集团总部")


# ---------------------------------------------------------------- AC-9


def check_contract(api, world, sid, text):
    """说一句话前后：主体不变，任务不变，世界事实不变。"""
    tasks, facts = api.task_state(), api.facts()
    out = api.say(world, sid, text)
    assert api.task_state() == tasks
    assert api.facts() == facts
    if world != "kanban":
        assert str(out["situation"]["subject"]["id"]) == str(sid)
    return out


def test_ac9_risk_focus_on_uplinks(api):
    t = uplink_task(api)
    default = api.situation("risk", t.id)
    out = check_contract(api, "risk", t.id, "看上联")
    sit = out["situation"]
    assert out["turn"]["kind"] == "focus"
    assert sorted(sit["emphasis"]["edge_ids"]) == sorted(f"link:{l.id}" for l in api.uplinks("SW-CORE-01"))
    assert sit["related"] != default["related"] and sit["advice"] != default["advice"]
    assert sit["subject"] == default["subject"] and sit["task"] == default["task"]
    assert "GE0/0/2" in out["turn"]["reply"] and "故障" in out["turn"]["reply"]


def test_ac9_out_of_scope_and_unrecognized(api):
    t = uplink_task(api)
    api.say("risk", t.id, "看上联")
    before = api.situation("risk", t.id)
    out = check_contract(api, "risk", t.id, "换成 Wi-Fi 6 那个机会")
    assert out["turn"]["kind"] == "out_of_scope" and out["situation"] == before
    out = check_contract(api, "risk", t.id, "今天天气怎么样")
    assert out["turn"]["kind"] == "decline" and out["situation"] == before
    for world, sid in (("tenant", api.tenant().id), ("device", api.device("AC-01").id), ("agent", "aico"), ("kanban", None)):
        assert check_contract(api, world, sid, "今天天气怎么样")["turn"]["kind"] == "decline"


def test_ac9_failover_question_is_impact_not_out_of_scope(api):
    out = check_contract(api, "risk", uplink_task(api).id, "主备切换有什么影响")
    assert out["turn"]["kind"] == "focus"
    assert out["situation"]["focus"]["intent"] == "impact"


def test_ac9_tenant_rank(api):
    out = check_contract(api, "tenant", api.tenant().id, "哪个站点风险最多")
    sit = out["situation"]
    assert f"site:{api.site('集团总部').id}" in sit["emphasis"]["item_ids"]
    assert sorted(labels(sit, "风险")) == sorted(
        ["管理面暴露在公网 · 集团总部", "上联冗余失效 · 集团总部", "固件低于基线 · BIT公司"]
    )
    assert "集团总部" in out["turn"]["reply"] and "3" in out["turn"]["reply"]


def test_ac9_device_impact(api):
    out = check_contract(api, "device", api.device("SW-CORE-01").id, "它影响谁")
    sit = out["situation"]
    expected = sorted(dev(api, *HQ_DOWNSTREAM))
    assert sorted(sit["emphasis"]["node_ids"]) == expected
    assert sorted(item_ids(sit)) == expected


def test_ac9_agent_found(api):
    sit = check_contract(api, "agent", "inspection", "它发现了什么")["situation"]
    found = labels(sit)
    assert sorted(found) == [
        "Wi-Fi 6 改造机会 · 深圳海岸城店",
        "Wi-Fi 6 改造机会 · 集团总部",
        "固件低于基线 · BIT公司",
        "固件低于基线 · Joy公司",
    ]


def test_ac9_kanban_filter(api):
    out = check_contract(api, "kanban", None, "只看安全风险")
    ids = {
            api.task("管理面暴露在公网", "集团总部").id,
            api.task("管理面暴露在公网", "深圳海岸城店").id,
            api.task("使用出厂默认口令", "南京站点").id,
            api.task("使用出厂默认口令", "广州站点").id,
            api.task("使用出厂默认口令", "杭州湖滨社区店").id,
        }
    assert set(out["emphasis"]["item_ids"]) == ids
    # 类别不出指标；「高风险」对应风险组的「高」
    assert out["emphasis"]["metric_keys"] == []
    api.post("/aico/conversations", {"world": "kanban"})
    assert api.say("kanban", None, "只看高风险")["emphasis"]["metric_keys"] == ["high_risks"]


# ---------------------------------------------------------------- AC-10


def test_ac10_focus_is_per_subject(api):
    t = uplink_task(api)
    said = api.say("risk", t.id, "看上联")["situation"]
    assert api.situation("risk", t.id) == said
    assert api.situation("risk", api.task("管理面暴露在公网", "集团总部").id)["focus"] is None
    default = api.situation("risk", t.id, default="true")
    assert default["focus"] is None and default["emphasis"] is None


def test_ac10_follow_up_inherits_scope(api):
    t = uplink_task(api)
    api.say("risk", t.id, "看 SW-ACC-01")
    sit = api.say("risk", t.id, "影响")["situation"]
    assert sit["emphasis"]["node_ids"] == dev(api, *ACC_01_APS) and item_ids(sit) == dev(api, *ACC_01_APS)

    api.post("/aico/reset", {"world": "risk", "subject_id": t.id})
    sit = api.say("risk", t.id, "影响")["situation"]
    assert sorted(item_ids(sit)) == sorted(dev(api, *HQ_DOWNSTREAM))


def test_ac10_named_object_with_other_intent(api):
    out = api.say("risk", uplink_task(api).id, "SW-ACC-01 的影响")
    assert out["situation"]["focus"]["intent"] == "impact"
    assert item_ids(out["situation"]) == dev(api, *ACC_01_APS)


def test_ac10_tenant_follow_up(api):
    tid = api.tenant().id
    api.say("tenant", tid, "哪个站点风险最多")
    sit = api.say("tenant", tid, "安全")["situation"]
    assert labels(sit) == ["管理面暴露在公网 · 集团总部"]


def test_ac10_tenant_site_by_name(api):
    tid = api.tenant().id
    sit = api.say("tenant", tid, "看南京站点")["situation"]
    assert sit["focus"]["intent"] == "object"
    assert f"site:{api.site('南京站点').id}" in sit["emphasis"]["item_ids"]
    assert sorted(labels(sit, "设备")) == ["AP-21-01", "AP-21-02", "AP-21-03", "FW-EDGE-21", "SW-ACC-21", "SW-ACC-22", "SW-CORE-21"]
    assert labels(sit, "风险") == ["使用出厂默认口令 · 南京站点", "固件低于基线 · BIT公司"]

    api.post("/aico/conversations", {"world": "tenant"})
    sit = api.say("tenant", tid, "南京站点的安全风险")["situation"]
    assert sit["focus"]["intent"] == "category"
    assert labels(sit) == ["使用出厂默认口令 · 南京站点"]


def test_ac10_rank_is_fixed_at_turn_time(api):
    tid = api.tenant().id
    api.say("tenant", tid, "哪个站点风险最多")
    hq = api.site("集团总部").id
    for title in ("管理面暴露在公网", "上联冗余失效", "固件低于基线"):
        t = api.task(title, "集团总部" if title != "固件低于基线" else "BIT公司")
        api.post(f"/tasks/{t.id}/start")
        # 「固件低于基线」是模式任务，只批准集团总部这一批
        assert api.post(f"/tasks/{t.id}/approve", {"site_ids": [hq]}).status_code == 200
    sit = api.situation("tenant", tid)
    assert f"site:{api.site('集团总部').id}" in sit["emphasis"]["item_ids"]
    assert labels(sit, "风险") == []


def test_ac10_kanban_narrows(api):
    api.say("kanban", None, "只看安全风险")
    out = api.say("kanban", None, "集团总部")
    assert out["emphasis"]["item_ids"] == [api.task("管理面暴露在公网", "集团总部").id]
    assert api.get("/kanban").json()["emphasis"] == out["emphasis"]
    # 筛不出结果时保持原来的高亮
    kept = api.say("kanban", None, "上海站点")
    assert kept["emphasis"] == out["emphasis"]


def test_ac10_out_of_scope_keeps_focus_and_reset_clears(api):
    t = uplink_task(api)
    api.say("risk", t.id, "看上联")
    api.say("risk", t.id, "删除这个任务")
    api.say("risk", t.id, "你好")
    assert api.situation("risk", t.id)["focus"]["text"] == "看上联"

    conv = api.get("/aico/conversations", world="risk").json()[0]
    r = api.post("/aico/reset", {"world": "risk", "subject_id": t.id})
    assert r.json()["situation"]["focus"] is None
    assert api.situation("risk", t.id)["focus"] is None
    turns = api.get(f"/aico/conversations/{conv['id']}/turns").json()
    assert [x["kind"] for x in turns] == ["focus", "out_of_scope", "decline", "reset"]

    # 本来没有焦点时再重置：不增加轮，也不新建对话
    api.post("/aico/reset", {"world": "risk", "subject_id": t.id})
    assert len(api.get(f"/aico/conversations/{conv['id']}/turns").json()) == 4
    api.post("/aico/reset", {"world": "site", "subject_id": api.site("集团总部").id})
    assert api.get("/aico/conversations", world="site").json() == []


def test_ac10_focus_is_recomputed_from_current_facts(api):
    t = uplink_task(api)
    api.say("risk", t.id, "看上联")
    api.post(f"/tasks/{t.id}/start")
    api.post(f"/tasks/{t.id}/approve")
    sit = api.situation("risk", t.id)
    assert sit["focus"]["text"] == "看上联"
    edges = {e["id"]: e["status"] for e in sit["subject"]["graph"]["edges"]}
    assert [edges[i] for i in sit["emphasis"]["edge_ids"]] == ["up", "up"]
    assert all(i["detail"] == "正常" for g in sit["related"] if g["group"] == "上联" for i in g["items"])


# ---------------------------------------------------------------- AC-11


def test_ac11_multiple_conversations(api):
    t = uplink_task(api)
    assert api.get("/aico/conversations", world="risk").json() == []
    a = api.say("risk", t.id, "看 SW-ACC-01")["conversation"]
    listed = api.get("/aico/conversations", world="risk").json()
    assert [(c["id"], c["title"], c["turn_count"], c["is_current"]) for c in listed] == [(a["id"], "风险 · 上联冗余失效 · SW-ACC-01", 1, True)]

    b = api.post("/aico/conversations", {"world": "risk"}).json()
    assert b["id"] != a["id"] and b["is_current"] and b["turn_count"] == 0 and b["last_turn_at"] is None
    assert api.situation("risk", t.id)["focus"] is None
    assert len(api.get(f"/aico/conversations/{a['id']}/turns").json()) == 1
    assert api.post("/aico/conversations", {"world": "risk"}).json()["id"] == b["id"]
    assert len(api.get("/aico/conversations", world="risk").json()) == 2

    out = api.say("risk", t.id, "影响")
    assert out["conversation"]["id"] == b["id"] and out["conversation"]["title"] == "风险 · 上联冗余失效 · 影响"
    assert sorted(item_ids(out["situation"])) == sorted(dev(api, *HQ_DOWNSTREAM))

    assert api.post(f"/aico/conversations/{a['id']}/select").json()["is_current"] is True
    assert api.situation("risk", t.id)["focus"]["text"] == "看 SW-ACC-01"
    assert [x["text"] for x in api.get(f"/aico/conversations/{a['id']}/turns").json()] == ["看 SW-ACC-01"]
    out = api.say("risk", t.id, "影响")
    assert out["conversation"]["id"] == a["id"]
    assert item_ids(out["situation"]) == dev(api, *ACC_01_APS)
    assert len(api.get(f"/aico/conversations/{b['id']}/turns").json()) == 1
    # 甲刚被追问，对话列表按最后一轮从新到旧，甲在乙前面
    assert [c["id"] for c in api.get("/aico/conversations", world="risk").json()] == [a["id"], b["id"]]


def test_ac11_kanban_and_world_isolation(api):
    c = api.say("kanban", None, "只看安全风险")
    assert api.get("/kanban").json()["emphasis"] is not None
    api.post("/aico/conversations", {"world": "kanban"})
    assert api.get("/kanban").json()["emphasis"] is None
    api.post(f"/aico/conversations/{c['conversation']['id']}/select")
    assert api.get("/kanban").json()["emphasis"] == c["emphasis"]

    api.say("risk", uplink_task(api).id, "看上联")
    assert api.get("/aico/conversations", world="tenant").json() == []
    assert len(api.get("/aico/conversations", world="kanban").json()) == 2
    assert len(api.get("/aico/conversations", world="risk").json()) == 1
    assert api.get("/kanban").json()["emphasis"] == c["emphasis"]


def test_ac11_conversations_are_private(api):
    t = uplink_task(api)
    conv = api.say("risk", t.id, "看上联")["conversation"]
    assert api.get("/aico/conversations", api.li, world="risk").json() == []
    assert api.situation("risk", t.id, api.li)["focus"] is None
    assert api.post(f"/aico/conversations/{conv['id']}/select", user=api.li).status_code == 404
    assert api.get(f"/aico/conversations/{conv['id']}/turns", api.li).status_code == 404
    # 每个用户在自己的对话里说话
    assert api.say("risk", t.id, "为什么", api.li)["turn"]["kind"] == "focus"


# ---------------------------------------------------------------- AC-12


def test_ac12_related_groups_and_agents(api):
    sit = api.situation("tenant", api.tenant().id)
    groups = [g["group"] for g in sit["related"]]
    assert groups == ["站点", "成立的事态", "风险", "价值", "线索"]
    findings = next(g["items"] for g in sit["related"] if g["group"] == "成立的事态")
    assert len(findings) == 13
    assert all(i["link"] for i in findings)
    assert any(i["link"]["world"] == "risk" for i in findings)
    assert any(i["link"]["world"] == "lead" for i in findings)
    # 站点世界不加「成立的事态」
    site_groups = [g["group"] for g in api.situation("site", api.site("集团总部").id)["related"]]
    assert "成立的事态" not in site_groups
    agents = api.get("/agents").json()
    assert [a["id"] for a in agents] == ["aico", "risk", "value", "analysis", "fault", "inspection", "security", "knowledge"]
    for a in agents:
        sit = api.situation("agent", a["id"])
        groups = ["定义", "任务", "事件", "协作成员"]
        if a["id"] == "analysis":
            groups.append("报告")
        assert [g["group"] for g in sit["related"]] == groups
        assert len(sit["subject"]["graph"]["nodes"]) == 10


def test_ac12_definition_copy_in_default_situations(api):
    assert len(api.tasks()) == 11
    for t in api.tasks():
        d = definitions.get(t.definition_id)
        sit = api.situation(t.flow, t.id)
        facts = {f["key"]: f["value"] for f in sit["subject"]["facts"]}
        name = facts["target"]
        assert sit["subject"]["summary"] == d.description and sit["subject"]["title"] == f"{d.name} · {name}"
        assert facts["goal"] == d.goal_for(t.scope, name) == sit["task"]["goal"] and "{主体}" not in facts["goal"]
        assert len([k for k in facts if k.startswith("member:")]) == len(api.members(t))
        advice = sit["advice"]["explanation"] + "".join(x["text"] for x in sit["advice"]["steps"])
        for part in (d.basis, f"{d.treatment_label}：{d.treatment}", f"{d.review_label}：{d.review}"):
            assert part in advice
        assert sit["task"]["allowed_ops"] == ["start"]
        assert api.situation(t.flow, t.id, api.li)["task"]["allowed_ops"] == ["start"]


def test_ac12_task_graph_follows_the_subject(api):
    point = api.situation("risk", api.task("上联冗余失效", "集团总部").id)["subject"]["graph"]
    assert len(point["nodes"]) == 12 and [n["label"] for n in point["nodes"] if n["highlight"]] == ["SW-CORE-01"]
    pattern = api.situation("risk", api.task("固件低于基线", "BIT公司").id)["subject"]["graph"]
    assert [n["kind"] for n in pattern["nodes"]] == ["tenant"] + ["site"] * 8
    assert [n["label"] for n in pattern["nodes"] if n["highlight"]] == [
        "集团总部", "南京站点", "上海站点", "广州站点", "杭州站点", "武汉站点",
    ]


# ---------------------------------------------------------------- 模式任务里的对话


def test_ac9_pattern_task_can_name_a_site(api):
    t = api.task("固件低于基线", "BIT公司")
    out = check_contract(api, "risk", t.id, "看南京")
    sit = out["situation"]
    assert sit["focus"]["intent"] == "object"
    nanjing = api.site("南京站点").id
    assert sit["emphasis"]["node_ids"] == dev(api, "SW-CORE-21") + [f"site:{nanjing}"]
    assert "SW-CORE-21" in out["turn"]["reply"]
    # 后一句承接：指代范围是南京站点里的成员设备
    sit = api.say("risk", t.id, "影响")["situation"]
    assert sorted(item_ids(sit)) == sorted(dev(api, "SW-ACC-21", "SW-ACC-22", "AP-21-01", "AP-21-02", "AP-21-03"))
    # 没有焦点时，指代范围是全部成员设备
    api.post("/aico/reset", {"world": "risk", "subject_id": t.id})
    sit = api.say("risk", t.id, "为什么")["situation"]
    assert len(sit["emphasis"]["fact_keys"]) == 7
    assert any("SW-CORE-21：严重度 50（一般）× 影响面 0.65" in x["text"] for x in sit["advice"]["steps"])


def test_parallel_uplinks_are_separate_edges_with_ports(api):
    sit = api.situation("site", api.site("集团总部").id)
    core, fw = dev(api, "SW-CORE-01", "FW-EDGE-01")
    edges = [e for e in sit["subject"]["graph"]["edges"] if e["target"] == core and e["source"] == fw]
    assert sorted((e["label"], e["status"]) for e in edges) == [
        ("GE0/0/1 ↔ GE0/0/1", "up"),
        ("GE0/0/2 ↔ GE0/0/2", "down"),
    ]
