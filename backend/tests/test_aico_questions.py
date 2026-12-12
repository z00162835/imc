"""AICO 回答问题：问题类型、模型路径、存储和重算、建议问题（SPEC AC-22 到 AC-25）。"""

from __future__ import annotations

import pytest

from app.agents import aico_dialog, aico_llm

from conftest import labels
from test_aico import check_contract, dev, uplink_task


def ask(api, world, sid, text):
    """在一条新对话里问一句，前后任务和世界事实不变。"""
    api.post("/aico/conversations", {"world": world})
    return check_contract(api, world, sid, text)


def intent_of(out):
    assert out["turn"]["kind"] == "focus", out["turn"]
    return out["situation"]["focus"]["intent"]


def steps(sit):
    return "".join(s["text"] for s in sit["advice"]["steps"])


# ---------------------------------------------------------------- AC-22

# 第 16.3 节实测的问法：以前 24 句未识别、4 句答非所问
RISK_QUESTIONS = [
    ("这是什么问题", "what"),
    ("这个问题是什么意思", "what"),
    ("为什么", "explain"),
    ("原因是什么", "explain"),
    ("为什么是高风险", "level"),
    ("为什么等级是高", "level"),
    ("怎么处理", "how"),
    ("我该怎么做", "how"),
    ("下一步怎么做", "how"),
    ("怎么办", "how"),
    ("不处理会怎样", "impact"),
    ("有什么后果", "impact"),
    ("主备切换有什么影响", "impact"),
    ("审核通过后会发生什么", "after"),
    ("执行会不会中断业务", "after"),
    ("风险分怎么算的", "calc"),
    ("等级是怎么得出的", "calc"),
    ("BIA 是什么", "term"),
    ("影响面是什么", "term"),
    ("什么是上联冗余", "term"),
    ("风险分是什么意思", "term"),
    ("先处理哪个", "order"),
    ("今天先做什么", "order"),
    ("谁发现的", "who"),
    ("谁来执行", "who"),
    ("看上联", "object"),
    ("看 SW-ACC-01", "object"),
]


@pytest.mark.parametrize("text,intent", RISK_QUESTIONS)
def test_ac22_risk_task_question_types(api, text, intent):
    t = uplink_task(api)
    default = api.situation("risk", t.id)
    out = ask(api, "risk", t.id, text)
    assert intent_of(out) == intent
    sit = out["situation"]
    # 主体不变：标题、事实、图、任务块都不变，只有说明可以随问题改写
    for key in ("type", "id", "title", "facts", "graph"):
        assert sit["subject"][key] == default["subject"][key]
    assert sit["task"] == default["task"]
    assert sit["default"] == {"summary": default["subject"]["summary"], "advice": default["advice"]}
    assert sit["focus"]["answer"] == out["turn"]["reply"] and sit["focus"]["changed"] is False


def test_ac22_answers_carry_the_expected_content(api):
    t = uplink_task(api)
    d = api.situation("risk", t.id)["default"]
    assert d is None

    out = ask(api, "risk", t.id, "这是什么问题")
    assert "上联冗余失效" in out["turn"]["reply"] and "GE0/0/2 故障" in out["turn"]["reply"]
    assert "GE0/0/2 故障" in out["situation"]["subject"]["summary"]

    out = ask(api, "risk", t.id, "为什么是高风险")
    assert "严重度 80（较重）× 影响面 0.86" in out["turn"]["reply"] and "查矩阵为高" in out["turn"]["reply"]
    assert out["situation"]["subject"]["summary"].endswith("SW-CORE-01 上定为高：严重度较重，影响面大。")

    out = ask(api, "risk", t.id, "怎么处理")
    sit = out["situation"]
    assert "恢复故障的上联端口" in out["turn"]["reply"] and "先点「接手」" in out["turn"]["reply"]
    assert "审核要点" in steps(sit) and "处理方法" in sit["subject"]["summary"]
    assert "goal" in sit["emphasis"]["fact_keys"]

    out = ask(api, "risk", t.id, "审核通过后会发生什么")
    sit = out["situation"]
    assert "故障 Agent" in out["turn"]["reply"] and "不中断业务" in out["turn"]["reply"]
    assert labels(sit, "将要执行的动作") == ["恢复 SW-CORE-01 故障的上联端口 GE0/0/2"]

    out = ask(api, "risk", t.id, "不处理会怎样")
    assert "全站点业务中断" in out["turn"]["reply"]
    assert len(out["situation"]["emphasis"]["node_ids"]) == 10

    out = ask(api, "risk", t.id, "风险分怎么算的")
    assert out["turn"]["reply"].startswith("风险分 = 严重度 × 影响面")
    assert "影响半径 0.92：SW-CORE-01 加上它的下游设备" in steps(out["situation"])

    out = ask(api, "risk", t.id, "谁来执行")
    assert "故障 Agent 执行" in out["turn"]["reply"]
    assert labels(out["situation"], "经手的成员") == ["故障 Agent", "风险 Agent", "AICO", "知识构建 Agent"]


def test_ac22_how_follows_the_task_status(api):
    t = uplink_task(api)
    api.post(f"/tasks/{t.id}/start")
    out = ask(api, "risk", t.id, "怎么处理")
    assert "现在是处理中：可以审核" in out["turn"]["reply"]
    api.post(f"/tasks/{t.id}/approve")
    out = ask(api, "risk", t.id, "怎么处理")
    assert "已经完成" in out["turn"]["reply"]
    assert "已经执行" in ask(api, "risk", t.id, "审核通过后会发生什么")["turn"]["reply"]


def test_ac22_terms_are_explained_not_matched_as_views(api):
    t = uplink_task(api)
    # 以前「影响面是什么」被当成影响面意图，高亮了下游设备
    out = ask(api, "risk", t.id, "影响面是什么")
    sit = out["situation"]
    assert out["turn"]["reply"].startswith("影响面 = 站点 BIA 得分 ÷ 100 × 设备的影响半径")
    assert "SW-CORE-01：严重度 80" in out["turn"]["reply"]
    assert sit["emphasis"]["node_ids"] == [] and labels(sit) == ["影响面"]
    # 以前「什么是上联冗余」被当成看上联
    out = ask(api, "risk", t.id, "什么是上联冗余")
    assert out["situation"]["emphasis"]["edge_ids"] == [] and "主备两条上联" in out["turn"]["reply"]
    # 术语在不同主体上给出各自的取值
    out = ask(api, "site", api.site("集团总部").id, "BIA 是什么")
    assert "集团总部 BIA 94（核心）" in out["turn"]["reply"]
    assert out["situation"]["emphasis"]["fact_keys"] == ["criticality"]
    out = ask(api, "device", api.device("SW-CORE-01").id, "影响半径是什么")
    assert "SW-CORE-01 的影响半径是 0.92" in out["turn"]["reply"]
    # 「这是什么问题」问的是主体，不是术语
    assert intent_of(ask(api, "lead", api.get("/leads").json()[0]["id"], "这条线索是什么")) == "what"


def test_ac22_pattern_task_scoped_questions(api):
    t = api.task("固件低于基线", "BIT公司")
    out = ask(api, "risk", t.id, "南京为什么是中")
    sit = out["situation"]
    assert intent_of(out) == "level"
    assert out["turn"]["reply"].startswith("SW-CORE-21 的等级是中：严重度 50（一般）× 影响面 0.65")
    assert len(sit["emphasis"]["fact_keys"]) == 1
    assert sit["emphasis"]["node_ids"] == dev(api, "SW-CORE-21") + [f"site:{api.site('南京站点').id}"]
    assert "站点 BIA 76：南京站点是重要站点。" in steps(sit) and "集团总部" not in steps(sit)

    out = ask(api, "risk", t.id, "为什么分批")
    assert intent_of(out) == "order"
    assert "广州站点、杭州站点、武汉站点 → 上海站点、南京站点 → 集团总部" in out["turn"]["reply"]
    assert "动作会中断业务" in out["turn"]["reply"]

    out = ask(api, "risk", t.id, "审核通过后会发生什么")
    assert "会中断业务" in out["turn"]["reply"]
    assert len(labels(out["situation"], "将要执行的动作")) == 7


def test_ac22_value_and_lead_questions(api):
    v = api.task("Wi-Fi 6 改造机会", "集团总部")
    for text, intent in [("这个机会是什么", "what"), ("为什么是 B 级", "level"), ("怎么算的得分", "calc"),
                         ("怎么处理", "how"), ("采纳后会怎样", "after"), ("谁发现的", "who")]:
        assert intent_of(ask(api, "value", v.id, text)) == intent
    out = ask(api, "value", v.id, "为什么是 B 级")
    assert "客户价值 3 × 30%" in out["turn"]["reply"] and "= 3.5，B 级" in out["turn"]["reply"]
    assert "不会改动任何设备" in ask(api, "value", v.id, "采纳后会怎样")["turn"]["reply"]

    lead = api.get("/leads").json()[0]["id"]
    for text, intent in [("这条线索是什么", "what"), ("得分是怎么算的", "explain"), ("为什么", "explain"),
                         ("怎么处理", "how"), ("谁发现的", "who"), ("线索是什么", "term")]:
        assert intent_of(ask(api, "lead", lead, text)) == intent
    assert "由经理决定" in ask(api, "lead", lead, "怎么处理")["turn"]["reply"]
    api.post("/aico/conversations", {"world": "lead"}, api.li)
    assert "由你决定" in api.say("lead", lead, "怎么处理", api.li)["turn"]["reply"]


def test_ac22_other_worlds(api):
    tid, hq = api.tenant().id, api.site("集团总部").id
    first = f"task:{api.task('管理面暴露在公网', '集团总部').id}"
    for world, sid in (("tenant", tid), ("site", hq)):
        out = ask(api, world, sid, "先处理哪个")
        assert intent_of(out) == "order" and out["situation"]["emphasis"]["item_ids"] == [first]
        assert "管理面暴露在公网 · 集团总部" in out["turn"]["reply"]
    assert intent_of(ask(api, "site", hq, "这个站点是什么情况")) == "what"
    out = ask(api, "device", api.device("SW-CORE-01").id, "这是什么设备")
    assert intent_of(out) == "what" and "核心交换机" in out["turn"]["reply"] and "10 台下游设备" in out["turn"]["reply"]
    out = ask(api, "agent", "inspection", "它是做什么的")
    assert intent_of(out) == "what" and "world.apply_action" in out["turn"]["reply"]

    out = ask(api, "kanban", None, "今天先做什么")
    assert out["turn"]["kind"] == "focus" and out["emphasis"] == {"item_ids": [api.task("管理面暴露在公网", "集团总部").id], "metric_keys": []}
    assert api.get("/kanban").json()["emphasis"] == out["emphasis"]
    # 「先做什么」之后再筛选：从全部卡片开始
    assert len(api.say("kanban", None, "只看安全风险")["emphasis"]["item_ids"]) == 5
    # Kanban 上问术语：只回答，不改高亮
    before = api.get("/kanban").json()["emphasis"]
    out = api.say("kanban", None, "BIA 是什么")
    assert out["turn"]["kind"] == "answer" and "业务影响分析" in out["turn"]["reply"] and out["emphasis"] == before


# ---------------------------------------------------------------- AC-23


class FakeModel:
    """假的模型：按提示词分辨是理解还是措辞，返回预先给定的结果，并记下收到的输入。"""

    name = "fake"

    def __init__(self, understood=None, written=None, fail=()):
        self.understood, self.written, self.fail = understood, written, fail
        self.calls = []

    def complete(self, system, user):
        if system is aico_llm.REWRITE_PROMPT:
            step = "rewrite"
        elif system is aico_llm.ROUTE_PROMPT:
            step = "route"
        elif system is aico_llm.UNDERSTAND_PROMPT:
            step = "understand"
        elif system is aico_llm.COMPOSE_PROMPT:
            step = "compose"
        elif system is aico_llm.PRINCIPLE_PROMPT:
            step = "principle"
        elif system is aico_dialog.TITLE_PROMPT:
            step = "title"
        else:
            step = "skill"
        self.calls.append((step, user))
        if step in self.fail:
            raise aico_llm.LlmError("超时")
        if step == "rewrite":
            return {"rewritten": []}
        if step == "route":
            return {"route": "loop"}
        if step == "principle":
            return {"principle": ""}
        if step == "title":
            return {"title": ""}
        if step == "skill":
            return {"kind": "unclear"}
        return self.understood if step == "understand" else self.written


GOOD = {"reply": "南京的 SW-CORE-21 定为中，是因为这类问题严重度一般，而它的影响面大。", "summary": "固件低于基线；南京这台是中。", "advice": "严重度 50 配上影响面 0.65，查矩阵是中。"}


def test_ac23_model_understands_and_writes(api):
    t = api.task("固件低于基线", "BIT公司")
    model = FakeModel({"kind": "ask", "intent": "level", "objects": ["南京站点"]}, GOOD)
    aico_llm.use(model)
    # 这句话规则匹配不出来，要靠模型理解
    out = check_contract(api, "risk", t.id, "那台咋才算个中啊")
    sit = out["situation"]
    assert out["turn"]["kind"] == "focus" and out["turn"]["via"] == {"understand": "llm", "compose": "template"}
    assert sit["focus"]["intent"] == "level"
    # 取材和焦点由后端按理解结果算出，世界句用模板
    assert sit["emphasis"]["node_ids"] == dev(api, "SW-CORE-21") + [f"site:{api.site('南京站点').id}"]
    assert "影响半径 0.86：SW-CORE-21 加上它的下游设备" in steps(sit)
    assert out["turn"]["reply"] == sit["focus"]["answer"]
    assert out["turn"]["reply"].startswith("SW-CORE-21 的等级是中：严重度 50（一般）× 影响面 0.65")
    # 规则对不上先改写。改写没有问句时，调用依次是改写、路由、理解、一般原理、标题
    (rewrite_step, _), (route_step, _), (_, understand_input), (principle_step, _), (title_step, _) = model.calls
    assert rewrite_step == "rewrite" and route_step == "route"
    assert "南京站点" in understand_input and '"level"' in understand_input
    assert principle_step == "principle" and title_step == "title"
    assert api.situation("risk", t.id) == sit and len(model.calls) == 5


@pytest.mark.parametrize(
    "written",
    [
        dict(GOOD, reply="SW-CORE-21 的影响面是 0.99，所以是中。"),  # 材料里没有的数字
        dict(GOOD, reply="和 AP-01-01 一样，定为中。"),  # 材料里没有的对象名
        dict(GOOD, reply=""),
        {"text": "格式不对"},
    ],
)
def test_ac23_ungrounded_text_falls_back_to_template(api, written):
    t = api.task("固件低于基线", "BIT公司")
    aico_llm.use(FakeModel({"kind": "ask", "intent": "level", "objects": ["南京站点"]}, written))
    out = api.say("risk", t.id, "那台咋才算个中啊")
    assert out["turn"]["via"] == {"understand": "llm", "compose": "template"}
    assert out["turn"]["reply"].startswith("SW-CORE-21 的等级是中：严重度 50（一般）× 影响面 0.65")
    assert out["situation"]["subject"]["summary"] == "设备固件版本低于该型号的推荐基线。SW-CORE-21 上定为中：严重度一般，影响面大。"


def test_ac23_model_errors_fall_back_to_rules(api):
    t = uplink_task(api)
    aico_llm.use(FakeModel(fail=("understand", "compose")))
    out = api.say("risk", t.id, "怎么处理")
    assert out["turn"]["kind"] == "focus" and out["turn"]["via"] == {"understand": "rule", "compose": "template"}
    assert "恢复故障的上联端口" in out["turn"]["reply"]
    # 只有措辞出错：理解仍用模型的
    aico_llm.use(FakeModel({"kind": "ask", "intent": "how", "objects": []}, fail=("compose",)))
    out = api.say("risk", t.id, "这事儿咋整")
    assert out["situation"]["focus"]["intent"] == "how" and out["turn"]["via"] == {"understand": "llm", "compose": "template"}


@pytest.mark.parametrize(
    "understood,kind",
    [
        ({"kind": "ask", "intent": "weather"}, "clarify"),  # 表外的类型
        ({"kind": "ask", "intent": "rank"}, "clarify"),  # 别的世界的类型
        ({"kind": "ask", "intent": "term", "term": "MTBF"}, "clarify"),  # 表外的术语
        ({"kind": "ask", "intent": "object", "objects": ["SW-CORE-99"]}, "clarify"),  # 不存在的对象
        ({"kind": "unclear"}, "clarify"),
        ({"kind": "out_of_scope"}, "out_of_scope"),
        ({}, "clarify"),
    ],
)
def test_ac23_model_cannot_leave_the_closed_set(api, understood, kind):
    t = uplink_task(api)
    api.say("risk", t.id, "看上联")
    before = api.situation("risk", t.id)
    aico_llm.use(FakeModel(understood, GOOD))
    out = check_contract(api, "risk", t.id, "帮我把这个任务直接批了")
    assert out["turn"]["kind"] == kind and out["situation"] == before
    if kind == "clarify":
        assert out["turn"]["reply"].startswith("请选一句，或选其他后自己写。")


def test_ac23_model_on_kanban_and_reset(api):
    aico_llm.use(FakeModel({"kind": "ask", "intent": "filter", "category": "security", "objects": ["集团总部"]}, GOOD))
    out = api.say("kanban", None, "那边有啥事")
    assert out["emphasis"]["item_ids"] == [api.task("管理面暴露在公网", "集团总部").id]
    aico_llm.use(FakeModel({"kind": "reset"}, GOOD))
    out = api.say("kanban", None, "算了都不看了")
    assert out["turn"]["kind"] == "reset" and out["emphasis"] is None


def test_ac23_bootstrap_reports_the_model_without_the_key(api, monkeypatch):
    assert api.get("/bootstrap").json()["aico_model"] is None
    aico_llm.reset()
    for key, value in (("IMC_LLM_BASE_URL", "https://example.invalid/v1"), ("IMC_LLM_API_KEY", "sk-secret"), ("IMC_LLM_MODEL", "demo-model")):
        monkeypatch.setenv(key, value)
    body = api.get("/bootstrap")
    assert body.json()["aico_model"] == "demo-model" and "sk-secret" not in body.text
    monkeypatch.delenv("IMC_LLM_API_KEY")
    assert api.get("/bootstrap").json()["aico_model"] is None


def test_ac23_grounding_check():
    materials = "SW-CORE-21：严重度 50（一般）× 影响面 0.65 = 风险分 32.6，Wi-Fi 5 的 AP 有 4 台"
    names = ["SW-CORE-21", "SW-CORE-41", "南京站点"]
    ok = lambda text: aico_dialog.grounded(text, materials, "南京站点为什么是中", names)
    assert ok("SW-CORE-21 的严重度是 50，影响面 0.65。")
    assert ok("南京站点的这台设备可以升级到 Wi-Fi 6。")  # 问题里点到的对象；Wi-Fi 6 是名字
    assert not ok("风险分是 33。") and not ok("SW-CORE-41 也一样。")


# ---------------------------------------------------------------- AC-24


def test_ac24_stored_text_only_while_materials_unchanged(api):
    t = uplink_task(api)
    written = {"reply": "通过后故障 Agent 会把 GE0/0/2 恢复起来，业务不会断。", "summary": "核心的备用上联断了，等你审核后恢复。", "advice": "批准后由故障 Agent 执行，再由风险 Agent 复评。"}
    model = FakeModel({"kind": "ask", "intent": "after", "objects": []}, written)
    aico_llm.use(model)
    api.say("risk", t.id, "批了以后会咋样")
    sit = api.situation("risk", t.id)
    template = "审核通过后，故障 Agent 只对批准的站点执行「恢复故障的上联端口」。这个动作不中断业务。执行后知识构建 Agent 把结果写入语义世界，风险 Agent 复评；复评通过的成员标为已验证，全部成员验证后任务完成。"
    assert sit["focus"]["answer"] == template and sit["focus"]["changed"] is False
    assert sit["subject"]["summary"] == "核心交换机配置了主备上联，但现在只有一条可用。审核通过后由 故障 Agent 执行「恢复故障的上联端口」，这个动作不中断业务。"

    # 事实变了：不再显示模型当时写的文字，改用按当前事实拼出的模板文字，并且不调用模型
    api.post(f"/tasks/{t.id}/start")
    api.post(f"/tasks/{t.id}/approve")
    calls = len(model.calls)
    sit = api.situation("risk", t.id)
    assert sit["focus"]["changed"] is True and sit["focus"]["text"] == "批了以后会咋样"
    assert sit["focus"]["answer"] == "动作「恢复故障的上联端口」已经执行，复评通过，不会再执行。"
    assert sit["advice"]["summary"] == sit["focus"]["answer"]
    assert sit["subject"]["summary"] == sit["default"]["summary"]
    assert len(model.calls) == calls
    # 对话记录里仍是当时的回答
    conv = api.get("/aico/conversations", world="risk").json()[0]
    assert api.get(f"/aico/conversations/{conv['id']}/turns").json()[-1]["reply"] == template


def test_ac24_rule_turns_also_report_changed_facts(api):
    t = uplink_task(api)
    api.say("risk", t.id, "怎么处理")
    assert api.situation("risk", t.id)["focus"]["changed"] is False
    api.post(f"/tasks/{t.id}/start")
    sit = api.situation("risk", t.id)
    assert sit["focus"]["changed"] is True and "现在是处理中" in sit["focus"]["answer"]


# ---------------------------------------------------------------- AC-25


def test_ac25_suggestions_are_understood(api):
    """每个世界的建议问题都能被规则识别。"""
    lead = api.get("/leads").json()[0]["id"]
    subjects = [
        ("risk", uplink_task(api).id), ("risk", api.task("固件低于基线", "BIT公司").id), ("value", api.task("Wi-Fi 6 改造机会", "集团总部").id),
        ("lead", lead), ("tenant", api.tenant().id), ("site", api.site("集团总部").id),
        ("device", api.device("SW-CORE-01").id), ("agent", "inspection"),
    ]
    for world, sid in subjects:
        pairs = None
        with api.session() as s:
            from app.services.situation import Situations
            from app.world.models import User

            sits = Situations(s, s.get(User, int(api.chen["X-User-Id"])))
            pairs = sits.suggestions(world, sits.load(world, sid))
        assert api.situation(world, sid)["suggestions"] == [text for text, _ in pairs][:4]
        for text, intent in pairs:
            assert intent_of(ask(api, world, sid, text)) == intent, (world, text)
    kanban = api.get("/kanban").json()["suggestions"]
    assert kanban == ["今天先做什么", "只看高风险", "只看安全", "看机会"]
    for text in kanban:
        api.post("/aico/conversations", {"world": "kanban"})
        assert api.say("kanban", None, text)["turn"]["kind"] == "focus"


def test_ac25_follow_ups_and_clarification(api):
    t = uplink_task(api)
    assert api.situation("risk", t.id)["suggestions"] == ["这是什么问题", "为什么是高风险", "怎么处理", "审核通过后会发生什么"]
    # 问过的类型不再建议
    sit = api.say("risk", t.id, "为什么是高风险")["situation"]
    assert sit["suggestions"] == ["这是什么问题", "怎么处理", "审核通过后会发生什么", "不处理会怎样"]
    sit = api.say("risk", t.id, "怎么处理")["situation"]
    assert sit["suggestions"] == ["这是什么问题", "审核通过后会发生什么", "不处理会怎样", "谁发现的"]
    # 落在业务领域以外：拒答，焦点和建议问题都不变
    out = api.say("risk", t.id, "今天天气怎么样")
    assert out["turn"]["kind"] == "decline" and out["situation"] == sit
    assert out["turn"]["reply"].startswith("这个问题不在我的业务领域里。")
    for text in ("这是什么问题", "审核通过后会发生什么", "不处理会怎样"):
        assert text in [c["text"] for c in out["turn"]["candidates"]]
    # 处理中的任务先建议审核相关的问题
    api.post(f"/tasks/{t.id}/start")
    api.post("/aico/conversations", {"world": "risk"})
    assert api.situation("risk", t.id)["suggestions"][:2] == ["为什么是高风险", "审核通过后会发生什么"]


def test_ac23_anthropic_compatible_client(monkeypatch):
    import anthropic

    sent = []

    class Text:
        def __init__(self, text):
            self.type = "text"
            self.text = text

    class Message:
        def __init__(self, text):
            self.content = [Text(text)]

    def script(*replies):
        queue = list(replies)

        def create(**kwargs):
            sent.append(kwargs)
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return Message(reply)

        return create

    model = aico_llm.AnthropicCompatible("https://example.invalid/", "sk-secret", "demo-model")
    assert model.client.api_key == "sk-secret"
    assert str(model.client.base_url).rstrip("/") == "https://example.invalid"
    monkeypatch.setattr(model.client.messages, "create", script('```json\n{"kind": "ask", "intent": "how"}\n```'))
    assert aico_llm.understand(model, "怎么处理", {"world": "risk"}) == {"kind": "ask", "intent": "how"}
    body = sent[-1]
    assert body["model"] == "demo-model" and "怎么处理" in body["messages"][0]["content"]
    assert body["system"] is aico_llm.UNDERSTAND_PROMPT
    assert body["max_tokens"] == 1024 and "temperature" not in body
    assert [s.id for s in aico_llm.AICO.steps] == ["route", "rewrite", "understand", "compose", "principle", "lookup", "model", "task", "term"]
    assert "tools" not in body
    assert [tool.name for tool in aico_llm.AICO.step("lookup").tools] == ["find", "describe", "web"]
    assert [tool.name for tool in aico_llm.AICO.step("task").tools] == ["look"]
    assert aico_llm.AICO.step("compose").tools == ()

    monkeypatch.setattr(model.client.messages, "create", script('{"reply": "好"}'))
    assert aico_llm.compose(model, "怎么处理", "材料") == {"reply": "好"}
    assert "tools" not in sent[-1] and "temperature" not in sent[-1]

    class Boom(anthropic.APIError):
        def __init__(self):
            Exception.__init__(self, "timeout")

    for bad in (Boom(), "不是 JSON", ""):
        monkeypatch.setattr(model.client.messages, "create", script(bad if isinstance(bad, Exception) else bad))
        with pytest.raises(aico_llm.LlmError) as e:
            aico_llm.compose(model, "怎么处理", "材料")
        assert "sk-secret" not in str(e.value)
