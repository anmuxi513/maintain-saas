# -*- coding: utf-8 -*-
"""细目清单数据层单测（python -m unittest 运行）

用临时 SQLite 库自包含运行，不依赖 PG/Qdrant/LLM：
    cd services/maintain-saas && python -m unittest tests.test_price_store -v
覆盖：公共清单种子（与 price_list.json 逐项一致）、公共取价不变、
      租户清单生效、未命中回退公共、Excel 导入/导出/模板、删除清单恢复公共、
      导入预览（不写库）、批量改价（统一/比例/加减）与批量删除。
"""
import json
import os
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

# 必须在导入 app.* 之前指向临时 SQLite 库（config 在导入时读取 DB_URL）
_TMP_DB = Path(tempfile.mkdtemp(prefix="price_test_")) / "test.db"
os.environ["DB_URL"] = f"sqlite:///{_TMP_DB}"
os.environ["PRICE_SOURCE"] = "auto"

from app import db                    # noqa: E402
from app.services import price        # noqa: E402
from app.services import price_store  # noqa: E402

JSON_STATS = json.loads((BASE / "data" / "price_list.json").read_text(encoding="utf-8"))["stats"]
TENANT = "unit_test_tenant"


class TestPriceStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        price_store.seed_public_from_json(force=True)

    def test_01_public_seed_matches_json(self):
        tree = price_store.tree_for()
        self.assertEqual(tree["stats"], JSON_STATS)
        pub = price_store.get_list_by_code(price_store.PUBLIC_CODE)
        db_rows = {r["item_no"]: r for r in price_store._item_rows(pub["id"])}
        self.assertEqual(len(db_rows), len(price.price_service.all_by_no))
        for no, j in price.price_service.all_by_no.items():
            self.assertIn(no, db_rows)
            self.assertEqual(str(j["name"]), str(db_rows[no]["item_name"]))
            jp = j.get("price")
            dp = db_rows[no]["price"]
            if jp is None:
                self.assertIsNone(dp)
            else:
                self.assertAlmostEqual(float(jp), float(dp), places=2)

    def test_02_public_estimate_unchanged(self):
        """公共清单取价与改造前（直接读 JSON）完全一致"""
        for q in ("沥青路面坑槽，面积约40平方米，费用？",
                  "水泥路面换板10立方米，多少钱？",
                  "高速公路护栏损坏20米，费用？"):
            a = price.price_service.estimate(q)
            b = price_store.estimate(q)
            self.assertEqual(a.get("total"), b.get("total"), q)
            self.assertEqual(a.get("item_no"), b.get("item_no"), q)
            self.assertEqual(b["source"], "public" if a.get("matched") else "")

    def test_03_tenant_without_list_identical(self):
        """未配置清单的租户 = 公共清单（零差异）"""
        q = "沥青路面坑槽，面积约40平方米，费用？"
        self.assertEqual(price_store.estimate(q)["total"],
                         price_store.estimate(q, tenant_code=TENANT)["total"])

    def test_04_tenant_list_effective(self):
        old = price_store.get_list_by_code(TENANT)
        if old:
            price_store.delete_list(old["id"])
        lid = price_store.create_list(TENANT, name="单测清单")["id"]
        row = price_store.create_item(lid, {"item_no": "B202-3-1", "item_name": "单层",
                                            "unit": "m²", "price": 200,
                                            "chapter_no": "3-2", "chapter_name": "第二节路面"})
        self.assertIsInstance(row["id"], int)          # 必须返回真实主键（回归：曾误返回行数）
        price_store.invalidate()
        r = price_store.estimate("沥青路面坑槽，面积约40平方米，费用？", tenant_code=TENANT)
        self.assertEqual(r["source"], "tenant")
        self.assertEqual(r["total"], 8000.0)

        # 更新价格后立即生效（缓存已失效）
        price_store.update_item(row["id"], {"price": 250})
        r2 = price_store.estimate("沥青路面坑槽，面积约40平方米，费用？", tenant_code=TENANT)
        self.assertEqual(r2["total"], 10000.0)

    def test_05_fallback_to_public(self):
        """租户清单未含的细目 → 回退公共清单并标记 fallback"""
        r = price_store.estimate("高速公路护栏损坏20米，费用？", tenant_code=TENANT)
        self.assertEqual(r["source"], "public")
        self.assertTrue(r["fallback"])
        self.assertEqual(r["total"], 4035.2)

    def test_06_import_export_template(self):
        from openpyxl import Workbook, load_workbook
        lid = price_store.get_list_by_code(TENANT)["id"]
        wb = Workbook()
        ws = wb.active
        ws.append(["章节编号", "章节名称", "细目编号", "细目名称", "单位", "单价(元)", "父级编号"])
        ws.append(["3-2", "第二节路面", "B202-3-1", "单层", "m²", 300, ""])
        ws.append(["3-2", "第二节路面", "T-001", "租户专有细目", "m²", 12.5, ""])
        ws.append(["3-2", "第二节路面", "", "缺编号", "m²", 1, ""])
        buf = BytesIO()
        wb.save(buf)
        res = price_store.import_excel(buf.getvalue(), lid, mode="merge", source_file="t.xlsx")
        self.assertEqual(res["success_rows"], 2)
        self.assertEqual(res["failed_rows"], 1)
        self.assertEqual(price_store.tree_for(list_id=lid)["stats"]["items"], 2)
        self.assertAlmostEqual(price_store.estimate("沥青路面坑槽40平方米，费用？",
                                                    tenant_code=TENANT)["total"], 12000.0)
        data, fname = price_store.export_xlsx(lid)
        self.assertTrue(data[:2] == b"PK" and fname.endswith(".xlsx"))
        self.assertTrue(price_store.template_bytes()[:2] == b"PK")
        sheets = load_workbook(BytesIO(price_store.template_bytes())).sheetnames
        self.assertIn("填写说明", sheets)

    def test_07_duplicate_and_validation(self):
        lid = price_store.get_list_by_code(TENANT)["id"]
        with self.assertRaises(ValueError):
            price_store.create_item(lid, {"item_no": "B202-3-1", "item_name": "重复编号"})
        with self.assertRaises(ValueError):
            price_store.create_item(lid, {"item_no": "", "item_name": "缺编号"})
        with self.assertRaises(ValueError):
            price_store.update_item(price_store.find_item(lid, "T-001")["id"], {"price": "abc"})

    def test_08_delete_list_restores_public(self):
        lid = price_store.get_list_by_code(TENANT)["id"]
        price_store.delete_list(lid)
        price_store.invalidate()
        q = "沥青路面坑槽，面积约40平方米，费用？"
        self.assertEqual(price_store.estimate(q, tenant_code=TENANT)["total"],
                         price_store.estimate(q)["total"])
        self.assertIsNone(price_store.get_list_by_code(TENANT))

    def test_09_public_list_protected(self):
        pub = price_store.get_list_by_code(price_store.PUBLIC_CODE)
        with self.assertRaises(ValueError):
            price_store.delete_list(pub["id"])
        with self.assertRaises(ValueError):
            price_store.create_list(price_store.PUBLIC_CODE, name="非法")

    def test_10_preview_import(self):
        """导入预览：应准确报出新增/覆盖/无价与价格变化，且不写库"""
        from openpyxl import Workbook
        code = "unit_test_preview"
        old = price_store.get_list_by_code(code)
        if old:
            price_store.delete_list(old["id"])
        lid = price_store.create_list(code)["id"]
        price_store.create_item(lid, {"item_no": "B202-3-1", "item_name": "单层",
                                      "unit": "m²", "price": 100})
        before = price_store.tree_for(list_id=lid)["stats"]["items"]
        wb = Workbook()
        ws = wb.active
        ws.append(["章节编号", "章节名称", "细目编号", "细目名称", "单位", "单价(元)", "父级编号"])
        ws.append(["3-2", "第二节路面", "B202-3-1", "单层", "m²", 150, ""])   # 覆盖且有价变
        ws.append(["3-2", "第二节路面", "T-900", "新细目", "m", "", ""])        # 新增且无价
        ws.append(["3-2", "第二节路面", "T-901", "新细目2", "m", 9.9, ""])      # 新增
        ws.append(["3-2", "第二节路面", "", "坏行", "m", 1, ""])                # 错误行
        buf = BytesIO()
        wb.save(buf)
        p = price_store.preview_import(buf.getvalue(), lid, mode="merge")
        self.assertEqual(p["new"], 2)
        self.assertEqual(p["update"], 1)
        self.assertEqual(p["unpriced"], 1)
        self.assertEqual(p["price_changes"], 1)
        self.assertEqual(p["changes"][0]["old_price"], 100.0)
        self.assertEqual(p["changes"][0]["new_price"], 150.0)
        self.assertEqual(p["error_count"], 1)
        # 预览不得写库
        self.assertEqual(price_store.tree_for(list_id=lid)["stats"]["items"], before)
        price_store.delete_list(lid)

    def test_11_batch_ops(self):
        """批量改价（统一/比例/加减）与批量删除"""
        code = "unit_test_batch"
        old = price_store.get_list_by_code(code)
        if old:
            price_store.delete_list(old["id"])
        lid = price_store.create_list(code)["id"]
        a = price_store.create_item(lid, {"item_no": "A-1", "item_name": "甲", "unit": "m²", "price": 100})
        b = price_store.create_item(lid, {"item_no": "A-2", "item_name": "乙", "unit": "m²", "price": 50})
        c = price_store.create_item(lid, {"item_no": "A-3", "item_name": "丙（未定价）", "unit": "m²"})

        # 按比例 +10%
        r = price_store.batch_update_prices([a["id"], b["id"], c["id"]], op="percent", value=10)
        self.assertEqual(r["updated"], 2)
        self.assertEqual(r["skipped"], 1)          # 未定价行跳过
        self.assertEqual(price_store.get_item(a["id"])["price"], 110.0)
        # 加减 -20 元
        price_store.batch_update_prices([a["id"], b["id"]], op="delta", value=-20)
        self.assertEqual(price_store.get_item(b["id"])["price"], 35.0)
        # 统一价
        price_store.batch_update_prices([a["id"], b["id"]], op="set", value=88)
        self.assertEqual(price_store.get_item(a["id"])["price"], 88.0)
        # 非法操作
        with self.assertRaises(ValueError):
            price_store.batch_update_prices([a["id"]], op="multiply", value=2)
        # 批量删除
        res = price_store.batch_delete_items([a["id"], b["id"], c["id"]])
        self.assertEqual(res["deleted"], 3)
        self.assertEqual(price_store.tree_for(list_id=lid)["stats"]["items"], 0)
        price_store.delete_list(lid)


if __name__ == "__main__":
    unittest.main(verbosity=2)
