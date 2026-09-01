# -*- coding: utf-8 -*-
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

def get(url):
    with urllib.request.urlopen(url, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))

# 查服务器模式集合点数
for col in ["collection_general_maintain", "collection_tenant_1"]:
    info = get(f"http://127.0.0.1:6333/collections/{col}")
    print(f"{col}: {info['result']['points_count']} 条")

# 列出通用库全部条目标题，确认是否只有 JTG5310 新版
data = get("http://127.0.0.1:8000/api/v1/knowledge/points?collection=collection_general_maintain&limit=100")
print(f"\n通用库共 {data['count']} 条，前 5 条 category:")
for p in data["points"][:5]:
    pl = p["payload"]
    print(f"  [{pl.get('source','?')}] {pl.get('category','')[:50]} | {(pl.get('text') or '')[:40]}")
