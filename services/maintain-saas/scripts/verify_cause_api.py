# -*- coding: utf-8 -*-
"""WP4 验收：成因分析接口层（segments / analyze / batch / results / result）。

用法：python scripts/verify_cause_api.py --tenant hneg [--provider deepseek]
退出码 0 = 全部通过。
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = "http://127.0.0.1:8000"
PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append((name, detail))
    print(("  [OK]   " if ok else "  [FAIL] ") + name + (f" :: {detail}" if detail else ""))


def call(method, path, payload=None, timeout=600):
    data, headers = None, {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300]
    except Exception as e:  # noqa: BLE001
        return 0, f"{type(e).__name__}: {e}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="hneg")
    ap.add_argument("--provider", default="deepseek")
    a = ap.parse_args()

    print("=" * 96)
    print(f"WP4 验收 · 成因分析接口（tenant={a.tenant}）")
    print("=" * 96)

    print("\n[1] 路由是否已注册")
    st, spec = call("GET", "/openapi.json")
    paths = list((spec or {}).get("paths", {}).keys()) if isinstance(spec, dict) else []
    want = ["/api/v1/cause/segments", "/api/v1/cause/analyze", "/api/v1/cause/batch",
            "/api/v1/cause/batch/{task_id}", "/api/v1/cause/results", "/api/v1/cause/result"]
    for p in want:
        check(f"路由 {p}", p in paths, "已注册" if p in paths else "缺失")

    print("\n[2] GET /cause/segments")
    st, seg = call("GET", f"/api/v1/cause/segments?tenant_code={a.tenant}&limit=5")
    segs = (seg or {}).get("segments") if isinstance(seg, dict) else None
    check("返回路段列表", st == 200 and isinstance(segs, list) and len(segs) > 0,
          f"HTTP {st}，{len(segs or [])} 个（总 {(seg or {}).get('total_segments')}）")
    if not segs:
        print("  无法继续：没有可分析路段")
        return finish()
    top = segs[0]
    print(f"       首个路段：{top['segment_id']}（{top['points']} 点）")

    print("\n[3] POST /cause/analyze（单路段）")
    t0 = time.time()
    st, res = call("POST", "/api/v1/cause/analyze",
                   {"tenant_code": a.tenant, "segment_id": top["segment_id"],
                    "provider": a.provider, "save": True})
    dt = time.time() - t0
    check("分析成功", st == 200 and isinstance(res, dict) and res.get("payload"),
          f"HTTP {st} {str(res)[:120] if st != 200 else f'{dt:.1f}s'}")
    if st == 200:
        pl = res["payload"]
        meta = pl.get("_meta") or {}
        check("返回 8 个字段组", all(k in pl for k in
              ("segment_id", "disease_summary", "data_availability", "cause_hypotheses",
               "excluded_causes", "maintenance_analysis", "verification_suggestions", "risk_note")))
        check("含十段自然语言（v3 §5.2）",
          "**一、区域判定**" in (pl.get("_natural_language") or "")
          and "**十、可视化数据" in (pl.get("_natural_language") or ""))
        check("含 provider/data_source 元信息", bool(meta.get("provider")) and bool(meta.get("data_source")),
              f"provider={meta.get('provider')} data_source={meta.get('data_source')}")
        h0 = (pl.get("cause_hypotheses") or [{}])[0]
        print(f"       耗时 {dt:.1f}s | 首假设：{str(h0.get('cause'))[:40]} (置信度 {h0.get('confidence')})")

    print("\n[4] GET /cause/result（读取单条完整结果）")
    st, one = call("GET", f"/api/v1/cause/result?tenant_code={a.tenant}&segment_id={urllib.request.quote(top['segment_id'])}")
    check("可按段读取结果", st == 200 and isinstance(one, dict) and one.get("payload"),
          f"HTTP {st} top_confidence={(one or {}).get('top_confidence') if isinstance(one, dict) else ''}")

    print("\n[5] GET /cause/results（留痕列表）")
    st, lst = call("GET", f"/api/v1/cause/results?tenant_code={a.tenant}&limit=20")
    rows = (lst or {}).get("results") if isinstance(lst, dict) else None
    check("历史结果可查", st == 200 and isinstance(rows, list) and len(rows) > 0,
          f"HTTP {st}，{len(rows or [])} 条")
    if rows:
        r0 = rows[0]
        print(f"       {r0['segment_id']} | {r0.get('top_confidence')} | {r0.get('provider')} | "
              f"{r0.get('data_source')} | {str(r0.get('crt_time'))[:19]}")

    print("\n[6] POST /cause/batch（后台任务）+ 轮询")
    st, task = call("POST", "/api/v1/cause/batch",
                    {"tenant_code": a.tenant, "limit": 2, "provider": a.provider, "save": True})
    tid = (task or {}).get("task_id") if isinstance(task, dict) else None
    check("批量任务已创建", st == 200 and bool(tid), f"HTTP {st} task_id={tid}")
    if tid:
        final = None
        # 预算 600s：DeepSeek 抖动时会自动降级本地模型（实测 241s/段），批量仍应最终完成而非判失败
        for _ in range(200):
            time.sleep(3)
            st2, t2 = call("GET", f"/api/v1/cause/batch/{tid}")
            if isinstance(t2, dict) and t2.get("status") in ("success", "failed"):
                final = t2
                break
        check("批量任务完成", bool(final) and final.get("status") == "success",
              f"status={(final or {}).get('status')} done={(final or {}).get('done')}/{(final or {}).get('total')} "
              f"err={(final or {}).get('error','')}")
        for it in (final or {}).get("items", []):
            print(f"       {it['segment_id']} → {str(it.get('top_cause'))[:32]} ({it.get('top_confidence')})")

    print("\n[7] 边界与容错")
    st, _ = call("POST", "/api/v1/cause/analyze", {"tenant_code": a.tenant, "segment_id": "不存在|X"})
    check("不存在路段返回 404", st == 404, f"HTTP {st}")
    st, _ = call("GET", "/api/v1/cause/batch/nonexist")
    check("未知任务返回 404", st == 404, f"HTTP {st}")
    st, _ = call("GET", f"/api/v1/cause/result?tenant_code={a.tenant}&segment_id=" + urllib.parse.quote("不存在|X"))
    check("无结果路段返回 404", st == 404, f"HTTP {st}")

    return finish()


def finish():
    print("\n" + "=" * 96)
    print(f"合计 {len(PASS)+len(FAIL)} 项：通过 {len(PASS)}，失败 {len(FAIL)}")
    for n_, d in FAIL:
        print(f"  FAIL {n_} :: {d}")
    print("=" * 96)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
