# -*- coding: utf-8 -*-
import json

with open(r"C:\Users\cc\Desktop\CC\养护管理模型\local\scripts\research\full_result2.json", "r", encoding="utf-8") as f:
    d = json.load(f)

print("全文命中:", len(d.get("full_hits", [])), "条")
for h in d.get("full_hits", []):
    cat = h["payload"].get("category", "")[:30]
    print(f"  score={h['score']:.3f} [{cat}] {h['text'][:40]}")
print()
print("=== 回答 ===")
print(d["answer"][:1000])
