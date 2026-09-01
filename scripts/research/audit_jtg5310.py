# -*- coding: utf-8 -*-
"""体检：当前聊天问答对 JTG5310 文档的覆盖情况
对每个问题只测检索层（不调 LLM），看能否命中对应知识
"""
import sys

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
from app.services import retrieval
from app import config

client = retrieval.get_client()
retrieval.ensure_collection(client, "collection_tenant_1")

# (问题, 期望来源章节, 期望命中范围)
tests = [
    ("沥青路面轻微龟裂怎么养护？", "附录B-1 预防对策", "精选库"),
    ("一级公路沥青PCI=87该预防还是修复？", "5.3 阈值表", "精选库"),
    ("水泥路面坑洞怎么修？", "附录B-4 修复对策", "精选库"),
    ("养护工程项目库如何建立更新？", "6.4 项目库", "全文库"),
    ("使用性能预测有哪些模型？", "5.5 性能预测", "全文库"),
    ("公路养护决策目标怎么定？", "5.2 决策目标", "精选或全文"),
    ("养护需求分析需要哪些基础数据？", "4.2 基础数据", "全文库(第4章)"),
    ("什么是MQI？有哪些技术状况指数？", "2.2 符号/术语", "全文库(第2章)"),
    ("养护投资效益怎么分析？", "6.2 投资效益", "全文库(第6章)"),
    ("年度养护计划包括哪些内容？", "7.1 年度计划", "全文库(第7章)"),
]

print(f"{'问题':<28} | {'精选命中':<8} | {'全文命中':<8} | 可答章节")
print("-" * 88)
for q, expect, _ in tests:
    g, t, f = retrieval.triple_search(client, "collection_tenant_1", q)
    g_top = f"{g[0]['score']:.2f}" if g else "—"
    f_top = f"{f[0]['score']:.2f}" if f else "—"
    hit = "✅" if (g and g[0]['score'] >= 0.5) or (f and f[0]['score'] >= 0.55) else "⚠️弱"
    src = f"[{f[0]['payload'].get('category','')[:20]}]" if f else (f"[{g[0]['payload'].get('category','')[:20]}]" if g else "")
    print(f"{q:<28} | {g_top:<8} | {f_top:<8} | {hit} {src}")
