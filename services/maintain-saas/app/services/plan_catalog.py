# -*- coding: utf-8 -*-
"""养护方案目录（经济型 / 性能型）+ 百米桩切分 + 造价组合（金额由程序算，不由 LLM 生成）。

设计要点
--------
1. **方案目录**先用模块内 JSON 常量（`CATALOG`），结构对齐将来的落库表（见实施文档 §3.2 的
   `plan_catalog` 表：plan_code / plan_name / plan_class / disease_code / level_min / level_max /
   item_nos / unit_cost_model / decay_profile），后续原样迁到 PG 即可，不改调用方代码。
2. **按 (病害类型 × 严重程度) 选方案**：每片切片先找「控制病害」（等级加权点数最多者），
   再按控制病害所属的**工艺族**与**最严重等级**命中方案档位。
   - 面层修补族（面积）：坑槽/沉陷/坑洞/车辙/龟裂/块状裂缝/松散/补丁/拥包/错台/啃边/盐蚀酥松…
     → 经济型=单层修补(B202-3-1)、性能型=双层修补(B202-3-2)；重级时分别升为双层/三层及多层
   - 基层病害族（面积）：沉陷/板底脱空/唧泥/突发塌陷/井周沉陷
     → 经济型=基层压浆补强(B202-7)、性能型=基层压浆补强+面层恢复(B202-7+B202-3-1)
   - 线状裂缝族（延米）：裂缝/自上而下裂缝
     → 经济型=开槽灌缝(B202-2-2)、性能型=开槽灌缝+改性沥青封缝(B202-2-2+B202-2-1)
3. **金额必须由程序计算**：单价一律从 `price.py` 的细目清单取（`PriceService.get(item_no)`），
   工程量由「点位当量 × 等级倍率」算出，`amount = Σ 单价 × 工程量`，全程无 LLM、无随机数。
4. **经济型 ≤ 性能型**（同一片、同一等级、同一工程量口径）由目录结构保证：
   性能型永远是「更贵的那一档细目」或「经济型细目 + 追加细目」。
   `validate_catalog()` 做自检，单测守卫。

★ 口径来源（2026-09 收敛）
-------------------------
方案目录（`CATALOG`）、病害码 → 工艺族（`DISEASE_GROUP`）、工程量模型
（`QTY_PER_POINT` / `QTY_UNIT` / `MIN_QTY` / `CONTROL_PRIORITY`）**只此一份**，
已迁入唯一权威模块 `app/services/disease_treatment.py`；本文件只做引用与"切片 → 取价"编排。
问答路径（`price.PriceService.estimate`）取的是**同一张档位表**（默认经济型档），
因此"同一条病害"在大屏与问答上不会再出现两套工艺口径。

百米桩切分口径
--------------
    切片数 N = max(1, ceil(路段桩号范围长度(m) / 100))
    切片 i 覆盖 [L0 + i·100, L0 + (i+1)·100)
    桩号里程回落到最后一个切片（避免恰好落在最右端点的点位被丢弃）
    —— 与实施文档验收口径「切片数 = ceil(路段长度/100)」一致。

已知简化（须在页面/文档如实标注）
----------------------------------
    · 每片的工程量只统计**该片控制病害**的点位，其余病害在方案说明里提示但不计价
      （多病害组合的成套方案属后续迭代）；
    · 点位 → 工程量的当量系数是经验值（`QTY_PER_POINT`），无实测面积字段可依据；
    · 若某片**无病害点位**，返回金额 0 + 「无需处置」，不虚构费用。
"""
from __future__ import annotations

import math

from app.services import decay
from app.services import disease_treatment as dt
from app.services import pavement_quality as pq
from app.services import price

PLAN_VERSION = "plan-v1.0"

#: 方案目录（JSON 常量，便于后续落库）——**唯一权威在 disease_treatment**，此处仅引用
CATALOG = dt.CATALOG

#: 病害码 → 工艺族（决定用哪一组方案档位）——唯一权威在 disease_treatment
DISEASE_GROUP = dt.DISEASE_GROUP
DEFAULT_GROUP = dt.DEFAULT_GROUP

#: 病害码 → 单点折算工程量（单位见 `QTY_UNIT`）；经验当量，无实测面积字段可依据
QTY_PER_POINT = dt.QTY_PER_POINT

#: 工程量单位（米制）；`m2` 与 `m` 由细目清单单位口径决定
QTY_UNIT = dt.QTY_UNIT
UNIT_CN = dt.UNIT_CN

#: 每片最小工程量（保证"有病害的片，金额一定 > 0"，避免出现 0 元方案）
MIN_QTY = dt.MIN_QTY

#: 控制病害判别权重（越大越"控制"本片的方案选择）
CONTROL_PRIORITY = dt.CONTROL_PRIORITY

#: 切片长度（百米桩）
SLICE_M = 100.0


# ============================== 取价 ==============================

def _price_of(item_no: str, price_svc=None) -> dict | None:
    svc = price_svc if price_svc is not None else price.price_service
    try:
        rec = svc.get(item_no)
    except Exception:  # noqa: BLE001
        rec = None
    return rec


def _norm_unit(u: str) -> str:
    m = {"m²": "m2", "m2": "m2", "m": "m", "m³": "m3", "m3": "m3"}
    return m.get(price._normalize_unit(u or ""), price._normalize_unit(u or ""))


# ============================== 方案选择 ==============================

def _level_of(point) -> int:
    try:
        lv = int(point.get("risk_level"))
    except (TypeError, ValueError, AttributeError):
        return 2
    return lv if lv in (1, 2, 3) else 2


def _code_of(point) -> str:
    if isinstance(point, dict):
        if point.get("disease_code"):
            return str(point["disease_code"])
        name = point.get("disease_name") or point.get("dname") or point.get("children_risk_type")
        if name:
            c, _ = pq.resolve_disease_code(name)
            return c or pq.UNCLASSIFIED_CODE
    return pq.UNCLASSIFIED_CODE


def group_of(code: str) -> str:
    """病害码 → 工艺族（委托唯一权威模块 disease_treatment）"""
    return dt.group_of(code)


def dominant_disease(points) -> dict:
    """控制病害：Σ 等级倍率 × 控制权重 最大者（并列时按权重/名称稳定排序）"""
    stat: dict[str, dict] = {}
    for pt in points or []:
        code = _code_of(pt)
        lv = _level_of(pt)
        s = stat.setdefault(code, {"code": code, "count": 0, "score": 0.0, "max_level": 1})
        s["count"] += 1
        s["score"] += float(pq.LEVEL_MULT.get(lv, 1.0)) * float(CONTROL_PRIORITY.get(code, 0.5))
        s["max_level"] = max(s["max_level"], lv)
    if not stat:
        return {}
    ranked = sorted(stat.values(),
                    key=lambda s: (-s["score"], -CONTROL_PRIORITY.get(s["code"], 0.5), s["code"]))
    top = dict(ranked[0])
    top["score"] = round(top["score"], 3)
    top["group"] = group_of(top["code"])
    top["qty_unit"] = QTY_UNIT.get(top["group"], "m2")
    return top


def select_plan(dominant_code: str, max_level: int, plan_class: str, price_svc=None) -> dict | None:
    """按 (控制病害工艺族 × 最严重等级 × 方案档) 命中方案目录。

    档位选择**委托唯一权威模块** `disease_treatment.tier_for`（问答路径用同一函数），
    本函数只在其上补「单价 / 名称 / 单位 / 衰减参数」，保证两条路径口径同源。
    """
    plan = dt.tier_for(dominant_code, max_level, plan_class)
    if not plan:
        return None
    plan.pop("level", None)          # 内部字段，不进入对外的方案结构
    plan.pop("qty_model", None)
    plan["decay_profile"] = decay.decay_profile(plan_class)
    plan["items"] = [dict(it, name=(_price_of(it["item_no"], price_svc) or {}).get("name", ""),
                          unit=(_price_of(it["item_no"], price_svc) or {}).get("unit", ""),
                          price=(_price_of(it["item_no"], price_svc) or {}).get("price"))
                     for it in plan["items"]]
    return plan


# ============================== 工程量与金额 ==============================

def compute_qty(points, dominant_code: str, unit: str, params: dict | None = None) -> dict:
    """按控制病害的点位折算工程量（等级加权）。

    qty = Σ_{该片属于控制病害的点} QTY_PER_POINT[code] × LEVEL_MULT[level]
    并施加最小工程量 `MIN_QTY`（有病害 → 工程量 > 0 → 金额 > 0）
    """
    qty = 0.0
    n = 0
    for pt in points or []:
        if _code_of(pt) != dominant_code:
            continue
        lv = _level_of(pt)
        qty += float(QTY_PER_POINT.get(dominant_code, 1.0)) * float(pq.LEVEL_MULT.get(lv, 1.0))
        n += 1
    floor = float((params or {}).get("min_qty", {}).get(unit, MIN_QTY.get(unit, 1.0)))
    applied = max(qty, floor) if n else 0.0
    return {"qty": round(applied, 3), "raw_qty": round(qty, 3), "n_points": n,
            "unit": unit, "min_qty_applied": bool(n and qty < floor),
            "min_qty": floor}


def plan_amount(plan: dict, qty: float, price_svc=None) -> dict:
    """金额 = Σ(细目单价 × 工程量 × qty_ratio)。**全部由程序计算**，无 LLM 参与。"""
    lines, total = [], 0.0
    for it in plan.get("items") or []:
        rec = _price_of(it["item_no"], price_svc) or {}
        unit_price = rec.get("price")
        ratio = float(it.get("qty_ratio", 1.0))
        q = float(qty) * ratio
        amt = float(unit_price) * q if unit_price is not None else 0.0
        total += amt
        lines.append({"item_no": it["item_no"], "item_name": rec.get("name") or it.get("name", ""),
                      "unit": rec.get("unit") or it.get("unit", ""),
                      "unit_price": unit_price, "qty": round(q, 3), "qty_ratio": ratio,
                      "amount": round(amt, 2) if unit_price is not None else None})
    return {"plan_code": plan.get("plan_code"), "plan_name": plan.get("plan_name"),
            "plan_class": plan.get("plan_class"), "unit": plan.get("unit"),
            "qty": round(float(qty), 3), "amount": round(total, 2),
            "amount_available": any(l["unit_price"] is not None for l in lines),
            "items": lines, "desc": plan.get("desc", ""),
            "decay_profile": plan.get("decay_profile")}


def plan_for_slice(points, price_svc=None, params: dict | None = None) -> dict:
    """一个切片的方案（经济型 + 性能型），纯函数。

    返回 {n_points, dominant, max_level, qty, plans:{economic,performance}, note}
    """
    dom = dominant_disease(points)
    if not dom:
        return {"n_points": 0, "dominant": {}, "max_level": None, "qty": {},
                "plans": {"economic": _empty_plan("economic"),
                          "performance": _empty_plan("performance")},
                "note": "本片无病害点位，无需处置（金额 0，不虚构费用）"}
    unit = dom["qty_unit"]
    qty_r = compute_qty(points, dom["code"], unit, params)
    # 性能型与经济型**工程量口径一致**（同一片、同一病害集合），差异只在工艺档位
    plans = {}
    for cls in ("economic", "performance"):
        pl = select_plan(dom["code"], dom["max_level"], cls, price_svc)
        plans[cls] = plan_amount(pl, qty_r["qty"], price_svc) if pl else _empty_plan(cls)
    return {"n_points": len(points or []), "dominant": dom, "max_level": dom["max_level"],
            "qty": qty_r, "plans": plans,
            "note": (f"本片控制病害为「{dom['code']}」，工程量按该病害点位折算（{UNIT_CN.get(unit, unit)}）；"
                     f"其余病害在方案说明中提示，不计入本片金额"
                     + ("（工程量已按最小工程量兜底，保证金额 > 0）"
                        if qty_r.get("min_qty_applied") else ""))}


def _empty_plan(cls: str) -> dict:
    return {"plan_code": f"none-{cls}", "plan_name": "无需处置（本片无病害记录）",
            "plan_class": cls, "unit": "", "qty": 0.0, "amount": 0.0,
            "amount_available": False, "items": [], "desc": "",
            "decay_profile": decay.decay_profile("none")}


# ============================== 百米桩切分 ==============================

def slice_count(length_m: float, slice_m: float = SLICE_M) -> int:
    """切片数 = max(1, ceil(长度/100))；长度 ≤ 0 时仍返回 1（单桩号路段）"""
    slice_m = float(slice_m or SLICE_M)
    return max(1, int(math.ceil(max(0.0, float(length_m or 0.0)) / slice_m)))


def slice_index(stake_m: float, start_m: float, n_slices: int, slice_m: float = SLICE_M) -> int:
    """桩号里程 → 切片下标（末端回落到最后一片，保证最右端点不被丢弃）"""
    slice_m = float(slice_m or SLICE_M)
    idx = int((float(stake_m) - float(start_m)) // slice_m)
    return max(0, min(int(n_slices) - 1, idx))


def build_slices(segment_id: str, points, start_m: float, length_m: float,
                 slice_m: float = SLICE_M, price_svc=None, params: dict | None = None) -> dict:
    """把路段的病害点位按 100 m 切片，逐片给经济型/性能型方案与金额。

    返回 {segment_id, slice_m, slice_count, start_m, end_m, slices:[...], amount_total:{...}}
    """
    n = slice_count(length_m, slice_m)
    buckets: list[list[dict]] = [[] for _ in range(n)]
    unplaced = 0
    for pt in points or []:
        info = pq.stake_mileage(pt.get("stake"))
        if info["start_m"] is None:
            unplaced += 1
            continue
        buckets[slice_index(info["start_m"], start_m, n, slice_m)].append(pt)

    slices, tot_e, tot_p, n_econ_gt_perf = [], 0.0, 0.0, 0
    for i, pts in enumerate(buckets):
        res = plan_for_slice(pts, price_svc, params)
        s0 = float(start_m) + i * float(slice_m)
        amt_e = (res["plans"]["economic"] or {}).get("amount") or 0.0
        amt_p = (res["plans"]["performance"] or {}).get("amount") or 0.0
        if amt_e > amt_p + 1e-6:
            n_econ_gt_perf += 1
        tot_e += float(amt_e)
        tot_p += float(amt_p)
        slices.append({
            "slice_id": f"{segment_id}#{i:04d}",
            "slice_index": i,
            "stake_start_m": round(s0, 2),
            "stake_end_m": round(s0 + float(slice_m), 2),
            "n_points": res["n_points"],
            "dominant_code": (res["dominant"] or {}).get("code", ""),
            "max_level": res["max_level"],
            "economic": res["plans"]["economic"],
            "performance": res["plans"]["performance"],
            "note": res["note"],
        })
    return {"segment_id": segment_id, "slice_m": float(slice_m), "slice_count": n,
            "start_m": round(float(start_m), 2), "end_m": round(float(start_m) + n * float(slice_m), 2),
            "slices": slices, "unplaced_points": unplaced,
            "amount_total": {"economic": round(tot_e, 2), "performance": round(tot_p, 2)},
            "plan_version": PLAN_VERSION,
            "note": "切片数 = ceil(路段桩号范围长度/100)；空片金额为 0（不虚构费用）",
            "economic_gt_performance_slices": n_econ_gt_perf}


def light_plan_list(built: dict, plan_class: str = "economic") -> list[dict]:
    """轻量列表：字段**仅** slice_id / plan_name / amount（实施文档 §3.1 口径）"""
    cls = plan_class if plan_class in ("economic", "performance") else "economic"
    return [{"slice_id": s["slice_id"],
             "plan_name": (s.get(cls) or {}).get("plan_name", ""),
             "amount": (s.get(cls) or {}).get("amount", 0.0)} for s in built.get("slices") or []]


# ============================== 自检 ==============================

def validate_catalog(price_svc=None, codes=None) -> dict:
    """目录自检：细目可解析、单位一致、经济型 ≤ 性能型。单测与启动自检共用。"""
    problems = []
    checked = 0
    for code in (codes or list(QTY_PER_POINT.keys())):
        for lv in (1, 2, 3):
            for cls in ("economic", "performance"):
                pl = select_plan(code, lv, cls, price_svc)
                checked += 1
                if not pl:
                    problems.append(f"{code}/L{lv}/{cls}: 未命中方案")
                    continue
                unit = pl["unit"]
                for it in pl["items"]:
                    if it.get("price") is None:
                        problems.append(f"{code}/L{lv}/{cls}: 细目 {it['item_no']} 无单价")
                    if _norm_unit(it.get("unit")) != _norm_unit({"m2": "m²", "m": "m"}.get(unit, unit)):
                        problems.append(f"{code}/L{lv}/{cls}: 细目 {it['item_no']} 单位 "
                                        f"{it.get('unit')} 与方案单位 {unit} 不一致")
            e = select_plan(code, lv, "economic", price_svc)
            p = select_plan(code, lv, "performance", price_svc)
            if e and p:
                # 单位造价比较（同一工程量口径下，经济型不得贵于性能型）
                se = sum((it.get("price") or 0.0) * float(it.get("qty_ratio", 1.0)) for it in e["items"])
                sp = sum((it.get("price") or 0.0) * float(it.get("qty_ratio", 1.0)) for it in p["items"])
                if se > sp + 1e-6:
                    problems.append(f"{code}/L{lv}: 经济型单位造价 {se} > 性能型 {sp}")
    return {"checked": checked, "problems": problems, "ok": not problems}


def catalog_json() -> dict:
    """目录快照（供接口/文档展示；结构对齐将来的 plan_catalog 表）"""
    return {"plan_version": PLAN_VERSION,
            "plans": [{k: v for k, v in c.items()} for c in CATALOG],
            "qty_per_point": dict(QTY_PER_POINT),
            "disease_group": dict(DISEASE_GROUP), "default_group": DEFAULT_GROUP,
            "min_qty": dict(MIN_QTY), "slice_m": SLICE_M}
