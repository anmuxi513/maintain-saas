# -*- coding: utf-8 -*-
"""构建成因分析基础数据（WP1）：建表 → 生成 mock 气象/节假日 → 本地分位数打标 → 覆盖报告。

用法（dev 环境）：
    cd services/maintain-saas
    $env:DB_URL='postgresql://maintain:maintain123@127.0.0.1:5433/maintain'
    python scripts/build_cause_base.py --tenant hneg --years 10
    python scripts/build_cause_base.py --tenant hneg --years 10 --profile south   # 换气候型
    python scripts/build_cause_base.py --report-only                              # 只看覆盖报告

★ 所有生成的数据都带 data_source='mock'，用于先把链路跑通；接真实气象后按 region+day 覆盖即可，
  算法层无需改动（分析接口按 data_source 取数）。

气候型（--profile）：
    temperate 四季分明（默认，年降雨 ~780mm，7月最高 ~33℃，1月最低 ~-7℃，汛期 6–9 月）
    south     南方多雨（年降雨 ~1500mm，冬季温和，汛期 4–9 月）
    north     北方少雨（年降雨 ~450mm，冬季严寒，汛期 7–8 月）
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app import db                        # noqa: E402
from app.services import cause_dict       # noqa: E402
from app.services import cause_store      # noqa: E402

# ---------------- 气候型 ----------------
PROFILES = {
    # 年降雨 mm, 年降雨日, 汛期月份, 最热月均温, 最冷月均温, 日较差基准
    "temperate": {"rain_year": 780, "rain_days": 95, "flood_months": (6, 7, 8, 9),
                  "t_summer": 28.5, "t_winter": -1.0, "diurnal": 8.0},
    "south":     {"rain_year": 1500, "rain_days": 140, "flood_months": (4, 5, 6, 7, 8, 9),
                  "t_summer": 30.0, "t_winter": 10.0, "diurnal": 7.0},
    "north":     {"rain_year": 450, "rain_days": 65, "flood_months": (7, 8),
                  "t_summer": 27.0, "t_winter": -9.0, "diurnal": 9.0},
}

# 春节日期（mock 用；来源为公开农历换算，标 data_source=mock 不影响算法）
SPRING_FESTIVAL = {2016: (2, 8), 2017: (1, 28), 2018: (2, 16), 2019: (2, 5), 2020: (1, 25),
                   2021: (2, 12), 2022: (2, 1), 2023: (1, 22), 2024: (2, 10), 2025: (1, 29),
                   2026: (2, 17), 2027: (2, 6), 2028: (1, 26)}


def _rng(seed_txt: str) -> random.Random:
    return random.Random(int(hashlib.md5(seed_txt.encode()).hexdigest()[:8], 16))


def gen_weather(region: str, years: int, profile: str, data_source: str = "mock") -> list[dict]:
    """生成逐日气象（季节曲线 + 马尔可夫降雨过程 + 连续降雨统计 + 骤降/冻融/高温标记）

    参数按"年降雨量 / 年降雨日数"反解到汛期与非汛期两条分布上：
      汛期拿走约 55% 的降雨日、72% 的年雨量；非汛期拿剩下的。
      这样 P90/P95 才是量级合理的本地阈值（提示词 §3.3.1 要求阈值相对化、可解释）。
    """
    import math
    p = PROFILES[profile]
    rnd = _rng(f"{region}|{profile}|{years}")
    end = dt.date.today()
    start = dt.date(end.year - years, 1, 1)   # 保证 ≥years 年（否则末期不足整年）

    # ---- 先数天数，再定分布参数 ----
    days = []
    d = start
    while d <= end:
        days.append(d)
        d += dt.timedelta(days=1)
    flood_months = set(p["flood_months"])
    n_flood = sum(1 for x in days if x.month in flood_months)
    n_normal = len(days) - n_flood

    years_span = len(days) / 365.0
    rain_days_total = p["rain_days"] * years_span
    rain_days_flood = rain_days_total * 0.55
    rain_days_normal = rain_days_total - rain_days_flood
    p_flood = min(0.85, rain_days_flood / max(1, n_flood))
    p_normal = min(0.85, rain_days_normal / max(1, n_normal))
    mm_flood = p["rain_year"] * years_span * 0.72
    mm_normal = p["rain_year"] * years_span * 0.28
    mean_flood = mm_flood / max(1.0, rain_days_flood)
    mean_normal = mm_normal / max(1.0, rain_days_normal)

    # 季节曲线：tavg(doy) = mean + amp*cos(2π(doy-200)/365)（7 月中最大）
    mean = (p["t_summer"] + p["t_winter"]) / 2.0
    amp = (p["t_summer"] - p["t_winter"]) / 2.0
    diur = p["diurnal"]

    def sim(pf: float, pn: float) -> list[dict]:
        """一趟模拟：马尔可夫降雨过程（在雨中概率上调）× 季节温度曲线"""
        r = _rng(f"{region}|{profile}|{years}|sim")
        out, streak, streak_mm, prev_tavg = [], 0, 0.0, None
        for day in days:
            doy = day.timetuple().tm_yday
            tavg = mean + amp * math.cos(2 * math.pi * (doy - 200) / 365.0) + r.gauss(0, 1.8)
            season = "flood" if day.month in flood_months else "normal"
            half = (diur + r.gauss(0, 1.0)) / 2.0
            tmax, tmin = tavg + half, tavg - half
            drop = 0.0
            if prev_tavg is not None:
                delta = prev_tavg - tavg
                if delta > 0 and (day.month in (11, 12, 1, 2, 3) or r.random() < 0.12):
                    drop = round(min(14.0, delta + r.uniform(0, 5.0)), 1)
            pr = (pf if season == "flood" else pn) * (1.8 if streak > 0 else 1.0)
            is_rain = r.random() < min(0.9, pr)
            mm = 0.0
            if is_rain:
                shape = 1.35
                scale = (mean_flood if season == "flood" else mean_normal) / shape
                mm = max(0.2, r.gammavariate(shape, scale))
                if season == "flood" and r.random() < 0.04:
                    mm *= r.uniform(2.0, 3.2)
                mm = round(min(mm, 220.0), 1)
                streak += 1
                streak_mm += mm
            else:
                streak, streak_mm = 0, 0.0
            out.append({
                "region_code": region, "day": day,
                "rainfall_mm": mm, "is_rain": bool(is_rain),
                "rain_streak": streak, "rain_streak_mm": round(streak_mm, 1),
                "tmax": round(tmax, 1), "tmin": round(tmin, 1), "tavg": round(tavg, 1),
                "temp_drop_24h": drop,
                "is_hot": bool(tmax > 32.0),
                "is_freeze_thaw": bool(tmax > 0 and tmin < 0),
                "is_flood_season": bool(season == "flood"),
                "season": season,
                "data_source": data_source,
            })
            prev_tavg = tavg
        return out

    # ---- 两遍校准：马尔可夫加成会把降雨频率抬高，收敛到目标年降雨日数 ----
    rows = sim(p_flood, p_normal)
    got = sum(1 for r in rows if r["is_rain"])
    if got > 0 and abs(got - rain_days_total) / max(1.0, rain_days_total) > 0.08:
        k = rain_days_total / got
        rows = sim(min(0.9, p_flood * k), min(0.9, p_normal * k))
    return rows


def gen_holidays(years: int, data_source: str = "mock") -> list[dict]:
    """生成节假日日历（法定假期 + 免费通行 + 车流等级）"""
    end_year = dt.date.today().year
    start_year = end_year - years + 1
    out = []
    for y in range(start_year, end_year + 1):
        spans = []
        spans.append((dt.date(y, 1, 1), 3, "元旦", False, "中"))
        sf = SPRING_FESTIVAL.get(y, (2, 10))
        spans.append((dt.date(y, sf[0], sf[1]), 8, "春节", True, "高"))
        spans.append((dt.date(y, 4, 4), 3, "清明", True, "高"))
        spans.append((dt.date(y, 5, 1), 5, "劳动节", True, "高"))
        spans.append((dt.date(y, 6, 10), 3, "端午", False, "中"))
        spans.append((dt.date(y, 9, 25), 3, "中秋", False, "中"))
        spans.append((dt.date(y, 10, 1), 7, "国庆", True, "高"))
        for start, days, name, free, level in spans:
            for i in range(days):
                out.append({"day": start + dt.timedelta(days=i), "is_holiday": True,
                            "holiday_name": name, "holiday_days": days,
                            "is_free_toll": free, "traffic_level": level,
                            "data_source": data_source})
    # 去重（同年假期重叠时保留先出现的）
    seen, uniq = set(), []
    for r in out:
        k = r["day"]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    return uniq


def disease_coverage(tenant: str) -> dict:
    """从 patrol_risk_point × bvr_risk_type_map 统计范围/形态覆盖（join 失败回退 children_risk_type）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        ph = "%s" if db.is_pg() else "?"
        sql = f"""
            select coalesce(m.disease_name, p.children_risk_type::text) as dname, count(*) as pts
            from patrol_risk_point p
            left join bvr_risk_type_map m on m.risk_type = p.children_risk_type::text
            where p.tenant_code = {ph}
            group by 1 order by 2 desc
        """
        cur.execute(sql, (tenant,))
        rows = [(r["dname"], int(r["pts"])) for r in cur.fetchall()]
        return cause_dict.coverage_report(rows)
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="hneg")
    ap.add_argument("--years", type=int, default=10, help="生成多少年历史（分位数建议 ≥10）")
    ap.add_argument("--profile", default="temperate", choices=list(PROFILES))
    ap.add_argument("--report-only", action="store_true")
    a = ap.parse_args()

    print("=" * 92)
    print("WP1 · 成因分析基础数据构建")
    print("=" * 92)
    print(f"DB  : {'PostgreSQL' if db.is_pg() else 'SQLite'}")
    print(f"租户: {a.tenant} | 气候型: {a.profile} | 年数: {a.years}")

    if not a.report_only:
        print("\n[1/5] 建表 ...")
        print("      ", json.dumps(cause_store.ensure_schema(), ensure_ascii=False))

        print(f"\n[2/5] 生成 mock 气象（{a.years} 年，region={a.tenant}）...")
        w = gen_weather(a.tenant, a.years, a.profile)
        n = cause_store.upsert_weather(w)
        rnd_days = sum(1 for r in w if r["is_rain"])
        streaks5 = sum(1 for r in w if r["rain_streak"] >= 5)
        drops = sum(1 for r in w if (r["temp_drop_24h"] or 0) >= 8)
        ft = sum(1 for r in w if r["is_freeze_thaw"])
        hot = sum(1 for r in w if r["is_hot"])
        print(f"       写入 {n} 行（{w[0]['day']} ~ {w[-1]['day']}）")
        print(f"       降雨日 {rnd_days}（{round(rnd_days/len(w)*100,1)}%）| 连续降雨≥5天 {streaks5} 天 | "
              f"24h骤降≥8℃ {drops} 天 | 冻融日 {ft} 天 | 高温日 {hot} 天")

        print("\n[3/5] 生成 mock 节假日 ...")
        h = gen_holidays(a.years)
        nh = cause_store.upsert_holidays(h)
        free = sum(1 for r in h if r["is_free_toll"])
        print(f"       写入 {nh} 天节假日（其中免费通行 {free} 天）")

        print("\n[4/5] 本地分位数打标（提示词 §3.3.1）...")
        lab = cause_store.label_events(a.tenant)
        print(f"       区域分位：{lab['all']}")
        print(f"       汛期分位：{lab['flood']}")
        print(f"       非汛期分位：{lab['normal']}")
        print(f"       强降雨事件 {lab['heavy']} 天、极端降雨事件 {lab['extreme']} 天")

    print("\n[5/5] 病害范围/形态覆盖报告 ...")
    rep = disease_coverage(a.tenant)
    print(f"       点位总数 {rep['total_points']:,} | 进入分析（路面病害）{rep['in_scope_points']:,}"
          f"（{rep['in_scope_ratio']*100:.1f}%）")
    print("       按范围：" + "、".join(f"{k} {v:,}" for k, v in rep["by_scope"].items()))
    print("       按形态：" + "、".join(f"{k} {v:,}" for k, v in rep["by_morph"].items()))
    if rep["morph_missing"]:
        print("       形态缺失（提示词有、我们无数据）：" + "、".join(rep["morph_missing"]))
    if rep["unnamed_top"]:
        print(f"       未命名类型 {len(rep['unnamed_top'])} 种（前 5）：{rep['unnamed_top'][:5]}")

    print("\n" + "=" * 92)
    print("完成。下一步：WP2 路段聚合 + 程序化特征工程（滞后扫描/前移检伪/连续降雨/耦合/养护匹配）")
    print("=" * 92)


if __name__ == "__main__":
    main()
