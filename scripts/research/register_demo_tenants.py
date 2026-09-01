# -*- coding: utf-8 -*-
import sys

sys.path.insert(0, r"C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas")
from app import db

for code, name in [("1", "演示租户A（有案例）"), ("2", "演示租户B（有案例）")]:
    try:
        t = db.create_tenant(name, code)
        print(f"已注册: id={t['id']} name={t['name']} code={t['code']} collection={t['collection']}")
    except ValueError as e:
        print(f"注册失败 {name}: {e}")

print("\n=== 当前全部租户 ===")
for t in db.list_tenants():
    print(f"  id={t['id']} name={t['name']} code={t['code']} -> {t['collection']}")
