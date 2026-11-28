"""种子事实（SPEC 第 10 节）。只写事实，不写事态、任务和对话。

站点按三种组网模板生成，这里只列模板和偏离模板的事实。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from .models import Customer, Device, DeviceModel, Link, Partner, Site, Tenant, User

MODELS = [
    ("FW-3000", "firewall", "9.0.2"),
    ("SW-5800", "switch", "7.2.3"),
    ("SW-3600", "switch", "6.4.1"),
    ("AC-6600", "ac", "5.1.0"),
    ("AP-510", "ap", "3.4.0"),
    ("AP-650", "ap", "3.4.0"),
]

# 站点, 站点码, 模板, 业务承载, 故障影响半径, 监管属性, 冗余角色
SITES = [
    ("集团总部", "01", "hq", 100, 100, 70, 100),
    ("深圳研发中心", "11", "regional", 100, 70, 70, 70),
    ("南京站点", "21", "regional", 70, 70, 70, 100),
    ("上海站点", "31", "regional", 70, 40, 70, 70),
    ("广州站点", "41", "branch", 40, 40, 40, 40),
    ("成都站点", "51", "branch", 40, 40, 40, 40),
    ("杭州站点", "61", "branch", 40, 40, 40, 40),
    ("武汉站点", "71", "branch", 40, 40, 40, 40),
]

# 模板：接入交换机各自带的 AP 数、核心上联条数、是否有无线控制器
TEMPLATES = {
    "hq": {"aps_per_access": (2, 2, 2), "uplinks": 2, "controller": True},
    "regional": {"aps_per_access": (2, 1), "uplinks": 2, "controller": False},
    "branch": {"aps_per_access": (1,), "uplinks": 1, "controller": False},
    # 超市：总部数据中心集中放无线控制器；配送中心分仓储、冷链、办公；门店没有本地控制器
    "dc": {"aps_per_access": (2, 2, 2), "uplinks": 2, "controller": True},
    "rdc": {"aps_per_access": (2, 2, 1), "uplinks": 2, "controller": False},
    "flagship": {"aps_per_access": (2, 2), "uplinks": 2, "controller": False},
    "store": {"aps_per_access": (2,), "uplinks": 1, "controller": False},
    "community": {"aps_per_access": (1,), "uplinks": 1, "controller": False},
}

# Joy公司：多地域超市。前缀、模板、四个 BIA 因子。设备名用前缀，避免和 BIT 的站点码撞名
JOY_SITES = [
    ("Joy总部数据中心", "JOY-DC", "dc", 100, 100, 70, 100),
    ("华南配送中心", "JOY-GD", "rdc", 70, 70, 70, 100),
    ("华东配送中心", "JOY-HD", "rdc", 70, 70, 70, 70),
    ("深圳海岸城店", "JOY-SZ", "flagship", 70, 40, 40, 100),
    ("上海南京路店", "JOY-SH", "flagship", 70, 40, 40, 100),
    ("广州北京路店", "JOY-GZ", "store", 40, 40, 40, 40),
    ("成都春熙路店", "JOY-CD", "store", 40, 40, 40, 40),
    ("杭州湖滨社区店", "JOY-HZ", "community", 40, 40, 40, 0),
]
# 偏离模板的事实。点名的设备在首轮评估时产生事态；Joy 只点到两个 Wi-Fi 5 占多数的站点，避免合成模式机会
MGMT_PUBLIC = {"FW-EDGE-01", "JOY-SZ-FW"}
DEFAULT_CREDENTIAL = {"SW-CORE-21", "SW-ACC-41", "JOY-HZ-ACC1"}
OLD_FIRMWARE = {
    "AC-01": "5.0.4",
    "SW-CORE-21": "7.1.9",
    "SW-CORE-31": "7.1.9",
    "SW-CORE-41": "7.1.9",
    "SW-ACC-41": "6.3.8",
    "SW-CORE-61": "7.1.9",
    "SW-ACC-71": "6.3.8",
    "JOY-GD-CORE": "7.1.9",
    "JOY-GZ-CORE": "7.1.9",
    "JOY-CD-CORE": "7.1.9",
}
WIFI5_APS = {
    "AP-01-01",
    "AP-01-02",
    "AP-01-03",
    "AP-01-04",
    "AP-41-01",
    "JOY-SZ-AP01",
    "JOY-SZ-AP02",
    "JOY-SZ-AP03",
    "JOY-HZ-AP01",
}
DOWN_LINKS = {("SW-CORE-01", "GE0/0/2"), ("JOY-SH-CORE", "GE0/0/2")}  # （下游设备, 下游端口）

BASELINE = {model: baseline for model, _, baseline in MODELS}
PARTNER_ORIENTATION = {"refresh": 3}  # 岭南智网对「换代改造」类机会的匹配分


def site_layout(code: str, template: str, prefix: str | None = None) -> tuple[list[tuple], list[tuple]]:
    """按模板生成一个站点的设备和链路。

    设备：(名称, kind, role, 型号)；链路：(下游设备, 下游端口, 上游设备, 上游端口)。
    BIT 用站点码命名。Joy 传入 prefix，设备名是「前缀-角色」，避免和 BIT 撞名。
    """
    t = TEMPLATES[template]
    if prefix:
        fw, core, ac = f"{prefix}-FW", f"{prefix}-CORE", f"{prefix}-AC"
        acc_name = lambda i: f"{prefix}-ACC{i}"
        ap_name = lambda n: f"{prefix}-AP{n:02d}"
    else:
        fw, core, ac = f"FW-EDGE-{code}", f"SW-CORE-{code}", f"AC-{code}"
        acc_name = lambda i: f"SW-ACC-{code[0]}{i}"
        ap_name = lambda n: f"AP-{code}-{n:02d}"
    devices = [(fw, "firewall", "edge", "FW-3000"), (core, "switch", "core", "SW-5800")]
    links = [(core, f"GE0/0/{i}", fw, f"GE0/0/{i}") for i in range(1, t["uplinks"] + 1)]
    if t["controller"]:
        devices.append((ac, "ac", "controller", "AC-6600"))
        links.append((ac, "GE0/0/1", core, "GE0/0/10"))
    ap_no = 0
    for i, ap_count in enumerate(t["aps_per_access"], start=1):
        acc = acc_name(i)
        devices.append((acc, "switch", "access", "SW-3600"))
        links.append((acc, "GE0/0/24", core, f"GE0/0/{10 + i}"))
        for j in range(ap_count):
            ap_no += 1
            ap = ap_name(ap_no)
            devices.append((ap, "ap", "access", "AP-510" if ap in WIFI5_APS else "AP-650"))
            links.append((ap, "GE0", acc, f"GE0/0/{3 + j}"))
    return devices, links


def add_site(session: Session, tenant_id: int, name: str, template: str, biz: int, radius: int, compliance: int, redundancy: int, layout, links) -> None:
    site = Site(
        name=name,
        tenant_id=tenant_id,
        template=template,
        biz_level=biz,
        outage_radius=radius,
        compliance=compliance,
        redundancy=redundancy,
    )
    session.add(site)
    session.flush()
    devices: dict[str, Device] = {}
    for dev_name, kind, role, model in layout:
        wifi = None
        if kind == "ap":
            wifi = "wifi5" if dev_name in WIFI5_APS else "wifi6"
        devices[dev_name] = Device(
            name=dev_name,
            site_id=site.id,
            kind=kind,
            role=role,
            model=model,
            firmware=OLD_FIRMWARE.get(dev_name, BASELINE[model]),
            wifi_standard=wifi,
            mgmt_public_access=dev_name in MGMT_PUBLIC,
            default_credential=dev_name in DEFAULT_CREDENTIAL,
        )
        session.add(devices[dev_name])
    session.flush()
    for down, down_port, up, up_port in links:
        session.add(
            Link(
                site_id=site.id,
                upstream_device_id=devices[up].id,
                upstream_port=up_port,
                downstream_device_id=devices[down].id,
                downstream_port=down_port,
                status="down" if (down, down_port) in DOWN_LINKS else "up",
            )
        )
    session.flush()


def write_seed(session: Session) -> None:
    partner = Partner(name="岭南智网", orientation=dict(PARTNER_ORIENTATION))
    session.add(partner)
    session.flush()
    customer = Customer(name="BIT公司", partner_id=partner.id)
    session.add(customer)
    session.flush()
    session.add(User(name="陈工", org_type="partner", org_id=partner.id, title="服务工程师", role="engineer"))
    session.add(User(name="李经理", org_type="partner", org_id=partner.id, title="服务经理", role="manager"))
    tenant = Tenant(name="BIT公司", customer_id=customer.id)
    session.add(tenant)
    for model, kind, baseline in MODELS:
        session.add(DeviceModel(model=model, kind=kind, baseline_firmware=baseline))
    session.flush()

    for name, code, template, biz, radius, compliance, redundancy in SITES:
        add_site(session, tenant.id, name, template, biz, radius, compliance, redundancy, *site_layout(code, template))

    joy_customer = Customer(name="Joy公司", partner_id=partner.id)
    session.add(joy_customer)
    session.flush()
    joy = Tenant(name="Joy公司", customer_id=joy_customer.id)
    session.add(joy)
    session.flush()
    for name, prefix, template, biz, radius, compliance, redundancy in JOY_SITES:
        add_site(
            session,
            joy.id,
            name,
            template,
            biz,
            radius,
            compliance,
            redundancy,
            *site_layout("", template, prefix),
        )
