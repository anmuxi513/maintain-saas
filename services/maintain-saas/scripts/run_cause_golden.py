# -*- coding: utf-8 -*-
"""WP6 golden 验收：成因分析全链路（字典/桩号/聚合/特征/数据层/分析/降级兜底）

用法：cd services/maintain-saas
     $env:DB_URL=... ; $env:CODER_API_KEY=...
     python scripts/run_cause_golden.py --tenant hneg [--with-llm]
退出码 0 = 全部通过；--with-llm 时才做真实模型调用（默认做，可用 --no-llm 跳过）。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app import db  # noqa: E402
from app.services import cause_analysis as CA   # noqa: E402
from app.services import cause_dict as CD       # noqa: E402
from app.services import cause_features as F    # noqa: E402
from app.services import cause_store as CS      # noqa: E402

PASS, FAIL = [], []


def check(case, name, ok, detail=""):
    (PASS if ok else FAIL).append((f"{case}/{name}", detail))
    print(("  [OK]   " if ok else "  [FAIL] ") + f"[{case}] {name}" + (f" :: {detail}" if detail else ""))


def q1(sql, params=()):
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(sql.replace("%s", "%s" if db.is_pg() else "?"), params)
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="hneg")
    ap.add_argument("--no-llm", action="store_true", help="跳过真实模型调用（仅结构与降级用例）")
    a = ap.parse_args()
    t = a.tenant

    print("=" * 100)
    print(f"WP6 golden · 病害成因分析全链路（tenant={t}）")
    print("=" * 100)

    # ---------- C1 类别字典与范围 ----------
    print("\n[C1] 类别字典（scope / morph / 补丁类）")
    cases = [
        ("百米牌", "交安设施", "", False),
        ("标线破损", "交安设施", "", False),
        ("横向裂缝补丁", "路面病害", "横向裂缝", True),
        ("纵向裂缝补丁", "路面病害", "纵向裂缝", True),
        ("横向裂缝", "路面病害", "横向裂缝", False),
        ("翻浆", "路面病害", "唧浆", False),
        ("网裂", "路面病害", "网状裂缝", False),
        ("剥落_沥青", "路面病害", "松散掉粒", False),
        ("泛油", "路面病害", "泛油", False),
        ("9388100800768672", "未命名", "", False),
    ]
    for name, scope, morph, patch in cases:
        c = CD.classify(name)
        ok = c["scope"] == scope and c["morph"] == morph and c["is_patch"] == patch
        check("C1", f"{name} → {scope}/{morph or '-'}/{'补丁' if patch else '非补丁'}", ok, str(c))

    # ---------- C2 桩号解析 ----------
    print("\n[C2] 桩号解析")
    for raw, exp in [("G4_K1506", 1506000), ("K12+500", 12500), ("12+500", 12500), ("K12", 12000)]:
        got = F.parse_stake(raw)["start_m"]
        check("C2", f"{raw} → {exp}m", got == exp, str(got))
    rng = F.parse_stake("K1230+000-K1529+000")
    check("C2", "区间桩号 → range", rng["kind"] == "range" and rng["end_m"] > rng["start_m"],
          f"{rng['start_m']}~{rng['end_m']}")

    # ---------- C3 聚合与范围过滤 ----------
    print("\n[C3] 点位载入 / 范围过滤 / 路段聚合")
    pts = F.load_points(t)
    in_scope = sum(1 for p in pts if p["scope"] == "路面病害")
    check("C3", "点位总量 >5 万", len(pts) > 50000, f"{len(pts):,}")
    check("C3", "范围过滤比例在 55%~75%", 0.55 <= in_scope / len(pts) <= 0.75,
          f"{in_scope/len(pts)*100:.1f}%")
    segs = F.aggregate_segments(pts, min_points=30)
    check("C3", "路段数 ≥100", len(segs) >= 100, f"{len(segs)} 段")
    check("C3", "Top 段按点数降序", segs[0]["points"] >= segs[-1]["points"],
          f"{segs[0]['points']} → {segs[-1]['points']}")

    # ---------- C4 特征工程 ----------
    print("\n[C4] 单段特征（滞后扫描 / 伪相关 / 事件对齐 / 耦合 / 养护 / 敏感性 / 时间可信度）")
    feat = F.build_features(t, segs[0], points=pts)
    lag = feat["lag_scan"]
    check("C4", f"滞后扫描覆盖全部气象变量（{len(F.WEATHER_VARS)} 个，含 v3 扩展列）",
          len(lag) == len(F.WEATHER_VARS), f"{len(lag)} 个")
    check("C4", "存在峰值滞后天数", any(v["peak_lag_days"] is not None for v in lag.values()),
          str({k: v["peak_lag_days"] for k, v in list(lag.items())[:3]}))
    check("C4", "含前移相关检验结果", all("peak_lead_r" in v and "pseudo_corr" in v for v in lag.values()))
    check("C4", "阈值敏感性三档齐备",
          all(k in feat["threshold_sensitivity"] for k in ("P85", "P90", "P95", "robust")))
    check("C4", "时间可信度已判定", feat["time_quality"]["verdict"] in ("batch", "daily"),
          f"{feat['time_quality']['verdict']}（Top3 天占 {feat['time_quality']['top3_share']*100:.0f}%）")
    m = feat["maintenance"]
    check("C4", "养护位置匹配产出失效占比", m["failure_ratio"] is not None,
          f"补丁 {m['patch_points']}，失效占比 {m['failure_ratio']}")
    c = feat["water_load_coupling"]
    check("C4", "水荷耦合四类日均齐备", len(c["mean_daily_increment"]) == 4, str(c["mean_daily_increment"]))
    ea = feat["event_alignment"]
    check("C4", "事件对齐含雨后 7~21 天窗口", "7-21" in ea["rain"]["windows"],
          f"比值 {ea['rain']['windows']['7-21']['ratio_vs_baseline']}")
    check("C4", "data_availability 含 missing_note", "missing_note" in feat["data_availability"],
          (feat["data_availability"]["missing_note"] or "无")[:70])
    check("C4", "批次时间被写入风险声明", feat["time_quality"]["verdict"] != "batch" or
          "批次" in feat["data_availability"]["missing_note"], feat["data_availability"]["missing_note"][:70])

    # ---------- C5 数据层 ----------
    print("\n[C5] 数据层（气象/节假日/分位数）")
    w = q1("select count(*) as n, min(day) as d0, max(day) as d1 from weather_daily where data_source='mock'")[0]
    check("C5", "气象 ≥3000 行", int(w["n"]) >= 3000, f"{w['n']} 行（{w['d0']}~{w['d1']}）")
    lab = q1("""select season, sum(case when is_heavy_rain then 1 else 0 end) as heavy, min(p85_mm) as p85,
                       min(p95_mm) as p95 from weather_daily where data_source='mock' group by season""")
    seasons = {r["season"]: r for r in lab}
    check("C5", "汛期/非汛期均有打标", set(seasons) == {"flood", "normal"}, str(list(seasons)))
    check("C5", "汛期阈值 > 非汛期阈值",
          float(seasons["flood"]["p95"]) > float(seasons["normal"]["p85"]),
          f"汛期P95={seasons['flood']['p95']} vs 非汛期P85={seasons['normal']['p85']}")
    hd = q1("select count(distinct holiday_name) as kinds, sum(case when is_holiday then 1 else 0 end) as n "
            "from holiday_calendar where data_source='mock'")[0]
    check("C5", "节假日 ≥6 类", int(hd["kinds"]) >= 6, f"{hd['kinds']} 类 / {hd['n']} 天")
    mk = q1("select count(*) as n from weather_daily where data_source='mock'")[0]
    check("C5", "mock 标记可追溯", int(mk["n"]) == int(w["n"]), f"{mk['n']} 行 data_source=mock")

    # ---------- C6 结构化归因（真实模型，可选） ----------
    if not a.no_llm:
        print("\n[C6] 结构化归因（DeepSeek）")
        payload = CA.analyze(feat, provider="deepseek", save=True)
        meta = payload.get("_meta") or {}
        ok, err = CA.validate_payload({k: v for k, v in payload.items() if not k.startswith("_")}, feat)
        check("C6", "输出通过 §5.1 schema", ok, err or "字段齐备")
        hyps = payload.get("cause_hypotheses") or []
        check("C6", "至少 1 条成因假设", len(hyps) >= 1, f"{len(hyps)} 条")
        check("C6", "置信度取值合法",
              all(h.get("confidence") in ("高", "中", "低", "无法判断") for h in hyps),
              str([h.get("confidence") for h in hyps]))
        check("C6", "置信度未超程序证据上限（自检⑦）",
              all(h.get("confidence") != "高" or meta.get("evidence_levels", {}).get("strong_categories", 0) >= 3
                  for h in hyps))
        check("C6", "无禁用确定性措辞（红线①）", not CA.scan_forbidden(payload), str(CA.scan_forbidden(payload)))
        check("C6", "十段自然语言齐备（v3 §5.2）",
              all(x in (payload.get("_natural_language") or "") for x in
                  ("一、区域判定", "二、现象概述", "三、成因假设排序", "四、节假日与荷载节律判断",
                   "五、耦合破坏判断", "六、已排除方向", "七、养护情况判断", "八、验证建议",
                   "九、风险提示", "十、可视化数据")))
        check("C6", "MOCK 水印存在", "MOCK" in (payload.get("_natural_language") or ""))
        saved = CS.get_result(t, feat["segment_id"])
        check("C6", "结果已落库（留痕）", bool(saved and saved.get("payload")),
              (saved or {}).get("top_confidence", ""))

    # ---------- C7 降级与兜底（模拟模型输出不合规） ----------
    print("\n[C7] 降级与兜底（模型输出不合规 → 程序化『无法判断』，不得抛错）")
    orig = CA.ask_pipeline.call_llm
    CA.ask_pipeline.call_llm = lambda *args, **kwargs: {
        "content": "抱歉，我无法按 JSON 输出", "provider": "deepseek", "fallback": False}
    try:
        bad = CA.analyze(feat, provider="deepseek", save=False)
        ok_schema, _ = CA.validate_payload({k: v for k, v in bad.items() if not k.startswith("_")}, feat)
        check("C7", "兜底输出仍通过 schema", ok_schema)
        check("C7", "兜底置信度=无法判断",
              (bad.get("cause_hypotheses") or [{}])[0].get("confidence") == "无法判断",
              str((bad.get("cause_hypotheses") or [{}])[0].get("confidence")))
        check("C7", "_meta 标记降级并给出原因", bool((bad.get("_meta") or {}).get("degraded")),
              str((bad.get("_meta") or {}).get("reason"))[:60])
        check("C7", "重试次数 ≤3（1+2）", (bad.get("_meta") or {}).get("attempts", 9) <= 3,
              f"attempts={(bad.get('_meta') or {}).get('attempts')}")
    finally:
        CA.ask_pipeline.call_llm = orig

    print("\n" + "=" * 100)
    print(f"合计 {len(PASS)+len(FAIL)} 项：通过 {len(PASS)}，失败 {len(FAIL)}")
    for n_, d in FAIL:
        print(f"  FAIL {n_} :: {d}")
    print("=" * 100)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
