# -*- coding: utf-8 -*-
import json
import urllib.request

def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read()

# 1. 前端页面
html = get("http://127.0.0.1:5174/").decode("utf-8", errors="replace")
print("前端页面 OK:", "养护管理平台" in html)

# 2. 租户接口（含完整字段）
rows = json.loads(get("http://127.0.0.1:5174/api/v1/auth/tenants"))
print(f"租户数: {len(rows)}")
for t in rows:
    print(f"  id={t['id']} | {t['name']} | code={t['code']} | status={t['status']} | created_at={t['created_at']}")

# 3. 向量集合
cols = json.loads(get("http://127.0.0.1:5174/api/v1/knowledge/collections"))
print(f"集合数: {len(cols)}")

# 4. 数据点（通用库）
pts = json.loads(get("http://127.0.0.1:5174/api/v1/knowledge/points?collection=collection_general_maintain&limit=2"))
print(f"通用库 points: {pts['count']} 条 | 示例: {pts['points'][0]['payload'].get('text','')[:40].replace(chr(10),' ')}")

print("\n=== 迁移完成验证 ===")
print("admin 页的 3 块内容在前端的位置:")
print("  1. 租户完整信息(id/status/created_at) -> 知识库页租户管理 (30s自动刷新)")
print("  2. 向量集合浏览 -> 向量知识库页 (#/vector-kb)")
print("  3. 数据点原文+元数据 -> 向量知识库页数据点卡片")
