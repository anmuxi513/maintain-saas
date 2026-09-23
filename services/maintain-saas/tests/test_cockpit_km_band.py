# -*- coding: utf-8 -*-
"""`/api/v1/cockpit/km-band` 的 `band` 参数回归单测（临时 SQLite 自包含，不依赖 dev 库）

    cd services/maintain-saas && python -m pytest tests/test_cockpit_km_band.py -q

背景（实测 bug）
----------------
点地图上任意一条公里段色带，弹出来的都是**第一段**的数据：

    GET /api/v1/cockpit/km-band?tenant_code=hneg&road_name=G55&band=G55_(K2075-K2076)
    → 200，返回体里的 band 仍是 `G55_(K1975-K1976)`、k_start=1975

根因在 `cockpit_store.km_band_detail()`：`band` 解析出的段键**不在**该路最新评定月的段集合里时，
旧实现静默把段键换成 `min(brands)`（第一段）。于是任何"匹配不上的 band 串"都会拿到第一段：
· 落在评定数据空档里的公里（G55 实测 K2036→K2204 是 169 km 空档，没有 K2075 这一段）；
· 另一个租户/另一条路的同名路色带（实测 blcd 的 G55 是 K2544~K2585，hneg 的 G55 是 K1975~K2277）。

本文件的断言（修完后必须全绿）：
1. 两个不同的 `band` 各自返回**自己那一段**，且 `band` / `k_start` / `k_end` / `stake` /
   `records` / `pci` / `n_points` / `by_disease` 都随之变化，两段互不相同；
2. 简写写法（`K1975-K1976` / `1975-1976` / `K1975` / 反向区间）都能命中同一段；
3. 数据里没有的段 → 数据层返回 None、接口 **404**（绝不退化成第一段）；
4. 兼容：**不传 `band`** 仍返回第一段（既有行为，未改动）；
5. 响应结构未变（只多了本来就在的字段，没有新增/改名）。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

#: 必须在导入 app.* 之前指向临时 SQLite（config 在导入时读取 DB_URL）
_TMP_DB = Path(tempfile.mkdtemp(prefix="cockpit_km_band_test_")) / "test.db"
os.environ.setdefault("DB_URL", f"sqlite:///{_TMP_DB}")
os.environ.setdefault("PRICE_SOURCE", "auto")

from fastapi.testclient import TestClient                     # noqa: E402
from app import db                                            # noqa: E402
from app.main import app                                      # noqa: E402
from app.services import cockpit_store as ck                  # noqa: E402
from app.services import pavement_quality as pq               # noqa: E402
from app.services import patrol_store                         # noqa: E402

DB_TESTS = unittest.skipIf(db.is_pg(), "需要临时 SQLite（当前 DB_URL 指向 PG，跳过写库用例）")

TENANT = "km_band_unit_test"
ROAD = "G55"
MONTH = "2026-06-01"

#: 该路最新评定月的四条评定行（含上下行）→ 两个公里段
#:   (1975, 1976)：PCI 96 / 94 → 平均 95.0（绿档）
#:   (2205, 2206)：PCI 70 / 68 → 平均 69.0（红档）
QUALITY_ROWS = [
    ("G55_(K1975-K1976)", 96.0, 97.0, 96.4),
    ("G55_(K1976-K1975)", 94.0, 95.0, 94.4),      # 反向 = 同一段（方向去重）
    ("G55_(K2205-K2206)", 70.0, 72.0, 70.8),
    ("G55_(K2206-K2205)", 68.0, 70.0, 68.8),
]

#: 段内病害点（(1975,1976) 段 2 点坑槽；(2205,2206) 段 1 点沉陷）
POINTS = [
    ("K1975", "坑槽", 3, 112.90, 28.30),
    ("K1975", "坑槽", 2, 112.91, 28.31),
    ("K2205", "沉陷", 1, 113.10, 28.50),
]

BAND_A = "G55_(K1975-K1976)"
BAND_B = "G55_(K2205-K2206)"
#: 评定数据空档里的公里（实测 G55 的 K2036→K2204 没有数据）
BAND_GAP = "G55_(K2075-K2076)"

#: 响应里"跟着段走"的字段（这几项必须随 band 变化）
PER_BAND_FIELDS = ("band", "k_start", "k_end", "stake", "records",
                   "pci", "rqi", "pqi", "tier", "n_points", "by_level",
                   "by_disease", "points")


def _ensure_tenant(code: str) -> None:
    if not db.get_tenant(code):
        db.create_tenant(f"公里段单测租户 {code}", code)


def _seed() -> None:
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        for table in ("patrol_risk_point", "pavement_quality"):
            cur.execute(f"DELETE FROM {table} WHERE tenant_code = ?", (TENANT,))
        for i, (stake, pci, rqi, pqi) in enumerate(QUALITY_ROWS):
            cur.execute(
                """INSERT INTO pavement_quality
                   (tenant_code, road_name, stake, assess_date, pci, rqi, pqi,
                    data_source, model_version)
                   VALUES (?,?,?,?,?,?,?,'measured','field-v1')""",
                (TENANT, ROAD, stake, MONTH, pci, rqi, pqi))
        for i, (stake, disease, level, lon, lat) in enumerate(POINTS):
            cur.execute(
                """INSERT INTO patrol_risk_point
                   (tenant_code, risk_id, risk_type, children_risk_type, risk_level,
                    road_name, stake, longitude, latitude, image_url, dispose_type,
                    risk_time, src)
                   VALUES (?,?,?,?,?,?,?,?,?,?,'','2026-06-0%d 09:00:00','mock')"""
                % (i + 1),
                (TENANT, f"{TENANT}-{i}", "", disease, level, ROAD, stake, lon, lat,
                 f"/cockpit-mock/distress-{i + 1:02d}.jpg"))
        conn.commit()
    finally:
        conn.close()


@DB_TESTS
class TestKmBandDetail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        patrol_store.ensure_schema()
        pq.ensure_schema()
        ck.ensure_schema()
        _ensure_tenant(TENANT)
        _seed()
        cls.client = TestClient(app)

    # ---------------- 1) 数据层：band 决定"取哪一段" ----------------

    def test_01_two_bands_return_their_own_data(self):
        """两个不同的 band → 各自那一段的数据，且两段互不相同"""
        a = ck.km_band_detail(TENANT, ROAD, band=BAND_A)
        b = ck.km_band_detail(TENANT, ROAD, band=BAND_B)

        # 请求什么段就回什么段
        self.assertEqual(a["band"], BAND_A)
        self.assertEqual(a["k_start"], 1975)
        self.assertEqual(a["k_end"], 1976)
        self.assertEqual(b["band"], BAND_B)
        self.assertEqual(b["k_start"], 2205)
        self.assertEqual(b["k_end"], 2206)

        # 不只是 band 字段变了：段自己带的字段都得跟着变
        self.assertEqual(a["pci"], 95.0)                # (96+94)/2
        self.assertEqual(b["pci"], 69.0)                # (70+68)/2
        self.assertEqual(a["tier"], "green")
        self.assertEqual(b["tier"], "red")
        self.assertEqual(len(a["records"]), 2)          # 上下行两条都保留
        # 逐条记录取该段自己的两条（顺序由库返回，故比集合）
        self.assertEqual({r["stake"] for r in a["records"]},
                         {"G55_(K1975-K1976)", "G55_(K1976-K1975)"})
        self.assertEqual({r["stake"] for r in b["records"]},
                         {"G55_(K2205-K2206)", "G55_(K2206-K2205)"})
        self.assertEqual(a["stake"], "G55_(K1976-K1975)")   # 段的代表桩号也来自本段
        self.assertEqual(a["n_points"], 2)              # 段内病害点
        self.assertEqual(b["n_points"], 1)
        self.assertEqual([d["disease_name"] for d in a["by_disease"]], ["坑槽"])
        self.assertEqual([d["disease_name"] for d in b["by_disease"]], ["沉陷"])
        self.assertEqual({p["stake"] for p in a["points"]}, {"K1975"})
        self.assertEqual({p["stake"] for p in b["points"]}, {"K2205"})
        self.assertEqual(a["quality"]["records"], a["records"])
        self.assertEqual(a["quality"]["assess_date"], MONTH)

        # 兜底：逐字段确认两段真的不同（防止"只有 band 变了"这类假修复）
        for key in PER_BAND_FIELDS:
            self.assertNotEqual(a[key], b[key], f"{key} 未随 band 变化")

    def test_02_short_forms_hit_the_same_band(self):
        """简写写法都命中同一段（既有兼容口径不变）"""
        for raw in ("K1975-K1976", "1975-1976", "K1975", "1975", "G55_(K1976-K1975)"):
            d = ck.km_band_detail(TENANT, ROAD, band=raw)
            self.assertIsNotNone(d, f"{raw} 未命中")
            self.assertEqual((d["k_start"], d["k_end"]), (1975, 1976), raw)

    def test_03_no_band_keeps_first_band(self):
        """兼容：不传 band → 第一段（既有行为，未改动）"""
        d = ck.km_band_detail(TENANT, ROAD, band="")
        self.assertIsNotNone(d)
        self.assertEqual(d["band"], BAND_A)
        self.assertEqual(d["k_start"], 1975)

    def test_04_missing_band_returns_none_not_first(self):
        """数据里没有的段（空档 / 别的路 / 垃圾串）→ None，绝不退化成第一段"""
        for raw in (BAND_GAP, "G55_(K2544-K2545)", "G99_(K1-K2)", "K2544", "非桩号"):
            self.assertIsNone(ck.km_band_detail(TENANT, ROAD, band=raw),
                              f"{raw} 不该返回任何段（旧实现会返回第一段）")

    # ---------------- 2) 接口层：/api/v1/cockpit/km-band ----------------

    def _get(self, **params):
        return self.client.get("/api/v1/cockpit/km-band",
                               params={"tenant_code": TENANT, "road_name": ROAD, **params})

    def test_05_api_two_bands_are_distinct(self):
        """接口：两个不同 band 的返回体分别是自己那一段（且两者不同）"""
        ra = self._get(band=BAND_A)
        rb = self._get(band=BAND_B)
        self.assertEqual(ra.status_code, 200)
        self.assertEqual(rb.status_code, 200)
        ba, bb = ra.json(), rb.json()
        self.assertEqual((ba["band"], ba["k_start"]), (BAND_A, 1975))
        self.assertEqual((bb["band"], bb["k_start"]), (BAND_B, 2205))
        self.assertNotEqual(ba["band"], bb["band"])
        self.assertNotEqual(ba["k_start"], bb["k_start"])
        self.assertNotEqual(ba["pci"], bb["pci"])
        self.assertNotEqual(ba["n_points"], bb["n_points"])

    def test_06_api_missing_band_is_404(self):
        """接口：空档里的 band → 404（不再 200 返回第一段）"""
        r = self._get(band=BAND_GAP)
        self.assertEqual(r.status_code, 404)
        self.assertIn("未找到公里段", r.json()["detail"])

    def test_07_api_no_band_keeps_first_band_and_shape(self):
        """接口：不传 band → 第一段；响应结构与带 band 时完全一致（只认键集合，不改名）"""
        r = self._get()
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["band"], BAND_A)
        keys_named = set(body.keys())
        keys_anon = set(self._get(band=BAND_B).json().keys())
        self.assertEqual(keys_named, keys_anon)
        for key in ("band", "road_name", "k_start", "k_end", "stake", "records", "pci",
                    "rqi", "pqi", "tier", "quality", "tenant_code"):
            self.assertIn(key, keys_named, f"响应缺少既有字段 {key}")


if __name__ == "__main__":
    unittest.main()
