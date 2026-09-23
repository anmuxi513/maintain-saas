# -*- coding: utf-8 -*-
"""卡塔尔养护决策大屏 · 只读聚合层（cockpit）。

定位
----
**只读**：本模块不写业务数据（除了建表与按需推算 `pavement_quality`），
所有数值都由程序计算；不调 LLM、不联网。

依赖
----
    pavement_quality   PCI/RQI/PQI 推算（本模块负责按需触发 compute_for_tenant）
    decay              1 年 / 3 年衰减曲线
    plan_catalog       百米桩切分 + 经济型/性能型方案 + 金额（金额由 price.py 算）
    cause_features     桩号解析（经 pavement_quality.stake_mileage 复用）
    weather_daily / hourly_traffic  趋势图的温度、降雨、交通量

路段口径（qa-demo）
-------------------
   `segment_id` = **道路名**（如 `Doha Corniche`）。卡塔尔演示租户共 6 条路 →
   路段列表 6 条、热力 6 条，与实施文档 §3.1 的验收口径一致。
   每条路的「桩号范围」由其点位的桩号集合推出（`pavement_quality.stake_extent_m`），
   长度 = 范围跨度（km）；百米桩切分按 100 m。

数据来源标记
------------
   返回里带 `data_source`（`mock`=演示数据 / `derived`=程序推算）与 `model_version`，
   前端据此展示「推算值 / 演示数据」水印。
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

from app import db
from app.services import cause_store
from app.services import decay
from app.services import i18n_dict as i18n
from app.services import pavement_quality as pq
from app.services import plan_catalog as pc

#: 演示数据来源标记（mock 脚本写入的行都带 src='mock'）
DATA_SOURCE_MOCK = "mock"

SEGMENT_ORG_DDL_PG = """
    CREATE TABLE IF NOT EXISTS segment_org (
        id BIGSERIAL PRIMARY KEY,
        tenant_code TEXT NOT NULL,
        road_name TEXT NOT NULL,
        org_name TEXT NOT NULL DEFAULT '',
        org_code TEXT NOT NULL DEFAULT '',
        region TEXT NOT NULL DEFAULT '',
        data_source TEXT NOT NULL DEFAULT 'mock',
        crt_time TIMESTAMPTZ DEFAULT now(),
        UNIQUE (tenant_code, road_name)
    )
"""
SEGMENT_ORG_DDL_SQLITE = """
    CREATE TABLE IF NOT EXISTS segment_org (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tenant_code TEXT NOT NULL,
        road_name TEXT NOT NULL,
        org_name TEXT NOT NULL DEFAULT '',
        org_code TEXT NOT NULL DEFAULT '',
        region TEXT NOT NULL DEFAULT '',
        data_source TEXT NOT NULL DEFAULT 'mock',
        crt_time TEXT DEFAULT (datetime('now','localtime')),
        UNIQUE (tenant_code, road_name)
    )
"""


# ============================== 基础设施 ==============================

def _ph() -> str:
    return "%s" if db.is_pg() else "?"


def ensure_schema() -> dict:
    """幂等建表：`segment_org`（管理单位）+ `pavement_quality`（评定指标）"""
    pq.ensure_schema()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(SEGMENT_ORG_DDL_PG if db.is_pg() else SEGMENT_ORG_DDL_SQLITE)
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return {"tables": ["segment_org", "pavement_quality"],
            "model_version": pq.MODEL_VERSION, "plan_version": pc.PLAN_VERSION}


def _fmt_stake(m) -> str:
    """里程（米）→ 桩号字符串，如 11500 → K11+500"""
    if m is None:
        return ""
    m = float(m)
    k = int(m) // 1000
    r = int(round(m - k * 1000))
    return f"K{k}+{r:03d}"


_POINT_SQL = """
    SELECT p.risk_id, p.risk_type, p.children_risk_type, p.risk_level,
           p.road_name, p.stake, p.longitude, p.latitude, p.image_url,
           p.dispose_type, p.risk_time,
           m.disease_name AS mapped_name, m.risk_type_name AS mapped_type_name,
           mc.disease_name AS mapped_child_name
    FROM patrol_risk_point p
    LEFT JOIN bvr_risk_type_map m ON m.risk_type = p.risk_type
    LEFT JOIN (
        SELECT children_risk_type, min(disease_name) AS disease_name
        FROM bvr_risk_type_map
        WHERE children_risk_type IS NOT NULL AND children_risk_type <> ''
        GROUP BY children_risk_type
    ) mc ON mc.children_risk_type = p.children_risk_type
    WHERE p.tenant_code = {ph}
"""


def _norm_point(row: dict) -> dict:
    """行 → 规范化点位。

    病害显示名口径：`children_risk_type` 若是**人类可读名称**（非纯数字 ID）则优先，
    否则按映射名兜底 —— 先按父类型 `risk_type` 查，**再按子类型 `children_risk_type` 查**
    （见下）。两者都没有才原样返回雪花 ID。
    """
    child = str(row.get("children_risk_type") or "").strip()
    mapped = str(row.get("mapped_name") or "").strip()
    mapped_child = str(row.get("mapped_child_name") or "").strip()
    if child and not child.replace(".", "").isdigit():
        display = child
    else:
        # ★ 为什么要第二级兜底：hneg G55 有 495 个点（17%）的 `risk_type='60193'` 是**父类型码**，
        #   在 bvr_risk_type_map 里查不到；而它们的 children_risk_type 是 100% 有名字的
        #   （'99601931' → 百米牌）。只查父类型时这 495 个点的病名会以雪花 ID 上屏，
        #   「段内病害构成」就会显示成一串数字。
        display = mapped or mapped_child or child
    code, std = pq.resolve_disease_code(display)
    rt = row.get("risk_time")
    day = rt.date() if hasattr(rt, "date") else (date.fromisoformat(str(rt)[:10]) if rt else None)
    disp = str(row.get("dispose_type") or "").strip()
    return {
        "risk_id": str(row.get("risk_id") or ""),
        "risk_type": row.get("risk_type") or "",
        "children_risk_type": row.get("children_risk_type") or "",
        "risk_level": int(row["risk_level"]) if row.get("risk_level") is not None else None,
        "road_name": row.get("road_name") or "",
        "stake": row.get("stake") or "",
        "longitude": float(row["longitude"]) if row.get("longitude") is not None else None,
        "latitude": float(row["latitude"]) if row.get("latitude") is not None else None,
        "image_url": row.get("image_url") or "",
        "dispose_type": disp,
        "risk_time": str(rt) if rt is not None else "",
        "day": day,
        "disease_code": code or pq.UNCLASSIFIED_CODE,
        "disease_name": display,
        "disease_std_name": std or display,
        "repaired": bool(disp),
    }


def load_points(tenant_code: str, road_name: str = "") -> list[dict]:
    """取租户（可限定道路）的规范化点位"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = _POINT_SQL.format(ph=_ph())
        args: list = [tenant_code]
        if road_name:
            sql += f" AND p.road_name = {_ph()}"
            args.append(road_name)
        sql += " ORDER BY p.risk_time"
        cur.execute(sql, tuple(args))
        return [_norm_point(dict(r)) for r in cur.fetchall()]
    finally:
        conn.close()


def _round_roads(points: list[dict]) -> dict:
    """点位 → {road: [points]}"""
    out: dict[str, list[dict]] = {}
    for p in points:
        road = str(p.get("road_name") or "").strip()
        if road:
            out.setdefault(road, []).append(p)
    return out


# ============================== 公里段（2D 路网层） ==============================
#
# 为什么单独一层：`pavement_quality` 的**实测**行是按公里评定的
# （hneg G55 实测 stake 形如 `G55_(K1975-K1976)`，model_version='bvr-rqi-kilo'），
# 而这张表**没有经纬度** —— 所以每个公里段在地图上的位置只能由**该段内病害点的质心**推出
# （段内无点时按相邻有质点段的里程线性插值），这样色带才会贴着真实路走。
#
# 桩号口径（数据实测）：
#   · `stake` 前缀与 `road_name` **有对不上的行**（G55 组里混着 `S20_K252`、`G72_K917`），
#     所以一律**按 road_name 分组、只认 stake 里 K 后面的数字**，不按前缀正则过滤。
#   · 同一公里有**上下行两条**评定记录（`G55_(K1976-K1975)` / `G55_(K1976-K1977)`）→
#     归一化成键 (k_lo, k_hi) 去重，色带值取两条的算术平均，两条原样放进 `records`。

_KM_RE = re.compile(r"K(\d+)")

#: PCI 分档（与前端色带上色口径一致）：≥95 绿 / 85~95 黄 / <85 红
PCI_TIER_GREEN = 95.0
PCI_TIER_YELLOW = 85.0


def km_index_of(stake) -> int | None:
    """桩号串 → 里程（公里）。取**第一个** `K<数字>` 的数字部分。"""
    m = _KM_RE.search(str(stake or ""))
    return int(m.group(1)) if m else None


def _km_band_of(stake):
    """桩号 → 公里段键 `(k_lo, k_hi)`（升序）。

    - 区间型 `G55_(K1976-K1975)` / `G55_(K1975-K1976)` → 同一个键 `(1975, 1976)`（方向去重）；
    - 单点型 `G55_K1975` → 该点所属的段 `(1975, 1976)`；
    - 跨多公里的区间（`K1975-K1979`）与解析不出的 → None（不参与色带，避免退化几何）。
    """
    ks = [int(x) for x in _KM_RE.findall(str(stake or ""))]
    if len(ks) >= 2:
        lo, hi = min(ks), max(ks)
        return (lo, hi) if hi - lo == 1 else None
    if len(ks) == 1:
        return (ks[0], ks[0] + 1)
    return None


def pci_tier(pci) -> str:
    """PCI → 分档：`green`(≥95) / `yellow`(85~95) / `red`(<85) / `unknown`（空值）"""
    if pci is None:
        return "unknown"
    try:
        value = float(pci)
    except (TypeError, ValueError):
        return "unknown"
    if value >= PCI_TIER_GREEN:
        return "green"
    if value >= PCI_TIER_YELLOW:
        return "yellow"
    return "red"


def _quality_pool(tenant_code: str, road_name: str, assess_date: str = "") -> tuple:
    """某路的评定行（可限定评定月）→ `(rows, data_source)`，**实测优先**。

    口径：有 `data_source='measured'` 的行就**只取实测**（那是最新一版真实评定，
    推算行不该和它混在一起平均）；一条实测都没有时才退回推算行并标注 derived。
    """
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"tenant_code = {_ph()}", f"road_name = {_ph()}"]
        args: list = [tenant_code, road_name]
        if assess_date:
            where.append(f"assess_date = {_ph()}")
            args.append(str(assess_date)[:10])
        cur.execute(
            f"SELECT stake, assess_date, pci, rqi, pqi, data_source, model_version "
            f"FROM pavement_quality WHERE {' AND '.join(where)} "
            f"ORDER BY CASE WHEN data_source = 'measured' THEN 0 ELSE 1 END, "
            f"assess_date DESC, id DESC", tuple(args))
        rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    if not rows:
        return [], ""
    measured = [r for r in rows if str(r.get("data_source") or "") == pq.DATA_SOURCE_MEASURED]
    pool = measured or rows
    return pool, ("measured" if measured else str(pool[0].get("data_source") or pq.DATA_SOURCE_DERIVED))


def _km_point_centroids(points: list[dict]) -> dict:
    """病害点 → {公里下界 K: {lat, lon, n}}（该桩号点的质心，由经纬度算）"""
    acc: dict[int, dict] = {}
    for p in points:
        k = km_index_of(p.get("stake"))
        lat = p.get("latitude")
        lon = p.get("longitude")
        if k is None or lat is None or lon is None:
            continue
        a = acc.setdefault(k, {"lat": 0.0, "lon": 0.0, "n": 0})
        a["lat"] += float(lat)
        a["lon"] += float(lon)
        a["n"] += 1
    return {k: {"lat": a["lat"] / a["n"], "lon": a["lon"] / a["n"], "n": a["n"]}
            for k, a in acc.items()}


def _interpolate_centroids(keys: list, known: dict) -> dict:
    """段内无病害点的公里：按里程在相邻**有质心**的段之间线性插值（只有一侧时取该侧值）。

    为什么必须插值：色带是"公里段"这一层，不能因为有段没病害就断掉 ——
    否则路网层会缺段，和 `pavement_quality` 的段数对不上（验收项 2）。
    """
    out: dict[int, dict] = {}
    for k in keys:
        if k in known:
            out[k] = {"lat": known[k]["lat"], "lon": known[k]["lon"], "n": known[k]["n"],
                      "interpolated": False}
            continue
        prev = [x for x in keys if x < k and x in known]
        nxt = [x for x in keys if x > k and x in known]
        kp = max(prev) if prev else None
        kn = min(nxt) if nxt else None
        if kp is not None and kn is not None:
            t = (k - kp) / float(kn - kp)
            lat = known[kp]["lat"] + (known[kn]["lat"] - known[kp]["lat"]) * t
            lon = known[kp]["lon"] + (known[kn]["lon"] - known[kp]["lon"]) * t
        elif kp is not None or kn is not None:
            # 只有一侧 → 按**最靠边的两个已知段**的走向做线性外推。
            # 直接 clamp 到最近已知点会产出零长度段：G55 末端 K2276/K2277 段内无点，
            # 两个段会拿到同一个质心，色带退化成一条线，"首尾相接 / 方向一致"也就无从谈起。
            side = kp if kp is not None else kn
            others = [x for x in known if (x < side if kp is not None else x > side)]
            if others:
                k2 = max(others) if kp is not None else min(others)
                step = (side - k2) or 1
                lat = known[side]["lat"] + (known[side]["lat"] - known[k2]["lat"]) / step * (k - side)
                lon = known[side]["lon"] + (known[side]["lon"] - known[k2]["lon"]) / step * (k - side)
            else:
                lat, lon = known[side]["lat"], known[side]["lon"]
        else:
            continue                                  # 该路一个点都没有：不出段
        out[k] = {"lat": lat, "lon": lon, "n": 0, "interpolated": True}
    return out


_METERS_PER_DEG_LAT = 111320.0

#: 「相对百米桩」租户（qa-demo 演示口径：裸 `K200` 表示 200 m，不是 200 km）的段长
_HUNDRED_M_SECTION_M = 100.0


def _is_relative_stake_road(stakes) -> bool:
    """该路的桩号是不是「相对百米桩」（qa-demo 演示口径：裸 `K200`/`K400`…）。

    为什么要判这个：qa-demo 的桩号是按"第几个百米桩"给的，把它当公里用会算出
    `K200→K201 = 1 km`、`K200→K400 = 200 km` 这种荒谬长度（实测：路段长度 0.2 km 被算成 201 km，
    单测 `test_02_segments` 直接红）。hneg 的桩号（`G55_K1975`）是**真里程**，不受影响。
    """
    for s in stakes or []:
        if pq.stake_mileage(s).get("relative"):
            return True

    return False


def km_bands(tenant_code: str, road_name: str, assess_date: str = "",
             points: list[dict] | None = None) -> dict:
    """公里段（**最新月、方向去重**）→ 2D 路网色带的完整数据。

    每段给出：
      · `pci / rqi / pqi`（实测优先；同公里上下行两条取算术平均，两条原样在 `records` 里）
        与 `tier`（`green` ≥95 / `yellow` 85~95 / `red` <85）；
      · 中心线两端 `start_lat/start_lon`（进）与 `end_lat/end_lon`（出）——
        段与段**首尾相接**：第 i 段的出点 == 第 i+1 段的入点；
      · `length_m` + `yaw`（引擎口径 `atan2(-dEast, dNorth)`），前端据此铺贴地矩形带。

    段数口径 = `pavement_quality` 最新月去重后的公里段数（验收项 2 直接对这条）。

    `mode` 有两种，取决于该路的桩号口径（见 `_is_relative_stake_road`）：
      · `km`          真里程（G55 等真实数据）→ 段 = 1 公里，按相邻段质心中点**首尾相接**；
      · `hundred_m`   「相对百米桩」（qa-demo 演示口径）→ 段 = 100 m，各段以自身质心为中心，
                      **不做**中点链（否则 1 km 的段长与 100 m 的评定单元口径对不上）。

    `points` 可由调用方预加载（`segment_index` 已经有一份该路点位，避免重复查库/重复规范化）。
    """
    pool, source = _quality_pool(tenant_code, road_name, assess_date)
    month = str(assess_date)[:10] if assess_date else (
        max((str(r.get("assess_date"))[:10] for r in pool), default=""))
    rows = [r for r in pool if str(r.get("assess_date"))[:10] == month]

    bands: dict[tuple, dict] = {}
    for r in rows:
        key = _km_band_of(r.get("stake"))
        if key is None:
            continue
        b = bands.setdefault(key, {"k_start": key[0], "k_end": key[1],
                                   "stake": str(r.get("stake") or ""), "records": [],
                                   "pci": [], "rqi": [], "pqi": []})
        b["records"].append({"stake": str(r.get("stake") or ""),
                             "pci": _num(r.get("pci")), "rqi": _num(r.get("rqi")),
                             "pqi": _num(r.get("pqi"))})
        for k in ("pci", "rqi", "pqi"):
            v = _num(r.get(k))
            if v is not None:
                b[k].append(v)

    keys = sorted(bands)
    if not keys:
        return {"tenant_code": tenant_code, "road_name": road_name, "count": 0,
                "bands": [], "assess_date": month, "data_source": source or "unknown",
                "model_version": "", "bbox": None, "tier_counts": {}, "pci_avg": None,
                "pci_min": None, "pci_max": None, "notes": _km_notes(road_name, source)}

    # 段内病害点质心（该路全量点，一次取完）
    pts = points if points is not None else load_points(tenant_code, road_name)
    centroids = _interpolate_centroids(list(range(keys[0][0], keys[-1][0] + 1)),
                                       _km_point_centroids(pts))

    out = []
    for (k_lo, _k_hi) in keys:
        b = bands[(k_lo, _k_hi)]
        c = centroids.get(k_lo)
        if c is None:
            continue
        out.append({
            "band": f"{road_name}_(K{k_lo}-K{k_lo + 1})",
            "road_name": road_name,
            "k_start": k_lo, "k_end": k_lo + 1,
            "stake": b["stake"],
            "pci": _avg(b["pci"]), "rqi": _avg(b["rqi"]), "pqi": _avg(b["pqi"]),
            "tier": pci_tier(_avg(b["pci"])),
            "records": b["records"],
            "center_lat": round(c["lat"], 7), "center_lon": round(c["lon"], 7),
            "point_count": c["n"], "centroid_interpolated": bool(c["interpolated"]),
        })

    # ---------------------------------------------------------------------
    # 中心线：把每一段铺成一个沿走向的矩形带，**同一段连续里程内首尾相接**
    #
    # 规则（避免"跨缺口拉出超长条"这个真实数据坑）：
    #   1. 只有 `k` 相差 **1 km** 的两段才算相邻（hneg G55 实测有 2 处缺口：
    #      K2035→K2205 差 170、K2210→K2212 差 2）。若不设这道门，
    #      K2035 段会被拉到 73 km 长（实测到过，色带横穿半个省）。
    #   2. 相邻时：第 i 段的**入点** = 第 i-1 段与第 i 段质心的中点，
    #      **出点** = 第 i 段与第 i+1 段质心的中点 ⇒ 第 i 段的出点 == 第 i+1 段的入点。
    #   3. 不连续的一端：沿本地走向外推半个段长（缺相邻时按 500 m 铺成 1 km 段），
    #      这样端段也是完整一段、不会退化成零长度。
    # ---------------------------------------------------------------------

    def _center(b):
        return (b["center_lat"], b["center_lon"])

    def _mid(a, b):
        return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)

    def _dir(a, b):
        """a → b 的单位方向（北向, 东向）与两点距离（米）"""
        mlat = (a[0] + b[0]) / 2
        dn = (b[0] - a[0]) * _METERS_PER_DEG_LAT
        de = (b[1] - a[1]) * _METERS_PER_DEG_LAT * math.cos(math.radians(mlat))
        d = math.hypot(dn, de)
        return ((dn / d, de / d) if d > 1e-9 else (1.0, 0.0)), d

    def _move(pt, direction, meters):
        dn, de = direction
        mlat = pt[0]
        return (pt[0] + dn * meters / _METERS_PER_DEG_LAT,
                pt[1] + de * meters / (_METERS_PER_DEG_LAT * max(1e-6, math.cos(math.radians(mlat)))))

    total = len(out)
    mode = "hundred_m" if _is_relative_stake_road([b["stake"] for b in rows]) else "km"
    for i, b in enumerate(out):
        c = _center(b)
        if mode == "hundred_m":
            # 相对百米桩：每段以自身质心为中心铺 100 m，**不**做中点链
            # （中点链的前提是"相邻段相距 1 km"，在百米桩口径下不成立）
            prev = out[i - 1] if i > 0 else None
            direction, _d = _dir(_center(prev), c) if prev is not None else ((1.0, 0.0), 0.0)
            s_lat, s_lon = _move(c, direction, -_HUNDRED_M_SECTION_M / 2)
            e_lat, e_lon = _move(c, direction, _HUNDRED_M_SECTION_M / 2)
        else:
            prev = out[i - 1] if (i > 0 and b["k_start"] - out[i - 1]["k_start"] == 1) else None
            nxt = out[i + 1] if (i + 1 < total and out[i + 1]["k_start"] - b["k_start"] == 1) else None
            # 入点
            if prev is not None:
                s_lat, s_lon = _mid(_center(prev), c)
            else:
                ref = nxt or (out[i + 1] if i + 1 < total else (out[i - 1] if i > 0 else None))
                if ref is not None:
                    direction, dist = _dir(c, _center(ref))
                    step = dist / 2 if nxt is not None else 500.0
                else:
                    direction, step = (1.0, 0.0), 500.0
                s_lat, s_lon = _move(c, direction, -step)   # 往走向的**上游**外推
            # 出点
            if nxt is not None:
                e_lat, e_lon = _mid(c, _center(nxt))
            else:
                ref2 = prev or (out[i - 1] if i > 0 else None)
                if ref2 is not None:
                    direction, dist = _dir(_center(ref2), c)
                    step = dist / 2 if prev is not None else 500.0
                else:
                    direction, step = (1.0, 0.0), 500.0
                e_lat, e_lon = _move(c, direction, step)    # 往走向的**下游**外推
        mid_lat = (s_lat + e_lat) / 2
        d_north = (e_lat - s_lat) * _METERS_PER_DEG_LAT
        d_east = ((e_lon - s_lon) * _METERS_PER_DEG_LAT
                  * math.cos(math.radians(mid_lat)))
        b["start_lat"], b["start_lon"] = round(s_lat, 7), round(s_lon, 7)
        b["end_lat"], b["end_lon"] = round(e_lat, 7), round(e_lon, 7)
        b["mid_lat"], b["mid_lon"] = round(mid_lat, 7), round((s_lon + e_lon) / 2, 7)
        b["contiguous_prev"] = mode == "km" and prev is not None
        b["contiguous_next"] = mode == "km" and nxt is not None
        b["length_m"] = round(math.hypot(d_north, d_east), 1)
        b["yaw"] = math.atan2(-d_east, d_north)

    pcis = [b["pci"] for b in out if b["pci"] is not None]
    tiers = {"green": 0, "yellow": 0, "red": 0, "unknown": 0}
    for b in out:
        tiers[b["tier"]] = tiers.get(b["tier"], 0) + 1
    lats = [b["mid_lat"] for b in out]
    lons = [b["mid_lon"] for b in out]
    return {
        "tenant_code": tenant_code, "road_name": road_name,
        "count": len(out), "bands": out, "mode": mode,
        "assess_date": month, "data_source": source or "unknown",
        "model_version": next((str(r.get("model_version") or "") for r in rows
                               if r.get("model_version")), ""),
        "tier_counts": tiers,
        "pci_avg": _avg(pcis), "pci_min": min(pcis) if pcis else None,
        "pci_max": max(pcis) if pcis else None,
        "bbox": {"min_lat": min(lats), "max_lat": max(lats),
                 "min_lon": min(lons), "max_lon": max(lons)} if lats else None,
        "notes": _km_notes(road_name, source or ""),
    }


def _km_notes(road_name: str, source: str) -> dict:
    return {
        "segment_rule": "公里段 = pavement_quality 最新评定月内、按 (K_lo, K_hi) 方向去重后的段"
                        "（若该路是「相对百米桩」口径，则每段 = 100 m 的评定单元）",
        "centroid_rule": "段的位置由该公里内病害点经纬度质心推出；段内无点时按相邻有质点段的里程线性插值",
        "quality_rule": ("实测优先：有 data_source='measured' 的行就只用实测（同公里上下行取算术平均）"
                         if source == "measured" else
                         "该路暂无实测行，退回推算值（data_source=derived）"),
        "tier_rule": "PCI ≥95 绿 / 85~95 黄 / <85 红",
        "source": source,
    }


def _num(v):
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _avg(values):
    vals = [float(v) for v in values if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def km_band_index(tenant_code: str, road_name: str, assess_date: str = "") -> dict:
    """{公里段键: 段}（带点的分档/分等级构成），供详情弹框与桩号定位复用"""
    data = km_bands(tenant_code, road_name, assess_date)
    pts = load_points(tenant_code, road_name)
    by_k: dict[int, list[dict]] = {}
    for p in pts:
        k = km_index_of(p.get("stake"))
        if k is not None:
            by_k.setdefault(k, []).append(p)
    out = {}
    for b in data["bands"]:
        band_pts = by_k.get(b["k_start"], [])
        levels = {1: 0, 2: 0, 3: 0}
        for p in band_pts:
            lv = p.get("risk_level")
            if lv in levels:
                levels[lv] += 1
        out[(b["k_start"], b["k_end"])] = {
            **b,
            "n_points": len(band_pts),
            "by_level": levels,
            "by_disease": _disease_hist(band_pts),
            "points": [{"risk_id": p["risk_id"], "stake": p["stake"],
                        "risk_level": p["risk_level"], "disease_code": p["disease_code"],
                        "disease_name": p["disease_name"], "image_url": p["image_url"],
                        "risk_time": p["risk_time"], "longitude": p["longitude"],
                        "latitude": p["latitude"]} for p in band_pts[:200]],
        }
    return {"meta": {k: v for k, v in data.items() if k != "bands"}, "bands": out}


def _resolve_band_key(band, brands: dict):
    """请求的 `band` 串 → 该路的公里段键 `(k_lo, k_hi)`；**解析不出、或该段不在数据里 → None**。

    兼容写法（`/km-bands` 原样回传的串 + 脚本/手工在用的简写）逐条保留：
      · 完整串 `G55_(K1975-K1976)`；· 无前缀 `K1975-K1976` / `1975-1976`；
      · 单点或只给起始 K：`K1975` / `1975` → 段 `(1975, 1976)`；
      · 方向反向的区间 `G55_(K1976-K1975)` → 归一化成升序段 `(1975, 1976)`。

    ★ 为什么"没匹配上"必须返回 None，而不是退回 `min(brands)`（第一段）：
      色带串里就带着这一段自己的桩号，匹配不上只可能是「这一段没有评定数据」——
      例如 G55 实测评定数据在 K2036→K2204 之间有 169 km 空档（`/km-bands` 132 段里没有 K2075），
      或调用方拿的是**另一个租户/另一条路**的同名路色带（实测 blcd 的 G55 是 K2544~K2585，
      hneg 的 G55 是 K1975~K2277，桩号完全不同）。
      此时返回第一段 = 接口"忽略 band 参数"：点任意一条色带弹出来的都是第一段的数据，
      前端只能靠"返回的 band 是否与请求一致"来兜底（防护而非修复）。
      这里宁可返回 None（上层回 404，带明确的"未找到公里段"文案），也不拿别的段的数据顶替。
    """
    raw = str(band or "").strip()
    if not raw:
        return None
    key = _km_band_of(raw)                                    # 区间型（相邻 1 km）优先
    if key is not None and key in brands:
        return key
    ks = [int(x) for x in _KM_RE.findall(raw)]                # `K1975-K1976`
    if not ks:                                                # `1975-1976` / `1975`（不带 K）
        ks = [int(x) for x in re.findall(r"\d+", raw)]
    if not ks:
        return None
    lo = min(ks)
    if (lo, lo + 1) in brands:                                # 反向区间 / 只给起始 K
        return (lo, lo + 1)
    for k in ks:                                              # 区间端点里挑一个真实存在的段
        if (k, k + 1) in brands:
            return (k, k + 1)
    return None


def km_band_detail(tenant_code: str, road_name: str, band: str = "",
                   assess_date: str = "") -> dict | None:
    """公里段详情：该段的实测 PCI/PQI/RQI（逐条上下行记录）+ 段内病害构成 + 段内病害点列表

    `band` 传了就**按它取那一段**（`band` / `k_start` / `k_end` / `stake` / `records` /
    `quality` / `n_points` / `by_level` / `by_disease` / `points` 都是那一段自己的值）；
    该段在数据里不存在时返回 None（上层 404），**不再退回第一段**。
    `band` 不传 → 第一段（`min(brands)`，既有行为，保持不变）。
    """
    idx = km_band_index(tenant_code, road_name, assess_date)
    brands = idx["bands"]
    if not brands:
        return None
    if band:
        key = _resolve_band_key(band, brands)
        if key is None:
            return None
    else:
        key = min(brands)                                     # 兼容：不传 band = 第一段
    b = brands[key]
    return {
        **b,
        "tenant_code": tenant_code,
        "quality": {
            "pci": b["pci"], "rqi": b["rqi"], "pqi": b["pqi"],
            "assess_date": idx["meta"].get("assess_date"),
            "data_source": idx["meta"].get("data_source"),
            "model_version": idx["meta"].get("model_version"),
            "tier": b["tier"],
            "records": b["records"],
        },
        "band_notes": idx["meta"].get("notes"),
    }


def road_quality(tenant_code: str, road_name: str, bands: dict | None = None,
                 points: list[dict] | None = None) -> dict:
    """路段级评定值 → **实测优先、最新月、按公里段去重后算术平均**。

    为什么要按公里段平均而不是直接 `pq.latest(road)`：实测行是**公里级**的，
    一个路段可能有 5 个月 × 上下行共上千行，直接平均会把历史月份也拉进来。
    这里的口径是「上屏的那一版」= 最新月的公里段值平均，与地图色带同源。
    """
    data = bands if bands is not None else km_bands(tenant_code, road_name, points=points)
    if not data.get("bands"):
        return {}
    return {
        "pci": data.get("pci_avg"), "rqi": _avg([b["rqi"] for b in data["bands"]]),
        "pqi": _avg([b["pqi"] for b in data["bands"]]),
        "assess_date": data.get("assess_date"),
        "data_source": data.get("data_source"),
        "model_version": data.get("model_version"),
        "band_count": data.get("count"),
        "source_scope": "km_band_latest_month",
    }


def _org_map(tenant_code: str) -> dict:
    """{road_name: {org_name, org_code, region}}（缺表/缺行时返回空字典）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT road_name, org_name, org_code, region, data_source "
                    f"FROM segment_org WHERE tenant_code = {_ph()}", (tenant_code,))
        return {str(r["road_name"]): {"org_name": r["org_name"] or "",
                                     "org_code": r["org_code"] or "",
                                     "region": r["region"] or "",
                                     "org_source": r["data_source"] or ""}
                for r in cur.fetchall()}
    except Exception:  # noqa: BLE001  (表不存在时不让看板整体 500)
        return {}
    finally:
        conn.close()


def _pq_ready(tenant_code: str) -> bool:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT count(*) AS n FROM pavement_quality WHERE tenant_code = {_ph()}",
                    (tenant_code,))
        r = cur.fetchone()
        return bool(r and int(r["n"] or 0) > 0)
    except Exception:  # noqa: BLE001
        return False
    finally:
        conn.close()


def ensure_quality(tenant_code: str, refresh: bool = False, points: list[dict] | None = None) -> dict:
    """确保该租户的推算评定值存在（缺失或 refresh 时触发一次批量推算）"""
    if refresh or not _pq_ready(tenant_code):
        pts = points if points is not None else load_points(tenant_code)
        return pq.compute_for_tenant(tenant_code, points=pts)
    return {"tenant_code": tenant_code, "skipped": True, "reason": "已有评定行"}


# ============================== 路段 ==============================

def _road_stats(road_name: str, points: list[dict], org: dict | None,
                quality: dict | None = None, bands: dict | None = None) -> dict:
    stakes = sorted({str(p.get("stake") or "") for p in points if str(p.get("stake") or "")})
    extent = pq.stake_extent_m(stakes)
    length_m = float(extent["length_m"])
    length_source = "stake_extent"
    # ★ 有**真里程**公里段实测（pavement_quality）时，路段范围以公里段跨度为准：
    #   `stake_extent_m` 会把 G55 组里那两个前缀写错的行（`S20_K252`、`G72_K917`）也算进去，
    #   得到 K252→K2277 = 2,023 km 的荒谬长度（G55 实际 ~302 km）。
    #   公里段来自评定表的 K_lo/K_hi，是这条路真实被评定的范围，用它更可靠。
    #   ⚠ 只对 `mode == "km"`（真里程）生效：「相对百米桩」口径（qa-demo 的裸 `K200`）
    #   按公里解释会把 0.2 km 的路段算成 201 km（单测 test_02_segments 就是这么红的）。
    if bands and bands.get("bands") and bands.get("mode") == "km":
        ks = [b["k_start"] for b in bands["bands"]]
        ke = [b["k_end"] for b in bands["bands"]]
        if ks:
            length_m = float(max(ke) - min(ks)) * 1000.0
            extent = {"start_m": float(min(ks)) * 1000.0, "end_m": float(max(ke)) * 1000.0,
                      "length_m": max(100.0, length_m), "unparsed": []}
            length_source = "km_band_span"
    pending = [p for p in points if not p["repaired"]]
    by_level = {1: 0, 2: 0, 3: 0}
    for p in points:
        lv = p.get("risk_level")
        if lv in by_level:
            by_level[lv] += 1
    lat = [p["latitude"] for p in points if p["latitude"] is not None]
    lon = [p["longitude"] for p in points if p["longitude"] is not None]
    return {
        "segment_id": road_name,
        "road_name": road_name,
        "org_name": (org or {}).get("org_name", ""),
        "org_code": (org or {}).get("org_code", ""),
        "region": (org or {}).get("region", ""),
        "stake_start_m": extent["start_m"],
        "stake_end_m": extent["end_m"],
        "stake_start": _fmt_stake(extent["start_m"]),
        "stake_end": _fmt_stake(extent["end_m"]),
        "stakes": stakes,
        "stake_count": len(stakes),
        "length_m": round(length_m, 1),
        "length_km": round(length_m / 1000.0, 3),
        "length_source": length_source,
        "km_band_count": (bands or {}).get("count") or 0,
        "disease_count": len(points),
        "pending_count": len(pending),
        "repaired_count": len(points) - len(pending),
        "pending_area_note": "dispose_type 为空即视为未修复（数据缺失按未修复计）",
        "by_level": by_level,
        "heavy_count": by_level[3],
        "centroid": {"lat": round(sum(lat) / len(lat), 6) if lat else None,
                     "lon": round(sum(lon) / len(lon), 6) if lon else None},
        "pci": (quality or {}).get("pci"),
        "rqi": (quality or {}).get("rqi"),
        "pqi": (quality or {}).get("pqi"),
        "assess_date": (quality or {}).get("assess_date"),
        "data_source": (quality or {}).get("data_source") or pq.DATA_SOURCE_DERIVED,
        "model_version": (quality or {}).get("model_version") or pq.MODEL_VERSION,
    }


def segment_index(tenant_code: str, refresh_quality: bool = False,
                  road_name: str = "") -> dict:
    """一次取数构建全部路段（含评定值），供其它接口复用。

    `road_name` 非空时**只取该路**（点位只加载这一条路的行）——这是大屏的性能关键：
    hneg 全租户 8 万点点位的规范化要 ~50s，而单条路（G55 2,930 点）只要 1~2s。
    单路查询下 `items` 只含这一条路；道路名按去空格/忽略大小写匹配（与 segment_detail 同口径）。
    """
    points = load_points(tenant_code, road_name)
    ensure_quality(tenant_code, refresh=refresh_quality, points=points)
    orgs = _org_map(tenant_code)
    roads = _round_roads(points)
    items, index = [], {}
    for road, pts in sorted(roads.items()):
        bands = _bands_for(tenant_code, road, pts)
        q = _road_quality_for(tenant_code, road, points=pts, bands=bands)
        st = _road_stats(road, pts, orgs.get(road), q, bands=bands)
        st["points"] = pts
        index[road] = st
    for road in sorted(index):
        st = dict(index[road])
        st.pop("points", None)
        items.append(st)
    return {"points": points, "roads": index, "items": items, "orgs": orgs}


def _bands_for(tenant_code: str, road_name: str, points: list[dict] | None = None) -> dict:
    """该路的公里段（容错包装：公里段取数异常不拖垮看板整体）"""
    try:
        return km_bands(tenant_code, road_name, points=points)
    except Exception:                                  # noqa: BLE001
        return {}


def _road_quality_for(tenant_code: str, road_name: str,
                      points: list[dict] | None = None,
                      bands: dict | None = None) -> dict:
    """该路的评定值：**公里段实测（最新月、方向去重）优先**，没有实测/公里段时退回 `pq.latest`。

    为什么不再直接用 `pq.latest`：那条路径在没有路段级行（`stake=''`）时会把
    **全部历史月份 × 上下行**的实测行拉平平均（G55 实测 1,031 行 / 5 个月），
    指标卡会显示一个既不是最新月、也不对应任何评定单元的混合值。
    """
    try:
        q = road_quality(tenant_code, road_name, bands=bands, points=points)
    except Exception:                                  # noqa: BLE001  取数异常不拖垮看板
        q = {}
    if q.get("pci") is not None:
        return q
    return pq.latest(tenant_code, road_name, None) or {}


def _resolve_road_name(tenant_code: str, road_name: str) -> str:
    """把用户传的 segment_id 校准成库里真实存在的 road_name（去首尾空格 + 忽略大小写）。

    只查一次 `SELECT DISTINCT road_name`（走索引，毫秒级），**不**加载全租户点位 ——
    这是为了保住「segment_id 可以随便传大小写」这条既有兼容性，又不把 hneg 的 50s 全量扫描拖回来。
    """
    want = str(road_name or "").strip()
    if not want:
        return ""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT DISTINCT road_name FROM patrol_risk_point WHERE tenant_code = {_ph()}",
                    (tenant_code,))
        names = [str(r["road_name"] or "") for r in cur.fetchall()]
    except Exception:                                  # noqa: BLE001
        names = []
    finally:
        conn.close()
    for n in names:
        if n == want:
            return n
    for n in names:
        if n.strip().lower() == want.lower():
            return n
    return want


def segments(tenant_code: str, refresh_quality: bool = False,
             road_name: str = "") -> dict:
    """路段列表：路段名称 / 管理单位 / 路段长度(km) / 未修复病害数 / PCI（+ 附带 PQI/RQI）

    `road_name` 非空时只返回该路（大屏默认只看 G55）。
    指标口径：有 `data_source='measured'` 的公里级实测行时，PCI/RQI/PQI 就是**实测值**
    （最新评定月、上下行去重后的平均），`data_source` 字段如实回 `measured`。
    """
    idx = segment_index(tenant_code, refresh_quality, road_name=road_name)
    measured = any((r.get("data_source") == pq.DATA_SOURCE_MEASURED) for r in idx["items"])
    return {
        "tenant_code": tenant_code,
        "count": len(idx["items"]),
        "segments": idx["items"],
        "road_name": road_name or "",
        "data_source": (pq.DATA_SOURCE_MEASURED if measured else DATA_SOURCE_MOCK),
        "model_version": next((r.get("model_version") for r in idx["items"] if r.get("model_version")),
                              pq.MODEL_VERSION),
        "quality_note": ("PCI/RQI/PQI 为**实测评定值**（data_source=measured，"
                         "最新评定月的公里级评定，上下行去重后取平均）"
                         if measured else
                         "PCI/RQI/PQI 为程序推算值（data_source=derived），非实测；"
                         "将来按 (tenant_code, road_name, stake, assess_date) 写入实测行即自动覆盖"),
        "length_note": "路段长度由其桩号范围推算（百米桩口径：裸 K<n> 且 n≤2000 视为米）",
    }


def overview(tenant_code: str, refresh_quality: bool = False,
             road_name: str = "") -> dict:
    """看板顶部汇总：总病害数 / 未修复数 / 路段数 / 平均 PCI

    `road_name` 非空时汇总口径收敛到该路（大屏顶部总览卡 = 所选路线的口径）。
    有实测行时平均 PCI 就是**实测值**，并在 `data_source` 回 `measured`。
    """
    idx = segment_index(tenant_code, refresh_quality, road_name=road_name)
    roads = idx["items"]
    total = sum(r["disease_count"] for r in roads)
    pending = sum(r["pending_count"] for r in roads)
    pcis = [r["pci"] for r in roads if r["pci"] is not None]
    pqis = [r["pqi"] for r in roads if r["pqi"] is not None]
    len_km = sum(r["length_km"] for r in roads)
    by_level = {1: 0, 2: 0, 3: 0}
    for r in roads:
        for k, v in (r["by_level"] or {}).items():
            by_level[int(k)] += int(v)
    day = [p["day"] for p in idx["points"] if p.get("day")]
    measured = any((r.get("data_source") == pq.DATA_SOURCE_MEASURED) for r in roads)
    return {
        "tenant_code": tenant_code,
        "road_name": road_name or "",
        "disease_total": total,
        "pending_total": pending,
        "repaired_total": total - pending,
        "segment_count": len(roads),
        "length_km": round(len_km, 3),
        "avg_pci": round(sum(pcis) / len(pcis), 2) if pcis else None,
        "avg_pqi": round(sum(pqis) / len(pqis), 2) if pqis else None,
        "by_level": by_level,
        "by_disease": _disease_hist(idx["points"]),
        "time_range": {"from": day[0].isoformat() if day else "",
                       "to": day[-1].isoformat() if day else ""},
        "data_source": (pq.DATA_SOURCE_MEASURED if measured else DATA_SOURCE_MOCK),
        "model_version": next((r.get("model_version") for r in roads if r.get("model_version")),
                              pq.MODEL_VERSION),
        "quality_note": ("PCI/RQI/PQI 为**实测评定值**（data_source=measured）"
                         if measured else
                         "PCI/RQI/PQI 为程序推算值（data_source=derived），非实测"),
        "assumptions": pq.assumptions(),
    }


def _disease_hist(points: list[dict]) -> list[dict]:
    agg: dict[str, dict] = {}
    for p in points:
        k = p["disease_code"]
        a = agg.setdefault(k, {"disease_code": k, "disease_name": p["disease_name"], "count": 0})
        a["count"] += 1
    return sorted(agg.values(), key=lambda x: -x["count"])


def segment_detail(tenant_code: str, segment_id: str,
                   refresh_quality: bool = False) -> dict | None:
    """路段详情：桩号范围 / 管理单位 / 长度 / 病害数与严重程度分类 / 图片序列 / 最新 PQI·PCI·RQI

    ★ 性能：先按 `segment_id` **单路**取数（hneg 单路 1~2s，全租户 8 万点要 ~50s）；
    单路查不到时再做一次 `DISTINCT road_name` 的大小写/空格校准后重查，
    **不**退化成全租户扫描（那会把大屏首屏拖到 1 分钟以上）。
    """
    road_name = _resolve_road_name(tenant_code, segment_id)
    idx = segment_index(tenant_code, refresh_quality, road_name=road_name)
    road = idx["roads"].get(segment_id) or idx["roads"].get(road_name)
    if road is None:
        key = next((k for k in idx["roads"] if k.strip().lower() == str(segment_id).strip().lower()), None)
        road = idx["roads"].get(key) if key else None
    if road is None:
        return None
    pts = road["points"]
    out = {k: v for k, v in road.items() if k != "points"}
    out["tenant_code"] = tenant_code
    out["images"] = _image_series(pts)
    out["image_note"] = ("按 risk_time 排序的**病害点位照片序列**（非车载连续轨迹影像）；"
                         "qa-demo 演示数据的 image_url 为本地占位图"
                         if out["images"] else
                         "本路段点位无 image_url，图片序列为空（qa-demo 演示数据已由 "
                         "scripts/build_cockpit_mock.py 补占位图；若为空请先执行该脚本）")
    out["by_disease"] = _disease_hist(pts)
    out["quality"] = {
        "pci": road.get("pci"), "rqi": road.get("rqi"), "pqi": road.get("pqi"),
        "assess_date": road.get("assess_date"), "data_source": road.get("data_source"),
        "model_version": road.get("model_version"),
        "quality_note": "推算值（derived），非实测",
    }
    return out


def _image_series(points: list[dict], limit: int = 60) -> list[dict]:
    """路段照片序列 → **沿桩号（里程）巡游序列**（2026-09-20 改口径）。

    改造前：按 `risk_time` 排序后硬截前 60 张。问题是同一桩号往往有几十张照片，
    于是"巡游"会在一两个桩号上原地打转，根本走不完全程（实测：某路段 60 帧全挤在 5 个桩号上）。
    现在：先按**里程升序**排，再**均匀抽样**到 limit 张（头尾都保留），
    保证整条路都被覆盖 —— 这才叫"沿桩号巡游"。
    另：每帧多回一个 `stake_m`（沿用 `pavement_quality.stake_mileage` 的权威口径，
    前端不必再自己解析桩号）。
    """
    rows = []
    for p in points:
        if not p.get("image_url"):
            continue
        info = pq.stake_mileage(p.get("stake"))
        rows.append({"risk_id": p["risk_id"], "image_url": p["image_url"],
                     "risk_time": p["risk_time"], "stake": p["stake"],
                     "stake_m": info.get("start_m"), "stake_kind": info.get("kind"),
                     "disease_name": p["disease_name"], "risk_level": p["risk_level"],
                     "latitude": p["latitude"], "longitude": p["longitude"]})

    rows.sort(key=lambda r: (r["stake_m"] if r["stake_m"] is not None else float("inf"),
                             str(r.get("risk_time") or "")))

    if limit and len(rows) > limit:
        if limit == 1:
            rows = rows[:1]
        else:
            step = (len(rows) - 1) / (limit - 1)
            picked, seen = [], set()
            for i in range(limit):
                row = rows[int(round(i * step))]
                if row["risk_id"] in seen:
                    continue
                seen.add(row["risk_id"])
                picked.append(row)
            rows = picked

    return rows


# ============================== 病害 ==============================

def diseases(tenant_code: str, segment_id: str = "", bbox: str = "", status: str = "",
             level: int | None = None, disease_code: str = "", limit: int = 2000,
             offset: int = 0) -> dict:
    """落图用的轻量点（lat/lon/等级/类型/状态/segment_id）

    bbox 形如 `minLon,minLat,maxLon,maxLat`；status: `pending`（未修复）/`repaired`/空=全部
    """
    pts = load_points(tenant_code, segment_id)
    if bbox:
        try:
            x0, y0, x1, y1 = [float(v) for v in str(bbox).split(",")[:4]]
            pts = [p for p in pts if p["longitude"] is not None and p["latitude"] is not None
                   and x0 <= p["longitude"] <= x1 and y0 <= p["latitude"] <= y1]
        except (ValueError, TypeError):
            pass
    if status == "pending":
        pts = [p for p in pts if not p["repaired"]]
    elif status == "repaired":
        pts = [p for p in pts if p["repaired"]]
    if level:
        pts = [p for p in pts if p.get("risk_level") == int(level)]
    if disease_code:
        pts = [p for p in pts if p["disease_code"] == disease_code]
    total = len(pts)
    # 未修复优先（左列病害列表口径），同组内按 risk_time 倒序
    keyfn = lambda p: str(p.get("risk_time") or "")          # noqa: E731
    pending = sorted([p for p in pts if not p["repaired"]], key=keyfn, reverse=True)
    repaired = sorted([p for p in pts if p["repaired"]], key=keyfn, reverse=True)
    pts = pending + repaired
    page = pts[int(offset):int(offset) + max(1, int(limit))]
    return {
        "tenant_code": tenant_code, "total": total,
        "returned": len(page), "offset": int(offset), "limit": int(limit),
        "points": [{"risk_id": p["risk_id"], "lat": p["latitude"], "lon": p["longitude"],
                    "risk_level": p["risk_level"], "disease_code": p["disease_code"],
                    "disease_name": p["disease_name"],
                    "status": "repaired" if p["repaired"] else "pending",
                    "dispose_type": p["dispose_type"],
                    "segment_id": p["road_name"], "stake": p["stake"],
                    "image_url": p["image_url"], "risk_time": p["risk_time"]} for p in page],
        "data_source": DATA_SOURCE_MOCK,
        "note": "未修复优先排序；status 由 dispose_type 是否为空判定",
    }


def disease_detail(tenant_code: str, risk_id: str) -> dict | None:
    """单点全字段 + 所属路段上下文

    ★ 性能：路段上下文只取**该病害所属的这条路的**聚合（`segment_index(road_name=...)`）。
    改造前是 `segment_index(tenant_code)`（全租户），hneg 8 万点要 ~50s ——
    点地图上的病害点会一直卡在"病害详情接口加载中"（实测）。
    """
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = _POINT_SQL.format(ph=_ph()) + f" AND p.risk_id = {_ph()}"
        cur.execute(sql, (tenant_code, str(risk_id)))
        rows = cur.fetchall()
    finally:
        conn.close()
    if not rows:
        return None
    p = _norm_point(dict(rows[0]))
    road = p["road_name"]
    seg = segment_index(tenant_code, road_name=road)["roads"].get(road) or {}
    return {
        "tenant_code": tenant_code,
        "disease": {
            "risk_id": p["risk_id"], "road_name": p["road_name"], "stake": p["stake"],
            "risk_level": p["risk_level"], "level_name": {1: "轻", 2: "中", 3: "重"}.get(
                p["risk_level"], "未标注"),
            "disease_code": p["disease_code"], "disease_name": p["disease_name"],
            "children_risk_type": p["children_risk_type"], "risk_type": p["risk_type"],
            "longitude": p["longitude"], "latitude": p["latitude"],
            "image_url": p["image_url"], "dispose_type": p["dispose_type"],
            "status": "repaired" if p["repaired"] else "pending",
            "risk_time": p["risk_time"],
        },
        "segment_context": {
            "segment_id": road, "road_name": road,
            "org_name": seg.get("org_name", ""), "region": seg.get("region", ""),
            "stake_start": seg.get("stake_start", ""), "stake_end": seg.get("stake_end", ""),
            "length_km": seg.get("length_km"), "disease_count": seg.get("disease_count"),
            "pending_count": seg.get("pending_count"),
            "pci": seg.get("pci"), "rqi": seg.get("rqi"), "pqi": seg.get("pqi"),
        },
        "data_source": DATA_SOURCE_MOCK,
        "model_version": pq.MODEL_VERSION,
    }


# ============================== 趋势 / 桩号曲线 / 热力 ==============================

def segment_trend(tenant_code: str, segment_id: str = "", days: int = 365,
                  end_day: str = "") -> dict:
    """按日：{date, disease_count, temp, rain, traffic}

    - 病害数：该路段（或全租户）点位按 risk_time 的日期聚合
    - 温度/降雨：`weather_daily`（region_code = tenant_code），temp = (tmax+tmin)/2
    - 交通量：`hourly_traffic` 按日汇总 volume（**辆/日**，口径同 cause_features）
    """
    pts = load_points(tenant_code, segment_id)
    end = None
    if end_day:
        end = date.fromisoformat(str(end_day)[:10])
    else:
        days_with = [p["day"] for p in pts if p.get("day")]
        end = max(days_with) if days_with else None
        end = min(end, date.today()) if end else date.today()
    n_days = max(1, int(days or 365))
    start = end - timedelta(days=n_days - 1)

    counts: dict[str, int] = {}
    for p in pts:
        d = p.get("day")
        if d and start <= d <= end:
            k = d.isoformat()
            counts[k] = counts.get(k, 0) + 1

    weather = {}
    try:
        for r in cause_store.weather_series(tenant_code, start, end):
            d = r["day"]
            key = d.isoformat() if hasattr(d, "isoformat") else str(d)[:10]
            tmax, tmin, tavg = r.get("tmax"), r.get("tmin"), r.get("tavg")
            temp = float(tavg) if tavg is not None else (
                (float(tmax) + float(tmin)) / 2 if tmax is not None and tmin is not None else None)
            weather[key] = {"temp": round(temp, 1) if temp is not None else None,
                            "rain": round(float(r.get("rainfall_mm") or 0), 1),
                            "road_temp_max": (round(float(r["road_temp_max"]), 1)
                                              if r.get("road_temp_max") is not None else None)}
    except Exception:  # noqa: BLE001
        weather = {}

    traffic: dict[str, int] = {}
    try:
        for r in cause_store.traffic_window(tenant_code, start, end):
            d = r["day"]
            key = d.isoformat() if hasattr(d, "isoformat") else str(d)[:10]
            traffic[key] = traffic.get(key, 0) + int(r.get("volume") or 0)
    except Exception:  # noqa: BLE001
        traffic = {}

    series = []
    cur = start
    while cur <= end:
        k = cur.isoformat()
        w = weather.get(k) or {}
        series.append({"date": k, "disease_count": counts.get(k, 0),
                       "temp": w.get("temp"), "rain": w.get("rain"),
                       "traffic": traffic.get(k)})
        cur += timedelta(days=1)
    return {
        "tenant_code": tenant_code, "segment_id": segment_id or "",
        "from": start.isoformat(), "to": end.isoformat(), "days": n_days,
        "series": series,
        "totals": {"disease_count": sum(counts.values()),
                   "rain_days": sum(1 for v in weather.values() if (v.get("rain") or 0) > 0),
                   "traffic_avg": (round(sum(traffic.values()) / len(traffic), 0) if traffic else None)},
        "data_source": DATA_SOURCE_MOCK,
        "note": "气象/交通量为 mock 演示数据（weather_daily / hourly_traffic，data_source=mock）",
    }


def stake_curve(tenant_code: str, segment_id: str = "", lang: str = "") -> dict:
    """按桩号区间的病害数量（底部面积图）+ **每个点的经纬度**（供地图联动飞行）

    `lang` 非空时，每个点额外给 `by_disease_detail`（该桩号的病害构成，
    `[{disease_code, disease_name, count}]` 按数量降序）——字段名与 `by_disease`（码→计数）
    区分开，避免破坏既有契约；其 `disease_name` 由端点统一本地化。
    """
    i18n_lang = normalize_lang(lang)
    pts = load_points(tenant_code, segment_id)
    agg: dict[tuple, dict] = {}
    for p in pts:
        key = (p["road_name"], p["stake"])
        a = agg.setdefault(key, {"segment_id": p["road_name"], "road_name": p["road_name"],
                                 "stake": p["stake"], "count": 0, "pending": 0,
                                 "heavy": 0, "lat_sum": 0.0, "lon_sum": 0.0, "geo_n": 0,
                                 "by_disease": {}, "by_disease_detail": {}})
        a["count"] += 1
        if not p["repaired"]:
            a["pending"] += 1
        if p.get("risk_level") == 3:
            a["heavy"] += 1
        if p["latitude"] is not None and p["longitude"] is not None:
            a["lat_sum"] += p["latitude"]
            a["lon_sum"] += p["longitude"]
            a["geo_n"] += 1
        a["by_disease"][p["disease_code"]] = a["by_disease"].get(p["disease_code"], 0) + 1
        if i18n_lang:
            d = a["by_disease_detail"].setdefault(
                p["disease_code"], {"disease_code": p["disease_code"],
                                    "disease_name": p["disease_name"], "count": 0})
            d["count"] += 1

    points = []
    for (road, stake), a in agg.items():
        info = pq.stake_mileage(stake)
        item = {
            "segment_id": road, "road_name": road, "stake": stake,
            "stake_m": info["start_m"], "stake_kind": info["kind"],
            "count": a["count"], "pending": a["pending"], "heavy": a["heavy"],
            "lat": round(a["lat_sum"] / a["geo_n"], 6) if a["geo_n"] else None,
            "lon": round(a["lon_sum"] / a["geo_n"], 6) if a["geo_n"] else None,
            "by_disease": dict(sorted(a["by_disease"].items(), key=lambda x: -x[1])),
        }
        if i18n_lang:
            item["by_disease_detail"] = sorted(a["by_disease_detail"].values(),
                                               key=lambda x: -x["count"])
        points.append(item)
    points.sort(key=lambda p: (p["road_name"], p["stake_m"] if p["stake_m"] is not None else 0))
    return {
        "tenant_code": tenant_code, "segment_id": segment_id or "",
        "count": len(points), "points": points,
        "max_count": max([p["count"] for p in points], default=0),
        "data_source": DATA_SOURCE_MOCK,
        "note": "每点自带 lat/lon（该桩号点位质心），前端点击面积图可直接飞行定位",
    }


def heat(tenant_code: str, refresh_quality: bool = False, lang: str = "",
         road_name: str = "") -> dict:
    """路段级热值 = 病害密度 × 严重程度加权，归一化到 0~1

    `lang` 非空时，每条路段额外给 `by_disease`（该路段的病害构成，
    `[{disease_code, disease_name, count}]` 按数量降序），供热力面板直接显示本地化病名。
    `road_name` 非空时只算该路（大屏默认只看 G55，避免全租户 8 万点扫描）。
    """
    i18n_lang = normalize_lang(lang)
    idx = segment_index(tenant_code, refresh_quality, road_name=road_name)
    rows = []
    for road, st in idx["roads"].items():
        pts = st["points"]
        length_km = max(1e-6, st["length_km"])
        sev = sum(float(pq.LEVEL_MULT.get(p.get("risk_level") or 2, 1.0)) for p in pts)
        density = len(pts) / length_km                       # 点/km
        raw = density * (sev / max(1, len(pts)))             # 密度 × 平均严重度
        row = {"segment_id": road, "road_name": road,
               "lat": (st.get("centroid") or {}).get("lat"),
               "lon": (st.get("centroid") or {}).get("lon"),
               "density_per_km": round(density, 2),
               "severity_index": round(sev / max(1, len(pts)), 3),
               "heat_raw": round(raw, 3),
               "disease_count": len(pts), "pending_count": st["pending_count"],
               "length_km": st["length_km"],
               "pci": st.get("pci"), "pqi": st.get("pqi")}
        if i18n_lang:
            row["by_disease"] = _disease_hist(pts)
        rows.append(row)
    mx = max([r["heat_raw"] for r in rows], default=0.0) or 1.0
    for r in rows:
        r["heat"] = round(r["heat_raw"] / mx, 4)
        r["heat_level"] = "high" if r["heat"] >= 0.66 else ("medium" if r["heat"] >= 0.33 else "low")
    rows.sort(key=lambda r: -r["heat"])
    return {
        "tenant_code": tenant_code, "count": len(rows), "segments": rows,
        "formula": "heat = normalize(病害密度(点/km) × 平均严重度指数)，严重度=轻1.0/中1.8/重3.0",
        "data_source": DATA_SOURCE_MOCK,
        "note": "供 3D/2D 路网按 heat(0~1) 做 30% 透明度上色",
    }


# ============================== 百米桩方案 / 切分详情 / 预测 ==============================

def _segment_slices(tenant_code: str, segment_id: str, refresh_quality: bool = False) -> tuple:
    road_name = _resolve_road_name(tenant_code, segment_id)
    idx = segment_index(tenant_code, refresh_quality, road_name=road_name)
    road = idx["roads"].get(segment_id) or idx["roads"].get(road_name)
    if road is None:
        return None, None, None
    pts = [p for p in road["points"] if pq.stake_mileage(p["stake"])["start_m"] is not None]
    start_m = road.get("stake_start_m")
    if start_m is None:
        vals = [pq.stake_mileage(p["stake"])["start_m"] for p in pts]
        start_m = min(vals) if vals else 0.0
    built = pc.build_slices(segment_id, pts, float(start_m), road["length_m"], pc.SLICE_M)
    built["road"] = {k: v for k, v in road.items() if k != "points"}
    return road, pts, built


def segment_plans(tenant_code: str, segment_id: str, plan_class: str = "economic",
                  refresh_quality: bool = False, lang: str = "") -> dict | None:
    """百米桩方案列表（轻量：**不传 lang 时**字段**仅** slice_id / plan_name / amount）

    `lang` 非空时每片额外给 `by_disease`（该片的病害构成，`[{disease_code, disease_name, count}]`
    按数量降序），用于"方案里的病害构成"本地化显示。
    """
    i18n_lang = normalize_lang(lang)
    road, pts, built = _segment_slices(tenant_code, segment_id, refresh_quality)
    if built is None:
        return None
    slices = pc.light_plan_list(built, plan_class)
    if i18n_lang:
        buckets: dict[int, list[dict]] = {}
        for p in pts:
            info = pq.stake_mileage(p["stake"])
            if info["start_m"] is None:            # 桩号解析不了的点不进任何切片（与 build_slices 一致）
                continue
            i = pc.slice_index(info["start_m"], built["start_m"],
                               built["slice_count"], built["slice_m"])
            buckets.setdefault(i, []).append(p)
        for i, row in enumerate(slices):
            row["by_disease"] = _disease_hist(buckets.get(i, []))
    return {
        "tenant_code": tenant_code, "segment_id": segment_id,
        "road_name": road["road_name"], "plan_class": plan_class,
        "length_km": road["length_km"], "slice_m": built["slice_m"],
        "slice_count": built["slice_count"],
        "count": len(slices),
        "slices": slices,
        "amount_total": built["amount_total"],
        "plan_version": built["plan_version"],
        "data_source": DATA_SOURCE_MOCK,
        "note": "切片数 = ceil(路段桩号范围长度/100)；空片金额为 0（不虚构费用）；"
                "金额由 price.py 细目单价 × 工程量程序计算",
    }


def slice_detail(tenant_code: str, slice_id: str, horizon_months: int = 36,
                 slice_m: float | None = None) -> dict | None:
    """切分详情：桩号范围 + 病害统计 + 两档方案明细 + 未来 N 个月 PQI/PCI 衰减（默认 3 年）"""
    if "#" not in str(slice_id or ""):
        return None
    seg_id, _, idx_s = str(slice_id).rpartition("#")
    try:
        target = int(idx_s)
    except ValueError:
        return None
    road, _pts, built = _segment_slices(tenant_code, seg_id)
    if built is None or target < 0 or target >= built["slice_count"]:
        return None
    s = built["slices"][target]
    unit_m = float(slice_m or built["slice_m"])

    # 该片控制病害的基准值（用于衰减曲线基准），按百米段口径推算
    n_slice = built["slice_count"]
    pts = [p for p in road["points"]
           if pq.stake_mileage(p["stake"])["start_m"] is not None
           and pc.slice_index(pq.stake_mileage(p["stake"])["start_m"],
                              road["stake_start_m"], n_slice, unit_m) == target]
    base = pq.evaluate_unit(pts, unit_m, pq.road_age_of(road["road_name"]))

    curves = {}
    for cls in ("none", "economic", "performance"):
        curves[cls] = decay.predict(base["pci"], horizon_months, cls, rqi_base=base["rqi"])
    out = {
        "tenant_code": tenant_code,
        "slice_id": slice_id, "segment_id": seg_id,
        "road_name": road["road_name"], "org_name": road.get("org_name", ""),
        "slice_index": target,
        "slice_count": built["slice_count"],
        "stake_start": _fmt_stake(s["stake_start_m"]), "stake_end": _fmt_stake(s["stake_end_m"]),
        "stake_start_m": s["stake_start_m"], "stake_end_m": s["stake_end_m"],
        "length_m": built["slice_m"],
        "n_points": s["n_points"], "dominant_code": s["dominant_code"],
        "max_level": s["max_level"], "note": s["note"],
        "by_disease": _disease_hist(pts),
        "plans": {"economic": s["economic"], "performance": s["performance"]},
        "quality_base": {k: base[k] for k in ("pci", "rqi", "pqi", "dr", "n_points",
                                             "confidence", "model_version", "data_source")},
        "decay": {
            "horizon_months": horizon_months,
            "model_version": decay.MODEL_VERSION,
            "curves": {k: {"plan_name": v["plan_name"], "points": v["points"],
                           "initial": v["initial"]} for k, v in curves.items()},
            "assumptions": curves["none"]["assumptions"],
        },
        "data_source": DATA_SOURCE_MOCK,
        "plan_version": pc.PLAN_VERSION,
    }
    return out


def disease_prediction(tenant_code: str, risk_id: str, months: int = 12) -> dict | None:
    """单点病害「未来 N 个月（默认 1 年）」：不修复 vs 经济型 vs 性能型 三组曲线"""
    detail = disease_detail(tenant_code, risk_id)
    if detail is None:
        return None
    d = detail["disease"]
    road = d["road_name"]
    stake = d["stake"]
    # 基准：优先该点所属百米段（桩号级）推算值，退回路段级
    base = pq.latest(tenant_code, road, stake)
    scope = "stake"
    if not base:
        base = pq.latest(tenant_code, road, None)
        scope = "road"
    grade = _point_grade(d)
    base_pci = (base or {}).get("pci")
    if base_pci is None:
        base_pci = pq.estimate_pci([{"disease_code": d["disease_code"],
                                     "risk_level": d["risk_level"]}], 100.0)["pci"]
    # 单点病害的严重程度折减：重病害按该点等级再降一档基准（显式、可复算）
    grade_penalty = {1: 0.0, 2: 3.0, 3: 7.0}.get(d.get("risk_level") or 2, 3.0)
    base_pci = max(5.0, float(base_pci) - grade_penalty)
    base_rqi = max(5.0, float((base or {}).get("rqi") or base_pci) - grade_penalty * 0.8)

    pred = decay.predict_multi(base_pci, months, None, rqi_base=base_rqi)
    pred.update({
        "tenant_code": tenant_code, "risk_id": str(risk_id),
        "disease": d, "baseline_scope": scope,
        "baseline": {"pci": round(base_pci, 2), "rqi": round(base_rqi, 2),
                     "source_pci": (base or {}).get("pci"),
                     "source": (base or {}).get("data_source") or pq.DATA_SOURCE_DERIVED,
                     "model_version": pq.MODEL_VERSION},
        "grade_penalty": {"level": d.get("risk_level"), "penalty_pci": grade_penalty,
                          "reason": "单点病害按其严重等级在所属百米段基准上再折减，重级折减更大"},
        "plans": {"economic": decay.plan_name("economic"),
                  "performance": decay.plan_name("performance"),
                  "none": decay.plan_name("none")},
        "data_source": DATA_SOURCE_MOCK,
        "note": "曲线为程序推算（decay 模型），非实测；页面需展示 model_version 与参数",
    })
    return pred


def _point_grade(d: dict) -> str:
    return {1: "light", 2: "medium", 3: "heavy"}.get(d.get("risk_level"), "unknown")


# ============================== 多语言（?lang=） ==============================
# 口径（与前端大屏 i18n 的 zh/en/ar 一致）：
#   · **不传 lang**（空串）或传非法值 → 本模块一行都不动，返回体与改造前**逐字段一致**（向后兼容）；
#   · 传 zh/en/ar → 把响应体里出现的病害名（键 `disease_name`）与等级名（键 `level_name`）
#     换成该语言，同时在**原位置旁边**保留原值 `disease_name_zh` / `level_name_zh`，
#     并在顶层回显 `lang`；
#   · `lang=zh` 只补 `*_zh` 与 `lang`，**不改任何一个中文字面**（不做"按码回填"，
#     避免把"横向裂缝补丁"这类变体名吃掉）；
#   · 字典命中不了的一律原样返回（hneg 的雪花 ID 病名照旧显示数字串），绝不臆造。
#
# 词表唯一权威在 `app/services/i18n_dict.py`，本模块只做"取名字 + 摆放"。

def normalize_lang(lang) -> str:
    """`?lang=` 归一：zh/en/ar → 该语言；空串或非法值 → `""`（= 不本地化，走旧行为）"""
    return i18n.normalize_lang(lang)


def _localize_name(display, code, lang: str) -> str:
    """病害显示名 → 该语言。三级顺序固定、可复算：

    ① 字面在词典里 → 按字面翻（保住"横向裂缝补丁"=Transverse crack patch 这类变体语义）；
    ② 字面不在词典、但病害码是已知路面病种码 → 用该码的标准名兜底；
    ③ 其余（雪花 ID、字典占位名、空值）→ **原样返回**，绝不臆造、绝不返回空串。
    """
    orig = "" if display is None else str(display)
    if not orig.strip():
        return orig
    if i18n.has_name(orig):
        return i18n.translate_name(orig, lang)
    if lang != i18n.DEFAULT_LANG:
        c = str(code or "").strip()
        # unclassified 不参与按码回填：它的"码"往往是兜底码，回填只会把原文（含雪花 ID）覆盖掉
        if c and c != pq.UNCLASSIFIED_CODE:
            by_code = i18n.name_of(c, lang)
            if by_code:
                return by_code
    return orig


def _walk_localize(node, lang: str) -> None:
    """就地把响应体里所有 `disease_name` / `level_name` 换成该语言（并保留 `*_zh` 原值）。"""
    if isinstance(node, dict):
        if "disease_name" in node:
            orig = node.get("disease_name")
            node["disease_name"] = _localize_name(orig, node.get("disease_code"), lang)
            node["disease_name_zh"] = "" if orig is None else str(orig)
        if "level_name" in node:
            orig = node.get("level_name")
            node["level_name_zh"] = "" if orig is None else str(orig)
            lv = node.get("risk_level")
            loc = i18n.levels(lang).get(lv) if isinstance(lv, int) else None
            if loc:
                node["level_name"] = loc
            # 等级为空（risk_level=null）时 level_name 是"未标注"占位文案：无对应等级，原样保留
        for v in list(node.values()):
            _walk_localize(v, lang)
    elif isinstance(node, list):
        for v in node:
            _walk_localize(v, lang)


def localize(out, lang):
    """端点统一后处理：按 `lang` 本地化病害名/等级名，并回显 `lang`。

    `lang` 为空或非法 → **原对象原样返回**（旧行为，零字段变化）。
    """
    code = normalize_lang(lang)
    if not code or not isinstance(out, (dict, list)):
        return out
    _walk_localize(out, code)
    if isinstance(out, dict):
        out["lang"] = code
    return out
