"""等待回答时，处理步骤先到界面，回答仍一次返回（SPEC 第 24 版）。"""

from __future__ import annotations

import json
import threading
import time

from app.agents import aico_llm


def _lines(text: str) -> list[dict]:
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_stream_lists_steps_then_the_same_answer(api):
    task = api.task("Wi-Fi 6 改造机会", "集团总部")
    body = {"world": "value", "subject_id": task.id, "text": "这是什么问题"}
    plain = api.post("/aico", body).json()
    streamed = _lines(api.post("/aico/stream", {"world": "value", "subject_id": task.id, "text": "为什么是这个等级"}).text)
    steps = [item["step"] for item in streamed if item["event"] == "step"]
    done = next(item for item in streamed if item["event"] == "done")
    assert [item["label"] for item in steps] == ["对照已有问法", "根据当前事实写回答"]
    assert done["result"]["turn"]["steps"] == steps
    assert done["result"]["turn"]["reply"]
    assert plain["turn"]["steps"][0]["label"] == "对照已有问法"


def test_the_first_step_arrives_before_the_model_returns(api):
    release = threading.Event()
    finished_at: list[float] = []

    class Hold:
        name = "hold"

        def complete(self, system, user):
            release.wait(2)
            finished_at.append(time.monotonic())
            return {"route": "rule"}

    aico_llm.use(Hold())
    task = api.task("Wi-Fi 6 改造机会", "集团总部")
    started = time.monotonic()
    with api.http.stream(
        "POST",
        "/api/aico/stream",
        headers=api.chen,
        json={"world": "value", "subject_id": task.id, "text": "这事儿咋整"},
    ) as response:
        lines = response.iter_lines()
        first = json.loads(next(lines))
        seen_at = time.monotonic()
        release.set()
        rest = [json.loads(line) for line in lines if line.strip()]
    assert first == {"event": "step", "step": {"id": "rules", "label": "对照已有问法"}}
    assert finished_at and seen_at < finished_at[0], (seen_at - started, finished_at[0] - started)
    assert rest[-1]["event"] == "done"
    assert rest[-1]["result"]["turn"]["reply"]
