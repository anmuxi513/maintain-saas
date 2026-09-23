# -*- coding: utf-8 -*-
"""病害成因分析 · 类别字典（范围 scope / 形态 morph / 是否补丁类）

为什么单独一张表：
  平台既有的 `bvr_risk_type_map.category` 存在错标（实测：龟裂被标成"交安设施"/"路面污染"、
  沉陷被标成"交安设施"），**不能**用它筛选"路面病害"；而《病害成因分析模型提示词》§3.2 的
  形态指纹库只覆盖路面病害形态。所以这里用一张显式、可审计的映射表作为唯一口径。

三个维度：
  scope   路面病害 | 交安设施 | 路面污染 | 城市事件 | 未命名
          —— 只有「路面病害」参与成因分析（其余在聚合前过滤，并计入过滤统计）
  morph   提示词 §3.2 的 12 形态之一（横向裂缝/纵向裂缝/块状裂缝/网状裂缝/龟裂/车辙/
          坑槽/唧浆/松散掉粒/沉陷/拥包/泛油）；无对应则为空（如"裂缝"未细分、"错台"）
  is_patch 是否"补丁/修补痕迹"类 —— 用于 §3.5 的「修补失效」识别（病害落在补丁上）

实测分布（tenant=hneg, 2026-09-15 核对）：
  交安设施类 ~27,248 点（百米牌 24,554 最多）→ 不在模型范围
  路面病害有效基数 ~5 万点，以「裂缝类 2.76 万 + 补丁类 2.5 万」为主；坑槽仅 515、沉陷 15
"""

SCOPE_ROAD = "路面病害"
SCOPE_TRAFFIC = "交安设施"
SCOPE_POLLUTION = "路面污染"
SCOPE_CITY = "城市事件"
SCOPE_UNKNOWN = "未命名"

MORPHS = ("横向裂缝", "纵向裂缝", "自上而下裂缝", "块状裂缝", "网状裂缝", "龟裂", "车辙",
          "坑槽", "唧浆", "松散掉粒", "沉陷", "拥包", "泛油",
          # v3 §3.3 形态指纹库新增 5 类（干旱盐渍区/城市道路的关键形态，v1 缺失会直接漏判）
          "突发塌陷", "盐蚀酥松", "井周沉陷", "功能性缺陷")

# 名称关键词 → (scope, morph, is_patch, 备注)
# 匹配规则：按关键词长度降序，命中即止（长词优先，避免"裂缝"抢走"横向裂缝"）
RULES = [
    # ---- 补丁 / 修补痕迹（先于对应裂缝规则，保证"横向裂缝补丁"不被"横向裂缝"截走）----
    ("横向裂缝补丁", SCOPE_ROAD, "横向裂缝", True, "修补痕迹：横缝处补丁"),
    ("纵向裂缝补丁", SCOPE_ROAD, "纵向裂缝", True, "修补痕迹：纵缝处补丁"),
    ("块状补丁", SCOPE_ROAD, "块状裂缝", True, "修补痕迹：块状补丁"),
    ("补丁", SCOPE_ROAD, "", True, "修补痕迹（未细分形态）"),
    ("修补", SCOPE_ROAD, "", True, "修补痕迹（未细分形态）"),

    # ---- 路面病害（12 形态）----
    ("横向裂缝", SCOPE_ROAD, "横向裂缝", False, ""),
    ("纵向裂缝", SCOPE_ROAD, "纵向裂缝", False, ""),
    ("块状裂缝", SCOPE_ROAD, "块状裂缝", False, ""),
    ("网状裂缝", SCOPE_ROAD, "网状裂缝", False, ""),
    ("网裂", SCOPE_ROAD, "网状裂缝", False, "网裂＝网状裂缝"),
    ("龟裂", SCOPE_ROAD, "龟裂", False, ""),
    ("车辙", SCOPE_ROAD, "车辙", False, ""),
    ("坑槽", SCOPE_ROAD, "坑槽", False, ""),
    ("翻浆", SCOPE_ROAD, "唧浆", False, "平台字典用「翻浆」，提示词口径为「唧浆」"),
    ("唧浆", SCOPE_ROAD, "唧浆", False, ""),
    ("松散", SCOPE_ROAD, "松散掉粒", False, ""),
    ("掉粒", SCOPE_ROAD, "松散掉粒", False, ""),
    ("剥落", SCOPE_ROAD, "松散掉粒", False, "剥落_沥青 → 松散掉粒"),
    ("沉陷", SCOPE_ROAD, "沉陷", False, ""),
    ("拥包", SCOPE_ROAD, "拥包", False, ""),
    ("泛油", SCOPE_ROAD, "泛油", False, "字典暂无该类型，映射先备着"),
    ("错台", SCOPE_ROAD, "", False, "水泥路面接缝错台，v3 形态外"),
    ("裂缝", SCOPE_ROAD, "", False, "未细分裂缝：计入总量，不参与形态指纹"),

    # ---- v3 §3.3 新增形态（长词优先，须放在"沉陷/裂缝"之前）----
    ("自上而下裂缝", SCOPE_ROAD, "自上而下裂缝", False, "干旱高温区特有：高温+重载+老化"),
    ("突发塌陷", SCOPE_ROAD, "突发塌陷", False, "盐沼土溶解/岩溶土洞/采空塌陷——地质主导"),
    ("塌陷", SCOPE_ROAD, "突发塌陷", False, "塌陷（未细分）"),
    ("井周沉陷", SCOPE_ROAD, "井周沉陷", False, "管线回填与刚度突变（城市道路高发）"),
    ("井盖", SCOPE_ROAD, "井周沉陷", False, "井盖周边病害 → 井周沉陷"),
    ("盐蚀酥松", SCOPE_ROAD, "盐蚀酥松", False, "盐结晶撑胀 + 毛细水上升（盐渍区特有）"),
    ("酥松", SCOPE_ROAD, "盐蚀酥松", False, "表层粉化散落 → 盐蚀酥松"),
    ("泛白", SCOPE_ROAD, "盐蚀酥松", False, "返碱泛白 → 盐蚀酥松"),
    ("功能性缺陷", SCOPE_ROAD, "功能性缺陷", False, "无结构损坏但影响使用"),
    ("抗滑不足", SCOPE_ROAD, "功能性缺陷", False, "磨蚀/沙尘覆盖导致抗滑下降"),
    ("平整度", SCOPE_ROAD, "功能性缺陷", False, "平整度劣化"),
    ("标线磨损", SCOPE_TRAFFIC, "", False, "标线类属交安设施，不入成因分析"),

    # ---- 范围外：交安设施 ----
    ("百米牌", SCOPE_TRAFFIC, "", False, ""),
    ("标线", SCOPE_TRAFFIC, "", False, ""),
    ("护栏", SCOPE_TRAFFIC, "", False, ""),
    ("隔离栅", SCOPE_TRAFFIC, "", False, ""),
    ("设施倒地", SCOPE_TRAFFIC, "", False, ""),
    ("标志", SCOPE_TRAFFIC, "", False, ""),
    ("轮廓标", SCOPE_TRAFFIC, "", False, ""),
    ("防眩", SCOPE_TRAFFIC, "", False, ""),
    ("里程碑", SCOPE_TRAFFIC, "", False, ""),

    # ---- 范围外：路面污染 / 城市事件 ----
    ("抛洒", SCOPE_POLLUTION, "", False, ""),
    ("污染", SCOPE_POLLUTION, "", False, ""),
    ("积水", SCOPE_POLLUTION, "", False, ""),
    ("遮挡", SCOPE_CITY, "", False, ""),
    ("事件", SCOPE_CITY, "", False, ""),
]

# 长词优先（"横向裂缝补丁" 必须先于 "横向裂缝" 命中）
_RULES_SORTED = sorted(RULES, key=lambda r: -len(r[0]))

# 明确标记为范围外的前缀（雪花 ID 之类落到 SCOPE_UNKNOWN）
_UNNAMED_RE = ("^\\d{6,}$",)


def classify(name) -> dict:
    """病害名称 → {scope, morph, is_patch, rule}。未命中任何规则 → scope=未命名。"""
    n = str(name or "").strip()
    if n:
        for kw, scope, morph, is_patch, note in _RULES_SORTED:
            if kw in n:
                return {"name": n, "scope": scope, "morph": morph,
                        "is_patch": bool(is_patch), "rule": kw, "note": note}
    import re
    for pat in _UNNAMED_RE:
        if re.match(pat, n):
            return {"name": n, "scope": SCOPE_UNKNOWN, "morph": "", "is_patch": False,
                    "rule": "", "note": "字典未解析的类型 ID"}
    return {"name": n, "scope": SCOPE_UNKNOWN, "morph": "", "is_patch": False,
            "rule": "", "note": "未匹配任何规则"}


def in_scope(name) -> bool:
    """是否属于成因分析范围（只有路面病害）"""
    return classify(name)["scope"] == SCOPE_ROAD


def morph_of(name) -> str:
    return classify(name)["morph"]


def is_patch(name) -> bool:
    return classify(name)["is_patch"]


def scope_of(name) -> str:
    return classify(name)["scope"]


def coverage_report(names_with_counts) -> dict:
    """对 [(名称, 点位数)] 汇总范围/形态覆盖，用于 WP1 验收报告。"""
    by_scope, by_morph, by_rule, unnamed = {}, {}, {}, []
    total = in_scope_pts = 0
    for name, cnt in names_with_counts:
        c = classify(name)
        cnt = int(cnt or 0)
        total += cnt
        by_scope[c["scope"]] = by_scope.get(c["scope"], 0) + cnt
        if c["morph"]:
            by_morph[c["morph"]] = by_morph.get(c["morph"], 0) + cnt
        by_rule[c["rule"] or "(未命中)"] = by_rule.get(c["rule"] or "(未命中)", 0) + cnt
        if c["scope"] == SCOPE_ROAD:
            in_scope_pts += cnt
        if c["scope"] == SCOPE_UNKNOWN:
            unnamed.append((name, cnt))
    return {
        "total_points": total,
        "in_scope_points": in_scope_pts,
        "in_scope_ratio": round(in_scope_pts / total, 4) if total else 0.0,
        "by_scope": dict(sorted(by_scope.items(), key=lambda x: -x[1])),
        "by_morph": dict(sorted(by_morph.items(), key=lambda x: -x[1])),
        "unnamed_top": sorted(unnamed, key=lambda x: -x[1])[:20],
        "morph_count": len([m for m in by_morph if m]),
        "morph_missing": [m for m in MORPHS if m not in by_morph],
    }
