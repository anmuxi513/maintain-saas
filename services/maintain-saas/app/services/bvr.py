# -*- coding: utf-8 -*-
"""外部 BVR 业务库（巡查系统 PostgreSQL）只读接入。

设计约束：
- **只读**：连接串来自环境变量 `BVR_DB_URL`，会话强制 `readonly=True`，且只放行 SELECT/WITH 语句；
- **可缺省**：未配置 `BVR_DB_URL` 时全部功能自动降级为"未接入"，不影响主流程；
- 凭据不落盘：不写入任何配置文件，只从环境变量读取。

环境变量：BVR_DB_URL=postgresql://user:pwd@host:5432/bvr
"""
import re
import time

from app import config

_ALLOWED = re.compile(r"^\s*(select|with)\b", re.IGNORECASE)
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy)\b",
                        re.IGNORECASE)


def enabled() -> bool:
    return bool(getattr(config, "BVR_DB_URL", ""))


def get_conn():
    """只读连接（调用方负责 close）。未配置时抛 RuntimeError。"""
    if not enabled():
        raise RuntimeError("未配置 BVR_DB_URL（外部 BVR 库未接入）")
    import psycopg2
    conn = psycopg2.connect(config.BVR_DB_URL, connect_timeout=int(
        getattr(config, "BVR_CONNECT_TIMEOUT", 10)))
    conn.set_session(readonly=True, autocommit=True)   # 强制只读，双保险
    return conn


def query(sql: str, params: tuple | None = None, limit: int = 200) -> list[dict]:
    """执行只读查询：仅允许 SELECT/WITH，禁止任何写操作关键字。
    limit 为返回上限（默认 200，交互查询用；批量同步可显式传大值，上限 200000）。"""
    if not _ALLOWED.match(sql or ""):
        raise ValueError("只允许 SELECT/WITH 查询")
    if _FORBIDDEN.search(sql or ""):
        raise ValueError("查询中包含写操作关键字，已拒绝")
    conn = get_conn()
    try:
        import psycopg2.extras
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(sql, params or ())
        rows = cur.fetchall()
        return [dict(r) for r in rows[:max(1, min(limit, 200000))]]
    finally:
        conn.close()


def ping() -> dict:
    """连通性自检：版本 / 库 / 用户 / 只读会话 / 表数 / 延迟"""
    if not enabled():
        return {"connected": False, "reason": "未配置 BVR_DB_URL"}
    t0 = time.time()
    try:
        conn = get_conn()
        try:
            import psycopg2.extras
            cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute("select version() as v, current_database() as db, current_user as usr,"
                        " current_setting('transaction_read_only') as ro")
            info = dict(cur.fetchone())
            cur.execute("""select count(*) as total,
                                  count(*) filter (where n_live_tup > 0) as with_data
                           from pg_stat_user_tables""")
            tab = dict(cur.fetchone())
            cur.execute("select count(*) as c from information_schema.columns"
                        " where table_schema not in ('pg_catalog','information_schema')")
            cols = dict(cur.fetchone())
        finally:
            conn.close()
        return {
            "connected": True,
            "server": info["v"].split(" ")[0] + " " + info["v"].split(" ")[1],
            "database": info["db"], "user": info["usr"],
            "readonly_session": info["ro"] == "on",
            "tables": int(tab["total"]), "tables_with_data": int(tab["with_data"]),
            "columns": int(cols["c"]),
            "latency_ms": round((time.time() - t0) * 1000, 1),
        }
    except Exception as e:
        return {"connected": False, "reason": f"{type(e).__name__}: {e}",
                "latency_ms": round((time.time() - t0) * 1000, 1)}


def tables(limit: int = 100, only_with_data: bool = True) -> list[dict]:
    """库内表清单（含行数估算），便于对接时选表"""
    sql = """select schemaname as schema, relname as table, n_live_tup as rows_estimate
             from pg_stat_user_tables"""
    if only_with_data:
        sql += " where n_live_tup > 0"
    sql += " order by n_live_tup desc, relname limit %s"
    return query(sql, (limit,), limit=limit)
