"""AC-42：离线例句不进默认测试。这里不读取例句，也不联网。"""

from __future__ import annotations

import eval.replay as replay
from app.agents.aico_dialog import grounded


def test_ac42_without_a_model_the_replay_does_not_read_cases(monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("读取了例句")

    monkeypatch.setattr(replay, "load_cases", boom)
    assert replay.run(None) == 2
    assert replay.CASE_FILE.parent.name == "eval"
    assert replay.CASE_FILE.name == "aico_cases.jsonl"
    assert replay.CASE_FILE.is_file()


def test_ac42_judge_uses_kind_intent_and_grounding():
    materials = "当前有 3 台设备仍是这种情况。"
    ok = {
        "kind": "answer",
        "intent": "definition",
        "reply": "当前有 3 台设备仍是这种情况。",
        "principle": "",
        "concept": "",
    }
    expect = {"kind": "answer", "intent": "definition"}
    assert replay.judge(ok, expect, materials, "使用默认密码的风险是什么", []) is None
    assert replay.judge(dict(ok, kind="decline"), expect, materials, "使用默认密码的风险是什么", []) == "kind"
    drifted = dict(ok, principle="大约有 99 台。")
    assert replay.judge(drifted, expect, materials, "使用默认密码的风险是什么", []) == "principle"
    assert grounded("大约有 99 台。", materials, "使用默认密码的风险是什么", []) is False
