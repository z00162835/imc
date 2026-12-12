"""AC-38：分析 Agent 的报告技能。假模型不联网。"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from pypdf import PdfReader
from sqlalchemy import func, select

from app.agents import aico_llm, analysis
from app.world.models import Device, Link, Report, Task, Turn
from app.world.query import World


class ScriptModel:
    name = "fake-report"

    def __init__(self, steps):
        self.steps = list(steps)

    def complete(self, system, user):
        if system is aico_llm.REWRITE_PROMPT:
            return {"rewritten": []}
        return dict(self.steps.pop(0) if self.steps else {"concept": ""})


def _pdf_text(raw: bytes) -> str:
    text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(raw)).pages)
    return "".join(text.split())


def _file(api, report_id):
    res = api.get(f"/agents/analysis/reports/{report_id}/file")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("application/pdf")
    assert ".pdf" in res.headers.get("content-disposition", "")
    return res.content


def test_ac38_tenant_report_opens_and_downloads_pdf(api):
    before = (api.facts(), api.task_state())
    joy = api.tenant("Joy公司")
    with api.session() as s:
        world = World(s)
        sites = world.sites(joy.id)
        devices = [d for site in sites for d in world.devices(site.id)]
    out = api.say("kanban", None, "给 Joy公司 出一份报告")
    assert out["turn"]["skill"] == "report"
    assert out["navigate"]["world"] == "tenant"
    assert out["navigate"]["id"] == joy.id
    assert "已由分析 Agent 生成报告" in out["turn"]["reply"]
    assert "可以下载" in out["turn"]["reply"]
    assert "Joy公司" in out["turn"]["reply"]
    labels = [step["label"] for step in out["turn"]["steps"]]
    assert "生成报告" in labels
    assert "查找对象" not in labels
    with api.session() as s:
        turn = s.get(Turn, out["turn"]["id"])
        trace = turn.composed["tool_trace"]
        assert [item["tool"] for item in trace] == ["reports.template", "reports.compose"]
        assert "Joy公司" in trace[-1]["summary"]
    text = _pdf_text(_file(api, out["turn"]["report_id"]))
    assert f"站点数：{len(sites)}" in text
    assert f"设备数：{len(devices)}" in text
    assert "Joy公司报告" in text
    again = api.say("tenant", joy.id, "生成报告")
    assert again["turn"]["report_id"] != out["turn"]["report_id"]
    listed = api.get("/agents/analysis/reports", params={"subject_type": "tenant", "subject_id": joy.id}).json()
    assert [item["id"] for item in listed] == [again["turn"]["report_id"], out["turn"]["report_id"]]
    assert api.get(f"/agents/analysis/reports/{out['turn']['report_id']}/file", api.li).status_code == 200
    assert (api.facts(), api.task_state()) == before
    with api.session() as s:
        assert s.scalar(select(func.count()).select_from(Task)) == 11
        assert s.scalar(select(func.count()).select_from(Device)) == 111
        assert s.scalar(select(func.count()).select_from(Link)) == 104


def test_ac38_device_pdf_report_keeps_focus(api):
    device = api.device("JOY-SZ-CORE")
    before = api.situation("device", device.id)["focus"]
    out = api.say("device", device.id, "生成一份 pdf 报告")
    assert out["navigate"] is None
    assert out["turn"]["kind"] == "answer"
    assert out["turn"]["skill"] == "report"
    assert api.situation("device", device.id)["focus"] == before
    text = _pdf_text(_file(api, out["turn"]["report_id"]))
    assert device.name in text
    assert device.firmware in text
    assert ("管理面暴露在公网：是" if device.mgmt_public_access else "管理面暴露在公网：否") in text
    assert ("使用出厂默认口令：是" if device.default_credential else "使用出厂默认口令：否") in text


def test_ac38_template_change_affects_only_later_pdfs(api):
    joy = api.tenant("Joy公司")
    bit = api.tenant("BIT公司")
    first = api.say("kanban", None, "给 Joy公司 出一份报告")
    old = _pdf_text(_file(api, first["turn"]["report_id"]))
    assert "线索：" in old
    body = api.get(f"/agents/analysis/templates/{joy.id}").json()
    for section in body["tenant"]:
        section["fields"] = [field for field in section["fields"] if field != "leads"]
    saved = api.http.put(f"/api/agents/analysis/templates/{joy.id}", headers=api.chen, json=body)
    assert saved.status_code == 200, saved.text
    second = api.say("tenant", joy.id, "生成报告")
    new = _pdf_text(_file(api, second["turn"]["report_id"]))
    assert "线索：" not in new
    assert "线索：" in _pdf_text(_file(api, first["turn"]["report_id"]))
    bit_body = api.get(f"/agents/analysis/templates/{bit.id}").json()
    assert any("leads" in section["fields"] for section in bit_body["tenant"])


def test_ac38_history_filter_and_missing_subject(api):
    site = api.site("深圳研发中心")
    made = api.say("site", site.id, "生成报告")
    sit = api.situation("agent", "analysis", report_type="site", report_subject=site.id)
    group = next(g for g in sit["related"] if g["group"] == "报告")
    assert any(site.name in item["label"] for item in group["items"])
    assert all("站点" in item["label"] for item in group["items"])
    with api.session() as s:
        report = s.get(Report, made["turn"]["report_id"])
        report.subject_id = 0
        s.commit()
    gone = api.situation("agent", "analysis", report_type="site", report_subject=0)
    row = next(g for g in gone["related"] if g["group"] == "报告")["items"][0]
    assert row["label"].endswith("（已不存在）")
    assert api.get(f"/agents/analysis/reports/{made['turn']['report_id']}/file").status_code == 200


def test_ac38_daily_schedule_runs_once_per_slot(api):
    sh = ZoneInfo("Asia/Shanghai")
    joy = api.tenant("Joy公司")
    analysis.use_clock(lambda: datetime(2026, 11, 29, 7, 30, tzinfo=sh))
    try:
        created = api.post(
            "/agents/analysis/schedules",
            {"subject_type": "tenant", "subject_id": joy.id, "cadence": "daily", "hour": 8},
        )
        assert created.status_code == 200, created.text
        assert created.json()["next_run_at"].startswith("2026-11-29T00:00:00") or "08:00" in created.json()["next_run_at"]
        early = api.post("/agents/analysis/schedules/run")
        assert early.json()["generated"] == []
        analysis.use_clock(lambda: datetime(2026, 11, 29, 8, 1, tzinfo=sh))
        ran = api.post("/agents/analysis/schedules/run")
        assert len(ran.json()["generated"]) == 1
        listed = api.get("/agents/analysis/reports", params={"subject_type": "tenant", "subject_id": joy.id}).json()
        assert [item["trigger"] for item in listed] == ["schedule"]
        nxt = api.get("/agents/analysis/schedules").json()[0]["next_run_at"]
        assert "2026-11-30" in nxt
        again = api.post("/agents/analysis/schedules/run")
        assert again.json()["generated"] == []
        listed = api.get("/agents/analysis/reports", params={"subject_type": "tenant", "subject_id": joy.id}).json()
        assert len(listed) == 1
    finally:
        analysis.use_clock(None)


def test_ac38_command_and_unknown_name_do_not_report(api):
    command = api.say("kanban", None, "下发命令")
    assert command["turn"].get("skill") != "report"
    assert "不能" in command["turn"]["reply"]
    assert command["navigate"] is None
    declined = api.say("kanban", None, "给出华为公司的报告")
    assert declined["turn"]["kind"] == "decline"
    assert declined["navigate"] is None
    assert declined["turn"].get("report_id") in (None, 0)
    model = api.say("kanban", None, "给出价值分析模型的综述")
    assert model["turn"]["skill"] == "model"


def test_ac38_term_skill_does_not_fail_when_routed_to_the_loop(api):
    aico_llm.use(
        ScriptModel(
            [
                {"route": "loop"},
                {"kind": "ask", "intent": "term", "objects": [], "term": "上联冗余"},
            ]
        )
    )
    out = api.say("kanban", None, "什么是上联冗余")
    assert out["turn"]["skill"] == "term"
    assert out["turn"]["kind"] == "answer"
    assert "上联" in out["turn"]["reply"]


def test_ac38_slash_menu_lists_only_builtin_skills(api):
    rows = api.get("/aico/skills").json()
    assert [row["id"] for row in rows] == ["report"]
    assert "报告" in rows[0]["description"]
    assert "lookup" not in {row["id"] for row in rows}


def test_ac38_default_template_is_read_before_compose(api):
    preset = api.get("/agents/analysis/template").json()
    assert [section["title"] for section in preset["site"]] == ["对象", "范围", "运行卫生", "风险与机会"]
    joy = api.tenant("Joy公司")
    copied = api.get(f"/agents/analysis/templates/{joy.id}").json()
    assert copied["site"] == preset["site"]


def test_ac38_report_names_site_and_lists_it(api):
    site = api.site("南京站点")
    out = api.say("kanban", None, "report 南京站点")
    assert out["turn"]["skill"] == "report"
    assert out["navigate"]["world"] == "site"
    assert out["navigate"]["id"] == site.id
    assert "已列入分析 Agent 的报告列表" in out["turn"]["reply"]
    labels = [step["label"] for step in out["turn"]["steps"]]
    assert labels.index("读取报告模板") < labels.index("生成报告")
    with api.session() as s:
        tools = [item["tool"] for item in s.get(Turn, out["turn"]["id"]).composed["tool_trace"]]
    assert tools == ["reports.template", "reports.compose"]
    text = _pdf_text(_file(api, out["turn"]["report_id"]))
    assert "南京站点报告" in text
    assert "所属租户：BIT公司" in text
    assert "运行卫生" in text
    assert "固件低于基线：" in text
    opened = api.situation("agent", "analysis")
    listed = next(item for item in next(g for g in opened["related"] if g["group"] == "报告")["items"])
    assert listed["label"] == f"站点 · {site.name}"
    sit = api.situation("agent", "analysis", report_type="site", report_subject=site.id)
    group = next(g for g in sit["related"] if g["group"] == "报告")
    assert any(item["label"] == f"站点 · {site.name}" for item in group["items"])
    assert all("站点" in item["label"] for item in group["items"])
    focused = api.say("agent", "analysis", "它发现了什么")
    assert focused["turn"]["kind"] == "focus"
    stayed = api.situation("agent", "analysis")
    kept = next(g for g in stayed["related"] if g["group"] == "报告")
    assert any(item["report_id"] == out["turn"]["report_id"] and item["label"] == f"站点 · {site.name}" for item in kept["items"])


def test_ac38_slash_report_invokes_builtin_skill(api):
    joy = api.tenant("Joy公司")
    named = api.say("kanban", None, "/report Joy公司")
    assert named["turn"]["skill"] == "report"
    assert named["navigate"]["world"] == "tenant"
    assert named["navigate"]["id"] == joy.id
    assert named["turn"]["report_id"]
    assert "可以下载" in named["turn"]["reply"]

    device = api.device("JOY-SZ-CORE")
    before = api.situation("device", device.id)["focus"]
    here = api.say("device", device.id, "/REPORT")
    assert here["navigate"] is None
    assert here["turn"]["kind"] == "answer"
    assert here["turn"]["skill"] == "report"
    assert api.situation("device", device.id)["focus"] == before

    bare = api.say("kanban", None, "/report")
    assert bare["turn"]["kind"] == "clarify"
    assert bare["turn"].get("report_id") in (None, 0)
    assert "报告覆盖租户、站点和设备" in bare["turn"]["reply"]

    timed = api.say("kanban", None, "/report 定时")
    assert "定时生成在分析 Agent 上设置" in timed["turn"]["reply"]
    assert api.get("/agents/analysis/schedules").json() == []

    other = api.say("kanban", None, "/lookup")
    assert other["turn"].get("skill") != "report"
    assert other["turn"].get("report_id") in (None, 0)

    with api.session() as s:
        world = World(s)
        sites = world.sites(joy.id)
        devices = [d for site in sites for d in world.devices(site.id)]
    body = f"概况\n站点数：{len(sites)}\n设备数：{len(devices)}\n这份报告按当前模板写成。"
    model = ScriptModel([{"tool": "template"}, {"body": body}])
    aico_llm.use(model)
    forced = api.say("kanban", None, "/report Joy公司")
    assert forced["turn"]["skill"] == "report"
    assert forced["navigate"]["id"] == joy.id
    assert model.steps == []
    written = _pdf_text(_file(api, forced["turn"]["report_id"]))
    assert "这份报告按当前模板写成" in written
    assert f"站点数：{len(sites)}" in written
    with api.session() as s:
        turn = s.get(Turn, forced["turn"]["id"])
        assert turn.composed["compose"] == "llm"
        assert [item["tool"] for item in turn.composed["tool_trace"]] == ["reports.template", "template", "reports.compose"]

    missed = ScriptModel([{"tool": "template"}, {"body": "站点数：999"}])
    aico_llm.use(missed)
    fallback = api.say("kanban", None, "/report Joy公司")
    plain = _pdf_text(_file(api, fallback["turn"]["report_id"]))
    assert "999" not in plain
    assert f"设备数：{len(devices)}" in plain
    with api.session() as s:
        assert s.get(Turn, fallback["turn"]["id"]).composed["compose"] == "template"


def test_ac38_schedule_is_not_created_from_dialogue(api):
    out = api.say("kanban", None, "定时给 Joy公司 出报告")
    assert "定时生成在分析 Agent 上设置" in out["turn"]["reply"]
    assert out["turn"].get("report_id") in (None, 0)
    assert api.get("/agents/analysis/schedules").json() == []
