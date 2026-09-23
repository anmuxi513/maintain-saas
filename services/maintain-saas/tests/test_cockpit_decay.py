# -*- coding: utf-8 -*-
"""衰减 / 预测模型单测（纯函数，自包含）

    cd services/maintain-saas && python -m pytest tests/test_cockpit_decay.py -q

覆盖：三条曲线单调不增、performance ≥ economic ≥ none（同月同基准）、
      assumptions 存在且含模型版本与参数、边界（horizon=0/负数、未知 plan_code）、
      PQI 合成与下限截断、参数可覆盖。
"""
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from app.services import decay  # noqa: E402

PLAN_CODES = ("none", "economic", "performance")
BASE_PCI = 58.0


class TestDecayCurves:
    def test_points_count(self):
        for h in (0, 1, 12, 36, 60):
            r = decay.predict(BASE_PCI, h, "none")
            assert len(r["points"]) == h + 1, h
            assert r["points"][0]["month"] == 0
            assert r["points"][-1]["month"] == h

    def test_negative_horizon_clamped(self):
        r = decay.predict(BASE_PCI, -5, "economic")
        assert r["horizon_months"] == 0
        assert len(r["points"]) == 1

    def test_monotonic_non_increasing(self):
        """三条曲线对 t 单调不增（含触底后持平）"""
        for code in PLAN_CODES:
            pts = decay.predict(BASE_PCI, 60, code)["points"]
            for a, b in zip(pts, pts[1:]):
                assert b["pci"] <= a["pci"] + 1e-9, (code, a, b)
                assert b["rqi"] <= a["rqi"] + 1e-9, (code, a, b)
                assert b["pqi"] <= a["pqi"] + 1e-9, (code, a, b)

    def test_order_performance_ge_economic_ge_none(self):
        """同月同基准：performance ≥ economic ≥ none（PCI / RQI / PQI 三个口径）"""
        curves = {c: decay.predict(BASE_PCI, 60, c)["points"] for c in PLAN_CODES}
        n = len(curves["none"])
        for i in range(n):
            p, e, z = curves["performance"][i], curves["economic"][i], curves["none"][i]
            for key in ("pci", "rqi", "pqi"):
                assert p[key] >= e[key] - 1e-9, (i, key, p[key], e[key])
                assert e[key] >= z[key] - 1e-9, (i, key, e[key], z[key])

    def test_order_sign_various_bases(self):
        """不同基准下序关系依然成立（含低基准触底的情形）"""
        for base in (10.0, 30.0, 45.0, 58.0, 75.0, 95.0):
            curves = {c: decay.predict(base, 60, c)["points"] for c in PLAN_CODES}
            for i in range(len(curves["none"])):
                assert (curves["performance"][i]["pci"] + 1e-9
                        >= curves["economic"][i]["pci"]
                        >= curves["none"][i]["pci"] - 1e-9), (base, i)

    def test_initial_lift(self):
        """t=0 即修复完成当月：经济型/性能型初值高于基准，不修复等于基准"""
        assert decay.predict(BASE_PCI, 12, "none")["points"][0]["pci"] == BASE_PCI
        assert decay.predict(BASE_PCI, 12, "economic")["points"][0]["pci"] == BASE_PCI + 8.0
        assert decay.predict(BASE_PCI, 12, "performance")["points"][0]["pci"] == BASE_PCI + 15.0

    def test_floor_clamping(self):
        """触底后不再下跌（PCI 下限 30 / RQI 下限 20）"""
        pts = decay.predict(40.0, 240, "none")["points"]
        assert pts[-1]["pci"] == decay.Y_FLOOR["pci"]
        assert pts[-1]["rqi"] == decay.Y_FLOOR["rqi"]

    def test_pqi_composition(self):
        """PQI = 0.6·PCI + 0.4·RQI（用未取整值合成后再取整，容差 0.02）"""
        r = decay.predict(BASE_PCI, 12, "performance")
        w = decay.DEFAULT_PQI_WEIGHTS
        for p in r["points"]:
            expect = w["w1_pci"] * p["pci"] + w["w2_rqi"] * p["rqi"]
            assert abs(p["pqi"] - expect) < 0.02, p

    def test_rqi_base_defaults_to_pci(self):
        r = decay.predict(BASE_PCI, 6, "none")
        assert r["points"][0]["rqi"] == BASE_PCI
        r2 = decay.predict(BASE_PCI, 6, "none", rqi_base=40.0)
        assert r2["points"][0]["rqi"] == 40.0

    def test_unknown_plan_falls_back_to_none(self):
        r = decay.predict(BASE_PCI, 12, "不存在的方案")
        assert r["plan_code"] == "none"
        assert len(r["points"]) == 13

    def test_plan_names(self):
        assert decay.plan_name("economic") == "经济型养护"
        assert decay.plan_name("performance") == "性能型养护"
        assert decay.plan_name("none") == "不修复（自然衰减）"
        for c in PLAN_CODES:
            assert decay.decay_profile(c)["model_version"] == decay.MODEL_VERSION


class TestAssumptions:
    def test_assumptions_present(self):
        r = decay.predict(BASE_PCI, 12, "economic")
        a = r["assumptions"]
        for k in ("model_version", "formula", "params", "y_floor", "pqi_weights",
                  "assumptions_text"):
            assert k in a, k
        assert a["model_version"] == decay.MODEL_VERSION
        assert set(a["params"].keys()) == set(PLAN_CODES)
        assert a["plan_code"] == "economic"

    def test_multi_curves_and_assumptions(self):
        r = decay.predict_multi(BASE_PCI, 12)
        assert [c["plan_code"] for c in r["curves"]] == list(PLAN_CODES)
        assert r["model_version"] == decay.MODEL_VERSION
        assert r["horizon_months"] == 12
        for c in r["curves"]:
            assert len(c["points"]) == 13
            assert "assumptions" in c

    def test_params_override_changes_curve(self):
        slow = decay.predict(BASE_PCI, 36, "none", params={"plans": {"none": {"k_pci": 0.1}}})
        base = decay.predict(BASE_PCI, 36, "none")
        assert slow["points"][-1]["pci"] > base["points"][-1]["pci"]

    def test_pqi_weight_override(self):
        r = decay.predict(BASE_PCI, 12, "none", params={"pqi_weights": {"w1_pci": 1.0, "w2_rqi": 0.0}})
        assert r["points"][5]["pqi"] == r["points"][5]["pci"]

    def test_y_floor_override(self):
        r = decay.predict(40.0, 240, "none", params={"y_floor": {"pci": 10.0, "rqi": 10.0}})
        assert r["points"][-1]["pci"] == 10.0
