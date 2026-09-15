# -*- coding: utf-8 -*-
"""BVR 侧"养护/维修/工单"数据探查（只读）——用于判定能否做实"养护排除法归因"。

背景：病害成因分析提示词第 3.5 节要求用养护数据区分「新发 / 修补失效 / 接缝问题 / 漏治」，
      所以必须确认 BVR 库里到底有没有养护（维修）记录，以及字段能否对上
      （桩号范围 + 施工日期 + 处治方式）。

用法（凭据只走环境变量，不写进代码/文档/仓库）：
    cd services/maintain-saas
    $env:BVR_DB_URL='postgresql://用户:密码@121.5.114.184:5432/bvr'
    python scripts/bvr_maintenance_probe.py
    python scripts/bvr_maintenance_probe.py --sample 3      # 每张有数据的表取 3 行样本

权限：只读会话（app/services/bvr.py 强制 readonly + SELECT 白名单），不做任何写操作。
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app import config                      # noqa: E402
from app.services import bvr                # noqa: E402

# 养护/维修/工单/计划 相关关键词（表名匹配，大小写不敏感）
KEYWORDS = ("repair", "maintenance", "maintain", "plan", "order", "work", "task",
            "daily", "check", "gz", "wx", "advice", "record")

# 字段名线索：桩号 / 时间 / 处治方式
COL_HINTS = {
    "桩号": ("stake", "stake_no", "start_stake", "end_stake", "mile", "mileage", "桩", "k_"),
    "时间": ("time", "date", "day", "crt", "create", "upd", "ts"),
    "处治方式": ("type", "method", "way", "dispose", "treatment", "content", "remark"),
    "路段": ("road", "road_name", "route", "line"),
    "机构": ("org", "org_code", "tenant"),
}


def q(sql, params=None, limit=5000):
    return bvr.query(sql, params or (), limit=limit)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=0, help="每张有数据的表打印几行样本（默认 0=不打印）")
    ap.add_argument("--org", default="", help="只看某个 org_code（默认全部）")
    a = ap.parse_args()

    if not config.BVR_DB_URL:
        print("[ERROR] 未配置 BVR_DB_URL 环境变量，无法连接（凭据不要写进仓库）")
        return 2

    print("=" * 96)
    print("① 全库表清单（按行数排序；n_live_tup 为统计值，关键表会再精确 count 一次）")
    print("=" * 96)
    rows = q("""
        select relname as table_name, n_live_tup as rows
        from pg_stat_user_tables
        where schemaname = 'public'
        order by n_live_tup desc, relname
    """)
    total = len(rows)
    nonempty = [r for r in rows if int(r["rows"] or 0) > 0]
    print(f"  public schema 表数: {total}；统计行数 >0 的表: {len(nonempty)}")
    for r in nonempty[:25]:
        print(f"    {r['table_name']:<52} {int(r['rows'] or 0):>12,}")

    print()
    print("=" * 96)
    print("② 与「养护 / 维修 / 工单 / 计划」相关的表（含空表）")
    print("=" * 96)
    cands = [r["table_name"] for r in rows
             if any(k in str(r["table_name"]).lower() for k in KEYWORDS)]
    if not cands:
        print("  （无匹配表名）")
    for t in sorted(cands):
        stat = next((int(r["rows"] or 0) for r in rows if r["table_name"] == t), 0)
        # 关键表用精确 count（统计值可能是 0 但实际有数据，或反之）
        try:
            exact = q(f"select count(*) as n from public.{t}")[0]["n"]
        except Exception as e:  # noqa: BLE001
            exact = f"count 失败: {type(e).__name__}"
        flag = "空表" if (isinstance(exact, int) and exact == 0) else "有数据"
        print(f"  {t:<52} 统计={stat:>10,}  精确={exact}  -> {flag}")

    print()
    print("=" * 96)
    print("③ 重点表的字段（桩号 / 时间 / 处治方式 是否具备）")
    print("=" * 96)
    focus = [t for t in cands if any(k in t.lower() for k in
             ("repair", "maintenance", "maintain", "plan", "order", "work", "task", "daily", "check"))]
    for t in sorted(focus):
        try:
            cols = q("""
                select column_name, data_type
                from information_schema.columns
                where table_schema = 'public' and table_name = %s
                order by ordinal_position
            """, (t,))
        except Exception as e:  # noqa: BLE001
            print(f"  {t}: 取字段失败 {type(e).__name__}: {e}")
            continue
        names = [c["column_name"] for c in cols]
        print(f"  {t}（{len(names)} 列）")
        for label, hints in COL_HINTS.items():
            hit = [n for n in names if any(h in n.lower() for h in hints)]
            mark = "✓" if hit else "✗"
            print(f"      {mark} {label:<6}: {', '.join(hit) if hit else '（无）'}")

    print()
    print("=" * 96)
    print("④ 结论提示")
    print("=" * 96)
    empty_repair = [t for t in cands
                    if any(k in t.lower() for k in ("repair", "maintenance", "maintain"))
                    and next((int(r["rows"] or 0) for r in rows if r["table_name"] == t), 0) == 0]
    if empty_repair:
        print("  ⚠ 以下养护/维修相关表在统计口径下为空（结构在、无记录）：" + ", ".join(empty_repair))
        print("     → 提示词 §3.5 的「修补失效判定」缺少真实养护记录支撑，只能靠")
        print("       patrol_risk_point.dispose_type（本地覆盖率约 14%）与坑槽日报近似。")
    else:
        print("  ✓ 存在养护/维修数据表，可进一步做「新发 / 修补失效」分层（继续看 ③ 的字段是否齐全）。")

    if a.sample > 0:
        print()
        print("=" * 96)
        print(f"⑤ 样本（每张有数据的候选表取 {a.sample} 行，字段值截断到 60 字）")
        print("=" * 96)
        for t in sorted(cands):
            exact = next((int(r["rows"] or 0) for r in rows if r["table_name"] == t), 0)
            if exact <= 0:
                continue
            try:
                s = q(f"select * from public.{t} limit {int(a.sample)}")
            except Exception as e:  # noqa: BLE001
                print(f"  {t}: 取样失败 {type(e).__name__}")
                continue
            print(f"  ── {t}")
            for r in s:
                kv = ", ".join(f"{k}={str(v)[:60]}" for k, v in list(r.items())[:12])
                print(f"     {kv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
