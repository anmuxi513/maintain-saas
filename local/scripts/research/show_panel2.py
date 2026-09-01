# -*- coding: utf-8 -*-
import json

with open(r"C:\Users\cc\Desktop\CC\养护管理模型\local\scripts\research\ask_panel_result2.json", encoding="utf-8") as f:
    d = json.load(f)

print("price_standard:", d.get("price_standard", ""))
print("price_amount:", d.get("price_amount", ""))
print()
print("回答:")
print(d["answer"])
