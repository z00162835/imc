"""AC-32：对不上时写澄清轮。候选由后端给出，点一下等于再说这句。"""

from __future__ import annotations

from app.agents import aico_llm
from app.agents.aico_agent import AICO

CLARIFY_PROMPT = "请选一句，或选其他后自己写。"


class ScriptModel:
    name = "fake-clarify"

    def __init__(self, steps):
        self.steps = list(steps)
        self.systems = []

    def complete(self, system, user):
        self.systems.append(system)
        step = self.steps.pop(0) if self.steps else {"text": ""}
        return dict(step)


def _tools(system):
    step = AICO.step_of(system)
    return [] if step is None else [tool.name for tool in step.tools]


def _same_view(before, after):
    assert after["subject"]["summary"] == before["subject"]["summary"]
    assert after["related"] == before["related"]
    assert after["advice"] == before["advice"]
    assert after["focus"] == before["focus"]


def test_ac32_risk_model_offers_the_scoring_questions(api):
    task = api.task("固件低于基线", "BIT公司")
    before = api.situation("risk", task.id)
    facts, tasks = api.facts(), api.task_state()
    out = api.say("risk", task.id, "给出风险模型")
    texts = ["风险分怎么算", "为什么是中风险", "什么是风险分"]
    assert out["turn"]["kind"] == "clarify"
    assert out["turn"]["via"]["compose"] == "template"
    assert out["turn"]["reply"] == CLARIFY_PROMPT
    assert "风险分怎么算" not in out["turn"]["reply"]
    assert [c["text"] for c in out["turn"]["candidates"]] == texts
    assert out["situation"]["suggestions"] == texts
    assert "其他" not in out["situation"]["suggestions"]
    assert all(c["text"] != "其他" for c in out["turn"]["candidates"])
    _same_view(before, out["situation"])
    assert (api.facts(), api.task_state()) == (facts, tasks)

    follow = api.say("risk", task.id, "风险分怎么算")
    assert follow["turn"]["kind"] == "focus"
    assert follow["situation"]["focus"]["intent"] == "calc"
    assert "风险分" in follow["turn"]["reply"] and "严重度" in follow["turn"]["reply"]


def test_ac32_weather_uses_the_same_prompt_and_state_questions(api):
    task = api.task("固件低于基线", "BIT公司")
    out = api.say("risk", task.id, "今天天气怎么样")
    assert out["turn"]["reply"].startswith(CLARIFY_PROMPT)
    suggestions = out["situation"]["suggestions"]
    for text in ("这是什么问题", "怎么处理", "审核通过后会发生什么"):
        assert text in suggestions
    assert "风险分怎么算" not in suggestions
    assert "其他" not in suggestions


def test_ac32_value_task_does_not_offer_the_risk_formula(api):
    task = api.task("Wi-Fi 6 改造机会", "集团总部")
    out = api.say("value", task.id, "给出风险模型")
    assert [c["text"] for c in out["turn"]["candidates"]] == ["什么是风险分", "商机得分怎么算", "为什么是 B 级"]
    assert "风险分怎么算" not in out["turn"]["reply"]


def test_ac32_kanban_risk_model_does_not_filter(api):
    before = api.get("/kanban").json()["emphasis"]
    out = api.say("kanban", None, "给出风险模型")
    texts = [c["text"] for c in out["turn"]["candidates"]]
    assert texts[0] == "什么是风险分"
    assert "什么是商机得分" not in texts
    assert out["emphasis"] == before
    assert api.get("/kanban").json()["emphasis"] == before
    assert api.get("/kanban").json()["suggestions"][0] == "什么是风险分"


def test_ac32_model_can_only_reorder_an_exact_candidate(api):
    task = api.task("固件低于基线", "BIT公司")
    model = ScriptModel([{"route": "loop"}, {"kind": "unclear"}, {"text": "什么是风险分"}])
    aico_llm.use(model)
    out = api.say("risk", task.id, "给出风险模型")
    assert [c["text"] for c in out["turn"]["candidates"]] == ["什么是风险分", "风险分怎么算", "为什么是中风险"]
    assert _tools(model.systems[-1]) == []

    model = ScriptModel([{"route": "loop"}, {"kind": "unclear"}, {"text": "请看文档"}])
    aico_llm.use(model)
    out = api.say("risk", task.id, "给出风险模型")
    assert [c["text"] for c in out["turn"]["candidates"]] == ["风险分怎么算", "为什么是中风险", "什么是风险分"]


def test_ac32_model_skill_answers_without_a_tool_loop(api):
    model = ScriptModel([{"route": "loop"}, {"skill": "model"}])
    aico_llm.use(model)
    task = api.task("固件低于基线", "BIT公司")
    out = api.say("risk", task.id, "给出风险模型")
    assert out["turn"]["kind"] == "focus"
    assert out["turn"]["skill"] == "model"
    assert out["situation"]["focus"]["intent"] == "calc"
    assert "风险分" in out["turn"]["reply"]
    assert out["turn"]["candidates"] == []
    assert len(model.systems) == 2


def test_ac32_unnamed_object_offers_member_names(api):
    task = api.task("上联冗余失效", "集团总部")
    out = api.say("risk", task.id, "看一下")
    assert out["turn"]["reply"].startswith(CLARIFY_PROMPT)
    texts = [c["text"] for c in out["turn"]["candidates"]]
    assert "看 SW-CORE-01" in texts
    follow = api.say("risk", task.id, "看 SW-CORE-01")
    assert follow["turn"]["kind"] == "focus"
    assert follow["situation"]["focus"]["intent"] == "object"


def test_ac32_each_candidate_is_recognized(api):
    task = api.task("固件低于基线", "BIT公司")
    for text in ("风险分怎么算", "为什么是中风险", "什么是风险分"):
        assert api.say("risk", task.id, text)["turn"]["kind"] != "clarify"
