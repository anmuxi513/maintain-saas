# -*- coding: utf-8 -*-
"""路面技术状况评定（PCI / RQI / PQI）**推算模型** —— 程序计算，非实测值。

为什么是推算
------------
全库（含 hneg 8.16 万条真实点位）**没有** PCI/PQI/RQI 实测表，也没有实测字段
（2026-09-18 核实：`\\dt` 无 pavement_quality，`patrol_risk_point` 无 pci/rqi 字段）。
按决策 D1：由病害数据按**显式、可单测、无随机数**的公式推算，落 `pavement_quality`
表并标 `data_source='derived'`，页面展示时标注「推算值 + 模型版本」。

将来拿到实测评定数据时，只需按唯一键 `(tenant_code, road_name, stake, assess_date)`
写入 `data_source='measured'` 的行即可 —— 本模块的 upsert 会自动**跳过已有实测行**
（`ON CONFLICT ... DO UPDATE ... WHERE data_source <> 'measured'`），**代码无需改动**。
`latest()` 在取数时也**优先返回实测**（排序键：measured 优先 → assess_date 倒序）。

================================= 公式与假设 =================================

一、PCI（路面损坏状况指数）—— 采用 JTG 5210《公路技术状况评定标准》的破损率口径
--------------------------------------------------------------------------
    ① 每个病害点折算一个「损坏面积」：  A_i = AREA_BASE[disease] × LEVEL_MULT[level]
       AREA_BASE：按病害形态给出「一个点位代表多大损坏面积(m²)」的经验当量
                  （坑槽 1.2、沉陷 2.0、车辙 3.0、网裂 2.0、线裂 0.8、补丁 0.5 …）
       LEVEL_MULT：轻/中/重 = 1.0 / 1.8 / 3.0（重病害面积当量显著更大）
    ② 破损率（%）：
       DR = 100 × Σ( w_i × A_i ) / A ,   A = 评价单元长度(m) × 路面宽度(m)
       w_i = DR_WEIGHT[disease]（JTG 5210 权重口径：坑槽/沉陷/脱空 1.0、龟裂 0.8、
             线裂 0.6、松散 0.6、补丁 0.3 …）
    ③ PCI = clamp( 100 − K_pci × DR ^ BETA , 0 , 100 )
       K_pci = 15.0、BETA = 0.412（JTG 5210 标准式 PCI = 100 − 15·DR^0.412）
       → DR=0% 时 PCI=100（0 病害 = 上限 100）；DR=1% → 85.0；DR=10% → 61.4；DR=24% → 45.5

    ★ 评价单元与路段合成（JTG 5210 口径）：
      · **百米段级**：一个桩号 → 该桩号的病害集合 + `STAKE_SECTION_M`（默认 100 m）长度；
      · **路段级**：路段指标 = 该路段**各百米段指标的算术平均**
        （标准口径「路段评定值为各评定单元的平均值」），因此路段级与百米级数值同量级、
        不会出现「同一条路两个口径差一倍」的矛盾；
      · 路段完全没有可解析桩号时，退化为「整段破损率」口径（`scope='road_whole'`）。
      接实测数据时，按 `(tenant_code, road_name, stake, assess_date)` 写入 measured 行即可，
      路段级与百米级可分别覆盖。

二、RQI（路面行驶质量指数）—— 无平整度实测，用「病害密度 + 路龄」的**显式代理公式**
------------------------------------------------------------------------------
    ① 病害密度      density_per_km = N / max(L_km, 0.1)
                    d = min(1, density_per_km / RQI_DENSITY_FULL)        # RQI_DENSITY_FULL=800
    ② 路龄因子      a = min(1, max(0, (age − RQI_AGE_FREE) / RQI_AGE_SPAN))
                    RQI_AGE_FREE=2.0 年（免罚期）、RQI_AGE_SPAN=13.0 年（2→15 年线性到满罚）
    ③ RQI = clamp( 100 × ( 1 − RQI_W_DENSITY·d − RQI_W_AGE·a ) , 0 , 100 )
       RQI_W_DENSITY=0.45、RQI_W_AGE=0.35 → RQI 下限 20（两个因子同时打满时）
    ★ 假设：本项目**无** IRI/平整度仪数据，RQI 只表达「路面使用品质随病害发展而下降」
      的相对趋势，不是 IRI 的反演值；页面必须标注「推算值」。

三、PQI（路面使用性能指数）—— 加权合成
--------------------------------------
    PQI = W_PCI × PCI + W_RQI × RQI      W_PCI=0.6、W_RQI=0.4
    权重是**模块常量 + DEFAULT_PARAMS 键**，可被 `params` 覆盖，也可用环境变量
    `PAVEMENT_W_PCI` / `PAVEMENT_W_RQI` 全局覆盖（不写死、可配置）。

四、路龄假设（mock）
--------------------
    本项目无「通车/大修年份」字段 → 用模块常量 `ROAD_AGE_YEARS`（道路名 → 年数）
    给出卡塔尔演示口径，未列出的道路用 `ROAD_AGE_YEARS_DEFAULT`（6.0 年）。
    接真实数据后按道路覆盖即可（`compute_for_tenant(..., road_age_years={...})`）。

五、确定性
----------
    全程**无随机数**：同一份输入（点位集合 + 长度 + 参数）永远得到同一结果，
    因此可单测、可复算、可对账。

表结构
------
    pavement_quality(
        id, tenant_code, road_name, stake, assess_date,
        pci, rqi, pqi, data_source, model_version, crt_time
    )  UNIQUE (tenant_code, road_name, stake, assess_date)
    —— `stake=''` 表示路段级；非空表示该桩号（百米段）级。
"""
from __future__ import annotations

import os
import re
from datetime import date

from app import db
from app.services import cause_dict
from app.services import cause_features
from app.services import disease_map

# ============================== 版本与来源 ==============================

MODEL_VERSION = "pq-v1.0"
DATA_SOURCE_DERIVED = "derived"
DATA_SOURCE_MEASURED = "measured"

# ============================== 病害标准码 ==============================
#
# 口径优先级（`resolve_disease_code` 的实现即按此顺序）：
#   ① 精确名表 EXTRA_DISEASES（cause_dict v3 形态里 disease_map 未覆盖的，
#      如「突发塌陷」「井周沉陷」「盐蚀酥松」「自上而下裂缝」）
#   ② disease_map 别名反推（任务指定的主路径：children_risk_type → (code, 标准名)）
#   ③ cause_dict 形态 slug 兜底（保证 100% 有码，不留空）
#   ④ 仍无 → (None, 原始名称)，脚本会统计并保留原样
EXTRA_DISEASES = {
    "突发塌陷": ("sudden_collapse", "突发塌陷"),
    "井周沉陷": ("manhole_settlement", "井周沉陷"),
    "盐蚀酥松": ("salt_erosion", "盐蚀酥松"),
    "自上而下裂缝": ("top_down_crack", "自上而下裂缝"),
    "功能性缺陷": ("functional_defect", "功能性缺陷"),
    "泛油": ("bleeding", "泛油"),
    "唧浆": ("pumping", "唧泥"),
    "翻浆": ("pumping", "唧泥"),
    "块状补丁": ("patch", "补丁"),
    "条状修补": ("patch", "补丁"),
    "抗滑不足": ("functional_defect", "功能性缺陷"),
    "平整度": ("functional_defect", "功能性缺陷"),
    "标线磨损": ("marking", "标线"),
}

# 未命中任何表时的兜底码（不参与密度权重惩罚，权重按 1.0 处理）
UNCLASSIFIED_CODE = "unclassified"
UNCLASSIFIED_NAME = "未分类病害"

# ============================== 模型参数（可覆盖） ==============================

#: 病害码 → 单个点位代表的损坏面积当量（m²），对应公式 ①的 AREA_BASE
AREA_BASE = {
    "pothole": 1.2,
    "settlement": 2.0,
    "sudden_collapse": 3.0,      # 突发塌陷：结构性破坏，单点当量最大
    "manhole_settlement": 1.6,
    "void": 2.0,
    "pumping": 1.5,
    "rut": 3.0,
    "raveling": 1.5,
    "salt_erosion": 1.8,
    "blowup": 1.5,
    "faulting": 1.0,
    "edge_break": 1.0,
    "crack_alligator": 2.0,
    "block_crack": 1.5,
    "top_down_crack": 1.2,
    "crack": 0.8,
    "patch": 0.5,
    "bleeding": 1.0,
    "functional_defect": 0.6,
    "marking": 0.2,
    UNCLASSIFIED_CODE: 1.0,
}

#: 病害码 → JTG 5210 破损率权重 w_i（对应公式 ②）
DR_WEIGHT = {
    "pothole": 1.0,
    "settlement": 1.0,
    "sudden_collapse": 1.0,
    "manhole_settlement": 1.0,
    "void": 1.0,
    "pumping": 1.0,
    "rut": 1.0,
    "raveling": 0.6,
    "salt_erosion": 0.8,
    "blowup": 0.6,
    "faulting": 0.8,
    "edge_break": 0.8,
    "crack_alligator": 0.8,
    "block_crack": 0.6,
    "top_down_crack": 0.6,
    "crack": 0.6,
    "patch": 0.3,
    "bleeding": 0.6,
    "functional_defect": 0.4,
    "marking": 0.2,
    UNCLASSIFIED_CODE: 1.0,
}

#: 严重程度倍率（risk_level 1/2/3 = 轻/中/重），对应公式 ①的 LEVEL_MULT
LEVEL_MULT = {1: 1.0, 2: 1.8, 3: 3.0}

#: 桩号点位代表的百米段长度（用于桩号级评价单元与路段长度推算）
STAKE_SECTION_M = 100.0

#: 桩号「相对百米桩」解释上限：≤ 该值且为 100 整数倍的裸 `K<n>` 视为米（见 stake_mileage）
RELATIVE_STAKE_MAX_N = 2000

#: 路段长度下限（避免单桩号路段密度爆表）
LENGTH_FLOOR_M = 100.0

#: mock 路龄（无真实通车/大修年份字段）
ROAD_AGE_YEARS_DEFAULT = 6.0
ROAD_AGE_YEARS = {
    "Doha Corniche": 8.0,
    "Salwa Road": 6.0,
    "Al Rayyan Rd": 5.0,
    "Lusail Expressway": 3.0,       # 新建快速路
    "Industrial Area Rd": 9.0,      # 工业区重载，老化最快
    "Al Wakrah Rd": 4.0,
}


def _env_float(name: str, default):
    """环境变量覆盖（格式错误时退回默认值，不抛异常）"""
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return float(default)


#: 全量默认参数（任何一项都可通过 `params=` 传入覆盖，实现「参数可覆盖」）
def default_params() -> dict:
    p = {
        "road_width_m": 7.5,          # 评价单元路面宽度（双车道 3.75×2）
        "pci_k": 15.0,
        "pci_beta": 0.412,
        "pci_min": 0.0,
        "pci_max": 100.0,
        "area_base": dict(AREA_BASE),
        "dr_weight": dict(DR_WEIGHT),
        "level_mult": dict(LEVEL_MULT),
        "stake_section_m": STAKE_SECTION_M,
        "rqi_density_full": 800.0,    # 病害密度达到该值（点/km）→ 密度因子打满
        "rqi_age_free": 2.0,
        "rqi_age_span": 13.0,
        "rqi_w_density": 0.45,
        "rqi_w_age": 0.35,
        "w_pci": _env_float("PAVEMENT_W_PCI", 0.6),
        "w_rqi": _env_float("PAVEMENT_W_RQI", 0.4),
        "road_age_default": ROAD_AGE_YEARS_DEFAULT,
        "road_age": dict(ROAD_AGE_YEARS),
    }
    p["w_pci"] = _env_float("PAVEMENT_W_PCI", p["w_pci"])
    p["w_rqi"] = _env_float("PAVEMENT_W_RQI", p["w_rqi"])
    p["pci_k"] = _env_float("PAVEMENT_PCI_K", p["pci_k"])
    return p


DEFAULT_PARAMS = default_params()


def _merged(params: dict | None) -> dict:
    """默认参数 + 调用方覆盖（浅合并）"""
    p = dict(DEFAULT_PARAMS)
    if params:
        for k, v in params.items():
            if k in ("area_base", "dr_weight", "level_mult", "road_age") and isinstance(v, dict):
                base = dict(p.get(k) or {})
                base.update(v)
                p[k] = base
            else:
                p[k] = v
    return p


# ============================== 病害码解析 ==============================

_SLUG_EXTRA = {"唧浆": "pumping"}


def _slug(name: str) -> str:
    """中文名 → 稳定的 ASCII 码（兜底用；同名永远同码）"""
    if not name:
        return UNCLASSIFIED_CODE
    if name in _SLUG_EXTRA:
        return _SLUG_EXTRA[name]
    for code, std_name in EXTRA_DISEASES.values():
        if name == std_name:
            return code
    return "d_" + "".join(f"{ord(ch):x}" for ch in name)[:24]


def resolve_disease_code(name) -> tuple:
    """病害名称 → (标准码, 标准名)。全程确定性，四段优先级见模块顶部说明。

    实测（qa-demo 3,000 点）：
      横向裂缝→crack / 车辙→rut / 坑槽→pothole / 沉陷→settlement / 松散掉粒→raveling（disease_map 路径）
      井周沉陷→manhole_settlement / 盐蚀酥松→salt_erosion / 突发塌陷→sudden_collapse /
      自上而下裂缝→top_down_crack（精确名路径，disease_map 未覆盖）
    """
    raw = str(name or "").strip()
    if not raw:
        return None, ""
    # ① 精确名（含 cause_dict v3 的干旱盐渍区特有形态）
    hit = EXTRA_DISEASES.get(raw)
    if hit:
        return hit[0], hit[1]
    # ② disease_map 别名反推（任务指定主路径）
    code, std = disease_map.normalize_disease(raw)
    if code:
        return code, (std or code)
    # ③ cause_dict 形态兜底
    morph = cause_dict.morph_of(raw)
    if morph and morph in EXTRA_DISEASES:
        return EXTRA_DISEASES[morph]
    if morph:
        return _slug(morph), morph
    # ④ 未命中：给出稳定码 + 原样名称（脚本会统计）
    if cause_dict.classify(raw)["scope"] == cause_dict.SCOPE_UNKNOWN:
        return UNCLASSIFIED_CODE, raw
    return _slug(raw), raw


# ============================== 桩号 → 里程 ==============================

_RELATIVE_STAKE = re.compile(r"^[Kk](\d+)$")


def stake_mileage(stake) -> dict:
    """桩号 → 里程（米）。**演示租户的桩号解释规则**，本模块与 cockpit_store 共用。

    规则（按序）：
      1) 裸 `K<n>`（整串就是 K+数字）：n 为 100 的整数倍且 n ≤ 2000 → 按「相对百米桩」
         解释为 **n 米**。
         依据：qa-demo 的 mock 桩号是 `K200/K400/K600/K800/K1000`（生成脚本
         `build_cause_mock_ext.py` 里 `f"K{rnd.randint(1,5)*200}"`），是**五个桩位**，
         不是公里桩；按公里解释会得到 200~1000 km 的荒谬路段长度。
      2) 其余一律走 `cause_features.parse_stake`（公里口径）：
         `S20_K224` → 224,000 m；`K1230+000-K1529+000` → 区间 [1230000, 1529000]；
         `G4_K1506` → 1,506,000 m。**hneg 的桩号全部走这条路径**（实测 hneg 无裸 `K<n>`）。

    返回 {raw, kind, start_m, end_m, road, relative}
    """
    raw = str(stake or "").strip()
    m = _RELATIVE_STAKE.match(raw)
    if m:
        n = int(m.group(1))
        if n % 100 == 0 and 0 < n <= RELATIVE_STAKE_MAX_N:
            return {"raw": raw, "kind": "point", "start_m": float(n), "end_m": float(n),
                    "road": "", "relative": True}
    parsed = cause_features.parse_stake(raw)
    return {"raw": raw, "kind": parsed.get("kind") or "unparsed",
            "start_m": parsed.get("start_m"), "end_m": parsed.get("end_m"),
            "road": parsed.get("road") or "", "relative": False}


def stake_extent_m(stakes) -> dict:
    """一组桩号 → 路段桩号范围（米）。

    `start_m = min(各桩号起点)`、`end_m = max(各桩号终点)`、`length_m = end_m − start_m`
    （下限 `LENGTH_FLOOR_M`）。无法解析的桩号计入 `unparsed`，不参与范围计算。
    """
    los, his, unparsed = [], [], []
    for s in stakes or []:
        info = stake_mileage(s)
        if info["start_m"] is None or info["end_m"] is None:
            unparsed.append(str(s))
            continue
        los.append(float(info["start_m"]))
        his.append(float(info["end_m"]))
    if not los:
        return {"start_m": None, "end_m": None, "length_m": LENGTH_FLOOR_M, "unparsed": unparsed}
    lo, hi = min(los), max(his)
    return {"start_m": lo, "end_m": hi,
            "length_m": max(LENGTH_FLOOR_M, hi - lo), "unparsed": unparsed}


# ============================== 纯函数：指标推算 ==============================

def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _point_level(point) -> int:
    """点位等级 → 1/2/3；缺失/非法按 2（中）处理（数据缺失不放大也不缩小扣分）"""
    lv = point.get("risk_level") if isinstance(point, dict) else None
    try:
        lv = int(lv)
    except (TypeError, ValueError):
        return 2
    return lv if lv in (1, 2, 3) else 2


def _point_code(point) -> str:
    """点位 → 病害码：优先显式 code 字段，其次由名称解析"""
    if isinstance(point, dict):
        code = point.get("disease_code")
        if code:
            return str(code)
        name = point.get("disease_name") or point.get("dname") or point.get("children_risk_type")
        if name:
            c, _ = resolve_disease_code(name)
            return c or UNCLASSIFIED_CODE
    return UNCLASSIFIED_CODE


def estimate_pci(points, length_m: float, params: dict | None = None) -> dict:
    """PCI 推算（纯函数，无 DB）。points = [{"disease_code"/"disease_name", "risk_level"}]。

    返回 {pci, dr, weighted_area_m2, eval_area_m2, n_points, n_heavy, level_mix}
    """
    p = _merged(params)
    length_m = max(float(length_m or 0), 1.0)
    width = float(p["road_width_m"])
    eval_area = length_m * width
    if eval_area <= 0:                                   # 兜底：宽度配置为 0 时不除零
        eval_area = length_m * 1.0

    area_base = p["area_base"]
    dr_weight = p["dr_weight"]
    level_mult = p["level_mult"]

    damage_area = 0.0
    n_heavy = 0
    level_mix = {1: 0, 2: 0, 3: 0}
    for pt in points or []:
        code = _point_code(pt)
        lv = _point_level(pt)
        level_mix[lv] += 1
        if lv == 3:
            n_heavy += 1
        a = float(area_base.get(code, area_base.get(UNCLASSIFIED_CODE, 1.0))) * float(
            level_mult.get(lv, 1.0))
        w = float(dr_weight.get(code, dr_weight.get(UNCLASSIFIED_CODE, 1.0)))
        damage_area += w * a

    dr = 100.0 * damage_area / eval_area
    pci = 100.0 - float(p["pci_k"]) * (dr ** float(p["pci_beta"]))
    pci = _clamp(pci, float(p["pci_min"]), float(p["pci_max"]))
    return {
        "pci": round(pci, 2),
        "dr": round(dr, 4),
        "weighted_area_m2": round(damage_area, 4),
        "eval_area_m2": round(eval_area, 2),
        "n_points": len(points or []),
        "n_heavy": n_heavy,
        "level_mix": level_mix,
    }


def estimate_rqi(points, length_m: float, road_age_years: float | None = None,
                 params: dict | None = None) -> dict:
    """RQI 推算（纯函数，无 DB）：病害密度 + 路龄 的显式代理公式。"""
    p = _merged(params)
    length_km = max(float(length_m or 0), 1.0) / 1000.0
    n = len(points or [])
    age = float(p["road_age_default"] if road_age_years is None else road_age_years)

    density_per_km = n / max(length_km, 0.1)
    d = min(1.0, density_per_km / float(p["rqi_density_full"]))
    a = min(1.0, max(0.0, (age - float(p["rqi_age_free"])) / max(1e-6, float(p["rqi_age_span"]))))
    rqi = 100.0 * (1.0 - float(p["rqi_w_density"]) * d - float(p["rqi_w_age"]) * a)
    return {
        "rqi": round(_clamp(rqi, 0.0, 100.0), 2),
        "density_per_km": round(density_per_km, 3),
        "density_per_100m": round(n / max(1.0, float(length_m or 0) / 100.0), 3),
        "density_factor": round(d, 4),
        "age_factor": round(a, 4),
        "road_age_years": round(age, 2),
    }


def estimate_pqi(pci: float, rqi: float, params: dict | None = None) -> float:
    """PQI = w1·PCI + w2·RQI（权重可配置）"""
    p = _merged(params)
    return round(float(p["w_pci"]) * float(pci) + float(p["w_rqi"]) * float(rqi), 2)


def evaluate_unit(points, length_m: float, road_age_years: float | None = None,
                  params: dict | None = None) -> dict:
    """一个评价单元的完整推算：PCI / RQI / PQI + 置信度（纯函数）。

    置信度 `confidence`：点位 ≥50 → 1.0；<50 线性折减；路段不足 100 m 再打 8 折。
    —— 数据量少时数值仍给出，但前端可据此弱化展示。
    """
    p = _merged(params)
    pci_r = estimate_pci(points, length_m, p)
    rqi_r = estimate_rqi(points, length_m, road_age_years, p)
    pqi = estimate_pqi(pci_r["pci"], rqi_r["rqi"], p)
    n = pci_r["n_points"]
    conf = 0.5 + 0.5 * min(1.0, n / 50.0)
    if float(length_m or 0) < 100.0:
        conf *= 0.8
    return {
        **pci_r, **rqi_r,
        "pqi": pqi,
        "confidence": round(_clamp(conf, 0.0, 1.0), 3),
        "model_version": MODEL_VERSION,
        "data_source": DATA_SOURCE_DERIVED,
        "length_m": round(float(length_m or 0), 2),
    }


# ============================== 建表 ==============================

def _init_table(conn) -> None:
    if db.is_pg():
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pavement_quality (
                id BIGSERIAL PRIMARY KEY,
                tenant_code TEXT NOT NULL,
                road_name TEXT NOT NULL,
                stake TEXT NOT NULL DEFAULT '',
                assess_date DATE NOT NULL,
                pci NUMERIC(5,2),
                rqi NUMERIC(5,2),
                pqi NUMERIC(5,2),
                data_source TEXT NOT NULL DEFAULT 'derived',
                model_version TEXT NOT NULL DEFAULT '',
                crt_time TIMESTAMPTZ DEFAULT now(),
                UNIQUE (tenant_code, road_name, stake, assess_date)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS ix_pq_tenant_road "
                    "ON pavement_quality (tenant_code, road_name, assess_date)")
        return
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pavement_quality (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_code TEXT NOT NULL,
            road_name TEXT NOT NULL,
            stake TEXT NOT NULL DEFAULT '',
            assess_date TEXT NOT NULL,
            pci REAL, rqi REAL, pqi REAL,
            data_source TEXT NOT NULL DEFAULT 'derived',
            model_version TEXT NOT NULL DEFAULT '',
            crt_time TEXT DEFAULT (datetime('now','localtime')),
            UNIQUE (tenant_code, road_name, stake, assess_date)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS ix_pq_tenant_road "
                 "ON pavement_quality (tenant_code, road_name, assess_date)")
    conn.commit()


def ensure_schema() -> dict:
    """幂等建表（服务启动时调用，风格同 db._init_price_tables）"""
    conn = db.get_conn()
    try:
        _init_table(conn)
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return {"table": "pavement_quality", "model_version": MODEL_VERSION}


def _ph() -> str:
    return "%s" if db.is_pg() else "?"


# ============================== 批量推算 ==============================

def _load_points(tenant_code: str) -> list[dict]:
    """取租户点位（复用 cause_features.load_points，其 dname 已做病种择优）"""
    return cause_features.load_points(tenant_code)


def road_age_of(road_name: str, road_age_years=None, params: dict | None = None) -> float:
    """路龄（年）：优先调用方传入的映射，其次模块常量 ROAD_AGE_YEARS，最后默认值"""
    p = _merged(params)
    table = road_age_years if road_age_years is not None else (p.get("road_age") or {})
    try:
        return float(table.get(road_name, p["road_age_default"]))
    except Exception:  # noqa: BLE001
        return float(p["road_age_default"])


_road_age = road_age_of          # 兼容内部旧名


def _mean_unit(metrics: list[dict], params: dict) -> dict:
    """多评价单元 → 路段指标（算术平均，JTG 5210「路段值为各评定单元平均值」口径）"""
    n = len(metrics)
    if not n:
        return {}
    out = dict(metrics[0])
    for k in ("pci", "rqi", "dr"):
        out[k] = round(sum(float(m.get(k) or 0.0) for m in metrics) / n, 4)
    for k in ("pci", "rqi"):
        out[k] = round(out[k], 2)
    out["pqi"] = estimate_pqi(out["pci"], out["rqi"], params)
    out["n_points"] = sum(int(m.get("n_points") or 0) for m in metrics)
    out["n_heavy"] = sum(int(m.get("n_heavy") or 0) for m in metrics)
    out["level_mix"] = {lv: sum(int((m.get("level_mix") or {}).get(lv) or 0) for m in metrics)
                        for lv in (1, 2, 3)}
    out["eval_area_m2"] = round(sum(float(m.get("eval_area_m2") or 0.0) for m in metrics), 2)
    out["weighted_area_m2"] = round(sum(float(m.get("weighted_area_m2") or 0.0) for m in metrics), 4)
    out["confidence"] = round(sum(float(m.get("confidence") or 0.0) for m in metrics) / n, 3)
    return out


def compute_for_tenant(tenant_code: str, assess_date=None, by_stake: bool = True,
                       params: dict | None = None, road_age_years=None,
                       points: list[dict] | None = None) -> dict:
    """批量推算并 upsert 落库（幂等：唯一键冲突则更新，**但绝不覆盖 data_source='measured'**）。

    - 百米段级行（`by_stake=True`，非空 stake）：评价单元 = 该桩号点位 + `STAKE_SECTION_M`
    - 路段级行（`stake=''`）：= 各百米段指标的**算术平均**；无可解析桩号时退化为整段破损率口径

    返回 {tenant_code, assess_date, roads, rows, by_stake, model_version, data_source}
    """
    p = _merged(params)
    ensure_schema()
    if assess_date is None:
        assess_date = date.today()
    if hasattr(assess_date, "isoformat"):
        assess_date_s = assess_date.isoformat()
    else:
        assess_date_s = str(assess_date)[:10]

    pts = points if points is not None else _load_points(tenant_code)

    by_road: dict[str, list[dict]] = {}
    for pt in pts:
        road = str(pt.get("road_name") or "").strip()
        if road:
            by_road.setdefault(road, []).append(pt)

    rows = []
    scopes = {"stake_mean": 0, "road_whole": 0}
    for road, road_pts in sorted(by_road.items()):
        stakes = sorted({str(pt.get("stake") or "") for pt in road_pts if str(pt.get("stake") or "")})
        age = road_age_of(road, road_age_years, p)
        section_metrics = []
        for st in stakes:
            st_pts = [x for x in road_pts if str(x.get("stake") or "") == st]
            if stake_parsable(st):
                section_metrics.append((st, evaluate_unit(st_pts, float(p["stake_section_m"]), age, p)))
        if section_metrics:
            road_eval = _mean_unit([m for _, m in section_metrics], p)
            road_eval["scope"] = "stake_mean"
            scopes["stake_mean"] += 1
        else:
            extent = stake_extent_m(stakes)
            road_eval = evaluate_unit(road_pts, extent["length_m"], age, p)
            road_eval["scope"] = "road_whole"
            scopes["road_whole"] += 1
        rows.append([tenant_code, road, "", assess_date_s,
                     road_eval["pci"], road_eval["rqi"], road_eval["pqi"],
                     DATA_SOURCE_DERIVED, MODEL_VERSION])
        if not by_stake:
            continue
        for st, m in section_metrics:
            rows.append([tenant_code, road, st, assess_date_s,
                         m["pci"], m["rqi"], m["pqi"], DATA_SOURCE_DERIVED, MODEL_VERSION])

    written = _upsert(rows)
    return {"tenant_code": tenant_code, "assess_date": assess_date_s,
            "roads": len(by_road), "points": len(pts), "rows": written,
            "by_stake": bool(by_stake), "scope_stats": scopes,
            "model_version": MODEL_VERSION, "data_source": DATA_SOURCE_DERIVED}


def stake_parsable(stake) -> bool:
    """桩号是否可解析为里程（不可解析的桩号不进入百米段口径）"""
    return stake_mileage(stake)["start_m"] is not None


def _upsert(rows: list[list]) -> int:
    """落库：冲突时更新，但**保留已有实测行**（data_source='measured' 永不被推算覆盖）"""
    if not rows:
        return 0
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cols = ["tenant_code", "road_name", "stake", "assess_date",
                "pci", "rqi", "pqi", "data_source", "model_version"]
        if db.is_pg():
            from psycopg2.extras import execute_values
            tmpl = "(" + ", ".join(["%s"] * len(cols)) + ")"
            sql = (f"INSERT INTO pavement_quality ({', '.join(cols)}) VALUES %s "
                   "ON CONFLICT (tenant_code, road_name, stake, assess_date) DO UPDATE SET "
                   "pci = EXCLUDED.pci, rqi = EXCLUDED.rqi, pqi = EXCLUDED.pqi, "
                   "model_version = EXCLUDED.model_version, crt_time = now() "
                   "WHERE pavement_quality.data_source <> 'measured'")
            execute_values(cur, sql, rows, template=tmpl, page_size=500)
        else:
            ph = ", ".join(["?"] * len(cols))
            sql = (f"INSERT INTO pavement_quality ({', '.join(cols)}) VALUES ({ph}) "
                   "ON CONFLICT (tenant_code, road_name, stake, assess_date) DO UPDATE SET "
                   "pci = excluded.pci, rqi = excluded.rqi, pqi = excluded.pqi, "
                   "model_version = excluded.model_version "
                   "WHERE pavement_quality.data_source <> 'measured'")
            cur.executemany(sql, rows)
            conn.commit()
        return len(rows)
    finally:
        conn.close()


# ============================== 取数 ==============================

def _row_out(row: dict) -> dict:
    out = dict(row)
    for k in ("pci", "rqi", "pqi"):
        if out.get(k) is not None:
            out[k] = round(float(out[k]), 2)
    if out.get("assess_date") is not None:
        out["assess_date"] = str(out["assess_date"])[:10]
    return out


def latest(tenant_code: str, road_name: str, stake: str | None = None,
           assess_date=None) -> dict | None:
    """取最新评定值：**实测优先**（data_source='measured'）→ 其次推算最新日期。

    - `stake` 给定：该桩号的行（无则退回路段级 `stake=''`）
    - `stake=None`：路段级行 `stake=''`；若无路段级行，则聚合该路段各桩号行
      （简单平均，并置 `aggregated=True` 明示这是聚合值而非独立评定）
    """
    ensure_schema()
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"tenant_code = {ph}", f"road_name = {ph}"]
        args: list = [tenant_code, road_name]
        if stake is not None:
            where.append(f"stake = {ph}")
            args.append(str(stake))
        if assess_date is not None:
            where.append(f"assess_date = {ph}")
            args.append(str(assess_date)[:10])
        order = ("CASE WHEN data_source = 'measured' THEN 0 ELSE 1 END, "
                 "assess_date DESC, id DESC")
        cur.execute(f"SELECT * FROM pavement_quality WHERE {' AND '.join(where)} "
                    f"ORDER BY {order}", tuple(args))
        rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    if not rows:
        if stake is None:
            return None
        # 桩号级缺失 → 退回路段级
        return latest(tenant_code, road_name, "", assess_date)

    if stake is None:
        road_rows = [r for r in rows if str(r.get("stake") or "") == ""]
        if road_rows:
            out = _row_out(road_rows[0])
            out["source_scope"] = "road"
            return out
        meas = [r for r in rows if r.get("data_source") == DATA_SOURCE_MEASURED] or rows
        out = _row_out(meas[0])
        for k in ("pci", "rqi", "pqi"):
            vals = [float(r[k]) for r in meas if r.get(k) is not None]
            out[k] = round(sum(vals) / len(vals), 2) if vals else None
        out["assess_date"] = str(max(str(r.get("assess_date"))[:10] for r in meas))
        out["stake"] = ""
        out["source_scope"] = "stake_avg"
        out["aggregated"] = True
        return out

    out = _row_out(rows[0])
    out["source_scope"] = "stake"
    return out


def list_rows(tenant_code: str, assess_date=None, limit: int = 5000) -> list[dict]:
    """列出某租户的评定行（按道路/桩号排序），供对账与接口使用"""
    ensure_schema()
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = f"SELECT * FROM pavement_quality WHERE tenant_code = {ph}"
        args: list = [tenant_code]
        if assess_date is not None:
            sql += f" AND assess_date = {ph}"
            args.append(str(assess_date)[:10])
        sql += f" ORDER BY road_name, stake LIMIT {int(limit)}"
        cur.execute(sql, tuple(args))
        return [_row_out(dict(r)) for r in cur.fetchall()]
    finally:
        conn.close()


def assumptions(params: dict | None = None) -> dict:
    """模型假设（前端展示「推算值 + 模型版本」用；接口也返回它）"""
    p = _merged(params)
    return {
        "model_version": MODEL_VERSION,
        "data_source": DATA_SOURCE_DERIVED,
        "pci_formula": "PCI = clamp(100 - K·DR^β, 0, 100)，DR = 100·Σ(w_i·A_i)/A",
        "pci_params": {"K": p["pci_k"], "beta": p["pci_beta"],
                       "road_width_m": p["road_width_m"],
                       "level_mult": {str(k): v for k, v in p["level_mult"].items()}},
        "rqi_formula": "RQI = clamp(100·(1 - a_d·d - a_t·t), 0, 100)，d=病害密度因子、t=路龄因子",
        "rqi_params": {"density_full_per_km": p["rqi_density_full"],
                       "age_free_years": p["rqi_age_free"],
                       "age_span_years": p["rqi_age_span"],
                       "w_density": p["rqi_w_density"], "w_age": p["rqi_w_age"],
                       "road_age_default": p["road_age_default"],
                       "road_age": p["road_age"]},
        "pqi_formula": "PQI = w1·PCI + w2·RQI",
        "pqi_weights": {"w1_pci": p["w_pci"], "w2_rqi": p["w_rqi"]},
        "stake_section_m": p["stake_section_m"],
        "scope_rule": "百米段级 = 桩号点位 + STAKE_SECTION_M；路段级 = 各百米段指标的算术平均"
                      "（JTG 5210 口径）；无可解析桩号时退化为整段破损率口径",
        "note": "PCI/RQI 均为由病害数据推算（data_source=derived），非实测评定值；"
                "接实测数据后按 (tenant_code, road_name, stake, assess_date) 覆盖即为实测。",
    }
