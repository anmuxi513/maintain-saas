# -*- coding: utf-8 -*-
"""输出红线校验器（v3 §五 自检中可程序判定的部分 + §5.3 渲染红线）

用途：① 运行时自检（结果写入 payload._redlines，不阻断返回）；② 验收脚本直接断言。
每条红线都有稳定 id（R1~R11），便于在需求/验收报告里对齐。
"""
from __future__ import annotations

EXTRA_FORBIDDEN = ("确定是", "可以断定", "必然是", "肯定是", "一定是", "毫无疑问", "确诊为")
DIRECTIONS = ("加剧", "减缓", "无显著影响", "数据不足", "无")


def _walk_strings(x, out: list[str]):
    if isinstance(x, str):
        out.append(x)
    elif isinstance(x, dict):
        for v in x.values():
            _walk_strings(v, out)
    elif isinstance(x, list):
        for v in x:
            _walk_strings(v, out)


def _txt(payload: dict) -> str:
    out: list[str] = []
    _walk_strings(payload, out)
    return "\n".join(out)


def check(payload: dict) -> list[dict]:
    """返回红线违例列表：[{id, rule, severity, detail}]"""
    v: list[dict] = []

    def add(rid, rule, detail, severity="error"):
        v.append({"id": rid, "rule": rule, "severity": severity, "detail": detail})

    rp = payload.get("region_profile") or {}
    vis = payload.get("visualization") or {}
    radar = vis.get("radar") or {}
    bars = vis.get("confidence_bars") or {}
    caption = vis.get("caption") or {}

    # R1 区域判定不可跳过、必须数据驱动
    if not rp:
        add("R1", "必须先完成区域判定", "缺少 region_profile")
    else:
        if not (rp.get("determination_inputs") or {}):
            add("R1", "区域判定须回显判定依据", "region_profile.determination_inputs 为空")
        if not rp.get("analysis_paradigm"):
            add("R1", "区域判定须给出分析范式", "analysis_paradigm 缺失")
        if not rp.get("climate_type"):
            add("R1", "区域判定须给出气候类型", "climate_type 缺失")

    # R2 缺数据维度置 null 留缺口，不得补 0
    values = ((radar.get("series") or [{}])[0] or {}).get("value") or []
    names = [i.get("name") for i in (radar.get("indicator") or [])]
    null_dims = set(radar.get("null_dims") or [])
    for i, val in enumerate(values):
        nm = names[i] if i < len(names) else f"轴{i}"
        if val is None and nm not in null_dims:
            add("R2", "缺失维度须置 null 并在 null_dims 列出", f"『{nm}』为 null 但未登记 null_dims")
        if val == 0 and nm in null_dims:
            add("R2", "缺失维度不得补 0", f"『{nm}』在 null_dims 中却取了 0 分")
    if len(values) != len(names):
        add("R2", "雷达图 indicator 与 series 长度须一致", f"{len(names)} vs {len(values)}")

    # R3 无法判断不得画成 0 分
    for s in bars.get("series") or []:
        lvl, conf = s.get("level"), s.get("confidence")
        if lvl in ("无法判断", "已排除") and conf is not None:
            add("R3", "『无法判断/已排除』的 confidence 必须为 null", f"『{s.get('cause')}』 confidence={conf}")
        if lvl not in ("无法判断", "已排除") and conf is None:
            add("R3", "有等级判断的成因必须有分值", f"『{s.get('cause')}』 confidence=None")

    # R4 已排除方向须同图列出
    if payload.get("excluded_causes") and not any((s or {}).get("excluded") for s in bars.get("series") or []):
        add("R4", "已排除方向必须同图列出", "excluded_causes 非空但条形图无 excluded 条目")
    for s in bars.get("series") or []:
        if s.get("excluded") and not (s.get("evidence_tags") or []):
            add("R4", "已排除方向须给出排除依据", f"『{s.get('cause')}』无依据")

    # R5 只出两张图，禁热力图
    forbidden = set(vis.get("forbidden_charts") or ["heatmap"])
    for f in forbidden:
        if f in payload:
            add("R5", "不得输出禁止的图种", f"payload 中出现 {f}")

    # R6 图注五要素缺一不得出图
    for key in ("value_basis", "region", "sample_size", "analysis_unit", "missing_note"):
        if not (caption.get(key) or "").strip():
            add("R6", "图注五要素缺一不得出图", f"caption.{key} 为空")

    # R7 节假日效应方向不得预设为加剧
    ha = payload.get("holiday_analysis")
    if isinstance(ha, dict):
        d = ha.get("effect_direction")
        if d not in DIRECTIONS:
            add("R7", "节假日效应方向取值非法", f"effect_direction={d}（允许：{'/'.join(DIRECTIONS)}）")
        elif d not in ("无", "数据不足") and not (ha.get("evidence") or "").strip():
            add("R7", "给出方向必须有依据", "effect_direction 有结论但 evidence 为空")
        if d in ("加剧", "减缓") and not (ha.get("collinearity_control") or "").strip():
            add("R7", "须说明共线性控制方式", "给出方向但未说明如何控制季节/天气共线性")

    # R8 不得跨区域套用（地区包与气候类型必须匹配）
    pkgs = rp.get("region_pack_ids") or []
    for rej in rp.get("packs_rejected") or []:
        if "forbidden_when" in str(rej.get("reason", "")):
            add("R8", "区域包不得跨区套用", f"{rej.get('pack')}：{rej.get('reason')}", severity="warn")
    if rp and not pkgs:
        add("R8", "须标明本次生效的区域包", "region_pack_ids 为空（仅内核判据）", severity="warn")

    # R9 置信度=高 必须 ≥2 类证据
    for h in payload.get("cause_hypotheses") or []:
        if h.get("confidence") == "高" and len(set(h.get("evidence_tags") or [])) < 2:
            add("R9", "『高』必须至少两类证据标签", f"『{h.get('cause')}』证据标签={h.get('evidence_tags')}")

    # R10 禁确定性措辞
    txt = _txt(payload)
    hit = sorted({w for w in EXTRA_FORBIDDEN if w in txt})
    if hit:
        add("R10", "禁用确定性措辞", f"命中：{'、'.join(hit)}")

    # R11 突发塌陷必须区分岩溶与采空
    morphs = ((payload.get("disease_summary") or {}).get("main_types") or [])
    involves_collapse = any("塌陷" in str(m) for m in morphs) or "塌陷" in txt
    if involves_collapse:
        methods = " ".join(str(s.get("method", "")) + str(s.get("target", ""))
                           for s in (payload.get("verification_suggestions") or []))
        lacks = [k for k in ("岩溶", "采矿") if k not in methods and k not in txt]
        if lacks:
            add("R11", "塌陷类结论须同时核对岩溶资料与采矿档案", f"未见：{'、'.join(lacks)}", severity="warn")

    return v


def summary(violations: list[dict]) -> dict:
    errs = [x for x in violations if x["severity"] == "error"]
    warns = [x for x in violations if x["severity"] != "error"]
    return {"errors": len(errs), "warnings": len(warns),
            "ids": sorted({x["id"] for x in violations}),
            "detail": violations}
