# -*- coding: utf-8 -*-
import json, urllib.request

def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))

tenants = get("http://127.0.0.1:8000/api/v1/auth/tenants")
print("=== 租户列表 ===")
for t in tenants:
    print(f"  id={t['id']} | name={t['name']} | code={t['code']} | collection={t['collection']}")

cols = get("http://127.0.0.1:8000/api/v1/knowledge/collections")
print("\n=== 向量集合 ===")
for c in cols:
    print("  " + c)
