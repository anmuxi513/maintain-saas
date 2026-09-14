# -*- coding: utf-8 -*-
"""细目清单 → 外部 BVR 库（bvr_ai schema）同步 CLI。

用法（在 services/maintain-saas 目录下）：
  # 0) 只读自检（不写）
  python scripts/sync_price_to_bvr.py --ping
  # 1) 幂等建结构（schema + 3 张表 + 索引，只动 bvr_ai）
  python scripts/sync_price_to_bvr.py --init
  # 2) 可写自检（插一条测试数据→读回→删除，验证权限与事务）
  python scripts/sync_price_to_bvr.py --write-test
  # 3) 全量同步（幂等，可重复执行）
  python scripts/sync_price_to_bvr.py --sync [--list-id 1] [--batch 20260914xxxx]
  # 4) 对账（来源库 vs 对方库：行数/分组/抽样单价）
  python scripts/sync_price_to_bvr.py --verify
  # 5) 按批次回滚（仅测试批次/误同步时用）
  python scripts/sync_price_to_bvr.py --rollback <batch_no>

环境变量：
  DB_URL             我方来源库（默认 dev；同步生产数据时改成生产 DSN）
  BVR_DB_URL         外部库连接串（只读自检用）
  BVR_WRITE_DB_URL   外部库写连接串（缺省回退 BVR_DB_URL）
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import bvr          # noqa: E402
from app.services import bvr_sync     # noqa: E402


def cmd_ping():
    print(json.dumps(bvr.ping(), ensure_ascii=False, indent=2))


def cmd_init():
    print(json.dumps(bvr_sync.init_schema(), ensure_ascii=False, indent=2))


def cmd_write_test():
    """在 bvr_ai 里插一条测试数据→读回→删除（验证可写；不触碰其它 schema）"""
    conn = bvr_sync.get_write_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"INSERT INTO {bvr_sync.SCHEMA}.bvr_t_price_list"
                    " (id, tenant_code, org_code, list_name, is_public, crt_user)"
                    " VALUES (-1, '__write_test__', 'test', '可写自检', 0, %s)"
                    " ON CONFLICT (id) DO UPDATE SET list_name = EXCLUDED.list_name",
                    (bvr_sync.CRT_USER,))
        cur.execute(f"SELECT list_name FROM {bvr_sync.SCHEMA}.bvr_t_price_list WHERE id = -1")
        got = cur.fetchone()[0]
        cur.execute(f"DELETE FROM {bvr_sync.SCHEMA}.bvr_t_price_list WHERE id = -1")
        conn.commit()
        print(json.dumps({"write_ok": True, "read_back": got, "cleaned": True}, ensure_ascii=False))
    except Exception as e:
        conn.rollback()
        print(json.dumps({"write_ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        raise SystemExit(1)
    finally:
        conn.close()


def cmd_sync(list_ids, batch):
    print(json.dumps(bvr_sync.sync(list_ids=list_ids, batch_no=batch),
                     ensure_ascii=False, indent=2, default=str))


def cmd_verify():
    rep = bvr_sync.verify()
    print(json.dumps(rep, ensure_ascii=False, indent=2, default=str))
    raise SystemExit(0 if rep["matched"] else 1)


def cmd_rollback(batch):
    print(json.dumps(bvr_sync.rollback_batch(batch), ensure_ascii=False, indent=2, default=str))


def main():
    ap = argparse.ArgumentParser(description="细目清单 → 外部 BVR 库同步")
    ap.add_argument("--ping", action="store_true", help="只读连通性自检")
    ap.add_argument("--init", action="store_true", help="幂等建 bvr_ai 结构")
    ap.add_argument("--write-test", action="store_true", help="外部库可写自检")
    ap.add_argument("--sync", action="store_true", help="全量同步")
    ap.add_argument("--verify", action="store_true", help="对账（来源库 vs 对方库）")
    ap.add_argument("--rollback", metavar="BATCH", help="按批次回滚")
    ap.add_argument("--list-id", type=int, action="append", help="只同步指定清单（可重复）")
    ap.add_argument("--batch", help="自定义批次号（默认时间戳）")
    a = ap.parse_args()

    if a.ping:
        cmd_ping()
    if a.init:
        cmd_init()
    if a.write_test:
        cmd_write_test()
    if a.sync:
        cmd_sync(a.list_id, a.batch)
    if a.verify:
        cmd_verify()
    if a.rollback:
        cmd_rollback(a.rollback)
    if not any([a.ping, a.init, a.write_test, a.sync, a.verify, a.rollback]):
        ap.print_help()


if __name__ == "__main__":
    main()
