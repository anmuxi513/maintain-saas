# -*- coding: utf-8 -*-
"""验证：通过新注册的租户 code 提问，确认金额可用"""
import json
import urllib.request

def ask(query, tenant_id):
    body = json.dumps({"query": query, "tenant_id": tenant_id}).encode("utf-8")
    req = urllib.request.Request("http://127.0.0.1:8000/api/v1/ask", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read().decode("utf-8"))

# 模拟前端：选"演示租户A"（code=1）
d = ask("水泥路面坑槽，面积约40平米，怎么修？大概多少钱？", 1)
print("=== 演示租户A（code=1）提问 ===")
print("租户命中:", len(d.get("tenant_hits", [])), "条")
print("回答:")
print(d["answer"])
print()
# 模拟"演示租户B"（code=2）
d2 = ask("水泥路面坑槽，面积约40平米，怎么修？大概多少钱？", 2)
print("=== 演示租户B（code=2）提问 ===")
print("回答:")
print(d2["answer"])
