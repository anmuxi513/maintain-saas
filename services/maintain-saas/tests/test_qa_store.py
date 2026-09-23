# -*- coding: utf-8 -*-
"""阶段 7 `/api/v1/qa/*` 契约测试（`docs/卡塔尔大屏-API契约-阶段7.md`）。

    cd services/maintain-saas && python -m pytest tests/test_qa_store.py -q

数据源
------
本组用例断言的是**真实卡塔尔演示库**（`qa-demo`，`qa_*` 表只存在于 PostgreSQL），
因此模块级 fixture 会把 `app.db` 临时指向该库、跑完还原 —— 既有的 SQLite 用例不受影响：

- 外部已把 `DB_URL` 指到 PG（部署/CI）→ 直接用它，不做任何事；
- 默认（SQLite）→ 仅在本模块用例执行期间把 `db._DB_URL` / `db._IS_PG` 切到
  `QA_TEST_DB_URL`（默认本地 5433 演示库），结束后还原原值；
- PG 不可达 → 整模块 skip（不误报失败）。

覆盖
----
16 个接口各 ≥1 个 happy-path + 边界（缺 `tenant_code` → 422；未知租户/工单号/方案码/
设备码/病害号 → 404；`lang=en|ar` 返回非中文名），并含交付要求的 **16 条硬断言**。
"""
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

#: 卡塔尔演示库（可用环境变量覆盖，便于换环境跑）
QA_TEST_DSN = os.environ.get(
    "QA_TEST_DB_URL", "postgresql://maintain:maintain123@127.0.0.1:5433/maintain")
TENANT = "qa-demo"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db as _db  # noqa: E402
from app.main import app as _app  # noqa: E402
from app.services import qa_store as qa  # noqa: E402

#: 成因 6 轴固定顺序（雷达图按序绘制）
AXES = ("traffic", "climate", "aging", "construction", "drainage", "subgrade")
GRADES = {"优", "良", "中", "次", "差"}
RESOURCE_TYPES = ("material", "machine", "labor", "tool")


@pytest.fixture(scope="module", autouse=True)
def _qa_pg():
    """把 `app.db` 临时指向卡塔尔演示库（仅本模块生效，结束还原）

    说明：`app/db.py` 只在导入时 `_IS_PG` 为真才 `import psycopg2`，而本模块可能是
    在 SQLite 配置下被导入的（既有用例都跑 SQLite），所以切换后端时必须把 psycopg2
    显式注入 `app.db` 的模块命名空间，否则 `get_conn()` 会 `NameError`。
    """
    saved = (_db._DB_URL, _db._IS_PG)
    if not _db.is_pg():
        try:
            import psycopg2
            import psycopg2.extras
            conn = psycopg2.connect(QA_TEST_DSN)
            conn.close()
        except Exception as e:  # pragma: no cover
            pytest.skip(f"卡塔尔演示库不可用（{QA_TEST_DSN}）：{e}")
        _db.psycopg2 = psycopg2
        _db._DB_URL = QA_TEST_DSN
        _db._IS_PG = True
    yield
    _db._DB_URL, _db._IS_PG = saved


@pytest.fixture(scope="module")
def client():
    with TestClient(_app) as c:
        yield c


def get(client, path, **params):
    """统一取数：默认带 tenant_code，非 200 直接失败（并回显响应体便于定位）"""
    q = {"tenant_code": TENANT}
    q.update({k: v for k, v in params.items() if v is not None})
    r = client.get(path, params=q)
    assert r.status_code == 200, f"{path} → {r.status_code} {r.text[:400]}"
    return r.json()


def num(x):
    return float(x)


# ============================== 0. 边界：缺 tenant_code → 422 ==============================

#: (path, 该接口除 tenant_code 外的必填参数)
REQUIRED_PARAMS = [
    ("/api/v1/qa/road-condition", {}),
    ("/api/v1/qa/maintenance-history", {}),
    ("/api/v1/qa/maintenance-order", {"order_no": "QA-MO-202602-0006"}),
    ("/api/v1/qa/plan-resources", {"plan_code": "QA-LONG-ECON"}),
    ("/api/v1/qa/plan-cost", {}),
    ("/api/v1/qa/facility/inventory", {}),
    ("/api/v1/qa/facility/status", {}),
    ("/api/v1/qa/facility/links", {}),
    ("/api/v1/qa/facility/device", {"device_code": "QAD-ALWAKALAT-CCTV-01"}),
    ("/api/v1/qa/cause/features", {}),
    ("/api/v1/qa/cause/datasets", {}),
    ("/api/v1/qa/predict", {}),
    ("/api/v1/qa/predict/alerts", {}),
    ("/api/v1/qa/disease-evolution", {}),
    ("/api/v1/qa/road-segments", {}),
    ("/api/v1/qa/facility/points", {}),
]


@pytest.mark.parametrize("path,extra", REQUIRED_PARAMS)
def test_boundary_missing_tenant_code_422(client, path, extra):
    """缺 `tenant_code` → 422（契约通用约定，16 个接口全部适用）"""
    r = client.get(path, params=extra)
    assert r.status_code == 422, f"{path} → {r.status_code}"


@pytest.mark.parametrize("path,extra", REQUIRED_PARAMS)
def test_boundary_unknown_tenant_404(client, path, extra):
    """未知 `tenant_code` → 404（契约通用约定）"""
    params = dict(extra)
    params["tenant_code"] = "__no_such_tenant__"
    r = client.get(path, params=params)
    assert r.status_code == 404, f"{path} → {r.status_code} {r.text[:200]}"


def test_boundary_unknown_business_ids_404(client):
    """未知 工单号 / 方案码 / 设备码 / 病害号 → 404"""
    for path, key, val in (
        ("/api/v1/qa/maintenance-order", "order_no", "QA-MO-NO-SUCH-ORDER"),
        ("/api/v1/qa/plan-resources", "plan_code", "QA-NO-SUCH-PLAN"),
        ("/api/v1/qa/facility/device", "device_code", "DEV-NO-SUCH-DEVICE"),
        ("/api/v1/qa/disease-evolution", "risk_id", "9999999999999999"),
    ):
        r = client.get(path, params={"tenant_code": TENANT, key: val})
        assert r.status_code == 404, f"{path} {key}={val} → {r.status_code}"


def test_boundary_invalid_lang_falls_back_to_zh(client):
    """非法 `lang` → 回落 zh，不报错、不返回空串"""
    r = get(client, "/api/v1/qa/road-condition", lang="fr", limit=1)
    item = r["items"][0]
    assert item["main_disease_name"]  # 非空
    assert item["main_disease_name"] == qa.road_condition(
        TENANT, limit=1)["items"][0]["main_disease_name"]
    assert r["lang"] == "zh"


def test_boundary_lang_en_ar_not_chinese(client):
    """`lang=en` / `lang=ar` 能返回非中文展示名（三语真实生效）"""
    zh = get(client, "/api/v1/qa/facility/status", limit=1)["items"][0]
    en = get(client, "/api/v1/qa/facility/status", lang="en", limit=1)["items"][0]
    ar = get(client, "/api/v1/qa/facility/status", lang="ar", limit=1)["items"][0]
    assert en["device_type_name"] != zh["device_type_name"]
    assert ar["device_type_name"] != zh["device_type_name"]
    assert en["device_type_name"] == "StreetLight Pole"          # 词典 en 列
    assert en["status_name"] == "Warning"                        # 设备状态三语
    assert ar["status_name"] == "تحذير"

    # 病害名三语（road-condition 的 main_disease_name 走 disease 域）
    d_en = get(client, "/api/v1/qa/road-condition", lang="en", limit=1)["items"][0]
    d_ar = get(client, "/api/v1/qa/road-condition", lang="ar", limit=1)["items"][0]
    assert d_en["main_disease_name"] != d_ar["main_disease_name"]
    assert all(ord(ch) < 128 for ch in d_en["main_disease_name"])      # en 非中文
    assert not all(ord(ch) < 128 for ch in d_ar["main_disease_name"])  # ar 非 ASCII

    # 工单类型 / 方案型 / 状态三语
    h_en = get(client, "/api/v1/qa/maintenance-history", lang="en", limit=1)["items"][0]
    assert h_en["order_type_name"] and all(ord(c) < 128 for c in h_en["order_type_name"])


# ============================== 1. /road-condition ==============================

def test_assert01_road_condition_1020_and_grades(client):
    """硬断言 1：/road-condition 分页 total=1020，items 的 composite_grade ∈ {优,良,中,次,差}"""
    r = get(client, "/api/v1/qa/road-condition", limit=50)
    assert r["total"] == 1020
    assert len(r["items"]) == 50
    for it in r["items"]:
        assert it["composite_grade"] in GRADES
        assert it["main_disease_name"]           # 三语解析非空
        assert it["composite_score"] is not None
    # 分页上限 500（契约）
    r500 = get(client, "/api/v1/qa/road-condition", limit=500)
    assert len(r500["items"]) == 500
    # grade 过滤生效
    rg = get(client, "/api/v1/qa/road-condition", grade="优", limit=20)
    assert rg["total"] > 0 and all(i["composite_grade"] == "优" for i in rg["items"])
    assert r["model_version"] == "qc-v1.0"
    assert r["summary"]["grade_dist"] == {"优": 457, "良": 238, "中": 110,
                                          "次": 70, "差": 145}


# ============================== 2. /maintenance-history ==============================

def test_assert02_maintenance_history_236_four_types(client):
    """硬断言 2：/maintenance-history 236 条，order_type 覆盖四种"""
    r = get(client, "/api/v1/qa/maintenance-history", limit=500)
    assert r["total"] == 236
    assert len(r["items"]) == 236
    types = {i["order_type"] for i in r["items"]}
    assert {"disease_repair", "overlay", "preventive", "routine"} <= types
    assert all(i["order_type_name"] for i in r["items"])
    assert all(i["status_name"] for i in r["items"])
    # 过滤：类型 / 状态 / 时间窗
    ro = get(client, "/api/v1/qa/maintenance-history", order_type="overlay", limit=500)
    assert ro["total"] == 24 and all(i["order_type"] == "overlay" for i in ro["items"])
    rd = get(client, "/api/v1/qa/maintenance-history", **{
        "from": "2026-01-01", "to": "2026-12-31", "limit": 500})
    assert rd["total"] > 0
    assert all(i["plan_date"] >= "2026-01-01" for i in rd["items"])


# ============================== 3. /maintenance-order ==============================

def test_assert03_order_cost_recomputable(client):
    """硬断言 3：QA-MO-202602-0006 的 direct_amount = Σ四类金额，且 total = round(direct×1.18, 2)"""
    r = get(client, "/api/v1/qa/maintenance-order", order_no="QA-MO-202602-0006")
    cost = r["cost"]
    res = r["resources"]
    four = sum(num(x["amount"]) for k in RESOURCE_TYPES for x in res[k])
    assert abs(num(cost["direct_amount"]) - four) <= 0.01, (cost["direct_amount"], four)
    assert abs(num(cost["total_amount"]) - round(num(cost["direct_amount"]) * 1.18, 2)) <= 0.01
    assert abs(num(cost["indirect_amount"])
               - round(num(cost["direct_amount"]) * 0.18, 2)) <= 0.01
    assert abs(sum(num(cost[f"{k}_amount"]) for k in RESOURCE_TYPES)
               - num(cost["direct_amount"])) <= 0.01
    assert num(cost["indirect_rate"]) == 0.18
    # 流转 / 明细（该工单 5 条流转、0 条明细 —— 如实返回）
    assert [f["seq"] for f in r["flow"]] == [1, 2, 3, 4, 5]
    assert r["flow"][0]["operate_name"] == "任务派发"
    assert r["order"]["order_no"] == "QA-MO-202602-0006"
    assert r["order"]["flow_count"] == 5
    assert r["items"] == []


def test_assert04_resources_always_four_keys(client):
    """硬断言 4：resources 恒含 material/machine/labor/tool 四个键（空也要有键）"""
    r = get(client, "/api/v1/qa/maintenance-order", order_no="QA-MO-202602-0006")
    assert set(r["resources"].keys()) >= set(RESOURCE_TYPES)
    # 多抽几个工单（含四类都非空与可能有空类的）逐一校验
    for order in get(client, "/api/v1/qa/maintenance-history", limit=12)["items"]:
        o = get(client, "/api/v1/qa/maintenance-order", order_no=order["order_no"])
        assert set(o["resources"].keys()) >= set(RESOURCE_TYPES), order["order_no"]
        assert all(isinstance(o["resources"][k], list) for k in RESOURCE_TYPES)


# ============================== 4. /plan-resources ==============================

def test_assert05_plan_resources_sum_equals_unit_cost(client):
    """硬断言 5：全部 30 个 plan_code 的 Σ(qty×unit_rate) == unit_cost（容差 0.01）"""
    plans = get(client, "/api/v1/qa/plan-cost")["items"]
    assert len(plans) == 30
    for p in plans:
        r = get(client, "/api/v1/qa/plan-resources", plan_code=p["plan_code"])
        total = sum(num(x["qty_per_unit"]) * num(x["unit_rate"])
                    for k in RESOURCE_TYPES for x in r["resources"][k])
        assert abs(total - num(r["plan"]["unit_cost"])) <= 0.01, \
            (p["plan_code"], total, r["plan"]["unit_cost"])
        assert set(r["resources"].keys()) >= set(RESOURCE_TYPES)


# ============================== 5. /plan-cost ==============================

def test_assert06_plan_cost_30_and_three_type_monotonic(client):
    """硬断言 6：/plan-cost 30 条，同病种 unit_cost 严格 经济<性能<长远"""
    r = get(client, "/api/v1/qa/plan-cost")
    assert r["total"] == 30 and len(r["items"]) == 30
    by_disease = {}
    for it in r["items"]:
        by_disease.setdefault(it["disease_code"], {})[it["plan_type"]] = num(it["unit_cost"])
        assert it["plan_type_name"] and it["disease_name"]
    assert len(by_disease) == 10                      # 10 个病种 × 三型
    for disease, m in by_disease.items():
        assert set(m) == {"economic", "performance", "longterm"}, disease
        assert m["economic"] < m["performance"] < m["longterm"], (disease, m)
    # disease_code 过滤
    rf = get(client, "/api/v1/qa/plan-cost", disease_code="poth")
    assert rf["total"] == 3


# ============================== 6/7. 设施盘点与状态 ==============================

def test_assert07_facility_inventory_1296(client):
    """硬断言 7：/facility/inventory 1296 条"""
    r = get(client, "/api/v1/qa/facility/inventory", limit=50)
    assert r["total"] == 1296
    assert len(r["items"]) == 50
    it = r["items"][0]
    assert it["category_name"] and it["sub_category_name"]
    assert len(r["summary"]["by_category"]) >= 7
    assert r["summary"]["by_road"]
    # 过滤
    rc = get(client, "/api/v1/qa/facility/inventory", category="Signages", limit=5)
    assert rc["total"] == 700 and all(i["category"] == "Signages" for i in rc["items"])


def test_assert08_facility_status_438_and_status_dist_keys(client):
    """硬断言 8：/facility/status 438 条，status_dist 四个状态键都在"""
    r = get(client, "/api/v1/qa/facility/status", limit=50)
    assert r["total"] == 438
    assert len(r["items"]) == 50
    dist = r["summary"]["status_dist"]
    for k in ("normal", "warning", "fault", "offline"):
        assert k in dist, f"status_dist 缺键 {k}"
    assert sum(dist.values()) == 438
    assert r["summary"]["by_type"]
    assert all(i["device_type_name"] and i["status_name"] for i in r["items"])
    rs = get(client, "/api/v1/qa/facility/status", status="fault", limit=500)
    assert rs["total"] == 5 and all(i["status"] == "fault" for i in rs["items"])


# ============================== 8. /facility/links ==============================

def _links(client, **kw):
    r = get(client, "/api/v1/qa/facility/links", **kw)
    return {g["device_type"]: g for g in r["groups"]}, r


def test_assert09_links_contains_nine_device_types(client):
    """硬断言 9：/facility/links 必须包含 9 类 device_type"""
    g, _ = _links(client)
    need = {"StreetLight Pole", "StreetLight FeederPillar", "Induction Loop",
            "Magnetometer Detection System", "Microwave Vehicle Detection System",
            "Overhead Vehicle Detection System", "CCTV Camera",
            "Pan Tilt Zoom CCTV Camera", "License Plate Reader"}
    assert need <= set(g.keys()), need - set(g.keys())
    for dt in need:
        assert g[dt]["items"], f"{dt} 无设备"
        assert g[dt]["items"][0]["device_type_name"]
        assert g[dt]["title"] and g[dt]["metric_name"]
        assert len(g[dt]["items"]) <= 20                     # 每类最多 20 个
    # 车流 4 类都要有 series
    for dt in ("Induction Loop", "Magnetometer Detection System",
               "Microwave Vehicle Detection System", "Overhead Vehicle Detection System"):
        assert g[dt]["items"][0]["series"], f"{dt} 缺 series"


def test_assert10_ptz_capable_and_presets(client):
    """硬断言 10：PTZ 那条 ptz_capable==true 且 preset_count>0"""
    g, _ = _links(client)
    ptz = g["Pan Tilt Zoom CCTV Camera"]
    assert ptz["ptz_capable"] is True
    assert int(ptz["preset_count"]) > 0
    assert all(i["ptz_capable"] is True and int(i["preset_count"]) > 0 for i in ptz["items"])


def test_assert11_plate_recent_plates_20_desc(client):
    """硬断言 11：车牌那条 recent_plates 恰好 20 条，且按 recognize_time 倒序"""
    g, _ = _links(client)
    plates = g["License Plate Reader"]["recent_plates"]
    assert len(plates) == 20, len(plates)
    times = [p["recognize_time"] for p in plates]
    assert times == sorted(times, reverse=True)
    assert all(p["plate"] and p["plate_country"] for p in plates)


def test_assert12_camera_stream_urls(client):
    """硬断言 12：CCTV 与 PTZ 两类都有非空 stream_url"""
    g, r = _links(client)
    for dt in ("CCTV Camera", "Pan Tilt Zoom CCTV Camera"):
        assert g[dt]["stream_url"], f"{dt} 缺 stream_url"
        assert g[dt]["stream_url"].startswith("/static/qa-cctv/")
        assert all(i["stream_url"] for i in g[dt]["items"])
    # device_type 过滤
    g1, _ = _links(client, device_type="Induction Loop")
    assert set(g1.keys()) == {"Induction Loop"}


# ============================== 9. /facility/device ==============================

def test_facility_device_detail(client):
    """⑨ 单设备：台账 + 遥测（按指标）+ 事件 + 车牌"""
    r = get(client, "/api/v1/qa/facility/device", device_code="QAD-ALWAKALAT-CCTV-01")
    d = r["device"]
    assert d["device_code"] == "QAD-ALWAKALAT-CCTV-01"
    assert d["device_type"] == "CCTV Camera"
    assert d["stream_url"].startswith("/static/qa-cctv/")
    assert r["telemetry"].get("uptime_pct")
    assert len(r["telemetry"]["uptime_pct"]) > 0
    assert r["recent_plates"] == []          # CCTV 不是车牌设备 → 如实空表

    r2 = get(client, "/api/v1/qa/facility/device", device_code="QAD-ALKASSARA-LICE-01")
    assert r2["device"]["device_type"] == "License Plate Reader"
    assert len(r2["recent_plates"]) == 20
    ts = [p["recognize_time"] for p in r2["recent_plates"]]
    assert ts == sorted(ts, reverse=True)
    assert r2["telemetry"].get("plate_count")


# ============================== 10. /cause/features ==============================

def test_assert13_cause_features_six_axes(client):
    """硬断言 13：每条 axes 正好 6 条、顺序固定，且 Σcontrib == cause_score/100"""
    r = get(client, "/api/v1/qa/cause/features", limit=500)
    assert r["total"] == 1020
    assert len(r["items"]) == 500
    assert [a["axis"] for a in r["axis_meta"]] == list(AXES)
    for it in r["items"]:
        axes = it["axes"]
        assert len(axes) == 6, it["segment_code"]
        assert tuple(a["axis"] for a in axes) == AXES, it["segment_code"]
        for a in axes:
            assert a["axis_name"]
            assert 0.0 <= num(a["factor"]) <= 1.0
            assert 0.0 <= num(a["weight"]) <= 1.0
        assert abs(sum(num(a["contrib"]) for a in axes)
                   - num(it["cause_score"]) / 100.0) <= 0.01, it["segment_code"]
        assert it["main_cause"] in AXES
        assert it["main_cause_name"]
        assert it["calibrated_to"] == "measured_pci"
    # 过滤
    one = get(client, "/api/v1/qa/cause/features", segment_code="3588_1")
    assert one["total"] == 1 and one["items"][0]["segment_code"] == "3588_1"


# ============================== 11. /cause/datasets ==============================

def test_assert14_cause_datasets_six_keys(client):
    """硬断言 14：/cause/datasets 返回 6 条，key 覆盖 6 类"""
    r = get(client, "/api/v1/qa/cause/datasets")
    assert len(r["datasets"]) == 6
    assert {d["key"] for d in r["datasets"]} == set(AXES)
    for d in r["datasets"]:
        assert d["name"] and d["source"].startswith("qa_")
        assert d["rows"] > 0
        assert d["stats"], d["key"]
        assert d["samples"], d["key"]
        assert len(d["samples"]) <= 5


# ============================== 12. /predict ==============================

def test_assert15_predict_four_scenarios_37_months(client):
    """硬断言 15：每条 series 含 4 个情景，每个情景 37 条（month_offset 0..36）"""
    r = get(client, "/api/v1/qa/predict", limit=3)
    assert r["total"] == 1020
    assert len(r["items"]) == 3
    assert {s["scenario"] for s in r["scenarios"]} == {"no_repair", "economic",
                                                       "performance", "longterm"}
    for it in r["items"]:
        assert set(it["series"].keys()) == {"no_repair", "economic", "performance", "longterm"}
        for sc, arr in it["series"].items():
            assert len(arr) == 37, (it["segment_code"], sc, len(arr))
            assert [p["month_offset"] for p in arr] == list(range(37))
            assert all(p["predict_month"] for p in arr)
        assert set(it["pci_at_36"]) == {"no_repair", "economic", "performance", "longterm"}
        assert it["stake_start"]
        assert it["pci_now"] == it["series"]["no_repair"][0]["pci"]
        assert it["pci_at_36"]["no_repair"] == it["series"]["no_repair"][36]["pci"]


# ============================== 13/14. 预警与演化 ==============================

def test_assert16_alerts_and_evolution(client):
    """硬断言 16：/predict/alerts 与 /disease-evolution 都能返回数据；expected_month ∈ [1,36]"""
    a = get(client, "/api/v1/qa/predict/alerts", limit=50)
    assert a["total"] > 0 and len(a["items"]) == 50
    assert a["summary"]["by_level"] and a["summary"]["by_type"]
    for it in a["items"]:
        assert it["alert_type_name"]
        assert it["alert_level"] in ("warn", "high", "critical")
        assert 1 <= it["trigger_month"] <= 36
        assert it["recommended_plan"]
    # 过滤
    af = get(client, "/api/v1/qa/predict/alerts", alert_type="pci_below_60", limit=500)
    assert af["total"] == 113 and all(i["alert_type"] == "pci_below_60" for i in af["items"])

    e = get(client, "/api/v1/qa/disease-evolution", limit=50)
    assert e["total"] > 0 and e["items"]
    seen = 0
    for it in e["items"]:
        assert it["defect_risk_id"]
        assert it["current_disease"] and it["current_disease_name"]
        assert it["severity_name"]
        assert it["chain"]
        for c in it["chain"]:
            assert 1 <= c["expected_month"] <= 36
            assert c["from_disease_name"] and c["to_disease_name"]
            assert c["edge_type_name"]
            assert c["seq"] >= 1
            seen += 1
    assert seen > 0
    # 单条取值（首个病害号）也可查
    rid = e["items"][0]["defect_risk_id"]
    one = get(client, "/api/v1/qa/disease-evolution", risk_id=rid)
    assert one["total"] == 1 and one["items"][0]["defect_risk_id"] == rid


# ============================== 15/16. 地球屏图层 ==============================

def test_road_segments_geometry_and_roads(client):
    """⑮ 路网层：1020 段真几何（`[lon, lat]`）+ 分路汇总"""
    r = get(client, "/api/v1/qa/road-segments")
    assert r["total"] == 1020 and len(r["items"]) == 1020
    it = r["items"][0]
    assert len(it["coordinates"]) >= 2
    lon, lat = it["coordinates"][0]
    assert 50.0 < lon < 52.0 and 24.0 < lat < 26.5, (lon, lat)   # 卡塔尔经纬度范围
    assert it["composite_grade"] in GRADES
    assert any(i["is_branch"] for i in r["items"])               # 支线也要返回
    assert len(r["roads"]) == 8
    road = r["roads"][0]
    assert road["segment_count"] > 0 and road["mainline_len_m"] > 0
    assert road["road_name_ar"]
    # road_name 过滤
    rk = get(client, "/api/v1/qa/road-segments", road_name="AL_Kassarat")
    assert rk["total"] == 121 and len(rk["roads"]) == 1


def test_facility_points_layer(client):
    """⑯ 设施点层：438 台设备（含经纬度与状态）"""
    r = get(client, "/api/v1/qa/facility/points")
    assert r["total"] == 438 and len(r["items"]) == 438
    it = r["items"][0]
    assert 50.0 < num(it["longitude"]) < 52.0
    assert 24.0 < num(it["latitude"]) < 26.5
    assert it["device_type_name"] and it["status_name"]
    # device_type 过滤（前端只画某一类时用）
    rf = get(client, "/api/v1/qa/facility/points", device_type="CCTV Camera")
    assert rf["total"] == 48 and all(i["device_type"] == "CCTV Camera" for i in rf["items"])


# ============================== 17/18. 地球屏图层（补充契约 §15/§16 硬断言） ==============================

#: 卡塔尔（多哈）路网/设施包络：经度 51.3~51.5、纬度 25.1~25.3
LON_RANGE = (51.3, 51.5)
LAT_RANGE = (25.1, 25.3)
#: 设施功能分组必须覆盖的 6 类（契约 §16 的 function_group）
FUNCTION_GROUPS = ("light", "power", "traffic", "camera", "plate", "sign")


def test_assert17_road_segments_geometry_strict(client):
    """硬断言 17：/road-segments 1020 条；每条 coordinates ≥2 点、每点 2 个 float 且落在
    51.3~51.5 / 25.1~25.3；roads 恰好 8 条（且不得返回 WKT）"""
    r = get(client, "/api/v1/qa/road-segments")
    assert r["total"] == 1020
    assert len(r["items"]) == 1020
    branch = 0
    pts = 0
    for it in r["items"]:
        # 几何必须是数组，不得是 WKT 字符串
        for k in ("geometry", "wkt", "geom_geojson", "geom"):
            assert k not in it, f"{it['segment_code']} 不应返回 {k}"
        coords = it["coordinates"]
        assert isinstance(coords, list), it["segment_code"]
        assert len(coords) >= 2, it["segment_code"]
        for p in coords:
            assert isinstance(p, list) and len(p) == 2, (it["segment_code"], p)
            lon, lat = p
            assert isinstance(lon, float) and isinstance(lat, float), (it["segment_code"], p)
            assert LON_RANGE[0] <= lon <= LON_RANGE[1], (it["segment_code"], lon)
            assert LAT_RANGE[0] <= lat <= LAT_RANGE[1], (it["segment_code"], lat)
        pts += len(coords)
        branch += 1 if it["is_branch"] else 0
    assert pts > 1020                      # 折线合计点数远多于段数
    assert branch > 0                      # 支线也要返回
    assert len(r["roads"]) == 8
    assert sum(x["segment_count"] for x in r["roads"]) == 1020
    for road in r["roads"]:
        assert road["road_name"] and road["road_name_ar"]
        assert road["segment_count"] > 0 and road["mainline_len_m"] > 0
        assert road["avg_pci"] > 0


def test_assert18_facility_points_438_and_function_groups(client):
    """硬断言 18：/facility/points 438 条，function_group 覆盖 light/power/traffic/camera/plate/sign"""
    r = get(client, "/api/v1/qa/facility/points")
    assert r["total"] == 438
    assert len(r["items"]) == 438
    groups = {i["function_group"] for i in r["items"]}
    missing = [g for g in FUNCTION_GROUPS if g not in groups]
    assert not missing, f"function_group 缺：{missing}（实际 {sorted(groups)}）"
    by_group = {}
    for it in r["items"]:
        by_group[it["function_group"]] = by_group.get(it["function_group"], 0) + 1
        assert it["device_code"] and it["device_type"] and it["device_type_name"]
        assert it["status"] in ("normal", "warning", "fault", "offline")
        assert LON_RANGE[0] <= num(it["longitude"]) <= LON_RANGE[1]
        assert LAT_RANGE[0] <= num(it["latitude"]) <= LAT_RANGE[1]
    assert sum(by_group.values()) == 438
    assert by_group["light"] == 288 and by_group["camera"] == 64
    assert by_group["plate"] == 24 and by_group["power"] == 4 and by_group["sign"] == 2


# ============================== 词典层单测（不走 HTTP） ==============================

def test_store_dict_resolution_never_empty():
    """三语解析统一入口：命中取词典、未命中回落原始值、空值给空串（绝不臆造）"""
    conn = _db.get_conn()
    try:
        cur = _db.dict_cursor(conn)
        assert qa._t(cur, "disease", "long", "zh") == "纵向裂缝"
        assert qa._t(cur, "disease", "long", "en") == "Longitudinal Crack"
        assert qa._t(cur, "disease", "long", "ar")                      # 阿语非空
        assert qa._t(cur, "disease", "long", "") == "纵向裂缝"           # 缺省 zh
        assert qa._t(cur, "unit", "m2", "en") == "m2"
        assert qa._t(cur, "order_type", "overlay", "zh") == "罩面大修"
        # 未命中 → 原始值（非空）
        assert qa._t(cur, "disease", "no_such_code", "en") == "no_such_code"
        # 空 → 空串
        assert qa._t(cur, "disease", None, "en") == ""
        assert qa._t(cur, "disease", "   ", "en") == ""
    finally:
        conn.close()


def test_store_list_endpoints_do_not_full_scan():
    """性能约束：15 万行的 `qa_predict_index` 必须按段分页取数（不整表拉取）"""
    out = qa.predict(TENANT, limit=2)
    assert out["total"] == 1020
    assert len(out["items"]) == 2
    assert sum(len(v) for v in out["items"][0]["series"].values()) == 148


def test_plan_and_method_name_i18n_default_lang_is_zh(client):
    """方案名/工艺名三语：**缺省 lang（`""`）必须与库内中文字面逐字一致**

    回归守卫：`lang=""` 是契约缺省值，任何"按 lang 取模板/术语"的实现都必须先归一化，
    否则缺省路径会 KeyError（曾发生过一次，四个接口全 500）。
    """
    zh = get(client, "/api/v1/qa/plan-cost")["items"][0]
    en = get(client, "/api/v1/qa/plan-cost", lang="en")["items"][0]
    ar = get(client, "/api/v1/qa/plan-cost", lang="ar")["items"][0]
    assert zh["plan_name"] == "ALLG 经济型方案"          # 库内原值，未被改写
    assert zh["plan_type_name"] == "经济型"
    assert en["plan_name"] and en["plan_name"] != zh["plan_name"]
    assert ar["plan_name"] and ar["plan_name"] != zh["plan_name"]

    p_zh = get(client, "/api/v1/qa/plan-resources", plan_code="QA-RUT-LONG")["plan"]
    p_en = get(client, "/api/v1/qa/plan-resources", plan_code="QA-RUT-LONG", lang="en")["plan"]
    assert p_zh["plan_name"] == "RUT 长远型方案"
    assert p_zh["method"] == "铣刨 60mm + AC 重铺 + 基层处理"   # 库内原值
    assert p_en["method"] and p_en["plan_name"]
    # 工单侧（`_order_item` 走的也是同一对函数）缺省 lang 同样不得报错
    h_zh = get(client, "/api/v1/qa/maintenance-history", limit=1)["items"][0]
    assert h_zh["plan_name"]
    h_en = get(client, "/api/v1/qa/maintenance-history", lang="en", limit=1)["items"][0]
    assert h_en["plan_name"]


# ============================== 19+. 三语完整性（EN/AR 展示字段不得留中文） ==============================

import re  # noqa: E402

CJK = re.compile(r"[\u4e00-\u9fff]")
ARABIC = re.compile(r"[\u0600-\u06ff]")

#: 与验收脚本口径一致：这些键是**展示字段**；裸 `_grade`/`unit`/`road_name` 等是码/标识，不计入
DISPLAY_KEY_SUFFIX = ("_name", "name", "title", "label", "method", "plan_name", "trigger",
                      "summary", "spec", "detail", "operate_name", "recommended_plan_name",
                      "handle_result", "layer_desc")
#: 码/标识字段（平台惯例 code + code_name 成对出现；`*_zh` 是**故意保留的原始值**）
CODE_KEYS = {"unit", "order_type", "status", "plan_type", "severity", "alert_type", "edge_type",
             "scenario", "metric", "axis", "currency", "source", "category", "sub_category",
             "device_type", "function_group", "defect_type", "from_disease", "to_disease",
             "current_disease", "main_disease", "main_cause", "plan_code", "disease_code",
             "kind", "surface_type", "road_name", "stake", "segment_code", "model_version",
             "calibrated_to", "data_source", "remark", "provider_zh"}


def collect_display(obj, path="", out=None):
    """递归收集"展示字段"（键名以展示后缀结尾，且不是码/原始值字段）"""
    out = [] if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}" if path else k
            leaf = k
            if isinstance(v, str) and v.strip():
                if leaf.endswith("_zh") or leaf.endswith("_grade") and not leaf.endswith("_grade_name"):
                    continue
                if leaf in CODE_KEYS:
                    continue
                if any(leaf == s or leaf.endswith("_" + s) for s in DISPLAY_KEY_SUFFIX):
                    out.append((p, v))
            else:
                collect_display(v, p, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:6]):
            collect_display(v, f"{path}[{i}]", out)
    return out


#: 16 个接口的 EN/AR 三语体检参数（覆盖契约全部接口）
I18N_CASES = [
    ("/api/v1/qa/road-condition", {"limit": 3}),
    ("/api/v1/qa/maintenance-history", {"limit": 5}),
    ("/api/v1/qa/maintenance-order", {"order_no": "QA-MO-202508-0001"}),
    ("/api/v1/qa/plan-resources", {"plan_code": "QA-ALLG-LONG"}),
    ("/api/v1/qa/plan-cost", {"limit": 30}),
    ("/api/v1/qa/facility/inventory", {"limit": 5}),
    ("/api/v1/qa/facility/status", {"limit": 5}),
    ("/api/v1/qa/facility/links", {}),
    ("/api/v1/qa/facility/device", {"device_code": "QAD-ALKASSARA-LICE-01"}),
    ("/api/v1/qa/cause/features", {"limit": 3}),
    ("/api/v1/qa/cause/datasets", {}),
    ("/api/v1/qa/predict", {"limit": 2}),
    ("/api/v1/qa/predict/alerts", {"limit": 5}),
    ("/api/v1/qa/disease-evolution", {"limit": 5}),
    ("/api/v1/qa/road-segments", {"road_name": "AL_Kassarat"}),
    ("/api/v1/qa/facility/points", {"device_type": "License Plate Reader"}),
]


@pytest.mark.parametrize("path,params", I18N_CASES)
def test_i18n_display_fields_have_no_chinese(client, path, params):
    """EN/AR 下**所有展示字段**不得残留中文（16 个接口逐一普查）

    覆盖用户点名的字段类：`*_name` / `title` / `method` / `plan_name` / `trigger` /
    `summary` / `spec` / `detail` / `operate_name` / `recommended_plan_name` / `layer_desc` …；
    码字段（`*_grade` / `unit` / `road_name` …）与 `*_zh` 原始值对不计入 —— 与
    `local/backup/oneoff/verify_qatar_phase7_api.py` 第 9 节的口径一致。
    """
    for lang in ("en", "ar"):
        d = get(client, path, lang=lang, **params)
        disp = collect_display(d)
        bad = [(p, v[:24]) for p, v in disp if CJK.search(v)]
        assert not bad, f"{path} lang={lang} 展示字段残留中文：{bad[:5]}"
    # AR 必须真的出现阿拉伯文（否则等于没翻）
    disp_ar = collect_display(get(client, path, lang="ar", **params))
    assert not disp_ar or any(ARABIC.search(v) for _, v in disp_ar), f"{path} AR 无阿拉伯文"


def test_i18n_grade_name_translated(client):
    """等级：`composite_grade_name` 三语（EN 非中文 / AR 有阿拉伯文），且 EN 值符合预期

    说明：裸 `composite_grade`（`差`/`优`…）是**库内码值**（也是 `?grade=` 过滤参数取值），
    按平台惯例与 `*_name` 成对出现，故保持原样；展示字段是 `composite_grade_name`。
    """
    zh = get(client, "/api/v1/qa/road-condition", grade="差", limit=1)["items"][0]
    en = get(client, "/api/v1/qa/road-condition", grade="差", lang="en", limit=1)["items"][0]
    ar = get(client, "/api/v1/qa/road-condition", grade="差", lang="ar", limit=1)["items"][0]
    assert zh["composite_grade"] == "差" and zh["composite_grade_name"] == "差"
    assert en["composite_grade_name"] == "Very poor"
    assert not CJK.search(en["composite_grade_name"])
    assert ARABIC.search(ar["composite_grade_name"])
    # 全 5 档都有三语名（EN 与 zh 都不同）
    for g in ("优", "良", "中", "次", "差"):
        e = get(client, "/api/v1/qa/road-condition", grade=g, lang="en", limit=1)["items"][0]
        assert not CJK.search(e["composite_grade_name"]), (g, e["composite_grade_name"])
    # 地球屏路网层同样带三语等级名
    seg_en = get(client, "/api/v1/qa/road-segments", road_name="AL_Kassarat",
                 lang="en")["items"][0]
    assert seg_en["composite_grade_name"] and not CJK.search(seg_en["composite_grade_name"])


def test_i18n_all_30_plans_name_and_method(client):
    """30 个方案的 `plan_name` 与 `method`：EN/AR 必须翻译（含 `铣刨 NNmm + AC 重铺 …`）

    `/plan-cost` 一次就返回 30 个方案的 plan_name 与 method，故用 3 次请求覆盖全部 30 条，
    再对 `/plan-resources` 抽 3 个方案核对同名字段（两条路径走的是同一对拼装函数）。
    """
    zh = get(client, "/api/v1/qa/plan-cost", limit=30)["items"]
    en = get(client, "/api/v1/qa/plan-cost", lang="en", limit=30)["items"]
    ar = get(client, "/api/v1/qa/plan-cost", lang="ar", limit=30)["items"]
    assert len(zh) == len(en) == len(ar) == 30
    for z, e, a in zip(zh, en, ar):
        code = z["plan_code"]
        assert e["plan_code"] == code and a["plan_code"] == code
        assert not CJK.search(e["plan_name"]), (code, e["plan_name"])
        assert not CJK.search(a["plan_name"]), (code, a["plan_name"])
        assert not CJK.search(e["method"]), (code, z["method"], e["method"])
        assert not CJK.search(a["method"]), (code, z["method"], a["method"])
        assert e["plan_name"] != z["plan_name"] and a["plan_name"] != z["plan_name"]
        assert e["method"] != z["method"] and a["method"] != z["method"]
    # 带厚度的铣刨 + AC 重铺（用户点名的例子）逐个核对
    by_code = {x["plan_code"]: x for x in en}
    assert by_code["QA-ALLG-LONG"]["method"] == \
        "Milling 50 mm + AC resurfacing + Marking restoration"
    assert by_code["QA-RUT-LONG"]["method"] == \
        "Milling 60 mm + AC resurfacing + Base course treatment"
    assert not CJK.search(by_code["QA-RUT-LONG"]["plan_name"])
    # `/plan-resources` 侧抽 3 个方案（同名字段 + spec）：缺省 zh 必须与 /plan-cost 一致
    by_code_zh = {x["plan_code"]: x for x in zh}
    for code in ("QA-LONG-ECON", "QA-RUT-LONG", "QA-POTH-PERF"):
        z = get(client, "/api/v1/qa/plan-resources", plan_code=code)["plan"]
        e = get(client, "/api/v1/qa/plan-resources", plan_code=code, lang="en")["plan"]
        a = get(client, "/api/v1/qa/plan-resources", plan_code=code, lang="ar")["plan"]
        assert z["plan_name"] == by_code_zh[code]["plan_name"]      # 两接口 zh 口径一致
        assert not CJK.search(e["plan_name"]) and not CJK.search(a["plan_name"])
        assert not CJK.search(e["method"]) and not CJK.search(a["method"])


def test_i18n_trigger_provider_resource_summary(client):
    """其余展示名：演化 trigger、责任单位 provider、资源名/规格、遥测单位与 summary"""
    # 演化触发原因
    dev = get(client, "/api/v1/qa/disease-evolution", lang="en", limit=3)
    trg = {c["trigger"] for it in dev["items"] for c in it["chain"]}
    assert trg and all(not CJK.search(t) for t in trg), trg
    assert any(ARABIC.search(c["trigger"]) for it in
               get(client, "/api/v1/qa/disease-evolution", lang="ar", limit=3)["items"]
               for c in it["chain"])

    # 工单流转动作 / 结果（EN 非中文）
    mo = get(client, "/api/v1/qa/maintenance-order", order_no="QA-MO-202602-0006", lang="en")
    assert all(not CJK.search(f["operate_name"]) for f in mo["flow"])
    assert all(f["handle_result"] is None or not CJK.search(f["handle_result"])
               for f in mo["flow"])
    mo_zh = get(client, "/api/v1/qa/maintenance-order", order_no="QA-MO-202602-0006")
    assert mo_zh["flow"][0]["operate_name"] == "任务派发"      # 缺省 zh 一字未改

    # 资源名与规格（计划侧 + 工单侧）
    pr = get(client, "/api/v1/qa/plan-resources", plan_code="QA-RUT-LONG", lang="en")
    names = [x["resource_name"] for lst in pr["resources"].values() for x in lst]
    specs = [x["spec"] for lst in pr["resources"].values() for x in lst]
    assert names and all(not CJK.search(x) for x in names), names[:4]
    assert specs and all(not CJK.search(x) for x in specs), specs[:4]
    pr_zh = get(client, "/api/v1/qa/plan-resources", plan_code="QA-RUT-LONG")
    assert pr_zh["resources"]["material"][0]["resource_name"] == "AC 沥青混合料"   # 库内原值
    assert pr_zh["resources"]["material"][0]["spec"] == "卡塔尔养护标准 AC 沥青混合料"
    mo_res = get(client, "/api/v1/qa/maintenance-order",
                 order_no="QA-MO-202508-0001", lang="en")["resources"]
    assert all(not CJK.search(x["resource_name"]) for v in mo_res.values() for x in v)

    # 设施责任单位 + 遥测单位 + summary（EN 非中文；AR 有阿拉伯文）
    pts_en = get(client, "/api/v1/qa/facility/points", device_type="License Plate Reader",
                 lang="en")["items"]
    assert pts_en and all(not CJK.search(p["provider"]) for p in pts_en), pts_en[0]["provider"]
    pts_ar = get(client, "/api/v1/qa/facility/points", device_type="License Plate Reader",
                 lang="ar")["items"]
    assert any(ARABIC.search(p["provider"]) for p in pts_ar)
    lk = get(client, "/api/v1/qa/facility/links", lang="en")
    for g in lk["groups"]:
        assert not CJK.search(g["unit"] or ""), (g["device_type"], g["unit"])
        for it in g["items"]:
            assert not CJK.search(it["summary"] or ""), (g["device_type"], it["summary"])
            assert not CJK.search(it["unit"] or ""), (g["device_type"], it["unit"])
    lk_zh = get(client, "/api/v1/qa/facility/links")
    light = {g["device_type"]: g for g in lk_zh["groups"]}["StreetLight Pole"]
    assert light["unit"] == "次/日"                            # 缺省 zh 原值

    # 预警：推荐方案名与 remark 句
    al_en = get(client, "/api/v1/qa/predict/alerts", lang="en", limit=5)["items"]
    assert all(not CJK.search(a["recommended_plan_name"]) for a in al_en)
    assert all(not CJK.search(a["remark"]) for a in al_en), al_en[0]["remark"]
    al_ar = get(client, "/api/v1/qa/predict/alerts", lang="ar", limit=5)["items"]
    assert any(ARABIC.search(a["remark"]) for a in al_ar)
    al_zh = get(client, "/api/v1/qa/predict/alerts", limit=1)["items"][0]
    assert al_zh["remark"].startswith("不修复情景下第")         # 缺省 zh 原句


def test_i18n_datasets_samples_layer_desc(client):
    """`/cause/datasets` 样本里的层位描述（中文封闭词表）也要三语"""
    for lang in ("en", "ar"):
        d = get(client, "/api/v1/qa/cause/datasets", lang=lang)
        construction = [x for x in d["datasets"] if x["key"] == "construction"][0]
        vals = [s["layer_desc"] for s in construction["samples"] if s.get("layer_desc")]
        assert vals, "施工数据集样本为空"
        assert all(not CJK.search(v) for v in vals), (lang, vals)
        assert all(s.get("layer_desc_zh") for s in construction["samples"])  # 原值保留
    zh = get(client, "/api/v1/qa/cause/datasets")["datasets"]
    c_zh = [x for x in zh if x["key"] == "construction"][0]
    assert all(CJK.search(s["layer_desc"]) for s in c_zh["samples"] if s.get("layer_desc"))
