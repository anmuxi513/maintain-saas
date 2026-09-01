# -*- coding: utf-8 -*-
"""全局扫描细目清单：统计分布、数据质量、计价单位体系、病害关联分析"""
import json
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

with open(r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\data\price_list.json", encoding="utf-8") as f:
    data = json.load(f)

# 平铺所有细目（含无价的）
all_items = []
def walk(items, ch, path):
    for it in items:
        rec = {**it, "chapter_no": ch["no"], "chapter_name": ch["name"], "path": path}
        all_items.append(rec)
        walk(it.get("children", []), ch, path + [it["no"]])
for ch in data["chapters"]:
    walk(ch["items"], ch, [])

print("=" * 70)
print("【1】总体规模")
print("=" * 70)
print(f"细目总数: {len(all_items)}")
priced = [x for x in all_items if x["price"] is not None]
zero = [x for x in all_items if x["price"] == 0]
no_price = [x for x in all_items if x["price"] is None]
print(f"带单价: {len(priced)} | 单价=0: {len(zero)} | 无单价: {len(no_price)}")

print("\n" + "=" * 70)
print("【2】章节分布")
print("=" * 70)
for ch in data["chapters"]:
    ch_items = [x for x in all_items if x["chapter_no"] == ch["no"]]
    ch_priced = [x for x in ch_items if x["price"] not in (None, 0)]
    print(f"{ch['no']} {ch['name']}: {len(ch_items)}条 (带价{len(ch_priced)})")

print("\n" + "=" * 70)
print("【3】计价单位体系")
print("=" * 70)
units = Counter(x["unit"] for x in priced if x["unit"])
for u, cnt in units.most_common(20):
    print(f"  {u}: {cnt} 条")

print("\n" + "=" * 70)
print("【4】单价分布（元）")
print("=" * 70)
prices = sorted(x["price"] for x in priced if x["price"] > 0)
import statistics
if prices:
    print(f"最低: {prices[0]} | 最高: {prices[-1]} | 中位数: {statistics.median(prices):.2f}")
    print(f"平均: {statistics.mean(prices):.2f}")
    ranges = [(0,10),(10,50),(50,100),(100,500),(500,1000),(1000,5000),(5000,10000),(10000,float('inf'))]
    for lo, hi in ranges:
        cnt = sum(1 for p in prices if lo <= p < hi)
        print(f"  {lo}-{hi}: {cnt} 条")

print("\n" + "=" * 70)
print("【5】路面章节（3-2）细目——与本系统核心相关")
print("=" * 70)
for x in all_items:
    if x["chapter_no"] == "3-2" and x["price"] not in (None, 0):
        print(f"  {x['no']} {x['name']} | {x['unit']} | {x['price']}")

print("\n" + "=" * 70)
print("【6】多层嵌套层级分析")
print("=" * 70)
depth_counter = Counter(len(x["path"]) for x in all_items)
for d, cnt in sorted(depth_counter.items()):
    print(f"  层级{d}: {cnt} 条")

print("\n" + "=" * 70)
print("【7】常见病害关键词在细目名称中的覆盖")
print("=" * 70)
keywords = ["坑槽", "龟裂", "裂缝", "灌缝", "沉陷", "车辙", "坑洞", "修补",
            "铣刨", "封层", "罩面", "压浆", "换填", "标线", "护栏", "伸缩缝",
            "桥面", "路肩", "排水", "边沟", "绿化", "除雪"]
for kw in keywords:
    hit = [x for x in all_items if kw in x["name"]]
    print(f"  [{kw}] 命中 {len(hit)} 条: {[h['no'] for h in hit[:5]]}")
