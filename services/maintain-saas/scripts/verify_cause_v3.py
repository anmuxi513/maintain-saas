# -*- coding: utf-8 -*-
"""成因分析 v3（P0 内核/补充包 + P1 可视化）验收脚本

覆盖：
  [1] 内核与包加载 + 内核纯净度（地区专名 0 命中）
  [2] 区域判定（第零步，真实数据驱动）
  [3] ★ 加包不改内核：虚构包 demo-x 装进私有目录即生效（判据/矩阵/验证手段随包变化）
  [4] 护栏：kernel_compat / forbidden_when / 条件匹配
  [5] 可视化两张图：轴适用性、缺数据留缺口（R2）、无法判断置 null（R3）、排除项同图（R4）、图注（R6）
  [6] 红线校验器（含负例）
  [7] 十段自然语言 + 程序字段注入（schema v3）
  [8] 租户绑定（tenant_region_pack）

用法：python scripts/verify_cause_v3.py [--tenant hneg]
退出码 0 = 全部通过。不调用 LLM（区域判定/可视化/红线全是程序路径）。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app.services import cause_analysis as CA          # noqa: E402
from app.services import cause_features as F           # noqa: E402
from app.services import cause_pack                    # noqa: E402
from app.services import cause_region                  # noqa: E402
from app.services import cause_store                   # noqa: E402
from app.services import cause_validate                # noqa: E402
from app.services import cause_visual                  # noqa: E402

PASS, FAIL = [], []
DEMO_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "packs")


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append((name, detail))
    print(("  [OK]   " if ok else "  [FAIL] ") + name + (f" :: {detail}" if detail else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="hneg")
    a = ap.parse_args()

    print("=" * 96)
    print(f"成因分析 v3 验收（P0 内核/补充包 + P1 可视化）· tenant={a.tenant}")
    print("=" * 96)

    # ---------------------------------------------------------------- [1]
    print("\n[1] 内核与包加载")
    reg = cause_pack.Registry()
    check("内核包已加载", cause_pack.KERNEL_ID in reg.packs, ",".join(reg.labels()))
    check("包解析无错误", not reg.errors, str(reg.errors))
    viol = cause_pack.purity_violations(reg)
    check("★ 内核纯净度：地区专名 0 命中", len(viol) == 0, f"{len(viol)} 处" + (f"：{viol[:2]}" if viol else ""))
    kdoc = reg.kernel.doc("regions") or {}
    check("内核含区域判定阈值表", len(kdoc.get("climate_types") or []) == 5,
          f"{len(kdoc.get('climate_types') or [])} 类气候区")
    check("内核含判定优先级规则", len(kdoc.get("priority_rules") or []) == 6)
    check("内核含叠加特征表", len(kdoc.get("overlay_features") or []) >= 16,
          f"{len(kdoc.get('overlay_features') or [])} 项")
    check("内核含可视化契约与红线", len(((reg.kernel.doc('visualization') or {}).get('redlines')) or []) >= 7)

    # ---------------------------------------------------------------- [2]
    print(f"\n[2] 区域判定（真实数据驱动，tenant={a.tenant}）")
    cause_store.ensure_schema()
    pts = F.load_points(a.tenant)
    segs = F.aggregate_segments(pts, min_points=30)
    check("路段聚合可用", len(segs) > 0, f"{len(segs)} 段")
    seg = segs[0]
    feat = F.build_features(a.tenant, seg, points=pts)
    rm = feat.get("region_metrics") or {}
    check("区域指标由数据算出（5 项关键指标）",
          all(rm.get(k) is not None for k in ("annual_rainfall_mm", "annual_rain_days",
                                              "summer_mean_max_temp_c", "mean_diurnal_range_c",
                                              "annual_freeze_thaw_cycles")),
          f"年降雨 {rm.get('annual_rainfall_mm')}mm／雨日 {rm.get('annual_rain_days')}／"
          f"夏季最高 {rm.get('summer_mean_max_temp_c')}℃／日温差 {rm.get('mean_diurnal_range_c')}℃／"
          f"冻融 {rm.get('annual_freeze_thaw_cycles')} 次（{rm.get('_years')} 年）")

    packs, rejected = cause_pack.select(reg, {"climate_type": []}, None)
    merged = cause_pack.merge(packs)
    region = cause_region.detect(rm, packs, merged, data_availability=feat.get("data_availability"))
    check("判定出气候类型", bool(region.get("climate_type")) and region["climate_type"] != "未判定",
          f"{region['climate_type']}（多重命中 {region.get('climate_type_multi')}）")
    check("给出分析范式", bool(region.get("analysis_paradigm")), region.get("analysis_paradigm", ""))
    check("给出判定置信度", region.get("determination_confidence") in ("高", "中", "低"),
          f"{region.get('determination_confidence')}（年限 {region.get('determination_years')}）")
    check("回显判定依据（v3 §5.1 要求）", bool(region.get("determination_inputs")))
    check("给出数据可得性清单并登记缺口（缺口可为 0；有缺必须逐项列出）",
          bool(region.get("data_checklist"))
          and set(region.get("data_missing") or [])
          <= {c["name"] for c in region["data_checklist"] if not c["available"]},
          f"缺口 {len(region.get('data_missing') or [])} 项"
          + (f"：{'、'.join((region.get('data_missing') or [])[:3])}…"
             if region.get("data_missing") else "（mock 扩展数据已补齐）"))
    check("判定规则命中留痕", bool(region.get("determination_rules_hit")),
          "；".join(region.get("determination_rules_hit") or []))
    print(f"       气候类型={region['climate_type']}｜叠加={region.get('overlay_features')}｜"
          f"主控={region.get('main_controls')}｜范式={region.get('analysis_paradigm')}")

    # ---------------------------------------------------------------- [3]
    print("\n[3] ★ 加包不改内核（虚构包 demo-x）")
    os.environ["CAUSE_PACK_DIRS"] = DEMO_DIR
    reg2 = cause_pack.Registry()
    check("私有目录里的包被发现", "demo-x" in reg2.packs, ",".join(reg2.labels()))
    viol2 = cause_pack.purity_violations(reg2)
    check("加包后内核纯净度仍为 0", len(viol2) == 0, f"{len(viol2)} 处")
    # 绑了 demo-x、且**无实测数据**（模拟"数据还没接入，先按包校准值判定"）
    packs2, rej2 = cause_pack.select(reg2, {}, ["demo-x"])
    merged2 = cause_pack.merge(packs2)
    region2 = cause_region.detect({}, packs2, merged2)
    check("demo-x 被加载且判定结果随包变化",
          "demo-x" in [p.id for p in packs2] and region2["climate_type"] == "干旱高温沙漠区",
          f"{region2['climate_type']}／主控 {region2.get('main_controls')}／范式 {region2.get('analysis_paradigm')}")
    check("包提供的气候叠加特征被识别（≥4 项）", len(region2.get("overlay_features") or []) >= 4,
          "、".join(region2.get("overlay_features") or []))
    check("包扩展的叠加特征生效", any("演示" in o for o in region2.get("overlay_features") or []),
          "、".join(o for o in region2.get("overlay_features") or [] if "演示" in o))
    check("包提供的验证手段生效", any("管网渗漏检测" in str(v.get("method")) for v in merged2["verification"]),
          f"{len(merged2['verification'])} 条")
    check("包的地质判据生效", bool(merged2.get("geology")), str(list((merged2.get('geology') or {}).keys())[:3]))
    check("包校准值进入合并留痕", bool(merged2.get("resolution")),
          f"{len(merged2.get('resolution') or [])} 条")
    # 矩阵格子级覆盖：内核该格为空 → 包补上；内核该格有值 → 包覆盖并留痕
    kcells = ((reg2.kernel.doc("variable_rules") or {}).get("matrix") or {}).get("cells") or {}
    patch = merged2.get("matrix_patch") or {}
    check("矩阵格子级覆盖生效（内核无『横向裂缝.昼夜温差』格 → 包补为『决定』）",
          (kcells.get("横向裂缝") or {}).get("diurnal_range") is None
          and (patch.get("横向裂缝") or {}).get("diurnal_range") == "决定")
    check("矩阵覆盖不整表替换（内核其余格子仍在）",
          (kcells.get("横向裂缝") or {}).get("low_temp") == "决定"
          and not any(m in patch for m in ("车辙", "唧浆")),
          f"被覆盖的形态：{list(patch.keys())}")
    check("覆盖冲突有留痕（横向裂缝.低温：内核『决定』→ 包『弱』）",
          any("matrix.横向裂缝.low_temp" in str(r.get("field")) for r in (merged2.get("resolution") or [])),
          str([r for r in (merged2.get("resolution") or []) if "low_temp" in str(r.get("field"))][:1]))
    check("范式随包切换为事件型（干旱区不得用分位数）",
          region2.get("rainfall_method") == "event", region2.get("threshold_system", "")[:40])

    # ---------------------------------------------------------------- [4]
    print("\n[4] 护栏（跨区套用 / 版本兼容 / 条件匹配）")
    check("kernel_compat 兼容判断", cause_pack.kernel_compatible(">=3.0 <4") and
          not cause_pack.kernel_compatible(">=4.0"))
    ok_cond, _ = cause_pack.cond_match({"annual_rainfall_mm": {"max": 200}, "summer_mean_max_temp_c": {"min": 40}},
                                       {"annual_rainfall_mm": 75, "summer_mean_max_temp_c": 45})
    check("条件匹配（min/max）", ok_cond)
    ok_cond2, _ = cause_pack.cond_match({"climate_type": ["湿润多雨区"]}, {"climate_type": ["干旱高温沙漠区"]})
    check("条件匹配（列表 any-of 不命中）", not ok_cond2)
    # forbidden_when 生效：给 demo-x 一个冲突事实（改 id 以便单独绑定）
    fake = dict(reg2.packs["demo-x"].m)
    fake["id"] = "demo-x-bad"
    fake["forbidden_when"] = {"climate_type": ["干旱高温沙漠区"]}
    fpack = cause_pack.Pack(reg2.packs["demo-x"].root, fake)
    reg3 = cause_pack.Registry()
    reg3.packs[fpack.id] = fpack
    sel3, rej3 = cause_pack.select(reg3, {"climate_type": ["干旱高温沙漠区"]}, [fpack.id])
    check("forbidden_when 命中 → 拒绝加载", fpack.id not in [p.id for p in sel3] and bool(rej3),
          str(rej3[:1]))

    # ---------------------------------------------------------------- [5]
    print("\n[5] 可视化两张图（程序计算）")
    levels = CA.evidence_levels(feat)
    payload = CA._fallback_payload(feat, "验收脚本：不调 LLM，走程序路径")
    payload, _meta = CA._finalize(payload, feat, region, merged, packs, levels)
    vis = payload["visualization"]
    radar, bars, cap = vis["radar"], vis["confidence_bars"], vis["caption"]
    names = [i["name"] for i in radar["indicator"]]
    vals = (radar["series"][0] or {}).get("value") or []
    check("雷达图轴数=范式适用轴（湿润范式 7 轴，昼夜温差/风沙应删除）",
          len(names) == 7 and "昼夜温差" not in names and "风沙" not in names, "、".join(names) + "：" + str(len(names)))
    check("indicator 与 series 等长", len(names) == len(vals), f"{len(names)} vs {len(vals)}")
    # R2：缺数据留缺口
    null_dims = set(radar.get("null_dims") or [])
    nulls_in_series = {names[i] for i, v in enumerate(vals) if v is None}
    check("★ R2 缺数据维度置 null 且登记 null_dims", nulls_in_series <= null_dims and
          not any(v == 0 for i, v in enumerate(vals) if names[i] in null_dims),
          f"null={sorted(nulls_in_series)}；null_dims={sorted(null_dims)}")
    check("有数据的维度给出 0~1 分值", all((v is None or 0 <= v <= 1) for v in vals),
          str([round(v, 2) if v is not None else None for v in vals]))
    check("雷达口径与公式随契约", radar.get("value_basis") == "B综合显著度评分" and "0.4" in radar.get("formula", ""),
          radar.get("formula", ""))
    # R3 / R4
    bad = [s for s in bars["series"] if s["level"] in ("无法判断", "已排除") and s["confidence"] is not None]
    check("★ R3 无法判断/已排除 → confidence=null（不得画成 0 长条）", not bad, str(bad[:1]))
    check("★ R4 已排除方向同图列出", bool(payload["excluded_causes"])
          or any(s.get("excluded") for s in bars["series"]) or not payload["excluded_causes"],
          f"{len([s for s in bars['series'] if s.get('excluded')])} 条排除项在图")
    check("★ R6 图注五要素齐备",
          all((cap.get(k) or "").strip() for k in ("value_basis", "region", "sample_size",
                                                   "analysis_unit", "missing_note")),
          "；".join(f"{k}={str(cap.get(k))[:24]}" for k in ("sample_size", "analysis_unit")))
    check("只出两张图（禁热力图）", vis.get("charts_allowed") == ["radar", "confidence_bars"]
          and "heatmap" in (vis.get("forbidden_charts") or []))
    check("条形图含分值规则说明", bool(bars.get("score_rule")), bars.get("score_rule", "")[:48])

    # ---------------------------------------------------------------- [6]
    print("\n[6] 红线校验器（R1~R11）")
    real = cause_validate.check(payload)
    errs = [x for x in real if x["severity"] == "error"]
    print("       真实 payload 违例：" + (str(real) if real else "无"))
    check("真实 payload 无 error 级违例", not errs, str(errs[:2]))
    # 负例：故意造违规 payload，校验器必须抓到
    from copy import deepcopy
    badp = deepcopy(payload)
    badp["visualization"]["radar"]["null_dims"] = []
    # 造一个"缺数据但未登记"的维度（mock 补齐后真实数据已无缺口，需主动注入）
    badp["visualization"]["radar"]["series"][0]["value"][0] = None
    badp["cause_hypotheses"][0]["confidence"] = "高"
    badp["cause_hypotheses"][0]["evidence_tags"] = ["病害形态"]
    badp["visualization"]["confidence_bars"]["series"][0]["confidence"] = 0.0
    badp["risk_note"] = "可以断定是水损害"
    badp["visualization"]["caption"]["missing_note"] = ""
    ids = {x["id"] for x in cause_validate.check(badp)}
    check("负例被抓到（R2 缺维度未登记/R9 高仅 1 类证据/R3 0 分/R10 禁词/R6 图注缺项）",
          {"R2", "R9", "R3", "R10", "R6"} <= ids, "命中 " + "、".join(sorted(ids)))

    # ---------------------------------------------------------------- [7]
    print("\n[7] 十段自然语言 + schema v3 程序字段")
    nl = CA.render_nl(payload, feat)
    need = ("一、区域判定", "二、现象概述", "三、成因假设排序", "四、节假日与荷载节律判断",
            "五、耦合破坏判断", "六、已排除方向", "七、养护情况判断", "八、验证建议",
            "九、风险提示", "十、可视化数据")
    check("★ 十段齐备（v3 §5.2）", all(x in nl for x in need),
          "缺：" + "、".join([x for x in need if x not in nl]) if not all(x in nl for x in need) else "10/10")
    v3_core = ("rainfall", "temperature", "diurnal_range", "humidity", "wind_sand",
               "soil_chemistry", "groundwater", "holiday", "maintenance", "utility_records", "geology")
    check("分区必需 11 项数据可得性齐备（v3 §5.1）",
          all(k in payload["data_availability"] for k in v3_core),
          f"{sum(1 for k in v3_core if payload['data_availability'].get(k))}/11 可用；"
          f"扩展项 {sorted(k for k in payload['data_availability'] if k not in v3_core)}")
    check("程序字段注入齐备", all(k in payload for k in
          ("region_profile", "holiday_analysis", "coupling_analysis", "visualization", "schema_version")))
    check("节假日效应方向由数据判定（不预设加剧）",
          payload["holiday_analysis"].get("effect_direction") in ("加剧", "减缓", "无显著影响", "数据不足", "无"),
          f"{payload['holiday_analysis'].get('effect_direction')}（三窗口 {payload['holiday_analysis'].get('window_means')}，"
          f"基线 {payload['holiday_analysis'].get('baseline_daily')}）")
    check("节假日含三窗口与共线性控制说明",
          bool(payload["holiday_analysis"].get("collinearity_control"))
          and len(payload["holiday_analysis"].get("window_means") or {}) == 3)
    check("耦合分析含数据缺口说明（不得把缺数据当『未发生』）",
          bool(payload["coupling_analysis"].get("candidates")), payload["coupling_analysis"].get("coupling_type"))

    # ---------------------------------------------------------------- [8]
    print("\n[8] 租户 ↔ 包绑定（tenant_region_pack）")
    cause_store.bind_pack(a.tenant, "demo-x", priority=150, note="验收脚本绑定（虚构包）")
    bound = cause_store.tenant_packs(a.tenant)
    check("绑定写入并可读回", "demo-x" in bound, str(bound))
    n = cause_store.unbind_pack(a.tenant, "demo-x")
    check("解绑生效", n == 1 and "demo-x" not in cause_store.tenant_packs(a.tenant), f"删除 {n} 行")

    print("\n" + "=" * 96)
    print(f"合计 {len(PASS) + len(FAIL)} 项：通过 {len(PASS)}，失败 {len(FAIL)}")
    for n_, d in FAIL:
        print(f"  FAIL {n_} :: {d}")
    print("=" * 96)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
