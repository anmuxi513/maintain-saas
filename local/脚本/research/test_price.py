# -*- coding: utf-8 -*-
"""测试价格服务：关键词匹配 + 金额估算"""
import sys

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
from app.services import price

print("=== 加载统计 ===")
print(f"带价细目总数: {len(price.price_service.items)}")

print("\n=== 关键词搜索 ===")
for kw in ["坑槽", "龟裂", "灌缝", "标线", "护栏", "伸缩缝", "桥面"]:
    hits = price.price_service.search(kw, limit=3)
    print(f"[{kw}] -> {[(h['no'], h['name'], h['price'], h['unit']) for h in hits]}")

print("\n=== 金额估算 ===")
tests = [
    ("坑槽", 40, "m²"),
    ("龟裂", 120, "m²"),
    ("裂缝", 50, "m"),
    ("标线", 100, "m²"),
    ("护栏", 10, "m"),
    ("坑槽", 40, ""),
]
for kw, qty, unit in tests:
    r = price.price_service.estimate(kw, qty, unit)
    if r:
        print(f"[{kw} {qty}{unit}] -> {r['item_no']} {r['item_name']} {r['unit_price']}元/{r['unit']} = {r['total']}元")
    else:
        print(f"[{kw} {qty}{unit}] -> 无匹配")
