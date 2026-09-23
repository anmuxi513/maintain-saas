# -*- coding: utf-8 -*-
"""病害 → 工艺档位 → 细目：**唯一权威**映射模块（问答路径与大屏路径共用一套口径）。

为什么需要这个模块（设计取舍）
------------------------------
改造前这条口径分叉在**两处**，长期必然背道而驰：

1. `price.py` 自带一份「提问文本关键词 → 细目」表（`DISEASE_MAP`），供**问答路径**取价：
   关键词命中即取第一个符合条件（路面类型/等级）的细目。
2. `plan_catalog.py` 自带一份「病害码 × 严重程度 → 细目组合 + 工程量模型」
   （`CATALOG` / `DISEASE_GROUP` / `QTY_PER_POINT`），供**大屏百米桩切片**取价。

同一句"重度坑槽"在两条路径上给出不同的工艺档位，就是"两处各算一套"的直接后果。
本模块把两张表收进**唯一一份**，两条路径都只引用它，从此只有一处可以改口径：

· 病害码 ↔ 中文名      → 直接复用 `disease_map.py`（**不另起第二份别名表**）
· 病害码 → 工艺族       → `DISEASE_GROUP`：面层修补 `area` / 基层病害 `base` / 线状裂缝 `crack_line`
· (病害码 × 等级) → 档位 → `tier_for()`，档位 = {plan_class, items:[{item_no, qty_ratio}], qty_model}
· 工程量模型            → `QTY_PER_POINT` / `QTY_UNIT` / `MIN_QTY`，即档位里的 `qty_model`
· 文本 → 病害码/等级/数量 → `normalize_text()`（问答路径的唯一归一化入口）
· 关键词 → 细目候选      → `KEYWORD_ITEM_MAP`：细目清单里**非病害类设施条目**的挂价口径
  （护栏/标线/绿化/除雪/台班…）。这些是设施细目，没有"严重程度"概念，
  因此保留原样的关键词表——但它同样**只此一份**，由本模块持有。

依赖方向（重要）：本模块**只依赖 `disease_map`**，不 import `price` / `plan_catalog` /
`pavement_quality`，避免循环依赖，也避免把 DB 依赖带进取价链路；
`price.py` 与 `plan_catalog.py` 反过来引用本模块。

红线：租户隔离不在这里——本模块是**公共口径**（公共清单的映射表），
"用哪个租户的清单取价"由 `price_store` 按 `tenant_code` 决定，两者不得混淆。
"""
from __future__ import annotations

import re

from app.services import disease_map

# ============================================================
# 1) 病害码 ↔ 中文名（复用 disease_map，唯一来源）
# ============================================================
DISEASE_ALIASES = disease_map.DISEASE_ALIASES      # 别名 → (code, 标准名)
#: 病害码 → 标准中文名（由 disease_map 反推，不另起一份）
CODE_NAMES = disease_map.CODE_NAMES

#: 未归类病害码：与 `pavement_quality.UNCLASSIFIED_CODE` 同值。
#: 此处写**字面量**而非 import pavement_quality——后者会连带引入 app.db / cause_*，
#: 把 DB 依赖拖进取价链路；单测 `tests/test_disease_treatment.py` 断言两者相等。
UNCLASSIFIED_CODE = "unclassified"

#: 等级文字 → 等级号（缺省 = 中，与改造前 price.DISEASE_MAP 的"无等级默认单层"口径一致）
LEVEL_NUM = {"轻": 1, "中": 2, "重": 3, "": 2}
DEFAULT_LEVEL_NUM = 2

#: 问答路径默认取的档位（经济型 = 参考造价的最保守口径）。
#: 大屏路径两档都要（economic/performance）；问答只出一个金额，故固定取经济型。
ASK_PLAN_CLASS = "economic"


def name_of(code: str) -> str:
    """病害码 → 标准中文名（未知码返回空串，不臆造）"""
    return CODE_NAMES.get(str(code or ""), "")


def code_of_text(text: str) -> tuple:
    """文本 → (病害码, 标准名)。委托 `disease_map.normalize_disease`（别名最长优先）。"""
    return disease_map.normalize_disease(text)


# ============================================================
# 2) 病害码 → 工艺族（决定用哪一组方案档位）
# ============================================================
DISEASE_GROUP = {
    "crack": "crack_line", "top_down_crack": "crack_line",
    "settlement": "base", "sudden_collapse": "base", "manhole_settlement": "base",
    "void": "base", "pumping": "base",
}
DEFAULT_GROUP = "area"

#: 工艺族 → 中文名（报告/文档展示用）
GROUP_CN = {"area": "面层修补族（面积 m²）", "base": "基层病害族（面积 m²）",
            "crack_line": "线状裂缝族（延米 m）"}


def group_of(code: str) -> str:
    """病害码 → 工艺族（未知码落到面层修补族 = 兜底档）"""
    return DISEASE_GROUP.get(str(code or ""), DEFAULT_GROUP)


# ============================================================
# 3) 档位表：方案目录（(工艺族 × 方案档 × 等级区间) → 细目组合）
#    结构对齐将来的 `plan_catalog` 落库表，原样迁 PG 即可，不改调用方代码。
# ============================================================
CATALOG = [
    # ---------------- 面层修补族（面积 m²）----------------
    {"plan_code": "area-econ-l12", "plan_class": "economic", "group": "area",
     "plan_name": "经济型·单层修补", "unit": "m2", "level_min": 1, "level_max": 2,
     "items": [{"item_no": "B202-3-1", "qty_ratio": 1.0}],
     "desc": "常规单层热拌沥青修补，控制初期成本"},
    {"plan_code": "area-econ-l3", "plan_class": "economic", "group": "area",
     "plan_name": "经济型·双层修补（重级）", "unit": "m2", "level_min": 3, "level_max": 3,
     "items": [{"item_no": "B202-3-2", "qty_ratio": 1.0}],
     "desc": "重级破损需双层结构修复，仍以常规工艺控制造价"},
    {"plan_code": "area-perf-l12", "plan_class": "performance", "group": "area",
     "plan_name": "性能型·双层修复", "unit": "m2", "level_min": 1, "level_max": 2,
     "items": [{"item_no": "B202-3-2", "qty_ratio": 1.0}],
     "desc": "双层结构修复，耐久性显著提升"},
    {"plan_code": "area-perf-l3", "plan_class": "performance", "group": "area",
     "plan_name": "性能型·三层及多层修复（重级）", "unit": "m2", "level_min": 3, "level_max": 3,
     "items": [{"item_no": "B202-3-3", "qty_ratio": 1.0}],
     "desc": "重级破损三层结构修复，寿命最长、造价最高"},

    # ---------------- 基层病害族（面积 m²）----------------
    {"plan_code": "base-econ", "plan_class": "economic", "group": "base",
     "plan_name": "经济型·基层压浆补强", "unit": "m2", "level_min": 1, "level_max": 3,
     "items": [{"item_no": "B202-7", "qty_ratio": 1.0}],
     "desc": "压浆补强基层，恢复承载能力，不重做面层"},
    {"plan_code": "base-perf", "plan_class": "performance", "group": "base",
     "plan_name": "性能型·基层压浆补强 + 面层恢复", "unit": "m2", "level_min": 1, "level_max": 3,
     "items": [{"item_no": "B202-7", "qty_ratio": 1.0},
               {"item_no": "B202-3-1", "qty_ratio": 1.0}],
     "desc": "先处治基层再恢复面层，整体耐久性最好"},

    # ---------------- 线状裂缝族（延米 m）----------------
    {"plan_code": "crack-econ", "plan_class": "economic", "group": "crack_line",
     "plan_name": "经济型·开槽灌缝", "unit": "m", "level_min": 1, "level_max": 3,
     "items": [{"item_no": "B202-2-2", "qty_ratio": 1.0}],
     "desc": "开槽灌缝封闭裂缝，防止雨水下渗"},
    {"plan_code": "crack-perf", "plan_class": "performance", "group": "crack_line",
     "plan_name": "性能型·开槽灌缝 + 改性沥青封缝", "unit": "m", "level_min": 1, "level_max": 3,
     "items": [{"item_no": "B202-2-2", "qty_ratio": 1.0},
               {"item_no": "B202-2-1", "qty_ratio": 1.0}],
     "desc": "灌缝后改性沥青封缝，抗老化与防水性能更优"},

    # ---------------- 兜底（未知病害码）----------------
    {"plan_code": "unknown-econ", "plan_class": "economic", "group": "area",
     "plan_name": "经济型·常规修补（未分类病害）", "unit": "m2", "level_min": 1, "level_max": 3,
     "items": [{"item_no": "B202-3-1", "qty_ratio": 1.0}],
     "desc": "病害未归类，按常规面层修补估算"},
    {"plan_code": "unknown-perf", "plan_class": "performance", "group": "area",
     "plan_name": "性能型·耐久修复（未分类病害）", "unit": "m2", "level_min": 1, "level_max": 3,
     "items": [{"item_no": "B202-3-2", "qty_ratio": 1.0}],
     "desc": "病害未归类，按双层耐久修复估算"},
]

# ============================================================
# 4) 工程量模型（点位数 → 工程量；经验当量，无实测面积字段可依据）
# ============================================================
#: 病害码 → 单点折算工程量（单位见 QTY_UNIT）
QTY_PER_POINT = {
    "crack": 2.0, "top_down_crack": 2.4,                       # 延米
    "pothole": 1.2, "settlement": 2.0, "sudden_collapse": 3.0, "manhole_settlement": 1.6,
    "void": 2.0, "pumping": 1.5, "rut": 3.0, "raveling": 1.5, "salt_erosion": 1.8,
    "blowup": 1.5, "faulting": 1.0, "edge_break": 1.0, "crack_alligator": 2.0,
    "block_crack": 1.5, "patch": 0.8, "bleeding": 1.0, "functional_defect": 0.6,
    "marking": 0.3, UNCLASSIFIED_CODE: 1.0,
}

#: 工艺族 → 工程量单位（米制）；m2 与 m 由细目清单单位口径决定
QTY_UNIT = {"crack_line": "m"}          # 其余族默认 m2
UNIT_CN = {"m2": "平方米", "m": "延米", "m3": "立方米"}

#: 每片最小工程量（保证"有病害的片，金额一定 > 0"，避免出现 0 元方案；
#: 问答路径在**用户未口述工程量**时也用它兜底，见 price.PriceService.estimate）
MIN_QTY = {"m2": 2.0, "m": 5.0, "m3": 0.5}

#: 控制病害判别权重（越大越"控制"本片的方案选择）——大屏切片选"控制病害"用
CONTROL_PRIORITY = {
    "sudden_collapse": 1.4, "settlement": 1.2, "manhole_settlement": 1.2, "void": 1.1,
    "pumping": 1.1, "pothole": 1.0, "rut": 1.0, "salt_erosion": 1.0, "crack_alligator": 1.0,
    "raveling": 0.9, "block_crack": 0.8, "top_down_crack": 0.7, "faulting": 0.7,
    "edge_break": 0.7, "crack": 0.6, "blowup": 0.6, "bleeding": 0.5, "patch": 0.5,
    "functional_defect": 0.4, "marking": 0.3, UNCLASSIFIED_CODE: 0.5,
}


def qty_model_of(code: str) -> dict:
    """病害码 → 工程量模型 {qty_per_point, unit, min_qty}（即档位里的 qty_model）"""
    unit = QTY_UNIT.get(group_of(code), "m2")
    return {"qty_per_point": float(QTY_PER_POINT.get(str(code or ""), 1.0)),
            "unit": unit, "min_qty": float(MIN_QTY.get(unit, 1.0))}


def tier_for(code: str, level, plan_class: str = ASK_PLAN_CLASS) -> dict | None:
    """(病害码 × 等级 × 方案档) → 档位。

    等级取 `LEVEL_NUM`（轻/中/重 → 1/2/3；缺省 = 2）。未知病害码落到 `unknown-*` 兜底档。
    返回 {plan_code, plan_name, plan_class, unit, level_min, level_max, items, qty_model, desc}
    —— **items 是副本**，调用方可以安全地补充单价/名称，不会污染目录本身。
    """
    lv = level if level in (1, 2, 3) else LEVEL_NUM.get(str(level or ""), DEFAULT_LEVEL_NUM)
    group = group_of(code)
    cands = [c for c in CATALOG
             if c["group"] == group and c["plan_class"] == plan_class
             and c["level_min"] <= lv <= c["level_max"]]
    if not cands:
        # 工艺族没有该等级档位（当前目录不会发生）→ 退到未分类兜底档，与改造前一致
        cands = [c for c in CATALOG if c["plan_class"] == plan_class
                 and c["level_min"] <= lv <= c["level_max"]
                 and c["plan_code"].startswith("unknown")]
    if not cands:
        return None
    plan = {k: v for k, v in cands[0].items() if k != "items"}
    plan["items"] = [dict(it) for it in cands[0]["items"]]
    plan["level"] = lv
    plan["qty_model"] = qty_model_of(code)
    return plan


def tier_items(code: str, level, plan_class: str = ASK_PLAN_CLASS) -> list:
    """档位细目组合 [{"item_no","qty_ratio"}]（取不到档位 → 空表）"""
    t = tier_for(code, level, plan_class)
    return list(t["items"]) if t else []


def all_tiers(plan_class: str | None = None) -> list:
    """完整档位表（病害码 × 等级 × 方案档）——文档与单测用它做完备性校验。

    返回 [{code, code_cn, group, level, plan_class, plan_code, plan_name, items, qty_model}]
    """
    classes = [plan_class] if plan_class else ["economic", "performance"]
    out = []
    for code in QTY_PER_POINT:
        for lv in (1, 2, 3):
            for cls in classes:
                t = tier_for(code, lv, cls)
                if not t:
                    continue
                out.append({"code": code, "code_cn": name_of(code), "group": t["group"],
                            "level": lv, "plan_class": cls,
                            "plan_code": t["plan_code"], "plan_name": t["plan_name"],
                            "unit": t["unit"], "items": t["items"], "qty_model": t["qty_model"]})
    return out


# ============================================================
# 5) 关键词 → 细目候选（细目清单里"非病害类设施"的挂价口径，唯一一份）
#    结构：{ 关键词: [(细目编号, 条件dict), ...] }
#      条件: road_type=沥青/水泥（路面类型限定）；level=轻/中/重（等级限定）
#    顺序即优先级：排前面的优先匹配
# ============================================================
KEYWORD_ITEM_MAP = {
    # 补丁类（2026-09 业务确认：挂价）。⚠️ 必须排在"裂缝"之前——detect_keyword 按插入顺序取
    # 第一个命中的键，否则"横向裂缝补丁"会被"裂缝"抢先匹配成改性沥青(8.9 元/m)
    "横向裂缝补丁": [("B202-2-2", {})],   # 开槽灌缝 10.75 元/m
    "纵向裂缝补丁": [("B202-2-2", {})],
    "块状补丁": [("B202-3-1", {})],        # 按面积：单层 123.5 元/m²
    "条状修补": [("B202-3-1", {})],
    "补丁": [("B202-3-1", {})],
    "修补": [("B202-3-1", {})],
    "龟裂": [("B202-2-1", {"road_type": "沥青"}), ("B201-4-1", {"road_type": "水泥"}), ("B202-2-2", {})],
    "坑槽": [
        ("B202-3-1", {"level": "轻"}), ("B202-3-2", {"level": "中"}),
        ("B202-3-3", {"level": "重"}), ("B202-3-1", {}),   # 无等级默认单层
    ],
    "坑洞": [
        ("B202-3-1", {"level": "轻"}), ("B202-3-2", {"level": "中"}),
        ("B202-3-3", {"level": "重"}), ("B202-3-1", {}),
    ],
    "裂缝": [("B202-2-1", {"road_type": "沥青"}), ("B201-4-1", {"road_type": "水泥"}), ("B202-2-2", {})],
    "灌缝": [("B202-2-2", {}), ("B202-2-1", {"road_type": "沥青"}), ("B201-4-1", {"road_type": "水泥"})],
    "封补": [("B201-3-1", {"road_type": "水泥"}), ("B303-1", {})],
    "沉陷": [("B201-7", {"road_type": "沥青"}), ("B104-1", {}), ("B202-7", {})],
    "车辙": [("B202-7", {}), ("B202-3-1", {})],   # 铣刨重铺无独立单价，兜底基层压浆/坑槽修补
    "松散": [("B202-2-1", {"road_type": "沥青"}), ("B201-3-1", {"road_type": "水泥"})],
    "麻面": [("B202-2-1", {"road_type": "沥青"}), ("B201-3-1", {"road_type": "水泥"})],
    "路肩": [("B201-10-1", {}), ("B203-2", {})],
    "标线": [("B504-1-1", {}), ("B504-1-2", {})],
    "护栏": [("B501-1-1-1", {}), ("B501-1-4-1", {})],
    "伸缩缝": [("B302-1-1", {}), ("B302-2-2", {}), ("B302-3", {})],
    "桥面": [("B301-1", {}), ("B301-3", {})],
    "排水": [("B103-8", {}), ("B204-1", {})],
    "边沟": [("B103-8", {}), ("B103-6-2", {})],
    "盲沟": [("B201-8", {}), ("B202-8", {})],
    "换填": [("B201-6", {}), ("B202-6", {})],
    "换板": [("B201-5-1", {}), ("B201-5-2", {}), ("B201-5-5", {})],
    "路面板": [("B201-5-1", {"road_type": "水泥"}), ("B201-5-2", {}), ("B201-5-5", {})],
    "面板": [("B201-5-1", {"road_type": "水泥"}), ("B201-5-2", {}), ("B201-5-5", {})],
    "混凝土板": [("B201-5-1", {}), ("B201-5-2", {}), ("B201-5-5", {})],
    "混凝土路面": [("B201-5-1", {"road_type": "水泥"}), ("B201-5-2", {})],
    "压浆": [("B201-7", {}), ("B202-7", {}), ("B104-1", {})],
    "桥涵": [("B303-1", {}), ("B306-2-1", {})],
    "绿化": [("B601-4-1", {}), ("B603-1", {})],
    "除雪": [("B902-1-3", {}), ("B902-1-2", {})],
    "防撞": [("B505-6", {}), ("B501-6-1-1", {}), ("B508-2", {})],
    # 注：改造前该键在表中出现两次（值不同），Python 字典等效于"后写的胜出"——
    # 此处保留**等效后的最终值**，与改造前行为一致（快照逐项 diff = 0 守卫）
    "防撞墩": [("B505-6", {}), ("B508-2", {})],
    "标志": [("B503-1-1-1", {}), ("B503-2", {})],
    "标牌": [("B503-1-1-1", {}), ("B503-2", {})],
    "伸缩": [("B302-1-1", {}), ("B302-2-2", {})],
    "盖板": [("B901-3-1", {}), ("B901-3-2", {}), ("B901-4-1", {}), ("B901-4-2", {})],
    "路缘石": [("B901-1-6", {})],
    "急流槽": [("B103-6-2", {})],
    "蓄水池": [("B103-7", {})],
    "砌体": [("B102-2", {}), ("B102-3", {}), ("B102-4", {})],
    "浆砌": [("B102-2", {}), ("B102-3", {})],
    "骨架": [("B102-5", {})],
    "现浇混凝土": [("B102-7", {}), ("B103-5", {})],
    "护坡": [("B102-2", {}), ("B102-4", {})],
    "锥坡": [("B102-2", {}), ("B102-4", {})],
    "涵洞": [("B306-6-1", {}), ("B306-6-2", {})],
    "通道": [("B306-6-2", {}), ("B306-6-1", {})],
    "桥名牌": [("B306-3", {})],
    "泄水管": [("B306-2-1", {})],
    "止水带": [("B302-6-2", {})],
    "橡胶条": [("B302-3", {})],
    "环氧": [("B303-4-1", {}), ("B303-4-2", {})],
    "混凝土修补": [("B303-5", {}), ("B201-5-1", {})],
    "沉降缝": [("B303-3", {})],
    "防眩": [("B502-1-1", {}), ("B502-1-2", {}), ("B502-2", {})],
    "防眩板": [("B502-1-1", {}), ("B502-1-2", {})],
    "防眩网": [("B502-2", {})],
    "示警桩": [("B503-5-2", {})],
    "防撞桶": [("B503-6", {})],
    "轮廓标": [("B504-3-2", {}), ("B504-3-3", {})],
    "道钉": [("B504-2-2-1", {})],
    "突起路标": [("B504-2-2-1", {})],
    "隔离栅": [("B505-1", {}), ("B505-2", {}), ("B505-4", {})],
    "刺铁丝": [("B505-2", {})],
    "防落物网": [("B505-5", {})],
    "声屏障": [("B508-4-1", {}), ("B508-4-8", {})],
    "减速带": [("B508-5", {})],
    "水码": [("B508-3-1", {})],
    "交通锥": [("B508-1", {})],
    "反光膜": [("B503-1-2-1", {}), ("B503-1-2-2", {})],
    "标志杆": [("B503-1-3", {})],
    "里程牌": [("B503-2", {})],
    "百米牌": [("B503-4", {})],
    "活动护栏": [("B501-5-2", {}), ("B501-5-3", {})],
    "端头": [("B501-1-6-1", {}), ("B501-1-6-3", {})],
    "防阻块": [("B501-1-4-1", {}), ("B501-1-4-2", {})],
    "立柱": [("B501-1-3-1", {}), ("B501-1-3-4", {})],
    "草皮": [("B601-4-1", {}), ("B601-4-2", {})],
    "乔木": [("B601-1-9", {})],
    "补植": [("B601-1-9", {}), ("B601-4-1", {})],
    "修剪": [("B603-1", {})],
    "砍伐": [("B602-1", {}), ("B902-3-4", {})],
    "融雪剂": [("B902-1-2", {})],
    "清障": [("B903-1", {}), ("B903-2", {}), ("B903-3", {})],
    "事故": [("B903-1", {}), ("B903-2", {}), ("B903-3", {})],
    "交通管制": [("B904-1", {}), ("B904-2", {}), ("B904-3", {})],
    "彩条布": [("B902-3-3", {})],
    "灭火": [("B902-4-1", {}), ("B902-4-2", {})],
    "装载机": [("B905-3-1", {})],
    "挖掘机": [("B905-3-5", {})],
    "吊车": [("B905-3-9", {})],
    "台班": [("B905-3-1", {}), ("B905-3-5", {}), ("B905-3-6", {})],
}

# 关键词兜底（映射表无命中时，按细目名称模糊匹配）
FALLBACK_KEYWORDS = [
    "坑槽", "裂缝", "灌缝", "标线", "护栏", "伸缩缝", "桥面", "压浆", "边沟",
    "盲沟", "路肩", "盖板", "砌体", "混凝土", "排水", "防眩", "标志", "隔离栅",
    "防撞", "绿化", "修剪", "清障", "除雪", "减速带", "声屏障",
]

# 业务确认为"单列病种、暂不挂细目单价"（2026-09）：即使名称里含"裂缝"等关键词，
# 也**不得**走兜底模糊匹配，必须明确返回"未匹配"（只出方案、不出金额）
# 注：补丁类已于 2026-09 业务确认挂价（见 KEYWORD_ITEM_MAP 顶部），故此处只保留块状裂缝
NO_PRICE_DISEASES = {"块状裂缝"}


def keyword_candidates(keyword: str) -> list:
    """关键词 → [(细目编号, 条件dict)]（未命中返回空表）"""
    return list(KEYWORD_ITEM_MAP.get(str(keyword or ""), []))


# ============================================================
# 6) 单位体系与文本解析（问答路径的唯一归一化入口）
# ============================================================
UNIT_ALIAS = {
    "m": ["m", "米", "延米"], "m²": ["m²", "m2", "平方", "平米", "平方米", "㎡"],
    "m³": ["m³", "m3", "立方", "立方米"], "kg": ["kg", "千克", "公斤"],
    "t": ["t", "吨"], "个": ["个"], "块": ["块"], "根": ["根"], "套": ["套"],
    "条": ["条"], "处": ["处"], "宗": ["宗"], "天": ["天"], "株": ["株"],
    "km": ["km", "公里", "公里次"], "台班": ["台班"], "km·次": ["km·次", "公里次", "公里.次"],
}
# 反查：别名 → 标准单位
ALIAS_TO_UNIT = {}
for _std, _aliases in UNIT_ALIAS.items():
    for _a in _aliases:
        ALIAS_TO_UNIT[_a] = _std

#: 提问中提取 数量+单位 的正则
QTY_UNIT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(平米|平方米|m²|m2|㎡|平方|立方|立方米|m³|m3|米|延米|m|公里|km|吨|t|千克|公斤|kg|个|块|根|套|条|处|宗|天|株|台班)"
)
#: 病害等级提取
LEVEL_RE = re.compile(r"(轻|中|重)\s*(?:度|级)?")
#: 路面类型提取
ROADTYPE_RE = re.compile(r"(沥青|水泥|混凝土|砼)")
#: 口语面积写法（"30平""40平?方"）
PLAIN_AREA_RE = re.compile(r"(\d+(?:\.\d+)?)\s*平(?:方)?")
#: "用户在问价"的判定：只有问价时，才允许在口述工程量缺失时用最小工程量兜底，
#: 避免"xxx怎么处理？"这类纯技术问答被强行加上金额（既有行为不得变化）
PRICE_ASK_RE = re.compile(r"费用|多少钱|多少元|造价|金额|价格|报价|预算|成本|单价")


def normalize_unit(u: str) -> str:
    """把细目单位（如 '立方米(m³)' 'm²' 'km·次'）归一化为标准单位"""
    if not u:
        return ""
    s = u.strip()
    if s in ALIAS_TO_UNIT:
        return ALIAS_TO_UNIT[s]
    m = re.search(r"[（(]([^）)]+)[）)]", s)
    if m:
        inner = m.group(1).strip()
        if inner in ALIAS_TO_UNIT:
            return ALIAS_TO_UNIT[inner]
    return s


def detect_keyword(text: str) -> str:
    """提问文本 → 第一个命中的关键词（按 KEYWORD_ITEM_MAP 插入顺序，顺序即优先级）"""
    for kw in KEYWORD_ITEM_MAP:
        if kw in text:
            return kw
    return ""


def detect_level(text: str) -> str:
    """提问文本 → 等级文字（轻/中/重；缺省空串）"""
    m = LEVEL_RE.search(text or "")
    return m.group(1) if m else ""


def detect_level_num(text: str) -> int:
    """提问文本 → 等级号（1/2/3；缺省 = 2）"""
    return LEVEL_NUM.get(detect_level(text), DEFAULT_LEVEL_NUM)


def detect_road_type(text: str) -> str:
    """提问文本 → 路面类型（沥青/水泥；混凝土、砼统一归"水泥"）"""
    m = ROADTYPE_RE.search(text or "")
    if not m:
        return ""
    v = m.group(1)
    return "水泥" if v in ("混凝土", "砼") else v


def extract_qty_unit(text: str):
    """提问文本 → (数量, 单位)；单位保持用户写法（后续由 ALIAS_TO_UNIT 归一）"""
    m = QTY_UNIT_RE.search(text or "")
    if m:
        return float(m.group(1)), m.group(2)
    return None, ""


def wants_price(text: str) -> bool:
    """提问是否在问价（决定"口述工程量缺失时"能否用最小工程量兜底）"""
    return bool(PRICE_ASK_RE.search(text or ""))


def normalize_text(text: str) -> dict:
    """**文本 → 病害码/等级/数量 的唯一归一化入口**（供问答路径使用）。

    返回：
      keyword   关键词表命中的关键词（设施细目口径；未命中为空）
      code/name disease_map 归一出的病害码与标准名（未命中 code 为空）
      level     等级文字（轻/中/重；缺省空串）
      level_num 等级号（1/2/3；缺省 2）
      qty/unit  口述工程量与单位（**严格解析**：必须带单位，与改造前 price 的解析完全一致）
      qty_fallback/unit_fallback 口语面积写法（"30平""40平?方"）——改造前只在
                ask_pipeline 里就地兜底过，现在收进本模块统一提供（值仍由调用方决定用不用）
      road_type 路面类型（沥青/水泥；缺省空串）
      plan_class 问答路径默认取的档位
      has_tier  该病害码是否有档位（决定"走档位表"还是"走关键词表"）
    """
    t = (text or "").strip()
    code, name = code_of_text(t)
    qty, unit = extract_qty_unit(t)
    qty_fb, unit_fb = None, ""
    m = PLAIN_AREA_RE.search(t)
    if m:
        qty_fb, unit_fb = float(m.group(1)), "平米"
    return {
        "text": t,
        "keyword": detect_keyword(t),
        "code": code or "",
        "name": name or "",
        "level": detect_level(t),
        "level_num": detect_level_num(t),
        "qty": qty,
        "unit": unit,
        "qty_fallback": qty_fb,
        "unit_fallback": unit_fb,
        "road_type": detect_road_type(t),
        "plan_class": ASK_PLAN_CLASS,
        "has_tier": bool(code) and str(code) in QTY_PER_POINT,
    }
