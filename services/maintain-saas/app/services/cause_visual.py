# -*- coding: utf-8 -*-
"""可视化计算（v3 §5.3 · 内核能力）

两张图的数据**全部由程序计算**（不由 LLM 生成），保证同一份输入两次分析的分值完全一致：

  · 雷达图：各变量显著度（默认口径 B = 统计显著性 ×0.4 + 滞后吻合度 ×0.3 + 机理吻合度 ×0.3）
  · 置信度条形图：成因假设排序 / 等级 / 分值 / 证据标签 + **已排除方向同图列出**

红线（内核 visualization.json 固定，地区包不得修改）：
  R2 缺数据的维度置 null（图形留缺口），**不得补 0**；
  R3 level=无法判断 → confidence 置 null（虚线空框），**不得画成 0 长条**；
  R4 已排除方向必须同图列出；R5 只出两张图（禁热力图）；R6 图注五要素缺一不出图；
  R9 置信度=高 必须 ≥2 类证据标签。
"""
from __future__ import annotations

from app.services import cause_pack

LEVEL_ORDER = {"无法判断": 0, "低": 1, "中": 2, "高": 3}


# ---------------------------------------------------------------- 雷达图

def _axis_availability(axis: dict, data_availability: dict, metrics: dict, region: dict) -> bool:
    keys = axis.get("data_keys") or []
    if not keys:
        return True
    da = data_availability or {}
    for k in keys:
        if da.get(k):
            return True
    # 指标级兜底（昼夜温差/湿度/风沙/地质可由区域指标或地区包提供）
    metric_map = {"diurnal_range": "mean_diurnal_range_c", "humidity": "annual_humidity_pct",
                  "wind_sand": "wind_sand_days", "geology": "soil_salt_pct"}
    for k in keys:
        mk = metric_map.get(k)
        if mk and metrics.get(mk) is not None:
            return True
    if "geology" in keys and (region.get("overlay_features") or region.get("geology_notes")):
        return True
    return False


def _significance(feat: dict, axis: dict, var_rules: dict) -> float | None:
    """统计显著性：该轴映射变量中显著且非伪相关的最大 |r|（0.5 记满分）"""
    lag = feat.get("lag_scan") or {}
    vars_of_axis: list[str] = []
    for vid, rule in (var_rules or {}).items():
        if rule.get("axis") == axis.get("id"):
            vars_of_axis.append(vid)
    if not vars_of_axis:
        return None
    rs = []
    for vid, v in lag.items():
        if vid in vars_of_axis and v.get("significant") and not v.get("pseudo_corr"):
            rs.append(abs(float(v.get("peak_lag_r") or 0)))
    if not rs:
        return 0.0
    return round(min(1.0, max(rs) / 0.5), 3)


def _lag_fit(feat: dict, axis: dict, var_rules: dict) -> float:
    """滞后吻合度：峰值滞后是否落在该轴预期窗口内"""
    lag = feat.get("lag_scan") or {}
    windows = []
    for vid, rule in (var_rules or {}).items():
        if rule.get("axis") == axis.get("id") and rule.get("expected_lag_days"):
            windows.append(rule["expected_lag_days"])
    if not windows:
        return 0.0
    best = 0.0
    for vid, v in lag.items():
        rule = (var_rules or {}).get(vid) or {}
        if rule.get("axis") != axis.get("id") or not v.get("significant") or v.get("pseudo_corr"):
            continue
        win = rule.get("expected_lag_days") or []
        d = v.get("peak_lag_days")
        if d is None or len(win) < 2:
            continue
        best = max(best, 1.0 if float(win[0]) <= float(d) <= float(win[1]) else 0.3)
    return round(best, 3)


def _mech_fit(feat: dict, axis: dict, matrix: dict, scale: dict) -> float:
    """机理吻合度：本段主控形态在该轴上的判据强度（按点数加权）"""
    cells_all = (matrix or {}).get("cells") or {}
    by_morph = (feat.get("disease") or {}).get("by_morph") or {}
    if not cells_all or not by_morph:
        return 0.0
    total = sum(float(v) for v in by_morph.values()) or 1.0
    acc = 0.0
    for morph, cnt in by_morph.items():
        strength = ((cells_all.get(morph) or {}).get(axis.get("id")))
        if strength is None:
            continue
        acc += float(scale.get(strength, 0.0)) * (float(cnt) / total)
    return round(min(1.0, acc), 3)


def build_radar(feat: dict, region: dict, merged: dict, packs: list[cause_pack.Pack]) -> dict:
    """雷达图数据（口径 B）"""
    kernel = next((p for p in packs if p.kind == "kernel"), packs[0] if packs else None)
    vis = (kernel.doc("visualization") if kernel else {}) or {}
    var_rules = ((kernel.doc("variable_rules") if kernel else {}) or {}).get("variables") or {}
    matrix = (kernel.doc("variable_rules") if kernel else {}) or {}
    matrix = {"cells": dict(matrix.get("matrix", {}).get("cells") or {})}
    # 地区包矩阵格子级 patch 覆盖
    for morph, cells in (merged.get("matrix_patch") or {}).items():
        matrix["cells"].setdefault(morph, {}).update(cells)
    scale = ((kernel.doc("variable_rules") if kernel else {}) or {}).get("strength_scale") or {}
    basis = vis.get("value_basis", {}).get("B", {})
    w_sig, w_lag, w_mech = 0.4, 0.3, 0.3

    allowed = set((merged.get("paradigm_axes") or {}).get(region.get("paradigm_id") or "", []) or [])
    if not allowed:
        # 从内核 paradigm 定义取适用轴
        regions_doc = (kernel.doc("regions") if kernel else {}) or {}
        pdef = (regions_doc.get("paradigms") or {}).get(region.get("paradigm_id") or "", {})
        allowed = set(pdef.get("required_axes") or [])
    indicator, values, null_dims, detail = [], [], [], []
    da = feat.get("data_availability") or {}
    metrics = region.get("determination_inputs") or {}

    for axis in vis.get("radar", {}).get("axes") or []:
        if allowed and axis["id"] not in allowed:
            continue                                  # 不适用维度：从图中删除（不是置 0）
        indicator.append({"name": axis["name"], "max": 1})
        if not _axis_availability(axis, da, metrics, region):
            values.append(None)                       # R2：缺数据留缺口
            null_dims.append(axis["name"])
            detail.append({"axis": axis["name"], "value": None, "reason": "该维度无数据，未参与分析"})
            continue
        if axis["id"] == "geology":
            sig = 1.0 if region.get("overlay_features") else 0.0
            lagf = 1.0 if region.get("overlay_features") else 0.0
        else:
            sig = _significance(feat, axis, var_rules)
            lagf = _lag_fit(feat, axis, var_rules)
            sig = 0.0 if sig is None else sig
        mech = _mech_fit(feat, axis, matrix, scale)
        val = round(w_sig * sig + w_lag * lagf + w_mech * mech, 3)
        values.append(val)
        detail.append({"axis": axis["name"], "value": val,
                       "significance": sig, "lag_fit": lagf, "mech_fit": mech})

    return {
        "chart_type": "radar",
        "value_basis": "B综合显著度评分",
        "formula": basis.get("formula", "统计显著性 ×0.4 + 滞后吻合度 ×0.3 + 机理吻合度 ×0.3"),
        "indicator": indicator,
        "series": [{"name": f"{feat.get('segment_id')} 变量显著度", "value": values}],
        "null_dims": null_dims,
        "detail": detail,
        "note": "缺失维度按 null 处理并留缺口（不得补 0）；不适用维度已从图中删除",
    }


# ---------------------------------------------------------------- 置信度条形图

def _program_tags(feat: dict, region: dict, tag_defs: dict) -> list[str]:
    """LLM 未给证据标签时，用程序证据兜底（保守取用）"""
    d = feat.get("disease") or {}
    tq = feat.get("time_quality") or {}
    tags = []
    if d.get("by_morph"):
        tags.append(tag_defs.get("morph", "病害形态"))
    sig_vars = [k for k, v in (feat.get("lag_scan") or {}).items()
                if v.get("significant") and not v.get("pseudo_corr")]
    if sig_vars and tq.get("verdict") != "batch":
        tags.append(tag_defs.get("temporal", "时间响应"))
        if any(k.startswith("rain") for k in sig_vars):
            tags.append(tag_defs.get("rain_lag", "降雨滞后"))
    if (feat.get("maintenance") or {}).get("has_maintenance_history"):
        tags.append(tag_defs.get("maintenance", "养护记录"))
    if region.get("overlay_features"):
        tags.append(tag_defs.get("geology", "地质资料"))
    return tags


def build_confidence_bars(payload: dict, feat: dict, region: dict,
                          levels: dict, packs: list[cause_pack.Pack]) -> dict:
    """置信度条形图数据（含已排除方向）"""
    kernel = next((p for p in packs if p.kind == "kernel"), packs[0] if packs else None)
    conf_doc = (kernel.doc("confidence") if kernel else {}) or {}
    vis = (kernel.doc("visualization") if kernel else {}) or {}
    rule = conf_doc.get("score_rule") or {}
    base = rule.get("base") or {"高": 0.8, "中": 0.6, "低": 0.4}
    per_tag = float(rule.get("per_tag") or 0.05)
    cap = float(rule.get("cap") or 0.95)
    tag_defs = {t["id"]: t["name"] for t in (conf_doc.get("evidence_tags") or [])}
    program_tags = _program_tags(feat, region, tag_defs)
    allowed_tags = set(tag_defs.values())

    series = []
    for h in payload.get("cause_hypotheses") or []:
        lvl = str(h.get("confidence") or "低")
        tags = [t for t in (h.get("evidence_tags") or []) if t]
        if not tags:
            # 形态证据对所有成因都成立，其余按程序证据补齐，最多 2 条，避免虚高
            tags = program_tags[:2] if program_tags else ["病害形态"]
        # R9：『高』必须 ≥2 类证据；不足则按程序证据下调等级（不虚报）
        if lvl == "高" and len(set(tags)) < 2:
            lvl = "中"
        score = None if lvl == "无法判断" else round(min(cap, base.get(lvl, 0.4) + per_tag * len(set(tags))), 3)
        series.append({
            "cause": h.get("cause") or "",
            "category": h.get("category") or "",
            "confidence": score,                      # R3：无法判断 → null
            "level": lvl,
            "evidence_tags": tags,
            "excluded": False,
        })
    series.sort(key=lambda s: (-(s["confidence"] if s["confidence"] is not None else -1),
                               -LEVEL_ORDER.get(s["level"], 0)))

    excluded = [{
        "cause": x.get("cause") or "",
        "category": "",
        "confidence": None,
        "level": "已排除",
        "evidence_tags": [x.get("reason") or "排除依据未给出"],
        "excluded": True,
    } for x in (payload.get("excluded_causes") or [])]
    series += excluded                                  # R4：已排除方向同图列出

    return {
        "chart_type": "bar",
        "orientation": "horizontal",
        "sort": vis.get("confidence_bars", {}).get("sort", "按分值降序；无法判断置末尾"),
        "series": series,
        "level_colors": vis.get("confidence_bars", {}).get("level_colors") or {},
        "render_rules": vis.get("render_rules") or [],
        "score_rule": f"等级基线（高{base.get('高')}/中{base.get('中')}/低{base.get('低')}）+ 每类证据 +{per_tag}，上限 {cap}",
        "evidence_tag_vocabulary": sorted(allowed_tags),
    }


# ---------------------------------------------------------------- 组装

def build_visualization(payload: dict, feat: dict, region: dict, merged: dict,
                        levels: dict, packs: list[cause_pack.Pack]) -> dict:
    """visualization 字段（两张图 + 图注）"""
    kernel = next((p for p in packs if p.kind == "kernel"), packs[0] if packs else None)
    vis = (kernel.doc("visualization") if kernel else {}) or {}
    radar = build_radar(feat, region, merged, packs)
    bars = build_confidence_bars(payload, feat, region, levels, packs)

    d = feat.get("disease") or {}
    w = feat.get("window") or {}
    au = feat.get("analysis_unit") or {}
    # 分析单元口径（第 2 条）：区段模式文案保持原样；单点模式写明"单条病害（含所属区段上下文）"
    au_text = (f"{au.get('label')} {feat.get('segment_id')}" if au.get("mode") == "risk"
               else f"路段聚合单元 {feat.get('segment_id')}")
    missing = [f"{x}（雷达图留缺口）" for x in radar["null_dims"]] + list(region.get("data_missing") or [])
    caption = {
        "value_basis": f"雷达图 = {radar['value_basis']}（{radar['formula']}）；"
                       f"置信度条形图 = {bars['score_rule']}",
        "region": f"{region.get('climate_type')}"
                  + (f" + {'、'.join(region.get('overlay_features') or [])}" if region.get("overlay_features") else "")
                  + f"；加载知识包：{region.get('region_package')}",
        "sample_size": f"{w.get('start')} ~ {w.get('end')}（{w.get('days')} 天，有记录 {w.get('active_days')} 天），"
                       f"病害点 {d.get('total')} 个；气象数据源 {((feat.get('weather_context') or {}).get('data_source'))}",
        "analysis_unit": au_text,
        "missing_note": "；".join(missing) if missing else "无缺失维度",
    }
    return {
        "radar": radar,
        "confidence_bars": bars,
        "caption": caption,
        "color_scheme": vis.get("color_scheme", ""),
        "render_hint": vis.get("render_hint", "echarts"),
        "charts_allowed": vis.get("charts") or ["radar", "confidence_bars"],
        "forbidden_charts": vis.get("forbidden_charts") or ["heatmap"],
        "redlines": [r.get("rule") for r in (vis.get("redlines") or [])],
    }
