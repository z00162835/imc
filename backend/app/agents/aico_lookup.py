"""把一句话落到语义世界里已有的对象上（SPEC 第 9.7 节）。

规则或术语已经命中时不要调用这里。别名按最长匹配：设备全名，角色加类型，类型，租户简称。
唯一命中才打开页面。对不上唯一对象时列出候选。没有命令和报告这两项能力。
"""

from __future__ import annotations

import re
from typing import Any

from ..services.situation import Situations
from ..world.query import KIND_LABEL, ROLE_LABEL

_CAPABILITY = ("命令", "下发", "报告")
_ROLE_KIND = (
    ("核心交换机", "core", "switch"),
    ("出口防火墙", "edge", "firewall"),
    ("接入交换机", "access", "switch"),
    ("无线控制器", "controller", "ac"),
)
_KIND = (
    ("防火墙", "firewall"),
    ("交换机", "switch"),
    ("无线控制器", "ac"),
    ("AP", "ap"),
)
_CANNOT = "语义世界不能下发或查找命令，也不能生成报告。"


def _roster(sits: Situations, devices: list, label: str) -> str:
    """先写总数，每个租户最多 5 台，多出来的写「还有 N 台」。"""
    world = sits.scope.world
    buckets: dict[str, list] = {}
    order: list[str] = []
    for device in sorted(devices, key=lambda d: d.id):
        tenant = world.tenant(world.site(device.site_id).tenant_id).name
        if tenant not in buckets:
            order.append(tenant)
            buckets[tenant] = []
        buckets[tenant].append(device)
    parts = [f"{label}共 {len(devices)} 台。"]
    for tenant in order:
        group = sorted(buckets[tenant], key=lambda d: d.name)
        show = group[:5]
        names = "、".join(d.name for d in show)
        rest = len(group) - len(show)
        more = f"，还有 {rest} 台" if rest else ""
        parts.append(f"{tenant}：{names}{more}。")
    return "".join(parts)


def _device_fact(sits: Situations, device) -> str:
    world = sits.scope.world
    site = world.site(device.site_id)
    tenant = world.tenant(site.tenant_id)
    label = f"{ROLE_LABEL[device.role]}{KIND_LABEL[device.kind]}"
    return f"{device.name} 在{tenant.name}的{site.name}，是{label}，型号 {device.model}，固件 {device.firmware}。"


def _contained(text: str, name: str) -> bool:
    return name.lower() in text.lower()


def resolve(sits: Situations, text: str) -> dict[str, Any] | None:
    """当前世界的规则归不上时，试着把这句话落到已有对象上。落不上返回 None。"""
    world = sits.scope.world
    devices = world.devices()
    capability = any(word in text for word in _CAPABILITY)

    named = [d for d in devices if _contained(text, d.name)]
    if len(named) == 1:
        device = named[0]
        if capability:
            return {"mode": "answer", "reply": _CANNOT + _device_fact(sits, device), "topic": None}
        return {"mode": "open", "world": "device", "subject": device, "topic": f"{ROLE_LABEL[device.role]}{KIND_LABEL[device.kind]}"}
    if len(named) > 1:
        reply = _roster(sits, named, "名字对得上的设备")
        if capability:
            reply = _CANNOT + reply
        return {"mode": "answer", "reply": reply, "topic": None}

    for phrase, role, kind in _ROLE_KIND:
        if phrase in text:
            found = [d for d in devices if d.role == role and d.kind == kind]
            reply = _roster(sits, found, phrase)
            if capability:
                reply = _CANNOT + reply
            return {"mode": "answer", "reply": reply, "topic": None if capability else phrase}

    for phrase, kind in _KIND:
        if phrase in text and not any(p in text for p, _, _ in _ROLE_KIND):
            found = [d for d in devices if d.kind == kind]
            reply = _roster(sits, found, phrase)
            if capability:
                reply = _CANNOT + reply
            return {"mode": "answer", "reply": reply, "topic": None if capability else phrase}

    tenants = sits.scope.tenants()
    full = [t for t in tenants if _contained(text, t.name)]
    shorts = []
    for tenant in tenants:
        short = tenant.name.replace("公司", "")
        if len(short) >= 2 and re.search(rf"(?<![A-Za-z0-9-]){re.escape(short)}(?![A-Za-z0-9-])", text, re.IGNORECASE):
            shorts.append(tenant)
    picked = full or shorts
    if len(picked) == 1 and not capability:
        return {"mode": "open", "world": "tenant", "subject": picked[0], "topic": picked[0].name}
    if len(picked) == 1 and capability:
        return {"mode": "answer", "reply": _CANNOT + f"已经找到租户{picked[0].name}。", "topic": None}

    if "核心" in text and "交换机" not in text and "站点" not in text:
        sites = [s for s in world.sites() if world.criticality(s) == "core"]
        switches = [d for d in devices if d.role == "core" and d.kind == "switch"]
        reply = f"核心站点有 {len(sites)} 个，核心交换机有 {len(switches)} 台。要看哪一种，再说一下。"
        return {"mode": "answer", "reply": reply, "topic": None}

    tokens = sorted(re.findall(r"[A-Za-z][A-Za-z0-9-]{2,}", text), key=len, reverse=True)
    for token in tokens:
        hits = [d for d in devices if d.name.lower().startswith(token.lower()) and len(d.name) > len(token)]
        if len(hits) == 1 and not capability:
            device = hits[0]
            return {"mode": "open", "world": "device", "subject": device, "topic": f"{ROLE_LABEL[device.role]}{KIND_LABEL[device.kind]}"}
        if len(hits) > 1:
            reply = _roster(sits, hits, "名字对得上的设备")
            if capability:
                reply = _CANNOT + reply
            return {"mode": "answer", "reply": reply, "topic": None}

    if capability and len(named) == 1:
        return {"mode": "answer", "reply": _CANNOT + _device_fact(sits, named[0]), "topic": None}
    if capability:
        return {"mode": "answer", "reply": _CANNOT, "topic": None}
    return None
