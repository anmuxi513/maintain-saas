# -*- coding: utf-8 -*-
"""养护规划服务：需求分析 → 项目库（基于 JTG/T 5310-2026 第5.6/6.3节 + 附录D）

功能：
1. analyze_network(segments): 输入路网技术状况数据 → 输出养护需求清单
   - 按 5.3 养护工程阈值判定：指标值达阈值 → 预防/修复养护需求
   - 按 5.6.2/5.6.3：低于阈值列养护工程需求；其余列日常养护需求
   - 输出：位置、病害、指标值、阈值、养护类型、对策、工程量
2. build_project_library(needs, budget): 需求清单 → 项目库（按 6.3 优先级排序）
   - 优先级：结构安全 > 技术状况连续差 > 预防养护高效益 > 其他
"""
from dataclasses import dataclass, field, asdict

# ---------- 数据结构 ----------

@dataclass
class RoadSegment:
    """路网路段技术状况数据（输入）"""
    seg_id: str                 # 路段编号
    road_class: str             # 公路等级：高速/一级/二级/三级/四级
    road_type: str              # 路面类型：沥青/水泥
    length_km: float            # 路段长度(km)
    pci: float                  # 路面损坏状况指数
    rqi: float | None = None    # 行驶质量指数
    rdi: float | None = None    # 车辙深度指数
    sri: float | None = None    # 抗滑性能指数
    disease: str = ""           # 主要病害描述
    remark: str = ""            # 备注


@dataclass
class NeedItem:
    """养护需求条目（输出）"""
    seg_id: str
    road_class: str
    road_type: str
    location: str               # 位置（起点-终点桩号，简化为 seg_id）
    indicator: str              # 触发的指标（PCI/RQI/RDI/SRI）
    indicator_value: float
    threshold: float            # 阈值
    need_type: str              # 预防养护/修复养护/日常养护
    countermeasure: str         # 建议对策（按附录B简配）
    quantity_km: float          # 工程量(km)
    est_cost_wan: float = 0.0   # 资金估算(万元)


@dataclass
class ProjectItem:
    """项目库条目（输出）"""
    need: dict                  # 来源需求
    priority: int               # 优先级（1最高）
    plan_year: int              # 计划年份
    status: str = "planned"     # planned/approved/done
    reason: str = ""            # 优先排序理由


# ---------- 阈值表（5.3.2，简配版） ----------

# 沥青路面预防养护阈值: {公路等级: {指标: 阈值}}
ASP_PREV_THRESHOLD = {
    "高速": {"PCI": 90, "RQI": 85, "RDI": 80, "SRI": 85},
    "一级": {"PCI": 90, "RQI": 85, "RDI": 80, "SRI": 85},
    "二级": {"PCI": 85, "RQI": 85},
    "三级": {"PCI": 80, "RQI": 80},
    "四级": {"PCI": 80, "RQI": 80},
}
# 水泥路面预防养护阈值
CEM_PREV_THRESHOLD = {
    "高速": {"PCI": 90},
    "一级": {"PCI": 90},
    "二级": {"PCI": 80},
    "三级": {"PCI": 80},
    "四级": {"PCI": 80},
}
# 修复养护触发：低于预防阈值 15 分（简配，正式按 JTG 5110 中/3类）
REPAIR_GAP = 15

# 附录B 简配对策库：按路面类型 × 养护类型 → 对策
COUNTERMEASURES = {
    ("沥青", "预防养护"): "微表处/薄层罩面（附录B-1，适用各等级）",
    ("沥青", "修复养护"): "铣刨重铺或就地热再生（附录B-3）",
    ("水泥", "预防养护"): "裂缝密封/灌浆稳板（附录B-2）",
    ("水泥", "修复养护"): "全厚式修复或换板（附录B-4）",
    ("沥青", "日常养护"): "日常巡查、裂缝灌缝、小修小补",
    ("水泥", "日常养护"): "日常巡查、填缝料更换、小修小补",
}


def _get_threshold(seg: RoadSegment) -> dict:
    table = ASP_PREV_THRESHOLD if seg.road_type == "沥青" else CEM_PREV_THRESHOLD
    return table.get(seg.road_class, table.get("二级", {}))


def analyze_network(segments: list[RoadSegment], unit_cost: float = 50.0) -> list[NeedItem]:
    """养护需求分析：按阈值判定需求类型并生成清单（规范5.6）"""
    needs: list[NeedItem] = []
    for seg in segments:
        thr = _get_threshold(seg)
        indicators = [("PCI", seg.pci), ("RQI", seg.rqi), ("RDI", seg.rdi), ("SRI", seg.sri)]
        triggered = None
        for name, val in indicators:
            if val is None or name not in thr:
                continue
            if val < thr[name]:
                triggered = (name, val, thr[name])
                break

        if triggered:
            name, val, threshold = triggered
            need_type = "修复养护" if val < threshold - REPAIR_GAP else "预防养护"
            counter = COUNTERMEASURES.get((seg.road_type, need_type), "专项调查后确定")
            est = seg.length_km * unit_cost  # 简配：km × 单价
            needs.append(NeedItem(
                seg_id=seg.seg_id,
                road_class=seg.road_class,
                road_type=seg.road_type,
                location=f"{seg.seg_id}路段",
                indicator=name,
                indicator_value=val,
                threshold=threshold,
                need_type=need_type,
                countermeasure=counter,
                quantity_km=seg.length_km,
                est_cost_wan=round(est, 1),
            ))
        else:
            needs.append(NeedItem(
                seg_id=seg.seg_id,
                road_class=seg.road_class,
                road_type=seg.road_type,
                location=f"{seg.seg_id}路段",
                indicator="—",
                indicator_value=0,
                threshold=0,
                need_type="日常养护",
                countermeasure=COUNTERMEASURES.get((seg.road_type, "日常养护"), "日常养护"),
                quantity_km=seg.length_km,
                est_cost_wan=round(seg.length_km * unit_cost * 0.3, 1),
            ))
    return needs


def build_project_library(needs: list[NeedItem], plan_years: int = 3, year_start: int = 2027) -> list[ProjectItem]:
    """项目库：按规范6.3优先级排序（结构安全>连续差>预防高效益>其他）"""
    # 优先级：修复养护 > 预防养护 > 日常养护（简配实现6.3.1）
    def priority_key(n: NeedItem):
        if n.need_type == "修复养护":
            return 0
        if n.need_type == "预防养护":
            return 1
        return 2

    sorted_needs = sorted(needs, key=priority_key)
    projects = []
    for i, n in enumerate(sorted_needs):
        reason_map = {
            "修复养护": "结构/技术状况低于修复阈值，须优先处理",
            "预防养护": "处于预防养护窗口期，预防效益高",
            "日常养护": "未达工程阈值，日常维护即可",
        }
        projects.append(ProjectItem(
            need=asdict(n),
            priority=i + 1,
            plan_year=year_start + (i // 3) % plan_years,
            reason=reason_map.get(n.need_type, ""),
        ))
    return projects
