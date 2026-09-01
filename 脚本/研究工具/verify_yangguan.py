# -*- coding: utf-8 -*-
import json
import urllib.request

def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))

# 1. 空租户数据点
d = get("http://127.0.0.1:8000/api/v1/knowledge/points?collection=collection_tenant_yangguan&limit=10")
print(f"collection_tenant_yangguan 数据点: {d['count']} 条")

# 2. 完整租户列表
rows = get("http://127.0.0.1:8000/api/v1/auth/tenants")
print("\n=== 当前全部租户（前端下拉可见） ===")
for t in rows:
    has_data = t["collection"] in ["collection_tenant_1", "collection_tenant_2"]
    print(f"  id={t['id']} {t['name']} (code={t['code']}) {'✅有案例' if has_data else '（空）'}")
