# -*- coding: utf-8 -*-
"""养护规划功能演示：真实场景
场景：某县管养 6 段公路，年度路况检测后要做养护需求分析和项目库
"""
import json
import urllib.request

def post(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

BASE = "http://127.0.0.1:8000"

# 检测台账：6 段路的 PCI/RQI（模拟 2026 年度检测结果）
segments = [
    {"seg_id": "G318-K0", "road_class": "二级", "road_type": "沥青", "length_km": 6.0, "pci": 58, "rqi": 70},
    {"seg_id": "G318-K6", "road_class": "二级", "road_type": "沥青", "length_km": 5.5, "pci": 82, "rqi": 80},
    {"seg_id": "S206-K0", "road_class": "一级", "road_type": "沥青", "length_km": 4.2, "pci": 75, "rqi": 78},
    {"seg_id": "S206-K4", "road_class": "一级", "road_type": "沥青", "length_km": 3.8, "pci": 88, "rqi": 85},
    {"seg_id": "X301-K0", "road_class": "三级", "road_type": "水泥", "length_km": 8.0, "pci": 70},
    {"seg_id": "X301-K8", "road_class": "三级", "road_type": "水泥", "length_km": 7.2, "pci": 88},
]

print("=" * 66)
print("第一步：把检测台账提交给系统 → 自动做养护需求分析")
print("=" * 66)
r = post(f"{BASE}/api/v1/planning/analyze", segments)
print(f"结果：{r['total']} 段路，需求分布 {r['summary']}\n")
print(f"{'路段':<10}{'等级':<6}{'指标':<6}{'值':<6}{'阈值':<6}{'需求类型':<8}{'建议对策'}")
print("-" * 66)
for n in r["needs"]:
    print(f"{n['seg_id']:<10}{n['road_class']:<6}{n['indicator']:<6}{n['indicator_value']:<6}{n['threshold']:<6}{n['need_type']:<8}{n['countermeasure'][:30]}")

print()
print("=" * 66)
print("第二步：把需求清单提交 → 自动生成项目库（按优先级 + 计划年份）")
print("=" * 66)
p = post(f"{BASE}/api/v1/planning/projects", r["needs"])
print(f"项目库：{p['total']} 个项目\n")
print(f"{'优先级':<8}{'路段':<10}{'需求类型':<8}{'计划年':<8}{'资金(万)':<10}{'排序理由'}")
print("-" * 66)
for item in p["projects"]:
    n = item["need"]
    print(f"#{item['priority']:<7}{n['seg_id']:<10}{n['need_type']:<8}{item['plan_year']:<8}{n['est_cost_wan']:<10}{item['reason'][:25]}")
