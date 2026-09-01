# -*- coding: utf-8 -*-
import sys
import time

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
from app.services import retrieval
from app import config

client = retrieval.get_client()
retrieval.ensure_collection(client, "collection_tenant_1")

tests = [
    ("技术类1", "二级公路沥青路面轻微坑槽，面积10平米，如何处理？"),
    ("技术类2", "水泥路面龟裂缝宽3mm怎么养护"),
    ("技术类3", "沥青路面龟裂怎么修，用微表处还是灌缝"),
    ("规范类1", "公路养护决策目标应如何确定？养护规划怎么编制？"),
    ("规范类2", "使用性能预测模型有哪些类型？"),
    ("规范类3", "养护工程项目库如何建立和更新？"),
    ("规范类4", "公路养护需求分析的工作流程是什么？"),
]
for label, q in tests:
    t0 = time.time()
    g, t, f = retrieval.triple_search(client, "collection_tenant_1", q)
    dt = (time.time() - t0) * 1000
    g_top = f"{g[0]['score']:.3f}" if g else "无"
    f_top = f"{f[0]['score']:.3f}" if f else "无"
    trigger = "✅触发" if f else "❌不触发"
    print(f"[{label}] 精选top1={g_top} | 全文命中={len(f)}条(顶分{f_top}) | {trigger} | 耗时{dt:.0f}ms")
