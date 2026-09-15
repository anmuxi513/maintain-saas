# -*- coding: utf-8 -*-
"""向量通道降级验收（embedding 不可用时，全量/速答检索必须仍然可用）。

背景：bge-m3 embedding 跑在宿主 Ollama 上；Ollama 掉线时原来 `retrieval.search()`
会直接抛异常 → 全量模式整条问答不可用。改后应自动降级为「结构化字段 + 文本匹配」通道。

用法（宿主机，Qdrant 可为生产 6333；只做只读检索）：
    python services\\maintain-saas\\scripts\\vector_fallback_check.py --collection collection_tenant_ysdlyh
容器内（生产容器）：
    docker exec maintain-ubuntu bash -c "set -a; . /opt/maintain/secret.env; . /opt/maintain/env.prod; set +a; /opt/py312/bin/python /tmp/vector_fallback_check.py"

退出码：0=全部通过；1=有失败项。
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _c in (os.path.abspath(os.path.join(HERE, "..")),
           os.path.abspath(os.path.join(HERE, "..", "services", "maintain-saas")),
           "/opt/maintain/maintain-saas"):
    if os.path.isfile(os.path.join(_c, "app", "config.py")):
        sys.path.insert(0, _c)
        break
else:
    print("找不到 app 包（app/config.py）")
    sys.exit(1)

from app import config              # noqa: E402
from app.services import retrieval  # noqa: E402

PASS, FAIL = [], []
QUERY = "沥青路面坑槽，面积约40平方米，费用？"
DEAD_OLLAMA = "http://127.0.0.1:9/"      # 必然连不上的端口


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(f"{name} :: {detail}")
    print(("  [OK]   " if cond else "  [FAIL] ") + name + ((" :: " + str(detail)) if detail else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--collection", default="collection_tenant_ysdlyh")
    a = ap.parse_args()

    client = retrieval.get_client()
    cols = [c.name for c in client.get_collections().collections]
    print(f"Qdrant={config.QDRANT_URL} 租户集合={a.collection} 存在={a.collection in cols}")
    print(f"Ollama={config.OLLAMA_HOST} embed={config.EMBED_MODEL}")
    if a.collection not in cols:
        print(f"[FAIL] 集合不存在：{a.collection}")
        sys.exit(1)

    # ---------- 1. 正常态：向量通道可用 ----------
    print("\n[1] 正常态（Ollama 可用）")
    real_host = config.OLLAMA_HOST
    g, t, f = retrieval.triple_search(client, a.collection, QUERY)
    check("triple_search 未抛异常", True)
    check("vector_ready()=True", retrieval.vector_ready() is True, retrieval.vector_status().get("err"))
    check("vector_note() 为空", retrieval.vector_note() == "", repr(retrieval.vector_note())[:60])
    check("全量检索有命中（general+tenant）", len(g) + len(t) > 0, f"general={len(g)} tenant={len(t)} full={len(f)}")

    # ---------- 2. 降级态：embedding 不可用 ----------
    print("\n[2] 降级态（Ollama 指向死端口）")
    config.OLLAMA_HOST = DEAD_OLLAMA
    try:
        g2, t2, f2 = retrieval.triple_search(client, a.collection, QUERY)
        check("triple_search 未抛异常（关键）", True)
        check("vector_ready()=False", retrieval.vector_ready() is False)
        check("vector_note() 有降级文案", "向量检索通道不可用" in retrieval.vector_note(),
              retrieval.vector_note()[:50])
        check("租户命中非空（结构化/文本通道兜底）", len(t2) > 0, f"tenant={len(t2)}")
        print(f"         命中示例: {(t2[0]['text'][:40] if t2 else '')!r} score={t2[0]['score'] if t2 else '-'}")
        # 速答通道
        g3, t3, f3 = retrieval.fast_search(client, a.collection, QUERY)
        check("fast_search 未抛异常", True)
        check("fast_search 命中非空", len(t3) > 0, f"tenant={len(t3)}")
        # 通用库 search 降级（不抛异常）
        try:
            gs = retrieval.search(client, config.GENERAL_COLLECTION, QUERY, 3, 0.35)
            check("search() 通用库降级不抛异常", True, f"hits={len(gs)}")
        except Exception as e:  # noqa: BLE001
            check("search() 通用库降级不抛异常", False, f"{type(e).__name__}: {e}")
        # 全文库降级（_full_hits 有 try/except，应返回列表）
        try:
            fh = retrieval._full_hits(client, QUERY)
            check("_full_hits 降级不抛异常", isinstance(fh, list), f"hits={len(fh)}")
        except Exception as e:  # noqa: BLE001
            check("_full_hits 降级不抛异常", False, f"{type(e).__name__}: {e}")
    finally:
        config.OLLAMA_HOST = real_host

    # ---------- 3. 恢复后应回到正常态 ----------
    print("\n[3] Ollama 恢复后自愈")
    retrieval.triple_search(client, a.collection, QUERY)
    check("vector_ready() 恢复 True", retrieval.vector_ready() is True, retrieval.vector_status().get("err"))
    check("vector_note() 恢复为空", retrieval.vector_note() == "")

    print(f"\n===== 通过 {len(PASS)} / 失败 {len(FAIL)} =====")
    for f_ in FAIL:
        print("  FAIL " + f_)
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
