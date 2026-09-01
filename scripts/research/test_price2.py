# -*- coding: utf-8 -*-
"""测试价格服务：完整映射+分档+单位校验"""
import sys

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
from app.services import price

print("带价细目总数:", len(price.price_service.items))

tests = [
    "沥青路面坑槽，面积约40平米，怎么修？",          # 无等级→单层123.5
    "沥青路面坑槽（重），面积约40平米，怎么修？",       # 重→三层551
    "沥青路面坑槽（轻），面积约40平米，怎么修？",       # 轻→单层
    "沥青路面龟裂，面积约120平米，怎么修？",           # 龟裂→灌缝(8.9/m)×120 → 单位不符提示？
    "沥青路面裂缝，长度约50米，怎么修？",             # 裂缝→灌缝 8.9/m × 50
    "水泥路面裂缝封补，长度约30米，怎么修？",          # 水泥裂缝→B201-4-1 9.19/m
    "路面沉陷，面积约200平米，怎么修？",              # 沉陷→压浆 307.33/m²
    "重新施划热熔标线，面积约100平米，多少钱？",       # 标线→热熔49.86/m²
    "更换波形护栏，长度约10米，多少钱？",             # 护栏→两波板201.76/m
    "桥面铺装维修，面积约50平米，多少钱？",           # 桥面→m³ 单位不符
]
for q in tests:
    r = price.price_service.estimate(q)
    if r["matched"]:
        print(f"\n[{q[:22]}...]")
        print(f"  ✅ {r['detail']} = {r['total']}元")
    else:
        print(f"\n[{q[:22]}...]")
        print(f"  ⚠️ {r['reason']}")
