# -*- coding: utf-8 -*-
"""唯一映射模块单测（第 1 条）：完备性、同源、经济型 ≤ 性能型、文本归一化。

    cd services/maintain-saas && python -m pytest tests/test_disease_treatment.py -q

覆盖：
  · 每个病害码 × 每个等级 × 每个方案档都有档位，且细目在细目清单里有价
  · 经济型单位造价 ≤ 性能型（同一等级口径）
  · 档位里的 qty_model 与工程量模型一致（点位数→工程量口径唯一）
  · 关键词表/工程量表**只此一份**：price 与 plan_catalog 引用的就是本模块的同一对象
  · 文本 → 病害码/等级/数量 的归一化入口
  · 未归类码字面量与 pavement_quality 常量一致（避免两处漂移）
"""
import os
import sys
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

# 本文件只用公共清单（data/price_list.json），不依赖 PG / Qdrant / LLM
from app.services import disease_treatment as dt   # noqa: E402
from app.services import pavement_quality as pq    # noqa: E402
from app.services import plan_catalog as pc        # noqa: E402
from app.services import price as pr               # noqa: E402

CLASSES = ("economic", "performance")


class TestUniqueness(unittest.TestCase):
    """唯一一份：两张表都只能有一个来源"""

    def test_single_source_objects(self):
        self.assertIs(pc.CATALOG, dt.CATALOG)
        self.assertIs(pc.DISEASE_GROUP, dt.DISEASE_GROUP)
        self.assertIs(pc.QTY_PER_POINT, dt.QTY_PER_POINT)
        self.assertIs(pc.MIN_QTY, dt.MIN_QTY)
        self.assertIs(pc.QTY_UNIT, dt.QTY_UNIT)
        self.assertIs(pr.DISEASE_MAP, dt.KEYWORD_ITEM_MAP)
        self.assertIs(pr.FALLBACK_KEYWORDS, dt.FALLBACK_KEYWORDS)
        self.assertIs(pr.NO_PRICE_DISEASES, dt.NO_PRICE_DISEASES)
        self.assertIs(pr._ALIAS_TO_UNIT, dt.ALIAS_TO_UNIT)

    def test_unclassified_code_matches_pavement_quality(self):
        """未归类码是字面量（避免把 DB 依赖带进取价链路），必须与 pavement_quality 同值"""
        self.assertEqual(dt.UNCLASSIFIED_CODE, pq.UNCLASSIFIED_CODE)

    def test_disease_names_reuse_disease_map(self):
        """病害码 ↔ 中文名复用 disease_map，不另起一份"""
        self.assertIs(dt.CODE_NAMES, __import__("app.services.disease_map", fromlist=["x"]).CODE_NAMES)
        self.assertEqual(dt.name_of("pothole"), "坑槽")
        self.assertEqual(dt.code_of_text("沥青路面坑槽")[0], "pothole")


class TestTierCompleteness(unittest.TestCase):
    """完备性：每个病害码 × 每个等级 × 每个方案档都必须有档位（126 组合）"""

    def test_every_code_level_class_has_tier(self):
        codes = list(dt.QTY_PER_POINT.keys())
        self.assertEqual(len(codes), 21)
        n = 0
        for code in codes:
            for lv in (1, 2, 3):
                for cls in CLASSES:
                    t = dt.tier_for(code, lv, cls)
                    self.assertIsNotNone(t, f"{code}/L{lv}/{cls} 无档位")
                    self.assertTrue(t["items"], f"{code}/L{lv}/{cls} 细目为空")
                    n += 1
        self.assertEqual(n, 126)

    def test_tier_items_exist_in_price_list_with_unit(self):
        for code, lv, cls, t in self._all():
            for it in t["items"]:
                rec = pr.price_service.get(it["item_no"])
                self.assertIsNotNone(rec, f"{code}/L{lv}/{cls} 细目 {it['item_no']} 不在公共清单")
                self.assertTrue(rec["price"] and rec["price"] > 0, it)
                self.assertTrue(rec["unit"], it)
                self.assertEqual(pr._normalize_unit(rec["unit"]),
                                 "m" if t["unit"] == "m" else "m²",
                                 f"{code}/L{lv}/{cls} 单位与档位不一致")

    def test_economic_unit_cost_le_performance(self):
        """经济型单位造价 ≤ 性能型（同一等级、同一工程量口径）"""
        for code in dt.QTY_PER_POINT:
            for lv in (1, 2, 3):
                se = sum((pr.price_service.get(i["item_no"]) or {}).get("price", 0) * i["qty_ratio"]
                         for i in dt.tier_items(code, lv, "economic"))
                sp = sum((pr.price_service.get(i["item_no"]) or {}).get("price", 0) * i["qty_ratio"]
                         for i in dt.tier_items(code, lv, "performance"))
                self.assertLessEqual(se, sp + 1e-9, f"{code}/L{lv}: {se} > {sp}")

    def test_qty_model_consistent(self):
        """档位里的 qty_model 与模块级工程量模型一致（口径单一）"""
        for code in dt.QTY_PER_POINT:
            qm = dt.qty_model_of(code)
            t = dt.tier_for(code, 2, "economic")
            self.assertEqual(t["qty_model"], qm, code)
            self.assertEqual(qm["unit"], dt.QTY_UNIT.get(dt.group_of(code), "m2"))

    def test_unknown_code_falls_back(self):
        """未知病害码 → 落到默认工艺族（面层修补）的档位；细目必须有价（不虚构 0 元方案）"""
        for cls in CLASSES:
            t = dt.tier_for("完全不认识的码", 2, cls)
            self.assertIsNotNone(t)
            self.assertEqual(t["group"], dt.DEFAULT_GROUP)
            self.assertTrue(all(pr.price_service.get(i["item_no"]) for i in t["items"]), t)

    def test_all_tiers_export(self):
        rows = dt.all_tiers()
        self.assertEqual(len(rows), 126)
        self.assertTrue(all(r["items"] and r["qty_model"] for r in rows))

    def _all(self):
        for code in dt.QTY_PER_POINT:
            for lv in (1, 2, 3):
                for cls in CLASSES:
                    yield code, lv, cls, dt.tier_for(code, lv, cls)


class TestNormalizeText(unittest.TestCase):
    """文本 → 病害码/等级/数量 的归一化入口"""

    def test_code_level_qty(self):
        n = dt.normalize_text("沥青路面重度坑槽，面积约40平方米，费用？")
        self.assertEqual(n["keyword"], "坑槽")
        self.assertEqual(n["code"], "pothole")
        self.assertEqual(n["level"], "重")
        self.assertEqual(n["level_num"], 3)
        self.assertEqual(n["qty"], 40.0)
        self.assertEqual(n["unit"], "平方米")
        self.assertEqual(n["road_type"], "沥青")
        self.assertTrue(n["has_tier"])

    def test_default_level_is_two(self):
        n = dt.normalize_text("沥青路面坑槽，面积约40平方米")
        self.assertEqual(n["level"], "")
        self.assertEqual(n["level_num"], 2)

    def test_facility_keyword_has_no_tier(self):
        """设施细目（护栏/标线…）没有病害码 → 不走档位表，仍走关键词表"""
        n = dt.normalize_text("高速公路护栏损坏20米，费用？")
        self.assertEqual(n["keyword"], "护栏")
        self.assertFalse(n["has_tier"])

    def test_plain_area_fallback_is_separate(self):
        """"30平"这类口语写法单独给出，strict 解析不悄悄改变既有行为"""
        n = dt.normalize_text("沥青路面坑槽30平，多少钱？")
        self.assertIsNone(n["qty"])
        self.assertEqual(n["qty_fallback"], 30.0)

    def test_unit_helpers(self):
        self.assertEqual(dt.normalize_unit("立方米(m³)"), "m³")
        self.assertEqual(dt.detect_road_type("混凝土路面"), "水泥")
        self.assertEqual(dt.group_of("crack"), "crack_line")
        self.assertEqual(dt.group_of("void"), "base")
        self.assertEqual(dt.group_of("pothole"), "area")


if __name__ == "__main__":
    unittest.main(verbosity=2)
