# -*- coding: utf-8 -*-
import sys

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
from app.services import price

ps = price.price_service
for r in ps.items:
    print(f"{r['no']} | {r['name']} | {r['price']} | {r['unit']}")
