"""按轮查看和承接：从回答进入那一轮的事态（SPEC AC-26）。不配置模型。"""

from __future__ import annotations

from conftest import item_ids
from test_aico import ACC_01_APS, HQ_DOWNSTREAM, dev, uplink_task


def turn_count(api, world):
    return sum(c["turn_count"] for c in api.get("/aico/conversations", world=world).json())


def test_ac26_read_an_older_turn_without_writing(api):
    t = uplink_task(api)
    first = api.say("risk", t.id, "为什么是高风险")
    second = api.say("risk", t.id, "怎么处理")
    tasks, facts, turns = api.task_state(), api.facts(), turn_count(api, "risk")

    old = api.situation("risk", t.id, turn_id=first["turn"]["id"])
    assert old["focus"]["turn_id"] == first["turn"]["id"] and old["focus"]["latest"] is False
    assert old["focus"]["intent"] == "level" and old["focus"]["text"] == "为什么是高风险"
    # 说明、相关信息和建议是定级那一轮的，不是「怎么处理」的
    for key in ("subject", "related", "advice", "emphasis"):
        assert old[key] == first["situation"][key]
        assert old["advice"] != second["situation"]["advice"]

    now = api.situation("risk", t.id)
    assert now["focus"]["turn_id"] == second["turn"]["id"] and now["focus"]["latest"] is True
    # 带当前焦点的轮号读取，和不带一样
    assert api.situation("risk", t.id, turn_id=second["turn"]["id"]) == now

    assert (api.task_state(), api.facts(), turn_count(api, "risk")) == (tasks, facts, turns)


def test_ac26_follow_up_inherits_the_viewed_turn(api):
    t = uplink_task(api)
    first = api.say("risk", t.id, "看 SW-ACC-01")
    api.say("risk", t.id, "看 SW-CORE-01")

    r = api.post("/aico", {"world": "risk", "subject_id": t.id, "text": "影响", "turn_id": first["turn"]["id"]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert item_ids(out["situation"]) == dev(api, *ACC_01_APS)
    # 追问写成新的一轮，成为当前焦点
    assert out["turn"]["id"] > first["turn"]["id"] and out["situation"]["focus"]["latest"] is True
    assert api.situation("risk", t.id)["focus"]["turn_id"] == out["turn"]["id"]

    # 不带轮号：承接当前焦点。先回到 SW-CORE-01 再问
    api.say("risk", t.id, "看 SW-CORE-01")
    sit = api.say("risk", t.id, "影响")["situation"]
    assert sorted(item_ids(sit)) == sorted(dev(api, *HQ_DOWNSTREAM))


def test_ac26_unrecognized_keeps_the_viewed_turn(api):
    t = uplink_task(api)
    first = api.say("risk", t.id, "为什么是高风险")
    api.say("risk", t.id, "怎么处理")
    viewed = api.situation("risk", t.id, turn_id=first["turn"]["id"])
    for text, kind in (("今天天气怎么样", "decline"), ("换成 Wi-Fi 6 那个机会", "out_of_scope")):
        out = api.post("/aico", {"world": "risk", "subject_id": t.id, "text": text, "turn_id": first["turn"]["id"]}).json()
        assert out["turn"]["kind"] == kind and out["situation"] == viewed


def test_ac26_kanban_turn(api):
    first = api.say("kanban", None, "只看安全风险")
    second = api.say("kanban", None, "集团总部")
    assert len(first["emphasis"]["item_ids"]) == 5

    old = api.get("/kanban", turn_id=first["turn"]["id"])
    assert old.status_code == 200 and old.json()["emphasis"] == first["emphasis"]
    assert api.get("/kanban").json()["emphasis"] == second["emphasis"]
    assert second["emphasis"]["item_ids"] == [api.task("管理面暴露在公网", "集团总部").id]

    # 在第一轮上继续收窄：安全 + 高风险，不带「集团总部」这个条件
    out = api.post("/aico", {"world": "kanban", "text": "南京站点", "turn_id": first["turn"]["id"]}).json()
    assert out["emphasis"]["item_ids"] == [api.task("使用出厂默认口令", "南京站点").id]


def test_ac26_older_turn_is_recomputed_on_current_facts(api):
    t = uplink_task(api)
    first = api.say("risk", t.id, "怎么处理")
    api.say("risk", t.id, "为什么是高风险")
    assert api.situation("risk", t.id, turn_id=first["turn"]["id"])["focus"]["changed"] is False
    api.post(f"/tasks/{t.id}/start")
    sit = api.situation("risk", t.id, turn_id=first["turn"]["id"])
    assert sit["focus"]["changed"] is True and "现在是处理中" in sit["focus"]["answer"]
    assert sit["focus"]["reply"] == first["turn"]["reply"]


def test_ac26_invalid_turn_is_404_and_writes_nothing(api):
    t, other = uplink_task(api), api.task("管理面暴露在公网", "集团总部")
    focus = api.say("risk", t.id, "看上联")["turn"]["id"]
    unclear = api.say("risk", t.id, "今天天气怎么样")["turn"]["id"]
    theirs = api.say("risk", t.id, "看上联", user=api.li)["turn"]["id"]
    kanban = api.say("kanban", None, "只看安全风险")["turn"]["id"]

    def refused(world, sid, turn_id):
        before = turn_count(api, world)
        body = {"world": world, "text": "影响" if world != "kanban" else "只看高风险", "turn_id": turn_id}
        if world == "kanban":
            read = api.get("/kanban", turn_id=turn_id)
        else:
            body["subject_id"] = sid
            read = api.get("/situations", world=world, id=sid, turn_id=turn_id)
        assert read.status_code == 404, read.text
        assert api.post("/aico", body).status_code == 404
        assert turn_count(api, world) == before

    refused("risk", t.id, unclear)  # 不是 focus 的轮
    refused("risk", t.id, theirs)  # 别的用户的轮
    refused("risk", other.id, focus)  # 别的主体的轮
    refused("risk", t.id, kanban)  # 别的世界的轮
    refused("kanban", None, focus)
    refused("risk", t.id, 99999)  # 不存在
    assert api.situation("risk", t.id, turn_id=focus)["focus"]["turn_id"] == focus

    # 新建对话后，原来的轮不在当前对话里
    api.post("/aico/conversations", {"world": "risk"})
    api.post("/aico/conversations", {"world": "kanban"})
    refused("risk", t.id, focus)
    refused("kanban", None, kanban)


def test_ac35_cross_world_log_is_per_user_and_read_only(api):
    t = uplink_task(api)
    risk = api.say("risk", t.id, "为什么是高风险")
    kanban = api.say("kanban", None, "什么是风险分")
    api.say("risk", t.id, "怎么处理", user=api.li)
    before = api.get("/aico/log").json()

    api.post("/aico/conversations", {"world": "site"})
    rows = api.get("/aico/log").json()
    assert rows == before
    assert [row["text"] for row in rows] == ["什么是风险分", "为什么是高风险"]
    assert rows[0]["kind"] == "answer" and rows[0]["subject_title"] == "工作台"
    assert rows[0]["reply"] == kanban["turn"]["reply"]
    assert rows[0]["conversation_title"]
    assert rows[1]["kind"] == "focus"
    assert rows[1]["reply"] == risk["turn"]["reply"]
    assert "集团总部" in rows[1]["subject_title"]

    assert [row["text"] for row in api.get("/aico/log", q="集团总部").json()] == ["为什么是高风险"]
    assert [row["text"] for row in api.get("/aico/log", world="kanban").json()] == ["什么是风险分"]
    assert api.get("/aico/log", world="nope").status_code == 422

    assert [row["text"] for row in api.get("/aico/log", user=api.li).json()] == ["怎么处理"]
    assert api.post("/demo/reset").status_code == 200
    assert api.get("/aico/log").json() == []
