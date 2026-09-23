# -*- coding: utf-8 -*-
"""细目清单数据层（PostgreSQL / SQLite 双后端）

职责：
1. 公共清单：以 data/price_list.json 为种子，幂等灌入 PG（tenant_code='__public__'）
2. 租户清单：每个租户一份（tenant_code = 租户 code），支持增删改查
3. 运行期取价：租户清单优先 → 缺失/未命中回退公共清单 → 公共清单为空再回退 JSON 文件
4. Excel：模板导出、数据导入（幂等 upsert）、清单导出

设计约束（与既有回答逻辑兼容）：
- 未配置租户清单的租户，取价结果与改造前完全一致（公共清单内容 == price_list.json）
- 取价仍走 price.PriceService（DISEASE_MAP 映射 + 单位校验），本模块只负责"用哪份清单"
"""
from io import BytesIO

from app import config
from app import db
from app.services import price

PUBLIC_CODE = "__public__"
PUBLIC_NAME = "公共清单（平台默认）"

# Excel 列（模板/导入/导出共用）
EXCEL_COLUMNS = ["章节编号", "章节名称", "细目编号", "细目名称", "单位", "单价(元)", "父级编号"]
COL_ALIASES = {
    "章节号": "章节编号", "章节": "章节编号", "章": "章节编号",
    "章节名": "章节名称", "章节标题": "章节名称",
    "编号": "细目编号", "细目号": "细目编号", "项目编号": "细目编号", "编码": "细目编号",
    "名称": "细目名称", "细目名": "细目名称", "项目名称": "细目名称",
    "计量单位": "单位", "计价单位": "单位",
    "单价": "单价(元)", "价格": "单价(元)", "单价元": "单价(元)", "标准单价": "单价(元)",
    "父级": "父级编号", "上级编号": "父级编号", "父节点": "父级编号",
}

# ---------------- 运行时清单缓存 ----------------
_SERVICE_CACHE: dict = {}   # code -> (PriceService | None, list_name, loaded_at)


def _cache_ttl() -> float:
    return float(getattr(config, "PRICE_CACHE_TTL", 300))


def invalidate(tenant_code: str | None = None):
    """写操作后失效缓存（含速答 L0/L1 结果缓存）。tenant_code=None 清全部。"""
    if tenant_code is None:
        _SERVICE_CACHE.clear()
    else:
        _SERVICE_CACHE.pop(str(tenant_code), None)
        _SERVICE_CACHE.pop(PUBLIC_CODE, None)
    try:  # 速答缓存与价格相关，一并清掉，避免改价后 5 分钟内仍返回旧金额
        from . import ask_pipeline
        ask_pipeline._FAST_CACHE.clear()
    except Exception:
        pass


# ---------------- SQL 小工具 ----------------

def _q(n: int) -> str:
    """占位符：PG 用 %s，SQLite 用 ?"""
    return ", ".join(["%s"] * n) if db.is_pg() else ", ".join(["?"] * n)


def _ph() -> str:
    return "%s" if db.is_pg() else "?"


def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def _now_expr() -> str:
    return "now()" if db.is_pg() else "datetime('now', 'localtime')"


# ---------------- 清单头 ----------------

def list_lists() -> list[dict]:
    """全部清单（公共 + 各租户）及统计，供前端清单选择器"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql = f"""
            SELECT l.id, l.tenant_code, l.tenant_id, l.name, l.source_file, l.version,
                   l.is_public, l.created_at, l.updated_at,
                   (SELECT count(*) FROM price_items i WHERE i.list_id = l.id AND i.status = 1) AS item_count,
                   (SELECT count(*) FROM price_items i
                     WHERE i.list_id = l.id AND i.status = 1 AND i.price IS NOT NULL) AS priced_count
            FROM price_lists l
            WHERE l.status = 1
            ORDER BY l.is_public DESC, l.id
        """
        cur.execute(sql)
        lists = _rows(cur)
        # 补租户名称
        name_map = {}
        try:
            cur2 = db.dict_cursor(conn)
            cur2.execute("SELECT code, name FROM tenants")
            name_map = {r["code"]: r["name"] for r in _rows(cur2)}
        except Exception:
            pass
        for it in lists:
            it["is_public"] = int(it.get("is_public") or 0)
            it["tenant_name"] = PUBLIC_NAME if it["is_public"] else name_map.get(it["tenant_code"], "")
            it["item_count"] = int(it.get("item_count") or 0)
            it["priced_count"] = int(it.get("priced_count") or 0)
        return lists
    finally:
        conn.close()


def get_list(list_id: int) -> dict | None:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT * FROM price_lists WHERE id = {_ph()} AND status = 1", (int(list_id),))
        r = cur.fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def get_list_by_code(tenant_code: str) -> dict | None:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT * FROM price_lists WHERE tenant_code = {_ph()} AND status = 1",
                    (str(tenant_code),))
        r = cur.fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def _insert_list(conn, tenant_code: str, name: str, tenant_id=None, source_file: str = "",
                 is_public: int = 0) -> int:
    cur = db.dict_cursor(conn)
    if db.is_pg():
        cur.execute(
            "INSERT INTO price_lists (tenant_code, tenant_id, name, source_file, is_public)"
            " VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (tenant_code, tenant_id, name, source_file, is_public))
        return int(cur.fetchone()["id"])
    cur.execute(
        "INSERT INTO price_lists (tenant_code, tenant_id, name, source_file, is_public)"
        " VALUES (?, ?, ?, ?, ?)", (tenant_code, tenant_id, name, source_file, is_public))
    conn.commit()
    return int(cur.lastrowid)


def create_list(tenant_code: str, name: str = "", tenant_id=None, copy_from=None,
                source_file: str = "") -> dict:
    """新建租户清单。copy_from: None（空清单）/ 'public' / 清单 id（从该清单复制细目）"""
    code = str(tenant_code).strip()
    if not code or code == PUBLIC_CODE:
        raise ValueError("租户编码非法（不能为空，也不能是公共清单）")
    if get_list_by_code(code):
        raise ValueError(f"该租户已存在细目清单：{code}")
    conn = db.get_conn()
    try:
        list_id = _insert_list(conn, code, name or f"{code} 合同细目清单",
                               tenant_id=tenant_id, source_file=source_file)
    finally:
        conn.close()
    if copy_from is not None:
        src_id = None
        if str(copy_from) == "public":
            pub = get_list_by_code(PUBLIC_CODE)
            src_id = pub["id"] if pub else None
        else:
            src_id = int(copy_from)
        if src_id:
            copy_items(src_id, list_id)
    invalidate(code)
    return get_list(list_id)


def delete_list(list_id: int) -> dict:
    """删除清单（公共清单不可删）：连带删除其细目行"""
    lst = get_list(list_id)
    if not lst:
        raise ValueError("清单不存在")
    if int(lst.get("is_public") or 0) == 1:
        raise ValueError("公共清单不可删除")
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"DELETE FROM price_items WHERE list_id = {_ph()}", (int(list_id),))
        cur.execute(f"DELETE FROM price_lists WHERE id = {_ph()}", (int(list_id),))
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    invalidate(lst["tenant_code"])
    return {"deleted_list": int(list_id), "tenant_code": lst["tenant_code"]}


def copy_items(src_list_id: int, dst_list_id: int) -> int:
    """把源清单的全部细目复制到目标清单（同编号覆盖）"""
    rows = _item_rows(src_list_id)
    if not rows:
        return 0
    return _upsert_items(dst_list_id, [_row_to_write(r) for r in rows])


# ---------------- 细目行 ----------------

def _item_rows(list_id: int, include_unpriced: bool = True) -> list[dict]:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(
            f"SELECT * FROM price_items WHERE list_id = {_ph()} AND status = 1"
            " ORDER BY sort_order, item_no", (int(list_id),))
        return _rows(cur)
    finally:
        conn.close()


def _row_to_write(r: dict) -> dict:
    """DB 行 → 写入用结构（复制清单时用）"""
    return {
        "item_no": r["item_no"], "item_name": r["item_name"], "unit": r.get("unit") or "",
        "unit_std": r.get("unit_std") or price._normalize_unit(r.get("unit") or ""),
        "price": r.get("price"),
        "chapter_no": r.get("chapter_no") or "", "chapter_name": r.get("chapter_name") or "",
        "chapter_code": r.get("chapter_code") or "", "parent_no": r.get("parent_no") or "",
        "sort_order": r.get("sort_order") or 0,
    }


def _upsert_items(list_id: int, items: list[dict]) -> int:
    """幂等写入：(list_id, item_no) 冲突则更新。返回写入行数（注意：不是主键 id）"""
    if not items:
        return 0
    conn = db.get_conn()
    n = 0
    try:
        cur = db.dict_cursor(conn)
        if db.is_pg():
            sql = """
                INSERT INTO price_items
                    (list_id, item_no, item_name, unit, unit_std, price,
                     chapter_no, chapter_name, chapter_code, parent_no, sort_order)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (list_id, item_no) DO UPDATE SET
                    item_name = EXCLUDED.item_name,
                    unit = CASE WHEN COALESCE(EXCLUDED.unit, '') = ''
                                THEN price_items.unit ELSE EXCLUDED.unit END,
                    unit_std = CASE WHEN COALESCE(EXCLUDED.unit, '') = ''
                                    THEN price_items.unit_std ELSE EXCLUDED.unit_std END,
                    price = EXCLUDED.price,
                    chapter_no = CASE WHEN COALESCE(EXCLUDED.chapter_no, '') = ''
                                      THEN price_items.chapter_no ELSE EXCLUDED.chapter_no END,
                    chapter_name = CASE WHEN COALESCE(EXCLUDED.chapter_name, '') = ''
                                        THEN price_items.chapter_name ELSE EXCLUDED.chapter_name END,
                    chapter_code = CASE WHEN COALESCE(EXCLUDED.chapter_code, '') = ''
                                        THEN price_items.chapter_code ELSE EXCLUDED.chapter_code END,
                    parent_no = CASE WHEN COALESCE(EXCLUDED.parent_no, '') = ''
                                     THEN price_items.parent_no ELSE EXCLUDED.parent_no END,
                    sort_order = price_items.sort_order,
                    status = 1, updated_at = now()
            """
        else:
            sql = """
                INSERT INTO price_items
                    (list_id, item_no, item_name, unit, unit_std, price,
                     chapter_no, chapter_name, chapter_code, parent_no, sort_order)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (list_id, item_no) DO UPDATE SET
                    item_name = excluded.item_name,
                    unit = CASE WHEN COALESCE(excluded.unit, '') = ''
                                THEN price_items.unit ELSE excluded.unit END,
                    unit_std = CASE WHEN COALESCE(excluded.unit, '') = ''
                                    THEN price_items.unit_std ELSE excluded.unit_std END,
                    price = excluded.price,
                    chapter_no = CASE WHEN COALESCE(excluded.chapter_no, '') = ''
                                      THEN price_items.chapter_no ELSE excluded.chapter_no END,
                    chapter_name = CASE WHEN COALESCE(excluded.chapter_name, '') = ''
                                        THEN price_items.chapter_name ELSE excluded.chapter_name END,
                    chapter_code = CASE WHEN COALESCE(excluded.chapter_code, '') = ''
                                        THEN price_items.chapter_code ELSE excluded.chapter_code END,
                    parent_no = CASE WHEN COALESCE(excluded.parent_no, '') = ''
                                     THEN price_items.parent_no ELSE excluded.parent_no END,
                    sort_order = price_items.sort_order,
                    status = 1, updated_at = datetime('now', 'localtime')
            """
        for it in items:
            cur.execute(sql, (
                int(list_id), it["item_no"], it["item_name"], it.get("unit") or "",
                it.get("unit_std") or price._normalize_unit(it.get("unit") or ""),
                it.get("price"), it.get("chapter_no") or "", it.get("chapter_name") or "",
                it.get("chapter_code") or "", it.get("parent_no") or "",
                int(it.get("sort_order") or 0),
            ))
            n += 1
        if not db.is_pg():
            conn.commit()
        cur.execute(
            f"UPDATE price_lists SET updated_at = {_now_expr()} WHERE id = {_ph()}", (int(list_id),))
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return n


def get_item(item_id: int) -> dict | None:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT * FROM price_items WHERE id = {_ph()}", (int(item_id),))
        r = cur.fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def find_item(list_id: int, item_no: str) -> dict | None:
    """按清单 + 细目编号查一行（导入/更新时定位用）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT * FROM price_items WHERE list_id = {_ph()} AND item_no = {_ph()}",
                    (int(list_id), str(item_no)))
        r = cur.fetchone()
        return dict(r) if r else None
    finally:
        conn.close()


def create_item(list_id: int, data: dict) -> dict:
    """新增细目（编号在清单内唯一）"""
    item_no = str(data.get("item_no") or "").strip()
    item_name = str(data.get("item_name") or "").strip()
    if not item_no or not item_name:
        raise ValueError("细目编号与细目名称必填")
    if not get_list(list_id):
        raise ValueError("清单不存在")
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT id FROM price_items WHERE list_id = {_ph()} AND item_no = {_ph()}",
                    (int(list_id), item_no))
        if cur.fetchone():
            raise ValueError(f"细目编号已存在：{item_no}")
        order = data.get("sort_order")
        if order in (None, ""):
            cur.execute(f"SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM price_items WHERE list_id = {_ph()}",
                        (int(list_id),))
            order = int(_rows(cur)[0]["n"] or 1)
        unit = str(data.get("unit") or "")
        payload = {
            "item_no": item_no, "item_name": item_name, "unit": unit,
            "unit_std": price._normalize_unit(unit),
            "price": _to_price(data.get("price")),
            "chapter_no": str(data.get("chapter_no") or ""),
            "chapter_name": str(data.get("chapter_name") or ""),
            "chapter_code": str(data.get("chapter_code") or ""),
            "parent_no": str(data.get("parent_no") or ""),
            "sort_order": int(order),
        }
        _upsert_items(list_id, [payload])          # 幂等写入（编号已确认不存在）
        return dict(find_item(list_id, item_no) or {"id": None, **payload})
    finally:
        conn.close()


def update_item(item_id: int, data: dict) -> dict:
    """修改细目（局部更新：只改传入字段）"""
    cur_row = get_item(item_id)
    if not cur_row:
        raise ValueError("细目不存在")
    fields, vals = [], []
    for key in ("item_name", "unit", "chapter_no", "chapter_name", "chapter_code",
                "parent_no", "sort_order", "status"):
        if key in data and data[key] is not None:
            fields.append(f"{key} = {_ph()}")
            vals.append(str(data[key]) if key not in ("sort_order", "status") else int(data[key]))
    if "unit" in data and data["unit"] is not None:
        fields.append(f"unit_std = {_ph()}")
        vals.append(price._normalize_unit(str(data["unit"])))
    if "price" in data:
        fields.append(f"price = {_ph()}")
        vals.append(_to_price(data["price"]))
    if "item_no" in data and data["item_no"] and str(data["item_no"]) != cur_row["item_no"]:
        new_no = str(data["item_no"]).strip()
        conn0 = db.get_conn()
        try:
            c0 = db.dict_cursor(conn0)
            c0.execute(f"SELECT id FROM price_items WHERE list_id = {_ph()} AND item_no = {_ph()}",
                       (cur_row["list_id"], new_no))
            if c0.fetchone():
                raise ValueError(f"细目编号已存在：{new_no}")
        finally:
            conn0.close()
        fields.append(f"item_no = {_ph()}")
        vals.append(new_no)
    if not fields:
        return cur_row
    fields.append(f"updated_at = {_now_expr()}")
    vals.append(int(item_id))
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"UPDATE price_items SET {', '.join(fields)} WHERE id = {_ph()}", tuple(vals))
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    invalidate()
    return get_item(item_id)


def delete_item(item_id: int) -> dict:
    """删除细目及其子级（子级按 parent_no 递归）"""
    row = get_item(item_id)
    if not row:
        raise ValueError("细目不存在")
    todo, deleted = [row["item_no"]], 0
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        while todo:
            no = todo.pop(0)
            cur.execute(f"SELECT item_no FROM price_items WHERE list_id = {_ph()} AND parent_no = {_ph()}",
                        (row["list_id"], no))
            todo.extend([r["item_no"] for r in _rows(cur)])
            cur.execute(f"DELETE FROM price_items WHERE list_id = {_ph()} AND item_no = {_ph()}",
                        (row["list_id"], no))
            deleted += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    invalidate()
    return {"deleted": deleted, "item_no": row["item_no"]}


def _to_price(v):
    """价格归一：'' / None → None（未填）；0 → 0.0（明确 0 元，与原始 JSON 语义一致，均不参与取价）"""
    if v is None or v == "":
        return None
    if isinstance(v, str):
        v = v.strip().replace(",", "")
        if v in ("", "-", "—", "/"):
            return None
    try:
        f = float(v)
    except Exception:
        raise ValueError(f"单价不是数字：{v}")
    if f < 0:
        raise ValueError(f"单价不能为负：{v}")
    return round(f, 2)


# ---------------- 树形/展示 ----------------

def _build_tree(rows: list[dict]) -> list[dict]:
    """扁平行 → 树（parent_no 邻接表）；父级缺失时提升为根，避免丢行"""
    nodes, order = {}, []
    for r in rows:
        node = {
            "id": int(r["id"]), "no": r["item_no"], "name": r["item_name"],
            "unit": r.get("unit") or "", "unit_std": r.get("unit_std") or "",
            "price": (float(r["price"]) if r.get("price") is not None else None),
            "parent_no": r.get("parent_no") or "", "children": [],
        }
        nodes[node["no"]] = node
        order.append(node)
    roots = []
    for node in order:
        p = node["parent_no"]
        if p and p in nodes and p != node["no"]:
            nodes[p]["children"].append(node)
        else:
            roots.append(node)
    return roots


def list_items_tree(list_id: int, keyword: str = "", chapter: str = "") -> dict:
    """返回与旧 /knowledge/price-items 同构的 chapters + stats（前端零适配）"""
    rows = _item_rows(list_id)
    kw = (keyword or "").strip().lower()
    if kw or chapter:
        kept = []
        for r in rows:
            hit = True
            if kw and kw not in str(r["item_no"]).lower() and kw not in str(r["item_name"]).lower():
                hit = False
            if chapter and chapter not in str(r.get("chapter_no") or "") \
                    and chapter not in str(r.get("chapter_name") or ""):
                hit = False
            if hit:
                kept.append(r)
        # 关键词命中叶子时保留其祖先链
        if kw and kept:
            by_no = {r["item_no"]: r for r in rows}
            extra = {}
            for r in kept:
                p = r.get("parent_no") or ""
                while p and p in by_no and p not in extra:
                    extra[p] = by_no[p]
                    p = by_no[p].get("parent_no") or ""
            have = {r["item_no"] for r in kept}
            kept = kept + [v for k, v in extra.items() if k not in have]
        rows = kept

    chapters, index = [], {}
    for r in rows:
        # 章节按「编号 + 名称」分组：Excel 导入的行没有"章节编码"列，不能因此被拆成重复章节
        key = (r.get("chapter_no") or "", r.get("chapter_name") or "")
        if key not in index:
            ch = {"no": key[0] or "未分类", "name": key[1] or "未分类", "code": "", "items": [],
                  "_rows": []}
            index[key] = ch
            chapters.append(ch)
        if not index[key]["code"] and (r.get("chapter_code") or ""):
            index[key]["code"] = r["chapter_code"]   # 取该章节里第一个非空编码用于展示
        index[key]["_rows"].append(r)
    for ch in chapters:
        ch["items"] = _build_tree(ch.pop("_rows"))

    total = _count_all(_item_rows(list_id))
    return {
        "chapters": chapters,
        "stats": {"chapters": len(chapters), "items": total["total"], "priced": total["priced"],
                  "zero_price": total["zero"]},
    }


def _count_all(rows: list[dict]) -> dict:
    """统计口径与原始 price_list.json 的 stats 完全一致：
    priced=有单价字段（含 0 元），zero=单价明确为 0，可计价 = priced - zero"""
    priced = sum(1 for r in rows if r.get("price") is not None)
    zero = sum(1 for r in rows if r.get("price") is not None and float(r["price"]) == 0)
    return {"total": len(rows), "priced": priced, "zero": zero}


def _list_brief(lst: dict) -> dict:
    """清单摘要（前端顶部展示：来源/名称/是否公共）"""
    if not lst:
        return {}
    cnt = _count_all(_item_rows(lst["id"]))
    return {"id": int(lst["id"]), "tenant_code": lst["tenant_code"],
            "name": lst["name"], "is_public": int(lst.get("is_public") or 0),
            "source_file": lst.get("source_file") or "", "updated_at": str(lst.get("updated_at") or ""),
            "item_count": cnt["total"], "priced_count": cnt["priced"]}


def _json_tree(keyword: str = "", chapter: str = "") -> dict:
    """极端兜底：数据库里连公共清单都没有时，直接按原逻辑读 JSON 文件"""
    import json
    data = json.loads(price.PRICE_FILE.read_text(encoding="utf-8"))

    def keep(items, kw):
        if not kw:
            return items
        out = []
        for it in items:
            kids = keep(it.get("children") or [], kw)
            if kw in str(it.get("no", "")) or kw in str(it.get("name", "")) or kids:
                out.append({**it, "children": kids})
        return out

    kw = (keyword or "").strip().lower()
    chapters = []
    for ch in data.get("chapters", []):
        if chapter and chapter not in str(ch.get("no", "")) and chapter not in str(ch.get("name", "")):
            continue
        items = keep(ch.get("items", []), kw)
        if kw and not items:
            continue
        chapters.append({**ch, "items": items})
    return {"chapters": chapters, "stats": data.get("stats", {}),
            "list": {"id": None, "tenant_code": PUBLIC_CODE, "name": PUBLIC_NAME + "（文件）",
                     "is_public": 1, "source_file": "price_list.json", "updated_at": ""}}


def tree_for(tenant_code: str | None = None, list_id: int | None = None,
             keyword: str = "", chapter: str = "") -> dict:
    """清单树（前端展示）：list_id 优先 → 租户清单 → 公共清单 → JSON 文件兜底"""
    lst = None
    if list_id:
        lst = get_list(int(list_id))
    elif tenant_code and str(tenant_code) != PUBLIC_CODE:
        lst = get_list_by_code(str(tenant_code))
    if lst is None:
        lst = get_list_by_code(PUBLIC_CODE)
    if lst is None:
        return _json_tree(keyword, chapter)
    tree = list_items_tree(int(lst["id"]), keyword, chapter)
    tree["list"] = _list_brief(lst)
    return tree


# ---------------- 公共清单种子（JSON → PG）----------------

def _json_rows() -> list[dict]:
    """price_list.json 树 → 扁平写入行（chapter/父级/sort_order 全部保留）"""
    import json
    data = json.loads(price.PRICE_FILE.read_text(encoding="utf-8"))
    out, seq = [], 0

    def walk(items, ch, parent_no=""):
        nonlocal seq
        for it in items:
            seq += 1
            price_raw = it.get("price")
            out.append({
                "item_no": str(it["no"]), "item_name": str(it.get("name") or ""),
                "unit": it.get("unit") or "",
                "unit_std": price._normalize_unit(it.get("unit") or ""),
                "price": (float(price_raw) if price_raw not in (None, "") else None),
                "chapter_no": str(ch.get("no") or ""), "chapter_name": str(ch.get("name") or ""),
                "chapter_code": str(ch.get("code") or ""),
                "parent_no": parent_no, "sort_order": seq,
            })
            kids = it.get("children") or []
            if kids:
                walk(kids, ch, parent_no=str(it["no"]))

    for ch in data.get("chapters", []):
        walk(ch.get("items", []), ch, parent_no="")
    return out


def seed_public_from_json(force: bool = False, source_file: str = "price_list.json") -> dict:
    """公共清单种子化（幂等）：price_list.json → PG。
    force=True 时先清空公共清单细目再重建（用于文件更新后同步）。"""
    rows = _json_rows()
    lst = get_list_by_code(PUBLIC_CODE)
    if not lst:
        conn = db.get_conn()
        try:
            list_id = _insert_list(conn, PUBLIC_CODE, PUBLIC_NAME, source_file=source_file, is_public=1)
        finally:
            conn.close()
    else:
        list_id = int(lst["id"])
    if force:
        conn = db.get_conn()
        try:
            cur = db.dict_cursor(conn)
            cur.execute(f"DELETE FROM price_items WHERE list_id = {_ph()}", (list_id,))
            if not db.is_pg():
                conn.commit()
        finally:
            conn.close()
    n = _upsert_items(list_id, rows)
    invalidate()
    return {"list_id": list_id, "items": n, "force": force}


def ensure_seed() -> dict:
    """启动时调用：公共清单缺失则种子化（不覆盖已有数据）"""
    try:
        lst = get_list_by_code(PUBLIC_CODE)
        if lst:
            cnt = _count_all(_item_rows(lst["id"]))
            if cnt["total"] > 0:
                return {"seeded": False, "list_id": lst["id"], **cnt}
        return {"seeded": True, **seed_public_from_json()}
    except Exception as e:  # 种子失败不影响服务启动：取价自动回退 JSON 文件
        return {"seeded": False, "error": str(e)}


# ---------------- Excel 模板 / 导入 / 导出 ----------------

def _normalize_headers(header_row) -> dict:
    """表头 → 列号映射（支持别名）"""
    mapping = {}
    for idx, cell in enumerate(header_row):
        if cell is None:
            continue
        name = str(cell).strip().replace("（", "(").replace("）", ")")
        name = COL_ALIASES.get(name, name)
        if name in EXCEL_COLUMNS and name not in mapping:
            mapping[name] = idx
    return mapping


def template_bytes() -> bytes:
    """导入模板（含示例行 + 填写说明）"""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = "细目清单"
    fill = PatternFill("solid", fgColor="C7654E")
    for col, name in enumerate(EXCEL_COLUMNS, start=1):
        c = ws.cell(row=1, column=col, value=name)
        c.fill = fill
        c.font = Font(bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center")
    samples = [
        ["3-2", "第二节路面", "B202", "沥青路面", "", "", ""],
        ["3-2", "第二节路面", "B202-3", "临时性修补坑槽（冷补料）", "", "", "B202"],
        ["3-2", "第二节路面", "B202-3-1", "单层", "m²", 123.5, "B202-3"],
        ["3-2", "第二节路面", "B202-3-2", "双层", "m²", 304.0, "B202-3"],
    ]
    for r, row in enumerate(samples, start=2):
        for c, v in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=v)
    for i, w in enumerate([10, 16, 16, 30, 10, 12, 12], start=1):
        ws.column_dimensions[chr(64 + i)].width = w
    ws.freeze_panes = "A2"

    ws2 = wb.create_sheet("填写说明")
    tips = [
        ["列名", "是否必填", "说明"],
        ["章节编号", "否", "章节号，如 3-2；留空归入“未分类”"],
        ["章节名称", "否", "章节名，如 第二节路面"],
        ["细目编号", "必填", "唯一，如 B202-3-1；重复编号会覆盖同清单内已有记录"],
        ["细目名称", "必填", "如 单层"],
        ["单位", "否", "如 m²、m³、m、t、个；支持“立方米(m³)”写法"],
        ["单价(元)", "否", "数字；留空或 0 表示“未定价”，不参与取价"],
        ["父级编号", "否", "上级细目编号（用于层级），如 B202-3；留空即顶层"],
        ["", "", ""],
        ["导入规则", "", "按“细目编号”做幂等覆盖；同一清单内编号唯一"],
        ["替换模式", "", "导入时选“替换”，会先清空该清单全部细目再写入"],
    ]
    for r, row in enumerate(tips, start=1):
        for c, v in enumerate(row, start=1):
            cell = ws2.cell(row=r, column=c, value=v)
            if r == 1:
                cell.font = Font(bold=True)
    for i, w in enumerate([14, 10, 60], start=1):
        ws2.column_dimensions[chr(64 + i)].width = w

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_xlsx(list_id: int) -> tuple[bytes, str]:
    """导出清单为 Excel（与模板同列）"""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    rows = _item_rows(list_id)
    lst = get_list(list_id) or {}
    wb = Workbook()
    ws = wb.active
    ws.title = "细目清单"
    fill = PatternFill("solid", fgColor="C7654E")
    for col, name in enumerate(EXCEL_COLUMNS, start=1):
        c = ws.cell(row=1, column=col, value=name)
        c.fill = fill
        c.font = Font(bold=True, color="FFFFFF")
    for r, it in enumerate(rows, start=2):
        ws.cell(row=r, column=1, value=it.get("chapter_no") or "")
        ws.cell(row=r, column=2, value=it.get("chapter_name") or "")
        ws.cell(row=r, column=3, value=it["item_no"])
        ws.cell(row=r, column=4, value=it["item_name"])
        ws.cell(row=r, column=5, value=it.get("unit") or "")
        ws.cell(row=r, column=6, value=(float(it["price"]) if it.get("price") is not None else None))
        ws.cell(row=r, column=7, value=it.get("parent_no") or "")
    for i, w in enumerate([10, 16, 16, 30, 10, 12, 12], start=1):
        ws.column_dimensions[chr(64 + i)].width = w
    ws.freeze_panes = "A2"
    buf = BytesIO()
    wb.save(buf)
    fname = f"细目清单_{lst.get('tenant_code', 'list')}.xlsx"
    return buf.getvalue(), fname


def parse_excel(file_bytes: bytes):
    """Excel 解析（导入与导入预览共用）：返回 (payloads, errors, total)"""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(BytesIO(file_bytes), read_only=True, data_only=True)
    except Exception as e:
        return [], [f"Excel 解析失败: {e}"], 0
    ws = wb[wb.sheetnames[0]]
    rows_iter = ws.iter_rows(values_only=True)
    try:
        header = next(rows_iter)
    except StopIteration:
        return [], ["文件为空"], 0
    cmap = _normalize_headers(header)
    if "细目编号" not in cmap or "细目名称" not in cmap:
        return [], [f"表头缺少必填列（细目编号/细目名称），当前表头：{list(header)[:8]}"], 0

    def cell(row, name):
        idx = cmap.get(name)
        if idx is None or idx >= len(row):
            return None
        v = row[idx]
        return None if v is None else (v.strip() if isinstance(v, str) else v)

    payloads, errors, seen, total, seq = [], [], set(), 0, 0
    for lineno, row in enumerate(rows_iter, start=2):
        if row is None or all(v is None or str(v).strip() == "" for v in row):
            continue
        total += 1
        seq += 1
        no = str(cell(row, "细目编号") or "").strip()
        name = str(cell(row, "细目名称") or "").strip()
        if not no:
            errors.append(f"第{lineno}行: 细目编号为空，已跳过")
            continue
        if not name:
            errors.append(f"第{lineno}行: 细目名称为空，已跳过")
            continue
        if no in seen:
            errors.append(f"第{lineno}行: 文件内细目编号重复（{no}），已跳过")
            continue
        seen.add(no)
        try:
            price_val = _to_price(cell(row, "单价(元)"))
            unit = str(cell(row, "单位") or "")
            chapter_no = str(cell(row, "章节编号") or "")
            chapter_name = str(cell(row, "章节名称") or "")
            if chapter_no and not chapter_name:
                chapter_name = chapter_no
            payloads.append({
                "item_no": no, "item_name": name, "unit": unit,
                "unit_std": price._normalize_unit(unit), "price": price_val,
                "chapter_no": chapter_no, "chapter_name": chapter_name, "chapter_code": "",
                "parent_no": str(cell(row, "父级编号") or ""), "sort_order": seq,
            })
        except Exception as e:
            errors.append(f"第{lineno}行: {e}")
    return payloads, errors, total


def preview_import(file_bytes: bytes, list_id: int, mode: str = "merge", limit: int = 30) -> dict:
    """导入预览（不改数据）：新增/覆盖/无价各多少条、哪些价会变、哪些行有问题"""
    lst = get_list(list_id)
    if not lst:
        return {"errors": ["清单不存在"], "total": 0, "new": 0, "update": 0, "unpriced": 0}
    payloads, errors, total = parse_excel(file_bytes)
    cur = {r["item_no"]: r for r in _item_rows(list_id)}
    new_cnt = sum(1 for p in payloads if p["item_no"] not in cur)
    unpriced = sum(1 for p in payloads if p.get("price") in (None, 0))
    changes = []
    for p in payloads:
        old = cur.get(p["item_no"])
        if not old:
            continue
        old_p = float(old["price"]) if old.get("price") is not None else None
        new_p = p.get("price")
        new_f = float(new_p) if new_p is not None else None
        if (old_p is None) != (new_f is None) or (
                old_p is not None and new_f is not None and abs(old_p - new_f) > 0.001):
            changes.append({"item_no": p["item_no"], "item_name": p["item_name"],
                            "old_price": old_p, "new_price": new_f})
    return {
        "list_id": int(list_id), "list_name": lst["name"], "mode": mode,
        "total": total, "valid": len(payloads), "new": new_cnt,
        "update": len(payloads) - new_cnt, "unpriced": unpriced,
        "price_changes": len(changes), "changes": changes[:limit],
        "sample": [{"item_no": p["item_no"], "item_name": p["item_name"],
                    "unit": p.get("unit") or "",
                    "price": (float(p["price"]) if p.get("price") is not None else None),
                    "action": "new" if p["item_no"] not in cur else "update"}
                   for p in payloads[:limit]],
        "errors": errors[:20], "error_count": len(errors),
        "will_clear": mode == "replace", "existing_items": len(cur),
    }


def import_excel(file_bytes: bytes, list_id: int, mode: str = "merge",
                 source_file: str = "") -> dict:
    """Excel 导入（幂等 upsert）。mode: merge=按编号覆盖 / replace=先清空再写入。
    返回 {success_rows, failed_rows, errors, total, mode}"""
    lst = get_list(list_id)
    if not lst:
        return {"success_rows": 0, "failed_rows": 0, "errors": ["清单不存在"], "total": 0, "mode": mode}
    payloads, errors, total = parse_excel(file_bytes)
    if mode == "replace" and payloads:
        conn = db.get_conn()
        try:
            cur = db.dict_cursor(conn)
            cur.execute(f"DELETE FROM price_items WHERE list_id = {_ph()}", (int(list_id),))
            if not db.is_pg():
                conn.commit()
        finally:
            conn.close()
    n = _upsert_items(list_id, payloads)
    if source_file:
        conn = db.get_conn()
        try:
            cur = db.dict_cursor(conn)
            cur.execute(f"UPDATE price_lists SET source_file = {_ph()} WHERE id = {_ph()}",
                        (source_file, int(list_id)))
            if not db.is_pg():
                conn.commit()
        finally:
            conn.close()
    invalidate(lst["tenant_code"])
    return {"success_rows": n, "failed_rows": len(errors), "errors": errors[:20],
            "total": total, "mode": mode, "list_id": int(list_id)}


# ---------------- 批量操作 ----------------

def batch_update_prices(ids: list, op: str = "set", value: float = 0.0) -> dict:
    """批量改价：op=set 统一价 / percent 按比例(±%) / delta 按金额(±元)。
    未定价的行在 percent/delta 下跳过（不无中生有造价格）。"""
    ids = [int(i) for i in (ids or [])]
    if not ids:
        return {"updated": 0, "skipped": 0, "errors": [], "op": op}
    if op not in ("set", "percent", "delta"):
        raise ValueError(f"不支持的批量操作：{op}")
    updated = skipped = 0
    errors = []
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        for item_id in ids:
            cur.execute(f"SELECT * FROM price_items WHERE id = {_ph()}", (item_id,))
            row = cur.fetchone()
            if not row:
                skipped += 1
                continue
            old = row["price"]
            old_p = float(old) if old is not None else None
            try:
                if op == "set":
                    new_p = _to_price(value)
                elif old_p is None or old_p == 0:
                    skipped += 1
                    continue
                elif op == "percent":
                    new_p = round(old_p * (1 + float(value) / 100.0), 2)
                else:
                    new_p = round(old_p + float(value), 2)
            except Exception as e:
                errors.append(f"{row['item_no']}: {e}")
                skipped += 1
                continue
            if new_p is not None and new_p < 0:
                errors.append(f"{row['item_no']}: 结果为负（{new_p}），已跳过")
                skipped += 1
                continue
            cur.execute(
                f"UPDATE price_items SET price = {_ph()}, updated_at = {_now_expr()} WHERE id = {_ph()}",
                (new_p, item_id))
            updated += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    invalidate()
    return {"updated": updated, "skipped": skipped, "errors": errors[:10], "op": op}


def batch_delete_items(ids: list) -> dict:
    """批量删除细目（各自连带子级）"""
    deleted = failed = 0
    errors = []
    for item_id in (ids or []):
        try:
            deleted += delete_item(int(item_id)).get("deleted", 0)
        except Exception as e:
            failed += 1
            errors.append(str(e))
    return {"deleted": deleted, "failed": failed, "errors": errors[:10]}


# ---------------- 运行期取价（租户优先 → 公共回退）----------------

def _service_for(code: str):
    """返回 (PriceService | None, list_name)。PG 无该清单/清单为空 → 公共回退 JSON 文件"""
    code = str(code)
    cached = _SERVICE_CACHE.get(code)
    if cached and (cached[2] + _cache_ttl()) > _now():
        return cached[0], cached[1]
    svc, name = None, ""
    # 显式文件模式：公共清单直接读文件（与改造前完全一致）
    if code == PUBLIC_CODE and str(getattr(config, "PRICE_SOURCE", "auto")).lower() == "json":
        svc, name = price.price_service, "公共清单（文件）"
    else:
        lst = None
        try:
            lst = get_list_by_code(code)
        except Exception:
            lst = None
        if lst:
            try:
                rows = _item_rows(lst["id"])
            except Exception:
                rows = []
            if rows:
                svc, name = price.PriceService(items=rows, source="db"), lst["name"]
    if svc is None and code == PUBLIC_CODE:
        svc, name = price.price_service, "公共清单（文件）"
    _SERVICE_CACHE[code] = (svc, name, _now())
    return svc, name


def _now() -> float:
    import time
    return time.time()


def resolve_service(tenant_code: str | None = None):
    """对外暴露：租户清单服务（无则 None）与公共清单服务"""
    tenant_svc, tenant_name = (None, "")
    if tenant_code and str(tenant_code) != PUBLIC_CODE:
        tenant_svc, tenant_name = _service_for(str(tenant_code))
    public_svc, public_name = _service_for(PUBLIC_CODE)
    return {"tenant": tenant_svc, "tenant_name": tenant_name,
            "public": public_svc, "public_name": public_name}


def estimate(query: str, tenant_code: str | None = None, quantity: float | None = None,
             unit_hint: str = "") -> dict:
    """取价（唯一入口）：
    1) 租户清单命中 → source='tenant'
    2) 租户未命中/无清单 → 公共清单命中 → source='public'（fallback 标记是否发生了回退）
    3) 都不命中 → matched=False（金额留空 → 回答"待现场踏勘后确定"）
    返回在原 estimate 结果上附加 source / list_name / fallback。

    口径说明：**降级链**（本租户历史案例 → 本租户清单 → 公共清单回退 → 空）只在这里，
    租户隔离也只在这里（一律按 `tenant_code` 取清单，公共清单固定 `__public__`）；
    "文本 → 病害码/等级 → 档位细目"的口径在 `disease_treatment`（唯一权威），
    由被调用的 `PriceService.estimate` 执行——本函数只决定"用哪份清单"，不参与映射。
    """
    tenant_r = None
    tenant_name = ""
    if tenant_code and str(tenant_code) != PUBLIC_CODE:
        svc, tenant_name = _service_for(str(tenant_code))
        if svc is not None:
            tenant_r = svc.estimate(query, quantity=quantity, unit_hint=unit_hint)
            if tenant_r.get("matched"):
                return {**tenant_r, "source": "tenant", "list_name": tenant_name, "fallback": False}
            # 租户已配置清单但未命中：按开关决定是否回退公共清单（默认回退，保证回答不中断）
            if not getattr(config, "PRICE_FALLBACK_PUBLIC", True):
                return {**tenant_r, "source": "tenant", "list_name": tenant_name, "fallback": False}
    pub_svc, pub_name = _service_for(PUBLIC_CODE)
    pub_r = None
    if pub_svc is not None:
        pub_r = pub_svc.estimate(query, quantity=quantity, unit_hint=unit_hint)
        if pub_r.get("matched"):
            return {**pub_r, "source": "public", "list_name": pub_name,
                    "fallback": tenant_r is not None}
    if tenant_r is not None:  # 租户清单有候选但算不出金额（如单位不符）→ 保留租户侧提示更准确
        return {**tenant_r, "source": "tenant", "list_name": tenant_name, "fallback": False}
    base = pub_r or {"matched": False, "reason": "未匹配到对应细目单价"}
    return {**base, "source": "", "list_name": "", "fallback": False}


def extract_qty(query: str):
    """复用 price 的数量解析（供 ask_pipeline 使用）"""
    return price.price_service._extract_qty_unit(query)
