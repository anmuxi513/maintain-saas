# -*- coding: utf-8 -*-
"""可视化计算（v3 §5.3 `cause_visual.py`）单测 —— pytest 版，不依赖 DB / LLM / 网络。

覆盖：缺数据轴置 null 且登记 null_dims；不适用轴从 indicator 删除（不是置 0）；
『无法判断』分值必须为 null；已排除方向同图列出；『高』证据不足降级为『中』；
口径 B 分值公式；地区包矩阵 patch 影响分值；图注五要素非空；渲染红线契约。

运行：
    cd services/maintain-saas
    python -m pytest tests/test_cause_visual.py -q
"""
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.services import cause_pack as cp       # noqa: E402
from app.services import cause_visual as cv     # noqa: E402

TAG_DEFS = {"morph": "病害形态", "temporal": "时间响应", "rain_lag": "降雨滞后",
            "maintenance": "养护记录", "geology": "地质资料"}


@pytest.fixture(scope="module")
def packs():
    """只加载内核（可视化契约由内核固定，地区包不得改渲染规则）。"""
    reg = cp.Registry([BASE / "packs"])   # 只扫仓库内置包，不受本机私有 local/packs 影响
    selected, _ = cp.select(reg, {}, None)
    assert [p.id for p in selected] == [cp.KERNEL_ID]
    return selected


def _feat(**kw) -> dict:
    base = {
        "segment_id": "G4-K100",
        "disease": {"total": 12, "by_morph": {"坑槽": 8, "网状裂缝": 4}},
        "window": {"start": "2024-01-01", "end": "2025-12-31", "days": 731, "active_days": 400},
        "data_availability": {"rainfall": True, "temperature": True, "holiday": True},
        "lag_scan": {},
        "time_quality": {"verdict": "ok"},
        "maintenance": {},
        "weather_context": {"data_source": "real"},
    }
    base.update(kw)
    return base


def _region(paradigm_id: str = "humid_quantile", climate: str = "湿润多雨区",
            overlays=None, metrics=None, **kw) -> dict:
    r = {
        "climate_type": climate,
        "climate_type_multi": [climate],
        "paradigm_id": paradigm_id,
        "analysis_paradigm": "湿润区范式" if paradigm_id == "humid_quantile" else "干旱区范式",
        "overlay_features": list(overlays or []),
        "geology_notes": "",
        "data_missing": [],
        "determination_inputs": dict(metrics or {}),
        "region_package": "_kernel@3.0.0",
        "region_pack_ids": ["demo-x"],
    }
    r.update(kw)
    return r


def _names(radar) -> list:
    return [i["name"] for i in radar["indicator"]]


def _values(radar) -> list:
    return radar["series"][0]["value"]


def _detail(radar) -> dict:
    return {d["axis"]: d for d in radar["detail"]}


# ---------------------------------------------------------------- 雷达图

def test_缺数据轴值为None且在null_dims中(packs):
    radar = cv.build_radar(_feat(), _region(), {}, packs)
    names, values = _names(radar), _values(radar)
    assert len(names) == len(values) == len(radar["detail"])
    # 无区域指标、无叠加特征 → 湿度与地质没有数据
    assert radar["null_dims"] == ["湿度/水汽", "地质"]
    for i, v in enumerate(values):
        if v is None:
            assert names[i] in radar["null_dims"]      # R2：null 必须登记
        else:
            assert isinstance(v, float) and 0.0 <= v <= 1.0
    # 有数据的轴不得出现在 null_dims里
    for i, v in enumerate(values):
        if v is not None:
            assert names[i] not in radar["null_dims"]
    d = _detail(radar)
    assert d["湿度/水汽"]["value"] is None and "无数据" in d["湿度/水汽"]["reason"]
    assert d["地质"]["value"] is None
    assert "不得补 0" in radar["note"]


def test_不适用轴从indicator中删除(packs):
    names = _names(cv.build_radar(_feat(), _region(), {}, packs))
    assert names == ["降雨", "低温/骤降", "高温", "湿度/水汽", "冻融/除冰盐", "节假日/荷载", "地质"]
    assert "昼夜温差" not in names          # 湿润范式不适用 → 删除，而不是置 0
    assert "风沙" not in names
    # 删除 ≠ 置 0：不适用轴既不进 indicator 也不进 null_dims
    assert "昼夜温差" not in cv.build_radar(_feat(), _region(), {}, packs)["null_dims"]


def test_干旱范式适用轴切换(packs):
    metrics = {"mean_diurnal_range_c": 22.0, "wind_sand_days": 60.0,
               "annual_humidity_pct": 45.0, "soil_salt_pct": 1.1}
    radar = cv.build_radar(_feat(), _region("arid_event", "干旱高温沙漠区", metrics=metrics), {}, packs)
    names = _names(radar)
    # 干旱区适用轴：降雨 / 高温 / 昼夜温差 / 湿度 / 风沙 / 节假日荷载 / 地质（内核轴序）
    assert names == ["降雨", "高温", "昼夜温差", "湿度/水汽", "节假日/荷载", "风沙", "地质"]
    assert "昼夜温差" not in radar["null_dims"]      # 干旱区必需，且有指标 → 出图
    assert "风沙" not in radar["null_dims"]          # 风沙轴已进内核契约（2026-09-17 修复）
    assert "低温/骤降" not in names and "冻融/除冰盐" not in names
    assert radar["null_dims"] == []


def test_内核雷达轴定义覆盖全部范式必需轴(packs):
    """每个范式 required_axes 声明的轴都必须在内核 visualization.radar.axes 里有定义，
    否则该维度永远无法出现在雷达图上。
    （2026-09-17 修复：此前缺 wind_sand 轴 → 干旱区『风沙』维度出不了图。）"""
    axes = {a["id"] for a in packs[0].doc("visualization")["radar"]["axes"]}
    for pid, pdef in packs[0].doc("regions")["paradigms"].items():
        missing = set(pdef.get("required_axes") or []) - axes
        assert not missing, f"范式 {pid} 的必需轴缺定义：{missing}"
    assert "wind_sand" in axes and "diurnal_range" in axes


def test_口径B分值公式与明细(packs):
    feat = _feat(lag_scan={"rainfall": {"significant": True, "pseudo_corr": False,
                                        "peak_lag_r": 0.5, "peak_lag_days": 10}})
    radar = cv.build_radar(feat, _region(), {}, packs)
    d = _detail(radar)["降雨"]
    assert d["significance"] == 1.0            # |r|=0.5 记满分
    assert d["lag_fit"] == 1.0                 # 峰值滞后 10 天落在 [7,21] 窗口内
    assert d["mech_fit"] == 0.833              # 坑槽 决定(1.0)×8/12 + 网状裂缝 中(0.5)×4/12
    assert d["value"] == 0.95                  # 0.4×1 + 0.3×1 + 0.3×0.833
    assert _detail(radar)["节假日/荷载"]["value"] == 0.2     # 无显著证据，只有机理项


def test_显著性与滞后明细的口径(packs):
    # 伪相关不参与显著性；不显著不参与滞后吻合
    feat = _feat(lag_scan={"rainfall": {"significant": True, "pseudo_corr": True,
                                        "peak_lag_r": 0.9, "peak_lag_days": 10}})
    d = _detail(cv.build_radar(feat, _region(), {}, packs))["降雨"]
    assert d["significance"] == 0.0 and d["lag_fit"] == 0.0

    # 滞后落在窗口外 → 0.3 分
    feat = _feat(lag_scan={"rainfall": {"significant": True, "pseudo_corr": False,
                                        "peak_lag_r": 0.25, "peak_lag_days": 40}})
    d = _detail(cv.build_radar(feat, _region(), {}, packs))["降雨"]
    assert d["significance"] == 0.5 and d["lag_fit"] == 0.3
    assert d["value"] == round(0.4 * 0.5 + 0.3 * 0.3 + 0.3 * 0.833, 3)


def test_地区包矩阵patch影响机理吻合度(packs):
    base = cv.build_radar(_feat(), _region(), {}, packs)
    patched = cv.build_radar(_feat(), _region(), {"matrix_patch": {"坑槽": {"rainfall": "弱"}}}, packs)
    assert _detail(patched)["降雨"]["mech_fit"] == 0.3      # 弱 0.2×8/12 + 中 0.5×4/12
    assert _detail(patched)["降雨"]["value"] < _detail(base)["降雨"]["value"]


def test_叠加特征让地质维度可用并给满分证据(packs):
    radar = cv.build_radar(_feat(), _region(overlays=["岩溶发育"]), {}, packs)
    assert "地质" not in radar["null_dims"]
    d = _detail(radar)["地质"]
    assert d["significance"] == 1.0 and d["lag_fit"] == 1.0
    assert d["value"] == 0.85                  # 0.4+0.3 + 机理由矩阵给出 0.5
    # 缺数据的轴不得因为"有叠加特征"被补 0
    assert _detail(radar)["湿度/水汽"]["value"] is None


# ---------------------------------------------------------------- 置信度条形图

def test_无法判断的成因分值为null(packs):
    payload = {"cause_hypotheses": [
        {"cause": "降雨入渗软化", "confidence": "无法判断", "evidence_tags": ["病害形态"]}]}
    bars = cv.build_confidence_bars(payload, _feat(), _region(), {}, packs)
    s = bars["series"][0]
    assert s["level"] == "无法判断"
    assert s["confidence"] is None             # R3：不得画成 0 长条
    assert s["excluded"] is False


def test_已排除方向同图列出并置于末尾(packs):
    payload = {
        "cause_hypotheses": [
            {"cause": "降雨入渗", "confidence": "中", "evidence_tags": ["病害形态", "时间响应"]},
            {"cause": "高温车辙", "confidence": "低", "evidence_tags": ["病害形态"]},
        ],
        "excluded_causes": [
            {"cause": "施工质量缺陷", "reason": "该段 3 年内无养护与施工记录"},
            {"cause": "盐蚀", "reason": ""},
        ],
    }
    bars = cv.build_confidence_bars(payload, _feat(), _region(), {}, packs)
    excluded = [s for s in bars["series"] if s["excluded"]]
    assert len(excluded) == 2
    assert {s["cause"] for s in excluded} == {"施工质量缺陷", "盐蚀"}
    assert all(s["level"] == "已排除" and s["confidence"] is None for s in excluded)
    assert excluded[0]["evidence_tags"] == ["该段 3 年内无养护与施工记录"]
    assert excluded[1]["evidence_tags"] == ["排除依据未给出"]      # 不给依据也要留痕
    assert [s["excluded"] for s in bars["series"]][-2:] == [True, True]
    # 有分值的成因按分值降序在前
    assert [s["cause"] for s in bars["series"]][:2] == ["降雨入渗", "高温车辙"]


def test_高置信度证据不足自动降级为中(packs):
    payload = {"cause_hypotheses": [
        {"cause": "仅一类证据", "confidence": "高", "evidence_tags": ["病害形态"]},
        {"cause": "重复标签", "confidence": "高", "evidence_tags": ["病害形态", "病害形态"]},
        {"cause": "两类证据", "confidence": "高", "evidence_tags": ["病害形态", "地质资料"]},
    ]}
    bars = cv.build_confidence_bars(payload, _feat(), _region(), {}, packs)
    got = {s["cause"]: s for s in bars["series"]}
    assert got["仅一类证据"]["level"] == "中"                     # R9：不虚报
    assert got["仅一类证据"]["confidence"] == 0.65
    assert got["重复标签"]["level"] == "中"                       # 去重后仍只有 1 类
    assert got["两类证据"]["level"] == "高"
    assert got["两类证据"]["confidence"] == 0.9                   # 0.8 + 0.05×2


def test_证据标签缺省时用程序证据补齐且最多2条(packs):
    feat = _feat(lag_scan={"rainfall": {"significant": True, "pseudo_corr": False}},
                 maintenance={"has_maintenance_history": True})
    region = _region(overlays=["岩溶发育"])
    bars = cv.build_confidence_bars(
        {"cause_hypotheses": [{"cause": "无标签成因", "confidence": "中"}]}, feat, region, {}, packs)
    s = bars["series"][0]
    assert s["evidence_tags"] == ["病害形态", "时间响应"]          # 程序证据最多补 2 条
    assert "病害形态" in bars["evidence_tag_vocabulary"]
    assert "地质资料" in bars["evidence_tag_vocabulary"]
    assert bars["level_colors"]["无法判断"] and bars["render_rules"]
    assert "等级基线" in bars["score_rule"]


def test_程序证据标签的取值规则(packs):
    # 全部生效：形态 / 时间响应 / 降雨滞后 / 养护记录 / 地质资料
    full = _feat(lag_scan={"rainfall": {"significant": True, "pseudo_corr": False}},
                 maintenance={"has_maintenance_history": True})
    assert cv._program_tags(full, _region(overlays=["岩溶发育"]), TAG_DEFS) == [
        "病害形态", "时间响应", "降雨滞后", "养护记录", "地质资料"]
    # 时间可信度为 batch（批次导入）时不得用时间证据
    batch = _feat(lag_scan={"rainfall": {"significant": True, "pseudo_corr": False}},
                  time_quality={"verdict": "batch"})
    assert cv._program_tags(batch, _region(), TAG_DEFS) == ["病害形态"]
    # 伪相关不算证据
    pseudo = _feat(lag_scan={"rainfall": {"significant": True, "pseudo_corr": True}})
    assert cv._program_tags(pseudo, _region(), TAG_DEFS) == ["病害形态"]
    # 无任何证据时返回空（调用方再兜底成『病害形态』）
    assert cv._program_tags({"disease": {}, "lag_scan": {}, "maintenance": {}},
                            _region(), TAG_DEFS) == []


# ---------------------------------------------------------------- 组装与图注

def _payload(confidence: str = "中", tags=None) -> dict:
    return {
        "segment_id": "G4-K100",
        "cause_hypotheses": [{"cause": "降雨入渗软化路基", "confidence": confidence,
                              "evidence_tags": tags if tags is not None else ["病害形态", "降雨滞后"]}],
        "excluded_causes": [{"cause": "施工质量缺陷", "reason": "无施工记录"}],
    }


def test_图注五要素非空(packs):
    vis = cv.build_visualization(_payload(), _feat(), _region(overlays=["岩溶发育"]), {}, {}, packs)
    caption = vis["caption"]
    assert set(caption) == {"value_basis", "region", "sample_size", "analysis_unit", "missing_note"}
    for key, text in caption.items():
        assert isinstance(text, str) and text.strip(), f"caption.{key} 为空"
    assert "G4-K100" in caption["analysis_unit"]
    assert "2024-01-01" in caption["sample_size"] and "731" in caption["sample_size"]
    assert "湿润多雨区" in caption["region"] and "岩溶发育" in caption["region"]
    assert "口径" in caption["value_basis"] or "综合显著度" in caption["value_basis"]
    assert "留缺口" in caption["missing_note"]


def test_可视化契约_两张图与红线清单(packs):
    vis = cv.build_visualization(_payload(), _feat(), _region(), {}, {}, packs)
    assert vis["charts_allowed"] == ["radar", "confidence_bars"]
    assert vis["forbidden_charts"] == ["heatmap"]          # R5：不得出热力图
    assert vis["render_hint"] == "echarts" and vis["color_scheme"]
    assert set(vis) >= {"radar", "confidence_bars", "caption"}
    assert vis["radar"]["chart_type"] == "radar" and vis["confidence_bars"]["chart_type"] == "bar"
    assert vis["radar"]["value_basis"] == "B综合显著度评分"
    rules = " ".join(str(r) for r in vis["redlines"])
    assert len(vis["redlines"]) == 7
    assert "不得补 0" in rules                     # R2
    assert "虚线空框" in rules                     # R3
    assert "已排除方向必须同图列出" in rules         # R4
    assert "只出雷达图与置信度条形图两张" in rules   # R5
    assert "图注缺一不得出图" in rules              # R6
    assert "≥2 类" in rules                        # R9
    assert "heatmap" not in vis                    # R5：payload 里不得出现被禁图种


def test_缺数据轴的图注缺失清单与雷达一致(packs):
    region = _region(data_missing=["年相对湿度", "土壤化学"])
    vis = cv.build_visualization(_payload(), _feat(), region, {}, {}, packs)
    missing = vis["caption"]["missing_note"]
    for name in vis["radar"]["null_dims"]:
        assert f"{name}（雷达图留缺口）" in missing
    assert "年相对湿度" in missing and "土壤化学" in missing


def test_没有缺失维度时图注给出结论(packs):
    metrics = {"annual_humidity_pct": 80.0, "soil_salt_pct": 0.5}
    region = _region(overlays=["内陆盐渍"], metrics=metrics)
    vis = cv.build_visualization(_payload(), _feat(), region, {}, {}, packs)
    assert vis["radar"]["null_dims"] == []
    assert vis["caption"]["missing_note"] == "无缺失维度"
