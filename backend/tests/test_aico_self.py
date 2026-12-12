"""AC-45：问 AICO 自己时用固定句子回答，不改当前焦点。"""

from __future__ import annotations

from app.agents import aico_dialog

from test_aico import uplink_task


class Boom:
    name = "boom"

    def complete(self, system, user):
        raise AssertionError("问 AICO 自己不调用模型")


def test_ac45_identity_answers_without_moving_the_focus(api):
    task = uplink_task(api)
    opened = api.say("risk", task.id, "这是什么问题")
    title = opened["conversation"]["title"]
    assert opened["situation"]["focus"]["intent"] == "what"

    from app.agents import aico_llm

    aico_llm.use(Boom())
    who = api.say("risk", task.id, "你是谁？")
    assert who["turn"]["kind"] == "answer"
    assert who["turn"]["reply"] == aico_dialog.SELF_REPLY
    assert who["situation"]["focus"]["intent"] == "what"
    assert who["conversation"]["title"] == title
    assert [step["label"] for step in who["turn"]["steps"]] == ["对照已有问法", "根据当前事实写回答"]

    meaning = api.say("risk", task.id, "AICO是什么意思？")
    assert meaning["turn"]["kind"] == "answer"
    assert meaning["turn"]["reply"] == aico_dialog.SELF_REPLY
    assert meaning["situation"]["focus"]["intent"] == "what"
    assert meaning["conversation"]["title"] == title

    found = api.say("risk", task.id, "谁发现的")
    assert found["situation"]["focus"]["intent"] == "who"
    assert "故障 Agent" in found["turn"]["reply"]

    aico_llm.use(None)
    weather = api.say("risk", task.id, "今天天气怎么样")
    assert weather["turn"]["kind"] == "decline"

    before = api.get("/kanban").json()["emphasis"]
    board = api.say("kanban", None, "你是谁？")
    assert board["turn"]["reply"] == aico_dialog.SELF_REPLY
    assert board["emphasis"] == before
