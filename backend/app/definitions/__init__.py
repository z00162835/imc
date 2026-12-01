"""预制定义、讲解内容和评估模型（SPEC 第 6 节）。

定义是声明式数据。感知 Agent 的发现带一个 `kind`，定义用 `observation` 字段声明
自己由哪种发现评估而来。风险定义声明严重度，等级由严重度和对象的影响面查矩阵得出；
`propose` 给出对一个成员对象的处置动作。价值定义声明商机得分四项的取分规则。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ..world.query import World


@dataclass(frozen=True)
class Observation:
    """感知 Agent 的一条发现。只在内存里，不落库。"""

    kind: str
    object_type: str  # device | site
    object_id: int
    found_by: str
    evidence: dict[str, Any]
    summary: str


@dataclass(frozen=True)
class Definition:
    id: str
    flow: str  # risk | value
    category: str | None
    name: str
    found_by: str
    observation: str
    description: str  # 说明
    goal_point: str  # 点状任务的目标模板，{主体} 是站点
    goal_pattern: str  # 模式任务的目标模板，{主体} 是租户
    basis: str  # 判定依据
    treatment: str  # 处置（价值定义是建议）
    consequence: str | None  # 不处置的后果
    review: str  # 审核要点（价值定义是决定要点）
    severity: int | None = None  # 风险定义的严重度，0-100
    action: str | None = None  # 风险定义的处置动作名
    disruptive: bool = False  # 动作是否会中断业务，决定分批的建议顺序
    propose: Callable[[World, int], dict[str, Any]] | None = None  # 对一个成员对象的动作
    opportunity: str | None = None  # 价值定义的机会类型，用来查伙伴的导向档案
    score: Callable[[World, list[int], str], dict[str, int]] | None = None  # 价值定义：客户价值、紧迫度、可行性
    aliases: tuple[str, ...] = ()  # 日常叫法。不单用「密码」或「口令」

    @property
    def treatment_label(self) -> str:
        return "处置" if self.flow == "risk" else "建议"

    @property
    def review_label(self) -> str:
        return "审核要点" if self.flow == "risk" else "决定要点"

    def goal_for(self, scope: str, subject_name: str) -> str:
        template = self.goal_pattern if scope == "pattern" else self.goal_point
        return template.replace("{主体}", subject_name)


def _close_mgmt(world: World, device_id: int) -> dict[str, Any]:
    name = world.device(device_id).name
    return {
        "kind": "set_device_facts",
        "device_id": device_id,
        "fields": {"mgmt_public_access": False},
        "label": f"关闭 {name} 的公网管理访问",
    }


def _reset_credential(world: World, device_id: int) -> dict[str, Any]:
    name = world.device(device_id).name
    return {
        "kind": "set_device_facts",
        "device_id": device_id,
        "fields": {"default_credential": False},
        "label": f"强制重置 {name} 的管理口令",
    }


def _restore_uplink(world: World, device_id: int) -> dict[str, Any]:
    down = [l for l in world.uplinks(device_id) if l.status != "up"]
    ports = "、".join(l.downstream_port for l in down)
    return {
        "kind": "set_link_status",
        "link_ids": [l.id for l in down],
        "value": "up",
        "label": f"恢复 {world.device(device_id).name} 故障的上联端口 {ports}",
    }


def _upgrade_firmware(world: World, device_id: int) -> dict[str, Any]:
    device = world.device(device_id)
    baseline = world.baseline(device)
    return {
        "kind": "set_device_facts",
        "device_id": device_id,
        "fields": {"firmware": baseline},
        "label": f"把 {device.name} 升级到基线版本 {baseline}",
    }


URGENCY = {"core": 5, "important": 3, "general": 1}  # 成员站点里最高的关键性


def _wifi_score(world: World, site_ids: list[int], scope: str) -> dict[str, int]:
    """Wi-Fi 6 改造机会的取分（SPEC 第 6.3 节）。客户价值用规模代替财务测算。"""
    aps = [d for sid in site_ids for d in world.devices(sid) if d.kind == "ap"]
    wifi5 = sum(d.wifi_standard == "wifi5" for d in aps)
    urgency = max(URGENCY[world.criticality(world.site(sid))] for sid in site_ids)
    return {
        "customer_value": 4 if wifi5 * 4 >= len(aps) * 3 else 3,
        "urgency": urgency,
        "feasibility": 4 if scope == "pattern" else 3,
        "ap_total": len(aps),
        "ap_wifi5": wifi5,
    }


DEFINITIONS: list[Definition] = [
    Definition(
        id="R-SEC-01",
        flow="risk",
        category="security",
        name="管理面暴露在公网",
        found_by="security",
        observation="mgmt_public_access",
        description="设备的管理接口（Web、SSH）可以从公网直接访问。",
        goal_point="关闭 {主体} 暴露在公网的管理访问",
        goal_pattern="关闭 {主体} 各站点暴露在公网的管理访问",
        basis="管理面被攻破后，攻击者可以修改配置、接管设备。暴露在公网的管理接口会被持续扫描和口令爆破，属于红线类问题。",
        treatment="关闭公网侧的管理访问，只允许从内网管理地址登录。",
        consequence="设备可能被未授权登录，站点出口被接管或中断。",
        review="确认伙伴不依赖公网地址远程管理这台设备。如果依赖，先准备好内网或 VPN 的管理通道。",
        severity=100,
        action="关闭公网管理访问",
        propose=_close_mgmt,
    ),
    Definition(
        id="R-SEC-02",
        flow="risk",
        category="security",
        name="使用出厂默认口令",
        found_by="security",
        observation="default_credential",
        aliases=("默认密码", "默认口令", "出厂口令", "出厂密码"),
        description="设备的管理账号仍是出厂默认口令。",
        goal_point="重置 {主体} 仍在使用默认口令的设备的管理口令",
        goal_pattern="重置 {主体} 各站点仍在使用默认口令的设备的管理口令",
        basis="默认口令是公开信息，任何能到达管理面的人都能登录，属于红线类问题。",
        treatment="强制重置管理口令。新口令由伙伴的口令管理流程保管。",
        consequence="内网里任何一台终端失陷后，攻击者可以直接登录这台设备。",
        review="确认重置后口令由谁保管；确认没有脚本或网管平台还在用旧口令登录。",
        severity=90,
        action="强制重置管理口令",
        propose=_reset_credential,
    ),
    Definition(
        id="R-AVL-01",
        flow="risk",
        category="availability",
        name="上联冗余失效",
        found_by="fault",
        observation="uplink_redundancy_lost",
        description="核心交换机配置了主备上联，但现在只有一条可用。",
        goal_point="恢复 {主体} 核心交换机的上联冗余",
        goal_pattern="恢复 {主体} 各站点核心交换机的上联冗余",
        basis="业务现在不受影响，但剩下的一条上联再出故障，整个站点就会断网。",
        treatment="恢复故障的上联端口，使两条上联都可用。",
        consequence="主上联故障时全站点业务中断，直到有人到场处理。",
        review="确认端口故障不是对端设备或线路的物理问题；恢复端口不影响正在承载业务的主上联。",
        severity=80,
        action="恢复故障的上联端口",
        propose=_restore_uplink,
    ),
    Definition(
        id="R-VER-01",
        flow="risk",
        category="version",
        name="固件低于基线",
        found_by="inspection",
        observation="firmware_below_baseline",
        description="设备固件版本低于该型号的推荐基线。",
        goal_point="把 {主体} 低于基线的设备升级到基线版本",
        goal_pattern="把 {主体} 低于基线的设备升级到基线版本",
        basis="低于基线的版本可能含有已经修复的缺陷和漏洞。目前没有已发生的故障。",
        treatment="升级到基线版本。升级过程中设备会重启。",
        consequence="已知缺陷可能在业务高峰触发；厂家的支持范围受限。",
        review="确认升级安排在业务低峰。核心设备重启会造成站点短时中断。",
        severity=50,
        action="升级到基线版本",
        disruptive=True,
        propose=_upgrade_firmware,
    ),
    Definition(
        id="V-WIFI-01",
        flow="value",
        category=None,
        name="Wi-Fi 6 改造机会",
        found_by="inspection",
        observation="wifi5_majority",
        description="站点的 AP 有一半以上还是 Wi-Fi 5。",
        goal_point="评估 {主体} 的 Wi-Fi 6 改造机会",
        goal_pattern="评估 {主体} 多个站点的 Wi-Fi 6 改造机会",
        basis="Wi-Fi 5 的 AP 在终端密集时容量不足，改造到 Wi-Fi 6 是可以向客户提出的升级项目。",
        treatment="向客户提出改造方案，替换 Wi-Fi 5 的 AP，并核对接入交换机的供电能力和端口速率。",
        consequence=None,
        review="确认客户近期有没有预算或改造计划。采纳表示伙伴会跟进这个机会；不采纳请写明原因。",
        opportunity="refresh",
        score=_wifi_score,
    ),
]

_BY_ID = {d.id: d for d in DEFINITIONS}


def get(definition_id: str) -> Definition:
    return _BY_ID[definition_id]


def for_flow(flow: str) -> list[Definition]:
    return [d for d in DEFINITIONS if d.flow == flow]


def found_by(agent_id: str) -> list[Definition]:
    return [d for d in DEFINITIONS if d.found_by == agent_id]


def find_mentioned(text: str) -> Definition | None:
    """句子里点到的定义。名字和别名长的优先，避免短词误中。"""
    lowered = text.lower().replace(" ", "")
    best: tuple[int, Definition] | None = None
    for definition in DEFINITIONS:
        for label in (definition.name, *definition.aliases):
            token = label.lower().replace(" ", "")
            if len(token) >= 2 and token in lowered and (best is None or len(token) > best[0]):
                best = (len(token), definition)
    return best[1] if best else None
