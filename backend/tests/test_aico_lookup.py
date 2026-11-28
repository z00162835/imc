"""AC-30：世界检索、外网补充和跨世界打开对象。假模型和假搜索，不联网。"""

from __future__ import annotations

import json

import pytest

from app.agents import aico_llm, aico_search
from app.world.query import World


class ScriptModel:
    """按脚本回答。脚本里的 `web` / `find` 表示要求工具，其余字典原样返回。"""

    name = "fake-lookup"

    def __init__(self, steps):
        self.steps = list(steps)
        self.calls = 0

    def complete(self, system, user):
        self.calls += 1
        step = self.steps.pop(0) if self.steps else {"concept": ""}
        return dict(step)


class RecordingSearch:
    def __init__(self, hits=None):
        self.queries = []
        self.hits = hits or [
            {"title": "核心交换机简介", "url": "https://example.invalid/core", "excerpt": "负责把站内流量转发到出口。"}
        ]

    def search(self, query):
        self.queries.append(query)
        return list(self.hits)


@pytest.fixture
def search():
    fake = RecordingSearch()
    aico_search.use(fake)
    yield fake
    aico_search.reset()


def _facts(api):
    return api.facts(), api.task_state()


def test_ac30_unique_device_opens_its_page(api):
    before = _facts(api)
    kanban = api.get("/kanban").json()["emphasis"]
    dev = api.device("JOY-SZ-CORE")
    out = api.say("kanban", None, "JOY-SZ-CORE 是什么")
    assert out["navigate"] == {"world": "device", "id": dev.id, "conversation_id": out["conversation"]["id"]}
    assert out["conversation"]["world"] == "device"
    assert out["turn"]["world"] == "device"
    assert out["turn"]["text"] == "JOY-SZ-CORE 是什么"
    assert "JOY-SZ-CORE" in out["turn"]["reply"]
    assert out["situation"]["subject"]["id"] == dev.id
    assert api.get("/kanban").json()["emphasis"] == kanban
    listed = api.get("/aico/conversations", world="kanban").json()
    assert all(c["turn_count"] == 0 for c in listed) or listed == []
    assert _facts(api) == before


def test_ac30_joy_opens_the_tenant_not_a_kanban_filter(api):
    joy = api.tenant("Joy公司")
    out = api.say("kanban", None, "只看 Joy")
    assert out["navigate"]["world"] == "tenant" and out["navigate"]["id"] == joy.id
    assert "emphasis" not in out or out.get("emphasis") is None
    kanban = api.get("/kanban").json()
    assert kanban["emphasis"] is None


def test_ac30_class_lists_five_per_tenant_and_keeps_concept(api, search):
    model = ScriptModel(
        [
            {"route": "loop"},
            {"kind": "unclear"},
            {"tool": "web", "query": "核心交换机是什么"},
            {"concept": "核心交换机负责把站内流量转发到出口。"},
        ]
    )
    aico_llm.use(model)
    out = api.say("kanban", None, "什么是核心交换机")
    assert out["navigate"] is None
    reply = out["turn"]["reply"]
    assert "共" in reply and "还有" in reply
    with api.session() as s:
        world = World(s)
        groups: dict[str, list[str]] = {}
        for device in world.devices():
            if device.role == "core" and device.kind == "switch":
                tenant = world.tenant(world.site(device.site_id).tenant_id).name
                groups.setdefault(tenant, []).append(device.name)
    for names in groups.values():
        names.sort()
        assert names[0] in reply
        assert names[5] not in reply
    assert out["turn"]["concept"] == "核心交换机负责把站内流量转发到出口。"
    assert out["turn"]["sources"] == [{"title": "核心交换机简介", "url": "https://example.invalid/core"}]
    blob = json.dumps(out, ensure_ascii=False)
    assert "负责把站内流量转发到出口。" in blob
    assert "excerpt" not in blob
    assert search.queries == ["核心交换机是什么"]


def test_ac30_bare_core_states_both_counts(api):
    out = api.say("kanban", None, "什么是核心")
    assert out["navigate"] is None
    with api.session() as s:
        world = World(s)
        sites = sum(1 for site in world.sites() if world.criticality(site) == "core")
        switches = sum(1 for device in world.devices() if device.role == "core" and device.kind == "switch")
    assert f"核心站点有 {sites} 个" in out["turn"]["reply"]
    assert f"核心交换机有 {switches} 台" in out["turn"]["reply"]


def test_ac30_ambiguous_name_lists_candidates(api):
    out = api.say("kanban", None, "SW-CORE 是哪台")
    assert out["navigate"] is None
    assert "SW-CORE-01" in out["turn"]["reply"]
    assert "还有" in out["turn"]["reply"] or "SW-CORE-21" in out["turn"]["reply"]


def test_ac30_missing_capability_does_not_jump(api):
    before = _facts(api)
    out = api.say("kanban", None, "怎么查 JOY-SZ-CORE 的命令")
    assert out["navigate"] is None
    assert "JOY-SZ-CORE" in out["turn"]["reply"]
    assert "不能" in out["turn"]["reply"]
    assert "show " not in out["turn"]["reply"] and "ssh" not in out["turn"]["reply"].lower()
    report = api.say("kanban", None, "给 Joy公司 出一份报告")
    assert report["navigate"] is None
    assert "报告" in report["turn"]["reply"] and "不能" in report["turn"]["reply"]
    assert ".pdf" not in report["turn"]["reply"]
    assert _facts(api) == before


def test_ac30_glossary_does_not_search(api, search):
    out = api.say("kanban", None, "什么是上联冗余")
    assert out["turn"]["kind"] == "answer"
    assert search.queries == []
    assert out["navigate"] is None


def test_ac30_without_search_still_opens_the_device(api):
    aico_search.use(None)
    dev = api.device("JOY-SZ-CORE")
    out = api.say("kanban", None, "JOY-SZ-CORE 是什么")
    assert out["navigate"]["id"] == dev.id
    assert out["turn"]["concept"] == ""
    assert out["turn"]["sources"] == []


def test_ac30_stops_at_web_tool_and_clock_limits(api, search):
    model = ScriptModel([{"route": "loop"}] + [{"tool": "web", "query": f"q{i}"} for i in range(12)])
    aico_llm.use(model)
    out = api.say("kanban", None, "什么是核心交换机")
    assert len(search.queries) == 8
    assert "共" in out["turn"]["reply"]
    assert out["turn"]["concept"] == ""

    search.queries.clear()
    model.steps = [{"route": "loop"}, {"tool": "web", "query": "理解阶段会用掉"}, {"tool": "web", "query": "第二次应被拒绝"}]
    model.calls = 0
    ticks = iter([0, 100])
    aico_search.use_clock(lambda: next(ticks, 100))
    out = api.say("kanban", None, "什么是交换机")
    assert search.queries == []
    assert "共" in out["turn"]["reply"]
    aico_search.use_clock(None)


def test_ac30_bad_concept_number_is_dropped(api, search):
    aico_llm.use(
        ScriptModel(
            [
                {"route": "loop"},
                {"kind": "unclear"},
                {"tool": "web", "query": "核心交换机"},
                {"concept": "一台核心交换机通常有 48 个端口。"},
            ]
        )
    )
    out = api.say("kanban", None, "什么是核心交换机")
    assert out["turn"]["concept"] == ""
    assert "共" in out["turn"]["reply"]
    assert "48" not in out["turn"]["reply"]


def test_ac30_query_drops_secrets(api, search):
    aico_llm.use(
        ScriptModel(
            [
                {"route": "loop"},
                {"kind": "unclear"},
                {"tool": "web", "query": "admin口令是多少"},
                {"concept": "核心交换机负责站内转发。"},
            ]
        )
    )
    api.say("kanban", None, "什么是核心交换机")
    assert search.queries == []


def test_ac30_concept_stays_when_facts_change(api, search):
    model = ScriptModel(
        [
            {"route": "loop"},
            {"kind": "unclear"},
            {"tool": "web", "query": "核心交换机"},
            {"concept": "核心交换机负责把站内流量转发到出口。"},
        ]
    )
    aico_llm.use(model)
    dev = api.device("SW-CORE-01")
    out = api.say("kanban", None, "SW-CORE-01 是什么")
    assert out["turn"]["concept"]
    before = api.situation("device", dev.id)
    calls = model.calls
    task = api.task("上联冗余失效", "集团总部")
    api.post(f"/tasks/{task.id}/start")
    api.post(f"/tasks/{task.id}/approve", {"note": "通过"})
    after = api.situation("device", dev.id)
    assert after["focus"]["changed"] is True
    assert after["focus"]["concept"] == out["turn"]["concept"]
    assert after["focus"]["answer"] != before["focus"]["answer"]
    assert model.calls == calls


def test_ac30_out_of_scope_words_still_stay(api):
    dev = api.device("SW-CORE-01")
    sit = api.situation("device", dev.id)
    for text in ("换成 Wi-Fi 6 那个机会", "关闭任务", "替我执行"):
        out = api.say("device", dev.id, text)
        assert out["turn"]["kind"] == "out_of_scope"
        assert out["navigate"] is None
        assert out["situation"] == sit


def test_ac30_switch_to_existing_tenant_opens_it(api):
    joy = api.tenant("Joy公司")
    out = api.say("kanban", None, "切换到 Joy")
    assert out["navigate"]["world"] == "tenant" and out["navigate"]["id"] == joy.id
