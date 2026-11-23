"""风险 Agent：用风险定义把发现评估成风险事态，算影响面、风险分和等级；动作执行后复评；记录审核意见。"""

from __future__ import annotations

from dataclasses import dataclass

from .. import definitions
from ..definitions import Definition, Observation
from ..world.models import Finding
from ..world.query import LEVEL_MATRIX, World, impact_band, severity_band
from ..world.tools import Gateway
from .registry import AgentSpec, register

ID = "risk"


@dataclass
class Assessment:
    """一条新成立的事态，连同它的定义和来源发现。"""

    finding: Finding
    definition: Definition
    observation: Observation


def rate(world: World, definition: Definition, device_id: int) -> dict:
    """定级（SPEC 第 6.2 节）：等级 = 定义的严重度 × 对象的影响面，查矩阵。不读伙伴导向。"""
    device = world.device(device_id)
    site = world.site(device.site_id)
    impact = world.impact(device)
    band = impact_band(impact)
    return {
        "impact": impact,
        "score": round(definition.severity * impact, 1),
        "level": LEVEL_MATRIX[severity_band(definition.severity)][band],
        "scoring": {
            "severity": definition.severity,
            "severity_band": severity_band(definition.severity),
            "bia": world.bia(site),
            "criticality": world.criticality(site),
            "radius": world.radius(device),
            "impact": impact,
            "impact_band": band,
        },
    }


def evaluate(gw: Gateway, observations: list[Observation]) -> tuple[list[Assessment], list[Finding]]:
    world = gw.query(ID)
    new: list[Assessment] = []
    holding: set[tuple[str, str, int]] = set()
    for definition in definitions.for_flow("risk"):
        for obs in observations:
            if obs.kind != definition.observation:
                continue
            holding.add((definition.id, obs.object_type, obs.object_id))
            if gw.existing_finding(definition.id, obs.object_type, obs.object_id):
                continue
            site_id = world.device(obs.object_id).site_id
            finding = gw.open_finding(ID, definition, obs, site_id, **rate(world, definition, obs.object_id))
            new.append(Assessment(finding, definition, obs))

    # 复评：已有的风险事态不再成立，则标为 resolved
    resolved: list[Finding] = []
    new_ids = {a.finding.id for a in new}
    for finding in world.findings("active"):
        definition = definitions.get(finding.definition_id)
        if definition.flow != "risk" or finding.id in new_ids:
            continue
        if (finding.definition_id, finding.object_type, finding.object_id) not in holding:
            gw.resolve_finding(ID, finding)
            resolved.append(finding)
    return new, resolved


SPEC = register(
    AgentSpec(
        id=ID,
        name="风险 Agent",
        layer="business",
        description="用风险定义把发现评估成风险事态，按严重度和影响面定等级，提出处置动作；动作执行后复评；记录审核意见",
        tools=("world.query", "findings.open", "findings.resolve"),
        order=1,
    ),
    behavior=__import__("sys").modules[__name__],
)
