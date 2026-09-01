# -*- coding: utf-8 -*-
"""规划功能端到端测试：路网数据 → 需求分析 → 项目库"""
import json
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

def post(url, payload):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

BASE = "http://127.0.0.1:8000"

# 模拟某县道/国道路网 6 段
segments = [
    {"seg_id": "S101-K0", "road_class": "一级", "road_type": "沥青", "length_km": 3.2, "pci": 88, "rqi": 86, "rdi": 82, "sri": 84},
    {"seg_id": "S101-K3", "road_class": "一级", "road_type": "沥青", "length_km": 2.8, "pci": 72, "rqi": 80},
    {"seg_id": "G318-K10", "road_class": "二级", "road_type": "沥青", "length_km": 5.0, "pci": 60, "rqi": 75},
    {"seg_id": "G318-K15", "road_class": "二级", "road_type": "沥青", "length_km": 4.1, "pci": 86},
    {"seg_id": "X204-K5", "road_class": "三级", "road_type": "水泥", "length_km": 6.0, "pci": 78},
    {"seg_id": "X204-K11", "road_class": "三级", "road_type": "水泥", "length_km": 3.5, "pci": 91},
]

print("=" * 60)
print("[1] 养护需求分析 POST /api/v1/planning/analyze")
print("=" * 60)
result = post(f"{BASE}/api/v1/planning/analyze", segments)
print(f"总路段: {result['total']} | 需求分布: {result['summary']}")
print()
for n in result["needs"]:
    print(f"  {n['seg_id']} [{n['road_class']}{n['road_type']}] {n['indicator']}={n['indicator_value']} 阈值{n['threshold']} -> {n['need_type']} | {n['countermeasure'][:25]} | {n['quantity_km']}km 约{n['est_cost_wan']}万")

print()
print("=" * 60)
print("[2] 项目库生成 POST /api/v1/planning/projects")
print("=" * 60)
projs = post(f"{BASE}/api/v1/planning/projects", result["needs"])
print(f"项目数: {projs['total']}")
for p in projs["projects"][:6]:
    n = p["need"]
    print(f"  #{p['priority']} {n['seg_id']} {n['need_type']} | 计划{p['plan_year']} | {p['reason']}")
