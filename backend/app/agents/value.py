"""价值 Agent：用价值定义把发现评估成商业机会，算商机得分和分级。"""

from __future__ import annotations

from .. import definitions
from ..definitions import Definition, Observation
from ..world.query import World
from ..world.tools import Gateway
from .registry import AgentSpec, register
from .risk import Assessment

ID = "value"

WEIGHTS = (("customer_value", 0.30), ("urgency", 0.25), ("feasibility", 0.25), ("orientation", 0.20))


def score(world: World, definition: Definition, site_ids: list[int], scope: str) -> dict:
    """商机得分（SPEC 第 6.3 节）：四项各 1-5 分，加权后分 A、B、C。

    伙伴导向只在这里读取，风险评估不读它。
    """
    parts = definition.score(world, site_ids, scope)
    tenant = world.tenant(world.site(site_ids[0]).tenant_id)
    partner = world.partner(world.customer(tenant.customer_id).partner_id)
    parts["orientation"] = int(partner.orientation.get(definition.opportunity, 3))
    total = round(sum(parts[key] * weight for key, weight in WEIGHTS), 2)
    grade = "A" if total >= 4.0 else "B" if total >= 3.0 else "C"
    if grade == "A" and parts["customer_value"] < 3:
        grade = "B"  # 客户价值低于 3 分的不进 A
    return {"parts": parts, "total": total, "grade": grade}


def evaluate(gw: Gateway, observations: list[Observation]) -> list[Assessment]:
    world = gw.query(ID)
    new: list[Assessment] = []
    for definition in definitions.for_flow("value"):
        for obs in observations:
            if obs.kind != definition.observation:
                continue
            if gw.existing_finding(definition.id, obs.object_type, obs.object_id):
                continue
            own = score(world, definition, [obs.object_id], "point")  # 这个站点单独成立时的得分
            finding = gw.open_finding(ID, definition, obs, obs.object_id, score=own["total"], scoring=own)
            new.append(Assessment(finding, definition, obs))
    return new


SPEC = register(
    AgentSpec(
        id=ID,
        name="价值 Agent",
        layer="business",
        description="用价值定义把发现评估成商业机会，算商机得分并分级",
        tools=("world.query", "findings.open"),
        order=2,
    ),
    behavior=__import__("sys").modules[__name__],
)
