# -*- coding: utf-8 -*-
"""细目清单查看工具：按章节/关键词浏览
用法: python view_price2.py          # 全部
      python view_price2.py 路面     # 按章节名含'路面'
      python view_price2.py 坑槽     # 按关键词
"""
import json
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

path = r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\data\price_list.json"
data = json.load(open(path, encoding="utf-8"))
filter_kw = sys.argv[1] if len(sys.argv) > 1 else ""

print(f"共 {data['stats']['items']} 条细目，{data['stats']['priced']} 条带价\n")

for ch in data["chapters"]:
    # 章节级过滤：匹配章节号或章节名
    if filter_kw and filter_kw not in ch["no"] and filter_kw not in ch["name"]:
        # 若关键词不是章节过滤，则按细目名过滤（在 walk 里处理）
        if not any(filter_kw in it.get("name", "") or filter_kw in it.get("no", "")
                   for sub in [ch["items"]] for it in _flat(sub)):
            continue
    print(f"## {ch['no']} {ch['name']}")

    def walk(items, depth=0):
        for it in items:
            show = (not filter_kw or filter_kw in it["name"] or filter_kw in it["no"]
                    or filter_kw in ch["no"] or filter_kw in ch["name"])
            if show:
                p = f"{it['price']:.2f} 元" if it["price"] is not None else "无价"
                unit = it["unit"] or ""
                leaf = "  " * depth
                print(f"{leaf}{it['no']} {it['name']} | {unit} | {p}" if it["children"] == [] or filter_kw
                      else f"{leaf}{it['no']} {it['name']}")
            walk(it.get("children", []), depth + 1)

    walk(ch["items"])
    print()


def _flat(items):
    out = list(items)
    for it in items:
        out += _flat(it.get("children", []))
    return out
