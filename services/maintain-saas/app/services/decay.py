# -*- coding: utf-8 -*-
"""路面性能衰减 / 养护方案预测曲线 —— 程序计算，非实测。

用途
----
  ① 病害视角：单点病害「未来 1 年」三条曲线（不修复 / 经济型 / 性能型）
  ② 路段视角：百米桩切片「未来 3 年」PQI / PCI 衰减
  页面必须展示 `assumptions`（「曲线基于 XX 模型 XX 参数」），因为这是**推算曲线**。

================================= 公式与假设 =================================

一、主公式（三档方案共用一条形状，参数不同）
------------------------------------------
    初值：  Y0 = clamp( Y_base + LIFT_plan , 0 , 100 )        Y ∈ {PCI, RQI}
    衰减：  Y(t) = clamp( Y0 − k_plan · t ^ α_plan , Y_FLOOR , 100 )     t = 月（t=0 为修复完成当月）
    合成：  PQI(t) = w1·PCI(t) + w2·RQI(t)      w1=0.6、w2=0.4（与 pavement_quality 同口径）

    · `t ^ α` 让衰减**前快后慢**（α < 1）或**匀速**（α = 1）：养护后的路面早期衰减最快，
      之后趋于平缓，符合养护工程经验；
    · `Y_FLOOR`（PCI 下限 30 / RQI 下限 20）表示「再往下就不属于养护能解决的范围，
      需要结构性重建」，超出本模型能力边界 → 曲线在此截断为水平线（不再下跌）；
    · 实际生效下限取 `min(初值, Y_FLOOR)`，保证 t=0 恒等于初值
      （不会出现「不修复却自己变好」的反常曲线）。

二、三档方案参数（模块常量 `DECAY_PLANS`，可按地区/口径覆盖）
--------------------------------------------------------
    方案            初值提升 LIFT      年衰减 k（PCI）     曲率 α
    none   不修复       0.0                1.20            1.00     ← 不采取任何措施，衰减最快
    economic 经济型     8.0                0.55            0.95     ← 常规工艺修复，初值中等、年衰减中等
    performance 性能型  15.0               0.28            0.90     ← 高性能工艺，初值高、年衰减最慢

    RQI 用同一形状，衰减系数 k_rqi = k_pci × RQI_K_RATIO（默认 0.8）：
    平整度/行驶品质的劣化通常**慢于**结构性破损指标。

    ★ 单调性与序关系（单测守卫）：
      - 三条曲线对 t 单调不增（含截断后持平）；
      - 同一基准、同一月份恒有 performance ≥ economic ≥ none。

三、假设清单（页面展示用）
--------------------------
    · 基准 Y_base 来自 `pavement_quality` 的推算值（derived），本身不是实测；
    · 假设预测期内**不再追加其他养护措施**，只有所选方案的一次性修复效果；
    · 气候 / 交通量 / 材料差异**没有**进入参数（地区补包可覆盖 `DECAY_PLANS` 调参）；
    · 单位：t 为月，曲线逐月给出（含 t=0）。
"""
from __future__ import annotations

MODEL_VERSION = "decay-v1.0"

#: PCI / RQI 的下限（低于此值属结构性重建范畴，超出本模型边界）
Y_FLOOR = {"pci": 30.0, "rqi": 20.0}

#: 三档养护方案的衰减参数（可覆盖）
DECAY_PLANS = {
    "none": {
        "plan_code": "none", "plan_name": "不修复（自然衰减）", "plan_class": "none",
        "lift_pci": 0.0, "lift_rqi": 0.0,
        "k_pci": 1.20, "k_rqi": 0.96, "alpha": 1.00,
        "desc": "不采取养护措施，病害持续发展，衰减最快",
    },
    "economic": {
        "plan_code": "economic", "plan_name": "经济型养护", "plan_class": "economic",
        "lift_pci": 8.0, "lift_rqi": 6.0,
        "k_pci": 0.55, "k_rqi": 0.44, "alpha": 0.95,
        "desc": "常规工艺（灌缝 / 局部修补 / 单层修复），初值中等、年衰减中等",
    },
    "performance": {
        "plan_code": "performance", "plan_name": "性能型养护", "plan_class": "performance",
        "lift_pci": 15.0, "lift_rqi": 12.0,
        "k_pci": 0.28, "k_rqi": 0.22, "alpha": 0.90,
        "desc": "高性能工艺（双层修复 / 基层补强 + 面层恢复），初值高、年衰减最慢",
    },
}

PLAN_ORDER = ("none", "economic", "performance")

#: RQI 衰减系数与 PCI 的比例（行驶品质劣化慢于结构性破损）
RQI_K_RATIO = 0.8

#: 默认 PQI 权重（与 pavement_quality.DEFAULT_PARAMS 保持一致口径）
DEFAULT_PQI_WEIGHTS = {"w1_pci": 0.6, "w2_rqi": 0.4}

#: 默认基准 RQI / PCI 比例（调用方不给 rqi_base 时的兜底；本项目无平整度实测）
DEFAULT_RQI_BASE_RATIO = 1.0


def plan_params(plan_code: str, params: dict | None = None) -> dict:
    """取某档方案的（可覆盖）参数；未知 plan_code → 退化为 `none`（不静默编造方案）"""
    override = ((params or {}).get("plans") or {})
    base = dict(DECAY_PLANS.get(str(plan_code) or "none") or DECAY_PLANS["none"])
    if str(plan_code) in override:
        base.update(override[str(plan_code)] or {})
    return base


def plan_name(plan_code: str) -> str:
    return plan_params(plan_code).get("plan_name") or str(plan_code)


def decay_profile(plan_code: str, params: dict | None = None) -> dict:
    """方案目录 (`plan_catalog`) 关联的衰减参数快照"""
    p = plan_params(plan_code, params)
    return {
        "plan_code": p.get("plan_code", plan_code),
        "plan_name": p.get("plan_name", ""),
        "plan_class": p.get("plan_class", ""),
        "lift_pci": p.get("lift_pci", 0.0),
        "lift_rqi": p.get("lift_rqi", 0.0),
        "k_pci": p.get("k_pci", 0.0),
        "k_rqi": p.get("k_rqi", 0.0),
        "alpha": p.get("alpha", 1.0),
        "y_floor_pci": float((params or {}).get("y_floor", {}).get("pci", Y_FLOOR["pci"])),
        "y_floor_rqi": float((params or {}).get("y_floor", {}).get("rqi", Y_FLOOR["rqi"])),
        "model_version": MODEL_VERSION,
    }


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _pqi_weights(params: dict | None) -> dict:
    w = dict(DEFAULT_PQI_WEIGHTS)
    w.update((params or {}).get("pqi_weights") or {})
    return {"w1_pci": float(w["w1_pci"]), "w2_rqi": float(w["w2_rqi"])}


def _floors(params: dict | None) -> dict:
    f = dict(Y_FLOOR)
    f.update((params or {}).get("y_floor") or {})
    return {"pci": float(f["pci"]), "rqi": float(f["rqi"])}


def predict(pci_base: float, horizon_months: int, plan_code: str = "none",
            rqi_base: float | None = None, params: dict | None = None,
            start_month: str = "") -> dict:
    """逐月预测曲线（纯函数，无 DB、无随机数）。

    参数
      pci_base        当前 PCI 基准（通常来自 `pavement_quality.latest()` 的推算值）
      horizon_months  预测月数（含 t=0，故返回 horizon+1 个点）
      plan_code       none | economic | performance
      rqi_base        当前 RQI 基准；不给则 = pci_base × DEFAULT_RQI_BASE_RATIO
      params          覆盖项：{"plans": {...}, "y_floor": {...}, "pqi_weights": {...}}

    返回
      {plan_code, plan_name, plan_class, horizon_months, points:[{month,pci,rqi,pqi}],
       initial:{pci,rqi,pqi}, assumptions:{...}}
    """
    plan_code = str(plan_code or "none")
    if plan_code not in DECAY_PLANS and plan_code not in ((params or {}).get("plans") or {}):
        plan_code = "none"
    pp = plan_params(plan_code, params)
    floors = _floors(params)
    w = _pqi_weights(params)

    pci_base = _clamp(float(pci_base or 0.0), 0.0, 100.0)
    if rqi_base is None:
        rqi_base = pci_base * float(DEFAULT_RQI_BASE_RATIO)
    rqi_base = _clamp(float(rqi_base or 0.0), 0.0, 100.0)

    pci0 = _clamp(pci_base + float(pp["lift_pci"]), 0.0, 100.0)
    rqi0 = _clamp(rqi_base + float(pp["lift_rqi"]), 0.0, 100.0)

    horizon = max(0, int(horizon_months or 0))
    alpha = float(pp["alpha"])
    # 有效下限 = min(初值, 绝对下限)：保证 t=0 恒等于初值（不出现"未修复却自己变好"）
    pci_floor = min(pci0, floors["pci"])
    rqi_floor = min(rqi0, floors["rqi"])
    points = []
    for t in range(0, horizon + 1):
        decay = float(t) ** alpha
        pci = _clamp(pci0 - float(pp["k_pci"]) * decay, pci_floor, 100.0)
        rqi = _clamp(rqi0 - float(pp["k_rqi"]) * decay, rqi_floor, 100.0)
        points.append({"month": t,
                       "pci": round(pci, 2),
                       "rqi": round(rqi, 2),
                       "pqi": round(w["w1_pci"] * pci + w["w2_rqi"] * rqi, 2)})
    return {
        "plan_code": pp.get("plan_code", plan_code),
        "plan_name": pp.get("plan_name", ""),
        "plan_class": pp.get("plan_class", ""),
        "desc": pp.get("desc", ""),
        "horizon_months": horizon,
        "points": points,
        "initial": {"pci": round(pci0, 2), "rqi": round(rqi0, 2),
                    "pqi": round(w["w1_pci"] * pci0 + w["w2_rqi"] * rqi0, 2)},
        "assumptions": assumptions(plan_code, params, pci_base, rqi_base, horizon, start_month),
    }


def predict_multi(pci_base: float, horizon_months: int, plan_codes=None,
                  rqi_base: float | None = None, params: dict | None = None,
                  start_month: str = "") -> dict:
    """多方案对比（默认三条：none / economic / performance）。"""
    codes = list(plan_codes or PLAN_ORDER)
    curves = [predict(pci_base, horizon_months, c, rqi_base=rqi_base, params=params,
                      start_month=start_month) for c in codes]
    return {
        "model_version": MODEL_VERSION,
        "horizon_months": max(0, int(horizon_months or 0)),
        "pci_base": round(float(pci_base or 0.0), 2),
        "rqi_base": round(float(rqi_base if rqi_base is not None else pci_base or 0.0), 2),
        "curves": curves,
        "assumptions": assumptions(None, params, pci_base,
                                   rqi_base if rqi_base is not None else pci_base,
                                   horizon_months, start_month),
    }


def assumptions(plan_code=None, params: dict | None = None, pci_base=None, rqi_base=None,
                horizon_months=None, start_month: str = "") -> dict:
    """模型假设（接口返回，前端展示「曲线基于 XX 模型」）"""
    w = _pqi_weights(params)
    floors = _floors(params)
    out = {
        "model_version": MODEL_VERSION,
        "formula": "Y(t) = clamp(Y_base + LIFT_plan − k_plan·t^α, Y_FLOOR, 100)；PQI(t) = w1·PCI(t)+w2·RQI(t)",
        "params": {c: {"plan_name": v["plan_name"], "lift_pci": v["lift_pci"],
                       "lift_rqi": v["lift_rqi"], "k_pci": v["k_pci"],
                       "k_rqi": v["k_rqi"], "alpha": v["alpha"]}
                   for c, v in DECAY_PLANS.items()},
        "y_floor": floors,
        "pqi_weights": w,
        "rqi_k_ratio": RQI_K_RATIO,
        "unit": "month",
        "assumptions_text": (
            "① 基准值来自病害数据推算（derived），非实测评定；"
            "② 预测期内除所选方案外不再追加其他养护措施；"
            "③ 初值提升与年衰减系数为经验参数（不修复<经济型<性能型）；"
            "④ 曲线在下限（PCI 30 / RQI 20）截断，表示已进入结构性重建范畴，超出本模型边界；"
            "⑤ 气候/交通/材料差异未进入参数，可由地区参数包覆盖。"
        ),
        "note": "推算曲线，非实测；页面需标注模型版本与参数。",
    }
    if plan_code:
        out["plan_code"] = plan_code
        out["plan"] = plan_params(plan_code, params)
    if pci_base is not None:
        out["pci_base"] = round(float(pci_base or 0.0), 2)
    if rqi_base is not None:
        out["rqi_base"] = round(float(rqi_base or 0.0), 2)
    if horizon_months is not None:
        out["horizon_months"] = max(0, int(horizon_months or 0))
    if start_month:
        out["start_month"] = start_month
    return out
