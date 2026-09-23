# -*- coding: utf-8 -*-
"""成因分析「单点模式」单测（第 2 条）：口径、id 形式、**跨租户隔离**。

    cd services/maintain-saas && python -m pytest tests/test_cause_risk_unit.py -q

设计取舍
--------
· 租户隔离是红线，所以这里**真的过一遍 SQL**：用一个临时 SQLite 库 + 桩 db
  （只替换 `cause_features.db` 的连接工厂，不改业务代码）建两张表并插入两个租户的点位，
  断言"跨租户传同一个 risk_id 一定查不到"。这样既不依赖运行中的 PG，也不把
  DB_URL 指向生产库（单测绝不连 PG/Qdrant/LLM）。
· 端到端 404 的证据在 `local/backup/verify_cause_risk.py`（真实 HTTP），
  本文件负责把"隔离"这条逻辑钉死在单测里。
"""
import sqlite3
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.services import cause_features as cf  # noqa: E402

TEN_A, TEN_B = "qa-demo", "hneg"
RID_A, RID_B = "R-A-0001", "R-B-0001"
ROAD, STAKE = "Al Rayyan Rd", "K400"

DDL = [
    """CREATE TABLE patrol_risk_point (
           risk_id TEXT, tenant_code TEXT, road_name TEXT, stake TEXT, risk_time TEXT,
           dispose_type TEXT, longitude REAL, latitude REAL, risk_level INTEGER,
           children_risk_type TEXT, risk_type TEXT)""",
    """CREATE TABLE bvr_risk_type_map (risk_type TEXT, disease_name TEXT, risk_type_name TEXT)""",
]


class _StubDB:
    """只提供 cause_features 用到的三个接口（连接/游标/后端判断）。

    注意：`get_conn()` 必须像 app.db 一样**每次返回新连接**——业务代码在 finally 里
    会 close 它；共用一条连接会立刻被关掉（这正是 sqlite 与 PG 语义一致的地方）。
    """

    def __init__(self, path):
        self.path = path

    def get_conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def dict_cursor(self, conn):
        return conn.cursor()

    def is_pg(self):
        return False


def _row(rid, tenant, stake, day, dtype="T-1", level=2, lat=25.2, lon=51.4, dispose=""):
    """(risk_id, tenant, road, stake, risk_time, dispose, lon, lat, level, children, risk_type)"""
    return (rid, tenant, ROAD, stake, day, dispose, lon, lat, level, dtype, "RT-1")


class TestRiskUnit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.mkdtemp(prefix="cause_risk_")
        cls._path = str(Path(cls._tmp) / "risk.db")
        conn = sqlite3.connect(cls._path)
        conn.row_factory = sqlite3.Row
        for ddl in DDL:
            conn.execute(ddl)
        # 字典映射：children_risk_type(T-1/T-2) → 病害名（join 口径与线上一致）
        conn.execute("INSERT INTO bvr_risk_type_map VALUES ('T-1','坑槽','坑槽')")
        conn.execute("INSERT INTO bvr_risk_type_map VALUES ('T-2','沉陷','沉陷')")
        rows = [
            _row(RID_A, TEN_A, "K400", "2025-03-01"),
            _row("R-A-0002", TEN_A, "K400", "2025-03-05"),
            _row("R-A-0003", TEN_A, "K400", "2025-03-09", dispose="局部挖补"),
            _row("R-A-0004", TEN_A, "K400", "2025-03-12", dtype="T-2"),
            _row(RID_B, TEN_B, "K400", "2025-03-02"),          # 另一个租户的**同名桩号**
        ]
        conn.executemany("INSERT INTO patrol_risk_point VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        conn.commit()
        conn.close()
        cls._real_db = cf.db
        cf.db = _StubDB(cls._path)     # 只替换连接工厂，业务代码不动

    @classmethod
    def tearDownClass(cls):
        cf.db = cls._real_db

    # ---------------- 租户隔离（红线） ----------------

    def test_find_risk_point_scoped_by_tenant_sql(self):
        """SQL 同时限定 tenant_code 与 risk_id：本租户查得到"""
        p = cf.find_risk_point(TEN_A, RID_A)
        self.assertIsNotNone(p)
        self.assertEqual(p["risk_id"], RID_A)
        self.assertEqual(p["road_name"], ROAD)
        self.assertEqual(p["day"], date(2025, 3, 1))

    def test_find_risk_point_cross_tenant_returns_none(self):
        """★ 跨租户传入别的租户的 risk_id → 查不到（绝不读到别人的病害）"""
        self.assertIsNone(cf.find_risk_point(TEN_B, RID_A))
        self.assertIsNone(cf.find_risk_point(TEN_A, RID_B))
        self.assertIsNone(cf.find_risk_point(TEN_A, "不存在的id"))
        self.assertIsNone(cf.find_risk_point(TEN_A, ""))

    def test_build_risk_segment_cross_tenant_raises(self):
        """★ 跨租户构造单点分析单元 → LookupError（接口层映射为 404）"""
        with self.assertRaises(LookupError):
            cf.build_risk_segment(TEN_B, RID_A)
        with self.assertRaises(LookupError):
            cf.build_risk_segment(TEN_A, RID_B)

    def test_load_points_is_tenant_scoped(self):
        ids = {p["risk_id"] for p in cf.load_points(TEN_A)}
        self.assertIn(RID_A, ids)
        self.assertNotIn(RID_B, ids)

    # ---------------- 单点模式的口径与 id 形式 ----------------

    def test_risk_segment_id_form_and_context(self):
        seg, target = cf.build_risk_segment(TEN_A, RID_A)
        self.assertEqual(seg["segment_id"], f"{ROAD}|{STAKE}|risk:{RID_A}")
        self.assertEqual(seg["context_segment_id"], f"{ROAD}|{STAKE}")
        self.assertEqual(seg["analysis_unit"], "risk")
        self.assertEqual(target["risk_id"], RID_A)
        # 上下文是**整个区段**（4 个点），不是只有目标点
        self.assertEqual(seg["points"], 4)

    def test_risk_id_helpers(self):
        sid = cf.risk_segment_id(ROAD, STAKE, RID_A)
        self.assertTrue(cf.is_risk_segment_id(sid))
        self.assertFalse(cf.is_risk_segment_id(f"{ROAD}|{STAKE}"))
        self.assertEqual(cf.risk_id_of(sid), RID_A)
        self.assertEqual(cf.risk_id_of(f"{ROAD}|{STAKE}"), "")

    def test_risk_unit_does_not_collide_with_segment_unit(self):
        """单点 id 与区段 id 必须可区分 → 落库时不会互相覆盖"""
        seg, _t = cf.build_risk_segment(TEN_A, RID_A)
        seg_ids = {s["segment_id"] for s in cf.aggregate_segments(cf.load_points(TEN_A), min_points=1)}
        self.assertIn(f"{ROAD}|{STAKE}", seg_ids)
        self.assertNotIn(seg["segment_id"], seg_ids)

    def test_risk_context_facts(self):
        seg, target = cf.build_risk_segment(TEN_A, RID_A)
        pts = cf.load_points(TEN_A)
        rc = cf.risk_context([p for p in pts if p["scope"] == "road"] or pts, target,
                             seg["context_segment_id"])
        self.assertEqual(rc["risk_id"], RID_A)
        self.assertEqual(rc["day"], "2025-03-01")
        self.assertEqual(rc["rank_in_context"], 1)
        self.assertEqual(rc["context_points"], 4)
        self.assertEqual(rc["same_morph_in_context"], 3)     # 3 坑槽 + 1 沉陷
        self.assertEqual(rc["same_morph_share"], 0.75)
        self.assertGreaterEqual(rc["nearest_patch_m"], -1.0)  # 有坐标 → 真实距离或 -1（无痕迹）

    def test_risk_label_text(self):
        self.assertEqual(cf.risk_label(STAKE), f"单条病害（含所属区段 {STAKE} 上下文）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
