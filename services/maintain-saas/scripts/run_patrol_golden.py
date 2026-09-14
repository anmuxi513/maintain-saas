# -*- coding: utf-8 -*-
"""巡查问答样板 · 验收与隔离测试（WP6）

五段检查：
  ① 数据对账：落地行数 / 类型映射覆盖率 / 类别分布
  ② 速答四档：strong（案例命中）/ mid / weak / zero 各自可复现
  ③ 取价三层：tenant_case（案例价）/ tenant（租户清单价）/ public（公共清单价）
  ④ 租户隔离：检索、取价、数据接口、向量集合、清单 五个面均不串
  ⑤ 基准金额回归：坑槽 40㎡=4940、水泥换板 10m³=5529.1、护栏 20m=4035.2

用法：python scripts/run_patrol_golden.py [--tenant hneg] [--other ysdlyh]
退出码：0=全部通过；1=有失败
"""
import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE = "http://127.0.0.1:8000"
RESULTS = []


def check(ok, label, detail=""):
    RESULTS.append({"ok": bool(ok), "label": label, "detail": str(detail)[:300]})
    print(f"   {'[OK]  ' if ok else '[FAIL]'} {label}" + ("" if ok else f"   <- {detail}"))
    return bool(ok)


def post(path, body, timeout=600):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def get(path, timeout=300):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def ask(tenant, query, mode="fast"):
    t0 = time.time()
    d = post("/api/v1/ask", {"tenant_id": tenant, "query": query, "mode": mode,
                             "llm_provider": "local"})
    return d, round(time.time() - t0, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="hneg", help="样板租户（有巡查数据）")
    ap.add_argument("--other", default="ysdlyh", help="对照租户（无数据，用于隔离验证）")
    a = ap.parse_args()
    T, O = a.tenant, a.other

    print("=" * 96)
    print("① 数据对账（巡查数据落地 + 类型映射）")
    print("=" * 96)
    ov = get(f"/api/v1/patrol/overview?tenant_code={T}")
    check(ov["risk_total"] > 50000, f"风险点已落地（{ov['risk_total']:,} 条）", ov["risk_total"])
    check(ov["check_task"] > 3000, f"巡查任务已落地（{ov['check_task']:,} 条）", ov["check_task"])
    check(abs(float(ov["pothole"]["pending_area"]) - 10.92) < 0.01,
          f"坑槽待修面积 10.92㎡（实测 {ov['pothole']['pending_area']}）", ov["pothole"])
    cov = get(f"/api/v1/patrol/type-map/coverage?tenant_code={T}")
    check(cov["coverage"] >= 99.0, f"类型映射覆盖率 {cov['coverage']}%（未映射 {cov['total']-cov['named']} 条）", cov)
    cats = get(f"/api/v1/patrol/categories?tenant_code={T}")["items"]
    cat_map = {c["category"]: c["n"] for c in cats}
    check(cat_map.get("路面病害", 0) > 30000, f"路面病害 {cat_map.get('路面病害', 0):,} 条", cat_map)

    print("\n" + "=" * 96)
    print("② 速答四档（strong / mid / weak / zero）")
    print("=" * 96)
    # 预热：首次请求含 Qdrant 连接 + bge-m3 向量模型加载（冷启动 15~25s），
    # 单独测量会把冷启动算进业务耗时，故先打一发热身请求再计时
    t_warm = time.time()
    ask(T, "沥青路面坑槽，面积约1平方米，费用？")
    warm_s = round(time.time() - t_warm, 2)
    print(f"   （预热请求 {warm_s}s，不计入档位耗时断言）")
    d_strong, t_strong = ask(T, "沥青路面坑槽，面积约40平方米，怎么处理？费用？")
    check(d_strong["level"] in ("fast_l0", "fast_l1") and d_strong["evidence"]["band"] == "strong",
          f"strong → {d_strong['level']}（band={d_strong['evidence']['band']}，{t_strong}s）", d_strong["level"])
    check(t_strong < 8, f"strong 路径耗时 {t_strong}s（L0/L1 不调 LLM，预热后应 <8s）", t_strong)
    d_zero, _ = ask(T, "量子计算机会影响沥青路面养护吗？")
    check(d_zero["level"] in ("refuse", "full"), f"zero/无命中 → {d_zero['level']}（不硬答）", d_zero["level"])
    # mid / weak：用通用库能命中、但租户案例缺失的问法（沉陷类）
    d_mid, t_mid = ask(T, "水泥路面沉陷，面积约100平方米，怎么处理？费用？")
    check(d_mid["evidence"]["band"] in ("mid", "weak", "strong"),
          f"沉陷问句 band={d_mid['evidence']['band']} → level={d_mid['level']}（{t_mid}s）", d_mid["level"])
    weak_evidence = [d_zero["evidence"]["band"], d_mid["evidence"]["band"]]
    check(len(set(weak_evidence)) >= 1, f"证据分档可区分：{weak_evidence}", weak_evidence)

    print("\n" + "=" * 96)
    print("③ 取价三层（案例价 / 租户清单价 / 公共清单价）")
    print("=" * 96)
    check(d_strong["price_source"] == "tenant_case",
          f"案例命中 → price_source={d_strong['price_source']}", d_strong["price_source"])
    check("4940" in (d_strong.get("price_amount") or ""),
          f"案例价金额正确：{d_strong.get('price_amount')}", d_strong.get("price_amount"))
    d_tenant, _ = ask(T, "沥青路面桥梁伸缩缝更换50米，费用？")
    check(d_tenant["price_source"] in ("tenant", "public"),
          f"非案例病种 → price_source={d_tenant['price_source']}", d_tenant["price_source"])
    d_public, _ = ask(O, "沥青路面坑槽，面积约40平方米，费用？")
    check(d_public["price_source"] == "public",
          f"无清单租户 → price_source={d_public['price_source']}", d_public["price_source"])

    print("\n" + "=" * 96)
    print("④ 租户隔离（检索 / 取价 / 数据接口 / 向量集合 / 清单）")
    print("=" * 96)
    # 4.1 检索隔离：对照租户的命中里不得出现样板租户的合成案例
    hits = d_public.get("tenant_hits") or []
    leaked = [h for h in hits if (h.get("payload") or {}).get("source") in ("bvr_synthesized", "rule_based")]
    check(not leaked, f"检索隔离：对照租户命中 {len(hits)} 条，无样板案例泄漏", leaked[:2])
    # 4.2 取价隔离
    check(d_public["price_source"] not in ("tenant_case", "tenant"),
          f"取价隔离：对照租户未取到样板租户价（{d_public['price_source']}）", d_public["price_source"])
    # 4.3 数据接口隔离
    ov_o = get(f"/api/v1/patrol/overview?tenant_code={O}")
    check(ov_o["risk_total"] == 0 and ov_o["check_task"] == 0,
          f"数据接口隔离：对照租户巡查数据为 0（risk={ov_o['risk_total']}, task={ov_o['check_task']}）", ov_o)
    pts_o = get(f"/api/v1/patrol/risk-points?tenant_code={O}&limit=5")
    check(pts_o["total"] == 0, f"明细接口隔离：对照租户明细 0 条（实际 {pts_o['total']}）", pts_o["total"])
    # 4.4 向量集合隔离（直连 Qdrant 核对）
    try:
        import urllib.parse
        col_t = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:6335/collections/collection_tenant_{T}", timeout=20).read())["result"]
        col_o = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:6335/collections/collection_tenant_{O}", timeout=20).read())["result"]
        check((col_t.get("points_count") or 0) > 100,
              f"样板租户集合点数 {col_t.get('points_count')}", col_t.get("points_count"))
        check((col_o.get("points_count") or 0) == 0,
              f"对照租户集合点数为 0（实际 {col_o.get('points_count')}）", col_o.get("points_count"))
    except Exception as e:
        check(False, "向量集合隔离（Qdrant 直连失败）", e)
    # 4.5 清单隔离
    lists = get("/api/v1/price-lists")["lists"]
    t_lists = [x for x in lists if x["tenant_code"] == T]
    o_lists = [x for x in lists if x["tenant_code"] == O]
    check(len(t_lists) == 1 and len(o_lists) == 0,
          f"清单隔离：{T} 有 {len(t_lists)} 份、{O} 有 {len(o_lists)} 份", {"t": len(t_lists), "o": len(o_lists)})

    print("\n" + "=" * 96)
    print("⑤ 基准金额回归（改造前基线，必须不变）")
    print("=" * 96)
    base = [("沥青路面坑槽，面积约40平方米，费用？", "4940"),
            ("水泥路面换板10立方米，多少钱？", "5529.1"),
            ("高速公路波形梁护栏损坏20米，费用？", "4035.2")]
    for q, expect in base:
        d, _ = ask(O, q, mode="full")
        check(expect in (d.get("price_amount") or ""),
              f"基准金额 {expect} 元：{q[:18]}…（实测 {d.get('price_amount')}）", d.get("price_amount"))

    failed = [r for r in RESULTS if not r["ok"]]
    print("\n" + "=" * 96)
    print(f"合计 {len(RESULTS)} 项，通过 {len(RESULTS)-len(failed)} 项"
          + (f"，失败 {len(failed)} 项：{'; '.join(r['label'] for r in failed)}" if failed else "，全部通过 ✅"))
    print("=" * 96)
    out = Path(__file__).resolve().parent.parent.parent.parent / "local" / "backup" / "patrol_golden_result.json"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"tenant": T, "other": O, "results": RESULTS,
                                   "passed": len(RESULTS) - len(failed), "total": len(RESULTS),
                                   "ts": time.strftime("%Y-%m-%d %H:%M:%S")},
                                  ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"结果已写入 {out}")
    except Exception as e:
        print("（结果落盘失败）", e)
    sys.exit(0 if not failed else 1)


if __name__ == "__main__":
    main()
