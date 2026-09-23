# -*- coding: utf-8 -*-
"""cockpit_store 聚合层单测（临时 SQLite 自包含，不依赖 dev 库）

    cd services/maintain-saas && python -m pytest tests/test_cockpit_store.py -q

覆盖：overview / segments（管理单位·长度·未修复数·PCI）、segment_detail（图片序列 + PQI·PCI·RQI）、
      diseases（过滤 + 未修复优先）、disease_detail、stake_curve（含经纬度）、heat（0~1 归一）、
      segment/plans（切片数 = ceil(长度/100)）、slice（3 年衰减）、disease/prediction（三组曲线）。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

_TMP_DB = Path(tempfile.mkdtemp(prefix="cockpit_store_test_")) / "test.db"
os.environ.setdefault("DB_URL", f"sqlite:///{_TMP_DB}")
os.environ.setdefault("PRICE_SOURCE", "auto")

from app import db                                  # noqa: E402
from app.services import cockpit_store as ck        # noqa: E402
from app.services import patrol_store               # noqa: E402

DB_TESTS = unittest.skipIf(db.is_pg(), "需要临时 SQLite（当前 DB_URL 指向 PG，跳过写库用例）")

TENANT = "cockpit_unit_test"
DISEASES = ["坑槽", "横向裂缝", "车辙", "沉陷", "突发塌陷", "井周沉陷", "盐蚀酥松"]


def _seed():
    """造 2 条路 × 2 个桩号 × 20 个点位（含未修复/已修复、三档等级、经纬度、图片）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute("DELETE FROM patrol_risk_point WHERE tenant_code = ?", (TENANT,))
        cur.execute("DELETE FROM segment_org WHERE tenant_code = ?", (TENANT,))
        cur.execute("DELETE FROM pavement_quality WHERE tenant_code = ?", (TENANT,))
        n = 0
        for road, lat0, lon0 in (("Doha Corniche", 25.30, 51.52), ("Salwa Road", 25.22, 51.44)):
            for stake_i, stake in enumerate(("K200", "K400")):
                for i in range(20):
                    n += 1
                    level = (1, 2, 2, 3)[i % 4]
                    # 每条桩号一半未修复（dispose_type 空）
                    dispose = "" if i % 2 == 0 else "1"
                    cur.execute(
                        """INSERT INTO patrol_risk_point
                           (tenant_code, risk_id, risk_type, children_risk_type, risk_level,
                            road_name, stake, longitude, latitude, image_url, dispose_type,
                            risk_time, src)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'mock')""",
                        (TENANT, f"{TENANT}-{n}", "", DISEASES[i % len(DISEASES)], level,
                         road, stake, round(lon0 + i * 0.0005, 6), round(lat0 + i * 0.0005, 6),
                         f"/cockpit-mock/distress-{i % 12 + 1:02d}.jpg", dispose,
                         f"2026-09-{i % 18 + 1:02d} 09:00:00"))
        for road, org, code, region in (("Doha Corniche", "Ashghal", "QA-ASH-001", "Zone 4"),
                                        ("Salwa Road", "Ashghal", "QA-ASH-001", "Zone 55")):
            cur.execute("""INSERT INTO segment_org
                           (tenant_code, road_name, org_name, org_code, region, data_source)
                           VALUES (?,?,?,?,?,'mock')""", (TENANT, road, org, code, region))
        conn.commit()
        return n
    finally:
        conn.close()


@DB_TESTS
class TestCockpitStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        patrol_store.ensure_schema()
        ck.ensure_schema()
        cls.total = _seed()

    def test_01_overview(self):
        o = ck.overview(TENANT)
        self.assertEqual(o["disease_total"], self.total)
        self.assertEqual(o["segment_count"], 2)
        self.assertEqual(o["pending_total"] + o["repaired_total"], self.total)
        self.assertEqual(o["pending_total"], self.total // 2)
        self.assertIsNotNone(o["avg_pci"])
        self.assertEqual(o["by_level"][3], self.total // 4)
        self.assertIn("assumptions", o)
        self.assertEqual(o["model_version"], ck.pq.MODEL_VERSION)

    def test_02_segments(self):
        s = ck.segments(TENANT)
        self.assertEqual(s["count"], 2)
        roads = {x["segment_id"]: x for x in s["segments"]}
        self.assertEqual(set(roads), {"Doha Corniche", "Salwa Road"})
        for r in roads.values():
            self.assertEqual(r["org_name"], "Ashghal")          # 管理单位来自 segment_org
            self.assertEqual(r["stake_count"], 2)
            self.assertEqual(r["disease_count"], 40)
            self.assertEqual(r["pending_count"], 20)
            # K200 → K400 = 200 m = 0.2 km（相对百米桩口径）
            self.assertAlmostEqual(r["length_km"], 0.2, places=3)
            self.assertIsNotNone(r["pci"])
            self.assertIsNotNone(r["pqi"])
            self.assertEqual(r["data_source"], "derived")

    def test_03_segment_detail(self):
        d = ck.segment_detail(TENANT, "Doha Corniche")
        self.assertIsNotNone(d)
        self.assertEqual(d["segment_id"], "Doha Corniche")
        self.assertEqual(d["stake_start"], "K0+200")
        self.assertEqual(d["stake_end"], "K0+400")
        self.assertEqual(len(d["images"]), 40)
        # ★ 2026-09-20 口径变更：图片序列从「按 risk_time 升序」改为
        #   **按桩号（里程）升序 + 均匀抽样**，因为"沿桩号轨迹巡游"要求走完整条路；
        #   按时间排会让几十张同桩号照片挤在一起，巡游在一两个点上原地打转（实测过）。
        miles = [i["stake_m"] for i in d["images"]]
        self.assertTrue(all(m is not None for m in miles), "每帧都应带权威 stake_m")
        self.assertEqual(miles, sorted(miles), "图片序列按里程升序")
        # 抽样要覆盖整条路：首帧取最小里程、末帧取最大里程
        # （注意 `stake` 原始写法可能是 K200，而 stake_start 归一化成 K0+200，故只比里程不比字面）
        self.assertEqual(miles[0], min(miles), "首帧是最小里程（抽样覆盖起点）")
        self.assertEqual(miles[-1], max(miles), "末帧是最大里程（抽样覆盖终点）")
        self.assertGreater(len(set(miles)), 1, "序列应跨越多个桩号，而不是挤在一个点上")
        # 里程相同的帧之间仍然按时间升序（稳定）
        for a, b in zip(d["images"], d["images"][1:]):
            if a["stake_m"] == b["stake_m"]:
                self.assertLessEqual(a["risk_time"], b["risk_time"])
        self.assertIn("pci", d["quality"])
        self.assertIsNotNone(d["quality"]["pci"])
        self.assertIsNotNone(d["quality"]["pqi"])
        self.assertEqual(d["quality"]["data_source"], "derived")

    def test_04_segment_detail_unknown(self):
        self.assertIsNone(ck.segment_detail(TENANT, "不存在的路"))

    def test_05_diseases_filters(self):
        all_pts = ck.diseases(TENANT, limit=5000)
        self.assertEqual(all_pts["total"], self.total)
        pending = ck.diseases(TENANT, status="pending", limit=5000)
        self.assertEqual(pending["total"], self.total // 2)
        # 未修复优先：返回的前 N 条全部是 pending
        first = ck.diseases(TENANT, limit=10)["points"]
        self.assertTrue(all(p["status"] == "pending" for p in first))
        # 路段过滤
        one = ck.diseases(TENANT, segment_id="Salwa Road", limit=5000)
        self.assertEqual(one["total"], self.total // 2)
        # 等级过滤
        lv3 = ck.diseases(TENANT, level=3, limit=5000)
        self.assertEqual(lv3["total"], self.total // 4)
        # bbox 过滤
        box = ck.diseases(TENANT, bbox="51.0,25.0,51.6,25.4", limit=5000)
        self.assertGreater(box["total"], 0)
        self.assertLessEqual(box["total"], self.total)

    def test_06_disease_detail(self):
        rid = ck.diseases(TENANT, limit=1)["points"][0]["risk_id"]
        d = ck.disease_detail(TENANT, rid)
        self.assertIsNotNone(d)
        self.assertEqual(d["disease"]["risk_id"], rid)
        self.assertIn("segment_context", d)
        self.assertEqual(d["segment_context"]["org_name"], "Ashghal")
        self.assertIsNone(ck.disease_detail(TENANT, "不存在"))

    def test_07_stake_curve_has_geo(self):
        c = ck.stake_curve(TENANT)
        self.assertEqual(c["count"], 4)                       # 2 路 × 2 桩号
        for p in c["points"]:
            self.assertIsNotNone(p["lat"])
            self.assertIsNotNone(p["lon"])
            self.assertEqual(p["count"], 20)
        one = ck.stake_curve(TENANT, "Salwa Road")
        self.assertEqual(one["count"], 2)

    def test_08_heat_normalized(self):
        h = ck.heat(TENANT)
        self.assertEqual(h["count"], 2)
        heats = [r["heat"] for r in h["segments"]]
        self.assertAlmostEqual(max(heats), 1.0, places=4)
        for r in h["segments"]:
            self.assertGreaterEqual(r["heat"], 0.0)
            self.assertLessEqual(r["heat"], 1.0)
            self.assertIn(r["heat_level"], ("high", "medium", "low"))
            self.assertIsNotNone(r["lat"])

    def test_09_segment_plans_slice_count(self):
        p = ck.segment_plans(TENANT, "Doha Corniche")
        self.assertIsNotNone(p)
        self.assertEqual(p["slice_count"], 2)                 # ceil(0.2km / 100m) = 2
        self.assertEqual(len(p["slices"]), 2)
        for row in p["slices"]:
            self.assertEqual(set(row.keys()), {"slice_id", "plan_name", "amount"})
        self.assertGreater(p["amount_total"]["economic"], 0)
        self.assertGreaterEqual(p["amount_total"]["performance"], p["amount_total"]["economic"])
        per = ck.segment_plans(TENANT, "Doha Corniche", plan_class="performance")
        self.assertGreaterEqual(per["amount_total"]["performance"], per["amount_total"]["economic"])

    def test_10_slice_detail_with_three_year_decay(self):
        sid = ck.segment_plans(TENANT, "Doha Corniche")["slices"][0]["slice_id"]
        d = ck.slice_detail(TENANT, sid, horizon_months=36)
        self.assertIsNotNone(d)
        self.assertEqual(d["slice_id"], sid)
        self.assertIn("economic", d["plans"])
        self.assertIn("performance", d["plans"])
        self.assertGreater(d["n_points"], 0)
        for code in ("none", "economic", "performance"):
            pts = d["decay"]["curves"][code]["points"]
            self.assertEqual(len(pts), 37)                    # 36 个月 + t=0
            self.assertEqual(pts[0]["month"], 0)
        self.assertIn("assumptions", d["decay"])
        self.assertEqual(ck.slice_detail(TENANT, "非法id"), None)
        self.assertEqual(ck.slice_detail(TENANT, "Doha Corniche#9999"), None)

    def test_11_disease_prediction_three_curves(self):
        rid = ck.diseases(TENANT, limit=1)["points"][0]["risk_id"]
        p = ck.disease_prediction(TENANT, rid, months=12)
        self.assertIsNotNone(p)
        self.assertEqual(len(p["curves"]), 3)
        codes = [c["plan_code"] for c in p["curves"]]
        self.assertEqual(sorted(codes), ["economic", "none", "performance"])
        for c in p["curves"]:
            self.assertEqual(len(c["points"]), 13)
            self.assertIn("assumptions", c)
        self.assertIn("baseline", p)
        self.assertIsNotNone(p["baseline"]["pci"])

    def test_12_segment_trend_shape(self):
        t = ck.segment_trend(TENANT, "Doha Corniche", days=30)
        self.assertEqual(len(t["series"]), 30)
        self.assertEqual(t["to"], "2026-09-18")
        for row in t["series"]:
            self.assertEqual(set(row.keys()), {"date", "disease_count", "temp", "rain", "traffic"})
        self.assertEqual(sum(r["disease_count"] for r in t["series"]), 40)


if __name__ == "__main__":
    unittest.main()
