# -*- coding: utf-8 -*-
import json

with open(r"C:\Users\cc\AppData\Local\Temp\pi_all.json", encoding="utf-8") as f:
    d = json.load(f)
print("=== 全量接口 ===")
print("章节数:", len(d["chapters"]), "| stats:", d.get("stats"))
for ch in d["chapters"]:
    print(f"  {ch['no']} {ch['name']} ({ch['code']})")

with open(r"C:\Users\cc\AppData\Local\Temp\pi_kw.json", encoding="utf-8") as f:
    d2 = json.load(f)
print("\n=== 关键词[坑槽] ===")
for ch in d2["chapters"]:
    print(f"章节 {ch['no']} {ch['name']}:")
    for it in ch["items"]:
        print(f"  {it['no']} {it['name']} children={len(it.get('children', []))}")
        for c in it.get("children", []):
            print(f"    {c['no']} {c['name']} | {c['unit']} | {c['price']}")
