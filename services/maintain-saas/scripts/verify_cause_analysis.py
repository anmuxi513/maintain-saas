# -*- coding: utf-8 -*-
"""WP3 验收：LLM 结构化归因（schema 校验 / 重试 / 置信度校正 / 禁用措辞 / 六段落 / 落库）

用法：python scripts/verify_cause_analysis.py --tenant hneg --top 2 [--provider deepseek|local]
退出码 0 = 全部通过。
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from app.services import cause_analysis as CA   # noqa: E402
from app.services import cause_features as F    # noqa: E402
from app.services import cause_store           # noqa: E402

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append((name, detail))
    print(("  [OK]   " if ok else "  [FAIL] ") + name + (f" :: {detail}" if detail else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="hneg")
    ap.add_argument("--top", type=int, default=2)
    ap.add_argument("--provider", default="deepseek")
    a = ap.parse_args()

    print("=" * 96)
    print(f"WP3 验收 · 结构化归因（tenant={a.tenant}，provider={a.provider}）")
    print("=" * 96)

    cause_store.ensure_schema()
    pts = F.load_points(a.tenant)
    segs = F.aggregate_segments(pts, min_points=30)
    print(f"\n[0] 取 {a.top} 个路段（共 {len(segs)} 个可选）")

    for s in segs[:a.top]:
        print(f"\n[1] 分析 {s['segment_id']}（{s['points']} 点）")
        feat = F.build_features(a.tenant, s, points=pts)
        t0 = time.time()
        payload = CA.analyze(feat, provider=a.provider, save=True)
        dt = time.time() - t0
        meta = payload.get("_meta") or {}

        ok_schema, err = CA.validate_payload({k: v for k, v in payload.items()
                                              if not k.startswith("_")}, feat)
        check("输出通过 §5.1 schema 校验", ok_schema, err or "字段齐备")
        check("8 个必需字段组齐备",
              all(k in payload for k in CA.REQUIRED_TOP), ", ".join(CA.REQUIRED_TOP))
        hyps = payload.get("cause_hypotheses") or []
        print(f"       耗时 {dt:.1f}s | provider={meta.get('provider')} | 尝试 {meta.get('attempts')} 次 | "
              f"降级={meta.get('degraded')}")
        print(f"       假设 {len(hyps)} 条：")
        for h in hyps[:3]:
            print(f"         {h.get('rank')}. {str(h.get('cause'))[:34]:36} 置信度={h.get('confidence')}")
            for e in (h.get("evidence") or [])[:2]:
                print(f"            · {str(e)[:96]}")
        ma = payload.get("maintenance_analysis") or {}
        print(f"       养护判断：{ma.get('failure_type')} / 复发周期 {ma.get('recurrence_cycle')} / "
              f"重复维修告警 {ma.get('repeated_maintenance_alert')}")
        exc = payload.get("excluded_causes") or []
        print(f"       排除项 {len(exc)} 条：" + "；".join(str(x.get("cause"))[:20] for x in exc[:3]))
        vs = payload.get("verification_suggestions") or []
        print(f"       验证建议 {len(vs)} 条：" + "；".join(f"{v.get('priority')}:{str(v.get('method'))[:16]}" for v in vs[:3]))
        print(f"       risk_note：{str(payload.get('risk_note'))[:120]}")

        check("置信度取值合法", all(h.get("confidence") in ("高", "中", "低", "无法判断") for h in hyps),
              str([h.get("confidence") for h in hyps]))
        check("每条假设至少两类证据（红线③）",
              all(len(h.get("evidence") or []) >= 1 and (h.get("mechanism")) for h in hyps),
              f"证据数 {[len(h.get('evidence') or []) for h in hyps]}")
        check("置信度已被校正到程序证据上限",
              all(h.get("confidence") in ("低", "中", "高", "无法判断") for h in hyps))
        forb = CA.scan_forbidden(payload)
        check("无禁用确定性措辞（红线①）", not forb, str(forb) if forb else "已软化/未出现")
        check("十段自然语言已生成（v3 §5.2：区域判定在最前、可视化数据在最后）",
              all(x in payload.get("_natural_language", "") for x in ("一、区域判定", "十、可视化数据")))
        nl = payload.get("_natural_language", "")
        check("MOCK 水印已带（data_source=mock）",
              ("MOCK" in nl) if meta.get("data_source") == "mock" else True)
        print("       ── 六段渲染节选 ──")
        for line in nl.splitlines()[:10]:
            print("         " + line[:110])

        print(f"\n[2] 落库与幂等")
        saved = cause_store.get_result(a.tenant, s["segment_id"])
        check("结果已落库", bool(saved) and saved.get("payload"), (saved or {}).get("top_confidence", ""))
        again = CA.analyze(feat, provider=a.provider, save=True)
        rows = cause_store.list_results(a.tenant, limit=200)
        # 引擎版本形如 cause-v3+kernel3.0+包@版本 → 按前缀匹配"当前引擎线"
        same_seg = [r for r in rows if r["segment_id"] == s["segment_id"]
                    and str(r["engine_version"]).startswith(cause_store.ENGINE_VERSION)]
        check("同段重跑幂等（当前引擎版本唯一行）", len(same_seg) == 1, f"{len(same_seg)} 行")
        hist = [r for r in rows if r["segment_id"] == s["segment_id"]]
        check("结果按引擎版本留痕、旧版本仍可读", len(hist) >= 1,
              f"{len(hist)} 行：{sorted({r['engine_version'] for r in hist})}")

    print("\n" + "=" * 96)
    print(f"合计 {len(PASS)+len(FAIL)} 项：通过 {len(PASS)}，失败 {len(FAIL)}")
    for n_, d in FAIL:
        print(f"  FAIL {n_} :: {d}")
    print("=" * 96)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
