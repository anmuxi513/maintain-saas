# -*- coding: utf-8 -*-
"""细目清单 → 外部 BVR 库（bvr_ai schema）同步。

安全边界（重要）：
- **只写 `bvr_ai` schema**：所有 DML/DDL 语句都会经过 `_assert_scope()` 校验，
  凡出现非 `bvr_ai.` 前缀的写目标立即抛错，绝不触碰对方 478 张业务表；
- 读我方数据走现有 `app.db`（DB_URL）；写外部库走 `BVR_WRITE_DB_URL`（未配置则回退 BVR_DB_URL）；
- 不做物理删除：来源库已删除的行，在对方库置 `delete_flag=1`（可审计、可按批次回滚）；
- 每次同步写一条 `bvr_ai.bvr_t_price_sync_log`，支持按 `sync_batch_no` 整批回滚。

命名对齐对方规范：bvr_t_ 前缀 / crt_time / upd_time / crt_user / upd_user / delete_flag / org_code。
"""
import re
import time
from pathlib import Path

from app import config

CRT_USER = "ai_maintain_sync"
SCHEMA = "bvr_ai"

_WRITE_TARGET = re.compile(
    r"\b(?:insert\s+into|update|delete\s+from"
    r"|create\s+(?:table|index|schema|view)\s+(?:if\s+not\s+exists\s+)?"
    r"|drop\s+(?:table|index|schema|view)\s+(?:if\s+exists\s+)?"
    r"|alter\s+table\s+|truncate\s+"
    r"|comment\s+on\s+(?:table|column|schema)\s+)"
    r"([a-zA-Z_][\w.]*)",
    re.IGNORECASE,
)


def _dsn() -> str:
    return getattr(config, "BVR_WRITE_DB_URL", "") or getattr(config, "BVR_DB_URL", "")


def enabled() -> bool:
    return bool(_dsn())


def get_write_conn():
    """外部库写连接（事务模式，调用方 commit/rollback）"""
    if not enabled():
        raise RuntimeError("未配置 BVR_WRITE_DB_URL / BVR_DB_URL（外部 BVR 库未接入）")
    import psycopg2
    conn = psycopg2.connect(_dsn(), connect_timeout=int(getattr(config, "BVR_CONNECT_TIMEOUT", 10)))
    conn.autocommit = False
    return conn


def _assert_scope(sql: str):
    """写语句目标必须是 bvr_ai.*（或 schema 自身 bvr_ai）。
    CREATE INDEX 的目标取 `ON <表>`，因为索引名本身不带 schema 前缀。"""
    low = sql.lstrip().lower()
    if low.startswith("create index") or low.startswith("create unique index"):
        m = re.search(r"\bon\s+([a-zA-Z_][\w.]*)", sql, re.IGNORECASE)
        targets = [m.group(1)] if m else []
    else:
        targets = [m.group(1) for m in _WRITE_TARGET.finditer(sql)]
    for target in targets:
        t = target.lower()
        if t == SCHEMA or t.startswith(SCHEMA + "."):
            continue
        raise PermissionError(f"拒绝执行：写目标不在 {SCHEMA} schema 内 → {target}")


def init_schema(sql_path: str | None = None) -> dict:
    """幂等建结构（schema + 3 张表 + 索引），执行 deploy/bvr/001_init_price_schema.sql"""
    path = Path(sql_path) if sql_path else Path(getattr(
        config, "BVR_INIT_SQL", config.BASE_DIR.parent.parent / "deploy" / "bvr" / "001_init_price_schema.sql"))
    if not path.exists():
        raise FileNotFoundError(f"初始化 SQL 不存在: {path}")
    raw = path.read_text(encoding="utf-8")
    # 去掉行注释后按分号切分（文件中无函数体/$$ 块）
    body = "\n".join(ln for ln in raw.splitlines() if not ln.strip().startswith("--"))
    stmts = [s.strip() for s in body.split(";") if s.strip()]
    conn = get_write_conn()
    done = 0
    try:
        cur = conn.cursor()
        for sql in stmts:
            _assert_scope(sql)
            cur.execute(sql)
            done += 1
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"sql_file": str(path), "statements": done}


# ---------------- 同步 ----------------

def _source_data(list_ids: list | None = None, all_lists: list | None = None):
    """读我方（DB_URL 指向的库）清单与细目。
    返回 (选中清单行, 选中清单的细目行, 来源库全部清单 id 集合)。
    注意：清单级"是否已删除"以**全部清单**判断，避免部分同步误停用范围外清单。"""
    from app.services import price_store
    if all_lists is None:
        all_lists = price_store.list_lists()
    keep = {int(i) for i in list_ids} if list_ids else None
    selected = [l for l in all_lists if keep is None or int(l["id"]) in keep]
    list_rows, item_rows = [], []
    for l in selected:
        cnt = price_store._count_all(price_store._item_rows(int(l["id"])))
        list_rows.append({
            "id": int(l["id"]), "tenant_code": l["tenant_code"],
            "org_code": "public" if int(l["is_public"] or 0) == 1 else l["tenant_code"],
            "list_name": l["name"], "is_public": int(l["is_public"] or 0),
            "source_file": l.get("source_file") or "", "version": l.get("version") or "v1",
            "item_count": cnt["total"], "priced_count": cnt["priced"],
        })
        for it in price_store._item_rows(int(l["id"])):
            item_rows.append({
                "id": int(it["id"]), "list_id": int(l["id"]),
                "tenant_code": l["tenant_code"],
                "org_code": "public" if int(l["is_public"] or 0) == 1 else l["tenant_code"],
                "item_no": it["item_no"], "item_name": it["item_name"],
                "unit": it.get("unit") or "", "unit_std": it.get("unit_std") or "",
                "price": (float(it["price"]) if it.get("price") is not None else None),
                "chapter_no": it.get("chapter_no") or "", "chapter_name": it.get("chapter_name") or "",
                "chapter_code": it.get("chapter_code") or "", "parent_no": it.get("parent_no") or "",
                "sort_order": int(it.get("sort_order") or 0),
            })
    return list_rows, item_rows, {int(l["id"]) for l in all_lists}


def sync(list_ids: list | None = None, source_label: str = "maintain-saas",
         batch_no: str | None = None) -> dict:
    """全量同步（幂等）：来源库现状 → bvr_ai；来源库已不存在的行在对方库置 delete_flag=1"""
    from psycopg2.extras import execute_values

    batch = batch_no or time.strftime("%Y%m%d%H%M%S")
    t0 = time.time()
    list_rows, item_rows, all_source_ids = _source_data(list_ids)
    if list_rows:
        pass
    else:
        return {"batch_no": batch, "list_count": 0, "item_count": 0, "soft_deleted": 0,
                "status": "success", "message": "来源库没有清单数据"}
    partial = bool(list_ids) and len({r["id"] for r in list_rows}) < len(all_source_ids)

    conn = get_write_conn()
    deleted = 0
    try:
        cur = conn.cursor()
        # 1) 清单头 upsert
        sql_list = f"""
            INSERT INTO {SCHEMA}.bvr_t_price_list
                (id, tenant_code, org_code, list_name, is_public, source_file, version,
                 item_count, priced_count, sync_batch_no, crt_user, upd_user, delete_flag)
            VALUES %s
            ON CONFLICT (id) DO UPDATE SET
                tenant_code = EXCLUDED.tenant_code, org_code = EXCLUDED.org_code,
                list_name = EXCLUDED.list_name, is_public = EXCLUDED.is_public,
                source_file = EXCLUDED.source_file, version = EXCLUDED.version,
                item_count = EXCLUDED.item_count, priced_count = EXCLUDED.priced_count,
                sync_batch_no = EXCLUDED.sync_batch_no, upd_time = now(),
                upd_user = EXCLUDED.upd_user, delete_flag = 0
        """
        _assert_scope(sql_list)
        execute_values(cur, sql_list, [
            (r["id"], r["tenant_code"], r["org_code"], r["list_name"], r["is_public"],
             r["source_file"], r["version"], r["item_count"], r["priced_count"], batch,
             CRT_USER, CRT_USER, 0) for r in list_rows])

        # 2) 细目行 upsert
        #    ★幂等键用 (list_id, item_no) 而不是 id：不同环境（dev / 本机生产 / 客户服务器）的
        #      price_items.id 并不一致，按 id 判冲突会撞 bvr_t_price_item_uk_list_no 唯一键
        #      （2026-09-17 在客户服务器实测踩过：镜像里残留 id 1184~1477，而本环境来源 id 为 1~294）。
        sql_item = f"""
            INSERT INTO {SCHEMA}.bvr_t_price_item
                (id, list_id, tenant_code, org_code, item_no, item_name, unit, unit_std, price,
                 chapter_no, chapter_name, chapter_code, parent_no, sort_order,
                 sync_batch_no, crt_user, upd_user, delete_flag)
            VALUES %s
            ON CONFLICT (list_id, item_no) DO UPDATE SET
                tenant_code = EXCLUDED.tenant_code,
                org_code = EXCLUDED.org_code,
                item_name = EXCLUDED.item_name, unit = EXCLUDED.unit, unit_std = EXCLUDED.unit_std,
                price = EXCLUDED.price, chapter_no = EXCLUDED.chapter_no,
                chapter_name = EXCLUDED.chapter_name, chapter_code = EXCLUDED.chapter_code,
                parent_no = EXCLUDED.parent_no, sort_order = EXCLUDED.sort_order,
                sync_batch_no = EXCLUDED.sync_batch_no, upd_time = now(),
                upd_user = EXCLUDED.upd_user, delete_flag = 0
        """
        _assert_scope(sql_item)
        execute_values(cur, sql_item, [
            (r["id"], r["list_id"], r["tenant_code"], r["org_code"], r["item_no"], r["item_name"],
             r["unit"], r["unit_std"], r["price"], r["chapter_no"], r["chapter_name"],
             r["chapter_code"], r["parent_no"], r["sort_order"], batch, CRT_USER, CRT_USER, 0)
            for r in item_rows], page_size=500)

        # 3) 软删：来源库已不存在的行（对方库保留痕迹，不做物理删除）
        #    - 细目：只对本次同步的清单做核对（部分同步不会影响范围外清单的行）
        #    - 清单：以"来源库全部清单 id"判断（部分同步不会误停用范围外清单）
        for lr in list_rows:
            ids = [r["id"] for r in item_rows if r["list_id"] == lr["id"]]
            cur.execute(
                f"UPDATE {SCHEMA}.bvr_t_price_item SET delete_flag = 1, upd_time = now(),"
                f" upd_user = %s WHERE list_id = %s AND delete_flag = 0 AND NOT (id = ANY(%s))",
                (CRT_USER, lr["id"], ids))
            deleted += cur.rowcount
        cur.execute(
            f"UPDATE {SCHEMA}.bvr_t_price_list SET delete_flag = 1, upd_time = now(),"
            f" upd_user = %s WHERE delete_flag = 0 AND NOT (id = ANY(%s))",
            (CRT_USER, sorted(all_source_ids)))
        deleted += cur.rowcount

        # 4) 日志
        cost = int((time.time() - t0) * 1000)
        cur.execute(
            f"INSERT INTO {SCHEMA}.bvr_t_price_sync_log"
            f" (sync_batch_no, direction, source_db, list_count, item_count, soft_deleted,"
            f"  status, message, cost_ms, crt_user) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (batch, "push", source_label, len(list_rows), len(item_rows), deleted,
             "success", ("部分同步 list_ids=%s" % ",".join(str(i) for i in list_ids)) if partial
             else "全量同步完成", cost, CRT_USER))
        conn.commit()
    except Exception as e:
        conn.rollback()
        try:
            cur = conn.cursor()
            cur.execute(
                f"INSERT INTO {SCHEMA}.bvr_t_price_sync_log"
                f" (sync_batch_no, direction, source_db, status, message, cost_ms, crt_user)"
                f" VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (batch, "push", source_label, "failed", f"{type(e).__name__}: {e}"[:480],
                 int((time.time() - t0) * 1000), CRT_USER))
            conn.commit()
        except Exception:
            conn.rollback()
        raise
    finally:
        conn.close()
    return {"batch_no": batch, "list_count": len(list_rows), "item_count": len(item_rows),
            "soft_deleted": deleted, "status": "success",
            "cost_ms": int((time.time() - t0) * 1000)}


def remote_report() -> dict:
    """对方库对账快照：清单数/细目数/带价数/按 org_code 分组/最近同步日志"""
    from app.services import bvr
    lists = bvr.query(f"select count(*) as n from {SCHEMA}.bvr_t_price_list where delete_flag = 0")
    items = bvr.query(f"select count(*) as n,"
                      f" count(*) filter (where delete_flag = 0) as active,"
                      f" count(*) filter (where delete_flag = 0 and price is not null and price <> 0) as priced"
                      f" from {SCHEMA}.bvr_t_price_item")
    per_org = bvr.query(f"select org_code, count(*) as n from {SCHEMA}.bvr_t_price_item"
                        f" where delete_flag = 0 group by 1 order by 2 desc")
    logs = bvr.query(f"select sync_batch_no, list_count, item_count, soft_deleted, status,"
                     f" cost_ms, crt_time from {SCHEMA}.bvr_t_price_sync_log"
                     f" order by id desc limit 5")
    return {"remote_lists": int(lists[0]["n"]), **{k: int(v) for k, v in items[0].items()},
            "per_org": per_org, "recent_syncs": [dict(r) for r in logs]}


def verify() -> dict:
    """来源库 ↔ 对方库 对账：行数、按 org 分组、抽样单价"""
    from app.services import bvr, price_store
    src_lists = price_store.list_lists()
    src_items = []
    for l in src_lists:
        src_items.extend(price_store._item_rows(int(l["id"])))
    src_priced = sum(1 for it in src_items if it.get("price") is not None and float(it["price"]) != 0)
    rep = remote_report()

    samples = ["B202-3-1", "B201-5-1", "B501-1-1-1"]
    ph = ",".join(["%s"] * len(samples))
    remote_samples = bvr.query(
        f"select item_no, price from {SCHEMA}.bvr_t_price_item"
        f" where delete_flag = 0 and item_no in ({ph})", tuple(samples))
    local_samples = {it["item_no"]: (float(it["price"]) if it.get("price") is not None else None)
                     for it in src_items if it["item_no"] in samples}
    sample_cmp = {s: {"local": local_samples.get(s),
                      "remote": next((float(r["price"]) for r in remote_samples if r["item_no"] == s), None)}
                  for s in samples}

    src_per_org = {}
    is_pub = {int(l["id"]): int(l["is_public"] or 0) for l in src_lists}
    for it in src_items:
        key = "public" if is_pub.get(int(it["list_id"])) else next(
            (l["tenant_code"] for l in src_lists if int(l["id"]) == int(it["list_id"])), "?")
        src_per_org[key] = src_per_org.get(key, 0) + 1

    ok = (rep["remote_lists"] == len(src_lists)
          and rep["active"] == len(src_items)
          and rep["priced"] == src_priced
          and all(v["local"] == v["remote"] for v in sample_cmp.values()))
    return {"matched": ok, "source": {"lists": len(src_lists), "items": len(src_items),
                                      "priced": src_priced, "per_org": src_per_org},
            "remote": rep, "sample_prices": sample_cmp}


def rollback_batch(batch_no: str) -> dict:
    """按批次回滚：删除该批次写入的行（仅用于测试批次或误同步）"""
    conn = get_write_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"DELETE FROM {SCHEMA}.bvr_t_price_item WHERE sync_batch_no = %s", (batch_no,))
        n1 = cur.rowcount
        cur.execute(f"DELETE FROM {SCHEMA}.bvr_t_price_list WHERE sync_batch_no = %s", (batch_no,))
        n2 = cur.rowcount
        conn.commit()
        return {"batch_no": batch_no, "deleted_items": n1, "deleted_lists": n2}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
