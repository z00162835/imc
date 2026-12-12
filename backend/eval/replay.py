"""离线回放模型路径。不进 pytest。没有模型配置时不读例句、不联网。

在 backend 目录执行：

    uv run python -m eval.replay

退出码：0 通过，1 有例句没通过，2 环境变量不全。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import select

from app.agents import aico_dialog, aico_llm
from app.agents.aico_dialog import _definition_reply, _known_names, find_mentioned, grounded
from app.definitions import get as definition_get
from app.main import create_app
from app.services.situation import Situations
from app.world.models import Site, Task, Tenant, Turn, User

CASE_FILE = Path(__file__).with_name("aico_cases.jsonl")


def load_cases(path: Path = CASE_FILE) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def judge(actual: dict, expect: dict, materials: str, question: str, names: list[str]) -> str | None:
    """封闭的 kind、问题类型，以及文字是否 grounded。通过返回 None。"""
    if actual.get("kind") != expect.get("kind"):
        return "kind"
    if "intent" in expect and actual.get("intent") != expect["intent"]:
        return "intent"
    if "navigate_world" in expect and actual.get("navigate_world") != expect["navigate_world"]:
        return "navigate"
    for key in ("reply", "principle", "concept"):
        text = actual.get(key) or ""
        if text and not grounded(text, materials, question, names):
            return key
    return None


def run(model) -> int:
    """没有模型时直接返回，不打开例句。"""
    if model is None:
        print("未配置 IMC_LLM_BASE_URL、IMC_LLM_API_KEY、IMC_LLM_MODEL，不读取例句，也不联网。")
        return 2
    aico_llm.use(model)
    try:
        return _replay(load_cases())
    finally:
        aico_llm.reset()


def main() -> int:
    aico_llm.reset()
    return run(aico_llm.get())


def _turns(case: dict) -> list[dict]:
    if "turns" in case:
        return case["turns"]
    return [case]


def _find_task(session, subject: dict) -> int:
    for task in session.scalars(select(Task).order_by(Task.id.desc())):
        model = Site if task.subject_type == "site" else Tenant
        name = session.get(model, task.subject_id).name
        if task.title == subject["title"] and name == subject["site"]:
            return task.id
    raise RuntimeError(f"没有任务 {subject['title']} {subject['site']}")


def _intent(session, data: dict, text: str, facts_from: str) -> str | None:
    focus = ((data.get("situation") or {}).get("focus")) or {}
    if focus.get("intent"):
        return focus["intent"]
    row = session.get(Turn, data["turn"]["id"])
    if row is not None and row.focus and row.focus.get("intent"):
        return row.focus["intent"]
    if facts_from == "definition" and find_mentioned(text) is not None:
        return "definition"
    return None


def _materials(session, sits: Situations, data: dict, turn: dict) -> str:
    source = turn["facts_from"]
    if source == "none":
        return turn["text"]
    if source == "definition":
        mentioned = find_mentioned(turn["text"])
        return _definition_reply(sits, definition_get(mentioned.id))
    sit = data.get("situation") or {}
    subject = sit.get("subject") or {}
    if subject:
        lines = [subject.get("title") or "", subject.get("summary") or ""]
        lines += [f"{item['label']}：{item['value']}" for item in subject.get("facts") or []]
        advice = sit.get("advice") or {}
        lines.append(advice.get("explanation") or "")
        lines += [step.get("text") or "" for step in advice.get("steps") or []]
        return "\n".join(lines)
    titles = [task.title for task in session.scalars(select(Task))]
    sites = [site.name for site in session.scalars(select(Site))]
    return "\n".join([*titles, *sites])


def _replay(cases: list[dict]) -> int:
    from fastapi.testclient import TestClient

    app = create_app("sqlite://")
    http = TestClient(app)
    with app.state.sessions() as session:
        user = session.scalars(select(User).where(User.name == "陈工")).one()
        user_id = user.id
    headers = {"X-User-Id": str(user_id)}
    failed = 0
    for case in cases:
        label = case.get("id") or case["text"]
        for turn in _turns(case):
            subject_id = None
            if turn.get("subject"):
                with app.state.sessions() as session:
                    subject_id = _find_task(session, turn["subject"])
            body = {"world": turn["world"], "text": turn["text"]}
            if subject_id is not None:
                body["subject_id"] = subject_id
            response = http.post("/api/aico", headers=headers, json=body)
            if response.status_code != 200:
                print(f"{label}：接口 {response.status_code}")
                failed += 1
                continue
            data = response.json()
            with app.state.sessions() as session:
                sits = Situations(session, session.get(User, user_id))
                intent = _intent(session, data, turn["text"], turn["facts_from"])
                materials = _materials(session, sits, data, turn)
                names = _known_names(sits)
                if turn["facts_from"] == "definition" and data["turn"]["reply"] != materials:
                    print(f"{label}：世界句不是定义模板")
                    failed += 1
                    continue
            actual = {
                "kind": data["turn"]["kind"],
                "intent": intent,
                "navigate_world": (data.get("navigate") or {}).get("world"),
                "reply": data["turn"]["reply"],
                "principle": data["turn"].get("principle") or "",
                "concept": data["turn"].get("concept") or "",
            }
            reason = judge(actual, turn["expect"], materials, turn["text"], names)
            if reason is None:
                print(f"{label}：通过")
            else:
                print(f"{label}：未通过，{reason}")
                failed += 1
    if failed:
        print(f"结论：未通过。{failed} 条。")
        return 1
    print("结论：通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
