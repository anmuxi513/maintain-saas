# -*- coding: utf-8 -*-
"""巡查（BVR）数据同步 CLI（幂等，本轮手动执行；定时任务不注册）。

用法（在 services/maintain-saas 目录下）：
  python scripts/sync_patrol_data.py --init                 # 建表 + 字典种子化
  python scripts/sync_patrol_data.py --tenant hneg          # 同步某租户巡查数据
  python scripts/sync_patrol_data.py --tenant hneg --batch 20260914demo
  python scripts/sync_patrol_data.py --stats                # 查看各表行数
  python scripts/sync_patrol_data.py --rollback <batch_no>  # 按批次回滚

环境变量：
  DB_URL            我方库（默认 dev）
  BVR_DB_URL        外部 BVR 库（只读，用于坑槽日报/趋势/巡查任务）
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db                       # noqa: E402
from app.services import patrol_store    # noqa: E402


def cmd_stats(tenant: str | None = None):
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        out = {}
        for t in ("bvr_risk_type_map", "bvr_dict", "patrol_risk_point", "patrol_pothole_daily",
                  "patrol_risk_daily", "patrol_check_task", "patrol_advice_log"):
            if tenant and t.startswith("patrol_"):
                cur.execute(f"select count(*) as n from {t} where tenant_code = %s"
                            if db.is_pg() else f"select count(*) as n from {t} where tenant_code = ?",
                            (tenant,))
            else:
                cur.execute(f"select count(*) as n from {t}")
            row = cur.fetchone()
            out[t] = int((dict(row) if row else {}).get("n", 0))
        return out
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser(description="巡查（BVR）数据同步")
    ap.add_argument("--init", action="store_true", help="建表 + 字典种子化")
    ap.add_argument("--tenant", help="租户编码（如 hneg）")
    ap.add_argument("--org", help="来源机构码（默认与租户编码相同）")
    ap.add_argument("--batch", help="自定义批次号（默认时间戳）")
    ap.add_argument("--stats", action="store_true", help="查看各表行数")
    ap.add_argument("--rollback", metavar="BATCH", help="按批次回滚")
    a = ap.parse_args()

    db.init_db()
    if a.init or a.tenant:
        print(json.dumps(patrol_store.ensure_schema(), ensure_ascii=False))
    if a.tenant:
        res = patrol_store.sync_tenant(a.tenant, batch_no=a.batch, src_org=a.org)
        print(json.dumps(res, ensure_ascii=False, indent=2, default=str))
    if a.stats or a.tenant:
        print(json.dumps(cmd_stats(a.tenant), ensure_ascii=False))
    if a.rollback:
        print(json.dumps(patrol_store.rollback_batch(a.rollback), ensure_ascii=False))
    if not any([a.init, a.tenant, a.stats, a.rollback]):
        ap.print_help()


if __name__ == "__main__":
    main()
