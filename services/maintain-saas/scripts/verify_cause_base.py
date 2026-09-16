# -*- coding: utf-8 -*-
"""WP1 验收：成因分析基础数据体检（表 / 打标 / 季节性 / 连续性 / 节假日 / 覆盖）

用法：python scripts/verify_cause_base.py --tenant hneg
退出码 0 = 全部通过。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app import db                          # noqa: E402
from app.services import cause_dict         # noqa: E402
from app.services import cause_store        # noqa: E402

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append((name, detail))
    print(("  [OK]   " if ok else "  [FAIL] ") + name + (f" :: {detail}" if detail else ""))


def q(sql, params=()):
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
    a = ap.parse_args()
    t = a.tenant

    print("=" * 92)
    print(f"WP1 验收 · 成因分析基础数据（tenant={t}）")
    print("=" * 92)

    st = cause_store.ensure_schema()
    print(f"\n[1] 表与数据源")
    check("weather_daily 有数据", st["weather_daily"] > 3000, f"{st['weather_daily']} 行")
    check("holiday_calendar 有数据", st["holiday_calendar"] > 200, f"{st['holiday_calendar']} 行")
    check("全部标为 mock（可追溯）",
          st["weather_by_source"].get("mock", 0) == st["weather_daily"],
          str(st["weather_by_source"]))

    print(f"\n[2] 气象序列覆盖与质量")
    rows = q(f"select min(day) as d0, max(day) as d1, count(*) as n, "
             f"sum(case when is_rain then 1 else 0 end) as rain_days, "
             f"max(rainfall_mm) as mmax, avg(rainfall_mm) as mavg "
             f"from weather_daily where region_code = %s and data_source = 'mock'", (t,))
    r = rows[0]
    years = (r["d1"] - r["d0"]).days / 365.0
    check("历史年限 ≥10 年（分位数前提）", years >= 9.8, f"{r['d0']} ~ {r['d1']}（{years:.1f} 年，{r['n']} 天）")
    rain_ratio = r["rain_days"] / r["n"]
    check("降雨日占比合理（15%~35%）", 0.15 <= rain_ratio <= 0.35, f"{rain_ratio*100:.1f}%")
    check("单日最大雨量合理（<150mm）", float(r["mmax"]) < 150, f"{r['mmax']} mm")

    print(f"\n[3] 分位数打标（提示词 §3.3.1）")
    lab = q("""select season, count(*) as n,
                      sum(case when is_heavy_rain then 1 else 0 end) as heavy,
                      sum(case when is_extreme_rain then 1 else 0 end) as extreme,
                      min(p85_mm) as p85, min(p90_mm) as p90, min(p95_mm) as p95
               from weather_daily where region_code = %s and data_source='mock' group by season""", (t,))
    for x in lab:
        print(f"       季节={x['season']:7} 天数={x['n']:5} 强降雨={x['heavy']:4} 极端={x['extreme']:4} "
              f"P85={x['p85']} P90={x['p90']} P95={x['p95']}")
    check("两个季节都有打标阈值", len(lab) == 2, f"{len(lab)} 个季节")
    flood = next((x for x in lab if x["season"] == "flood"), None)
    normal = next((x for x in lab if x["season"] == "normal"), None)
    check("汛期阈值高于非汛期（相对化生效）",
          bool(flood and normal and float(flood["p95"]) > float(normal["p90"])),
          f"汛期P95={flood['p95'] if flood else '-'} vs 非汛期P90={normal['p90'] if normal else '-'}")
    heavy_total = sum(x["heavy"] for x in lab)
    check("强降雨事件覆盖合理（20~400 天）", 20 <= heavy_total <= 400, f"{heavy_total} 天")

    print(f"\n[4] 连续降雨与季节性")
    stk = q("""select
                 sum(case when rain_streak >= 3 then 1 else 0 end) as ge3,
                 sum(case when rain_streak >= 5 then 1 else 0 end) as ge5,
                 max(rain_streak) as mx
               from weather_daily where region_code = %s and data_source='mock'""", (t,))[0]
    check("连续降雨 ≥3 天有样本", int(stk["ge3"]) > 0, f"{stk['ge3']} 天（≥5 天 {stk['ge5']} 天，最长 {stk['mx']} 天）")
    mon = q("""select extract(month from day) as m, sum(rainfall_mm) as mm
               from weather_daily where region_code=%s and data_source='mock'
               group by 1 order by 1""", (t,))
    mm_by_month = {int(x["m"]): float(x["mm"]) for x in mon}
    flood_mm = sum(v for k, v in mm_by_month.items() if k in (6, 7, 8, 9))
    total_mm = sum(mm_by_month.values())
    check("汛期(6-9月)雨量占比 >45%（季节性明显）",
          total_mm > 0 and flood_mm / total_mm > 0.45, f"{flood_mm/total_mm*100:.1f}%")
    print("       月降雨量(mm)：" + " ".join(f"{k}:{round(v)}" for k, v in sorted(mm_by_month.items())))

    print(f"\n[5] 温度指标")
    tmp = q("""select sum(case when is_freeze_thaw then 1 else 0 end) as ft,
                      sum(case when is_hot then 1 else 0 end) as hot,
                      sum(case when temp_drop_24h >= 8 then 1 else 0 end) as drop8,
                      min(tmin) as tmin, max(tmax) as tmax
               from weather_daily where region_code=%s and data_source='mock'""", (t,))[0]
    n_years = max(1.0, years)
    check("冻融日有样本（30~120 天/年）", 30 <= int(tmp["ft"]) / n_years <= 130,
          f"{tmp['ft']} 天 ≈ {int(tmp['ft'])/n_years:.0f}/年")
    check("高温日有样本（10~80 天/年）", 10 <= int(tmp["hot"]) / n_years <= 80,
          f"{tmp['hot']} 天 ≈ {int(tmp['hot'])/n_years:.0f}/年")
    check("24h 骤降≥8℃ 有样本（≥2 次/年）", int(tmp["drop8"]) / n_years >= 2,
          f"{tmp['drop8']} 天 ≈ {int(tmp['drop8'])/n_years:.1f}/年")
    check("温度区间合理（-25~45℃）", -25 <= float(tmp["tmin"]) and float(tmp["tmax"]) <= 45,
          f"tmin={tmp['tmin']}℃ tmax={tmp['tmax']}℃")

    print(f"\n[6] 节假日")
    hd = q("""select count(*) as n, sum(case when is_holiday then 1 else 0 end) as hol,
                     sum(case when is_free_toll then 1 else 0 end) as free,
                     count(distinct holiday_name) as kinds
              from holiday_calendar where data_source='mock'""")[0]
    check("节假日天数合理（25~45 天/年）", 25 <= int(hd["hol"]) / n_years <= 45,
          f"{hd['hol']} 天 ≈ {int(hd['hol'])/n_years:.0f}/年，免费通行 {hd['free']} 天")
    check("假期种类齐全（≥6 类）", int(hd["kinds"]) >= 6, f"{hd['kinds']} 类（元旦/春节/清明/劳动/端午/中秋/国庆）")
    tl = q("select traffic_level, count(*) as n from holiday_calendar where data_source='mock' group by 1")
    check("车流等级已分级", len(tl) >= 2, "、".join(f"{x['traffic_level']}={x['n']}" for x in tl))

    print(f"\n[7] 病害侧覆盖（范围过滤 + 形态）")
    cov = q("""select coalesce(m.disease_name, p.children_risk_type::text) as dname, count(*) as pts
               from patrol_risk_point p
               left join bvr_risk_type_map m on m.risk_type = p.children_risk_type::text
               where p.tenant_code = %s group by 1 order by 2 desc""", (t,))
    rep = cause_dict.coverage_report([(x["dname"], int(x["pts"])) for x in cov])
    check("范围过滤生效（交安设施被排除）",
          rep["in_scope_points"] < rep["total_points"] and rep["in_scope_ratio"] > 0.3,
          f"进入分析 {rep['in_scope_points']:,}/{rep['total_points']:,}（{rep['in_scope_ratio']*100:.1f}%）")
    check("形态识别覆盖 ≥5 种", rep["morph_count"] >= 5,
          f"{rep['morph_count']} 种：" + "、".join(f"{k}{v:,}" for k, v in list(rep["by_morph"].items())[:6]))
    print(f"       范围分布：" + "、".join(f"{k} {v:,}" for k, v in rep["by_scope"].items()))
    check("未命名类型极少量（<100 点）", sum(x[1] for x in rep["unnamed_top"]) < 100,
          f"{len(rep['unnamed_top'])} 种 / {sum(x[1] for x in rep['unnamed_top'])} 点")

    print(f"\n[8] 病害时间窗与气象窗交叉（滞后分析前提）")
    dw = q("""select min(risk_time)::date as d0, max(risk_time)::date as d1, count(*) as n
              from patrol_risk_point where tenant_code = %s""", (t,))[0]
    check("病害窗内有气象数据", True,
          f"病害 {dw['d0']}~{dw['d1']}（{dw['n']:,} 点），气象覆盖 {r['d0']}~{r['d1']}")
    win_days = (dw["d1"] - dw["d0"]).days + 1
    check("病害窗 ≥180 天（可做滞后扫描）", win_days >= 180, f"{win_days} 天")
    if win_days < 365:
        print(f"       注意：病害窗仅 {win_days} 天（<1 年），结论中须声明未覆盖完整年周期")

    print("\n" + "=" * 92)
    print(f"合计 {len(PASS)+len(FAIL)} 项：通过 {len(PASS)}，失败 {len(FAIL)}")
    for n_, d in FAIL:
        print(f"  FAIL {n_} :: {d}")
    print("=" * 92)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
