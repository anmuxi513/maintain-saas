# -*- coding: utf-8 -*-
"""证据强度评分：衡量速答的"已录入数据支撑度"，驱动档位（strong→程序化 / mid→短答 /
weak→全量 / zero→拒答引导）。

评分采用轻量可解释规则；权重集中在 EVIDENCE_CONFIG，可用 scripts/tune_evidence.py
在 golden 评测集上寻优后人工更新（保持确定性、可单测）。
"""
from app.services import disease_map

# 证据权重（寻优脚本输出建议值后可整体替换）
EVIDENCE_CONFIG = {
    "case_treatment_price": 0.55,   # 命中租户案例且处置方式+单价齐全
    "case_any": 0.35,               # 仅命中案例（缺处置或单价）
    "per_same_case": 0.08,          # 每条同病案例（封顶 3 条）
    "general_phrase": 0.40,         # 通用知识库有完整工艺句（程序化可用）
    "full_hit": 0.05,               # 规范全文命中
    "road_match": 0.05,             # 路面类型贴合
    "cap": 1.0,
}
# 档位阈值（strong ≥ strong_th；weak < weak_th；zero=无任何命中）
BAND_THRESHOLDS = {"strong": 0.60, "weak": 0.35}


def score(query: str, general: list, tenant_hits: list, full_hits: list,
          case=None, prog_ok: bool = False, via: str = "") -> dict:
    """返回 {score, band, basis[], same_n, case, breakdown}。
    band: strong | mid | weak | zero（zero=已录入资料中无任何相关命中）
    """
    w = EVIDENCE_CONFIG
    s = 0.0
    basis = []
    # breakdown 记录"信号"（0/1 或计数），供 tune_evidence 用不同权重重算 band
    bd = {"case_treatment_price": 0, "case_any": 0, "cases": 0, "general": 0, "full": 0, "road": 0}
    same_n = 0
    if tenant_hits:
        qdis = disease_map.resolve_query(query)
        qnames = {d["name"] for d in qdis}
        qwords = {d["word"] for d in qdis}
        if qdis:
            for h in tenant_hits[:15]:
                pl = h.get("payload") or {}
                text = h.get("text", "")
                code = str(pl.get("disease_code", "") or "")
                if code in {d["code"] for d in qdis} or any(n in text for n in qnames) \
                        or any(x in text for x in qwords):
                    same_n += 1
    same_n = min(same_n, 3)

    if case:
        if case.get("treatment") and case.get("unit_price"):
            s += w["case_treatment_price"]
            bd["case_treatment_price"] = 1
            basis.append(f"命中租户案例（{case['disease_name'] or '同病害'}"
                         f"{('·' + case['level']) if case.get('level') else ''}，含处置方式与单价）")
        else:
            s += w["case_any"]
            bd["case_any"] = 1
            basis.append("命中租户案例（缺处置方式或单价字段）")
        if case.get("road_type"):
            s += w["road_match"]
            bd["road"] = 1
    if same_n:
        s += same_n * w["per_same_case"]
        bd["cases"] = same_n
        basis.append(f"同病案例 {same_n} 条")
    # 通用知识库完整工艺句（程序化可用）视为强证据之一
    if prog_ok and via == "general" and any(h for h in general):
        s += w["general_phrase"]
        bd["general"] = 1
        basis.append("通用知识库命中完整工艺句")
    if full_hits:
        s += w["full_hit"]
        bd["full"] = 1
        basis.append("规范全文命中")

    s = round(min(s, w["cap"]), 2)
    if s == 0.0:
        band = "zero"
    elif s >= BAND_THRESHOLDS["strong"]:
        band = "strong"
    elif s < BAND_THRESHOLDS["weak"]:
        band = "weak"
    else:
        band = "mid"
    return {"score": s, "band": band, "basis": basis, "same_n": same_n,
            "case": case, "breakdown": bd}
