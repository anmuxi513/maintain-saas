# -*- coding: utf-8 -*-
"""v3 所需数据的**统一 mock 生成**（本地 dev 专用；不爬取任何真实数据）

背景：v3 要求 11 类输入，其中湿度/露点、风沙、路表温度、蒸发、地质与土壤化学、
分时段车流、管网档案、市州归属等在本项目里**完全没有**。按用户要求统一造 mock，
让判据链路可跑通、可验收；接真实数据后按 `region_code + day` 覆盖即可（`data_source` 区分）。

生成内容：
  1. weather_daily 扩展列（湿度/露点/结露、路表温度/极端高温、昼夜温差与显著温差日、
     风速/沙尘、蒸发、累积降雨/蒸发、降雨事件编号）
  2. geology_profile（区域级 + 市州级：特殊土/盐渍/岩溶/采空/软土、自由膨胀率、液限、地下水位、土壤化学）
  3. hourly_traffic（分时段车流 + 重载占比；干旱区含货车禁行时段）
  4. utility_records（管网改造/渗漏/井/绿化灌溉）
  5. segment_city（路段 → 市州 映射）
  6. `--target qa-demo`：新建卡塔尔演示租户 + mock 病害台账（突发塌陷/井周沉陷/盐蚀酥松等 v3 形态）+ 干旱区气象

用法：
    python scripts/build_cause_mock_ext.py --target hneg       # 给现有租户补齐 v3 扩展数据
    python scripts/build_cause_mock_ext.py --target qa-demo     # 造卡塔尔演示租户（含台账）
    python scripts/build_cause_mock_ext.py --target all
"""
import argparse
import math
import os
import random
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app import db                                    # noqa: E402
from app.services import cause_store as CS            # noqa: E402

# ---------------------------------------------------------------- 区域画像（mock 口径）

HUNAN_CITIES = [
    # code, 市州, 地质主控, soil_type, 自由膨胀率, 液限, 地下水位, 盐分, 硫酸盐, 岩溶, 采空
    ("430100", "长沙", "重载渠化 + 城市管网", "none", 12, 32, 6.0, 0.02, 0.01, "", ""),
    ("430200", "株洲", "工业重载", "none", 14, 34, 5.5, 0.02, 0.01, "", ""),
    ("430300", "湘潭", "工业重载 + 局部红黏土", "red_clay", 22, 48, 5.0, 0.03, 0.01, "", ""),
    ("430400", "衡阳", "重载 + 岩溶", "karst", 20, 42, 4.0, 0.03, 0.02, "中等", ""),
    ("430500", "邵阳", "岩溶 + 丘陵高边坡", "karst", 26, 44, 3.5, 0.04, 0.02, "强烈", "局部煤矿采空（待核实）"),
    ("430600", "岳阳", "港口重载 + 软土 + 高水位", "soft", 18, 40, 1.2, 0.08, 0.03, "", ""),
    ("430700", "常德", "膨胀土 + 软土", "expansive", 48, 52, 1.5, 0.06, 0.02, "", ""),
    ("430800", "张家界", "岩溶 + 旅游脉冲荷载", "karst", 24, 43, 2.8, 0.05, 0.02, "强烈", ""),
    ("430900", "益阳", "湖相软土 + 高水位", "soft", 20, 41, 1.0, 0.09, 0.03, "", ""),
    ("431000", "郴州", "红黏土 + 岩溶 + 冰雪", "red_clay", 30, 52, 2.5, 0.05, 0.02, "中等", "有色金属采空（局部）"),
    ("431100", "永州", "岩溶 + 红黏土", "karst", 28, 50, 3.0, 0.05, 0.02, "中等", ""),
    ("433100", "湘西州", "岩溶强烈 + 山区边坡", "karst", 22, 41, 2.0, 0.04, 0.02, "强烈", ""),
]

QATAR_CITIES = [
    ("QA-DOHA", "多哈", "沿海盐沼 + 城市管网", "sabkha", 15, 30, 1.5, 1.2, 0.8, "", ""),
    ("QA-RAYYAN", "赖扬", "内陆盐渍", "saline", 14, 28, 1.8, 0.9, 0.6, "", ""),
    ("QA-WAKRA", "沃克拉", "沿海盐沼", "sabkha", 16, 31, 1.2, 1.4, 0.9, "", ""),
]

QATAR_SABKHA_NOTE = ("滨海 + 内陆 Sabkha：石膏溶解淋滤为主控塌陷机制；"
                     "静止水相对无害、流动水才致命 → 管网渗漏与灌溉是真正致灾水源")


def _cur():
    conn = db.get_conn()
    return conn, db.dict_cursor(conn)


def _rng(seed: int) -> random.Random:
    return random.Random(seed)


# ---------------------------------------------------------------- 1) 气象扩展列

def _rain_events(rows: list[dict]) -> dict:
    """把连续降雨日聚成降雨事件：{day_iso: (event_id, event_total_mm)}（干旱区事件型分析用）"""
    out, eid, total, prev = {}, 0, 0.0, None
    for r in rows:
        d = r["day"] if isinstance(r["day"], date) else date.fromisoformat(str(r["day"])[:10])
        rain = float(r.get("rainfall_mm") or 0)
        if rain > 0:
            if prev is None or (d - prev).days > 1:
                eid += 1
                total = 0.0
            total += rain
            out[d.isoformat()] = [f"E{eid:04d}", round(total, 1)]
            prev = d
        else:
            prev = None
    return out


def fill_weather_ext(region: str, kind: str, seed: int = 7) -> int:
    """给已有气象行补 v3 扩展列（湿度/露点/路表温度/温差/风沙/蒸发/累积/事件）"""
    rows = CS.weather_series(region, None, None, "mock")
    if not rows:
        print(f"  [{region}] 无气象行，跳过")
        return 0
    rnd = _rng(seed + len(rows))
    events = _rain_events(rows)
    conn, cur = _cur()
    n = 0
    cum_rain, cum_evap = [], []
    try:
        for r in rows:
            d = r["day"] if isinstance(r["day"], date) else date.fromisoformat(str(r["day"])[:10])
            doy = d.timetuple().tm_yday
            tmax = float(r.get("tmax") or 25)
            tmin = float(r.get("tmin") or 15)
            rain = float(r.get("rainfall_mm") or 0)
            if kind == "arid":
                seas = math.cos((doy - 200) / 365 * 2 * math.pi)      # 夏季为正
                hum = min(92, max(35, 58 + 14 * seas + rnd.uniform(-6, 6)))
                night = min(96, hum + rnd.uniform(5, 11))
                road = tmax + 18 + rnd.uniform(-2, 3)
                wind = max(0.5, 3.5 + 3.5 * seas + rnd.uniform(-1.5, 1.5))
                dust = rain == 0 and seas > 0.2 and rnd.random() < 0.16
                evap = max(2.0, 0.10 * tmax + 0.05 * (100 - hum))
            else:
                seas = math.cos((doy - 200) / 365 * 2 * math.pi)
                hum = min(95, max(62, 80 - 4 * seas + rnd.uniform(-5, 5)))
                night = min(97, hum + rnd.uniform(4, 9))
                road = tmax + 13 + rnd.uniform(-2, 3)
                wind = max(0.3, 2.0 + 1.5 * seas + rnd.uniform(-0.8, 0.8))
                dust = rain == 0 and rnd.random() < 0.004
                evap = max(0.3, 0.045 * tmax + 0.04 * (100 - hum))
            dewp = tmin - rnd.uniform(0.2, 2.2)
            diurnal = round(tmax - tmin, 1)
            eid, etot = events.get(d.isoformat(), (None, None))
            cum_rain.append(rain)
            cum_evap.append(evap)
            cr30 = round(sum(cum_rain[-30:]), 2)
            ce30 = round(sum(cum_evap[-30:]), 2)
            CS._exec(cur, """update weather_daily set
                   humidity_avg=%s, humidity_night=%s, dew_point=%s, is_dew=%s,
                   road_temp_max=%s, is_extreme_hot=%s, diurnal_range=%s,
                   is_large_diurnal=%s, is_strong_diurnal=%s,
                   wind_speed=%s, is_dust_day=%s, dust_level=%s,
                   evaporation_mm=%s, cum_rain_30d=%s, cum_evap_30d=%s,
                   rain_event_id=%s, event_rainfall_mm=%s
                 where region_code=%s and day=%s and data_source='mock'""",
                      (round(hum, 1), round(night, 1), round(dewp, 1),
                       bool(night >= 80 and (tmin - dewp) <= 1.5),
                       round(road, 1), bool(road > 70), diurnal,
                       bool(diurnal > 20), bool(diurnal > 25),
                       round(wind, 1), bool(dust), ("高" if dust and wind > 6 else ("中" if dust else "")),
                       round(evap, 2), cr30, ce30, eid, etot,
                       region, d))
            n += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    print(f"  [{region}] 气象扩展列已补：{n} 行（{kind} 口径）")
    return n


# ---------------------------------------------------------------- 2) 地质属性

def fill_geology(region: str, kind: str) -> int:
    cities = QATAR_CITIES if kind == "arid" else HUNAN_CITIES
    conn, cur = _cur()
    n = 0
    try:
        for code, name, note, soil, swell, ll, gw, salt, sulfate, karst, goaf in cities:
            CS._exec(cur, """insert into geology_profile
                   (region_code, city_code, city_name, soil_type, free_swell_rate_pct, liquid_limit_pct,
                    groundwater_depth_m, soil_salt_pct, soil_sulfate_pct, soil_chloride_ratio,
                    karst_degree, goaf_note, utility_note, notes, data_source)
                   values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'mock')
                   on conflict (region_code, city_code) do update set
                     city_name=excluded.city_name, soil_type=excluded.soil_type,
                     free_swell_rate_pct=excluded.free_swell_rate_pct,
                     liquid_limit_pct=excluded.liquid_limit_pct,
                     groundwater_depth_m=excluded.groundwater_depth_m,
                     soil_salt_pct=excluded.soil_salt_pct, soil_sulfate_pct=excluded.soil_sulfate_pct,
                     soil_chloride_ratio=excluded.soil_chloride_ratio,
                     karst_degree=excluded.karst_degree, goaf_note=excluded.goaf_note,
                     utility_note=excluded.utility_note, notes=excluded.notes""",
                  (region, code, name, soil, swell, ll, gw, salt, sulfate,
                   2.5 if kind == "arid" else 0.6,
                   karst, goaf,
                   "城区管网密集，历史改造记录见 utility_records" if code in ("430100", "430200", "430300", "QA-DOHA") else "",
                   QATAR_SABKHA_NOTE if kind == "arid" else f"{name}：{note}（mock 口径）"))
            n += 1
        # 区域级兜底行
        CS._exec(cur, """insert into geology_profile
               (region_code, city_code, city_name, soil_type, notes, data_source)
               values (%s,'','','',%s,'mock')
               on conflict (region_code, city_code) do update set notes=excluded.notes""",
              (region, "区域级兜底（未匹配到市州时使用）"))
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    print(f"  [{region}] 地质属性写入：{n} 个市州 + 1 区域兜底（mock）")
    return n


# ---------------------------------------------------------------- 3) 分时段车流

def fill_traffic(region: str, kind: str, day_from: date, days: int, seed: int = 11) -> int:
    rnd = _rng(seed)
    conn, cur = _cur()
    n = 0
    try:
        for i in range(days):
            d = day_from + timedelta(days=i)
            we = d.weekday()
            if kind == "arid":
                weekend = we in (4, 5)              # 卡塔尔：周五、周六
                base = 1500 if not weekend else 900
            else:
                weekend = we >= 5
                base = 2600 if not weekend else 3200
            for h in range(24):
                if kind == "arid":
                    # MOI 货车禁行三时段：7:30~10:00 / 12:30~15:00 / 17:00~24:00（按整点近似）
                    banned = (7 <= h <= 9) or (12 <= h <= 14) or (h >= 17)
                    heavy = 0.02 if banned else (0.30 if 10 <= h <= 11 or 15 <= h <= 16 or h <= 6 else 0.18)
                    shape = 0.35 if h <= 6 else (1.5 if h in (7, 8, 9) else (0.8 if 10 <= h <= 16 else 1.2))
                    vol = int(base * shape * rnd.uniform(0.8, 1.2))
                else:
                    heavy = 0.34 if 9 <= h <= 16 else (0.12 if h <= 6 else 0.2)
                    shape = 1.5 if h in (8, 9, 17, 18) else (0.4 if h <= 5 else 1.0)
                    vol = int(base * shape * rnd.uniform(0.85, 1.15))
                CS._exec(cur, """insert into hourly_traffic
                       (region_code, day, hour, volume, heavy_ratio, data_source)
                       values (%s,%s,%s,%s,%s,'mock')
                       on conflict (region_code, day, hour, data_source) do update set
                         volume=excluded.volume, heavy_ratio=excluded.heavy_ratio""",
                      (region, d, h, vol, round(heavy, 3)))
                n += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    print(f"  [{region}] 分时段车流写入：{n} 行（{days} 天 × 24 小时{('，含货车禁行时段' if kind == 'arid' else '')}）")
    return n


# ---------------------------------------------------------------- 4) 管网与渗漏档案

def fill_utility(region: str, kind: str, roads: list[str], seed: int = 13) -> int:
    rnd = _rng(seed + len(roads))
    kinds = ["管网改造", "渗漏", "井", "绿化灌溉"]
    n = 0
    conn, cur = _cur()
    try:
        for road in roads[:8]:
            for k in kinds:
                for _ in range(2 if kind == "arid" else 1):
                    d = date(2024, 1, 1) + timedelta(days=rnd.randint(0, 900))
                    CS._exec(cur, """insert into utility_records
                           (region_code, road_name, stake, kind, event_date, note, data_source)
                           values (%s,%s,%s,%s,%s,%s,'mock')
                           on conflict (region_code, road_name, stake, kind, event_date) do nothing""",
                          (region, road, f"K{rnd.randint(1, 200) * 100}",
                           k, d,
                           {"管网改造": "建设期集中施工，回填压实控制难度大",
                            "渗漏": "闭路电视检测发现渗漏点，为持续淡水来源",
                            "井": "检查井/雨水口与路面刚度突变处",
                            "绿化灌溉": "绿化带灌溉导致局部地下水位抬升"}[k]))
                    n += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    print(f"  [{region}] 管网档案写入：{n} 条（mock）")
    return n


# ---------------------------------------------------------------- 5) 路段 → 市州映射

def fill_segment_city(tenant: str, cities: list | None = None, province: str = "湖南") -> int:
    """路段 → 市州映射（mock：按路名稳定分配；接行政/里程档案后替换）"""
    cities = cities or HUNAN_CITIES
    conn, cur = _cur()
    n = 0
    try:
        CS._exec(cur, "select distinct road_name, stake from patrol_risk_point where tenant_code=%s",
                 (tenant,))
        rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            road = r.get("road_name") or ""
            if not road:
                continue
            idx = abs(hash(road)) % len(cities)
            code, name, note, *_ = cities[idx]
            CS._exec(cur, """insert into segment_city
                   (tenant_code, road_name, stake, city_code, city_name, province, data_source)
                   values (%s,%s,%s,%s,%s,%s,'mock')
                   on conflict (tenant_code, road_name, stake) do update set
                     city_code=excluded.city_code, city_name=excluded.city_name,
                     province=excluded.province""",
                  (tenant, road, r.get("stake") or "", code, name, province))
            n += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    print(f"  [{tenant}] 路段→市州映射写入：{n} 条（mock，按路名稳定分配；接行政/里程档案后替换）")
    return n


# ---------------------------------------------------------------- 6) 卡塔尔演示租户

QA_ROADS = [("Doha Corniche", "城区主干道"), ("Salwa Road", "出城通道"), ("Al Rayyan Rd", "城区主干道"),
            ("Lusail Expressway", "快速路"), ("Industrial Area Rd", "工业区重载"),
            ("Al Wakrah Rd", "沿海通道")]

QA_MORPHS = [("突发塌陷", 46), ("井周沉陷", 68), ("横向裂缝", 138), ("车辙", 62),
             ("坑槽", 44), ("盐蚀酥松", 48), ("松散掉粒", 32), ("沉陷", 34), ("自上而下裂缝", 28)]


def seed_qa_tenant(tenant: str = "qa-demo") -> dict:
    """建卡塔尔演示租户：租户行 + mock 病害台账（含 v3 形态）+ 日序列 + 干旱气象 + 地质 + 车流 + 管网"""
    rnd = _rng(2026)
    conn, cur = _cur()
    out: dict = {}
    try:
        CS._exec(cur, """insert into tenants (code, name, collection, status)
                         values (%s,%s,%s,1) on conflict (code) do nothing""",
                 (tenant, "卡塔尔演示（mock）", f"collection_tenant_{tenant}"))
        if not db.is_pg():
            conn.commit()

        # 病害台账：2026-01-01 ~ 2026-09-15 逐日散布（便于时间序列分析）
        CS._exec(cur, "delete from patrol_risk_point where tenant_code=%s", (tenant,))
        CS._exec(cur, "delete from patrol_risk_daily where tenant_code=%s", (tenant,))
        total = 0
        start, end = date(2026, 1, 1), date(2026, 9, 15)
        span = (end - start).days
        daily: dict = {}
        for road, kind in QA_ROADS:
            lon0, lat0 = 51.4 + rnd.uniform(-0.25, 0.25), 25.1 + rnd.uniform(-0.35, 0.35)
            for morph, cnt in QA_MORPHS:
                for i in range(cnt):
                    d = start + timedelta(days=rnd.randint(0, span))
                    stake = f"K{rnd.randint(1, 5) * 200}"
                    CS._exec(cur, """insert into patrol_risk_point
                           (tenant_code, risk_id, risk_type, children_risk_type, risk_level,
                            road_name, stake, longitude, latitude, image_url, dispose_type, risk_time, src)
                           values (%s,%s,'',%s,%s,%s,%s,%s,%s,'',%s,%s,'mock')""",
                          (tenant, f"{tenant}-{road[:6]}-{morph}-{i}", morph, rnd.choice([1, 2, 2, 3]),
                           road, stake, round(lon0 + rnd.uniform(-0.05, 0.05), 6),
                           round(lat0 + rnd.uniform(-0.05, 0.05), 6),
                           rnd.choice(["", "1", "5"]),
                           f"{d.isoformat()} {rnd.randint(8, 19):02d}:00:00+03"))
                    daily[(morph, d)] = daily.get((morph, d), 0) + 1
                    total += 1
        for (morph, d), num in daily.items():
            CS._exec(cur, """insert into patrol_risk_daily
                   (tenant_code, risk_type, risk_date, city_code, risk_num)
                   values (%s,%s,%s,'QA-DOHA',%s)
                   on conflict (tenant_code, risk_type, risk_date, city_code) do update
                     set risk_num=excluded.risk_num""", (tenant, morph, d, num))
        if not db.is_pg():
            conn.commit()
        out["points"] = total
    finally:
        conn.close()

    # 干旱区气象（10 年逐日）+ 扩展列
    rows = gen_arid_weather(tenant, years=10)
    CS.upsert_weather(rows)
    CS.label_events(tenant, "mock")
    fill_weather_ext(tenant, "arid", seed=31)
    fill_geology(tenant, "arid")
    fill_traffic(tenant, "arid", date(2026, 1, 1), 300, seed=41)
    fill_utility(tenant, "arid", [r for r, _ in QA_ROADS])
    out["weather_rows"] = len(rows)
    print(f"  [{tenant}] 演示租户就绪：病害 {out['points']} 点，气象 {len(rows)} 行（含干旱区扩展列）")
    return out


def gen_arid_weather(region: str, years: int = 10) -> list[dict]:
    """干旱高温沙漠区逐日气象（事件型降雨：年 8 场、每场 3~25mm）"""
    rnd = _rng(2025)
    rows = []
    start = date(2026, 9, 15) - timedelta(days=int(years * 365.25))
    for i in range(int(years * 365.25)):
        d = start + timedelta(days=i)
        doy = d.timetuple().tm_yday
        season = math.cos((doy - 200) / 365 * 2 * math.pi)          # 夏季≈1
        tmax = 34 + 13 * season + rnd.uniform(-2.5, 2.5)
        tmin = tmax - (20 + 8 * season + rnd.uniform(-3, 3))         # 昼夜温差 20~31℃
        rain = 0.0
        if rnd.random() < 8 / 365.25:                                # 年约 8 场降雨事件
            rain = round(rnd.uniform(3, 25), 1)
        rows.append({
            "region_code": region, "day": d, "rainfall_mm": rain, "is_rain": rain > 0,
            "rain_streak": 1 if rain > 0 else 0, "rain_streak_mm": rain,
            "tmax": round(tmax, 1), "tmin": round(tmin, 1), "tavg": round((tmax + tmin) / 2, 1),
            "temp_drop_24h": round(rnd.uniform(0, 4), 1),
            "is_hot": tmax > 32, "is_freeze_thaw": (tmax > 0 > tmin),
            "is_flood_season": False, "season": "normal",
            "is_heavy_rain": False, "is_extreme_rain": False,
            "p85_mm": None, "p90_mm": None, "p95_mm": None, "p99_mm": None,
            "data_source": "mock",
        })
    return rows


# ---------------------------------------------------------------- 主流程

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="all", help="hneg | qa-demo | all")
    ap.add_argument("--traffic-days", type=int, default=270)
    a = ap.parse_args()

    print("=" * 92)
    print("v3 扩展数据 mock 生成（本地 dev 专用；全部 data_source='mock'，不爬真实数据）")
    print("=" * 92)
    CS.ensure_schema()

    if a.target in ("hneg", "all"):
        print("\n[1] hneg（湿润多雨区口径）")
        fill_weather_ext("hneg", "humid", seed=7)
        fill_geology("hneg", "humid")
        fill_traffic("hneg", "humid", date(2026, 1, 1), a.traffic_days, seed=17)
        conn, cur = _cur()
        try:
            CS._exec(cur, "select distinct road_name from patrol_risk_point where tenant_code='hneg'", )
            roads = [dict(r)["road_name"] for r in cur.fetchall() if dict(r)["road_name"]]
        finally:
            conn.close()
        fill_utility("hneg", "humid", roads or [], seed=19)
        fill_segment_city("hneg")

    if a.target in ("qa-demo", "all"):
        print("\n[2] qa-demo（干旱高温沙漠区口径 · 卡塔尔演示租户）")
        seed_qa_tenant("qa-demo")
        fill_segment_city("qa-demo", cities=QATAR_CITIES, province="卡塔尔")

    print("\n完成。提示：以上全部为 mock（data_source='mock'），前端会显示 MOCK 水印；"
          "接真实数据后按 region_code+day 覆盖即可。")


if __name__ == "__main__":
    main()
