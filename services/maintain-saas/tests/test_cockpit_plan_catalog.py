# -*- coding: utf-8 -*-
"""养护方案目录 + 百米桩切分 + 造价组合单测（纯函数，自包含）

    cd services/maintain-saas && python -m pytest tests/test_cockpit_plan_catalog.py -q

覆盖：切片数 = ceil(长度/100)、每片金额 > 0（有病害的片）、空片金额 0、
      同片经济型 ≤ 性能型、方案目录自检（细目可解析 / 单位一致 / 经济不贵于性能）、
      轻量列表字段仅 slice_id·plan_name·amount。
"""
import math
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.services import plan_catalog as pc  # noqa: E402

# 覆盖 3 个百米片的桩号（0 / 50 落在第 0 片；120 落在第 1 片；200 落在第 2 片）
STAKES_PER_SLICE = ("K0+000", "K0+050", "K0+120", "K0+200")


class TestSlicing:
    def test_slice_count_formula(self):
        """切片数 = max(1, ceil(长度/100))"""
        for length, expect in ((0, 1), (1, 1), (100, 1), (101, 2), (250, 3), (800, 8), (1000, 10)):
            assert pc.slice_count(length) == expect, length
            assert pc.slice_count(length) == max(1, math.ceil(length / 100.0))

    def test_slice_index_and_clamp(self):
        assert pc.slice_index(0, 0, 3) == 0
        assert pc.slice_index(150, 0, 3) == 1
        # 末端回落到最后一片（不丢最右端点）
        assert pc.slice_index(250, 0, 3) == 2
        assert pc.slice_index(999, 0, 3) == 2

    def test_build_slices_all_occupied(self):
        """每片都有病害 → 片数正确 + 每片金额 > 0 + 经济型 ≤ 性能型"""
        pts = []
        for st in STAKES_PER_SLICE:
            pts += [{"stake": st, "risk_level": 2, "disease_name": "坑槽"} for _ in range(5)]
        b = pc.build_slices("测试路", pts, 0.0, 250.0)
        assert b["slice_count"] == 3, b["slice_count"]
        assert len(b["slices"]) == 3
        assert b["unplaced_points"] == 0
        for s in b["slices"]:
            assert s["n_points"] > 0, s
            assert s["economic"]["amount"] > 0, s
            assert s["performance"]["amount"] > 0, s
            assert s["economic"]["amount"] <= s["performance"]["amount"] + 1e-9, s
            assert s["slice_id"].startswith("测试路#")
        assert b["economic_gt_performance_slices"] == 0

    def test_empty_slice_has_zero_amount(self):
        """空片不虚构费用：金额 0 + 「无需处置」"""
        pts = [{"stake": "K0+000", "risk_level": 2, "disease_name": "坑槽"} for _ in range(3)]
        b = pc.build_slices("空片路", pts, 0.0, 300.0)
        assert b["slice_count"] == 3
        empty = [s for s in b["slices"] if s["n_points"] == 0]
        assert len(empty) == 2, [s["n_points"] for s in b["slices"]]
        for s in empty:
            assert s["economic"]["amount"] == 0.0
            assert s["performance"]["amount"] == 0.0
            assert "无需处置" in s["economic"]["plan_name"]

    def test_amount_total_is_sum_of_slices(self):
        pts = [{"stake": "K0+000", "risk_level": 3, "disease_name": "坑槽"} for _ in range(6)]
        b = pc.build_slices("合计路", pts, 0.0, 200.0)
        se = round(sum(s["economic"]["amount"] for s in b["slices"]), 2)
        sp = round(sum(s["performance"]["amount"] for s in b["slices"]), 2)
        assert abs(se - b["amount_total"]["economic"]) < 0.011
        assert abs(sp - b["amount_total"]["performance"]) < 0.011

    def test_hundred_meter_alignment(self):
        """切片桩号范围按 100 m 对齐"""
        pts = [{"stake": "K200", "risk_level": 2, "disease_name": "坑槽"}]
        b = pc.build_slices("对齐路", pts, 200.0, 800.0)
        assert b["slice_count"] == 8
        assert b["slices"][0]["stake_start_m"] == 200.0
        assert b["slices"][0]["stake_end_m"] == 300.0
        assert b["slices"][-1]["stake_end_m"] == 1000.0

    def test_light_plan_list_fields(self):
        """轻量列表字段**仅** slice_id / plan_name / amount"""
        pts = [{"stake": "K0+000", "risk_level": 2, "disease_name": "坑槽"} for _ in range(4)]
        b = pc.build_slices("轻量路", pts, 0.0, 200.0)
        for cls in ("economic", "performance"):
            rows = pc.light_plan_list(b, cls)
            assert len(rows) == 2
            for r in rows:
                assert set(r.keys()) == {"slice_id", "plan_name", "amount"}, r


class TestPlanSelection:
    def test_dominant_disease_picks_more_severe(self):
        pts = ([{"disease_name": "坑槽", "risk_level": 3}] * 3
               + [{"disease_name": "横向裂缝", "risk_level": 1}] * 10)
        d = pc.dominant_disease(pts)
        assert d["code"] == "pothole", d          # 3 个重级坑槽的控制权重高于 10 个轻级裂缝

    def test_group_mapping(self):
        assert pc.group_of("crack") == "crack_line"
        assert pc.group_of("top_down_crack") == "crack_line"
        assert pc.group_of("settlement") == "base"
        assert pc.group_of("manhole_settlement") == "base"
        assert pc.group_of("pothole") == "area"
        assert pc.group_of("不存在的码") == pc.DEFAULT_GROUP

    def test_level_band_changes_plan(self):
        """严重等级决定方案档位：重级坑槽 → 双层/三层"""
        l2 = pc.select_plan("pothole", 2, "economic")
        l3 = pc.select_plan("pothole", 3, "economic")
        assert l2["plan_code"] != l3["plan_code"]
        assert l2["items"][0]["item_no"] != l3["items"][0]["item_no"]

    def test_unknown_disease_has_fallback_plan(self):
        for cls in ("economic", "performance"):
            pl = pc.select_plan("完全不认识的码", 2, cls)
            assert pl is not None
            assert pl["items"][0]["price"] is not None

    def test_crack_line_uses_meter_unit(self):
        pl = pc.select_plan("crack", 2, "economic")
        assert pl["unit"] == "m"
        assert pc._norm_unit(pl["items"][0]["unit"]) == "m"

    def test_economic_never_dearer_than_performance(self):
        """逐码逐等级校验经济型 ≤ 性能型（单位造价口径）"""
        for code in pc.QTY_PER_POINT:
            for lv in (1, 2, 3):
                e = pc.select_plan(code, lv, "economic")
                p = pc.select_plan(code, lv, "performance")
                se = sum((i["price"] or 0) * i["qty_ratio"] for i in e["items"])
                sp = sum((i["price"] or 0) * i["qty_ratio"] for i in p["items"])
                assert se <= sp + 1e-9, (code, lv, se, sp)

    def test_amount_is_program_computed(self):
        """金额 = Σ 单价 × 工程量，可手工复算"""
        plan = pc.select_plan("pothole", 2, "economic")
        qty = 10.0
        r = pc.plan_amount(plan, qty)
        expect = round(sum(i["price"] * qty * i["qty_ratio"] for i in plan["items"]), 2)
        assert abs(r["amount"] - expect) < 0.011
        assert r["items"][0]["qty"] == qty

    def test_min_qty_floor(self):
        """工程量过小的片被抬到最小工程量 → 金额 > 0"""
        pts = [{"stake": "K0+000", "risk_level": 1, "disease_name": "横向裂缝"}]
        b = pc.build_slices("最小量路", pts, 0.0, 100.0)
        s = b["slices"][0]
        assert s["n_points"] == 1
        assert s["economic"]["qty"] >= pc.MIN_QTY["m"]
        assert s["economic"]["amount"] > 0


class TestCatalogSelfCheck:
    def test_validate_catalog_ok(self):
        r = pc.validate_catalog()
        assert r["ok"], r["problems"]
        assert r["checked"] > 0

    def test_catalog_json_snapshot(self):
        c = pc.catalog_json()
        assert c["plan_version"] == pc.PLAN_VERSION
        assert len(c["plans"]) == len(pc.CATALOG)
        assert c["slice_m"] == 100.0
        assert "pothole" in c["qty_per_point"]

    def test_every_plan_item_has_price_and_unit(self):
        for c in pc.CATALOG:
            assert c["level_min"] <= c["level_max"]
            for it in c["items"]:
                rec = pc._price_of(it["item_no"])
                assert rec is not None, it
                assert rec["price"] and rec["price"] > 0, it
                assert rec["unit"], it

    def test_plan_has_decay_profile(self):
        pl = pc.select_plan("pothole", 2, "economic")
        dp = pl["decay_profile"]
        assert dp["plan_code"] == "economic"
        assert dp["model_version"]
        assert dp["lift_pci"] > 0
