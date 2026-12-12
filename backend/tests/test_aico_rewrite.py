"""AC-44：规则没有精确命中时，先按当前事态改写，再对问句做规则路由。"""

from __future__ import annotations

from app.agents import aico_llm


class RewriteModel:
    name = "rewrite"

    def __init__(self, payload):
        self.payload = payload
        self.systems: list[str] = []

    def complete(self, system, user):
        self.systems.append(system)
        return self.payload


def test_ac44_rewrite_then_route(api):
    task = api.task("固件低于基线", "BIT公司")
    intro = api.say("risk", task.id, "这是什么问题")
    assert intro["situation"]["focus"]["intent"] == "what"
    assert intro["turn"]["reply"].startswith("这是「固件低于基线」")
    evidence = intro["turn"]["reply"].split("在这条任务里：", 1)[1]

    gloss = "固件是设备上运行的软件版本。"
    model = RewriteModel({"gloss": gloss, "rewritten": ["固件指什么", "不处理会怎样"]})
    aico_llm.use(model)
    out = api.say("risk", task.id, "固件是什么意思")
    assert model.systems == [aico_llm.REWRITE_PROMPT]
    assert out["turn"]["gloss"] == gloss
    assert out["turn"]["rewritten"] == ["固件指什么", "不处理会怎样"]
    assert out["turn"]["reply"].startswith(gloss)
    assert "不处置的后果" in out["turn"]["reply"]
    assert "已知缺陷" in out["turn"]["reply"]
    assert out["turn"]["principle"] == ""
    assert out["situation"]["focus"]["intent"] == "impact"
    assert out["situation"]["focus"]["answer"] == out["turn"]["reply"]
    assert out["conversation"]["title"].endswith("影响")
    labels = [step["label"] for step in out["turn"]["steps"]]
    assert "按当前事态改写问题" in labels
    assert "分析问题" not in labels

    where = RewriteModel({"gloss": "", "rewritten": ["这一页上哪些设备低于基线"]})
    aico_llm.use(where)
    located = api.say("risk", task.id, "固件是在什么地方用")
    assert where.systems == [aico_llm.REWRITE_PROMPT]
    assert "在这条任务里" in located["turn"]["reply"]
    assert evidence[:8] in located["turn"]["reply"]

    sneak = RewriteModel({"gloss": "今天 99 度", "rewritten": ["这是什么问题"]})
    aico_llm.use(sneak)
    weather = api.say("risk", task.id, "今天天气怎么样")
    assert weather["turn"]["kind"] == "decline"
    assert "99" not in weather["turn"]["reply"]
    assert "这是「" not in weather["turn"]["reply"]
    assert "分析问题" not in [step["label"] for step in weather["turn"]["steps"]]

    class Boom:
        name = "boom"

        def complete(self, system, user):
            raise AssertionError("建议原文不改写")

    aico_llm.use(Boom())
    again = api.say("risk", task.id, "这是什么问题")
    assert again["situation"]["focus"]["intent"] == "what"

    aico_llm.use(None)
    plain = api.say("risk", task.id, "固件是什么意思？")
    assert plain["turn"]["kind"] == "clarify"
    assert plain["turn"]["reply"].startswith("请选一句")
    assert "这是「固件低于基线」" not in plain["turn"]["reply"]
    still = api.say("risk", task.id, "这是什么问题")
    assert still["situation"]["focus"]["intent"] == "what"
