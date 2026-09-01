# -*- coding: utf-8 -*-
"""验证金额回答：不同租户对同一问题的差异"""
import json
import urllib.request

def ask(query, tenant_id):
    body = json.dumps({"query": query, "tenant_id": tenant_id}).encode("utf-8")
    req = urllib.request.Request("http://127.0.0.1:8000/api/v1/ask", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read().decode("utf-8"))

Q = "水泥路面坑槽，面积约40平米，怎么修？大概多少钱？"

for tid in [1, 2, "muni3"]:
    try:
        d = ask(Q, tid)
        print(f"===== 租户 {tid} =====")
        print(f"租户命中: {len(d.get('tenant_hits', []))} 条")
        for h in d.get("tenant_hits", [])[:3]:
            print(f"  score={h['score']:.3f} {h['text'][:60]}")
        print("回答:", d["answer"][:200])
        print()
    except Exception as e:
        print(f"租户 {tid} 失败: {e}")
