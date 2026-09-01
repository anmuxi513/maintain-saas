# -*- coding: utf-8 -*-
import sys

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
from app.services import price

tests = [
    "混泥土路面板，面积约10立方米，怎么修？大概多少钱？",
    "混凝土路面板，面积约10立方米，怎么修？大概多少钱？",
    "水泥路面换板，约10立方米，多少钱？",
    "钢筋混凝土路面板损坏，约5立方米，多少钱？",
    "路面面板维修，10立方米多少钱？",
]
for q in tests:
    r = price.price_service.estimate(q)
    if r["matched"]:
        print(f"✅ [{q[:24]}...] {r['detail']} = {r['total']}元")
    else:
        print(f"⚠️ [{q[:24]}...] {r['reason']}")
