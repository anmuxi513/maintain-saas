# -*- coding: utf-8 -*-
import sys

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
from app.services import retrieval
from app import config

client = retrieval.get_client()
retrieval.ensure_collection(client, "collection_tenant_1")

# 与 API 调用完全相同的 query
queries = [
    "公路养护工程项目库如何建立和更新？",
    "养护工程项目库如何建立和更新？",
    "使用性能预测模型有哪些类型？",
]
for q in queries:
    g, t, f = retrieval.triple_search(client, "collection_tenant_1", q)
    g_top = f"{g[0]['score']:.3f}" if g else "无"
    f_top = f"{f[0]['score']:.3f}" if f else "无"
    print(f"[{q[:20]}] 精选top1={g_top} | 全文{len(f)}条(顶分{f_top}) | 触发={'是' if f else '否'}")
