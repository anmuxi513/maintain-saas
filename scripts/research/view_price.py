# -*- coding: utf-8 -*-
"""细目清单查看工具：按章节/关键词浏览"""
import json
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

path = r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\data\price_list.json"
data = json.load(open(path, encoding="utf-8"))

# 交互式：python view_price.py [关键词] 或 [章节号]
kw = sys.argv[1] if len(sys.argv) > 1 else ""
chap_no = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("3-") else ""

print(f"共 {data['stats']['items']} 条细目，{data['stats']['priced']} 条带价\n")

for ch in data["chapters"]:
    if chap_no and ch["no"] != chap_no:
        continue
    print(f"## {ch['no']} {ch['name']}")
    def walk(items, depth=0):
        for it in items:
            if kw and kw not in it["name"]:
                pass  # 有关键词过滤时下面判断
            if kw:
                if kw in it["name"]:
                    p = f"{it['price']:.2f}" if it["price"] is not None else "无价"
                    print(f"  {'  '*depth}{it['no']} {it['name']} | {it['unit']} | {p}")
            else:
                p = f"{it['price']:.2f}" if it["price"] is not None else ""
                mark = "" if it["children"] else (f" | {it['unit']} | {p} 元" if p else "（无价）")
                print(f"  {'  '*depth}{it['no']} {it['name']}{mark}")
            walk(it.get("children", []), depth + 1)
    walk(ch["items"])
    print()
