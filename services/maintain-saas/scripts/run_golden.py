# -*- coding: utf-8 -*-
"""Golden 回归：逐条跑 golden 用例并断言档位/金额/残词。

用法：
  python scripts/run_golden.py [base_url] [--empty-tenant 租户]

base_url 默认 http://127.0.0.1:8000（dev）；生产验证用 http://127.0.0.1:8001。
用例中 tenant=__empty__ 会被替换为 --empty-tenant 指定的"空库租户"（默认 yangguan）。
退出码：全过 0；有失败 1。
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

GOLDEN = Path(__file__).resolve().parent.parent / "tests" / "golden" / "qa_cases.jsonl"

# 允许的短方案词（残词检查白名单，与 disease_map.SHORT_ALLOW 对齐）
SHORT_OK = {"开槽灌缝", "灌缝", "换板", "挖补", "贴缝", "灌浆稳板", "板底压浆", "错台磨平",
            "表面刻槽", "更换填缝料", "铣刨重铺", "局部换板", "微表处", "薄层罩面"}


def ask(base, tenant, query, mode="fast", timeout=300):
    payload = json.dumps({"tenant_id": tenant, "query": query, "mode": mode}).encode("utf-8")
    req = urllib.request.Request(base + "/api/v1/ask", data=payload,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode("utf-8"))
    return round(time.time() - t0, 1), d


def plan_text(answer):
    """取'建议方案：'后的方案段（去掉金额行与依据提示）"""
    seg = (answer or "").split("预估维修金额")[0]
    seg = seg.replace("> 依据提示", "依据提示")  # 去除引用前缀不影响判断
    for line in seg.split("\n"):
        if "建议方案：" in line:
            return line.split("建议方案：", 1)[1].strip()
    return seg.strip()


def check_residual(plan, answer):
    if "建议方案：水泥" in answer or "建议方案：浆" in answer:
        return False, "残词(水泥/浆)"
    p = plan.strip("，,。;；:： ")
    if not p:
        return True, ""
    if len(p) <= 3 and p not in SHORT_OK and "+" not in p:
        return False, f"疑似残词: {p}"
    return True, ""


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    base = args[0] if args else "http://127.0.0.1:8000"
    empty_tenant = "yangguan"
    for i, a in enumerate(sys.argv[1:]):
        if a == "--empty-tenant" and i + 2 < len(sys.argv) + 1:
            empty_tenant = sys.argv[i + 2]
    cases = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    results = []
    for c in cases:
        tenant = empty_tenant if c["tenant"] == "__empty__" else c["tenant"]
        t, d = ask(base, tenant, c["query"])
        ev = d.get("evidence") or {}
        plan = plan_text(d.get("answer", ""))
        fails = []
        if "exp_band" in c and c["exp_band"] != "*" and ev.get("band") != c["exp_band"]:
            fails.append(f"band={ev.get('band')} != {c['exp_band']}")
        if "exp_level" in c and c["exp_level"] != "*" and d.get("level") != c["exp_level"]:
            fails.append(f"level={d.get('level')} != {c['exp_level']}")
        if c.get("exp_amount") is True and not d.get("price_amount"):
            fails.append("缺金额")
        if c.get("exp_amount") is False and d.get("price_amount"):
            fails.append("不应有金额却算出")
        if c.get("exp_no_residual", True):
            ok, why = check_residual(plan, d.get("answer", ""))
            if not ok:
                fails.append(f"残词: {why}")
        ok = not fails
        results.append((c["id"], ok, t, d.get("level"), ev.get("band"), d.get("price_amount") or "", fails, plan[:40]))

    passed = sum(1 for r in results if r[1])
    print(f"Golden 回归: {passed}/{len(results)} 通过  (base={base}, empty_tenant={empty_tenant})\n")
    for cid, ok, t, lv, band, amt, fails, plan in results:
        mark = "PASS" if ok else "FAIL"
        extra = " | " + "; ".join(fails) if fails else ""
        print(f"[{mark}] {cid} level={lv} band={band} t={t}s amount={'Y' if amt else '-'}")
        print(f"      方案: {plan}{extra}")
    print(f"\n结果: {'ALL PASS' if passed == len(results) else f'{len(results) - passed} 条失败'}")
    raise SystemExit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
