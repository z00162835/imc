"""AC-40：对话标题随当前焦点重算。没接模型用默认句子，接了模型可以总结一句。"""

from __future__ import annotations

from app.agents import aico_llm

from test_aico import uplink_task


class ScriptModel:
    name = "fake-title"

    def __init__(self, steps):
        self.steps = list(steps)
        self.calls = 0

    def complete(self, system, user):
        if system is aico_llm.REWRITE_PROMPT:
            return {"rewritten": []}
        self.calls += 1
        step = self.steps.pop(0) if self.steps else {"title": ""}
        return dict(step)


def test_ac40_default_titles_follow_the_focus(api):
    out = api.say("kanban", None, "今天先做什么")
    label = out["turn"]["reply"].split("「", 1)[1].split("」", 1)[0]
    assert out["conversation"]["title"] == f"先处理 · {label}"
    assert out["conversation"]["title_from"] == "default"
    assert api.get("/aico/conversations", world="kanban").json()[0]["title"] == out["conversation"]["title"]

    filtered = api.say("kanban", None, "只看高风险")
    n = len(filtered["emphasis"]["item_ids"])
    assert n > 0
    assert filtered["conversation"]["title"] == f"已高亮 {n} 张 · 高风险"
    assert filtered["conversation"]["title_from"] == "default"

    fresh = api.post("/aico/conversations", {"world": "kanban"}).json()
    assert fresh["title"] == "新对话" and fresh["title_from"] == "opening"


def test_ac40_task_title_returns_to_the_opening_after_reset(api):
    task = uplink_task(api)
    out = api.say("risk", task.id, "为什么是高风险")
    assert out["conversation"]["title"] == "风险 · 上联冗余失效 · 定级"
    assert out["conversation"]["title_from"] == "default"
    api.post("/aico/reset", {"world": "risk", "subject_id": task.id})
    listed = api.get("/aico/conversations", world="risk").json()[0]
    assert listed["title"] == "为什么是高风险"
    assert listed["title_from"] == "opening"


def test_ac40_model_title_must_stay_grounded(api):
    task = uplink_task(api)
    model = ScriptModel([{"principle": ""}, {"title": "上联冗余失效的定级"}])
    aico_llm.use(model)
    out = api.say("risk", task.id, "为什么是高风险")
    assert out["conversation"]["title"] == "上联冗余失效的定级"
    assert out["conversation"]["title_from"] == "model"
    calls = model.calls
    again = api.get("/aico/conversations", world="risk").json()[0]
    assert again["title"] == "上联冗余失效的定级" and again["title_from"] == "model"
    assert model.calls == calls

    bad = ScriptModel([{"principle": ""}, {"title": "大约有 99 台"}])
    aico_llm.use(bad)
    api.post("/aico/conversations", {"world": "risk"})
    dropped = api.say("risk", task.id, "为什么是高风险")
    assert dropped["conversation"]["title"] == "风险 · 上联冗余失效 · 定级"
    assert dropped["conversation"]["title_from"] == "default"


def test_ac40_model_title_drops_when_facts_change(api):
    task = uplink_task(api)
    model = ScriptModel([{"principle": ""}, {"title": "上联冗余失效的定级"}])
    aico_llm.use(model)
    api.say("risk", task.id, "为什么是高风险")
    calls = model.calls
    api.post(f"/tasks/{task.id}/start")
    api.post(f"/tasks/{task.id}/approve")
    listed = api.get("/aico/conversations", world="risk").json()[0]
    assert listed["title"] == "风险 · 上联冗余失效 · 定级"
    assert listed["title_from"] == "default"
    assert model.calls == calls
