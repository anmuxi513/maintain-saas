# -*- coding: utf-8 -*-
"""WP2 验收：路段聚合 + 程序化特征工程（滞后扫描/前移检伪/事件对齐/耦合/养护匹配/阈值敏感性）

用法：python scripts/verify_cause_features.py --tenant hneg --top 5
退出码 0 = 全部通过。
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app.services import cause_features as F   # noqa: E402
from app.services import cause_store           # noqa: E402

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append((name, detail))
    print(("  [OK]   " if ok else "  [FAIL] ") + name + (f" :: {detail}" if detail else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="hneg")
    ap.add_argument("--top", type=int, default=5)
    a = ap.parse_args()

    print("=" * 96)
    print(f"WP2 验收 · 路段聚合与程序化特征（tenant={a.tenant}）")
    print("=" * 96)

    print("\n[1] 桩号解析")
    samples = ["G4_K1506", "K1230+000-K1529+000", "K12+500", "K12", "12+500", "京港澳高速_K1200", ""]
    parsed = {s: F.parse_stake(s) for s in samples}
    check("G4_K1506 → 1506000m", parsed["G4_K1506"]["start_m"] == 1506000, str(parsed["G4_K1506"]))
    check("K1230+000-K1529+000 → 区间", parsed["K1230+000-K1529+000"]["kind"] == "range",
          f"{parsed['K1230+000-K1529+000']['start_m']}~{parsed['K1230+000-K1529+000']['end_m']}")
    check("K12+500 → 12500m", parsed["K12+500"]["start_m"] == 12500)
    check("空桩号不崩", parsed[""]["kind"] == "unparsed")
    check("中文路名前缀可取", parsed["京港澳高速_K1200"]["road"] == "京港澳高速", str(parsed["京港澳高速_K1200"]))

    print("\n[2] 点位载入与路段聚合")
    t0 = time.time()
    pts = F.load_points(a.tenant)
    t_load = time.time() - t0
    check("点位载入", len(pts) > 50000, f"{len(pts):,} 条，{t_load:.2f}s")
    in_scope = sum(1 for p in pts if p["scope"] == "路面病害")
    check("范围过滤（仅路面病害入组）", 0 < in_scope < len(pts),
          f"{in_scope:,}/{len(pts):,}（{in_scope/len(pts)*100:.1f}%）")
    segs = F.aggregate_segments(pts, min_points=30)
    check("路段聚合（≥30 点）", len(segs) >= 20, f"{len(segs)} 个路段")
    print("       Top 6：")
    for s in segs[:6]:
        print(f"         {s['segment_id'][:38]:40} 点位={s['points']:<6} 活动天={s['active_days']:<4} "
              f"补丁={s['patch_points']:<5} 处置={s['dispose_points']:<5} 主形态="
              f"{list(s['by_morph'].items())[:1]}")

    print(f"\n[3] 单段特征工程（Top {a.top}，含耗时）")
    weather = None
    times = []
    for s in segs[:a.top]:
        t1 = time.time()
        feat = F.build_features(a.tenant, s, points=pts)
        dt = time.time() - t1
        times.append(dt)
        w = feat["weather_context"]
        print(f"\n       ── {feat['segment_id'][:40]}（{feat['disease']['total']} 点 / "
              f"{feat['window']['days']} 天 / {dt:.2f}s）")
        print(f"          窗口病害：日均 {feat['disease']['daily_mean']}、峰值 {feat['disease']['daily_max']}、"
              f"活动 {feat['window']['active_days']} 天")
        print(f"          气象：雨日 {w['rain_days']}、强降雨 {w['heavy_rain_days']}、极端 {w['extreme_rain_days']}、"
              f"最长连续雨 {w['max_streak']} 天、冻融 {w['freeze_thaw_days']}、高温 {w['hot_days']}、"
              f"骤降≥8℃ {w['cold_snap_8c_days']}、假期 {w['holiday_days']}")
        print(f"          阈值(P85/90/95/99) = {w['thresholds']['p85']}/{w['thresholds']['p90']}/"
              f"{w['thresholds']['p95']}/{w['thresholds']['p99']}")
        rk = feat["lag_ranking"][:4]
        print("          滞后排序：" + ("、".join(f"{x['var']} r={x['r']}@{x['lag_days']}天" for x in rk) or "无显著"))
        nvar = sum(1 for v in feat["lag_scan"].values() if v["significant"])
        npse = sum(1 for v in feat["lag_scan"].values() if v["pseudo_corr"])
        print(f"          显著变量 {nvar} 个（其中判为伪相关 {npse} 个）")
        ea = feat["event_alignment"]
        print(f"          雨后滞后：7-21天日均 {ea['rain']['windows']['7-21']['mean_daily_increment']}"
              f"（基线 {ea['rain']['baseline_daily']}，比 {ea['rain']['windows']['7-21']['ratio_vs_baseline']}）")
        print(f"          温度事件：冻融 {ea['temperature']['freeze_thaw']['events']} 次/日均 "
              f"{ea['temperature']['freeze_thaw']['mean_daily_increment']}、骤降 "
              f"{ea['temperature']['cold_snap_8c']['events']} 次、高温 {ea['temperature']['hot_32c']['events']} 次")
        c = feat["water_load_coupling"]
        print(f"          水荷耦合：超加性={c['superadditive']} 比值={c['coupling_ratio']} 分类日均={c['mean_daily_increment']}")
        m = feat["maintenance"]
        print(f"          养护匹配：补丁 {m['patch_points']} 点、落在补丁±20m {m['on_patch']}、边缘 {m['edge']}、"
              f"新发 {m['new']}、失效占比 {m['failure_ratio']}、重复维修告警={m['repeated_maintenance_alert']}")
        print(f"          阈值敏感性：{ {k: v for k, v in feat['threshold_sensitivity'].items() if k != 'robust'} }"
              f" robust={feat['threshold_sensitivity'].get('robust')}")
        print(f"          data_availability：{feat['data_availability']['rainfall']}/"
              f"{feat['data_availability']['temperature']}/{feat['data_availability']['holiday']}/"
              f"{feat['data_availability']['maintenance']}（雨/温/假/养护）")
        if feat["data_availability"]["missing_note"]:
            print(f"          风险声明：{feat['data_availability']['missing_note'][:110]}")

        check(f"{s['segment_id'][:26]} 特征完整", all(k in feat for k in
              ("lag_scan", "lag_ranking", "event_alignment", "water_load_coupling",
               "maintenance", "threshold_sensitivity", "data_availability")))
        check(f"{s['segment_id'][:26]} 滞后扫描有峰值", feat["lag_scan"]["rainfall_mm"]["peak_lag_days"] is not None,
              f"rainfall 峰值 lag={feat['lag_scan']['rainfall_mm']['peak_lag_days']}天 "
              f"r={feat['lag_scan']['rainfall_mm']['peak_lag_r']}")
        check(f"{s['segment_id'][:26]} 阈值敏感性三档齐备",
              all(k in feat["threshold_sensitivity"] for k in ("P85", "P90", "P95")))
        tq = feat["time_quality"]
        print(f"          时间可信度：{tq['verdict']}（Top3 天占 {tq['top3_share']*100:.0f}%、"
              f"单日最大 {tq['max_daily']}、中位 {tq['median_daily']}、尖峰比 {tq['spike_ratio']}）")
        check(f"{s['segment_id'][:26]} 时间可信度已评估", tq["verdict"] in ("batch", "daily", "unknown"),
              tq["verdict"])

    print(f"\n[4] 性能")
    avg = sum(times) / len(times) if times else 0
    check("单段特征耗时 <1.5s", avg < 1.5, f"平均 {avg:.2f}s（{len(times)} 段）")

    print("\n" + "=" * 96)
    print(f"合计 {len(PASS)+len(FAIL)} 项：通过 {len(PASS)}，失败 {len(FAIL)}")
    for n_, d in FAIL:
        print(f"  FAIL {n_} :: {d}")
    print("=" * 96)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
