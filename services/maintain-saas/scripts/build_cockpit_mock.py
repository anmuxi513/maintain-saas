# -*- coding: utf-8 -*-
"""卡塔尔养护决策大屏 · 演示数据补齐（**mock，本地 dev 专用；不爬取任何真实数据**）

背景（2026-09-18 实测 qa-demo 3,000 点）：
    risk_type  全为空字符串（3,000/3,000）→ 前端病害类型筛选、字典联表都拿不到值
    image_url  全为空字符串（3,000/3,000）→ 病害详情弹框、路段图片轮播没有图
    管理单位   没有表、没有字段      → 路段列表缺「管理单位」列

本脚本做的事（**幂等，可重复执行**）：
    1. 建 `segment_org` 表（+ 确保 `pavement_quality` 存在）
    2. `risk_type`：由 `children_risk_type` 经 `disease_map` 反推补齐
       （主路径 disease_map 别名 → 精确名表 → cause_dict 形态兜底；补不到的**保留原样**并统计）
       同时把反推出的码写进 `bvr_risk_type_map`，让既有接口的类型联表能取到名称
    3. `image_url`：按 `risk_id` 的**确定性哈希**分配 12 张本地占位图
       （`/cockpit-mock/distress-01.jpg` … `distress-12.jpg`；同名永远同图，可重复执行）
       ★ 图片文件本身不生成 —— 需把 12 张占位图放到 `frontend/public/cockpit-mock/`
    4. `segment_org`：6 条卡塔尔道路 → 管理单位（Ashghal 占位 + 分区名 + org_code）
       结构对齐将来真实来源（BVR `org_code`），接真实数据按 (tenant_code, road_name) 覆盖即可

用法：
    python scripts/build_cockpit_mock.py --dry-run          # 只统计将要修改的行数，不写库
    python scripts/build_cockpit_mock.py                    # 正式补齐（默认租户 qa-demo）
    python scripts/build_cockpit_mock.py --tenant qa-demo --skip-quality
"""
import argparse
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

from app import db                                  # noqa: E402
from app.services import cockpit_store as CK        # noqa: E402
from app.services import pavement_quality as pQ     # noqa: E402

DEFAULT_TENANT = "qa-demo"

#: 占位图数量与 URL 前缀（前端需放 12 张图到 frontend/public/cockpit-mock/）
IMAGE_COUNT = 12
IMAGE_URL_TMPL = "/cockpit-mock/distress-{idx:02d}.jpg"

#: 6 条卡塔尔演示道路 → 管理单位（Ashghal 占位；org_code 结构对齐 BVR org_code）
SEGMENT_ORG_MOCK = [
    # road_name, org_name, org_code, region
    ("Doha Corniche", "Ashghal – Public Works Authority", "QA-ASH-001",
     "Doha Municipality / Zone 4 (Al Corniche)"),
    ("Salwa Road", "Ashghal – Public Works Authority", "QA-ASH-001",
     "Al Rayyan Municipality / Zone 55 (Salwa)"),
    ("Al Rayyan Rd", "Ashghal – Public Works Authority", "QA-ASH-001",
     "Al Rayyan Municipality / Zone 52 (Al Rayyan)"),
    ("Lusail Expressway", "Ashghal – Public Works Authority", "QA-ASH-001",
     "Al Daayen Municipality / Zone 69 (Lusail)"),
    ("Industrial Area Rd", "Ashghal – Public Works Authority", "QA-ASH-001",
     "Doha Municipality / Zone 57 (Industrial Area)"),
    ("Al Wakrah Rd", "Ashghal – Public Works Authority", "QA-ASH-001",
     "Al Wakrah Municipality / Zone 90 (Al Wakrah)"),
]

def _ph() -> str:
    return "%s" if db.is_pg() else "?"


def _cur():
    conn = db.get_conn()
    return conn, db.dict_cursor(conn)


def _resolve_with_path(name: str) -> tuple:
    """反推 risk_type 并给出命中路径（用于统计，说明值是怎么来的）"""
    from app.services import cause_dict
    from app.services import disease_map
    raw = str(name or "").strip()
    if not raw:
        return None, "", "unresolved"
    if raw in pQ.EXTRA_DISEASES:
        code, std = pQ.EXTRA_DISEASES[raw]
        return code, std, "exact"
    code, std = disease_map.normalize_disease(raw)
    if code:
        return code, (std or code), "disease_map"
    morph = cause_dict.morph_of(raw)
    if morph:
        c2, s2 = pQ.resolve_disease_code(raw)
        return c2, s2, "morph"
    return None, "", "unresolved"


def _image_for(risk_id: str) -> str:
    """risk_id → 确定性占位图 URL（md5 取模，同名永远同图）"""
    h = hashlib.md5(str(risk_id).encode("utf-8")).hexdigest()
    idx = (int(h[:8], 16) % IMAGE_COUNT) + 1
    return IMAGE_URL_TMPL.format(idx=idx)


def _fill_stats(tenant: str) -> dict:
    conn, cur = _cur()
    try:
        ph = _ph()
        cur.execute(f"""SELECT count(*) AS n,
                        count(*) FILTER (WHERE risk_type IS NULL OR risk_type = '') AS rt_empty,
                        count(*) FILTER (WHERE image_url IS NULL OR image_url = '') AS img_empty
                        FROM patrol_risk_point WHERE tenant_code = {ph}""", (tenant,))
        r = dict(cur.fetchone())
        return {"rows": int(r["n"] or 0), "risk_type_empty": int(r["rt_empty"] or 0),
                "image_url_empty": int(r["img_empty"] or 0)}
    finally:
        conn.close()


def plan_changes(tenant: str) -> dict:
    """只读：统计将要修改的行数 + 反推命中路径分布（不写库）"""
    conn, cur = _cur()
    try:
        ph = _ph()
        cur.execute(f"""SELECT children_risk_type AS name, count(*) AS n
                        FROM patrol_risk_point
                        WHERE tenant_code = {ph} AND (risk_type IS NULL OR risk_type = '')
                        GROUP BY 1 ORDER BY 2 DESC""", (tenant,))
        groups = [dict(r) for r in cur.fetchall()]
        cur.execute(f"""SELECT risk_id FROM patrol_risk_point
                        WHERE tenant_code = {ph} AND (image_url IS NULL OR image_url = '')""",
                    (tenant,))
        img_ids = [str(r["risk_id"]) for r in cur.fetchall()]
        cur.execute(f"SELECT count(*) AS n FROM segment_org WHERE tenant_code = {ph}", (tenant,))
        org_rows = int(dict(cur.fetchone())["n"] or 0)
    finally:
        conn.close()

    by_path = {"exact": [], "disease_map": [], "morph": [], "unresolved": []}
    code_rows = {}
    for g in groups:
        code, std, path = _resolve_with_path(g["name"])
        by_path[path].append({"name": g["name"], "count": int(g["n"]),
                              "code": code, "std_name": std})
        if code:
            code_rows.setdefault(code, {"code": code, "std_name": std, "count": 0,
                                        "names": []})
            code_rows[code]["count"] += int(g["n"])
            code_rows[code]["names"].append(g["name"])
    return {
        "tenant_code": tenant,
        "risk_type_rows": sum(int(g["n"]) for g in groups),
        "risk_type_names": len(groups),
        "image_url_rows": len(img_ids),
        "segment_org_rows": org_rows,
        "by_path": by_path,
        "codes": sorted(code_rows.values(), key=lambda x: -x["count"]),
    }


def fill_risk_type(tenant: str) -> dict:
    """按 `children_risk_type` 反推 `risk_type`（只填空白行；补不到的保留原样并计数）"""
    conn, cur = _cur()
    ph = _ph()
    now_expr = "now()" if db.is_pg() else "datetime('now','localtime')"
    out = {"updated": 0, "names": 0, "unresolved_rows": 0}
    try:
        cur.execute(f"""SELECT children_risk_type AS name, count(*) AS n
                        FROM patrol_risk_point
                        WHERE tenant_code = {ph} AND (risk_type IS NULL OR risk_type = '')
                        GROUP BY 1""", (tenant,))
        groups = [dict(r) for r in cur.fetchall()]
        for g in groups:
            code, _std, path = _resolve_with_path(g["name"])
            if not code:
                out["unresolved_rows"] += int(g["n"])
                continue
            cur.execute(f"""UPDATE patrol_risk_point SET risk_type = {ph}, upd_time = {now_expr}
                            WHERE tenant_code = {ph}
                              AND (risk_type IS NULL OR risk_type = '')
                              AND children_risk_type = {ph}""", (code, tenant, g["name"]))
            out["updated"] += int(cur.rowcount or 0)
            out["names"] += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return out


def fill_images(tenant: str) -> dict:
    conn, cur = _cur()
    ph = _ph()
    try:
        cur.execute(f"""SELECT risk_id FROM patrol_risk_point
                        WHERE tenant_code = {ph} AND (image_url IS NULL OR image_url = '')""",
                    (tenant,))
        ids = [str(r["risk_id"]) for r in cur.fetchall()]
        rows = [(_image_for(i), tenant, i) for i in ids]
        if rows:
            if db.is_pg():
                from psycopg2.extras import execute_values
                execute_values(cur,
                               f"UPDATE patrol_risk_point AS p SET image_url = v.url, upd_time = now() "
                               f"FROM (VALUES %s) AS v(url, tenant_code, risk_id) "
                               f"WHERE p.tenant_code = v.tenant_code AND p.risk_id = v.risk_id",
                               rows, template="(%s,%s,%s)", page_size=1000)
            else:
                cur.executemany("UPDATE patrol_risk_point SET image_url = ?, upd_time = now() "
                                "WHERE tenant_code = ? AND risk_id = ?", rows)
                conn.commit()
        return {"updated": len(rows)}
    finally:
        conn.close()


def fill_segment_org(tenant: str) -> dict:
    CK.ensure_schema()
    conn, cur = _cur()
    ph = _ph()
    n = 0
    try:
        for road, org, code, region in SEGMENT_ORG_MOCK:
            if db.is_pg():
                cur.execute(f"""INSERT INTO segment_org
                                (tenant_code, road_name, org_name, org_code, region, data_source)
                                VALUES ({ph},{ph},{ph},{ph},{ph},'mock')
                                ON CONFLICT (tenant_code, road_name) DO UPDATE SET
                                  org_name = EXCLUDED.org_name, org_code = EXCLUDED.org_code,
                                  region = EXCLUDED.region""", (tenant, road, org, code, region))
            else:
                cur.execute(f"""INSERT INTO segment_org
                                (tenant_code, road_name, org_name, org_code, region, data_source)
                                VALUES ({ph},{ph},{ph},{ph},{ph},'mock')
                                ON CONFLICT (tenant_code, road_name) DO UPDATE SET
                                  org_name = excluded.org_name, org_code = excluded.org_code,
                                  region = excluded.region""", (tenant, road, org, code, region))
            n += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return {"rows": n}


def fill_type_map(tenant: str) -> dict:
    """把反推出的病害码写进 bvr_risk_type_map，让既有接口的类型联表可读（幂等：已存在跳过）"""
    from app.services import patrol_store
    try:
        patrol_store.ensure_schema()
    except Exception:  # noqa: BLE001
        pass
    conn, cur = _cur()
    ph = _ph()
    n = 0
    try:
        cur.execute(f"""SELECT DISTINCT risk_type FROM patrol_risk_point
                        WHERE tenant_code = {ph} AND risk_type IS NOT NULL AND risk_type <> ''""",
                    (tenant,))
        codes = [str(r["risk_type"]) for r in cur.fetchall()]
        if not codes:
            return {"rows": 0}
        cur.execute(f"""SELECT DISTINCT children_risk_type AS name FROM patrol_risk_point
                        WHERE tenant_code = {ph}""", (tenant,))
        std = {}
        for r in cur.fetchall():
            _code, sname, _path = _resolve_with_path(r["name"])
            if _code:
                std[_code] = sname or _code
        for c in codes:
            std.setdefault(c, pQ.resolve_disease_code(c)[1] or c)
        for c in codes:
            name = std.get(c, c)
            sql = ("""INSERT INTO bvr_risk_type_map
                      (risk_type, risk_type_name, disease_code, disease_name,
                       confidence, source, remark)
                      VALUES ({ph},{ph},{ph},{ph},0.50,'cockpit_mock',
                              '大屏演示：由 children_risk_type 反推')
                      ON CONFLICT (risk_type) DO NOTHING""").format(ph=_ph())
            cur.execute(sql, (c, name, c, name))
            n += 1
        if not db.is_pg():
            conn.commit()
    finally:
        conn.close()
    return {"rows": n}


def main() -> int:
    ap = argparse.ArgumentParser(description="卡塔尔大屏演示数据补齐（mock，幂等）")
    ap.add_argument("--tenant", default=DEFAULT_TENANT, help="租户 code（默认 qa-demo）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将要修改的行数，不写库")
    ap.add_argument("--skip-quality", action="store_true", help="不顺便推算 pavement_quality")
    args = ap.parse_args()
    tenant = args.tenant

    print("=" * 78)
    print(f"卡塔尔大屏演示数据补齐  tenant={tenant}  dry_run={args.dry_run}")
    print("=" * 78)

    # 幂等建表（segment_org / pavement_quality）—— dry-run 也建，否则无法统计 segment_org 现状
    CK.ensure_schema()
    print("[建表] segment_org / pavement_quality 就绪（幂等，已存在则跳过）")

    before = _fill_stats(tenant)
    print(f"[现状] 行数={before['rows']}  risk_type 空={before['risk_type_empty']}  "
          f"image_url 空={before['image_url_empty']}")

    plan = plan_changes(tenant)
    print(f"[计划] 将补齐 risk_type {plan['risk_type_rows']} 行（{plan['risk_type_names']} 种病害名）")
    for path in ("exact", "disease_map", "morph", "unresolved"):
        items = plan["by_path"][path]
        n = sum(i["count"] for i in items)
        print(f"       命中路径 {path:<12} 名称 {len(items):>2} 种 / 点位 {n:>5} 行")
        for i in items:
            print(f"         - {i['name']} → {i['code'] or '(补不到，保留原样)'}  [{i['count']} 行]")
    print(f"[计划] 将补齐 image_url {plan['image_url_rows']} 行（12 张占位图，确定性哈希分配）")
    print(f"[计划] segment_org：现有 {plan['segment_org_rows']} 行 → 目标 {len(SEGMENT_ORG_MOCK)} 行（6 条路）")

    if args.dry_run:
        print("\n[DRY-RUN] 未写库。去掉 --dry-run 即正式执行。")
        return 0

    r1 = fill_risk_type(tenant)
    print(f"\n[执行] risk_type：更新 {r1['updated']} 行 / {r1['names']} 种名称；"
          f"补不到 {r1['unresolved_rows']} 行（保留原样）")
    r2 = fill_images(tenant)
    print(f"[执行] image_url：更新 {r2['updated']} 行")
    r3 = fill_segment_org(tenant)
    print(f"[执行] segment_org：写入 {r3['rows']} 行")
    r4 = fill_type_map(tenant)
    print(f"[执行] bvr_risk_type_map：写入 {r4['rows']} 行（已存在的跳过）")

    if not args.skip_quality:
        try:
            q = pQ.compute_for_tenant(tenant)
            print(f"[执行] pavement_quality：{q['roads']} 条路 / {q['rows']} 行 "
                  f"(model_version={q['model_version']}, data_source={q['data_source']})")
        except Exception as e:  # noqa: BLE001
            print(f"[警告] pavement_quality 推算失败（不影响其它补齐）：{type(e).__name__}: {e}")

    after = _fill_stats(tenant)
    print("\n" + "=" * 78)
    print(f"[复核] risk_type 填充率：{before['rows'] - before['risk_type_empty']}/{before['rows']}"
          f" → {after['rows'] - after['risk_type_empty']}/{after['rows']}")
    print(f"[复核] image_url 填充率：{before['rows'] - before['image_url_empty']}/{before['rows']}"
          f" → {after['rows'] - after['image_url_empty']}/{after['rows']}")
    conn, cur = _cur()
    try:
        cur.execute(f"SELECT count(*) AS n FROM segment_org WHERE tenant_code = {_ph()}", (tenant,))
        print(f"[复核] segment_org 行数：{int(dict(cur.fetchone())['n'] or 0)}")
    finally:
        conn.close()
    print("=" * 78)
    print("提醒：图片文件需放到 frontend/public/cockpit-mock/distress-01.jpg ~ distress-12.jpg（本脚本不生成图片）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
