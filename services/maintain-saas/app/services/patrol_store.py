# -*- coding: utf-8 -*-
"""巡查（BVR）数据层：字典表 + 租户巡查数据表 + 幂等同步 + 查询聚合。

设计要点
- **租户隔离**：所有表都带 `tenant_code`，所有查询必须传 tenant_code（无租户上下文不返回数据）；
- **幂等**：来源 id / 业务键做唯一约束 + upsert，重复执行不产生重复行，按 `sync_batch_no` 可整批回滚；
- **可追溯**：每行记 `src`（来源）与 `sync_batch_no`；
- **不出网、不编造**：本模块只做结构化落库与聚合，不参与金额计算（金额仍由 price_store 负责）。

表清单：
  bvr_risk_type_map    BVR 风险类型 → 我方病种/细目的映射字典（B 方案：置信度可维护）
  bvr_dict             通用字典（dispose_type 等）
  patrol_risk_point    巡查风险点明细（hneg 2,828）
  patrol_pothole_daily 坑槽日报（含面积与修复，唯一可算钱的来源）
  patrol_risk_daily    风险分类日统计（趋势）
  patrol_check_task    巡查任务
  patrol_advice_log    问诊留痕（为效果闭环铺路）
"""
import time

from app import db

# 业务确认的 dispose_type 字典（2026-09）
DISPOSE_DICT = [
    ("0", "日常保洁"), ("1", "日常养护"), ("3", "暂不处置"), ("4", "无需处置"),
    # 远端数据里出现的第 5 个值，业务方尚未确认（327 条），先显式标注避免被当成"未标注"
    ("5", "待确认（BVR 新值）"),
]

# 业务确认的 13 个病种名 + 数据反推的 ID 映射（B 方案：先用反推，权威对照到位后改表即生效）
# confidence: high=等级分布高度吻合 / mid=有多条佐证 / low=仅按数量顺序推断
RISK_TYPE_SEED = [
    ("9200467155125920", "裂缝轻", "9424678488671904", "crack", "裂缝", "B202-2-2", 0.90, "infer", "L1 占 99.9%"),
    ("7102626035919520", "裂缝中", "9424678487197344", "crack", "裂缝", "B202-2-2", 0.85, "infer", "L2 占 79%"),
    ("8177985189316256", "网裂", "9424681934096032", "crack_alligator", "龟裂", "B202-2-2", 0.85, "infer", "L2 占 99.4%"),
    ("7102625915955872", "裂缝重", "9424678488082080", "crack", "裂缝", "B202-2-2", 0.60, "infer", "L2 69% / L3 27%"),
    ("7102609412516512", "坑槽", "9424678488311456", "pothole", "坑槽", "B202-3-1", 0.60, "infer", "唯一有较多日常养护"),
    ("7102626149231264", "补丁", "9424678487918240", "patch", "补丁", "", 0.40, "infer", "待业务确认（暂不挂价）"),
    ("7159527919086240", "错台", "9424678488966816", "faulting", "错台", "", 0.35, "infer", "L1 100%"),
    ("9200467162236576", "沉陷", "9424681934292640", "settlement", "沉陷", "B201-7", 0.35, "infer", "L1 100%"),
    ("8276962133247648", "车辙", "9424681933702816", "rut", "车辙", "B202-7", 0.35, "infer", "L1 91%"),
    ("7159528117856928", "拥包", "9424678487426720", "blowup", "拥包", "", 0.35, "infer", "L1 100%"),
    ("9200467168429728", "松散", "9424681934292640", "raveling", "松散", "B202-2-1", 0.35, "infer", "L1 100%"),
    ("7102626282367648", "块状裂缝", "9424678487590560", "block_crack", "块状裂缝", "", 0.30, "infer", "待业务确认（暂不挂价）"),
    ("9424678488671904", "龟裂", "9424678488671904", "crack_alligator", "龟裂", "B202-2-2", 0.30, "infer", "仅 1 条"),
]

RISK_POINT_SRC = "local_bvr_risk"   # 风险点明细来源（我方 dev 库既有副本）
BVR_SRC = "bvr"                     # 其余三张表来源（BVR 只读通道）


# ---------------- 建表 ----------------

def _init_patrol_tables(conn):
    if db.is_pg():
        stmts = [
            """CREATE TABLE IF NOT EXISTS bvr_risk_type_map (
                   risk_type TEXT PRIMARY KEY, risk_type_name TEXT, children_risk_type TEXT,
                   disease_code TEXT, disease_name TEXT, item_no TEXT,
                   confidence NUMERIC(3,2), source TEXT, confirmed_by TEXT, remark TEXT,
                   crt_time TIMESTAMPTZ DEFAULT now(), upd_time TIMESTAMPTZ DEFAULT now())""",
            """CREATE TABLE IF NOT EXISTS bvr_dict (
                   dict_type TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
                   sort_order INTEGER DEFAULT 0, remark TEXT,
                   PRIMARY KEY (dict_type, code))""",
            """CREATE TABLE IF NOT EXISTS patrol_risk_point (
                   id BIGSERIAL PRIMARY KEY, tenant_code TEXT NOT NULL, risk_id TEXT NOT NULL,
                   risk_type TEXT, children_risk_type TEXT, risk_level INTEGER,
                   road_name TEXT, stake TEXT, longitude DOUBLE PRECISION, latitude DOUBLE PRECISION,
                   image_url TEXT, dispose_type TEXT, risk_time TIMESTAMPTZ,
                   src TEXT, sync_batch_no TEXT,
                   crt_time TIMESTAMPTZ DEFAULT now(), upd_time TIMESTAMPTZ DEFAULT now(),
                   UNIQUE (tenant_code, risk_id))""",
            """CREATE TABLE IF NOT EXISTS patrol_pothole_daily (
                   id BIGSERIAL PRIMARY KEY, tenant_code TEXT NOT NULL, road_name TEXT NOT NULL,
                   track_time TEXT NOT NULL, pothole_count INTEGER, pothole_area NUMERIC(12,4),
                   repaired_count INTEGER, repaired_area NUMERIC(12,4),
                   sync_batch_no TEXT, crt_time TIMESTAMPTZ DEFAULT now(),
                   UNIQUE (tenant_code, road_name, track_time))""",
            """CREATE TABLE IF NOT EXISTS patrol_risk_daily (
                   id BIGSERIAL PRIMARY KEY, tenant_code TEXT NOT NULL, risk_type TEXT NOT NULL,
                   risk_date DATE NOT NULL, city_code TEXT NOT NULL DEFAULT '', risk_num INTEGER,
                   sync_batch_no TEXT, crt_time TIMESTAMPTZ DEFAULT now(),
                   UNIQUE (tenant_code, risk_type, risk_date, city_code))""",
            """CREATE TABLE IF NOT EXISTS patrol_check_task (
                   id BIGSERIAL PRIMARY KEY, tenant_code TEXT NOT NULL, task_id TEXT NOT NULL,
                   day DATE, car_id TEXT, base_type INTEGER,
                   sync_batch_no TEXT, crt_time TIMESTAMPTZ DEFAULT now(),
                   UNIQUE (tenant_code, task_id))""",
            """CREATE TABLE IF NOT EXISTS patrol_advice_log (
                   id BIGSERIAL PRIMARY KEY, advice_id TEXT NOT NULL, tenant_code TEXT NOT NULL,
                   risk_id TEXT, road_name TEXT, disease_code TEXT, disease_name TEXT,
                   qty NUMERIC(12,4), unit TEXT, amount_text TEXT, price_source TEXT,
                   level TEXT, provider TEXT, query_text TEXT, answer TEXT,
                   crt_time TIMESTAMPTZ DEFAULT now(), UNIQUE (advice_id))""",
        ]
    else:
        stmts = [
            """CREATE TABLE IF NOT EXISTS bvr_risk_type_map (
                   risk_type TEXT PRIMARY KEY, risk_type_name TEXT, children_risk_type TEXT,
                   disease_code TEXT, disease_name TEXT, item_no TEXT,
                   confidence REAL, source TEXT, confirmed_by TEXT, remark TEXT,
                   crt_time TEXT DEFAULT (datetime('now','localtime')),
                   upd_time TEXT DEFAULT (datetime('now','localtime')))""",
            """CREATE TABLE IF NOT EXISTS bvr_dict (
                   dict_type TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
                   sort_order INTEGER DEFAULT 0, remark TEXT,
                   PRIMARY KEY (dict_type, code))""",
            """CREATE TABLE IF NOT EXISTS patrol_risk_point (
                   id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_code TEXT NOT NULL, risk_id TEXT NOT NULL,
                   risk_type TEXT, children_risk_type TEXT, risk_level INTEGER,
                   road_name TEXT, stake TEXT, longitude REAL, latitude REAL,
                   image_url TEXT, dispose_type TEXT, risk_time TEXT,
                   src TEXT, sync_batch_no TEXT,
                   crt_time TEXT DEFAULT (datetime('now','localtime')),
                   upd_time TEXT DEFAULT (datetime('now','localtime')),
                   UNIQUE (tenant_code, risk_id))""",
            """CREATE TABLE IF NOT EXISTS patrol_pothole_daily (
                   id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_code TEXT NOT NULL,
                   road_name TEXT NOT NULL, track_time TEXT NOT NULL,
                   pothole_count INTEGER, pothole_area REAL, repaired_count INTEGER,
                   repaired_area REAL, sync_batch_no TEXT,
                   crt_time TEXT DEFAULT (datetime('now','localtime')),
                   UNIQUE (tenant_code, road_name, track_time))""",
            """CREATE TABLE IF NOT EXISTS patrol_risk_daily (
                   id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_code TEXT NOT NULL,
                   risk_type TEXT NOT NULL, risk_date TEXT NOT NULL,
                   city_code TEXT NOT NULL DEFAULT '', risk_num INTEGER, sync_batch_no TEXT,
                   crt_time TEXT DEFAULT (datetime('now','localtime')),
                   UNIQUE (tenant_code, risk_type, risk_date, city_code))""",
            """CREATE TABLE IF NOT EXISTS patrol_check_task (
                   id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_code TEXT NOT NULL,
                   task_id TEXT NOT NULL, day TEXT, car_id TEXT, base_type INTEGER,
                   sync_batch_no TEXT, crt_time TEXT DEFAULT (datetime('now','localtime')),
                   UNIQUE (tenant_code, task_id))""",
            """CREATE TABLE IF NOT EXISTS patrol_advice_log (
                   id INTEGER PRIMARY KEY AUTOINCREMENT, advice_id TEXT NOT NULL,
                   tenant_code TEXT NOT NULL, risk_id TEXT, road_name TEXT,
                   disease_code TEXT, disease_name TEXT, qty REAL, unit TEXT,
                   amount_text TEXT, price_source TEXT, level TEXT, provider TEXT,
                   query_text TEXT, answer TEXT,
                   crt_time TEXT DEFAULT (datetime('now','localtime')), UNIQUE (advice_id))""",
        ]
    for s in stmts:
        conn.execute(s) if not db.is_pg() else db.dict_cursor(conn).execute(s)
    if not db.is_pg():
        conn.commit()


def ensure_schema() -> dict:
    """建表（幂等）+ 种子字典；返回统计"""
    conn = db.get_conn()
    try:
        _init_patrol_tables(conn)
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    seed_dictionaries()
    return stats_seed()


def _ph() -> str:
    return "%s" if db.is_pg() else "?"


def seed_dictionaries() -> dict:
    """种子化类型映射与 dispose_type 字典（幂等：冲突则更新名称/病种，但**不覆盖 confirmed_by 人工确认**）"""
    conn = db.get_conn()
    n_map = n_dict = 0
    try:
        cur = db.dict_cursor(conn)
        ph = _ph()
        for row in RISK_TYPE_SEED:
            rt, name, child, dcode, dname, item, conf, src, remark = row
            if db.is_pg():
                cur.execute(
                    "INSERT INTO bvr_risk_type_map (risk_type, risk_type_name, children_risk_type,"
                    " disease_code, disease_name, item_no, confidence, source, remark)"
                    " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                    " ON CONFLICT (risk_type) DO UPDATE SET risk_type_name = EXCLUDED.risk_type_name,"
                    " children_risk_type = EXCLUDED.children_risk_type,"
                    " disease_code = EXCLUDED.disease_code, disease_name = EXCLUDED.disease_name,"
                    " item_no = EXCLUDED.item_no, confidence = EXCLUDED.confidence,"
                    " remark = EXCLUDED.remark, upd_time = now()"
                    " WHERE bvr_risk_type_map.confirmed_by IS NULL", row[:9])
            else:
                cur.execute(
                    "INSERT INTO bvr_risk_type_map (risk_type, risk_type_name, children_risk_type,"
                    " disease_code, disease_name, item_no, confidence, source, remark)"
                    " VALUES (?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT (risk_type) DO UPDATE SET risk_type_name = excluded.risk_type_name,"
                    " children_risk_type = excluded.children_risk_type,"
                    " disease_code = excluded.disease_code, disease_name = excluded.disease_name,"
                    " item_no = excluded.item_no, confidence = excluded.confidence,"
                    " remark = excluded.remark"
                    " WHERE bvr_risk_type_map.confirmed_by IS NULL", row[:9])
            n_map += 1
        for i, (code, name) in enumerate(DISPOSE_DICT):
            if db.is_pg():
                cur.execute("INSERT INTO bvr_dict (dict_type, code, name, sort_order)"
                            " VALUES ('dispose_type',%s,%s,%s)"
                            " ON CONFLICT (dict_type, code) DO UPDATE SET name = EXCLUDED.name",
                            (code, name, i))
            else:
                cur.execute("INSERT INTO bvr_dict (dict_type, code, name, sort_order)"
                            " VALUES ('dispose_type',?,?,?)"
                            " ON CONFLICT (dict_type, code) DO UPDATE SET name = excluded.name",
                            (code, name, i))
            n_dict += 1
        # 子类型码也要能映射：远端部分记录的 risk_type 存的是 children_risk_type 值
        # （例：9424678488966816 = 错台 的子类型码，实测 2,221 条）。已在种子里的键不覆盖。
        explicit = {r[0] for r in RISK_TYPE_SEED}
        for row in RISK_TYPE_SEED:
            rt, name, child, dcode, dname, item, conf, src, remark = row
            if not child or child in explicit:
                continue
            child_row = (child, name, child, dcode, dname, item, round(float(conf) - 0.05, 2),
                         src, f"由子类型码映射（父 {rt}）：{remark}")
            if db.is_pg():
                cur.execute(
                    "INSERT INTO bvr_risk_type_map (risk_type, risk_type_name, children_risk_type,"
                    " disease_code, disease_name, item_no, confidence, source, remark)"
                    " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                    " ON CONFLICT (risk_type) DO NOTHING", child_row)
            else:
                cur.execute(
                    "INSERT INTO bvr_risk_type_map (risk_type, risk_type_name, children_risk_type,"
                    " disease_code, disease_name, item_no, confidence, source, remark)"
                    " VALUES (?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT (risk_type) DO NOTHING", child_row)
            n_map += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return {"type_map": n_map, "dict": n_dict}


def stats_seed() -> dict:
    return {"type_map": len(RISK_TYPE_SEED), "dispose_dict": len(DISPOSE_DICT)}


# ---------------- 同步（幂等） ----------------

def sync_tenant(tenant_code: str, batch_no: str | None = None, src_org: str | None = None) -> dict:
    """同步某租户的巡查数据（幂等，批量 upsert）。
    - 风险点：来源为我方库既有副本表 `bvr_t_risk`（按 org_code 过滤）
    - 坑槽日报 / 风险日统计 / 巡查任务：来源为 BVR 只读通道
    """
    from app.services import bvr

    batch = batch_no or time.strftime("%Y%m%d%H%M%S")
    org = src_org or tenant_code
    out = {"tenant_code": tenant_code, "batch_no": batch, "risk_point": 0,
           "pothole_daily": 0, "risk_daily": 0, "check_task": 0, "errors": [], "cost_ms": 0}
    t0 = time.time()

    # 1) 风险点：**优先 BVR 远端 public.bvr_t_risk（权威、量大）**；远端不可用则回退本库副本 bvr_t_risk
    try:
        by_id = {}
        src_kind = ""
        if bvr.enabled():
            try:
                for d in bvr.query(
                        "select id, risk_type, children_risk_type, risk_level, road_name, stake,"
                        " longitude, latitude, track_image, dispose_type, crt_time"
                        " from public.bvr_t_risk where org_code = %s", (org,), limit=200000):
                    by_id[str(d["id"])] = d
                src_kind = "bvr_remote"
            except Exception as e:
                out["errors"].append(f"risk_point(remote): {type(e).__name__}: {e}")
        if not by_id:
            conn = db.get_conn()
            try:
                cur = db.dict_cursor(conn)
                cur.execute(f"SELECT id, risk_type, children_risk_type, risk_level, road_name, stake,"
                            f" longitude, latitude, track_image, dispose_type, crt_time"
                            f" FROM bvr_t_risk WHERE org_code = {_ph()}", (org,))
                for r in cur.fetchall():
                    d = dict(r)
                    by_id[str(d["id"])] = d
                src_kind = RISK_POINT_SRC
            finally:
                conn.close()
        rows = [(tenant_code, rid, d["risk_type"], d["children_risk_type"], d["risk_level"],
                 d["road_name"], d["stake"], d["longitude"], d["latitude"], d["track_image"],
                 d["dispose_type"], d["crt_time"], src_kind, batch)
                for rid, d in by_id.items()]
        out["risk_point"] = _upsert_many(
            "patrol_risk_point",
            ["tenant_code", "risk_id", "risk_type", "children_risk_type", "risk_level",
             "road_name", "stake", "longitude", "latitude", "image_url",
             "dispose_type", "risk_time", "src", "sync_batch_no"],
            rows, ["tenant_code", "risk_id"], touch_upd_time=True)
        out["risk_point_src"] = src_kind
    except Exception as e:
        out["errors"].append(f"risk_point: {type(e).__name__}: {e}")

    if not bvr.enabled():
        out["errors"].append("未配置 BVR_DB_URL，跳过 BVR 三张表同步")
        out["cost_ms"] = int((time.time() - t0) * 1000)
        return out

    # 2) 坑槽日报（源表可能同路段同日多条 → 按 (路段,日期) 汇总）
    try:
        agg: dict = {}
        for r in bvr.query("""select road_name, track_time, pothole_count, pothole_area,
                                     repaired_count, repaired_area
                              from public.bvr_t_risk_pothole_daily where org_code = %s""",
                           (org,), limit=5000):
            k = (r["road_name"], str(r["track_time"]))
            a = agg.setdefault(k, [0, 0.0, 0, 0.0])
            a[0] += int(r["pothole_count"] or 0)
            a[1] += float(r["pothole_area"] or 0)
            a[2] += int(r["repaired_count"] or 0)
            a[3] += float(r["repaired_area"] or 0)
        rows = [(tenant_code, k[0], k[1], v[0], round(v[1], 4), v[2], round(v[3], 4), batch)
                for k, v in agg.items()]
        out["pothole_daily"] = _upsert_many(
            "patrol_pothole_daily",
            ["tenant_code", "road_name", "track_time", "pothole_count", "pothole_area",
             "repaired_count", "repaired_area", "sync_batch_no"],
            rows, ["tenant_code", "road_name", "track_time"])
    except Exception as e:
        out["errors"].append(f"pothole_daily: {type(e).__name__}: {e}")

    # 3) 风险日统计（源表按 类型×日期×城市 多条 → 汇总 risk_num）
    try:
        agg: dict = {}
        for r in bvr.query("""select risk_type, risk_date, coalesce(city_code,'') as city_code,
                                     risk_num
                              from public.bvr_t_risk_class_count where org_code = %s""",
                           (org,), limit=200000):
            k = (str(r["risk_type"]), str(r["risk_date"]), r["city_code"])
            agg[k] = agg.get(k, 0) + int(r["risk_num"] or 0)
        rows = [(tenant_code, k[0], k[1], k[2], v, batch) for k, v in agg.items()]
        out["risk_daily"] = _upsert_many(
            "patrol_risk_daily",
            ["tenant_code", "risk_type", "risk_date", "city_code", "risk_num", "sync_batch_no"],
            rows, ["tenant_code", "risk_type", "risk_date", "city_code"])
    except Exception as e:
        out["errors"].append(f"risk_daily: {type(e).__name__}: {e}")

    # 4) 巡查任务（按 task_id 去重）
    try:
        by_id = {}
        for r in bvr.query("""select id, day, check_car_id, check_base_type
                              from public.bvr_t_check_task where org_code = %s""",
                           (org,), limit=200000):
            by_id[str(r["id"])] = (tenant_code, str(r["id"]), str(r["day"]), r["check_car_id"],
                                   r["check_base_type"], batch)
        rows = list(by_id.values())
        out["check_task"] = _upsert_many(
            "patrol_check_task",
            ["tenant_code", "task_id", "day", "car_id", "base_type", "sync_batch_no"],
            rows, ["tenant_code", "task_id"])
    except Exception as e:
        out["errors"].append(f"check_task: {type(e).__name__}: {e}")

    out["cost_ms"] = int((time.time() - t0) * 1000)
    return out


def purge_tenant(tenant_code: str) -> dict:
    """清空某租户的巡查数据（用于重灌/回滚；不影响其他租户）"""
    conn = db.get_conn()
    out = {}
    try:
        cur = db.dict_cursor(conn)
        for t in ("patrol_risk_point", "patrol_pothole_daily", "patrol_risk_daily", "patrol_check_task"):
            cur.execute(f"DELETE FROM {t} WHERE tenant_code = {_ph()}", (tenant_code,))
            out[t] = cur.rowcount
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return {"tenant_code": tenant_code, **out}


def _upsert_many(table: str, cols: list, rows: list, keys: list, touch_upd_time: bool = False) -> int:
    """批量 upsert（PG 用 execute_values，SQLite 用 executemany），冲突则更新非键列"""
    if not rows:
        return 0
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sets = ", ".join((f"{c} = EXCLUDED.{c}" if db.is_pg() else f"{c} = excluded.{c}")
                         for c in cols if c not in keys)
        if touch_upd_time:
            sets += ", upd_time = now()" if db.is_pg() else ", upd_time = datetime('now','localtime')"
        if db.is_pg():
            from psycopg2.extras import execute_values
            tmpl = "(" + ", ".join(["%s"] * len(cols)) + ")"
            sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES %s"
                   f" ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {sets}")
            execute_values(cur, sql, rows, template=tmpl, page_size=1000)
        else:
            ph = ", ".join(["?"] * len(cols))
            sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({ph})"
                   f" ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {sets}")
            cur.executemany(sql, rows)
            conn.commit()
        return len(rows)
    finally:
        conn.close()


def _one(cur):
    r = cur.fetchone()
    return dict(r) if r else {}


def rollback_batch(batch_no: str) -> dict:
    """按批次回滚（仅删本模块写入的行）"""
    conn = db.get_conn()
    out = {}
    try:
        cur = db.dict_cursor(conn)
        ph = _ph()
        for t in ("patrol_risk_point", "patrol_pothole_daily", "patrol_risk_daily", "patrol_check_task"):
            cur.execute(f"DELETE FROM {t} WHERE sync_batch_no = {ph}", (batch_no,))
            out[t] = cur.rowcount
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return {"batch_no": batch_no, **out}


# ---------------- 查询 ----------------

def list_type_map(tenant_code: str | None = None, only_confirmed: bool = False) -> list[dict]:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = "SELECT * FROM bvr_risk_type_map"
        if only_confirmed:
            sql += " WHERE confirmed_by IS NOT NULL"
        sql += " ORDER BY confidence DESC, risk_type"
        cur.execute(sql)
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_dict(dict_type: str) -> list[dict]:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT code, name, sort_order FROM bvr_dict WHERE dict_type = {_ph()}"
                    " ORDER BY sort_order", (dict_type,))
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def overview(tenant_code: str) -> dict:
    """看板概览（按租户隔离）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        ph = _ph()

        def q(sql, args=()):
            cur.execute(sql, args)
            return [dict(r) for r in cur.fetchall()]

        total = q(f"SELECT count(*) AS n FROM patrol_risk_point WHERE tenant_code = {ph}", (tenant_code,))[0]["n"]
        by_level = q(f"""SELECT risk_level AS k, count(*) AS n FROM patrol_risk_point
                         WHERE tenant_code = {ph} GROUP BY 1 ORDER BY 1""", (tenant_code,))
        by_road = q(f"""SELECT road_name AS k, count(*) AS n FROM patrol_risk_point
                        WHERE tenant_code = {ph} GROUP BY 1 ORDER BY 2 DESC LIMIT 10""", (tenant_code,))
        by_type = q(f"""SELECT p.risk_type AS k, coalesce(m.risk_type_name,'未映射') AS name,
                               count(*) AS n
                        FROM patrol_risk_point p
                        LEFT JOIN bvr_risk_type_map m ON m.risk_type = p.risk_type
                        WHERE p.tenant_code = {ph} GROUP BY 1,2 ORDER BY 3 DESC""", (tenant_code,))
        pothole = q(f"""SELECT coalesce(sum(pothole_count),0) AS cnt,
                               coalesce(sum(pothole_area),0) AS area,
                               coalesce(sum(repaired_area),0) AS repaired
                        FROM patrol_pothole_daily WHERE tenant_code = {ph}""", (tenant_code,))[0]
        tasks = q(f"SELECT count(*) AS n FROM patrol_check_task WHERE tenant_code = {ph}", (tenant_code,))[0]["n"]
        rng = q(f"""SELECT min(risk_time) AS t0, max(risk_time) AS t1 FROM patrol_risk_point
                    WHERE tenant_code = {ph}""", (tenant_code,))[0]
        by_dispose = q(f"""SELECT coalesce(dispose_type,'未标注') AS k, count(*) AS n
                           FROM patrol_risk_point WHERE tenant_code = {ph} GROUP BY 1 ORDER BY 2 DESC""",
                       (tenant_code,))
        pending_area = float(pothole["area"] or 0) - float(pothole["repaired"] or 0)
        return {
            "tenant_code": tenant_code,
            "risk_total": int(total),
            "by_level": by_level, "by_road": by_road, "by_type": by_type, "by_dispose": by_dispose,
            "pothole": {"count": int(pothole["cnt"] or 0),
                        "area": round(float(pothole["area"] or 0), 2),
                        "repaired_area": round(float(pothole["repaired"] or 0), 2),
                        "pending_area": round(pending_area, 2)},
            "check_task": int(tasks),
            "time_range": {"from": str(rng["t0"]) if rng.get("t0") else "", "to": str(rng["t1"]) if rng.get("t1") else ""},
        }
    finally:
        conn.close()


def risk_points(tenant_code: str, road: str = "", level: int | None = None, risk_type: str = "",
                dispose: str = "", keyword: str = "", limit: int = 200, offset: int = 0) -> dict:
    """明细（地图与列表共用；强隔离：必须 tenant_code）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        ph = _ph()
        where = [f"p.tenant_code = {ph}"]
        args: list = [tenant_code]
        if road:
            where.append(f"p.road_name = {ph}")
            args.append(road)
        if level:
            where.append(f"p.risk_level = {ph}")
            args.append(int(level))
        if risk_type:
            where.append(f"p.risk_type = {ph}")
            args.append(risk_type)
        if dispose:
            where.append(f"coalesce(p.dispose_type,'') = {ph}")
            args.append(dispose)
        if keyword:
            where.append(f"(p.road_name LIKE {ph} OR p.stake LIKE {ph})")
            args.extend([f"%{keyword}%", f"%{keyword}%"])
        w = " AND ".join(where)
        cur.execute(f"SELECT count(*) AS n FROM patrol_risk_point p WHERE {w}", tuple(args))
        total = int(_one(cur)["n"])
        cur.execute(f"""SELECT p.risk_id, p.risk_type, coalesce(m.risk_type_name,'未映射') AS type_name,
                               p.risk_level, p.road_name, p.stake, p.longitude, p.latitude,
                               p.image_url, p.dispose_type, coalesce(d.name,'未标注') AS dispose_name,
                               p.risk_time
                        FROM patrol_risk_point p
                        LEFT JOIN bvr_risk_type_map m ON m.risk_type = p.risk_type
                        LEFT JOIN bvr_dict d ON d.dict_type = 'dispose_type' AND d.code = p.dispose_type
                        WHERE {w} ORDER BY p.risk_time DESC NULLS LAST, p.risk_id
                        LIMIT {int(limit)} OFFSET {int(offset)}""", tuple(args))
        return {"total": total, "points": [dict(r) for r in cur.fetchall()]}
    finally:
        conn.close()


def daily_trend(tenant_code: str, days: int = 60) -> list[dict]:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"""SELECT risk_date, sum(risk_num) AS n FROM patrol_risk_daily
                        WHERE tenant_code = {_ph()} GROUP BY 1 ORDER BY 1 DESC LIMIT {int(days)}""",
                    (tenant_code,))
        rows = [dict(r) for r in cur.fetchall()]
        return list(reversed(rows))
    finally:
        conn.close()


def tasks(tenant_code: str, limit: int = 200) -> list[dict]:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"""SELECT task_id, day, car_id, base_type FROM patrol_check_task
                        WHERE tenant_code = {_ph()} ORDER BY day DESC LIMIT {int(limit)}""", (tenant_code,))
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def pothole_daily(tenant_code: str) -> list[dict]:
    """坑槽日报（含待修面积与按公共/租户单价估算的金额，用于造价表）"""
    from app.services import price_store
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"""SELECT road_name, track_time, pothole_count, pothole_area,
                               repaired_count, repaired_area
                        FROM patrol_pothole_daily WHERE tenant_code = {_ph()}
                        ORDER BY road_name, track_time""", (tenant_code,))
        raw = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    agg: dict = {}
    for r in raw:
        k = r["road_name"]
        a = agg.setdefault(k, {"road_name": k, "days": 0, "count": 0, "area": 0.0,
                               "repaired_count": 0, "repaired_area": 0.0})
        a["days"] += 1
        a["count"] += int(r["pothole_count"] or 0)
        a["area"] += float(r["pothole_area"] or 0)
        a["repaired_count"] += int(r["repaired_count"] or 0)
        a["repaired_area"] += float(r["repaired_area"] or 0)
    out = []
    for a in agg.values():
        a["area"] = round(a["area"], 2)
        a["repaired_area"] = round(a["repaired_area"], 2)
        a["pending_area"] = round(a["area"] - a["repaired_area"], 2)
        # 金额：用 hneg 清单价（无则公共价），按 B202-3-1 单层规则取价
        r = price_store.estimate("沥青路面坑槽，面积约1平方米，费用？", tenant_code=tenant_code)
        unit = float(r.get("unit_price") or 0)
        a["unit_price"] = unit
        a["unit"] = r.get("unit") or ""
        a["amount"] = round(a["pending_area"] * unit, 2) if unit else None
        a["price_source"] = r.get("source", "")
        out.append(a)
    out.sort(key=lambda x: x["pending_area"], reverse=True)
    return out


def log_advice(tenant_code: str, risk_id: str, query_text: str, result: dict,
               disease_code: str = "", disease_name: str = "", road_name: str = "",
               qty=None, unit: str = "") -> str:
    """问诊留痕（为效果闭环铺路）"""
    import uuid
    aid = uuid.uuid4().hex[:12]
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        ph = _ph()
        cur.execute(
            f"INSERT INTO patrol_advice_log (advice_id, tenant_code, risk_id, road_name,"
            f" disease_code, disease_name, qty, unit, amount_text, price_source, level, provider,"
            f" query_text, answer) VALUES ({', '.join([ph] * 14)})",
            (aid, tenant_code, str(risk_id), road_name, disease_code, disease_name,
             qty, unit, result.get("price_amount", ""), result.get("price_source", ""),
             result.get("level", ""), result.get("provider", ""), query_text,
             (result.get("answer") or "")[:2000]))
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return aid
