"""AC-41：看板高亮后的下一句打开那张卡片；规则已经定了类型就不再调用路由。"""

from __future__ import annotations

from app.agents import aico_dialog, aico_llm

from test_aico import uplink_task


class Counting:
    name = "count"

    def __init__(self):
        self.systems: list[str] = []

    def complete(self, system, user):
        self.systems.append(system)
        if system is aico_llm.PRINCIPLE_PROMPT:
            return {"principle": ""}
        if system is aico_dialog.TITLE_PROMPT:
            return {"title": ""}
        if system is aico_llm.UNDERSTAND_PROMPT:
            return {"kind": "unclear"}
        return {"route": "loop"}


def test_ac41_highlighted_task_takes_the_next_question(api):
    out = api.say("kanban", None, "今天先做什么")
    task_id = out["emphasis"]["item_ids"][0]
    suggestions = api.get("/kanban").json()["suggestions"]
    assert suggestions[0] != "今天先做什么"
    assert "怎么处理" in suggestions

    followed = api.say("kanban", None, "怎么处理")
    assert followed["navigate"] == {
        "world": "risk",
        "id": task_id,
        "conversation_id": followed["conversation"]["id"],
    }
    assert followed["turn"]["kind"] == "focus"
    assert followed["situation"]["focus"]["intent"] == "how"
    assert followed["turn"]["reply"]
    assert api.get("/kanban").json()["emphasis"]["item_ids"] == [task_id]

    why = next(text for text in suggestions if text.startswith("为什么是"))
    opened = api.say("kanban", None, why)
    assert opened["navigate"]["id"] == task_id
    assert opened["situation"]["focus"]["intent"] == "level"
    assert api.get("/kanban").json()["emphasis"]["item_ids"] == [task_id]

    filtered = api.say("kanban", None, "只看高风险")
    assert filtered["navigate"] is None
    assert filtered["emphasis"]["metric_keys"] == ["high_risks"]

    api.post("/aico/reset", {"world": "kanban"})
    assert api.get("/kanban").json()["suggestions"] == ["今天先做什么", "只看高风险", "只看安全", "看机会"]


def test_ac41_rules_skip_the_route_call(api):
    task = uplink_task(api)
    level = Counting()
    aico_llm.use(level)
    out = api.say("risk", task.id, "为什么是高风险")
    assert out["turn"]["via"] == {"understand": "rule", "compose": "template"}
    assert "等级" in out["turn"]["reply"]
    assert aico_llm.ROUTE_PROMPT not in level.systems
    assert aico_llm.PRINCIPLE_PROMPT in level.systems
    assert aico_dialog.TITLE_PROMPT in level.systems

    what = Counting()
    aico_llm.use(what)
    api.say("risk", task.id, "这是什么问题")
    assert what.systems == []

    unclear = Counting()
    aico_llm.use(unclear)
    api.say("risk", task.id, "这事儿咋整")
    assert unclear.systems[0] is aico_llm.REWRITE_PROMPT
    assert aico_llm.ROUTE_PROMPT in unclear.systems[1:]

    class Alias(Counting):
        def complete(self, system, user):
            self.systems.append(system)
            if system is aico_llm.PRINCIPLE_PROMPT:
                return {"principle": "到达管理面的人可以用公开的口令登录。"}
            return {"route": "loop", "kind": "unclear"}

    alias = Alias()
    aico_llm.use(alias)
    defined = api.say("kanban", None, "使用默认密码的风险是什么？")
    assert defined["turn"]["kind"] == "answer"
    assert "公开" in defined["turn"]["reply"] or "红线" in defined["turn"]["reply"]
    assert defined["turn"]["principle"] == "到达管理面的人可以用公开的口令登录。"
    assert aico_llm.ROUTE_PROMPT not in alias.systems
    assert aico_llm.PRINCIPLE_PROMPT in alias.systems
