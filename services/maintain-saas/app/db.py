# -*- coding: utf-8 -*-
"""元数据层：SQLite（开发）/ PostgreSQL（生产）双后端
按 DB_URL 前缀自动选择：
  - sqlite:///path        → SQLite（开发默认）
  - postgresql://user:pwd@host:port/db  → PostgreSQL（生产）
"""
import os
from pathlib import Path

from app import config

_DB_URL = config.DB_URL
_IS_PG = _DB_URL.startswith("postgresql://") or _DB_URL.startswith("postgres://")

if _IS_PG:
    try:
        import psycopg2
        import psycopg2.extras
    except ImportError:
        raise RuntimeError(
            "PostgreSQL 模式需要安装 psycopg2-binary：pip install psycopg2-binary"
        )


# ---------- 连接 ----------

def get_conn():
    if _IS_PG:
        conn = psycopg2.connect(_DB_URL.replace("postgres://", "postgresql://"))
        conn.autocommit = True
        return conn
    _db = Path(_DB_URL.replace("sqlite:///", ""))
    _db.parent.mkdir(parents=True, exist_ok=True)
    conn = __import__("sqlite3").connect(str(_db))
    conn.row_factory = __import__("sqlite3").Row
    return conn


def _rows_to_dicts(rows):
    return [dict(r) for r in rows]


def _cur(conn):
    """PostgreSQL 游标：返回 dict 行（RealDictCursor），保持与 sqlite3.Row 行为一致"""
    return conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)


def is_pg() -> bool:
    """当前是否 PostgreSQL 后端（供其它数据层模块判断占位符/语法）"""
    return _IS_PG


def dict_cursor(conn):
    """统一游标：PG 返回 dict 行；SQLite 直接用 Row 游标"""
    return _cur(conn) if _IS_PG else conn.cursor()


# ---------- 建表 ----------

def init_db():
    conn = get_conn()
    try:
        if _IS_PG:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tenants (
                    id BIGSERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    code TEXT UNIQUE NOT NULL,
                    collection TEXT UNIQUE NOT NULL,
                    status INTEGER DEFAULT 1,
                    created_at TIMESTAMPTZ DEFAULT now()
                )
            """)
        else:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tenants (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    code TEXT UNIQUE NOT NULL,
                    collection TEXT UNIQUE NOT NULL,
                    status INTEGER DEFAULT 1,
                    created_at TEXT DEFAULT (datetime('now', 'localtime'))
                )
            """)
        _init_price_tables(conn)
    finally:
        conn.close()


def _init_price_tables(conn):
    """细目清单表（公共清单 + 各租户清单）：头表 price_lists / 行表 price_items
    - price_lists.tenant_code：租户 code；公共清单固定为 '__public__'（避免 NULL 唯一约束歧义）
    - price_items：一行 = 一个细目（含层级父级 parent_no），(list_id, item_no) 唯一，支持幂等导入
    """
    if _IS_PG:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS price_lists (
                id BIGSERIAL PRIMARY KEY,
                tenant_code TEXT UNIQUE NOT NULL,
                tenant_id BIGINT,
                name TEXT NOT NULL,
                source_file TEXT DEFAULT '',
                version TEXT DEFAULT 'v1',
                is_public INTEGER DEFAULT 0,
                status INTEGER DEFAULT 1,
                created_at TIMESTAMPTZ DEFAULT now(),
                updated_at TIMESTAMPTZ DEFAULT now()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS price_items (
                id BIGSERIAL PRIMARY KEY,
                list_id BIGINT NOT NULL REFERENCES price_lists(id) ON DELETE CASCADE,
                item_no TEXT NOT NULL,
                item_name TEXT NOT NULL,
                unit TEXT DEFAULT '',
                unit_std TEXT DEFAULT '',
                price NUMERIC(12,2),
                chapter_no TEXT DEFAULT '',
                chapter_name TEXT DEFAULT '',
                chapter_code TEXT DEFAULT '',
                parent_no TEXT DEFAULT '',
                sort_order INTEGER DEFAULT 0,
                status INTEGER DEFAULT 1,
                created_at TIMESTAMPTZ DEFAULT now(),
                updated_at TIMESTAMPTZ DEFAULT now(),
                UNIQUE (list_id, item_no)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS ix_price_items_list ON price_items (list_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS ix_price_items_name ON price_items (item_name)")
        return
    # SQLite
    conn.execute("""
        CREATE TABLE IF NOT EXISTS price_lists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_code TEXT UNIQUE NOT NULL,
            tenant_id INTEGER,
            name TEXT NOT NULL,
            source_file TEXT DEFAULT '',
            version TEXT DEFAULT 'v1',
            is_public INTEGER DEFAULT 0,
            status INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now', 'localtime')),
            updated_at TEXT DEFAULT (datetime('now', 'localtime'))
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS price_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            list_id INTEGER NOT NULL,
            item_no TEXT NOT NULL,
            item_name TEXT NOT NULL,
            unit TEXT DEFAULT '',
            unit_std TEXT DEFAULT '',
            price REAL,
            chapter_no TEXT DEFAULT '',
            chapter_name TEXT DEFAULT '',
            chapter_code TEXT DEFAULT '',
            parent_no TEXT DEFAULT '',
            sort_order INTEGER DEFAULT 0,
            status INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now', 'localtime')),
            updated_at TEXT DEFAULT (datetime('now', 'localtime')),
            UNIQUE (list_id, item_no)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS ix_price_items_list ON price_items (list_id)")
    conn.commit()


# ---------- 操作 ----------

def create_tenant(name: str, code: str) -> dict:
    conn = get_conn()
    try:
        if _IS_PG:
            cur = _cur(conn)
            cur.execute(
                "INSERT INTO tenants (name, code, collection) VALUES (%s, %s, %s) RETURNING id, name, code, collection, status, created_at",
                (name, code, f"collection_tenant_{code}"),
            )
            row = cur.fetchone()
            return dict(row)
        cur = conn.execute(
            "INSERT INTO tenants (name, code, collection) VALUES (?, ?, ?)",
            (name, code, f"collection_tenant_{code}"),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM tenants WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)
    except Exception as e:
        # 唯一约束冲突统一转 ValueError
        if _IS_PG and "duplicate key" in str(e).lower():
            raise ValueError(f"租户编码已存在: {e}")
        if not _IS_PG and isinstance(e, __import__("sqlite3").IntegrityError):
            raise ValueError(f"租户编码已存在: {e}")
        raise
    finally:
        conn.close()


def list_tenants() -> list[dict]:
    conn = get_conn()
    try:
        if _IS_PG:
            cur = _cur(conn)
            cur.execute("SELECT id, name, code, collection, status, created_at FROM tenants ORDER BY id")
            return _rows_to_dicts(cur.fetchall())
        rows = conn.execute("SELECT * FROM tenants ORDER BY id").fetchall()
        return _rows_to_dicts(rows)
    finally:
        conn.close()


def get_tenant(tenant_id: int | str) -> dict | None:
    """按租户查询：优先 code（业务稳定标识），无匹配再按 id（数字）兜底。
    说明：演示租户 code 为纯数字（'1'/'2'），若直接按 isdigit 判断会误走 id 查询
    （PG 迁移后 id 重排导致错位），故先试 code。
    """
    conn = get_conn()
    try:
        key = str(tenant_id)
        if _IS_PG:
            # 先按 code 精确匹配（含纯数字 code）
            cur = _cur(conn)
            cur.execute("SELECT id, name, code, collection, status, created_at FROM tenants WHERE code = %s", (key,))
            row = cur.fetchone()
            if row:
                return dict(row)
            # code 未命中且是数字 → 按 id 兜底
            if key.isdigit():
                cur = _cur(conn)
                cur.execute("SELECT id, name, code, collection, status, created_at FROM tenants WHERE id = %s", (int(key),))
                row = cur.fetchone()
                return dict(row) if row else None
            return None
        # SQLite 同逻辑：先 code 后 id
        row = conn.execute("SELECT * FROM tenants WHERE code = ?", (key,)).fetchone()
        if row:
            return dict(row)
        if key.isdigit():
            row = conn.execute("SELECT * FROM tenants WHERE id = ?", (int(key),)).fetchone()
            return dict(row) if row else None
        return None
    finally:
        conn.close()


def update_tenant(tenant_id: int, name: str) -> dict | None:
    """按 id 更新租户名称（保留 code/collection 不变）"""
    conn = get_conn()
    try:
        if _IS_PG:
            cur = _cur(conn)
            cur.execute(
                "UPDATE tenants SET name = %s WHERE id = %s RETURNING id, name, code, collection, status, created_at",
                (name, int(tenant_id)),
            )
            row = cur.fetchone()
            conn.commit()
            return dict(row) if row else None
        conn.execute("UPDATE tenants SET name = ? WHERE id = ?", (name, int(tenant_id)))
        conn.commit()
        row = conn.execute("SELECT * FROM tenants WHERE id = ?", (int(tenant_id),)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def delete_tenant(tenant_id: int) -> dict | None:
    """按 id 删除租户（返回被删租户信息，调用方负责清理其向量集合）"""
    conn = get_conn()
    try:
        if _IS_PG:
            cur = _cur(conn)
            cur.execute("DELETE FROM tenants WHERE id = %s RETURNING id, name, code, collection", (int(tenant_id),))
            row = cur.fetchone()
            conn.commit()
            return dict(row) if row else None
        row = conn.execute("SELECT * FROM tenants WHERE id = ?", (int(tenant_id),)).fetchone()
        if not row:
            return None
        conn.execute("DELETE FROM tenants WHERE id = ?", (int(tenant_id),))
        conn.commit()
        return dict(row)
    finally:
        conn.close()
