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
        if system is aico_llm.REWRITE_PROMPT:
            return {"rewritten": []}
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


DECLINE_HEAD = "这个问题不在我的业务领域里。我只回答当前网络中的租户、站点、设备，以及已经成立的风险和价值。"


def test_ac37_outside_the_business_declines(api):
    device = api.device("SW-CORE-21")
    before = api.situation("device", device.id)
    out = api.say("device", device.id, "给出华为公司的分析")
    assert out["turn"]["kind"] == "decline"
    assert out["turn"]["reply"] == f"{DECLINE_HEAD}\n当前页面是设备「SW-CORE-21」。可以改问："
    assert out["situation"] == before
    texts = [c["text"] for c in out["turn"]["candidates"]]
    assert texts and "其他" not in texts
    labels = [step["label"] for step in out["turn"]["steps"]]
    assert labels[-1] == "不在回答范围内"
    assert "排列候选问题" not in labels and "根据当前事实写回答" not in labels
    again = api.say("device", device.id, "给出华为公司的分析")
    assert again["turn"]["reply"] == out["turn"]["reply"]

    board = api.get("/kanban").json()
    missed = api.say("kanban", None, "只看华为")
    assert missed["turn"]["kind"] == "decline"
    assert missed["turn"]["reply"].endswith("当前页面是工作台。可以改问：")
    assert missed["emphasis"] == board["emphasis"]
    assert api.get("/kanban").json()["emphasis"] == board["emphasis"]

    task = api.task("上联冗余失效", "集团总部")
    glance = api.say("risk", task.id, "看一下")
    assert glance["turn"]["kind"] == "clarify"
    assert glance["turn"]["reply"].startswith(CLARIFY_PROMPT)


def test_ac37_lookup_skill_does_not_search_outside_the_business(api):
    model = ScriptModel([
        {"route": "loop"},
        {"skill": "lookup"},
        {"tool": "find", "name": "华为公司"},
    ])
    aico_llm.use(model)
    out = api.say("kanban", None, "给出华为公司的分析")
    assert out["turn"]["kind"] == "decline"
    assert out["turn"]["reply"].endswith("当前页面是工作台。可以改问：")
    labels = [step["label"] for step in out["turn"]["steps"]]
    assert labels[-1] == "不在回答范围内"
    assert "查找对象" not in labels
    assert model.steps == [{"tool": "find", "name": "华为公司"}]

    joy = api.tenant("Joy公司")
    model = ScriptModel([
        {"route": "loop"},
        {"skill": "lookup"},
        {"tool": "find", "name": "Joy公司"},
    ])
    aico_llm.use(model)
    opened = api.say("kanban", None, "分析一下 Joy公司")
    assert opened["navigate"]["world"] == "tenant"
    assert opened["navigate"]["id"] == joy.id
    assert "查找对象" not in [step["label"] for step in opened["turn"]["steps"]]
    # 打开租户是焦点轮，标题总结会再要一次模型；预留的 find 被丢掉，没有执行。
    assert model.steps == []


def test_ac39_definition_alias_answers_before_decline(api):
    from app.agents.aico_llm import ROUTE_PROMPT

    assert "使用默认密码的风险是什么" in ROUTE_PROMPT
    assert "今天天气怎么样" in ROUTE_PROMPT
    board = api.get("/kanban").json()
    facts = api.facts()
    devices = sum(1 for row in facts[0] if row[-1])
    open_tasks = sum(1 for task in api.tasks() if task.definition_id == "R-SEC-02" and task.status != "done")
    out = api.say("kanban", None, "使用默认密码的风险是什么？")
    reply = out["turn"]["reply"]
    assert out["turn"]["kind"] == "answer"
    assert out["turn"]["skill"] == "task"
    assert "公开" in reply or "红线" in reply
    assert f"{devices} 台" in reply
    assert f"{open_tasks} 条" in reply
    assert out["emphasis"] == board["emphasis"]
    assert api.facts() == facts
    assert "不在回答范围内" not in [step["label"] for step in out["turn"]["steps"]]

    device = api.device("SW-CORE-21")
    on_device = api.say("device", device.id, "使用默认密码的风险是什么？")
    assert on_device["turn"]["kind"] == "focus"
    assert on_device["situation"]["focus"]["intent"] == "risk"

    assert api.say("kanban", None, "今天天气怎么样")["turn"]["kind"] == "decline"

    principle = "到达管理面的人可以用公开的口令登录。"
    model = ScriptModel([{"principle": principle}, {"kind": "unclear"}])
    aico_llm.use(model)
    looped = api.say("kanban", None, "使用默认密码的风险是什么？")
    assert looped["turn"]["kind"] == "answer"
    assert "公开" in looped["turn"]["reply"] or "红线" in looped["turn"]["reply"]
    assert looped["turn"]["principle"] == principle
    assert looped["turn"]["via"]["compose"] == "template"
    assert model.steps == [{"kind": "unclear"}]
    assert "分析问题" not in [step["label"] for step in looped["turn"]["steps"]]
    assert "理解这句话" not in [step["label"] for step in looped["turn"]["steps"]]

    model = ScriptModel([{"principle": "大约有 99 台。"}])
    aico_llm.use(model)
    dropped = api.say("kanban", None, "使用默认密码的风险是什么？")
    assert dropped["turn"]["principle"] == ""
    assert "公开" in dropped["turn"]["reply"] or "红线" in dropped["turn"]["reply"]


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
    # 规则对不上才路由，接着理解成评估模型技能。怎么算不写原理、也不总结标题
    assert len(model.systems) == 2
    assert _tools(model.systems[0]) == []
    assert _tools(model.systems[1]) == []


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
