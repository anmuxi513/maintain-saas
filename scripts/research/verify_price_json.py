# -*- coding: utf-8 -*-
"""验证解析后的 JSON 数据质量"""
import json
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

with open(r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\data\price_list.json", encoding="utf-8") as f:
    data = json.load(f)

print("stats:", data["stats"])

# 检查：单价为 0 / 无单价 / 类型异常
zero = []
none_price = []
str_price = []
for ch in data["chapters"]:
    def walk(items):
        for it in items:
            if it["price"] is None:
                none_price.append(f"{it['no']} {it['name']}")
            elif it["price"] == 0:
                zero.append(f"{it['no']} {it['name']}")
            elif not isinstance(it["price"], (int, float)):
                str_price.append(f"{it['no']} {it['price']!r}")
            walk(it["children"])
    walk(ch["items"])

print(f"\n单价为0: {len(zero)} 条")
for z in zero[:15]:
    print("  ", z)
print(f"\n无单价(None): {len(none_price)} 条")
for n in none_price[:10]:
    print("  ", n)
print(f"\n非数值单价: {len(str_price)} 条")

# 抽样验证具体条目
print("\n=== 抽样验证 ===")
for ch in data["chapters"]:
    if ch["no"] == "3-2":
        for it in ch["items"]:
            if it["no"] in ("B201", "B202"):
                print(f"{it['no']} {it['name']} unit={it['unit']} price={it['price']}")
                for c in it["children"]:
                    print(f"   {c['no']} {c['name']} unit={c['unit']} price={c['price']}")
                    for cc in c["children"]:
                        print(f"      {cc['no']} {cc['name']} unit={cc['unit']} price={cc['price']}")
