# -*- coding: utf-8 -*-
"""cockpit 数据字段多语言（`?lang=`）单测：词典完整性 + 接口契约 + 向后兼容 + 租户隔离。

    cd services/maintain-saas && python -m pytest tests/test_cockpit_i18n.py -q

四组断言（对应交付口径）：
1. **词典完整性**：`disease_map.CODE_NAMES` 的每个码在 zh/en/ar 都非空且中文逐字一致；
   两张表的三语 key 集合完全一致；`translate_name` 未知/空输入原样回退（不抛异常）。
2. **接口契约**：`/api/v1/cockpit/i18n` 三语结构 + `?lang=xx` 单语视图；
   `diseases?lang=en` 的 `disease_name` 是英文、`disease_name_zh` 是原中文（等级名同理）。
3. **向后兼容**：**不传 lang** 时返回体与存储层逐字段一致（顶层/点位 key 集合固定快照），
   且 `heat` / `stake-curve` / `segment/plans` 不出现语言相关新增字段。
4. **租户隔离**（红线）：跨租户传别人的 `risk_id` 仍然 404（口径同 `test_cause_risk_unit.py`）。

设计取舍
--------
· 词典类用例**不依赖数据库**（纯常量，任何环境都跑）；
· 接口类用例用 `fastapi.testclient.TestClient` 在**进程内**打请求（不启服务、不占端口），
  数据用临时 SQLite 自造（口径同 `test_cockpit_store.py`），不碰运行中的 dev 实例；
· 向后兼容用"固定字段快照"而不是"跟旧代码对比"——旧代码在测试时已不可得，
  快照把"不传 lang 时**不得**多出 `lang` / `disease_name_zh`"这条钉死。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

_TMP_DB = Path(tempfile.mkdtemp(prefix="cockpit_i18n_test_")) / "test.db"
os.environ.setdefault("DB_URL", f"sqlite:///{_TMP_DB}")
os.environ.setdefault("PRICE_SOURCE", "auto")

from fastapi.testclient import TestClient              # noqa: E402
from app import db                                    # noqa: E402
from app.main import app                               # noqa: E402
from app.services import cockpit_store as ck           # noqa: E402
from app.services import disease_map                   # noqa: E402
from app.services import i18n_dict as i18n             # noqa: E402
from app.services import patrol_store                  # noqa: E402

DB_TESTS = unittest.skipIf(db.is_pg(), "需要临时 SQLite（当前 DB_URL 指向 PG，跳过写库用例）")

TENANT = "cockpit_i18n_unit_test"
OTHER_TENANT = "cockpit_i18n_other_test"
#: 两个租户大屏实测会显示的病害名（hneg / qa-demo 口径）——都必须能翻
DISPLAYS = ["坑槽", "横向裂缝", "横向裂缝补丁", "拥包", "车辙", "沉陷",
            "盐蚀酥松", "标线破损", "井周沉陷", "松散掉粒"]
ZH_LEVELS = {1: "轻", 2: "中", 3: "重"}

#: 不传 lang 时 `/cockpit/diseases` 的固定字段快照（改动前口径，多一个字段都会失败）
DISEASES_BODY_KEYS = {"tenant_code", "total", "returned", "offset", "limit", "points",
                      "data_source", "note", "cockpit_model_version"}
DISEASE_POINT_KEYS = {"risk_id", "lat", "lon", "risk_level", "disease_code", "disease_name",
                      "status", "dispose_type", "segment_id", "stake", "image_url",
                      "risk_time"}
HEAT_ROW_KEYS = {"segment_id", "road_name", "lat", "lon", "density_per_km", "severity_index",
                 "heat_raw", "disease_count", "pending_count", "length_km", "pci", "pqi",
                 "heat", "heat_level"}
PLAN_SLICE_KEYS = {"slice_id", "plan_name", "amount"}


# ============================== 1) 词典完整性（不依赖 DB） ==============================

class TestI18nDict(unittest.TestCase):
    def test_codes_cover_disease_map_all_langs(self):
        """`disease_map.CODE_NAMES` 的每个码在 zh/en/ar 都非空，且中文与权威表逐字一致"""
        self.assertEqual(set(i18n.CODE_I18N), set(disease_map.CODE_NAMES) | {"unclassified"})
        for code, zh in disease_map.CODE_NAMES.items():
            rec = i18n.CODE_I18N[code]
            self.assertEqual(rec["zh"], zh, f"{code} 中文名与 disease_map 不一致")
            for lang in i18n.LANGS:
                self.assertTrue(str(rec.get(lang) or "").strip(),
                                f"{code} 缺 {lang}")
                self.assertEqual(i18n.name_of(code, lang), rec[lang])

    def test_three_lang_key_sets_identical(self):
        """两张表每条词条的三语 key 集合完全一致（没有半条缺语言的词条）"""
        want = set(i18n.LANGS)
        for code, rec in i18n.CODE_I18N.items():
            self.assertEqual(set(rec), want, code)
        for zh, rec in i18n.NAME_I18N.items():
            self.assertEqual(set(rec), want, zh)
        self.assertEqual(set(i18n.LEVEL_I18N), {1, 2, 3})
        for lv, rec in i18n.LEVEL_I18N.items():
            self.assertEqual(set(rec), want, lv)

    def test_display_literals_covered(self):
        """两个租户实测会显示的病种字面都在词典里，且三语都翻得出来"""
        for zh in DISPLAYS:
            self.assertTrue(i18n.has_name(zh), f"{zh} 未收录")
            for lang in i18n.LANGS:
                got = i18n.translate_name(zh, lang)
                self.assertTrue(got.strip(), f"{zh}/{lang} 空值")
                if lang != "zh":
                    self.assertNotEqual(got, zh, f"{zh}/{lang} 未翻译")

    def test_disease_map_aliases_covered(self):
        """`disease_map.DISEASE_ALIASES` 的别名（口语写法）也必须能翻"""
        for alias in disease_map.DISEASE_ALIASES:
            self.assertTrue(i18n.has_name(alias), f"别名 {alias} 未收录")
            self.assertTrue(i18n.translate_name(alias, "en").strip())

    def test_translate_name_falls_back_verbatim(self):
        """未知原文 → 原样返回（**绝不**返回空串，也绝不臆造）"""
        for unknown in ("不存在的病种", "9424678488442528", "99601931", "repair", "test2"):
            self.assertEqual(i18n.translate_name(unknown, "en"), unknown)
            self.assertEqual(i18n.translate_name(unknown, "ar"), unknown)
        self.assertFalse(i18n.has_name("9424678488442528"))

    def test_translate_name_empty_input(self):
        """空输入 → 空串；None → 空串；都不抛异常"""
        self.assertEqual(i18n.translate_name("", "en"), "")
        self.assertEqual(i18n.translate_name("   ", "en"), "")
        self.assertEqual(i18n.translate_name(None, "ar"), "")

    def test_name_of_unknown_code_and_lang(self):
        """未知码 → 空串；未知语言 → 归一到默认中文（不抛异常）"""
        self.assertEqual(i18n.name_of("nope", "en"), "")
        self.assertEqual(i18n.name_of("", "en"), "")
        self.assertEqual(i18n.name_of("pothole", ""), "坑槽")
        self.assertEqual(i18n.name_of("pothole", "xx"), "坑槽")
        self.assertEqual(i18n.normalize_lang("EN-us"), "en")
        self.assertEqual(i18n.normalize_lang("xx"), "")

    def test_levels_and_dump(self):
        """等级三语 + dump 两种形态（三语全量 / 单语视图）"""
        self.assertEqual(i18n.levels("en"), {1: "Light", 2: "Medium", 3: "Severe"})
        self.assertEqual(i18n.levels("ar"), {1: "خفيف", 2: "متوسط", 3: "شديد"})
        self.assertEqual(i18n.levels("zh"), ZH_LEVELS)

        full = i18n.dump(None)
        self.assertIsNone(full["lang"])
        self.assertEqual(full["langs"], list(i18n.LANGS))
        self.assertEqual(full["meta"]["code_count"], len(i18n.CODE_I18N))
        self.assertEqual(full["meta"]["name_count"], len(i18n.NAME_I18N))
        self.assertEqual(set(full["codes"]["pothole"]), set(i18n.LANGS))
        self.assertEqual(set(full["names"]["横向裂缝补丁"]), set(i18n.LANGS))

        one = i18n.dump("en")
        self.assertEqual(one["lang"], "en")
        self.assertEqual(one["codes"]["pothole"], "Pothole")
        self.assertEqual(one["names"]["横向裂缝补丁"], "Transverse crack patch")
        self.assertEqual(one["levels"][3], "Severe")


# ============================== 2~4) 接口契约（TestClient） ==============================

def _seed() -> int:
    """造 2 条路 × 2 个桩号 × 8 个点位（含三档等级、经纬度、未修复/已修复）"""
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute("DELETE FROM patrol_risk_point WHERE tenant_code = ?", (TENANT,))
        cur.execute("DELETE FROM pavement_quality WHERE tenant_code = ?", (TENANT,))
        n = 0
        for road, lat0, lon0 in (("Doha Corniche", 25.30, 51.52), ("Salwa Road", 25.22, 51.44)):
            for stake in ("K200", "K400"):
                for i in range(8):
                    n += 1
                    cur.execute(
                        """INSERT INTO patrol_risk_point
                           (tenant_code, risk_id, risk_type, children_risk_type, risk_level,
                            road_name, stake, longitude, latitude, image_url, dispose_type,
                            risk_time, src)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'mock')""",
                        (TENANT, f"{TENANT}-{n}", "", DISPLAYS[i % len(DISPLAYS)],
                         (1, 2, 2, 3)[i % 4], road, stake,
                         round(lon0 + i * 0.0005, 6), round(lat0 + i * 0.0005, 6),
                         f"/cockpit-mock/distress-{i % 12 + 1:02d}.jpg",
                         "" if i % 2 == 0 else "1", f"2026-09-{i % 18 + 1:02d} 09:00:00"))
        conn.commit()
        return n
    finally:
        conn.close()


def _ensure_tenant(code: str) -> None:
    if not db.get_tenant(code):
        try:
            db.create_tenant(f"i18n 单测租户 {code}", code)
        except ValueError:      # 并发/重复创建（唯一约束）→ 已存在即可
            pass


@DB_TESTS
class TestCockpitI18nApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        patrol_store.ensure_schema()
        ck.ensure_schema()
        _ensure_tenant(TENANT)
        _ensure_tenant(OTHER_TENANT)
        cls.total = _seed()
        cls.client = TestClient(app)

    # ---------------- 2) /cockpit/i18n 词典端点 ----------------

    def test_i18n_endpoint_trilingual(self):
        r = self.client.get("/api/v1/cockpit/i18n")
        self.assertEqual(r.status_code, 200)
        b = r.json()
        self.assertIsNone(b["lang"])
        self.assertEqual(b["langs"], ["zh", "en", "ar"])
        # "哪些码、多少条"看得见
        self.assertEqual(set(b["codes"]), set(disease_map.CODE_NAMES) | {"unclassified"})
        self.assertEqual(b["meta"]["code_count"], len(b["codes"]))
        self.assertEqual(b["meta"]["name_count"], len(b["names"]))
        self.assertEqual(set(b["names"]["坑槽"]), {"zh", "en", "ar"})
        self.assertEqual(b["levels"]["3"]["ar"], "شديد")
        self.assertEqual(b["meta"]["data_source"], "builtin")
        self.assertEqual(b["meta"]["dict_version"], i18n.DICT_VERSION)
        self.assertIn("bvr_risk_type_map", b["meta"]["name_source"])
        self.assertIn("disease_map", b["meta"]["code_source"])

    def test_i18n_endpoint_single_lang(self):
        expect_levels = {"zh": {1: "轻", 2: "中", 3: "重"},
                         "en": {1: "Light", 2: "Medium", 3: "Severe"},
                         "ar": {1: "خفيف", 2: "متوسط", 3: "شديد"}}
        for lang, probe in (("zh", "坑槽"), ("en", "Pothole"), ("ar", "حفرة")):
            r = self.client.get(f"/api/v1/cockpit/i18n?lang={lang}")
            self.assertEqual(r.status_code, 200)
            b = r.json()
            self.assertEqual(b["lang"], lang)
            self.assertEqual(b["codes"]["pothole"], probe)
            self.assertEqual(b["names"]["坑槽"], probe)
            self.assertEqual({int(k): v for k, v in b["levels"].items()}, expect_levels[lang])
            self.assertEqual(b["meta"]["name_count"], len(i18n.NAME_I18N))
            self.assertIn("meta", b)

    def test_i18n_endpoint_is_tenant_independent(self):
        """词典是公共受控词表：不接 tenant_code，也不因未知租户 400"""
        a = self.client.get("/api/v1/cockpit/i18n?lang=en").json()
        b = self.client.get("/api/v1/cockpit/i18n?lang=en&tenant_code=不存在的租户").json()
        self.assertEqual(a, b)

    # ---------------- 3) 向后兼容：不传 lang 逐字段不变 ----------------

    def test_diseases_without_lang_matches_store_and_snapshot(self):
        r = self.client.get(f"/api/v1/cockpit/diseases?tenant_code={TENANT}&limit=5")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(set(body), DISEASES_BODY_KEYS)          # 不得多出 lang
        for p in body["points"]:
            self.assertEqual(set(p), DISEASE_POINT_KEYS)         # 不得多出 disease_name_zh
        body.pop("cockpit_model_version")
        self.assertEqual(body, ck.diseases(TENANT, limit=5))     # 端点 = 存储层原样，零变换

    def test_heat_and_plans_without_lang_keep_old_shape(self):
        h = self.client.get(f"/api/v1/cockpit/heat?tenant_code={TENANT}").json()
        self.assertNotIn("lang", h)
        for row in h["segments"]:
            self.assertEqual(set(row), HEAT_ROW_KEYS)            # 不传 lang → 没有 by_disease
        p = self.client.get("/api/v1/cockpit/segment/plans",
                            params={"tenant_code": TENANT,
                                    "segment_id": "Doha Corniche"}).json()
        self.assertNotIn("lang", p)
        for row in p["slices"]:
            self.assertEqual(set(row), PLAN_SLICE_KEYS)

    # ---------------- 3) 传 lang：本地化 + 保留原值 ----------------

    def test_diseases_lang_en(self):
        b = self.client.get(f"/api/v1/cockpit/diseases?tenant_code={TENANT}&limit=200&lang=en").json()
        self.assertEqual(b["lang"], "en")
        names = {p["disease_name"] for p in b["points"]}
        zh_names = {p["disease_name_zh"] for p in b["points"]}
        self.assertTrue(names & {"Pothole", "Transverse crack", "Transverse crack patch"})
        self.assertTrue(zh_names & {"坑槽", "横向裂缝", "横向裂缝补丁"})
        self.assertFalse([n for n in names if n in DISPLAYS])    # 全英文，没有漏翻
        for p in b["points"]:
            self.assertEqual(p["disease_name"], i18n.translate_name(p["disease_name_zh"], "en"))
            self.assertTrue(p["disease_name"].strip())           # 绝不空串

    def test_diseases_lang_ar_and_zh(self):
        ar = self.client.get(f"/api/v1/cockpit/diseases?tenant_code={TENANT}&limit=200&lang=ar").json()
        self.assertEqual(ar["lang"], "ar")
        self.assertIn("حفرة", {p["disease_name"] for p in ar["points"]})
        for p in ar["points"]:
            self.assertEqual(p["disease_name"], i18n.translate_name(p["disease_name_zh"], "ar"))
        zh = self.client.get(f"/api/v1/cockpit/diseases?tenant_code={TENANT}&limit=200&lang=zh").json()
        self.assertEqual(zh["lang"], "zh")
        for p in zh["points"]:                                   # zh：原名一字不改
            self.assertEqual(p["disease_name"], p["disease_name_zh"])
            self.assertIn(p["disease_name"], DISPLAYS)

    def test_disease_detail_and_prediction_lang(self):
        rid = self.client.get(f"/api/v1/cockpit/diseases?tenant_code={TENANT}&limit=1").json()["points"][0]["risk_id"]
        d = self.client.get(f"/api/v1/cockpit/disease?tenant_code={TENANT}&risk_id={rid}&lang=ar").json()
        self.assertEqual(d["lang"], "ar")
        dis = d["disease"]
        self.assertEqual(dis["disease_name"], i18n.translate_name(dis["disease_name_zh"], "ar"))
        self.assertEqual(dis["level_name"], i18n.levels("ar")[dis["risk_level"]])
        self.assertEqual(dis["level_name_zh"], ZH_LEVELS[dis["risk_level"]])
        # 病害编码 / 等级号 / 经纬度等**数据字段**不受语言影响
        self.assertEqual(dis["risk_id"], rid)
        self.assertTrue(dis["disease_code"])

        pr = self.client.get(f"/api/v1/cockpit/disease/prediction?tenant_code={TENANT}"
                             f"&risk_id={rid}&lang=en").json()
        self.assertEqual(pr["lang"], "en")
        self.assertEqual(pr["disease"]["level_name"], i18n.levels("en")[pr["disease"]["risk_level"]])
        self.assertIn("assumptions", pr)
        self.assertEqual(sorted(c["plan_code"] for c in pr["curves"]),
                         ["economic", "none", "performance"])

    def test_aggregations_lang_include_localized_names(self):
        """聚合端点（heat / stake-curve / plans）的病害构成也本地化"""
        h = self.client.get(f"/api/v1/cockpit/heat?tenant_code={TENANT}&lang=en").json()
        self.assertEqual(h["lang"], "en")
        for row in h["segments"]:
            self.assertEqual(set(row), HEAT_ROW_KEYS | {"by_disease"})
            for item in row["by_disease"]:
                self.assertEqual(item["disease_name"],
                                 i18n.translate_name(item["disease_name_zh"], "en"))
                self.assertTrue(item["disease_name"].strip())

        sc = self.client.get(f"/api/v1/cockpit/stake-curve?tenant_code={TENANT}&lang=ar").json()
        for pt in sc["points"]:
            self.assertIn("by_disease_detail", pt)
            self.assertTrue(pt["by_disease"])                    # 旧字段（码→计数）原样保留
            for item in pt["by_disease_detail"]:
                self.assertEqual(item["disease_name"],
                                 i18n.translate_name(item["disease_name_zh"], "ar"))

        pl = self.client.get("/api/v1/cockpit/segment/plans",
                             params={"tenant_code": TENANT, "segment_id": "Doha Corniche",
                                     "lang": "en"}).json()
        self.assertEqual(pl["lang"], "en")
        seen = False
        for row in pl["slices"]:
            self.assertEqual(set(row), PLAN_SLICE_KEYS | {"by_disease"})
            for item in row["by_disease"]:
                seen = True
                self.assertEqual(item["disease_name"],
                                 i18n.translate_name(item["disease_name_zh"], "en"))
        self.assertTrue(seen)

    def test_overview_and_segment_and_slice_lang(self):
        o = self.client.get(f"/api/v1/cockpit/overview?tenant_code={TENANT}&lang=en").json()
        self.assertEqual(o["lang"], "en")
        for item in o["by_disease"]:
            self.assertEqual(item["disease_name"], i18n.translate_name(item["disease_name_zh"], "en"))
        seg = self.client.get("/api/v1/cockpit/segment",
                              params={"tenant_code": TENANT,
                                      "segment_id": "Doha Corniche", "lang": "en"}).json()
        self.assertEqual(seg["lang"], "en")
        for item in seg["by_disease"]:
            self.assertEqual(item["disease_name"], i18n.translate_name(item["disease_name_zh"], "en"))
        for img in seg["images"]:                                # 图片序列里的病名同样本地化
            self.assertEqual(img["disease_name"], i18n.translate_name(img["disease_name_zh"], "en"))

        # 注：`slice_id` 形如 `Doha Corniche#0000`，`#` 在裸 URL 里会被当 fragment → 必须用 params
        sid = self.client.get("/api/v1/cockpit/segment/plans",
                              params={"tenant_code": TENANT,
                                      "segment_id": "Doha Corniche"}).json()["slices"][0]["slice_id"]
        sl = self.client.get("/api/v1/cockpit/slice",
                             params={"tenant_code": TENANT, "slice_id": sid, "lang": "en"}).json()
        self.assertEqual(sl["lang"], "en")
        for item in sl["by_disease"]:
            self.assertEqual(item["disease_name"], i18n.translate_name(item["disease_name_zh"], "en"))

    def test_invalid_lang_falls_back_to_legacy(self):
        """非法 lang（如 xx / 空串）→ 走旧行为：不本地化、不回显 lang"""
        for qs in ("lang=xx", "lang=", ""):
            b = self.client.get(f"/api/v1/cockpit/diseases?tenant_code={TENANT}&limit=2&{qs}").json()
            self.assertNotIn("lang", b)
            self.assertTrue(all("disease_name_zh" not in p for p in b["points"]))

    # ---------------- 4) 租户隔离（红线，不得被本次改动削弱） ----------------

    def test_cross_tenant_risk_id_still_404(self):
        rid = self.client.get(f"/api/v1/cockpit/diseases?tenant_code={TENANT}&limit=1").json()["points"][0]["risk_id"]
        # 本租户查得到
        self.assertEqual(self.client.get(
            f"/api/v1/cockpit/disease?tenant_code={TENANT}&risk_id={rid}").status_code, 200)
        # 跨租户（另一个真实存在的租户）→ 404，且带不带 lang 都一样
        for qs in ("", "&lang=en", "&lang=ar"):
            r = self.client.get(f"/api/v1/cockpit/disease?tenant_code={OTHER_TENANT}&risk_id={rid}{qs}")
            self.assertEqual(r.status_code, 404, qs)
            r2 = self.client.get(f"/api/v1/cockpit/disease/prediction?tenant_code={OTHER_TENANT}"
                                 f"&risk_id={rid}{qs}")
            self.assertEqual(r2.status_code, 404, qs)
        # 未知租户仍然是 400（`_require_tenant` 口径未变）
        self.assertEqual(self.client.get(
            f"/api/v1/cockpit/disease?tenant_code=no_such_tenant&risk_id={rid}").status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
