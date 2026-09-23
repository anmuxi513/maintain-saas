# -*- coding: utf-8 -*-
"""区域判定引擎（v3 第零步 `cause_region.py`）单测 —— pytest 版，不依赖 DB / LLM / 网络。

全部用**构造的指标 dict**（不用气象表、不用数据库），覆盖：
湿润型 → 湿润多雨区；干旱+极端高温 → 干旱高温沙漠区 且范式为 event；
冻融 ≥30 → 优先级规则 1 命中；多重命中；关键指标缺失 → 低置信度 + 请求人工指定；
包 profile 提供的指标被使用（来源留痕 = pack）；mock 数据不得压过包校准值。

运行：
    cd services/maintain-saas
    python -m pytest tests/test_cause_region.py -q
"""
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.services import cause_pack as cp        # noqa: E402
from app.services import cause_region as cr      # noqa: E402

PACKS_DIR = BASE / "packs"
TESTS_PACKS_DIR = BASE / "tests" / "packs"

# 湿润多雨（湖南型）：年降雨 1435.6mm / 雨日 160 / 夏季最高 34℃ / 日温差 8.5 / 冻融 20 次
WET_METRICS = {
    "annual_rainfall_mm": 1435.6,
    "annual_rain_days": 160,
    "summer_mean_max_temp_c": 34.0,
    "mean_diurnal_range_c": 8.5,
    "annual_freeze_thaw_cycles": 20.0,
    "_years": 12,
}

# 干旱高温沙漠（海湾型）：年降雨 75mm / 雨日 8 / 夏季最高 45℃ / 日温差 24 / 无冻融
ARID_METRICS = {
    "annual_rainfall_mm": 75.0,
    "annual_rain_days": 8,
    "summer_mean_max_temp_c": 45.0,
    "mean_diurnal_range_c": 24.0,
    "annual_freeze_thaw_cycles": 0,
    "_years": 12,
}


@pytest.fixture(scope="module")
def kernel_packs():
    """无区域事实 → 只加载内核（判定逻辑全部来自内核判据）。"""
    reg = cp.Registry([PACKS_DIR])       # 只扫仓库内置包，不受本机私有 local/packs 影响
    packs, rejected = cp.select(reg, {}, None)
    assert rejected == []
    return packs


@pytest.fixture(scope="module")
def demo_packs_and_merged():
    """内核 + 验收夹具包 demo-x（包提供本地校准值）。"""
    reg = cp.Registry([PACKS_DIR, TESTS_PACKS_DIR])
    packs, _ = cp.select(reg, {"country": "DEMO", "climate_type": ["干旱高温沙漠区"]}, ["demo-x"])
    return packs, cp.merge(packs)


def detect(metrics, packs, merged=None, **kw):
    return cr.detect(metrics, packs, merged or {}, **kw)


# ---------------------------------------------------------------- 气候类型判定

def test_湿润型指标判定为湿润多雨区(kernel_packs):
    r = detect(WET_METRICS, kernel_packs)
    assert r["climate_type"] == "湿润多雨区"
    assert r["climate_type_multi"] == ["湿润多雨区"]
    assert r["paradigm_id"] == "humid_quantile"
    assert r["rainfall_method"] == "quantile"              # 湿润区用分位数，不用事件型
    assert "分位数" in r["threshold_system"]
    assert r["main_controls"] == ["降雨"]
    assert "[5] 降雨主导" in r["determination_rules_hit"]
    assert r["determination_confidence"] == "高"           # 5/5 指标齐全 + 12 年
    assert r["determination_years"] == 12
    assert r["determination_metric_sources"]["annual_rainfall_mm"] == "data"
    assert r["determination_inputs"]["annual_rainfall_mm"] == 1435.6
    assert r["overlay_features"] == []                     # 无叠加特征证据时不臆造


def test_干旱加极端高温判定为干旱高温沙漠区且范式为event(kernel_packs):
    r = detect(ARID_METRICS, kernel_packs)
    assert r["climate_type"] == "干旱高温沙漠区"
    assert r["paradigm_id"] == "arid_event"
    assert r["rainfall_method"] == "event"                 # 干旱区必须事件型
    assert "事件型" in r["threshold_system"]
    assert "[2] 干旱+极端高温" in r["determination_rules_hit"]
    assert r["main_controls"] == ["温度", "地质"]
    assert r["determination_rules_hit"] == ["[2] 干旱+极端高温"]   # 规则 3（≤40℃）不命中


def test_冻融达到30次命中优先级规则1且主控含冻融(kernel_packs):
    metrics = {"annual_rainfall_mm": 600.0, "annual_rain_days": 90,
               "summer_mean_max_temp_c": 30.0, "mean_diurnal_range_c": 11.0,
               "annual_freeze_thaw_cycles": 45.0, "_years": 12}
    r = detect(metrics, kernel_packs)
    assert "[1] 冻融优先叠加" in r["determination_rules_hit"]
    assert "冻融" in r["main_controls"]
    assert r["determination_rules_hit"][0].startswith("[1]")      # 规则按 order 升序
    assert r["climate_type"] == "半湿润过渡区"


def test_多重命中时climate_type_multi列出全部类型(kernel_packs):
    metrics = {"annual_rainfall_mm": 600.0, "annual_rain_days": 90,
               "summer_mean_max_temp_c": 30.0, "mean_diurnal_range_c": 11.0,
               "annual_freeze_thaw_cycles": 45.0, "_years": 12}
    r = detect(metrics, kernel_packs)
    assert len(r["climate_type_multi"]) >= 2
    assert "半湿润过渡区" in r["climate_type_multi"]
    assert "季节性冻融区" in r["climate_type_multi"]
    assert r["climate_type"] == r["climate_type_multi"][0]
    assert "[6] 半湿润过渡" in r["determination_rules_hit"]


def test_冻融低于阈值不命中规则1(kernel_packs):
    r = detect(WET_METRICS, kernel_packs)                  # 冻融 20 < 30
    assert not any("冻融优先叠加" in h for h in r["determination_rules_hit"])
    assert "冻融" not in r["main_controls"]


# ---------------------------------------------------------------- 数据缺失降级

def test_关键指标缺失判定低置信度并请求人工指定(kernel_packs):
    r = detect({}, kernel_packs)
    assert r["determination_confidence"] == "低"
    assert "人工指定" in r["note"]
    assert "不得臆测" in r["note"]
    assert r["climate_type"] == "未判定"
    assert r["climate_type_multi"] == []
    assert r["determination_rules_hit"] == []
    assert r["main_controls"] == []
    assert r["data_missing"]                              # 缺失清单必须列出
    assert r["determination_inputs"] == {}


def test_仅有降雨指标不足以支持高置信度(kernel_packs):
    r = detect({"annual_rainfall_mm": 1435.6, "annual_rain_days": 160}, kernel_packs)
    assert r["determination_confidence"] == "低"          # 缺气温 → 关键气象指标不齐

    r2 = detect({"annual_rainfall_mm": 1435.6, "annual_rain_days": 160,
                 "summer_mean_max_temp_c": 34.0}, kernel_packs)
    assert r2["determination_confidence"] == "中"         # 降雨+气温可得 → 中
    assert r2["climate_type"] == "湿润多雨区"


def test_年限不足10年会在note中声明(kernel_packs):
    metrics = dict(WET_METRICS, _years=6)
    r = detect(metrics, kernel_packs)
    assert r["determination_confidence"] == "中"          # 年限不足 → 降到中
    assert "6 年" in r["note"] and "<10 年" in r["note"]


def test_数据可得性清单按范式给出缺口(kernel_packs):
    r = detect(ARID_METRICS, kernel_packs, data_availability={"rainfall": True, "temperature": True})
    checklist = {c["key"]: c for c in r["data_checklist"]}
    assert set(checklist) >= {"rainfall", "temperature", "diurnal_range", "humidity", "wind_sand", "geology"}
    assert checklist["rainfall"]["available"] is True
    assert checklist["rainfall"]["name"] == "降雨序列（事件型）"
    # 昼夜温差由区域指标兜底视为可得，湿度/风沙/管网等仍缺失
    assert checklist["diurnal_range"]["available"] is True
    assert checklist["humidity"]["available"] is False
    assert checklist["wind_sand"]["available"] is False
    assert "相对湿度/结露" in r["data_missing"]
    assert "本范式必需但缺失的数据" in r["note"]


# ---------------------------------------------------------------- 包校准值

def test_包profile提供的指标被使用且来源留痕为pack(demo_packs_and_merged):
    packs, merged = demo_packs_and_merged
    r = detect({}, packs, merged)                          # 无实测数据 → 全靠包校准值
    src = r["determination_metric_sources"]
    assert src["annual_rainfall_mm"] == "pack"
    assert src["summer_mean_max_temp_c"] == "pack"
    assert r["determination_inputs"]["annual_rainfall_mm"] == 75
    assert r["climate_type"] == "干旱高温沙漠区"
    assert r["rainfall_method"] == "event"
    assert r["region_pack_ids"] == ["demo-x"]
    assert "demo-x@1.0.0" in r["region_package"]
    assert "profile.annual_rainfall_mm=75" in r["calibration_note"]


def test_mock数据不得压过包校准值(demo_packs_and_merged):
    packs, merged = demo_packs_and_merged
    r = detect(WET_METRICS, packs, merged, data_source="mock")
    assert r["determination_metric_sources"]["annual_rainfall_mm"] == "pack"
    assert r["determination_inputs"]["annual_rainfall_mm"] == 75
    assert r["climate_type"] == "干旱高温沙漠区"            # 合成数据没有把区域判成湿润
    assert "mock" in r["note"]


def test_实测数据优先且与包值冲突时留痕(demo_packs_and_merged):
    packs, merged = demo_packs_and_merged
    r = detect(WET_METRICS, packs, merged)                 # data_source 默认 real
    assert r["determination_metric_sources"]["annual_rainfall_mm"] == "data"
    assert r["determination_inputs"]["annual_rainfall_mm"] == 1435.6
    assert r["climate_type"] == "湿润多雨区"
    assert "与包校准值冲突" in r["calibration_note"]
    assert "annual_rainfall_mm" in r["calibration_note"]


def test_人工指定优先于实测与包校准值(demo_packs_and_merged):
    packs, merged = demo_packs_and_merged
    r = detect(WET_METRICS, packs, merged, manual={"annual_rainfall_mm": 500.0})
    assert r["determination_metric_sources"]["annual_rainfall_mm"] == "manual"
    assert r["determination_inputs"]["annual_rainfall_mm"] == 500.0


def test_叠加特征来自facts与指标(kernel_packs):
    metrics = dict(ARID_METRICS, wind_sand_days=60.0, soil_salt_pct=1.2,
                   distance_to_coast_km=3.0, groundwater_depth_m=1.5)
    r = detect(metrics, kernel_packs)
    assert "风沙" in r["overlay_features"]
    assert "沿海盐渍" in r["overlay_features"]
    assert "高地下水位" in r["overlay_features"]
    ev = {e["name"]: e for e in r["overlay_evidence"]}
    assert ev["风沙"]["fields"] == ["wind_sand_days"]
    assert ev["风沙"]["pack"] == "_kernel@3.0.0"           # 无地区包时归内核


# ---------------------------------------------------------------- 气象指标计算

def test_metrics_from_weather按年计算指标():
    rows = [
        {"day": "2025-01-01", "tmax": 10.0, "tmin": 0.0, "rainfall_mm": 0.0, "is_freeze_thaw": True},
        {"day": "2025-01-02", "tmax": 8.0, "tmin": -2.0, "rainfall_mm": 12.0, "is_freeze_thaw": True},
        {"day": "2025-01-03", "tmax": 6.0, "tmin": 1.0, "rainfall_mm": 5.0},
    ]
    m = cr.metrics_from_weather(rows)
    assert m["annual_rainfall_mm"] == 17.0
    assert m["annual_rain_days"] == 2.0                    # 0.1mm 以上记雨日
    assert m["annual_freeze_thaw_cycles"] == 2.0
    assert m["summer_mean_max_temp_c"] == 8.0
    assert m["mean_diurnal_range_c"] == 8.3
    assert m["coldest_month_temp_c"] == -0.3
    assert m["extreme_max_temp_c"] == 10.0
    assert m["_years"] == 1
    assert m["_first_month"] == "(2025, 1)" and m["_last_month"] == "(2025, 1)"
    assert cr.metrics_from_weather([]) == {}


def test_metrics_from_weather忽略无日期行并均摊多年():
    rows = [
        {"day": "2024-01-01", "tmax": 10.0, "tmin": 0.0, "rainfall_mm": 30.0},
        {"day": "2025-01-01", "tmax": 10.0, "tmin": 0.0, "rainfall_mm": 10.0},
        {"day": "无日期", "tmax": 99.0, "tmin": 0.0, "rainfall_mm": 999.0},
        {"rainfall_mm": 999.0},
    ]
    m = cr.metrics_from_weather(rows)
    assert m["_years"] == 2
    assert m["annual_rainfall_mm"] == 20.0                 # (30 + 10) / 2 年
    assert m["extreme_max_temp_c"] == 10.0                 # 脏数据（99℃）不参与
    assert cr.metrics_from_weather([{"day": "无日期"}]) == {}


# ---------------------------------------------------------------- 一站式入口

def test_detect_for_features一站式入口不依赖数据库():
    rows = [{"day": f"2025-01-{d:02d}", "tmax": 20.0, "tmin": 8.0, "rainfall_mm": 1.0}
            for d in range(1, 11)]
    region, merged, packs = cr.detect_for_features(
        {"data_availability": {"rainfall": True, "temperature": True}},
        tenant_packs=None, weather_rows=rows, registry=cp.Registry([PACKS_DIR]))
    assert packs[0].id == cp.KERNEL_ID
    assert region["packs_rejected"] == []
    assert region["determination_years"] == 1
    assert region["determination_metric_sources"]["annual_rainfall_mm"] == "data"
    assert merged["profile"] == {}
    # 10 天数据不足以支撑任一气候类型 → 判定与范式都必须留痕可查
    assert region["note"]
    assert region["analysis_paradigm"]
