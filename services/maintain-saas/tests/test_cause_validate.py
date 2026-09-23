# -*- coding: utf-8 -*-
"""输出红线校验器（v3 §五 `cause_validate.py`）单测 —— pytest 版，不依赖 DB / LLM / 网络。

先用**程序生成的合法 payload** 断言 0 个 error 级违例，再对故意违规的副本断言
R2 / R3 / R6 / R9 / R10 都能抓到；另附各条红线的单点用例。

运行：
    cd services/maintain-saas
    python -m pytest tests/test_cause_validate.py -q
"""
import copy
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.services import cause_pack as cp        # noqa: E402
from app.services import cause_validate as cvd   # noqa: E402
from app.services import cause_visual as cv      # noqa: E402


@pytest.fixture(scope="module")
def packs():
    reg = cp.Registry([BASE / "packs"])   # 只扫仓库内置包，不受本机私有 local/packs 影响
    selected, _ = cp.select(reg, {}, None)
    return selected


def _region() -> dict:
    return {
        "climate_type": "湿润多雨区",
        "climate_type_multi": ["湿润多雨区"],
        "paradigm_id": "humid_quantile",
        "analysis_paradigm": "湿润区范式",
        "overlay_features": ["岩溶发育"],
        "geology_notes": "",
        "data_missing": [],
        "determination_inputs": {"annual_rainfall_mm": 1435.6, "annual_rain_days": 160,
                                 "summer_mean_max_temp_c": 34.0, "mean_diurnal_range_c": 8.5,
                                 "annual_freeze_thaw_cycles": 20.0},
        "determination_confidence": "高",
        "region_package": "_kernel@3.0.0、demo-x@1.0.0",
        "region_pack_ids": ["demo-x"],
        "threshold_system": "湿润区范式：强降雨按本区域历史分位数（P90 触发）",
        "note": "",
    }


def _feat() -> dict:
    return {
        "segment_id": "G4-K100",
        "disease": {"total": 12, "by_morph": {"坑槽": 8, "网状裂缝": 4}},
        "window": {"start": "2024-01-01", "end": "2025-12-31", "days": 731, "active_days": 400},
        "data_availability": {"rainfall": True, "temperature": True, "holiday": True},
        "lag_scan": {"rainfall": {"significant": True, "pseudo_corr": False,
                                  "peak_lag_r": 0.5, "peak_lag_days": 10}},
        "time_quality": {"verdict": "ok"},
        "maintenance": {},
        "weather_context": {"data_source": "real"},
    }


@pytest.fixture()
def legal_payload(packs) -> dict:
    """一份程序生成的合法 payload（区域判定 + 两张图 + 图注全部由程序算）。"""
    payload = {
        "segment_id": "G4-K100",
        "cause_hypotheses": [
            {"rank": 1, "cause": "降雨入渗软化路基导致坑槽", "confidence": "高",
             "evidence_tags": ["病害形态", "降雨滞后"], "evidence": ["滞后 10 天吻合"]},
            {"rank": 2, "cause": "施工质量缺陷", "confidence": "低",
             "evidence_tags": ["病害形态"], "evidence": ["接缝处渗水"]},
        ],
        "excluded_causes": [],
        "verification_suggestions": [{"priority": "高", "method": "钻芯取样", "target": "确认基层含水率"}],
    }
    payload["region_profile"] = _region()
    payload["visualization"] = cv.build_visualization(payload, _feat(), _region(), {}, {}, packs)
    return payload


def _ids(violations) -> set:
    return {v["id"] for v in violations}


# ---------------------------------------------------------------- 合法 payload

def test_合法payload零error级违例(legal_payload):
    violations = cvd.check(legal_payload)
    summary = cvd.summary(violations)
    assert summary["errors"] == 0, f"合法 payload 不该有 error：{violations}"
    assert summary["warnings"] == 0, f"合法 payload 不该有 warn：{violations}"
    assert [v for v in violations if v["severity"] == "error"] == []


def test_合法payload的图注与图数据自洽(legal_payload):
    """合法 payload 之所以合法：null 维度都登记了、无法判断没分值、图注齐全。"""
    vis = legal_payload["visualization"]
    radar = vis["radar"]
    names = [i["name"] for i in radar["indicator"]]
    values = radar["series"][0]["value"]
    assert len(names) == len(values)
    for i, v in enumerate(values):
        if v is None:
            assert names[i] in radar["null_dims"]
    for s in vis["confidence_bars"]["series"]:
        if s["level"] == "无法判断":
            assert s["confidence"] is None
    for key in ("value_basis", "region", "sample_size", "analysis_unit", "missing_note"):
        assert vis["caption"].get(key)


def test_summary结构与统计(legal_payload):
    violations = cvd.check(legal_payload)
    summary = cvd.summary(violations)
    assert set(summary) == {"errors", "warnings", "ids", "detail"}
    assert summary["errors"] == 0 and summary["ids"] == [] and summary["detail"] == []


# ---------------------------------------------------------------- 故意违规的副本

@pytest.fixture()
def violating_payload(legal_payload) -> dict:
    """在合法 payload 上注入 5 处违规：R2（两种口径）+ R3 + R6 + R9 + R10。"""
    bad = copy.deepcopy(legal_payload)
    radar = bad["visualization"]["radar"]
    names = [i["name"] for i in radar["indicator"]]
    values = radar["series"][0]["value"]

    # R2-a：本来有数据的轴改成 null，但不登记 null_dims
    idx_rain = names.index("降雨")
    assert values[idx_rain] is not None
    values[idx_rain] = None
    # R2-b：已在 null_dims 的轴补 0 分
    idx_null = names.index(radar["null_dims"][0])
    values[idx_null] = 0

    # R3：『无法判断』却给了分值
    bad["visualization"]["confidence_bars"]["series"].append(
        {"cause": "数据不足项", "category": "", "confidence": 0.5,
         "level": "无法判断", "evidence_tags": ["数据不足"], "excluded": False})

    # R6：图注缺项
    bad["visualization"]["caption"]["missing_note"] = ""

    # R9：『高』只有 1 类证据标签
    bad["cause_hypotheses"].append({"cause": "仅一类证据", "confidence": "高",
                                    "evidence_tags": ["病害形态"]})

    # R10：确定性措辞
    bad["cause_hypotheses"][0]["mechanism"] = "可以断定基层含水率过高，必然是降雨所致"
    return bad


def test_违规副本能抓到R2R3R6R9R10(violating_payload):
    violations = cvd.check(violating_payload)
    ids = _ids(violations)
    assert {"R2", "R3", "R6", "R9", "R10"} <= ids, f"漏检：{sorted(ids)}"
    for v in violations:
        if v["id"] in {"R2", "R3", "R6", "R9", "R10"}:
            assert v["severity"] == "error"
    summary = cvd.summary(violations)
    assert summary["errors"] >= 5
    assert set(summary["ids"]) >= {"R2", "R3", "R6", "R9", "R10"}


def test_违规副本的detail可定位(violating_payload):
    violations = cvd.check(violating_payload)
    detail = {v["id"]: " | ".join(x["detail"] for x in violations if x["id"] == v["id"])
              for v in violations}
    assert "未登记 null_dims" in detail["R2"] and "0 分" in detail["R2"]
    assert "数据不足项" in detail["R3"]
    assert "caption.missing_note" in detail["R6"]
    assert "仅一类证据" in detail["R9"]
    assert "可以断定" in detail["R10"] and "必然是" in detail["R10"]
    assert all(v["rule"] for v in violations)          # 每条违例都带红线原文


# ---------------------------------------------------------------- 单条红线

def test_R1_缺区域判定或判定依据为空():
    assert "R1" in _ids(cvd.check({}))
    payload = {"region_profile": {"analysis_paradigm": "湿润区范式", "climate_type": "湿润多雨区"}}
    v = [x for x in cvd.check(payload) if x["id"] == "R1"]
    assert any("determination_inputs" in x["detail"] for x in v)


def test_R2_缺失维度须在null_dims登记():
    vis = {"radar": {"indicator": [{"name": "降雨", "max": 1}, {"name": "地质", "max": 1}],
                     "series": [{"value": [0.5, None]}], "null_dims": []}}
    v = [x for x in cvd.check({"visualization": vis}) if x["id"] == "R2"]
    assert v and "未登记 null_dims" in v[0]["detail"]

    vis["radar"]["null_dims"] = ["地质"]                          # 补 0 同样违规
    vis["radar"]["series"][0]["value"] = [0.5, 0]
    v2 = [x for x in cvd.check({"visualization": vis}) if x["id"] == "R2"]
    assert v2 and "0 分" in v2[0]["detail"]

    vis["radar"]["series"][0]["value"] = [0.5]                    # 长度不一致
    v3 = [x for x in cvd.check({"visualization": vis}) if x["id"] == "R2"]
    assert len(v3) == 1
    assert "长度须一致" in v3[0]["rule"] and "2 vs 1" in v3[0]["detail"]


def test_R3_无法判断必须有分值而其它等级不得缺分值():
    bars = {"confidence_bars": {"series": [
        {"cause": "无法判断项", "level": "无法判断", "confidence": 0.4},
        {"cause": "缺分值项", "level": "中", "confidence": None},
        {"cause": "已排除项", "level": "已排除", "confidence": 0.2},
    ]}}
    v = [x for x in cvd.check({"visualization": bars}) if x["id"] == "R3"]
    detail = " ".join(x["detail"] for x in v)
    assert "无法判断项" in detail and "已排除项" in detail and "缺分值项" in detail
    assert len(v) == 3


def test_R4_已排除方向必须同图列出且有依据():
    payload = {"excluded_causes": [{"cause": "盐蚀", "reason": "无盐渍证据"}],
               "visualization": {"confidence_bars": {"series": [
                   {"cause": "降雨入渗", "level": "中", "confidence": 0.65, "excluded": False}]}}}
    v = [x for x in cvd.check(payload) if x["id"] == "R4"]
    assert v and "无 excluded 条目" in v[0]["detail"]

    payload["visualization"]["confidence_bars"]["series"].append(
        {"cause": "盐蚀", "level": "已排除", "confidence": None, "excluded": True, "evidence_tags": []})
    v2 = [x for x in cvd.check(payload) if x["id"] == "R4"]
    assert v2 and "无依据" in v2[0]["detail"]


def test_R5_不得输出被禁图种():
    payload = {"heatmap": {"cells": []}, "visualization": {"forbidden_charts": ["heatmap"]}}
    v = [x for x in cvd.check(payload) if x["id"] == "R5"]
    assert v and "heatmap" in v[0]["detail"]


def test_R6_图注五要素缺一不得出图():
    caption = {"value_basis": "口径B", "region": "湿润多雨区", "sample_size": "2024（731 天）",
               "analysis_unit": "路段 G4-K100"}                    # 缺 missing_note
    v = [x for x in cvd.check({"visualization": {"caption": caption}}) if x["id"] == "R6"]
    assert len(v) == 1 and "caption.missing_note" in v[0]["detail"]


def test_R7_节假日效应方向不得预设加剧():
    payload = {"holiday_analysis": {"effect_direction": "加剧"}}
    v = [x for x in cvd.check(payload) if x["id"] == "R7"]
    assert len(v) == 2                                             # 缺依据 + 缺共线性控制
    detail = " ".join(x["detail"] for x in v)
    assert "evidence 为空" in detail and "共线性" in detail

    ok = {"holiday_analysis": {"effect_direction": "数据不足"}}
    assert [x for x in cvd.check(ok) if x["id"] == "R7"] == []
    bad_dir = {"holiday_analysis": {"effect_direction": "显著加剧"}}
    assert [x for x in cvd.check(bad_dir) if x["id"] == "R7"]


def test_R8_区域包跨区套用与生效包留痕():
    payload = {"region_profile": {
        "climate_type": "湿润多雨区", "analysis_paradigm": "湿润区范式",
        "determination_inputs": {"annual_rainfall_mm": 1435.6},
        "region_pack_ids": [],
        "packs_rejected": [{"pack": "demo-x@1.0.0", "reason": "forbidden_when 命中（['province']）→ 跨区套用护栏拒绝"}]}}
    v = [x for x in cvd.check(payload) if x["id"] == "R8"]
    assert len(v) == 2
    assert all(x["severity"] == "warn" for x in v)                  # 护栏问题只告警，不阻断
    assert any("forbidden_when" in x["detail"] for x in v)
    assert any("region_pack_ids 为空" in x["detail"] for x in v)


def test_R9_高置信度必须两类以上证据标签():
    payload = {"cause_hypotheses": [
        {"cause": "单标签", "confidence": "高", "evidence_tags": ["病害形态"]},
        {"cause": "重复标签", "confidence": "高", "evidence_tags": ["病害形态", "病害形态"]},
        {"cause": "双标签", "confidence": "高", "evidence_tags": ["病害形态", "降雨滞后"]},
    ]}
    v = [x for x in cvd.check(payload) if x["id"] == "R9"]
    detail = " ".join(x["detail"] for x in v)
    assert len(v) == 2 and "单标签" in detail and "重复标签" in detail and "双标签" not in detail


def test_R10_禁用确定性措辞():
    payload = {"cause_hypotheses": [{"cause": "坑槽", "confidence": "中",
                                     "evidence": ["可以断定是降雨导致"]}]}
    v = [x for x in cvd.check(payload) if x["id"] == "R10"]
    assert v and "可以断定" in v[0]["detail"]
    assert [x for x in cvd.check({"note": "倾向为降雨滞后所致"}) if x["id"] == "R10"] == []


def test_R11_塌陷类结论须核对岩溶与采矿():
    payload = {"disease_summary": {"main_types": ["突发塌陷"]},
               "verification_suggestions": [{"method": "地质雷达探测", "target": "路基下方空洞"}]}
    v = [x for x in cvd.check(payload) if x["id"] == "R11"]
    assert v and v[0]["severity"] == "warn"
    assert "岩溶" in v[0]["detail"] and "采矿" in v[0]["detail"]

    payload["verification_suggestions"].append({"method": "核对岩溶资料与采矿档案", "target": "采空区范围"})
    assert [x for x in cvd.check(payload) if x["id"] == "R11"] == []
