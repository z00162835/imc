from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agents import aico, aico_llm, aico_search
from app.main import create_app
from app.world.models import Device, Finding, Link, Site, Task, Tenant, User
from app.world.tools import Gateway


class Api:
    """测试用的客户端：带身份请求头，并能直接读语义世界。"""

    def __init__(self, app):
        self.app = app
        self.http = TestClient(app)
        with self.session() as s:
            users = {u.name: u.id for u in s.scalars(select(User))}
        self.chen = {"X-User-Id": str(users["陈工"])}
        self.li = {"X-User-Id": str(users["李经理"])}

    def session(self):
        return self.app.state.sessions()

    def get(self, path, user=None, **params):
        return self.http.get(f"/api{path}", headers=user or self.chen, params=params)

    def post(self, path, body=None, user=None):
        return self.http.post(f"/api{path}", headers=user or self.chen, json=body or {})

    # ---- 读世界 ----
    def tasks(self):
        with self.session() as s:
            return list(s.scalars(select(Task).order_by(Task.id)))

    def task(self, title, subject=None):
        """按标题和主体名（站点或租户）找任务；有多条时取最新的。"""
        with self.session() as s:
            for t in s.scalars(select(Task).order_by(Task.id.desc())):
                name = s.get(Tenant if t.subject_type == "tenant" else Site, t.subject_id).name
                if t.title == title and (subject is None or name == subject):
                    return t
        raise AssertionError(f"没有任务 {title} {subject}")

    def members(self, task):
        with self.session() as s:
            return list(s.scalars(select(Finding).where(Finding.task_id == task.id).order_by(Finding.id)))

    def findings(self):
        with self.session() as s:
            return list(s.scalars(select(Finding).order_by(Finding.id)))

    def change(self, device_name, **fields):
        """让一台设备的事实发生变化（相当于一个模拟事件），并触发一轮。"""
        with self.session() as s:
            change = {"kind": "set_device_facts", "device_id": self.device(device_name).id, "fields": fields}
            Gateway(s).sync("knowledge", change, "测试")
            result = aico.dispatch(s)
            s.commit()
            return result

    def device(self, name):
        with self.session() as s:
            return s.scalars(select(Device).where(Device.name == name)).one()

    def site(self, name):
        with self.session() as s:
            return s.scalars(select(Site).where(Site.name == name)).one()

    def tenant(self, name="BIT公司"):
        with self.session() as s:
            return s.scalars(select(Tenant).where(Tenant.name == name)).one()

    def uplinks(self, device_name):
        d = self.device(device_name)
        with self.session() as s:
            return list(s.scalars(select(Link).where(Link.downstream_device_id == d.id).order_by(Link.id)))

    def facts(self):
        """世界事实的快照，用来断言「世界事实不变」。"""
        with self.session() as s:
            devices = [
                (d.name, d.model, d.firmware, d.wifi_standard, d.mgmt_public_access, d.default_credential)
                for d in s.scalars(select(Device).order_by(Device.id))
            ]
            links = [(l.id, l.status) for l in s.scalars(select(Link).order_by(Link.id))]
        return devices, links

    def task_state(self):
        return [(t.id, t.title, t.goal, t.status, t.subject_type, t.subject_id) for t in self.tasks()]

    # ---- 常用动作 ----
    def say(self, world, subject_id, text, user=None):
        body = {"world": world, "text": text}
        if subject_id is not None:
            body["subject_id"] = subject_id
        r = self.post("/aico", body, user)
        assert r.status_code == 200, r.text
        return r.json()

    def situation(self, world, sid, user=None, **params):
        r = self.get("/situations", user, world=world, id=sid, **params)
        assert r.status_code == 200, r.text
        return r.json()

    def metrics(self, user=None):
        return {m["key"]: m["value"] for m in self.get("/kanban", user).json()["metrics"]}


@pytest.fixture(autouse=True)
def no_model():
    """测试默认不接模型，走确定性路径；要测模型路径的用例自己 `aico_llm.use(假模型)`。"""
    aico_llm.use(None)
    aico_search.use(None)
    analysis_mod = __import__("app.agents.analysis", fromlist=["use_clock"])
    analysis_mod.use_clock(None)
    yield
    aico_llm.reset()
    aico_search.reset()
    analysis_mod.use_clock(None)


@pytest.fixture
def api():
    return Api(create_app("sqlite://"))


def labels(situation, group=None):
    """事态相关信息里的条目标签。"""
    return [
        i["label"]
        for g in situation["related"]
        if group is None or g["group"] == group
        for i in g["items"]
    ]


def item_ids(situation):
    return [i["id"] for g in situation["related"] for i in g["items"]]
