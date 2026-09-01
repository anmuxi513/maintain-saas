# -*- coding: utf-8 -*-
import json
import urllib.request

def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read()

# 1. 前端页面
html = get("http://127.0.0.1:5174/").decode("utf-8", errors="replace")
print("前端页面 OK:", "养护管理平台" in html, "| 标题:", [l.strip() for l in html.splitlines() if "<title>" in l])

# 2. 代理到后端
rows = json.loads(get("http://127.0.0.1:5174/api/v1/auth/tenants"))
print(f"代理 /api/v1/auth/tenants OK: {len(rows)} 个租户")
for t in rows:
    print(f"  {t['name']} ({t['code']}) -> {t['collection']}")

# 3. 代理集合列表
cols = json.loads(get("http://127.0.0.1:5174/api/v1/knowledge/collections"))
print(f"代理 /api/v1/knowledge/collections OK: {len(cols)} 个集合")
