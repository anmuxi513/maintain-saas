# -*- coding: utf-8 -*-
"""细目清单查看工具
用法: python view_price3.py          # 全部（精简层级）
      python view_price3.py 坑槽     # 关键词过滤
      python view_price3.py 护栏     # 关键词过滤
"""
import json
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

path = r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\data\price_list.json"
data = json.load(open(path, encoding="utf-8"))
kw = sys.argv[1] if len(sys.argv) > 1 else ""

print(f"共 {data['stats']['items']} 条细目，{data['stats']['priced']} 条带价\n")

def flat(items):
    out = list(items)
    for it in items:
        out += flat(it.get("children", []))
    return out

for ch in data["chapters"]:
    all_items = flat(ch["items"])
    matched = [x for x in all_items if kw in x["no"] or kw in x["name"] or kw in ch["name"] or kw in ch["no"]]
    if kw and not matched:
        continue
    print(f"## {ch['no']} {ch['name']}")
    for x in matched if kw else all_items:
        p = f"{x['price']:.2f} 元" if x["price"] is not None else "无价"
        unit = x["unit"] or ""
        depth = x["no"].count("-")
        if not x["children"] or kw:
            print(f"{'  '*min(depth,4)}{x['no']} {x['name']} | {unit} | {p}")
    print()
