# -*- coding: utf-8 -*-
"""PCI / RQI / PQI 推算模型单测（自包含：纯函数 + 临时 SQLite，不依赖 dev 库）

    cd services/maintain-saas && python -m pytest tests/test_cockpit_pavement_quality.py -q

覆盖：公式边界（0 病害 = 上限 100、重病害显著压低）、单调性（病害越多/越重 → PCI 越低）、
      参数可覆盖、桩号口径（相对百米桩 vs 公里桩）、病害码四段解析、
      建表 / 批量推算 / 实测优先且不被推算覆盖。
"""
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

# 必须在导入 app.* 之前指向临时 SQLite（config 在导入时读取 DB_URL）
# 若外部已设置 DB_URL（如 CI 指向 PG），则尊重外部设置 —— 但 DB 类用例会自动跳过 PG
_TMP_DB = Path(tempfile.mkdtemp(prefix="cockpit_pq_test_")) / "test.db"
os.environ.setdefault("DB_URL", f"sqlite:///{_TMP_DB}")
os.environ.setdefault("PRICE_SOURCE", "auto")

from app import db                                  # noqa: E402
from app.services import pavement_quality as pq     # noqa: E402

DB_TESTS = unittest.skipIf(db.is_pg(), "需要临时 SQLite（当前 DB_URL 指向 PG，跳过写库用例）")


def pts(n, level=2, name="坑槽"):
    return [{"disease_name": name, "risk_level": level} for _ in range(n)]


class TestPciFormula(unittest.TestCase):
    def test_zero_disease_hits_ceiling(self):
        """0 病害 → DR=0 → PCI = 上限 100"""
        r = pq.estimate_pci([], 1000.0)
        self.assertEqual(r["pci"], 100.0)
        self.assertEqual(r["dr"], 0.0)
        self.assertEqual(r["n_points"], 0)

    def test_more_disease_lower_pci(self):
        """单调性：同类同级病害越多 → PCI 越低"""
        pcis = [pq.estimate_pci(pts(n), 1000.0)["pci"] for n in (0, 1, 5, 20, 100, 400)]
        for a, b in zip(pcis, pcis[1:]):
            self.assertGreater(a, b, f"PCI 未随病害数单调下降：{pcis}")

    def test_heavier_disease_lower_pci(self):
        """单调性：同数量病害越重 → PCI 越低"""
        p1 = pq.estimate_pci(pts(30, 1), 1000.0)["pci"]
        p2 = pq.estimate_pci(pts(30, 2), 1000.0)["pci"]
        p3 = pq.estimate_pci(pts(30, 3), 1000.0)["pci"]
        self.assertGreater(p1, p2)
        self.assertGreater(p2, p3)

    def test_heavy_disease_penalty_is_significant(self):
        """重病害为主时 PCI 显著降低（相比同数量轻病害，差值 > 10 分）"""
        light = pq.estimate_pci(pts(60, 1), 500.0)["pci"]
        heavy = pq.estimate_pci(pts(60, 3), 500.0)["pci"]
        self.assertGreater(light - heavy, 10.0, f"轻重差异不足：{light} vs {heavy}")

    def test_disease_type_weight_applied(self):
        """病害类型权重生效：坑槽(w=1.0) 扣分应重于 补丁(w=0.3)"""
        pothole = pq.estimate_pci(pts(50, 2, "坑槽"), 1000.0)["pci"]
        patch = pq.estimate_pci(pts(50, 2, "补丁"), 1000.0)["pci"]
        self.assertLess(pothole, patch)

    def test_dr_matches_hand_calculation(self):
        """DR 与手算一致：A=1000×7.5；1 个重级坑槽 = 1.2×3.0 = 3.6 m²；w=1.0 → DR=0.048%"""
        r = pq.estimate_pci([{"disease_name": "坑槽", "risk_level": 3}], 1000.0)
        self.assertAlmostEqual(r["eval_area_m2"], 7500.0, places=2)
        self.assertAlmostEqual(r["weighted_area_m2"], 3.6, places=4)
        self.assertAlmostEqual(r["dr"], round(100 * 3.6 / 7500.0, 4), places=4)
        self.assertAlmostEqual(r["pci"], round(100 - 15.0 * (100 * 3.6 / 7500.0) ** 0.412, 2),
                               places=2)

    def test_pci_clamped_to_range(self):
        """极端输入不越界 [0,100]"""
        r = pq.estimate_pci(pts(20000, 3), 100.0)
        self.assertGreaterEqual(r["pci"], 0.0)
        self.assertLessEqual(r["pci"], 100.0)

    def test_missing_level_defaults_to_medium(self):
        """等级缺失按「中」处理（不放大也不缩小扣分）"""
        a = pq.estimate_pci([{"disease_name": "坑槽"}], 1000.0)["pci"]
        b = pq.estimate_pci([{"disease_name": "坑槽", "risk_level": 2}], 1000.0)["pci"]
        self.assertEqual(a, b)


class TestRqiPqi(unittest.TestCase):
    def test_rqi_density_monotonic(self):
        vals = [pq.estimate_rqi(pts(n), 1000.0, 6.0)["rqi"] for n in (0, 100, 400, 800, 1600)]
        for a, b in zip(vals, vals[1:]):
            self.assertGreaterEqual(a, b)
        # 无病害 + 新路 → 满分；无病害但已使用 6 年 → 只受路龄因子影响（100×(1−0.35×4/13)）
        self.assertEqual(pq.estimate_rqi([], 1000.0, 0.0)["rqi"], 100.0)
        self.assertAlmostEqual(vals[0], round(100 * (1 - 0.35 * (6 - 2) / 13), 2), places=2)

    def test_rqi_age_monotonic(self):
        vals = [pq.estimate_rqi(pts(100), 1000.0, age)["rqi"] for age in (0, 2, 5, 10, 15, 30)]
        for a, b in zip(vals, vals[1:]):
            self.assertGreaterEqual(a, b)

    def test_rqi_floor(self):
        """密度与路龄因子同时打满 → RQI 下限 20（=100×(1-0.45-0.35)）"""
        r = pq.estimate_rqi(pts(10000), 1000.0, 99.0)
        self.assertAlmostEqual(r["rqi"], 20.0, places=1)

    def test_pqi_weights(self):
        self.assertAlmostEqual(pq.estimate_pqi(80.0, 50.0), 0.6 * 80 + 0.4 * 50, places=2)
        self.assertAlmostEqual(pq.estimate_pqi(80.0, 50.0, {"w_pci": 1.0, "w_rqi": 0.0}), 80.0,
                               places=2)

    def test_evaluate_unit_outputs(self):
        r = pq.evaluate_unit(pts(50, 2), 100.0, 5.0)
        for k in ("pci", "rqi", "pqi", "confidence", "model_version", "data_source"):
            self.assertIn(k, r)
        self.assertEqual(r["model_version"], pq.MODEL_VERSION)
        self.assertEqual(r["data_source"], "derived")
        self.assertTrue(0.0 <= r["confidence"] <= 1.0)

    def test_confidence_rises_with_sample(self):
        few = pq.evaluate_unit(pts(2), 1000.0, 5.0)["confidence"]
        many = pq.evaluate_unit(pts(200), 1000.0, 5.0)["confidence"]
        self.assertLess(few, many)
        self.assertEqual(many, 1.0)


class TestParamsOverridable(unittest.TestCase):
    def test_level_mult_override(self):
        base = pq.estimate_pci(pts(30, 3), 1000.0)["pci"]
        # 把重级倍率从 3.0 降到 0.1 → 损坏面积变小 → PCI 变高
        weak = pq.estimate_pci(pts(30, 3), 1000.0, {"level_mult": {3: 0.1}})["pci"]
        self.assertGreater(weak, base)

    def test_k_and_width_override(self):
        base = pq.estimate_pci(pts(30, 2), 1000.0)["pci"]
        # K 变为 0 → DR 不再扣分 → 回到 100
        self.assertEqual(pq.estimate_pci(pts(30, 2), 1000.0, {"pci_k": 0.0})["pci"], 100.0)
        # 路面变窄 → 破损率上升 → PCI 更低
        self.assertLess(pq.estimate_pci(pts(30, 2), 1000.0, {"road_width_m": 1.0})["pci"], base)

    def test_dr_weight_override(self):
        base = pq.estimate_pci(pts(30, 2, "坑槽"), 1000.0)["pci"]
        half = pq.estimate_pci(pts(30, 2, "坑槽"), 1000.0, {"dr_weight": {"pothole": 0.5}})["pci"]
        self.assertGreater(half, base)

    def test_rqi_params_override(self):
        base = pq.estimate_rqi(pts(100), 1000.0, 10.0)["rqi"]
        nopen = pq.estimate_rqi(pts(100), 1000.0, 10.0, {"rqi_w_density": 0.0, "rqi_w_age": 0.0})
        self.assertEqual(nopen["rqi"], 100.0)
        self.assertLess(base, 100.0)

    def test_road_age_override(self):
        tbl = {"Salwa Road": 20.0}
        self.assertEqual(pq.road_age_of("Salwa Road", tbl), 20.0)
        self.assertEqual(pq.road_age_of("其他路", tbl), pq.ROAD_AGE_YEARS_DEFAULT)

    def test_assumptions_documented(self):
        a = pq.assumptions()
        for k in ("model_version", "pci_formula", "rqi_formula", "pqi_formula", "pqi_weights"):
            self.assertIn(k, a)
        self.assertEqual(a["model_version"], pq.MODEL_VERSION)


class TestStakeMileage(unittest.TestCase):
    def test_relative_hundred_meter_stake(self):
        """qa-demo 的裸 K<n>（100 整数倍、≤2000）按「相对百米桩」= n 米"""
        self.assertEqual(pq.stake_mileage("K200")["start_m"], 200.0)
        self.assertEqual(pq.stake_mileage("K1000")["start_m"], 1000.0)
        self.assertTrue(pq.stake_mileage("K400")["relative"])

    def test_kilometer_stakes_keep_standard_rule(self):
        """带前缀 / 带 + 的桩号走公里口径（hneg 实测全部是这类）"""
        self.assertEqual(pq.stake_mileage("S20_K224")["start_m"], 224000.0)
        self.assertEqual(pq.stake_mileage("G4_K1506")["start_m"], 1506000.0)
        rng = pq.stake_mileage("K1230+000-K1529+000")
        self.assertEqual(rng["kind"], "range")
        self.assertEqual((rng["start_m"], rng["end_m"]), (1230000.0, 1529000.0))
        self.assertFalse(pq.stake_mileage("S20_K224")["relative"])

    def test_over_limit_relative_goes_kilometer(self):
        """超过 2000 的裸 K<n> 视为公里桩（K1506 → 1506 km）"""
        self.assertEqual(pq.stake_mileage("K1506")["start_m"], 1506000.0)

    def test_extent_from_stakes(self):
        e = pq.stake_extent_m(["K200", "K400", "K600", "K800", "K1000"])
        self.assertEqual((e["start_m"], e["end_m"], e["length_m"]), (200.0, 1000.0, 800.0))

    def test_extent_floor_and_unparsed(self):
        e = pq.stake_extent_m(["", "无桩号"])
        self.assertEqual(e["length_m"], pq.LENGTH_FLOOR_M)
        self.assertIsNone(e["start_m"])
        self.assertEqual(len(e["unparsed"]), 2)

    def test_stake_parsable(self):
        self.assertTrue(pq.stake_parsable("K200"))
        self.assertFalse(pq.stake_parsable(""))


class TestDiseaseResolve(unittest.TestCase):
    def test_exact_names(self):
        self.assertEqual(pq.resolve_disease_code("突发塌陷")[0], "sudden_collapse")
        self.assertEqual(pq.resolve_disease_code("井周沉陷")[0], "manhole_settlement")
        self.assertEqual(pq.resolve_disease_code("盐蚀酥松")[0], "salt_erosion")
        self.assertEqual(pq.resolve_disease_code("自上而下裂缝")[0], "top_down_crack")

    def test_disease_map_path(self):
        self.assertEqual(pq.resolve_disease_code("横向裂缝")[0], "crack")
        self.assertEqual(pq.resolve_disease_code("坑槽")[0], "pothole")
        self.assertEqual(pq.resolve_disease_code("车辙")[0], "rut")
        self.assertEqual(pq.resolve_disease_code("松散掉粒")[0], "raveling")
        self.assertEqual(pq.resolve_disease_code("沉陷")[0], "settlement")

    def test_unresolved_is_stable_and_nonempty(self):
        code, name = pq.resolve_disease_code("某种没见过的病害")
        self.assertTrue(code)
        self.assertEqual(name, "某种没见过的病害")
        self.assertEqual(code, pq.resolve_disease_code("某种没见过的病害")[0])

    def test_empty(self):
        self.assertEqual(pq.resolve_disease_code(""), (None, ""))


@DB_TESTS
class TestSchemaAndStore(unittest.TestCase):
    TENANT = "pq_unit_test"

    @classmethod
    def setUpClass(cls):
        db.init_db()
        pq.ensure_schema()

    def test_01_table_created(self):
        self.assertEqual(pq.ensure_schema()["table"], "pavement_quality")

    def test_02_compute_and_latest(self):
        points = ([{"road_name": "测试路", "stake": "K200", "risk_level": 2, "disease_name": "坑槽"}
                   for _ in range(20)]
                  + [{"road_name": "测试路", "stake": "K400", "risk_level": 3, "disease_name": "坑槽"}
                     for _ in range(20)])
        r = pq.compute_for_tenant(self.TENANT, assess_date=date(2026, 9, 18), points=points)
        self.assertEqual(r["roads"], 1)
        self.assertEqual(r["rows"], 3)          # 1 路段级 + 2 百米段级

        seg = pq.latest(self.TENANT, "测试路")
        self.assertIsNotNone(seg)
        self.assertEqual(seg["stake"], "")
        self.assertEqual(seg["source_scope"], "road")
        self.assertEqual(seg["data_source"], "derived")
        self.assertEqual(seg["model_version"], pq.MODEL_VERSION)
        self.assertIsNotNone(seg["pci"])
        # 路段级 = 各百米段平均 → 应落在两个百米段之间
        s1 = pq.latest(self.TENANT, "测试路", "K200")
        s2 = pq.latest(self.TENANT, "测试路", "K400")
        self.assertLessEqual(min(s1["pci"], s2["pci"]), seg["pci"])
        self.assertGreaterEqual(max(s1["pci"], s2["pci"]), seg["pci"])

    def test_03_measured_row_wins_and_is_not_overwritten(self):
        conn = db.get_conn()
        try:
            cur = db.dict_cursor(conn)
            cur.execute("DELETE FROM pavement_quality WHERE tenant_code = ?", (self.TENANT,))
            conn.commit()
            cur.execute("""INSERT INTO pavement_quality
                           (tenant_code, road_name, stake, assess_date, pci, rqi, pqi,
                            data_source, model_version)
                           VALUES (?,?,?,?,?,?,?,?,?)""",
                        (self.TENANT, "实测路", "", "2026-09-18", 88.0, 90.0, 88.8,
                         "measured", "field-v1"))
            conn.commit()
        finally:
            conn.close()

        # 推算一次：实测行必须原样保留
        pq.compute_for_tenant(self.TENANT, assess_date=date(2026, 9, 18),
                              points=[{"road_name": "实测路", "stake": "K200",
                                       "risk_level": 3, "disease_name": "坑槽"}])
        got = pq.latest(self.TENANT, "实测路")
        self.assertEqual(got["data_source"], "measured")
        self.assertEqual(got["pci"], 88.0)

    def test_04_latest_missing_returns_none(self):
        self.assertIsNone(pq.latest(self.TENANT, "不存在的路"))


if __name__ == "__main__":
    unittest.main()
