"""AC-31：技能循环。假模型和假搜索，不联网。"""

from __future__ import annotations

import json

import pytest

from app.agents import aico_llm, aico_search
from app.agents.aico_agent import AICO


class ScriptModel:
    name = "fake-skill"

    def __init__(self, steps):
        self.steps = list(steps)
        self.systems = []
        self.users = []

    def complete(self, system, user):
        if system is aico_llm.REWRITE_PROMPT:
            return {"rewritten": []}
        self.systems.append(system)
        self.users.append(user)
        step = self.steps.pop(0) if self.steps else {"concept": ""}
        return dict(step)


class RecordingSearch:
    def __init__(self):
        self.queries = []

    def search(self, query):
        self.queries.append(query)
        return [{"title": "商机评分", "url": "https://example.invalid/score", "excerpt": "用来给机会排优先级。"}]


def _tools(system):
    step = AICO.step_of(system)
    return [] if step is None else [tool.name for tool in step.tools]


@pytest.fixture
def search():
    fake = RecordingSearch()
    aico_search.use(fake)
    yield fake
    aico_search.reset()


def _wifi(api):
    return api.task("Wi-Fi 6 改造机会", "集团总部")


def test_ac31_model_summary_uses_the_formula_without_a_model(api, search):
    before = (api.facts(), api.task_state())
    task = _wifi(api)
    out = api.say("value", task.id, "给出价值分析模型的综述")
    reply = out["turn"]["reply"]
    assert out["turn"]["via"]["understand"] == "rule"
    assert out["turn"]["skill"] == "model"
    assert out["situation"]["focus"]["intent"] == "calc"
    assert "商机得分" in reply and "客户价值" in reply and "30%" in reply
    assert "紧迫度" in reply and "成交可行性" in reply and "伙伴导向" in reply
    assert task.grade in reply
    assert not reply.startswith("这是「Wi-Fi 6 改造机会」")
    assert out["turn"]["concept"] == ""
    assert search.queries == []
    assert (api.facts(), api.task_state()) == before

    again = api.say("value", task.id, "给出价值分析的模型描述")
    assert again["turn"]["skill"] == "model"
    assert again["situation"]["focus"]["intent"] == "calc"
    assert "商机得分" in again["turn"]["reply"]


def test_ac31_explain_opportunity_model_answers_directly(api, search):
    task = _wifi(api)
    out = api.say("value", task.id, "解释机会分析模型")
    reply = out["turn"]["reply"]
    assert out["turn"]["kind"] == "focus"
    assert out["turn"]["via"]["understand"] == "rule"
    assert out["turn"]["skill"] == "model"
    assert out["situation"]["focus"]["intent"] == "calc"
    assert "商机得分" in reply and "客户价值" in reply and "30%" in reply
    assert "紧迫度" in reply and "成交可行性" in reply and "伙伴导向" in reply
    assert task.grade in reply
    assert search.queries == []

    aico_llm.use(ScriptModel([{"tool": "web", "query": f"q{i}"} for i in range(9)]))
    out = api.say("value", task.id, "解释机会分析模型")
    assert out["turn"]["kind"] == "focus"
    assert len(search.queries) == 1
    assert "商机得分" in out["turn"]["reply"]


def test_ac31_model_summary_keeps_a_concept_from_search(api, search):
    aico_llm.use(ScriptModel([
        {"tool": "web", "query": "商机评分模型是什么"},
        {"concept": "这类评分模型用来给机会排优先级。"},
    ]))
    task = _wifi(api)
    out = api.say("value", task.id, "给出价值分析模型的综述")
    assert "商机得分" in out["turn"]["reply"] and task.grade in out["turn"]["reply"]
    assert out["turn"]["concept"] == "这类评分模型用来给机会排优先级。"
    assert out["turn"]["sources"] == [{"title": "商机评分", "url": "https://example.invalid/score"}]
    blob = json.dumps(out, ensure_ascii=False)
    assert "excerpt" not in blob
    assert "用来给机会排优先级。" in out["turn"]["concept"]
    assert search.queries == ["商机评分模型是什么"]


def test_ac31_model_summary_without_search_keeps_the_world_sentence(api):
    aico_search.use(None)
    aico_llm.use(ScriptModel([{"route": "loop"}, {"tool": "web", "query": "商机评分模型"}, {"concept": "不该出现"}]))
    task = _wifi(api)
    out = api.say("value", task.id, "给出价值分析模型的综述")
    assert "商机得分" in out["turn"]["reply"]
    assert out["turn"]["concept"] == ""


def test_ac31_what_and_term_do_not_search(api, search):
    task = _wifi(api)
    what = api.say("value", task.id, "这是什么问题")
    assert what["turn"]["skill"] == "task"
    assert what["situation"]["focus"]["intent"] == "what"
    term = api.say("value", task.id, "什么是上联冗余")
    assert term["turn"]["skill"] == "term"
    assert search.queries == []


def test_ac31_kanban_model_question_does_not_filter(api):
    before = api.get("/kanban").json()["emphasis"]
    out = api.say("kanban", None, "给出价值分析模型的综述")
    assert out["turn"]["kind"] == "answer"
    assert out["turn"]["skill"] == "model"
    assert "商机得分" in out["turn"]["reply"] and "30%" in out["turn"]["reply"]
    assert api.get("/kanban").json()["emphasis"] == before


def test_ac31_lead_model_description_explains_the_four_parts(api):
    lead = api.get("/leads").json()[0]["id"]
    out = api.say("lead", lead, "模型描述")
    assert out["situation"]["focus"]["intent"] == "explain"
    reply = out["turn"]["reply"]
    for name in ("客户价值", "紧迫度", "成交可行性", "伙伴导向"):
        assert name in reply


def test_ac31_route_rule_skips_the_loop_and_loop_keeps_the_rule_intent(api):
    task = _wifi(api)
    ruled = ScriptModel([{"route": "rule"}, {"skill": "task"}, {"kind": "ask", "intent": "how", "objects": []}])
    aico_llm.use(ruled)
    out = api.say("value", task.id, "这事儿咋整")
    assert out["turn"]["kind"] == "clarify"
    assert _tools(ruled.systems[0]) == []
    assert len(ruled.systems) == 2
    assert _tools(ruled.systems[1]) == []

    locked = ScriptModel([
        {"principle": "终端密集时一台 AP 要同时服务更多终端，空口更容易挤满。不改造的话，人多的时候速率会掉下来。"},
    ])
    aico_llm.use(locked)
    out = api.say("value", task.id, "怎么处理")
    assert out["situation"]["focus"]["intent"] == "how"
    assert all(_tools(system) != ["look"] for system in locked.systems)


def test_ac31_gate_still_routes_before_the_rule(api):
    model = ScriptModel([{"route": "rule"}, {"skill": "task"}])
    aico_llm.use(model)
    task = _wifi(api)
    out = api.say("value", task.id, "换成别的")
    assert out["turn"]["kind"] == "out_of_scope"
    assert model.systems == []
    weather = api.say("value", task.id, "今天天气怎么样")
    assert weather["turn"]["kind"] == "decline"


def test_ac43_page_snapshot_replaces_the_look_loop(api):
    task = _wifi(api)
    plain = api.say("value", task.id, "怎么处理")["turn"]["reply"]
    model = ScriptModel([
        {"route": "loop"},
        {"kind": "ask", "intent": "how", "objects": []},
    ])
    aico_llm.use(model)
    out = api.say("value", task.id, "这事儿咋整")
    assert out["situation"]["focus"]["intent"] == "how"
    assert out["turn"]["reply"] == plain
    assert "Wi-Fi 6 改造机会 · 集团总部" in model.users[1]
    assert "商机得分" in model.users[1]
    assert all(_tools(system) != ["look"] for system in model.systems)


def test_ac31_unknown_skill_is_unrecognized(api):
    aico_llm.use(ScriptModel([{"route": "loop"}, {"skill": "weather"}]))
    task = _wifi(api)
    before = api.situation("value", task.id)
    out = api.say("value", task.id, "这事儿咋整")
    assert out["turn"]["kind"] == "clarify"
    assert out["situation"] == before


def test_ac31_task_skill_writes_a_principle_without_new_numbers(api):
    task = _wifi(api)
    question = "为什么需要改造？不改造会如何？"
    plain = api.say("value", task.id, question)
    assert plain["turn"]["skill"] == "task"
    assert plain["situation"]["focus"]["intent"] == "explain"
    assert plain["turn"]["reply"].startswith("原因是")
    assert "4 台" in plain["turn"]["reply"] and "Wi-Fi 5" in plain["turn"]["reply"]
    assert plain["turn"]["principle"] == ""

    told = "终端密集时一台 AP 要同时服务更多终端，空口更容易挤满。不改造的话，人多的时候速率会掉下来。"
    model = ScriptModel([{"principle": told}])
    aico_llm.use(model)
    out = api.say("value", task.id, question)
    assert out["turn"]["reply"] == plain["turn"]["reply"]
    assert out["turn"]["principle"] == told
    assert out["situation"]["focus"]["principle"] == told
    assert any(step["label"] == "补充一般原理" for step in out["turn"]["steps"])
    assert all(_tools(system) != ["look"] for system in model.systems)

    aico_llm.use(ScriptModel([{"principle": "大约还有 99 台老 AP。"}]))
    dropped = api.say("value", task.id, question)
    assert dropped["turn"]["principle"] == ""
    assert dropped["turn"]["reply"].startswith("原因是")

    aico_llm.use(ScriptModel([{"principle": ""}]))
    what = api.say("value", task.id, "这是什么问题")
    assert what["turn"]["principle"] == ""
    assert what["situation"]["focus"]["intent"] == "what"


def test_ac31_concept_stops_at_the_shared_budget(api, search):
    aico_llm.use(ScriptModel([{"tool": "web", "query": f"q{i}"} for i in range(9)] + [{"concept": "模型里有 48 档。"}]))
    task = _wifi(api)
    out = api.say("value", task.id, "给出价值分析模型的综述")
    assert len(search.queries) == 1
    assert out["turn"]["concept"] == ""
    assert "商机得分" in out["turn"]["reply"]

    search.queries.clear()
    held = ScriptModel([{"tool": "web", "query": "应被拒绝"}])
    aico_llm.use(held)
    ticks = iter([0, 100])
    aico_search.use_clock(lambda: next(ticks, 100))
    out = api.say("value", task.id, "给出价值分析的模型描述")
    assert search.queries == []
    # 钟点到了就不再调用模型，搜索没有发出
    assert held.steps == [{"tool": "web", "query": "应被拒绝"}]
    assert "商机得分" in out["turn"]["reply"]
    aico_search.use_clock(None)


def test_ac31_skill_loop_checks_the_clock_before_the_next_call(api):
    task = _wifi(api)
    model = ScriptModel([
        {"route": "loop"},
        {"skill": "term"},
        {"tool": "glossary", "name": "上联冗余"},
        {"kind": "ask", "intent": "term", "term": "上联冗余", "objects": []},
    ])
    aico_llm.use(model)
    reads = {"n": 0}

    def clock():
        reads["n"] += 1
        return 0 if reads["n"] <= 2 else 100

    aico_search.use_clock(clock)
    out = api.say("value", task.id, "这事儿咋整")
    aico_search.use_clock(None)
    assert out["turn"]["kind"] == "clarify"
    assert all(_tools(system) != ["look"] for system in model.systems)
    assert model.steps == [{"kind": "ask", "intent": "term", "term": "上联冗余", "objects": []}]
