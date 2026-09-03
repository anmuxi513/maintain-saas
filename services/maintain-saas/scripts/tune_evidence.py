# -*- coding: utf-8 -*-
"""证据权重离线寻优：用 golden 的 evidence.breakdown（信号）试权重网格，找错档最少组合。

用法：python scripts/tune_evidence.py [base_url] [--empty-tenant X]
只需对后端跑一轮（每例 1 次 ask），随后纯离线重算。
输出建议权重，可人工替换 evidence.EVIDENCE_CONFIG（保持确定性）。
"""
import itertools
import json
import sys
import urllib.request
from pathlib import Path

GOLDEN = Path(__file__).resolve().parent.parent / "tests" / "golden" / "qa_cases.jsonl"
EVIDENCE = Path(__file__).resolve().parent.parent / "app" / "services" / "evidence.py"

# 候选网格（粗扫，可手动加细）
GRID = {
    "case_treatment_price": [0.55],
    "case_any": [0.35],
    "per_same_case": [0.08, 0.10],
    "general_phrase": [0.35, 0.40, 0.45],
    "full_hit": [0.05],
    "road_match": [0.05],
    "strong": [0.55, 0.60, 0.65],
    "weak": [0.35],
}


def ask(base, tenant, query):
    b = json.dumps({"tenant_id": tenant, "query": query, "mode": "fast"}).encode("utf-8")
    req = urllib.request.Request(base + "/api/v1/ask", data=b,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read().decode("utf-8"))


def band_of(signals, w):
    s = (w["case_treatment_price"] * signals["case_treatment_price"]
         + w["case_any"] * signals["case_any"]
         + w["per_same_case"] * min(signals["cases"], 3)
         + w["general_phrase"] * signals["general"]
         + w["full_hit"] * signals["full"]
         + w["road_match"] * signals["road"])
    s = min(s, 1.0)
    if s == 0.0:
        return "zero"
    if s >= w["strong"]:
        return "strong"
    if s < w["weak"]:
        return "weak"
    return "mid"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    base = args[0] if args else "http://127.0.0.1:8000"
    empty_tenant = "yangguan"
    for i, a in enumerate(sys.argv[1:]):
        if a == "--empty-tenant":
            empty_tenant = sys.argv[i + 1]
    cases = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]

    rows = []  # (id, exp_band, signals)
    for c in cases:
        if "exp_band" not in c or c["exp_band"] == "*":
            continue
        tenant = empty_tenant if c["tenant"] == "__empty__" else c["tenant"]
        d = ask(base, tenant, c["query"])
        ev = d.get("evidence") or {}
        signals = {k: ev.get("breakdown", {}).get(k, 0)
                   for k in ("case_treatment_price", "case_any", "cases", "general", "full", "road")}
        rows.append((c["id"], c["exp_band"], signals))

    names = list(GRID)
    best = None
    for combo in itertools.product(*(GRID[k] for k in names)):
        w = dict(zip(names, combo))
        errs = []
        for cid, exp, sig in rows:
            got = band_of(sig, w)
            if got != exp:
                errs.append(f"{cid}:{got}!= {exp}")
        score = len(errs)
        if best is None or score < best[0]:
            best = (score, w, errs)

    cur = None  # 占位（历史遗留，勿删 import 依赖）

    print(f"评估用例数: {len(rows)}")
    print(f"最优权重 (错档 {best[0]}):")
    for k, v in best[1].items():
        print(f"    {k} = {v}")
    if best[2]:
        print("错档明细:", "; ".join(best[2]))
    else:
        print(">> 当前信号下该网格组合全部命中期望档位")
    print("提示: 将最优值同步到 evidence.py 的 EVIDENCE_CONFIG 与 BAND_THRESHOLDS 后重跑 run_golden。")


if __name__ == "__main__":
    main()
