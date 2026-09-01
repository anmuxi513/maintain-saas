# -*- coding: utf-8 -*-
import sys

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
from app.services import price

q = "混泥土路面板，面积约10立方米，怎么修？大概多少钱？"
print("=== 输入:", q)
print("检测病害:", price.price_service._detect_disease(q))
print("检测等级:", price.price_service._detect_level(q))
print("检测路面类型:", price.price_service._detect_road_type(q))
print("提取数量/单位:", price.price_service._extract_qty_unit(q))
r = price.price_service.estimate(q)
print("estimate 结果:", r)
print()
print("=== 关键词兜底测试 ===")
# 手动测试：细目里有没有"路面板"
hits = [x for x in price.price_service.items if "路面板" in x["name"] or "面板" in x["name"]]
print("含'路面板/面板'的细目:", [(h['no'], h['name'], h['price'], h['unit']) for h in hits])
