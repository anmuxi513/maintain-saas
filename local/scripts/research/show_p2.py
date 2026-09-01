# -*- coding: utf-8 -*-
import json

with open(r"C:\Users\cc\Desktop\CC\养护管理模型\local\scripts\research\ask_p2_result.json", encoding="utf-8") as f:
    d = json.load(f)

print("=== 有案例租户(1) + 坑槽40平米 ===")
print("price_standard:", d.get("price_standard", ""))
print()
print("回答:")
print(d["answer"])
