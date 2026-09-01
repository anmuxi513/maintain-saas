# -*- coding: utf-8 -*-
"""验证解析后的 JSON：关键细目 + 统计 + 与原表抽样对比"""
import json
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

with open(r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\data\price_list.json", encoding="utf-8") as f:
    data = json.load(f)

print("=== 统计 ===")
print(data["stats"])

# 抽样：路面章节（3-2）关键细目
print("\n=== 路面章节关键细目 ===")
for ch in data["chapters"]:
    if ch["no"] == "3-2":
        def walk(items, depth=0):
            for it in items:
                p = f"{it['price']:.2f}" if it["price"] is not None else "无"
                print(f"{'  '*depth}{it['no']} {it['name']} | {it['unit']} | {p}")
                walk(it["children"], depth + 1)
        walk(ch["items"])

# 单价为0的条目
print("\n=== 单价为 0 的条目 ===")
for ch in data["chapters"]:
    def walk(items):
        for it in items:
            if it["price"] == 0:
                print(f"  {ch['no']} {it['no']} {it['name']}")
            walk(it["children"])
    walk(ch["items"])
