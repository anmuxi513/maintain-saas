# -*- coding: utf-8 -*-
"""病害成因分析 · 路段聚合与程序化特征工程（WP2）

设计要点（对应提示词）：
  §3.1 三段式的"第二步/第三步"所需的**量化证据全部在这里算**，LLM 只负责表述；
  §3.3 滞后扫描（0~30 天）+ 前移相关检伪；
  §3.3.1 强降雨阈值相对化 → 用 cause_store 已按区域×季节打好的 P85/P90/P95/P99 标签，
        并对 P85/P90/P95 三档做**敏感性检验**；
  §3.5 养护数据分层：用"补丁类点位"作养护痕迹，按经纬度 ±20m 做位置匹配；
  §3.7 水荷耦合：按"降雨∩假期 / 仅降雨 / 仅假期 / 都无"四类日均增量算超加性。

实测数据形态（tenant=hneg，2026-09-15）：
  - 桩号是**区段标识**（如 G4_K1506、K1230+000-K1529+000），每条路 15~160 个；
  - 经纬度 100% 有值 → 精细化匹配用 lon/lat，聚合主键用 (road_name, stake)；
  - 病害窗 2025-12-26~2026-09-10（259 天，154 天有病害）。
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date, timedelta

from app import db
from app.services import cause_dict
from app.services import cause_holiday
from app.services import cause_region
from app.services import cause_store

# 分析窗口内用于滞后扫描的气象变量（名称 → 取值函数说明）
# v3 补充：昼夜温差 / 湿度 / 露点 / 路表温度 / 风沙（无数据时整列为 0，不会伪造显著性）
WEATHER_VARS = ("rainfall_mm", "rain_streak", "rain_streak_mm", "tmin", "tmax",
                "temp_drop_24h", "is_freeze_thaw", "is_hot", "is_heavy_rain", "holiday_load",
                "diurnal_range", "humidity_avg", "road_temp_max", "wind_speed", "is_dust_day")
# 显著相关的最低门槛（样本 n>=30 时 |r|>=0.2 作为"弱显著"下限）
R_SIG = 0.20
MIN_SAMPLES = 30
MAX_LAG = 30
PATCH_TOL_M = 20.0

# 区域判定指标缓存：{(tenant, data_source): metrics}
_HIST_METRICS: dict[tuple, dict] = {}


def region_metrics_history(tenant: str, data_source: str = "mock") -> dict:
    """区域判定（第零步）所需的年指标 —— **必须用全量历史气象序列**算，
    不能用路段窗口（通常不足 1 年，会把"年降雨/年冻融次数"算成半年值）。"""
    key = (tenant, data_source)
    if key not in _HIST_METRICS:
        try:
            rows = cause_store.weather_series(tenant, None, None, data_source)
        except Exception:  # noqa: BLE001
            rows = []
        _HIST_METRICS[key] = cause_region.metrics_from_weather(rows)
    return _HIST_METRICS[key]


def traffic_summary(rows: list[dict], hot_days: set) -> dict:
    """分时段车流摘要 + **高温时段 × 重载时段的重叠分析**（v3 §3.4.6(7) 干旱区关键判据）"""
    if not rows:
        return {}
    day_vol: dict = defaultdict(int)
    vol_total = heavy_total = heavy_hot = heavy_cool = night_heavy = 0.0
    for r in rows:
        d = r["day"] if isinstance(r["day"], date) else date.fromisoformat(str(r["day"])[:10])
        hour = int(r.get("hour") or 0)
        vol = int(r.get("volume") or 0)
        hv = vol * float(r.get("heavy_ratio") or 0)
        day_vol[d] += vol
        vol_total += vol
        heavy_total += hv
        if d in hot_days:
            if 11 <= hour <= 16:
                heavy_hot += hv
            elif hour <= 6:
                heavy_cool += hv
        if hour <= 6 or hour >= 22:
            night_heavy += hv
    overlap = ("高温时段（11~16 时）与重载通行的重叠被压缩，重载更多落在夜间/清晨 → "
               "不可用『白天高温 + 全天重载』简单叠加，须按时变重叠分析"
               if heavy_cool > heavy_hot else
               "高温时段仍有显著重载通行 → 存在高温—重载耦合窗口")
    return {
        "days": len(day_vol),
        "avg_daily_volume": int(vol_total / max(1, len(day_vol))),
        "avg_heavy_share": round(heavy_total / vol_total, 3) if vol_total else 0.0,
        "night_heavy_share": round(night_heavy / heavy_total, 3) if heavy_total else 0.0,
        "hot_days": len(hot_days),
        "heavy_volume_hot_hours": int(heavy_hot),
        "heavy_volume_cool_hours": int(heavy_cool),
        "overlap_note": overlap,
    }


# ---------------- 桩号 / 经纬度 ----------------

def parse_stake(s: str) -> dict:
    """桩号 → 数值里程（米）。支持 G4_K1506 / K1230+000-K1529+000 / K12+500 / K12 / 12+500。"""
    import re
    raw = str(s or "").strip()
    out = {"raw": raw, "road": "", "start_m": None, "end_m": None, "kind": "unparsed"}
    if not raw:
        return out
    # 道路前缀（G4_ / S20_ / 京港澳高速_ ...）
    m = re.match(r"^([A-Za-z]+\d*|[\u4e00-\u9fff]+)[_\-](.+)$", raw)
    body = m.group(2) if m else raw
    if m:
        out["road"] = m.group(1)

    def _num(txt: str):
        """K1506 / K12+500 / 12+500 / 1506.5 → 米"""
        t = txt.strip()
        mm = re.match(r"^[Kk]?\s*(\d+(?:\.\d+)?)\s*\+\s*(\d+(?:\.\d+)?)$", t)
        if mm:
            return float(mm.group(1)) * 1000 + float(mm.group(2))
        mm = re.match(r"^[Kk]?\s*(\d+(?:\.\d+)?)$", t)
        if mm:
            v = float(mm.group(1))
            # G4_K1506 这类"只有公里"写法 → 视为 K1506 处
            return v * 1000 if v < 100000 else v
        mm = re.match(r"^[Kk]?\s*(\d+)\s*[＋+]\s*(\d+)$", t)
        if mm:
            return float(mm.group(1)) * 1000 + float(mm.group(2))
        return None

    # 区间 K1230+000-K1529+000
    rng = re.split(r"\s*[-~—至]\s*", body)
    if len(rng) == 2:
        a, b = _num(rng[0]), _num(rng[1])
        if a is not None and b is not None:
            out.update({"start_m": min(a, b), "end_m": max(a, b), "kind": "range"})
            return out
    v = _num(body)
    if v is not None:
        out.update({"start_m": v, "end_m": v, "kind": "point"})
    return out


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    """两点球面距离（米）"""
    if None in (lat1, lon1, lat2, lon2):
        return float("inf")
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# ---------------- 取数与聚合 ----------------

_POINT_SQL_PG = """
    select p.risk_id, p.road_name, p.stake, p.risk_time, p.dispose_type, p.longitude, p.latitude,
           p.risk_level, coalesce(m.disease_name, cast(p.children_risk_type as text)) as dname
    from patrol_risk_point p
    left join bvr_risk_type_map m on m.risk_type = cast(p.children_risk_type as text)
    where p.tenant_code = %s
"""


def _to_point(d: dict) -> dict:
    """数据库行 → 点位字典（形态/范围/补丁标记一次性算好，供聚合与单点模式共用）"""
    rt = d.get("risk_time")
    d["day"] = (rt.date() if hasattr(rt, "date") else date.fromisoformat(str(rt)[:10]))
    d["morph"] = cause_dict.morph_of(d.get("dname"))
    d["scope"] = cause_dict.scope_of(d.get("dname"))
    d["is_patch"] = cause_dict.is_patch(d.get("dname"))
    d["risk_id"] = str(d.get("risk_id") or "")
    return d


def load_points(tenant: str, limit: int = 0) -> list[dict]:
    """取租户全部病害点位（含字典名/处置/经纬度/时间/risk_id）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = _POINT_SQL_PG + (" order by p.risk_time limit %s" if limit else "")
        cur.execute(sql.replace("%s", "%s" if db.is_pg() else "?"),
                    (tenant, limit) if limit else (tenant,))
        return [_to_point(dict(r)) for r in cur.fetchall()]
    finally:
        conn.close()


# ---------------------------------------------------------------- 单点模式（第 2 条）
#
# 目的：大屏点**单条病害**时也能拿到该病害的成因分析（不再只能拿到"所属桩号区段"的）。
#
# 设计取舍
#   · **不新写分析逻辑**：特征集仍是 `build_features` 的产物（区段上下文），
#     只是在上面追加"目标点位"这一块程序算出的事实，随后走的仍是同一套内核与补充包
#     （cause_pack / cause_validate / cause_visual），提示词模板也只多一段说明。
#   · **结果互不覆盖**：单点模式的 segment_id 用 `道路|桩号|risk:<risk_id>`，
#     与区段级的 `道路|桩号` 是两条不同的记录，落库时不会互相覆盖。
#   · **租户隔离是红线**：取目标点位时 SQL 同时限定 `tenant_code` 与 `risk_id`；
#     即便调用方拿到别的租户的 risk_id，也一定查不到（当 404 处理，绝不跨租户读数）。

#: 单点模式的 segment_id 形式（与区段级可区分）
RISK_ID_SEP = "|risk:"


def risk_segment_id(road_name: str, stake: str, risk_id: str) -> str:
    """单点模式的分析单元 id：`道路|桩号|risk:<risk_id>`"""
    return f"{road_name or '未知道路'}|{stake or '无桩号'}{RISK_ID_SEP}{risk_id}"


def is_risk_segment_id(segment_id: str) -> bool:
    """判断一个 segment_id 是否是单点模式（前端/接口用它区分口径）"""
    return RISK_ID_SEP in str(segment_id or "")


def risk_id_of(segment_id: str) -> str:
    """从单点模式的 segment_id 取回 risk_id（不是单点模式则返回空串）"""
    s = str(segment_id or "")
    return s.split(RISK_ID_SEP, 1)[1] if RISK_ID_SEP in s else ""


def find_risk_point(tenant: str, risk_id: str, points: list[dict] | None = None) -> dict | None:
    """按 (tenant_code, risk_id) 取单条病害点位。

    ★ 租户隔离：SQL 里**同时**限定 tenant_code 与 risk_id。跨租户传入同一个 risk_id
    必然查不到（返回 None → 接口 404），绝不会读到别的租户的病害。
    """
    rid = str(risk_id or "").strip()
    if not rid:
        return None
    if points is not None:      # 已加载的点位表（调用方保证来自本租户）
        return next((p for p in points if str(p.get("risk_id") or "") == rid), None)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = _POINT_SQL_PG + " and p.risk_id = %s"
        cur.execute(sql.replace("%s", "%s" if db.is_pg() else "?"), (tenant, rid))
        row = cur.fetchone()
        return _to_point(dict(row)) if row else None
    finally:
        conn.close()


def _nearest_patch_m(seg_pts: list[dict], target: dict) -> float:
    """目标点位到区段内最近"补丁/修补痕迹"点位的球面距离（米）；无痕迹返回 -1"""
    lat, lon = target.get("latitude"), target.get("longitude")
    if lat is None or lon is None:
        return -1.0
    d = [haversine_m(float(lat), float(lon), float(p["latitude"]), float(p["longitude"]))
         for p in seg_pts
         if p.get("is_patch") and p.get("latitude") is not None and p.get("longitude") is not None]
    return round(min(d), 1) if d else -1.0


def build_risk_segment(tenant: str, risk_id: str,
                       points: list[dict] | None = None) -> tuple[dict, dict]:
    """构造"单条病害"分析单元：目标点位 + 其所属桩号区段（作为上下文）。

    返回 (segment, target)；segment 可直接交给 `build_features`（其 segment_id 已是新形式）。
    取不到目标点位（不存在 / 不属于该租户 / 不是路面病害因而没有桩号区段）→ 抛 LookupError，
    接口层按 404 处理。
    """
    pts = points if points is not None else load_points(tenant)
    rid = str(risk_id or "").strip()
    target = next((p for p in pts if str(p.get("risk_id") or "") == rid), None)
    if target is None:
        raise LookupError(f"该租户下不存在病害点位 risk_id={rid}（跨租户不可见）")
    if target["scope"] != cause_dict.SCOPE_ROAD:
        raise LookupError(f"点位 risk_id={rid} 不是路面病害（形态 {target.get('dname')}），"
                          f"没有可用的桩号区段上下文")
    road = str(target.get("road_name") or "未知道路")
    stake = str(target.get("stake") or "无桩号")
    segs = aggregate_segments(pts, min_points=1)
    ctx = next((s for s in segs if s["road_name"] == road and s["stake"] == stake), None)
    if ctx is None:      # 理论不可达（aggregate_segments 必含该点），兜底成"单点区段"
        ctx = {"segment_id": f"{road}|{stake}", "road_name": road, "stake": stake,
               "stake_kind": "point", "stake_start_m": None, "stake_end_m": None,
               "points": 1, "by_morph": {}, "patch_points": 0, "dispose_points": 0,
               "level_heavy": 0, "active_days": 1, "first_day": target["day"],
               "last_day": target["day"], "centroid": None}
    seg = dict(ctx)
    seg["context_segment_id"] = ctx["segment_id"]      # 上下文（区段级）单元 id
    seg["segment_id"] = risk_segment_id(road, stake, rid)
    seg["analysis_unit"] = "risk"
    seg["risk_id"] = rid
    return seg, target


def risk_context(seg_pts: list[dict], target: dict, context_segment_id: str) -> dict:
    """单点模式的"目标病害"事实块（**全部程序计算**，不含推断）。

    只回答"这一条病害本身是什么、在区段里处于什么位置"，
    成因归因仍由同一套内核/补充包依据**区段上下文 + 本块事实**完成，不在这里下结论。
    """
    ordered = sorted(seg_pts, key=lambda p: (p["day"], str(p.get("risk_id") or "")))
    rid = str(target.get("risk_id") or "")
    rank = next((i + 1 for i, p in enumerate(ordered)
                 if str(p.get("risk_id") or "") == rid), None)
    same_morph = sum(1 for p in ordered if p.get("morph") == target.get("morph"))
    days = [p["day"] for p in ordered]
    return {
        "context_segment_id": context_segment_id,
        "risk_id": rid,
        "disease_name": target.get("dname") or "",
        "morph": target.get("morph") or "",
        "risk_level": target.get("risk_level"),
        "dispose_type": target.get("dispose_type") or "",
        "day": target["day"].isoformat(),
        "latitude": target.get("latitude"), "longitude": target.get("longitude"),
        "is_patch": bool(target.get("is_patch")),
        "rank_in_context": rank, "context_points": len(ordered),
        "same_morph_in_context": same_morph,
        "same_morph_share": round(same_morph / len(ordered), 3) if ordered else None,
        "days_from_context_first": (target["day"] - days[0]).days if days else None,
        "days_from_context_last": (target["day"] - days[-1]).days if days else None,
        "nearest_patch_m": _nearest_patch_m(seg_pts, target),
        "note": ("目标病害点位自身属性由程序取值；成因判定仍基于其所属桩号区段的聚合特征"
                 "（判据所需样本量由区段提供）"),
    }


def risk_label(stake: str) -> str:
    """单点模式的分析单元中文口径（写进结果与自然语言）"""
    return f"单条病害（含所属区段 {stake or '无桩号'} 上下文）"



def aggregate_segments(points: list[dict], min_points: int = 30) -> list[dict]:
    """按 (road_name, stake) 聚合为分析单元（实测：桩号是区段标识，粒度合适）"""
    segs: dict[tuple, dict] = {}
    dropped = 0
    for p in points:
        if p["scope"] != cause_dict.SCOPE_ROAD:
            dropped += 1
            continue
        key = (str(p.get("road_name") or "未知道路"), str(p.get("stake") or "无桩号"))
        s = segs.setdefault(key, {
            "road_name": key[0], "stake": key[1], "points": 0, "by_morph": {},
            "patch_points": 0, "dispose_points": 0, "level_heavy": 0,
            "days": set(), "lat_sum": 0.0, "lon_sum": 0.0, "geo_n": 0,
            "first_day": None, "last_day": None, "morph_points": [],
        })
        s["points"] += 1
        if p["morph"]:
            s["by_morph"][p["morph"]] = s["by_morph"].get(p["morph"], 0) + 1
        if p["is_patch"]:
            s["patch_points"] += 1
        else:
            s["morph_points"].append(p)
        if p.get("dispose_type") not in (None, ""):
            s["dispose_points"] += 1
        if str(p.get("risk_level")) in ("3", "重", "严重"):
            s["level_heavy"] += 1
        s["days"].add(p["day"])
        if p.get("latitude") is not None and p.get("longitude") is not None:
            s["lat_sum"] += float(p["latitude"])
            s["lon_sum"] += float(p["longitude"])
            s["geo_n"] += 1
        d0, d1 = p["day"], p["day"]
        s["first_day"] = d0 if s["first_day"] is None or d0 < s["first_day"] else s["first_day"]
        s["last_day"] = d1 if s["last_day"] is None or d1 > s["last_day"] else s["last_day"]
    out = []
    for (road, stake), s in segs.items():
        if s["points"] < min_points:
            continue
        st = parse_stake(stake)
        seg_id = f"{road}|{stake}"
        out.append({
            "segment_id": seg_id, "road_name": road, "stake": stake,
            "stake_kind": st["kind"], "stake_start_m": st["start_m"], "stake_end_m": st["end_m"],
            "points": s["points"], "by_morph": dict(sorted(s["by_morph"].items(), key=lambda x: -x[1])),
            "patch_points": s["patch_points"], "dispose_points": s["dispose_points"],
            "level_heavy": s["level_heavy"], "active_days": len(s["days"]),
            "first_day": s["first_day"], "last_day": s["last_day"],
            "centroid": (round(s["lat_sum"] / s["geo_n"], 6), round(s["lon_sum"] / s["geo_n"], 6)) if s["geo_n"] else None,
        })
    out.sort(key=lambda x: -x["points"])
    return out


def segment_points(points: list[dict], road_name: str, stake: str) -> list[dict]:
    return [p for p in points
            if str(p.get("road_name") or "未知道路") == road_name and str(p.get("stake") or "无桩号") == stake
            and p["scope"] == cause_dict.SCOPE_ROAD]


# ---------------- 统计工具 ----------------

def pearson(x: list[float], y: list[float]) -> float:
    n = min(len(x), len(y))
    if n < 3:
        return 0.0
    x, y = x[:n], y[:n]
    mx, my = statistics.fmean(x), statistics.fmean(y)
    sx = math.sqrt(sum((v - mx) ** 2 for v in x))
    sy = math.sqrt(sum((v - my) ** 2 for v in y))
    if sx == 0 or sy == 0:
        return 0.0
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy)


def dense_series(counts: dict, start: date, end: date) -> tuple[list[date], list[float]]:
    days, vals = [], []
    d = start
    while d <= end:
        days.append(d)
        vals.append(float(counts.get(d, 0)))
        d += timedelta(days=1)
    return days, vals


def lag_scan(y: list[float], v: list[float], max_lag: int = MAX_LAG) -> dict:
    """滞后扫描 + 前移检伪（提示词 §3.3）。

    滞后 r(k) = corr(y[t], v[t-k])，k=0..max_lag（"过去 k 天的诱因"，k>0 表示诱因在先）；
    前移 r_lead(k) = corr(y[t], v[t+k])，k=1..max_lag。
    若滞后与前移同时显著且同号 → 判为共同趋势（伪相关），不作为因果证据。
    """
    n = len(y)
    lag_r = {}
    for k in range(0, max_lag + 1):
        if n - k < MIN_SAMPLES:
            continue
        lag_r[k] = round(pearson(y[k:], v[:n - k]), 3)
    lead_r = {}
    for k in range(1, max_lag + 1):
        if n - k < MIN_SAMPLES:
            continue
        lead_r[k] = round(pearson(y[:n - k], v[k:]), 3)
    peak_lag = max(lag_r, key=lambda k: abs(lag_r[k])) if lag_r else None
    peak_lead = max(lead_r, key=lambda k: abs(lead_r[k])) if lead_r else None
    r_lag = lag_r.get(peak_lag, 0.0) if peak_lag is not None else 0.0
    r_lead = lead_r.get(peak_lead, 0.0) if peak_lead is not None else 0.0
    pseudo = bool(abs(r_lag) >= R_SIG and abs(r_lead) >= R_SIG and (r_lag * r_lead) > 0)
    return {
        "peak_lag_days": peak_lag, "peak_lag_r": r_lag,
        "peak_lead_days": peak_lead, "peak_lead_r": r_lead,
        "r0": lag_r.get(0), "lag_curve": lag_r,
        "significant": bool(abs(r_lag) >= R_SIG),
        "pseudo_corr": pseudo,
        "samples": n,
    }


# ---------------- 事件对齐 / 耦合 / 养护匹配 ----------------

def rain_lag_windows(days: list[date], counts_by_day: dict, weather: dict, tags: list[dict]) -> dict:
    """强降雨事件后的病害增量（提示词：水损害滞后 7~21 天）"""
    heavy_days = [w["day"] for w in tags if w.get("is_heavy_rain")]
    base_daily = (sum(counts_by_day.values()) / len(days)) if days else 0.0
    win = {"7-21": (7, 21), "0-6": (0, 6), "22-30": (22, 30)}
    out = {"heavy_days": len(heavy_days), "baseline_daily": round(base_daily, 2), "windows": {}}
    for label, (a, b) in win.items():
        tot = n = 0
        for hd in heavy_days:
            for k in range(a, b + 1):
                d = hd + timedelta(days=k)
                if d in counts_by_day or (days and days[0] <= d <= days[-1]):
                    tot += counts_by_day.get(d, 0)
                    n += 1
        mean_daily = round(tot / n, 2) if n else 0.0
        out["windows"][label] = {
            "mean_daily_increment": mean_daily, "days": n,
            "ratio_vs_baseline": round(mean_daily / base_daily, 2) if base_daily else None,
        }
    return out


def freeze_thaw_alignment(days: list[date], counts_by_day: dict, tags: list[dict]) -> dict:
    """冻融日 / 低温骤降日后的增量（提示词：冻融破坏常在融雪期集中显现）"""
    def _after(flag_pred, a, b):
        ev = [w["day"] for w in tags if flag_pred(w)]
        tot = n = 0
        for ed in ev:
            for k in range(a, b + 1):
                d = ed + timedelta(days=k)
                tot += counts_by_day.get(d, 0)
                n += 1
        return {"events": len(ev), "mean_daily_increment": round(tot / n, 2) if n else 0.0, "days": n}

    return {
        "freeze_thaw": _after(lambda w: w.get("is_freeze_thaw"), 0, 15),
        "cold_snap_8c": _after(lambda w: (w.get("temp_drop_24h") or 0) >= 8, 0, 10),
        "hot_32c": _after(lambda w: w.get("is_hot"), 0, 15),
    }


def water_load_coupling(counts_by_day: dict, tags: list[dict], holidays: dict) -> dict:
    """水荷耦合超加性（提示词 §3.7）：实际增量(雨∩假) vs 增量(仅雨)+增量(仅假)"""
    sums = {"rain_holiday": [0, 0], "rain_only": [0, 0], "holiday_only": [0, 0], "neither": [0, 0]}
    for w in tags:
        d = w["day"]
        rain = bool(w.get("is_heavy_rain"))
        hd = holidays.get(d.isoformat(), {})
        hol = bool(hd.get("is_holiday")) and (hd.get("traffic_level") == "高")
        key = ("rain_holiday" if (rain and hol) else
               "rain_only" if rain else
               "holiday_only" if hol else "neither")
        sums[key][0] += counts_by_day.get(d, 0)
        sums[key][1] += 1
    means = {k: (round(v[0] / v[1], 2) if v[1] else 0.0) for k, v in sums.items()}
    both, ro, ho = means["rain_holiday"], means["rain_only"], means["holiday_only"]
    denom = ro + ho
    ratio = round(both / denom, 2) if denom > 0 else None
    return {
        "days": {k: v[1] for k, v in sums.items()},
        "mean_daily_increment": means,
        "superadditive": bool(denom > 0 and both > denom),
        "coupling_ratio": ratio,
    }


def maintenance_match(pts: list[dict], tol_m: int = PATCH_TOL_M) -> dict:
    """养护痕迹匹配（提示词 §3.5 第一步）：病害点是否落在补丁痕迹 ±20m 内"""
    patches = [p for p in pts if p["is_patch"]]
    others = [p for p in pts if not p["is_patch"] and p["morph"]]
    on_patch = edge = new = geo_missing = 0
    for o in others:
        if o.get("latitude") is None or o.get("longitude") is None:
            geo_missing += 1
            continue
        dmin = min((haversine_m(o["latitude"], o["longitude"], q["latitude"], q["longitude"])
                    for q in patches if q.get("latitude") is not None), default=float("inf"))
        if dmin <= tol_m:
            on_patch += 1
        elif dmin <= tol_m * 3:
            edge += 1
        else:
            new += 1
    total = on_patch + edge + new
    return {
        "patch_points": len(patches), "tolerance_m": tol_m,
        "on_patch": on_patch, "edge": edge, "new": new, "geo_missing": geo_missing,
        "failure_ratio": round(on_patch / total, 3) if total else None,
        "repeated_maintenance_alert": len(patches) >= 3,
        "has_maintenance_history": len(patches) > 0,
    }


def time_quality(counts: dict, window_days: int) -> dict:
    """病害"发现时间"可信度体检（实测发现的重大限制）

    实测（tenant=hneg，81,614 点）：154 天分布，单日最大 11,282（13.8%），
    Top3 天占 32.4%、Top10 天占 62.1%，而同段同日扎堆可达 379 点、同日时刻跨 13 小时；
    且 crt_time 全部为同步入库日（我们从 BVR 一次性同步）。
    → risk_time 更像"批量录入/复核时间"，而非逐日现场发现时间。

    影响：提示词 §3.3 的滞后扫描（水损害滞后 7~21 天）依赖真实发现时间；
    批次化时间会把滞后信号淹没，因此这类路段的相关性结论**不可作为因果证据**，必须在结论中声明。
    """
    ns = sorted(counts.values(), reverse=True)
    total = sum(ns)
    if not ns or total == 0:
        return {"verdict": "unknown", "days_with_disease": 0}
    med = statistics.median(ns)
    top1 = ns[0] / total
    top3 = sum(ns[:3]) / total
    top10 = sum(ns[:10]) / total
    spike = (ns[0] / med) if med else float("inf")
    batch = bool(top3 > 0.25 or spike > 10)
    return {
        "verdict": "batch" if batch else "daily",
        "days_with_disease": len(ns),
        "window_days": window_days,
        "max_daily": ns[0], "median_daily": med,
        "spike_ratio": round(spike, 1) if med else None,
        "top1_share": round(top1, 3), "top3_share": round(top3, 3), "top10_share": round(top10, 3),
        "note": ("时间呈批次分布：滞后扫描（水损害 7~21 天等）不可作为因果证据，"
                 "需先向数据方确认 risk_time 口径（发现时间 or 录入/复核时间）") if batch else "时间分布接近逐日发现",
    }


def threshold_sensitivity(days: list[date], y: list[float], tags: list[dict]) -> dict:
    """阈值敏感性检验（提示词 §3.3.1(6)）：P85/P90/P95 三档下"强降雨"与增量的相关性

    说明：相关系数本身不受阈值影响（§3.3.1(7)），这里检验的是**离散事件标签**的敏感度：
    三档下若 r 量级接近且同号 → 结论稳健；差异大 → 须在结论中声明阈值敏感性。
    """
    out = {}
    for label, key in (("P85", "is_heavy_rain"), ("P90", "p90_mm"), ("P95", "p95_mm")):
        if key == "is_heavy_rain":
            v = [1.0 if w.get("is_heavy_rain") else 0.0 for w in tags]
        else:
            thr = next((w.get(key) for w in tags if w.get(key) is not None), None)
            v = [1.0 if (thr is not None and (w.get("rainfall_mm") or 0) >= float(thr)) else 0.0 for w in tags]
        out[label] = round(pearson(y, v), 3)
    vals = [abs(v) for v in out.values()]
    out["robust"] = bool(vals and (max(vals) - min(vals)) <= 0.15)
    return out


# ---------------- 组装 ----------------

def digest(feat: dict) -> dict:
    """特征摘要（给前端展示用，去掉逐日序列等大字段，保留可核验的程序指标）。"""
    d = feat.get("disease") or {}
    lag = {}
    for k, v in (feat.get("lag_scan") or {}).items():
        if v.get("significant"):
            lag[k] = {"lag_days": v.get("peak_lag_days"), "r": v.get("peak_lag_r"),
                      "lead_r": v.get("peak_lead_r"), "pseudo": v.get("pseudo_corr")}
    return {
        "segment_id": feat.get("segment_id"),
        "window": feat.get("window"),
        "disease": {k: v for k, v in d.items() if k != "daily_series"},
        "weather_context": feat.get("weather_context"),
        "time_quality": feat.get("time_quality"),
        "lag_significant": lag,
        "event_alignment": feat.get("event_alignment"),
        "water_load_coupling": feat.get("water_load_coupling"),
        "maintenance": feat.get("maintenance"),
        "threshold_sensitivity": feat.get("threshold_sensitivity"),
        "data_availability": feat.get("data_availability"),
    }


def build_features(tenant: str, segment: dict, points: list[dict] | None = None,
                   weather: list[dict] | None = None, holidays: dict | None = None,
                   data_source: str = "mock", target_point: dict | None = None) -> dict:
    """单个路段（或单条病害）的完整特征包（供 WP3 组 prompt）。

    `target_point` 仅在**单点模式**下传入（segment 由 `build_risk_segment` 构造）：
    此时特征集 = 目标点位本身 + 其所属桩号区段（作为上下文），
    统计/滞后扫描等仍按区段算（单点只有一个日期，无法做滞后扫描），
    额外追加 `analysis_unit` 与 `risk_context` 两块**程序算的事实**。
    """
    pts = points if points is not None else load_points(tenant)
    seg_pts = segment_points(pts, segment["road_name"], segment["stake"])
    start, end = segment["first_day"], segment["last_day"]
    counts: dict[date, int] = {}
    for p in seg_pts:
        counts[p["day"]] = counts.get(p["day"], 0) + 1
    days, y = dense_series(counts, start, end)

    w = weather if weather is not None else cause_store.weather_series(tenant, start, end, data_source)
    hd = holidays if holidays is not None else cause_store.holiday_map(start, end, data_source)
    # 包日历覆盖（真日历年：免费通行/禁行/调休补班）优先于库里的 mock 日历；
    # 包声明了某年日历 → **该年以包为准**（清掉该年库里与之冲突的假期，避免"端午/端午节"这类重复）
    try:
        from app.services import cause_pack as _cp
        _reg = _cp.default_registry()
        _packs, _ = _cp.select(_reg, {"climate_type": []}, cause_store.tenant_packs(tenant))
        _merged = _cp.merge(_packs)
        _cal = _cp.holiday_overlay(_merged)
        if _cal:
            _years = {iso[:4] for iso in _cal}
            hd = {iso: row for iso, row in hd.items()
                  if iso[:4] not in _years or iso in _cal}
            for _iso, _row in _cal.items():
                base = dict(hd.get(_iso) or {})
                base.update(_row)
                hd[_iso] = base
    except Exception:  # noqa: BLE001 —— 包异常不得影响特征计算
        pass
    # ---- v3 扩展数据（mock 或真实，靠 data_source 区分）：市州归属 / 地质属性 / 管网档案 / 分时段车流 ----
    city = cause_store.segment_city_of(tenant, segment["road_name"], segment["stake"]) or {}
    geo = cause_store.geology_for(tenant, city.get("city_code", "")) or {}
    util = cause_store.utility_for(tenant, segment["road_name"], segment["stake"])
    traffic_rows = cause_store.traffic_window(tenant, start, end)
    hot_days = {(x["day"] if isinstance(x["day"], date) else date.fromisoformat(str(x["day"])[:10]))
                for x in w if float(x.get("road_temp_max") or 0) > 70}
    traffic = traffic_summary(traffic_rows, hot_days)

    tags = []
    for x in w:
        d = x["day"] if isinstance(x["day"], date) else date.fromisoformat(str(x["day"])[:10])
        h = hd.get(d.isoformat(), {})
        load = {"高": 1.0, "中": 0.5, "低": 0.0}.get(h.get("traffic_level"), 0.0)
        tags.append({"day": d, **{k: x.get(k) for k in
                                  ("rainfall_mm", "rain_streak", "rain_streak_mm", "tmin", "tmax",
                                   "temp_drop_24h", "is_heavy_rain", "is_extreme_rain", "season",
                                   "p85_mm", "p90_mm", "p95_mm", "p99_mm",
                                   # v3 扩展列（无则为 None → 滞后扫描按 0 处理，不会伪造显著）
                                   "humidity_avg", "humidity_night", "dew_point", "road_temp_max",
                                   "diurnal_range", "wind_speed", "evaporation_mm",
                                   "cum_rain_30d", "cum_evap_30d")},
                     "is_freeze_thaw": bool(x.get("is_freeze_thaw")), "is_hot": bool(x.get("is_hot")),
                     "is_dew": bool(x.get("is_dew")), "is_dust_day": bool(x.get("is_dust_day")),
                     "is_extreme_hot": bool(x.get("is_extreme_hot")),
                     "is_large_diurnal": bool(x.get("is_large_diurnal")),
                     "holiday_load": load, "is_holiday": bool(h.get("is_holiday")),
                     "traffic_level": h.get("traffic_level"), "holiday_name": h.get("holiday_name")})
    timeline = {t["day"]: t for t in tags}
    n = len(days)
    y_aligned = [float(counts.get(d, 0)) for d in days]
    v_aligned = {var: [float((timeline.get(d) or {}).get(var) or 0) for d in days] for var in WEATHER_VARS}

    lag = {var: lag_scan(y_aligned, v_aligned[var]) for var in WEATHER_VARS}
    # 显著且非伪相关的变量按 |r| 排序
    real = {k: v for k, v in lag.items()
            if v["significant"] and not v["pseudo_corr"] and v["peak_lag_days"] not in (None,)}
    ranking = sorted(real.items(), key=lambda kv: -abs(kv[1]["peak_lag_r"]))

    feat = {
        "tenant_code": tenant,
        "segment_id": segment["segment_id"],
        "road_name": segment["road_name"], "stake": segment["stake"],
        "window": {"start": start.isoformat(), "end": end.isoformat(), "days": n,
                   "active_days": len(counts)},
        "disease": {
            "total": len(seg_pts), "by_morph": segment["by_morph"],
            "patch_points": segment["patch_points"], "dispose_points": segment["dispose_points"],
            "level_heavy": segment["level_heavy"],
            "daily_mean": round(sum(counts.values()) / n, 2) if n else 0.0,
            "daily_max": max(counts.values()) if counts else 0,
            "daily_series": {d.isoformat(): c for d, c in sorted(counts.items())},
        },
        "weather_context": {
            "rain_days": sum(1 for t in tags if t["rainfall_mm"]),
            "heavy_rain_days": sum(1 for t in tags if t["is_heavy_rain"]),
            "extreme_rain_days": sum(1 for t in tags if t["is_extreme_rain"]),
            "max_streak": max((t["rain_streak"] or 0) for t in tags) if tags else 0,
            "freeze_thaw_days": sum(1 for t in tags if t["is_freeze_thaw"]),
            "hot_days": sum(1 for t in tags if t["is_hot"]),
            "cold_snap_8c_days": sum(1 for t in tags if (t["temp_drop_24h"] or 0) >= 8),
            "tmin_min": min((t["tmin"] for t in tags if t["tmin"] is not None), default=None),
            "tmax_max": max((t["tmax"] for t in tags if t["tmax"] is not None), default=None),
            "holiday_days": sum(1 for t in tags if t["is_holiday"]),
            # v3 扩展指标（窗口内；无数据则为 0/None → 判据按缺失处理）
            "humidity_avg": round(sum(float(t["humidity_avg"]) for t in tags
                                      if t.get("humidity_avg") is not None)
                                  / max(1, sum(1 for t in tags if t.get("humidity_avg") is not None)), 1)
            if any(t.get("humidity_avg") is not None for t in tags) else None,
            "dew_days": sum(1 for t in tags if t.get("is_dew")),
            "dust_days": sum(1 for t in tags if t.get("is_dust_day")),
            "road_temp_extreme_days": sum(1 for t in tags if t.get("is_extreme_hot")),
            "large_diurnal_days": sum(1 for t in tags if t.get("is_large_diurnal")),
            "max_cum_rain_30d": max((float(t.get("cum_rain_30d") or 0) for t in tags), default=0.0),
            "max_cum_evap_30d": max((float(t.get("cum_evap_30d") or 0) for t in tags), default=0.0),
            "thresholds": {"p85": tags[0].get("p85_mm") if tags else None,
                           "p90": tags[0].get("p90_mm") if tags else None,
                           "p95": tags[0].get("p95_mm") if tags else None,
                           "p99": tags[0].get("p99_mm") if tags else None},
            "data_source": data_source,
        },
        "lag_scan": lag,
        "lag_ranking": [{"var": k, "r": v["peak_lag_r"], "lag_days": v["peak_lag_days"]}
                        for k, v in ranking],
        "event_alignment": {
            "rain": rain_lag_windows(days, counts, {t["day"]: t for t in tags}, tags),
            "temperature": freeze_thaw_alignment(days, counts, tags),
        },
        "water_load_coupling": water_load_coupling(counts, tags, hd),
        "maintenance": maintenance_match(seg_pts),
        "threshold_sensitivity": threshold_sensitivity(days, y_aligned, tags),
        "time_quality": time_quality(counts, n),
    }
    # 数据可用性（v3 §5.1：分区必需项逐一声明，缺失必须置 false 而不是假定有值）
    tmax_ok = feat["weather_context"]["tmax_max"] is not None
    tmin_ok = feat["weather_context"]["tmin_min"] is not None
    feat["data_availability"] = {
        # —— v3 要求的 11 项 ——
        "rainfall": feat["weather_context"]["rain_days"] > 0,
        "temperature": tmin_ok,
        "diurnal_range": (tmax_ok and tmin_ok),
        "humidity": any(x.get("humidity_avg") is not None for x in w),
        "wind_sand": any(x.get("is_dust_day") is not None for x in w),
        "soil_chemistry": (geo.get("soil_salt_pct") is not None or geo.get("soil_sulfate_pct") is not None),
        "groundwater": geo.get("groundwater_depth_m") is not None,
        "holiday": feat["weather_context"]["holiday_days"] > 0,
        "maintenance": feat["maintenance"]["has_maintenance_history"],
        "utility_records": bool(util),
        "geology": bool(geo.get("soil_type") or geo.get("karst_degree") or geo.get("goaf_note")),
        # —— 台账/扩展侧补充项 ——
        "disease": True,
        "geometry": any(p.get("latitude") is not None for p in seg_pts),
        "direction_lane": False,      # 台账无方向/车道字段（已知缺口）
        "hourly_traffic": bool(traffic_rows),
        "data_source": data_source,
        "missing_note": "",
    }
    # 节假日三窗口与效应方向（v3 §3.4.6：方向由数据判定，不得预设为"加剧"）
    feat["holiday_analysis"] = cause_holiday.analyze(
        days, counts, timeline,
        list(hd.values()) if isinstance(hd, dict) else list(hd or []))
    # 区域判定所需的年指标（v3 第零步：由**全量历史**气象算，不由模型猜）+ 地质属性
    rm = dict(region_metrics_history(tenant, data_source))
    for k, v in (("soil_type", geo.get("soil_type")), ("free_swell_rate_pct", geo.get("free_swell_rate_pct")),
                 ("liquid_limit_pct", geo.get("liquid_limit_pct")),
                 ("groundwater_depth_m", geo.get("groundwater_depth_m")),
                 ("soil_salt_pct", geo.get("soil_salt_pct")),
                 ("soil_sulfate_pct", geo.get("soil_sulfate_pct")),
                 ("soil_chloride_ratio", geo.get("soil_chloride_ratio"))):
        if v not in (None, ""):
            rm[k] = v
    feat["region_metrics"] = rm
    feat["city"] = city
    feat["geology"] = geo
    feat["utility"] = util
    feat["traffic"] = traffic
    if util:
        feat["maintenance"]["utility_related"] = True
        feat["maintenance"]["utility_kinds"] = sorted({str(u.get("kind")) for u in util})
    notes = []
    if feat["time_quality"]["verdict"] == "batch":
        notes.append("病害时间呈批次分布（Top3 天占 "
                     f"{feat['time_quality']['top3_share']*100:.0f}%、单日最大 {feat['time_quality']['max_daily']} 点）"
                     "→ 滞后扫描结论不可作为因果证据，需先确认 risk_time 口径")
    if not feat["data_availability"]["maintenance"]:
        notes.append("该路段未见补丁/处置痕迹，无法区分新发与修补失效（记录缺失不等于未养护）")
    if feat["window"]["days"] < 365:
        notes.append(f"病害窗仅 {feat['window']['days']} 天（<1 年），未覆盖完整年周期，季节性结论受限")
    if data_source == "mock":
        notes.append("气象与节假日为 mock 数据（data_source=mock），结论仅用于链路演示")
    if feat["disease"]["total"] < 30:
        notes.append("路段样本量偏小，结论仅供参考")
    for k, label in (("humidity", "湿度/结露"), ("wind_sand", "风沙"), ("soil_chemistry", "土壤化学"),
                     ("groundwater", "地下水位"), ("utility_records", "管网与渗漏档案"),
                     ("hourly_traffic", "分时段车流")):
        if not feat["data_availability"].get(k):
            notes.append(f"缺 {label} 数据 → 相关判据无法加载（该项按缺失处理，不得补 0）")
    if not feat["data_availability"].get("direction_lane"):
        notes.append("台账无方向/车道字段 → 无法做同向对比与车道级归因")
    feat["data_availability"]["missing_note"] = "；".join(notes)
    # 分析单元口径（第 2 条）：区段模式 = 桩号区段；单点模式 = 单条病害（含所属区段上下文）。
    # 两种模式共用同一套内核与补充包，只是"分析单元"的说明与目标点位事实块不同。
    if segment.get("analysis_unit") == "risk":
        feat["analysis_unit"] = {
            "mode": "risk",
            "label": risk_label(segment.get("stake")),
            "risk_id": str(segment.get("risk_id") or ""),
            "context_segment_id": segment.get("context_segment_id") or "",
        }
        feat["risk_context"] = risk_context(seg_pts, target_point or {},
                                            segment.get("context_segment_id") or "")
    else:
        feat["analysis_unit"] = {
            "mode": "segment",
            "label": f"桩号区段 {segment.get('stake') or ''}".strip(),
            "risk_id": "",
            "context_segment_id": segment.get("segment_id") or "",
        }
    return feat
