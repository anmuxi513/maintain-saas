# -*- coding: utf-8 -*-
"""问答取价路径收敛单测（第 3 条）。

    cd services/maintain-saas && python -m pytest tests/test_unified_price_path.py -q

覆盖：
  · 问答路径与**大屏路径同一档位**：同一 (病害码, 等级) 在两条路径上取出同一细目组合
  · 工程量"用户口述优先"：口述面积/体积/延米 → 用口述值；口述缺失且在问价 → 档位最小工程量
  · 纯技术问答（不问价、无数量）**不得**被强行加上金额（既有行为不变）
  · 单位不符时退回关键词表（"龟裂 500 米"仍按延米计价），不会凭空报错
  · 跨租户取价隔离：租户清单优先、未命中回退 __public__、且不串租户价格
  · 4 个已验收金额基准（坑槽 40㎡ / 混凝土路面板 10m³ / 护栏 20m / 换板 10m³）
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

# 必须在导入 app.* 之前指向临时 SQLite 库（config 在导入时读取 DB_URL）
_TMP_DB = Path(tempfile.mkdtemp(prefix="unified_price_")) / "t.db"
os.environ["DB_URL"] = f"sqlite:///{_TMP_DB}"
os.environ["PRICE_SOURCE"] = "auto"

from app import db                      # noqa: E402
from app.services import disease_treatment as dt   # noqa: E402
from app.services import plan_catalog as pc        # noqa: E402
from app.services import price as pr               # noqa: E402
from app.services import price_store               # noqa: E402

# 已验收金额基准（业务认可，一个都不许变）
BASELINE = [
    ("沥青路面坑槽，面积约40平方米，怎么处理？费用？", "B202-3-1", 4940.0),
    ("混凝土路面板10立方米，多少钱？", "B201-5-1", 5529.1),
    ("高速公路护栏损坏20米，费用？", "B501-1-1-1", 4035.2),
    ("水泥路面换板10立方米，多少钱？", "B201-5-1", 5529.1),
]


class TestUnifiedPricePath(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        price_store.seed_public_from_json(force=True)

    # ---------------- 已验收基准（硬约束） ----------------

    def test_accepted_baselines_unchanged(self):
        for q, item_no, total in BASELINE:
            r = price_store.estimate(q)
            self.assertTrue(r.get("matched"), (q, r.get("reason")))
            self.assertEqual(r["item_no"], item_no, q)
            self.assertEqual(r["total"], total, q)

    # ---------------- 两条路径同源 ----------------

    def test_ask_path_uses_same_tier_as_cockpit(self):
        """问答路径取的细目必须与档位表（大屏路径同源）逐项一致"""
        for code, level, q in (("pothole", 2, "沥青路面坑槽，面积约40平方米，费用？"),
                               ("pothole", 3, "沥青路面重度坑槽，面积约40平方米，费用？"),
                               ("pothole", 1, "沥青路面轻度坑槽，面积约40平方米，费用？")):
            r = pr.price_service.estimate(q)
            tier = dt.tier_items(code, level, dt.ASK_PLAN_CLASS)
            self.assertTrue(r.get("matched"), (q, r.get("reason")))
            self.assertEqual(r["item_no"], tier[0]["item_no"], q)
            self.assertEqual(r["match_source"], "tier", q)
            self.assertEqual(r["qty_source"], "user", q)
            # 与大屏 select_plan 取到的是同一细目
            pl = pc.select_plan(code, level, "economic")
            self.assertEqual(pl["items"][0]["item_no"], r["item_no"], q)

    def test_unit_mismatch_falls_back_to_keyword_table(self):
        """"龟裂 500 米"：档位按 m² 计量 → 退回关键词表（既有延米口径不变）"""
        r = pr.price_service.estimate("沥青路面龟裂500米，费用？")
        self.assertTrue(r.get("matched"), r.get("reason"))
        self.assertEqual(r["match_source"], "tier_unit_fallbk")
        self.assertEqual(r["unit"], "m")
        self.assertEqual(r["total"], round(r["unit_price"] * 500, 2))

    def test_facility_items_still_use_keyword_table(self):
        """设施细目（护栏/标线…）没有病害码 → 仍走唯一的关键词表"""
        r = pr.price_service.estimate("高速公路护栏损坏20米，费用？")
        self.assertEqual(r["match_source"], "keyword")
        self.assertEqual(r["item_no"], "B501-1-1-1")

    # ---------------- 工程量口径 ----------------

    def test_user_quantity_wins(self):
        """用户口述数量优先：同一档位下金额随口述数量线性变化"""
        r1 = pr.price_service.estimate("沥青路面坑槽，面积约40平方米，费用？")
        r2 = pr.price_service.estimate("沥青路面坑槽，面积约80平方米，费用？")
        self.assertEqual(r1["quantity"], 40.0)
        self.assertEqual(r2["quantity"], 80.0)
        self.assertEqual(r2["total"], round(r1["total"] * 2, 2))

    def test_plain_area_phrasing(self):
        """口语面积写法"30平"也按用户口述数量计价"""
        r = pr.price_service.estimate("沥青路面坑槽30平，多少钱？")
        self.assertTrue(r.get("matched"), r.get("reason"))
        self.assertEqual(r["quantity"], 30.0)
        self.assertEqual(r["total"], round(123.5 * 30, 2))

    def test_model_min_qty_only_when_asking_price(self):
        """口述缺失**且**在问价 → 用档位最小工程量；否则不强行加金额"""
        r = pr.price_service.estimate("沥青路面重度坑槽怎么处理？费用大概多少？")
        self.assertTrue(r.get("matched"), r.get("reason"))
        self.assertEqual(r["qty_source"], "model_min")
        self.assertEqual(r["quantity"], dt.MIN_QTY["m2"])
        self.assertEqual(r["total"], round(r["unit_price"] * dt.MIN_QTY["m2"], 2))

        r2 = pr.price_service.estimate("水泥路面板底脱空灌浆怎么处理？")
        self.assertFalse(r2.get("matched"), r2)
        self.assertIn("未识别到数量", r2.get("reason", ""))

    def test_quantity_param_overrides_query(self):
        r = pr.price_service.estimate("沥青路面坑槽，面积约40平方米", quantity=100)
        self.assertEqual(r["quantity"], 100.0)

    def test_explicit_lever_quantity(self):
        r = pr.price_service.estimate("沥青路面裂缝，长度约200米，费用？")
        self.assertEqual(r["unit"], "m")
        self.assertEqual(r["quantity"], 200.0)

    # ---------------- 租户隔离（红线） ----------------

    def test_tenant_list_priority_and_no_cross_tenant_leak(self):
        code_a, code_b = "ut_pa", "ut_pb"
        for c in (code_a, code_b):
            old = price_store.get_list_by_code(c)
            if old:
                price_store.delete_list(old["id"])
        la = price_store.create_list(code_a, name="甲租户清单")["id"]
        lb = price_store.create_list(code_b, name="乙租户清单")["id"]
        price_store.create_item(la, {"item_no": "B202-3-1", "item_name": "单层(甲)",
                                     "unit": "m²", "price": 300})
        price_store.create_item(lb, {"item_no": "B202-3-1", "item_name": "单层(乙)",
                                     "unit": "m²", "price": 500})
        price_store.invalidate()
        q = "沥青路面坑槽，面积约40平方米，费用？"
        ra = price_store.estimate(q, tenant_code=code_a)
        rb = price_store.estimate(q, tenant_code=code_b)
        rp = price_store.estimate(q)
        self.assertEqual((ra["total"], ra["source"], ra["list_name"]),
                         (12000.0, "tenant", "甲租户清单"))
        self.assertEqual((rb["total"], rb["source"]), (20000.0, "tenant"))
        # 公共清单不受租户清单影响（不串价）
        self.assertEqual((rp["total"], rp["source"]), (4940.0, "public"))
        # 租户清单未含的细目 → 回退公共并标记 fallback
        r2 = price_store.estimate("高速公路护栏损坏20米，费用？", tenant_code=code_a)
        self.assertEqual((r2["total"], r2["source"], r2["fallback"]), (4035.2, "public", True))
        for c in (code_a, code_b):
            lst = price_store.get_list_by_code(c)
            if lst:
                price_store.delete_list(lst["id"])
        price_store.invalidate()

    def test_tenant_price_applies_to_tier_items(self):
        """收敛后仍按 tenant_code 取价：档位细目在本租户清单里取价"""
        code = "ut_tier"
        old = price_store.get_list_by_code(code)
        if old:
            price_store.delete_list(old["id"])
        lid = price_store.create_list(code, name="档位租户")["id"]
        # 同时给经济型档位在 L2/L3 用到的细目挂上租户价
        price_store.create_item(lid, {"item_no": "B202-3-1", "item_name": "单层",
                                      "unit": "m²", "price": 200})
        price_store.create_item(lid, {"item_no": "B202-3-2", "item_name": "双层",
                                      "unit": "m²", "price": 260})
        price_store.invalidate()
        r2 = price_store.estimate("沥青路面坑槽，面积约40平方米，费用？", tenant_code=code)
        r3 = price_store.estimate("沥青路面重度坑槽，面积约40平方米，费用？", tenant_code=code)
        self.assertEqual((r2["item_no"], r2["total"], r2["source"]), ("B202-3-1", 8000.0, "tenant"))
        # L3 经济型档 = 双层（B202-3-2），与大屏同档位
        self.assertEqual((r3["item_no"], r3["total"]), ("B202-3-2", 10400.0))
        price_store.delete_list(price_store.get_list_by_code(code)["id"])
        price_store.invalidate()


if __name__ == "__main__":
    unittest.main(verbosity=2)
