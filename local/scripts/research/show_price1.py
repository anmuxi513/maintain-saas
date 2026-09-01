# -*- coding: utf-8 -*-
import json

with open(r"C:\Users\cc\Desktop\CC\养护管理模型\local\scripts\research\ask_price1_result.json", encoding="utf-8") as f:
    d = json.load(f)

print("=== 空租户(养护管理公司) + 坑槽40平米 ===")
print("price_standard:", d.get("price_standard", ""))
print()
print("回答:")
print(d["answer"])
