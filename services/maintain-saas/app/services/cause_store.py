# -*- coding: utf-8 -*-
"""病害成因分析 · 数据层（三张表 + 读写 + 分位数打标）

表：
  weather_daily           逐日气象（含连续降雨、冻融、骤降、汛期、P90/P95 打标）
  holiday_calendar        节假日（假期/免费通行/车流等级）
  cause_analysis_result   分析结果（结构化 JSON + provider + data_source）

要点：
  - 所有造假数据必须带 data_source='mock'，接口/前端/落库全链路透出；
  - 强降雨阈值按「区域 × 季节」用**本地历史分位数**计算（提示词 §3.3.1），
    并把 p90/p95 与 season 写回每一行，便于审计与敏感性检验；
  - 与后端既有的 price/patrol 模块解耦，仅复用 app.db 的连接与占位符惯例。
"""
from __future__ import annotations

import json

from app import db

ENGINE_VERSION = "cause-v3"                 # 当前引擎版本（含内核与生效包，由 cause_analysis 计算）
LEGACY_ENGINE_VERSIONS = ("cause-v1",)      # v1 结果继续可读（按版本渲染）
SCHEMA_VERSION = "v3"

DDL_PG = [
    """CREATE TABLE IF NOT EXISTS weather_daily (
           id BIGSERIAL PRIMARY KEY,
           region_code TEXT NOT NULL,
           day DATE NOT NULL,
           rainfall_mm NUMERIC(8,2) DEFAULT 0,
           is_rain BOOLEAN DEFAULT FALSE,
           rain_streak INTEGER DEFAULT 0,
           rain_streak_mm NUMERIC(8,2) DEFAULT 0,
           tmax NUMERIC(5,1), tmin NUMERIC(5,1), tavg NUMERIC(5,1),
           temp_drop_24h NUMERIC(5,1) DEFAULT 0,
           is_hot BOOLEAN DEFAULT FALSE,
           is_freeze_thaw BOOLEAN DEFAULT FALSE,
           is_flood_season BOOLEAN DEFAULT FALSE,
           season TEXT DEFAULT 'normal',
           is_heavy_rain BOOLEAN DEFAULT FALSE,
           is_extreme_rain BOOLEAN DEFAULT FALSE,
           p85_mm NUMERIC(8,2), p90_mm NUMERIC(8,2), p95_mm NUMERIC(8,2), p99_mm NUMERIC(8,2),
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TIMESTAMPTZ DEFAULT now(),
           UNIQUE (region_code, day, data_source))""",
    "CREATE INDEX IF NOT EXISTS idx_weather_region_day ON weather_daily (region_code, day)",
    """CREATE TABLE IF NOT EXISTS holiday_calendar (
           id BIGSERIAL PRIMARY KEY,
           day DATE NOT NULL,
           is_holiday BOOLEAN DEFAULT FALSE,
           holiday_name TEXT,
           holiday_days INTEGER DEFAULT 0,
           is_free_toll BOOLEAN DEFAULT FALSE,
           traffic_level TEXT DEFAULT '低',
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TIMESTAMPTZ DEFAULT now(),
           UNIQUE (day, data_source))""",
    """CREATE TABLE IF NOT EXISTS cause_analysis_result (
           id BIGSERIAL PRIMARY KEY,
           tenant_code TEXT NOT NULL,
           segment_id TEXT NOT NULL,
           road_name TEXT, stake_start TEXT, stake_end TEXT,
           disease_total INTEGER DEFAULT 0,
           payload TEXT,
           top_confidence TEXT, provider TEXT, data_source TEXT,
           engine_version TEXT NOT NULL,
           schema_version TEXT DEFAULT 'v3',
           pack_ids TEXT DEFAULT '',
           crt_time TIMESTAMPTZ DEFAULT now(),
           UNIQUE (tenant_code, segment_id, engine_version))""",
    "CREATE INDEX IF NOT EXISTS idx_cause_tenant ON cause_analysis_result (tenant_code, crt_time)",
    """CREATE TABLE IF NOT EXISTS tenant_region_pack (
           id BIGSERIAL PRIMARY KEY,
           tenant_code TEXT NOT NULL,
           pack_id TEXT NOT NULL,
           priority INTEGER DEFAULT 100,
           enabled BOOLEAN DEFAULT TRUE,
           note TEXT DEFAULT '',
           crt_time TIMESTAMPTZ DEFAULT now(),
           UNIQUE (tenant_code, pack_id))""",
    "CREATE INDEX IF NOT EXISTS idx_trp_tenant ON tenant_region_pack (tenant_code)",
    # ---- v3 扩展数据（当前为 mock；接真实数据后按 region_code+day 覆盖即可）----
    """CREATE TABLE IF NOT EXISTS geology_profile (
           id BIGSERIAL PRIMARY KEY,
           region_code TEXT NOT NULL,
           city_code TEXT NOT NULL DEFAULT '',
           city_name TEXT DEFAULT '',
           soil_type TEXT DEFAULT '',              -- karst|expansive|red_clay|soft|goaf|sabkha|saline|none
           free_swell_rate_pct NUMERIC(6,2),        -- 自由膨胀率（≥40% 判膨胀土）
           liquid_limit_pct NUMERIC(6,2),           -- 液限（>45% 指向红黏土）
           groundwater_depth_m NUMERIC(6,2),
           soil_salt_pct NUMERIC(6,3),
           soil_sulfate_pct NUMERIC(6,3),
           soil_chloride_ratio NUMERIC(6,2),
           karst_degree TEXT DEFAULT '',
           goaf_note TEXT DEFAULT '',
           utility_note TEXT DEFAULT '',
           notes TEXT DEFAULT '',
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TIMESTAMPTZ DEFAULT now(),
           UNIQUE (region_code, city_code))""",
    "CREATE INDEX IF NOT EXISTS idx_geology_region ON geology_profile (region_code)",
    """CREATE TABLE IF NOT EXISTS hourly_traffic (
           id BIGSERIAL PRIMARY KEY,
           region_code TEXT NOT NULL,
           day DATE NOT NULL,
           hour INTEGER NOT NULL,
           volume INTEGER DEFAULT 0,
           heavy_ratio NUMERIC(5,3) DEFAULT 0,
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TIMESTAMPTZ DEFAULT now(),
           UNIQUE (region_code, day, hour, data_source))""",
    "CREATE INDEX IF NOT EXISTS idx_traffic_region_day ON hourly_traffic (region_code, day)",
    """CREATE TABLE IF NOT EXISTS utility_records (
           id BIGSERIAL PRIMARY KEY,
           region_code TEXT NOT NULL,
           road_name TEXT DEFAULT '',
           stake TEXT DEFAULT '',
           kind TEXT NOT NULL,                      -- 管网改造|渗漏|井|绿化灌溉
           event_date DATE,
           note TEXT DEFAULT '',
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TIMESTAMPTZ DEFAULT now(),
           UNIQUE (region_code, road_name, stake, kind, event_date))""",
    "CREATE INDEX IF NOT EXISTS idx_utility_region ON utility_records (region_code)",
    """CREATE TABLE IF NOT EXISTS segment_city (
           id BIGSERIAL PRIMARY KEY,
           tenant_code TEXT NOT NULL,
           road_name TEXT NOT NULL,
           stake TEXT NOT NULL,
           city_code TEXT DEFAULT '',
           city_name TEXT DEFAULT '',
           province TEXT DEFAULT '',
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TIMESTAMPTZ DEFAULT now(),
           UNIQUE (tenant_code, road_name, stake))""",
    """CREATE TABLE IF NOT EXISTS cause_task (
           task_id TEXT PRIMARY KEY,
           tenant_code TEXT NOT NULL,
           status TEXT NOT NULL,                    -- running|success|failed|paused
           total INTEGER DEFAULT 0,
           done INTEGER DEFAULT 0,
           failed INTEGER DEFAULT 0,
           limit_n INTEGER DEFAULT 0,
           min_points INTEGER DEFAULT 30,
           provider TEXT DEFAULT 'deepseek',
           items TEXT DEFAULT '[]',
           cursor INTEGER DEFAULT 0,
           error TEXT DEFAULT '',
           crt_time TIMESTAMPTZ DEFAULT now(),
           upd_time TIMESTAMPTZ DEFAULT now())""",
]

# 老库补列（CREATE TABLE IF NOT EXISTS 不给已存在的表加列）
ADD_COLUMNS = {
    "cause_analysis_result": {"schema_version": "TEXT DEFAULT 'v3'", "pack_ids": "TEXT DEFAULT ''"},
    # v3 所需但原表没有的气象列（区/日粒度）
    "weather_daily": {
        "humidity_avg": "NUMERIC(5,1)",
        "humidity_night": "NUMERIC(5,1)",
        "dew_point": "NUMERIC(5,1)",
        "is_dew": "BOOLEAN DEFAULT FALSE",
        "road_temp_max": "NUMERIC(5,1)",
        "is_extreme_hot": "BOOLEAN DEFAULT FALSE",
        "diurnal_range": "NUMERIC(5,1)",
        "is_large_diurnal": "BOOLEAN DEFAULT FALSE",
        "is_strong_diurnal": "BOOLEAN DEFAULT FALSE",
        "wind_speed": "NUMERIC(5,1)",
        "is_dust_day": "BOOLEAN DEFAULT FALSE",
        "dust_level": "TEXT",
        "evaporation_mm": "NUMERIC(6,2)",
        "cum_rain_30d": "NUMERIC(8,2)",
        "cum_evap_30d": "NUMERIC(8,2)",
        "rain_event_id": "TEXT",
        "event_rainfall_mm": "NUMERIC(8,2)",
    },
}


def _sqlite_type(ddl: str) -> str:
    """PG 类型 → SQLite 近似类型（仅老库补列用）"""
    d = ddl.upper()
    if d.startswith("BOOLEAN"):
        return "INTEGER DEFAULT 0"
    if d.startswith("NUMERIC") or d.startswith("REAL"):
        return "REAL"
    if d.startswith("INTEGER") or d.startswith("BIGINT"):
        return "INTEGER"
    return "TEXT"

DDL_SQLITE = [
    """CREATE TABLE IF NOT EXISTS weather_daily (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           region_code TEXT NOT NULL, day TEXT NOT NULL,
           rainfall_mm REAL DEFAULT 0, is_rain INTEGER DEFAULT 0,
           rain_streak INTEGER DEFAULT 0, rain_streak_mm REAL DEFAULT 0,
           tmax REAL, tmin REAL, tavg REAL, temp_drop_24h REAL DEFAULT 0,
           is_hot INTEGER DEFAULT 0, is_freeze_thaw INTEGER DEFAULT 0,
           is_flood_season INTEGER DEFAULT 0, season TEXT DEFAULT 'normal',
           is_heavy_rain INTEGER DEFAULT 0, is_extreme_rain INTEGER DEFAULT 0,
           p85_mm REAL, p90_mm REAL, p95_mm REAL, p99_mm REAL,
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TEXT DEFAULT (datetime('now','localtime')),
           UNIQUE (region_code, day, data_source))""",
    "CREATE INDEX IF NOT EXISTS idx_weather_region_day ON weather_daily (region_code, day)",
    """CREATE TABLE IF NOT EXISTS holiday_calendar (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           day TEXT NOT NULL, is_holiday INTEGER DEFAULT 0, holiday_name TEXT,
           holiday_days INTEGER DEFAULT 0, is_free_toll INTEGER DEFAULT 0,
           traffic_level TEXT DEFAULT '低', data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TEXT DEFAULT (datetime('now','localtime')),
           UNIQUE (day, data_source))""",
    """CREATE TABLE IF NOT EXISTS cause_analysis_result (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           tenant_code TEXT NOT NULL, segment_id TEXT NOT NULL,
           road_name TEXT, stake_start TEXT, stake_end TEXT,
           disease_total INTEGER DEFAULT 0, payload TEXT,
           top_confidence TEXT, provider TEXT, data_source TEXT,
           engine_version TEXT NOT NULL,
           schema_version TEXT DEFAULT 'v3', pack_ids TEXT DEFAULT '',
           crt_time TEXT DEFAULT (datetime('now','localtime')),
           UNIQUE (tenant_code, segment_id, engine_version))""",
    "CREATE INDEX IF NOT EXISTS idx_cause_tenant ON cause_analysis_result (tenant_code, crt_time)",
    """CREATE TABLE IF NOT EXISTS tenant_region_pack (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           tenant_code TEXT NOT NULL, pack_id TEXT NOT NULL,
           priority INTEGER DEFAULT 100, enabled INTEGER DEFAULT 1, note TEXT DEFAULT '',
           crt_time TEXT DEFAULT (datetime('now','localtime')),
           UNIQUE (tenant_code, pack_id))""",
    "CREATE INDEX IF NOT EXISTS idx_trp_tenant ON tenant_region_pack (tenant_code)",
    """CREATE TABLE IF NOT EXISTS geology_profile (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           region_code TEXT NOT NULL, city_code TEXT NOT NULL DEFAULT '', city_name TEXT DEFAULT '',
           soil_type TEXT DEFAULT '', free_swell_rate_pct REAL, liquid_limit_pct REAL,
           groundwater_depth_m REAL, soil_salt_pct REAL, soil_sulfate_pct REAL, soil_chloride_ratio REAL,
           karst_degree TEXT DEFAULT '', goaf_note TEXT DEFAULT '', utility_note TEXT DEFAULT '',
           notes TEXT DEFAULT '', data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TEXT DEFAULT (datetime('now','localtime')),
           UNIQUE (region_code, city_code))""",
    """CREATE TABLE IF NOT EXISTS hourly_traffic (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           region_code TEXT NOT NULL, day TEXT NOT NULL, hour INTEGER NOT NULL,
           volume INTEGER DEFAULT 0, heavy_ratio REAL DEFAULT 0,
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TEXT DEFAULT (datetime('now','localtime')),
           UNIQUE (region_code, day, hour, data_source))""",
    """CREATE TABLE IF NOT EXISTS utility_records (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           region_code TEXT NOT NULL, road_name TEXT DEFAULT '', stake TEXT DEFAULT '',
           kind TEXT NOT NULL, event_date TEXT, note TEXT DEFAULT '',
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TEXT DEFAULT (datetime('now','localtime')),
           UNIQUE (region_code, road_name, stake, kind, event_date))""",
    """CREATE TABLE IF NOT EXISTS segment_city (
           id INTEGER PRIMARY KEY AUTOINCREMENT,
           tenant_code TEXT NOT NULL, road_name TEXT NOT NULL, stake TEXT NOT NULL,
           city_code TEXT DEFAULT '', city_name TEXT DEFAULT '', province TEXT DEFAULT '',
           data_source TEXT NOT NULL DEFAULT 'mock',
           crt_time TEXT DEFAULT (datetime('now','localtime')),
           UNIQUE (tenant_code, road_name, stake))""",
    """CREATE TABLE IF NOT EXISTS cause_task (
           task_id TEXT PRIMARY KEY, tenant_code TEXT NOT NULL, status TEXT NOT NULL,
           total INTEGER DEFAULT 0, done INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
           limit_n INTEGER DEFAULT 0, min_points INTEGER DEFAULT 30, provider TEXT DEFAULT 'deepseek',
           items TEXT DEFAULT '[]', cursor INTEGER DEFAULT 0, error TEXT DEFAULT '',
           crt_time TEXT DEFAULT (datetime('now','localtime')),
           upd_time TEXT DEFAULT (datetime('now','localtime')))""",
]


def _ph() -> str:
    return "%s" if db.is_pg() else "?"


def _exec(cur, sql, params=()):
    """PG 用 %s 占位，SQLite 用 ?；调用方传 PG 风格 SQL，这里做替换。"""
    if db.is_pg():
        cur.execute(sql, params)
    else:
        cur.execute(sql.replace("%s", "?"), params)


def ensure_schema() -> dict:
    """建表 + 老库补列（幂等；PG 用 IF NOT EXISTS，SQLite 先查列）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        for stmt in (DDL_PG if db.is_pg() else DDL_SQLITE):
            cur.execute(stmt)
        for table, cols in ADD_COLUMNS.items():
            if db.is_pg():
                for col, ddl in cols.items():
                    cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {ddl}")
            else:
                try:
                    have = {r["name"] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()}
                except Exception:  # noqa: BLE001 —— 表不存在时跳过
                    continue
                for col, ddl in cols.items():
                    if col not in have:
                        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {_sqlite_type(ddl)}")
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return stats()


def stats() -> dict:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        out = {}
        for t in ("weather_daily", "holiday_calendar", "cause_analysis_result"):
            _exec(cur, f"select count(*) as n from {t}")
            out[t] = int(cur.fetchone()["n"])
        _exec(cur, "select data_source, count(*) as n from weather_daily group by data_source")
        out["weather_by_source"] = {r["data_source"]: int(r["n"]) for r in cur.fetchall()}
        return out
    finally:
        conn.close()


# ---------------- 气象 ----------------

WEATHER_COLS = ("region_code", "day", "rainfall_mm", "is_rain", "rain_streak", "rain_streak_mm",
                "tmax", "tmin", "tavg", "temp_drop_24h", "is_hot", "is_freeze_thaw",
                "is_flood_season", "season", "data_source")


def upsert_weather(rows: list[dict], batch: int = 2000) -> int:
    """批量幂等写入（按 region_code+day+data_source 覆盖）"""
    conn = db.get_conn()
    n = 0
    try:
        cur = db.dict_cursor(conn)
        cols = ",".join(WEATHER_COLS)
        ph = ",".join([_ph()] * len(WEATHER_COLS))
        update = ",".join(f"{c}=EXCLUDED.{c}" for c in WEATHER_COLS if c not in ("region_code", "day", "data_source"))
        sql = f"INSERT INTO weather_daily ({cols}) VALUES ({ph}) ON CONFLICT (region_code, day, data_source) DO UPDATE SET {update}"
        for i in range(0, len(rows), batch):
            chunk = rows[i:i + batch]
            params = [tuple(r.get(c) for c in WEATHER_COLS) for r in chunk]
            if db.is_pg():
                cur.executemany(sql, params)
            else:
                cur.executemany(sql.replace("%s", "?"), params)
            n += len(chunk)
        if not db.is_pg():
            conn.commit()
        return n
    finally:
        conn.close()


def upsert_holidays(rows: list[dict], batch: int = 2000) -> int:
    cols = ("day", "is_holiday", "holiday_name", "holiday_days", "is_free_toll",
            "traffic_level", "data_source")
    conn = db.get_conn()
    n = 0
    try:
        cur = db.dict_cursor(conn)
        ph = ",".join([_ph()] * len(cols))
        update = ",".join(f"{c}=EXCLUDED.{c}" for c in cols if c not in ("day", "data_source"))
        sql = (f"INSERT INTO holiday_calendar ({','.join(cols)}) VALUES ({ph}) "
               f"ON CONFLICT (day, data_source) DO UPDATE SET {update}")
        for i in range(0, len(rows), batch):
            chunk = rows[i:i + batch]
            params = [tuple(r.get(c) for c in cols) for r in chunk]
            if db.is_pg():
                cur.executemany(sql, params)
            else:
                cur.executemany(sql.replace("%s", "?"), params)
            n += len(chunk)
        if not db.is_pg():
            conn.commit()
        return n
    finally:
        conn.close()


def weather_series(region_code: str, start=None, end=None, data_source: str = "mock") -> list[dict]:
    """按日取气象序列（升序）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = "select * from weather_daily where region_code = %s and data_source = %s"
        params = [region_code, data_source]
        if start:
            sql += " and day >= %s"
            params.append(start)
        if end:
            sql += " and day <= %s"
            params.append(end)
        sql += " order by day"
        _exec(cur, sql, tuple(params))
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def holiday_map(start=None, end=None, data_source: str = "mock") -> dict:
    """{日期字符串: {is_holiday, traffic_level, is_free_toll, holiday_name, holiday_days}}"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = "select * from holiday_calendar where data_source = %s"
        params = [data_source]
        if start:
            sql += " and day >= %s"
            params.append(start)
        if end:
            sql += " and day <= %s"
            params.append(end)
        _exec(cur, sql, tuple(params))
        out = {}
        for r in cur.fetchall():
            d = r["day"]
            key = d.isoformat() if hasattr(d, "isoformat") else str(d)
            out[key] = {"is_holiday": bool(r["is_holiday"]), "traffic_level": r["traffic_level"],
                        "is_free_toll": bool(r["is_free_toll"]), "holiday_name": r["holiday_name"],
                        "holiday_days": int(r["holiday_days"] or 0)}
        return out
    finally:
        conn.close()


def quantiles(region_code: str, season: str | None = None, data_source: str = "mock") -> dict:
    """按区域（可再按季节）计算降雨分位数 P85/P90/P95（仅统计降雨日 rainfall>0）。

    提示词 §3.3.1：归因阈值必须相对化、按区域分区计算。
    """
    rows = [r for r in weather_series(region_code, data_source=data_source)
            if (r.get("rainfall_mm") or 0) > 0 and (season is None or r.get("season") == season)]
    vals = sorted(float(r["rainfall_mm"]) for r in rows)

    def q(p):
        if not vals:
            return None
        k = (len(vals) - 1) * p
        lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
        return round(vals[lo] + (vals[hi] - vals[lo]) * (k - lo), 2)

    return {"region_code": region_code, "season": season or "all", "rain_days": len(vals),
            "p85": q(0.85), "p90": q(0.90), "p95": q(0.95), "p99": q(0.99),
            "max": vals[-1] if vals else None}


def label_events(region_code: str, data_source: str = "mock") -> dict:
    """按「区域 × 季节」的本地分位数给每一天打标：is_heavy_rain / is_extreme_rain。

    提示词 §3.3.1：汛期上调至 P95，非汛期下调至 P80（这里用 P85 作为非汛期门槛，
    并把三档阈值写回每行，供敏感性检验）。
    """
    all_q = quantiles(region_code, None, data_source)
    flood_q = quantiles(region_code, "flood", data_source)
    normal_q = quantiles(region_code, "normal", data_source)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        _exec(cur, "select day, rainfall_mm, season from weather_daily where region_code = %s and data_source = %s",
              (region_code, data_source))
        rows = [dict(r) for r in cur.fetchall()]
        heavy = 0
        extreme = 0
        for r in rows:
            season = r.get("season") or "normal"
            qs = flood_q if season == "flood" else normal_q
            if not qs.get("p90"):
                qs = all_q
            p85, p90, p95 = qs.get("p85"), qs.get("p90"), qs.get("p95")
            mm = float(r.get("rainfall_mm") or 0)
            # 归因触发线：汛期用 P95，非汛期用 P85（提示词 §3.3.1(3)）
            trig = p95 if season == "flood" else p85
            is_heavy = bool(trig is not None and mm >= trig)
            p99 = qs.get("p99") or all_q.get("p99")
            is_extreme = bool(p99 is not None and mm >= p99)
            if is_heavy:
                heavy += 1
            if is_extreme:
                extreme += 1
            day = r["day"]
            _exec(cur,
                  "update weather_daily set is_heavy_rain=%s, is_extreme_rain=%s, "
                  "p85_mm=%s, p90_mm=%s, p95_mm=%s, p99_mm=%s "
                  "where region_code=%s and day=%s and data_source=%s",
                  (is_heavy, is_extreme, p85, p90, p95, p99, region_code, day, data_source))
        if not db.is_pg():
            conn.commit()
        return {"region_code": region_code, "rows": len(rows), "heavy": heavy, "extreme": extreme,
                "all": all_q, "flood": flood_q, "normal": normal_q}
    finally:
        conn.close()


# ---------------- 结果 ----------------

def save_result(tenant_code: str, segment_id: str, payload: dict, *,
                road_name: str = "", stake_start: str = "", stake_end: str = "",
                disease_total: int = 0, provider: str = "", data_source: str = "mock",
                engine_version: str = ENGINE_VERSION,
                schema_version: str = SCHEMA_VERSION,
                pack_ids: list[str] | None = None) -> None:
    """落库（同 tenant+segment+engine_version 覆盖；换内核/换包 → 新版本新行，旧结论仍可读）"""
    top = ""
    hyps = payload.get("cause_hypotheses") or []
    if hyps:
        top = (hyps[0] or {}).get("confidence", "") or ""
    now_sql = "now()" if db.is_pg() else "datetime('now','localtime')"
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        _exec(cur, f"""
            INSERT INTO cause_analysis_result
              (tenant_code, segment_id, road_name, stake_start, stake_end, disease_total,
               payload, top_confidence, provider, data_source, engine_version,
               schema_version, pack_ids)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (tenant_code, segment_id, engine_version) DO UPDATE SET
               payload=EXCLUDED.payload, road_name=EXCLUDED.road_name,
               stake_start=EXCLUDED.stake_start, stake_end=EXCLUDED.stake_end,
               disease_total=EXCLUDED.disease_total, top_confidence=EXCLUDED.top_confidence,
               provider=EXCLUDED.provider, data_source=EXCLUDED.data_source,
               schema_version=EXCLUDED.schema_version, pack_ids=EXCLUDED.pack_ids,
               crt_time={now_sql}
        """, (tenant_code, segment_id, road_name, stake_start, stake_end, int(disease_total or 0),
              json.dumps(payload, ensure_ascii=False), top, provider, data_source, engine_version,
              schema_version, ",".join(pack_ids or [])))
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()


def list_results(tenant_code: str, limit: int = 50) -> list[dict]:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        _exec(cur, """select tenant_code, segment_id, road_name, stake_start, stake_end,
                             disease_total, top_confidence, provider, data_source, engine_version,
                             schema_version, pack_ids, crt_time
                      from cause_analysis_result where tenant_code = %s
                      order by crt_time desc limit %s""", (tenant_code, int(limit)))
        out = []
        for r in cur.fetchall():
            d = dict(r)
            if hasattr(d.get("crt_time"), "isoformat"):
                d["crt_time"] = d["crt_time"].isoformat()
            out.append(d)
        return out
    finally:
        conn.close()


def get_result(tenant_code: str, segment_id: str, engine_version: str | None = None) -> dict | None:
    """取某路段的分析结果。

    engine_version=None（默认）→ 先取当前引擎版本，取不到则回退**最新一行**（v1 老结果仍可读）。
    """
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        ver = engine_version
        if ver is None:
            _exec(cur, """select * from cause_analysis_result
                          where tenant_code=%s and segment_id=%s and engine_version=%s""",
                  (tenant_code, segment_id, ENGINE_VERSION))
            r = cur.fetchone()
            if not r:
                _exec(cur, """select * from cause_analysis_result
                              where tenant_code=%s and segment_id=%s
                              order by crt_time desc limit 1""", (tenant_code, segment_id))
                r = cur.fetchone()
        else:
            _exec(cur, """select * from cause_analysis_result
                          where tenant_code=%s and segment_id=%s and engine_version=%s""",
                  (tenant_code, segment_id, ver))
            r = cur.fetchone()
        if not r:
            return None
        d = dict(r)
        d["payload"] = json.loads(d["payload"]) if d.get("payload") else {}
        if hasattr(d.get("crt_time"), "isoformat"):
            d["crt_time"] = d["crt_time"].isoformat()
        return d
    finally:
        conn.close()


# ---------------- 租户 ↔ 补充包绑定（"能加包"的落地入口） ----------------

def bind_pack(tenant_code: str, pack_id: str, priority: int = 100,
              enabled: bool = True, note: str = "") -> None:
    """把地区补充包绑到租户（幂等；同一租户可绑多个包）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        _exec(cur, """INSERT INTO tenant_region_pack (tenant_code, pack_id, priority, enabled, note)
                      VALUES (%s,%s,%s,%s,%s)
                      ON CONFLICT (tenant_code, pack_id) DO UPDATE SET
                         priority=EXCLUDED.priority, enabled=EXCLUDED.enabled, note=EXCLUDED.note""",
              (tenant_code, pack_id, int(priority), bool(enabled), note))
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()


def unbind_pack(tenant_code: str, pack_id: str) -> int:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        _exec(cur, "DELETE FROM tenant_region_pack WHERE tenant_code=%s AND pack_id=%s",
              (tenant_code, pack_id))
        n = cur.rowcount
        if not db.is_pg():
            conn.commit()
        return int(n or 0)
    finally:
        conn.close()


def list_bindings(tenant_code: str | None = None) -> list[dict]:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        if tenant_code:
            _exec(cur, """select tenant_code, pack_id, priority, enabled, note from tenant_region_pack
                          where tenant_code=%s order by priority desc, pack_id""", (tenant_code,))
        else:
            _exec(cur, """select tenant_code, pack_id, priority, enabled, note from tenant_region_pack
                          order by tenant_code, priority desc, pack_id""")
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def tenant_packs(tenant_code: str) -> list[str]:
    """租户已启用的包 id 列表（空列表 = 未绑定 → 内核 + 全部可匹配包，见 cause_pack.select）"""
    try:
        return [r["pack_id"] for r in list_bindings(tenant_code) if r.get("enabled")]
    except Exception:  # noqa: BLE001 —— 表未建/查询失败不应影响分析主链路
        return []


def _coerce(row: dict | None) -> dict | None:
    """把 DB 行里的 Decimal / date 转成可 JSON 序列化的 float/str
    （psycopg2 对 NUMERIC 返回 Decimal，直接进 payload 会在落库/响应时报 not JSON serializable）"""
    if row is None:
        return None
    from decimal import Decimal
    out = {}
    for k, v in row.items():
        if isinstance(v, Decimal):
            out[k] = float(v)
        elif hasattr(v, "isoformat") and not isinstance(v, (str, bytes)):
            out[k] = v.isoformat()
        else:
            out[k] = v
    return out


# ---------------- v3 扩展数据：地质 / 分时段车流 / 管网 / 市州映射 ----------------

def geology_for(region_code: str, city_code: str = "") -> dict | None:
    """取区域（或市州级）地质属性；市州级优先，缺则回退区域级"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        if city_code:
            _exec(cur, "select * from geology_profile where region_code=%s and city_code=%s",
                  (region_code, city_code))
            r = cur.fetchone()
            if r:
                return _coerce(dict(r))
        _exec(cur, "select * from geology_profile where region_code=%s and city_code='' limit 1",
              (region_code,))
        r = cur.fetchone()
        return _coerce(dict(r)) if r else None
    except Exception:  # noqa: BLE001
        return None
    finally:
        conn.close()


def traffic_window(region_code: str, start=None, end=None) -> list[dict]:
    """分时段车流（小时级）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = "select day, hour, volume, heavy_ratio from hourly_traffic where region_code=%s"
        params: list = [region_code]
        if start:
            sql += " and day >= %s"
            params.append(start)
        if end:
            sql += " and day <= %s"
            params.append(end)
        _exec(cur, sql + " order by day, hour", tuple(params))
        return [_coerce(dict(r)) for r in cur.fetchall()]
    except Exception:  # noqa: BLE001
        return []
    finally:
        conn.close()


def utility_for(region_code: str, road_name: str = "", stake: str = "") -> list[dict]:
    """管网/渗漏/井 记录（先精确路段，再全区域）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        if road_name:
            _exec(cur, """select kind, road_name, stake, event_date, note from utility_records
                          where region_code=%s and road_name=%s order by event_date""",
                  (region_code, road_name))
            rows = [_coerce(dict(r)) for r in cur.fetchall()]
            if rows:
                return rows
        _exec(cur, """select kind, road_name, stake, event_date, note from utility_records
                      where region_code=%s order by event_date""", (region_code,))
        return [_coerce(dict(r)) for r in cur.fetchall()]
    except Exception:  # noqa: BLE001
        return []
    finally:
        conn.close()


def segment_city_of(tenant_code: str, road_name: str, stake: str) -> dict | None:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        _exec(cur, """select city_code, city_name, province from segment_city
                      where tenant_code=%s and road_name=%s and stake=%s""",
              (tenant_code, road_name, stake))
        r = cur.fetchone()
        return _coerce(dict(r)) if r else None
    except Exception:  # noqa: BLE001
        return None
    finally:
        conn.close()


# ---------------- 批量任务（持久化 + 断点续跑） ----------------

def create_task(task_id: str, tenant_code: str, total: int, limit_n: int,
                min_points: int, provider: str) -> None:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        now = "now()" if db.is_pg() else "datetime('now','localtime')"
        _exec(cur, f"""insert into cause_task
                       (task_id, tenant_code, status, total, done, failed, limit_n, min_points,
                        provider, items, cursor, crt_time, upd_time)
                       values (%s,%s,'running',%s,0,0,%s,%s,%s,'[]',0,{now},{now})""",
              (task_id, tenant_code, int(total), int(limit_n), int(min_points), provider))
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()


def update_task(task_id: str, **fields) -> None:
    if not fields:
        return
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        now = "now()" if db.is_pg() else "datetime('now','localtime')"
        sets = ", ".join(f"{k}=%s" for k in fields)
        _exec(cur, f"update cause_task set {sets}, upd_time={now} where task_id=%s",
              tuple(fields.values()) + (task_id,))
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()


def get_task(task_id: str) -> dict | None:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        _exec(cur, "select * from cause_task where task_id=%s", (task_id,))
        r = cur.fetchone()
        if not r:
            return None
        d = dict(r)
        try:
            d["items"] = json.loads(d.get("items") or "[]")
        except Exception:  # noqa: BLE001
            d["items"] = []
        for k in ("crt_time", "upd_time"):
            if hasattr(d.get(k), "isoformat"):
                d[k] = d[k].isoformat()
        return d
    finally:
        conn.close()


def list_tasks(tenant_code: str | None = None, limit: int = 20) -> list[dict]:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        if tenant_code:
            _exec(cur, """select task_id, tenant_code, status, total, done, failed, provider,
                                 crt_time, upd_time from cause_task where tenant_code=%s
                          order by crt_time desc limit %s""", (tenant_code, int(limit)))
        else:
            _exec(cur, """select task_id, tenant_code, status, total, done, failed, provider,
                                 crt_time, upd_time from cause_task
                          order by crt_time desc limit %s""", (int(limit),))
        return [dict(r) for r in cur.fetchall()]
    except Exception:  # noqa: BLE001
        return []
    finally:
        conn.close()
