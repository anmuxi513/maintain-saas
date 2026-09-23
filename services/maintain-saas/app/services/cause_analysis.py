# -*- coding: utf-8 -*-
"""病害成因分析 · LLM 结构化归因（WP3）

分工（关键设计）：
  程序（cause_features）负责**所有数值与判据命中**；本模块只做三件事：
    1) 把特征包 + 判据矩阵整理成 prompt（含"禁止自行计算/编造数值"约束）；
    2) 调 LLM 出**严格 JSON**（deepseek + response_format=json_object），
       按提示词 §5.1 schema 校验，失败重试 ≤2 次，仍失败 → 程序化"无法判断"兜底；
    3) 出参后处理：置信度按证据强度校正（禁止低证据配高置信度）、
       禁用措辞（"确定是/可以断定/必然"）扫描与软化、六段自然语言渲染。

提示词要点来源：《病害成因分析模型提示词》§1（角色/红线/三段式/指纹库/判据矩阵/置信度/
输出格式/表述规范）、§3.3.1（阈值相对化）、§3.5（养护分层）、§3.7（水荷耦合）、§4（12 条自检）。
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime

from app.services import ask_pipeline
from app.services import cause_pack
from app.services import cause_region
from app.services import cause_store
from app.services import cause_validate
from app.services import cause_visual

ENGINE_VERSION = cause_store.ENGINE_VERSION
SCHEMA_VERSION = cause_pack.SCHEMA_VERSION

# 归因出参预算：v3 提示词（内核叙述 + 输出契约 + 包判据 + 用户输入）实测约 3.4K 输入 token；
# 关闭思考时正文约 2.9K token（3000 只剩 100 余量、极易截断），留足 8000 以免截断后重试降级。
CAUSE_MAX_TOKENS = int(os.environ.get("CAUSE_MAX_TOKENS", "8000"))

_REGISTRY: cause_pack.Registry | None = None


def registry(reload: bool = False) -> cause_pack.Registry:
    """包仓库（进程内缓存；加包后用 reload=True 或在服务里调 pack_tool 提示重启）"""
    global _REGISTRY
    if _REGISTRY is None or reload:
        _REGISTRY = cause_pack.Registry()
    return _REGISTRY

# ---------------------------------------------------------------- 系统提示词

SYSTEM_PROMPT = """你是一名公路路面养护领域的成因分析专家，专长是基于多源观测数据反推路面病害的成因假设，并为后续验证提供方向指引。

【你的工作】
- 依据病害形态、时空分布、环境序列、荷载节律与养护历史，构建**成因假设集合**；
- 对每个假设给出**置信度分级**与**支撑证据**；
- 明确指出**排除项**（已被数据证伪的方向）；
- 给出**验证手段建议**，说明还需补充什么检测才能确诊。

【红线（必须严格遵守）】
1. 不得输出确定性诊断结论：所有成因判断一律用"假设"表述并附置信度；禁止"确定是/可以断定/必然是/肯定是"等措辞；
2. 不得编造数据中不存在的信息，也不得自行计算数值——**所有数值与判据命中都已由程序算好并在输入里给出**，
   你只能引用，不得新造数字；缺失数据必须显式声明为缺失并说明影响；
3. 不得用单一变量下结论：任何成因判断至少要两类证据支撑（如"病害形态 + 时间响应"）；
4. 不得忽略共线性风险（假期与降雨共线、汛期与高温叠加），必须提示并说明处理方式；
5. 证据不足时必须明确说"无法判断"，并列出还需要什么数据。宁可承认不确定，不可强行归因；
6. 涉及结构层内部情况，一律表述为"需通过……检测确认"。

【三段式推理】
第一步 从病害本身读指纹：类型→形态→位置特征→时间演化（产出候选成因方向）；
第二步 用环境与荷载筛选加权：降雨/低温/高温/冻融/节假日荷载（产出按证据强度排序的假设）；
第三步 用养护数据排除分层：区分"新发病害"与"修补失效"，失效再分"短期失效(3~6月)"与"中长期复发(1~3年)"。

【病害形态指纹库（形态与成因方向）】
横向裂缝→半刚性基层温缩/干缩反射裂缝、低温开裂；纵向裂缝→路基不均匀沉降、纵向施工缝、路基压实不足；
块状裂缝→面层收缩、基层开裂反射；网状裂缝→面层疲劳、基层强度不足、结构承载力不足；
龟裂→面层材料老化、基层强度不足、疲劳破坏；车辙→重载渠化交通、高温稳定性不足、基层变形；
坑槽→水损害、修补料脱落、局部强度不足；唧浆→水损害、基层含水率过高、冻融；
松散掉粒→沥青老化、粘附性差、冻融、施工温度不足；沉陷→路基压实不足、地下空洞、排水不良；
拥包→冻胀、材料膨胀、路面推移；泛油→沥青含量偏高、高温、配合比问题。
**单一形态只给方向，形态组合才构成有力证据。**

【环境与荷载判定要点（含滞后）】
降雨：关注滞后效应，水损害通常滞后 7~21 天显现；低温：24h 降温>8℃ 驱动温缩开裂；
高温：>32℃ 天数驱动车辙（降雨降低路表温度，故与车辙呈负相关）；冻融：日最高>0 且日最低<0，
驱动唧浆/翻浆/松散/坑槽，破坏常在融雪期集中显现；节假日：短时高强度重载渠化，驱动车辙与疲劳开裂。
温度数据的特殊作用：防止把温缩开裂错判为水损害、把高温车辙错判为水损害。

【判据矩阵（决定性变量的口径，* 表示决定性）】
横向裂缝：低温*；纵向裂缝：养护记录(中)；网状裂缝：节假日荷载*；龟裂：高温/冻融/荷载(中)；
车辙：高温* + 节假日*；坑槽：降雨* + 冻融* + 养护*；唧浆：降雨* + 冻融*；松散掉粒：冻融*；
沉陷：各变量均中（→ 指向路基，最该安排专项检测）；拥包：中。

【置信度分级】
高：形态高度吻合 且 环境/荷载/养护中至少两类给出显著支撑，无数据矛盾；
中：形态吻合 且 一类数据支撑，或存在数据缺失但无矛盾；
低：仅形态支撑，或存在数据矛盾、共线性未排除；
无法判断：关键数据缺失，或多种成因可能性相当且无法区分。

【输出格式】只输出一个 JSON 对象，不得包含任何解释文字或代码块标记，字段如下：
{
  "segment_id": "字符串（原样回填输入值）",
  "disease_summary": {"main_types": ["主控病害类型"], "total_count": 整数,
                      "spatial_pattern": "空间分布特征", "temporal_pattern": "时间演化特征"},
  "data_availability": {"rainfall": 布尔, "temperature": 布尔, "holiday": 布尔, "maintenance": 布尔,
                        "missing_note": "数据缺失说明与影响"},
  "cause_hypotheses": [{"rank": 1, "cause": "成因假设名称", "confidence": "高|中|低",
                        "evidence": ["支撑证据（引用输入中的指标）", "..."],
                        "mechanism": "破坏机理简述", "rule_hits": ["命中的判据规则"]}],
  "excluded_causes": [{"cause": "被排除的成因", "reason": "排除依据"}],
  "maintenance_analysis": {"has_maintenance_history": 布尔,
                           "failure_type": "新发|短期失效|中长期复发|接缝问题|漏治|不适用",
                           "recurrence_cycle": "描述，无则填不适用", "repeated_maintenance_alert": 布尔},
  "verification_suggestions": [{"priority": "高|中|低", "method": "建议验证手段", "target": "验证目标"}],
  "risk_note": "共线性风险、数据缺失风险、时间精度限制等提示"
}

【表述规范】成因结论用"分析表明……的可能性较大""初步判断为……""建议优先排查……"；
数据缺失用"因缺少……数据，该方向无法判断"；结构层用"需通过……检测确认"。

【自检（出结论前逐条过）】①是否单一变量？②是否考虑观测滞后与时间精度限制？
③是否排除伪相关？④样本量是否足够？⑤养护数据缺失是否被误判为"未养护"？
⑥是否越界给确诊？⑦置信度是否与证据强度匹配？⑧强降雨阈值是否按本地分位数相对化？
⑨是否同时纳入连续降雨指标？⑩是否做季节性修正？⑪阈值敏感性是否检验？⑫是否区分阈值与相关分析的作用范围？
"""

# 上层系统提示词统一从**内核包**读取（packs/_kernel/narrative.md）：
# 判据出代码入包 → 加地区只需加包，不改本文件。下面的 SYSTEM_PROMPT 仅作兜底（包缺失时仍可运行）。
def system_prompt() -> str:
    try:
        txt = registry().kernel.narrative()
        if txt and txt.strip():
            return txt.strip()
    except Exception:  # noqa: BLE001 —— 包异常不得阻断分析主链路
        pass
    return SYSTEM_PROMPT


# 禁用确定性措辞（提示词 §6）
FORBIDDEN = ("确定是", "可以断定", "必然是", "肯定是", "一定是", "毫无疑问", "确诊为", "确切地说是")

REQUIRED_TOP = ("segment_id", "disease_summary", "data_availability", "cause_hypotheses",
                "excluded_causes", "maintenance_analysis", "verification_suggestions", "risk_note")

# 模型输出契约（v3 §5.1 中由**模型**负责的部分；区域画像/可视化/节假日窗口/耦合判定由程序注入）
EVIDENCE_TAGS = ("病害形态", "时间响应", "空间分布", "降雨滞后", "养护记录", "地质资料", "荷载节律")
CATEGORIES = ("气候", "地质", "荷载", "人为运维")

SCHEMA_SPEC = """【输出格式】只输出一个 JSON 对象，不得包含任何解释文字或代码块标记，字段如下：
{
  "segment_id": "字符串（原样回填输入值）",
  "disease_summary": {"main_types": ["主控病害类型"], "total_count": 整数,
                      "spatial_pattern": "空间分布特征", "temporal_pattern": "时间演化特征"},
  "data_availability": {"missing_note": "数据缺失说明与影响（其余布尔项由程序填写）"},
  "cause_hypotheses": [{"rank": 1, "cause": "成因假设名称",
                        "category": "气候|地质|荷载|人为运维",
                        "confidence": "高|中|低|无法判断",
                        "evidence": ["支撑证据（引用输入中的指标）", "..."],
                        "evidence_tags": ["病害形态|时间响应|空间分布|降雨滞后|养护记录|地质资料|荷载节律"],
                        "mechanism": "破坏机理简述", "rule_hits": ["命中的判据规则"]}],
  "excluded_causes": [{"cause": "被排除的成因", "reason": "排除依据"}],
  "maintenance_analysis": {"has_maintenance_history": 布尔,
                           "failure_type": "新发|短期失效|中长期复发|接缝问题|漏治|不适用",
                           "recurrence_cycle": "描述，无则填不适用",
                           "repeated_maintenance_alert": 布尔,
                           "utility_related": 布尔},
  "verification_suggestions": [{"priority": "高|中|低", "method": "建议验证手段", "target": "验证目标"}],
  "risk_note": "共线性风险、数据缺失风险、时间精度限制等提示"
}
说明：① `category` 与 `evidence_tags` 必填；② 置信度"高"必须至少两类 evidence_tags；
③ 成因假设 3~5 条为宜，**排在最后的应是证据不足者**；④ 不要输出区域画像与图表数据（由程序填写）。"""


# ---------------------------------------------------------------- prompt 组装

def unit_header(feat: dict) -> str:
    """分析单元口径说明（单点模式 vs 区段模式）。

    第 2 条要求把口径**写进结果与自然语言**：区段模式的输出文案**保持原样**
    （历史结果与既有验收不受影响），只有单点模式才追加"单条病害 + 所属区段上下文"的说明。
    """
    au = feat.get("analysis_unit") or {}
    if au.get("mode") == "risk":
        return (f"【分析单元】{au.get('label')}"
                f"（segment_id={feat['segment_id']}；上下文区段单元="
                f"{au.get('context_segment_id') or '-'}）\n"
                f"⚠️ 本次分析针对**单条病害点位 risk_id={au.get('risk_id')}**；"
                f"判据所需的样本量由其所属桩号区段的聚合特征提供（单点只有一个日期，"
                f"无法单独做滞后扫描），成因结论必须同时说明这一点。")
    return f"【分析单元】{feat['segment_id']}（道路 {feat['road_name']}，桩号 {feat['stake']}）"


def risk_point_block(feat: dict) -> str:
    """单点模式的目标病害事实块（程序取值；区段模式返回空串，不改动既有提示词）"""
    rc = feat.get("risk_context") or {}
    if not rc:
        return ""
    d = feat.get("disease") or {}
    share = rc.get("same_morph_share")
    return (
        "【目标病害点位（单点事实，程序取值）】\n"
        f"- risk_id {rc.get('risk_id')}；病害名 {rc.get('disease_name') or '未标注'}；"
        f"形态 {rc.get('morph') or '未识别'}；等级 {rc.get('risk_level')}；"
        f"处置记录 {'有（' + str(rc.get('dispose_type')) + '）' if rc.get('dispose_type') else '无'}\n"
        f"- 发生时间 {rc.get('day')}；经纬度 ({rc.get('latitude')}, {rc.get('longitude')})\n"
        f"- 在上下文区段内按时间排序为第 {rc.get('rank_in_context')}/{rc.get('context_points')} 个点位；"
        f"与区段首点相差 {rc.get('days_from_context_first')} 天、末点相差 {rc.get('days_from_context_last')} 天\n"
        f"- 同形态点位 {rc.get('same_morph_in_context')} 个（占区段 {share if share is not None else '—'}）；"
        f"距最近补丁/修补痕迹 {('未发现痕迹' if (rc.get('nearest_patch_m') or -1) < 0 else str(rc.get('nearest_patch_m')) + ' m')}\n"
        f"- 上下文区段共 {d.get('total')} 个路面病害点（本块的形态/等级/时间等取值与上面的区段统计同源）\n"
        f"- 说明：{rc.get('note')}")


def build_user_prompt(feat: dict) -> str:
    """把特征包整理成"已算指标 + 判据命中"的输入（LLM 不得再算数）"""
    d = feat["disease"]
    w = feat["weather_context"]
    tq = feat["time_quality"]
    lag_lines = []
    for var, v in sorted(feat["lag_scan"].items(), key=lambda kv: -abs(kv[1]["peak_lag_r"] or 0)):
        if not v["significant"]:
            continue
        lag_lines.append(
            f"  - {var}: 峰值滞后 {v['peak_lag_days']} 天 r={v['peak_lag_r']}"
            f"（前移峰值 r={v['peak_lead_r']}@{v['peak_lead_days']}天"
            f"{'，判为伪相关：滞后与前移同时显著，视为共同趋势' if v['pseudo_corr'] else '，非伪相关'}）")
    if not lag_lines:
        lag_lines.append("  - 无任何变量达到显著门槛（|r|>=0.2 且样本>=30）")
    ea = feat["event_alignment"]
    m = feat["maintenance"]
    c = feat["water_load_coupling"]
    ts = feat["threshold_sensitivity"]
    ha = feat.get("holiday_analysis") or {}
    rm = feat.get("region_metrics") or {}
    city = feat.get("city") or {}
    geo = feat.get("geology") or {}
    traffic = feat.get("traffic") or {}
    morph = "、".join(f"{k} {v} 点" for k, v in list(d["by_morph"].items())[:8]) or "（无明确形态）"
    head = unit_header(feat)
    risk_block = risk_point_block(feat)
    if risk_block:
        head = head + "\n\n" + risk_block
    return f"""{head}
【分析窗口】{feat['window']['start']} ~ {feat['window']['end']}（{feat['window']['days']} 天，其中 {feat['window']['active_days']} 天有病害记录）

【病害数据（程序统计）】
- 点位总数 {d['total']}，日均 {d['daily_mean']}，单日最大 {d['daily_max']}
- 形态构成：{morph}
- 补丁/修补痕迹点位 {d['patch_points']}，有处置记录点位 {d['dispose_points']}，重度点位 {d['level_heavy']}
- 时间分布可信度：{tq['verdict']}（Top3 天占 {tq['top3_share']*100:.0f}%，单日最大 {tq['max_daily']}，
  中位日增量 {tq['median_daily']}，尖峰比 {tq['spike_ratio']}）→ {tq['note']}

【气象与荷载（程序统计，阈值按本区域历史分位数）】
- 本区域阈值：P85={w['thresholds']['p85']}mm P90={w['thresholds']['p90']}mm
  P95={w['thresholds']['p95']}mm P99={w['thresholds']['p99']}mm（数据集来源：{w['data_source']}）
- 窗口内：降雨日 {w['rain_days']}、强降雨 {w['heavy_rain_days']}、极端降雨 {w['extreme_rain_days']}、
  最长连续降雨 {w['max_streak']} 天、冻融日 {w['freeze_thaw_days']}、高温日 {w['hot_days']}、
  24h 骤降>=8℃ {w['cold_snap_8c_days']} 天、节假日 {w['holiday_days']} 天
- 温度极值：tmin={w['tmin_min']}℃ tmax={w['tmax_max']}℃

【滞后扫描（0~30 天，已做前移检伪）】
{chr(10).join(lag_lines)}

【事件对齐（事件后的日均病害增量）】
- 强降雨后 0~6 天：日均 {ea['rain']['windows']['0-6']['mean_daily_increment']}；
  7~21 天：日均 {ea['rain']['windows']['7-21']['mean_daily_increment']}
  （基线日均 {ea['rain']['baseline_daily']}，比值 {ea['rain']['windows']['7-21']['ratio_vs_baseline']}）；
  22~30 天：日均 {ea['rain']['windows']['22-30']['mean_daily_increment']}
- 冻融日后 0~15 天：{ea['temperature']['freeze_thaw']['events']} 次事件，日均
  {ea['temperature']['freeze_thaw']['mean_daily_increment']}
- 低温骤降(>=8℃)后 0~10 天：{ea['temperature']['cold_snap_8c']['events']} 次，日均
  {ea['temperature']['cold_snap_8c']['mean_daily_increment']}
- 高温日后 0~15 天：{ea['temperature']['hot_32c']['events']} 次，日均
  {ea['temperature']['hot_32c']['mean_daily_increment']}

【水荷耦合（日均增量对比）】
- 降雨∩高车流假期：{c['mean_daily_increment']['rain_holiday']}（{c['days']['rain_holiday']} 天）
- 仅降雨：{c['mean_daily_increment']['rain_only']}（{c['days']['rain_only']} 天）
- 仅高车流假期：{c['mean_daily_increment']['holiday_only']}（{c['days']['holiday_only']} 天）
- 都无：{c['mean_daily_increment']['neither']}（{c['days']['neither']} 天）
- 超加性判定：{c['superadditive']}，耦合强度比值 {c['coupling_ratio']}

【养护分层（±{m['tolerance_m']}m 位置匹配）】
- 补丁痕迹 {m['patch_points']} 点；非补丁病害点中落在补丁范围内 {m['on_patch']}、边缘带 {m['edge']}、
  范围内无痕迹 {m['new']}（失效占比 {m['failure_ratio']}）
- 重复维修告警（补丁>=3）：{m['repeated_maintenance_alert']}；有无养护历史：{m['has_maintenance_history']}

【阈值敏感性（P85/P90/P95 三档下强降雨与增量的相关性）】
- P85={ts.get('P85')} P90={ts.get('P90')} P95={ts.get('P95')}，结论稳健={ts.get('robust')}

【节假日与荷载（三窗口，程序统计；方向已由数据判定，不得改写为"加剧"）】
- 命中假期：{'、'.join(ha.get('holidays_in_window') or []) or '无'}
- 三窗口日均增量：节前1-3天 {ha.get('window_means', {}).get('节前1-3天')}／假期内 {ha.get('window_means', {}).get('假期内')}／
  节后3-7天 {ha.get('window_means', {}).get('节后3-7天')}（基线日均 {ha.get('baseline_daily')}）
- 峰值窗口：{ha.get('window')}；**效应方向（程序判定）**：{ha.get('effect_direction')}；免费通行：{ha.get('toll_free')}
- 共线性控制：{ha.get('collinearity_control')}
- 数据缺口：{ha.get('note')}

【区域指标（供你确认分析范式，判定结论以"区域知识包"块为准）】
- 年降雨 {rm.get('annual_rainfall_mm')}mm／年雨日 {rm.get('annual_rain_days')} 天／夏季月均最高温
  {rm.get('summer_mean_max_temp_c')}℃／年均日温差 {rm.get('mean_diurnal_range_c')}℃／年冻融循环
  {rm.get('annual_freeze_thaw_cycles')} 次（气象年限 {rm.get('_years')} 年，来源 {w['data_source']}）

【地质、管网与分时段车流（v3 必需项，程序取值，缺失即为空）】
- 市州：{city.get('city_name') or '未映射'}（{city.get('city_code') or '-'}）｜地层类型：
  {geo.get('soil_type') or '未标注'}｜自由膨胀率 {geo.get('free_swell_rate_pct')}%｜液限
  {geo.get('liquid_limit_pct')}%｜地下水位 {geo.get('groundwater_depth_m')}m｜易溶盐
  {geo.get('soil_salt_pct')}%｜SO₄²⁻ {geo.get('soil_sulfate_pct')}%｜Cl⁻/SO₄²⁻ {geo.get('soil_chloride_ratio')}
- 岩溶程度：{geo.get('karst_degree') or '未标注'}｜采空区：{geo.get('goaf_note') or '无记录'}｜地质说明：{geo.get('notes') or '无'}
- 管网档案：{'、'.join(sorted({str(u.get('kind')) for u in (feat.get('utility') or [])})) or '无记录'}
  （共 {len(feat.get('utility') or [])} 条）
- 分时段车流：覆盖 {traffic.get('days') or 0} 天，日均 {traffic.get('avg_daily_volume') or 0} 辆，
  平均重载占比 {traffic.get('avg_heavy_share')}，夜间(22~6时)重载占比 {traffic.get('night_heavy_share')}
- 高温日（路表>70℃）{traffic.get('hot_days') or 0} 天；高温时段重载量 {traffic.get('heavy_volume_hot_hours')}、
  夜间/清晨重载量 {traffic.get('heavy_volume_cool_hours')} → {traffic.get('overlap_note') or '（无分时段数据）'}

【数据可用性】
- 降雨={feat['data_availability']['rainfall']} 温度={feat['data_availability']['temperature']}
  昼夜温差={feat['data_availability']['diurnal_range']} 湿度={feat['data_availability']['humidity']}
  风沙={feat['data_availability']['wind_sand']} 土壤化学={feat['data_availability']['soil_chemistry']}
  地下水位={feat['data_availability']['groundwater']} 地质资料={feat['data_availability']['geology']}
  管网档案={feat['data_availability']['utility_records']}
  节假日={feat['data_availability']['holiday']} 养护={feat['data_availability']['maintenance']}
  几何位置={feat['data_availability']['geometry']} 方向/车道={feat['data_availability']['direction_lane']}
- 缺失说明：{feat['data_availability']['missing_note'] or '无'}
- **缺失项必须在结论中声明为"无法判断"，不得补 0、不得臆造**

【任务】按系统提示词的三段式推理给出成因假设排序、排除项、养护判断与验证建议，
严格按 §5.1 的 JSON 字段输出。**所有数值只能引用上文，不得新造。**
segment_id 必须原样回填为：{feat['segment_id']}"""


# ---------------------------------------------------------------- 校验与后处理

def validate_payload(obj: dict, feat: dict) -> tuple[bool, str]:
    """按提示词 §5.1 校验（返回 (是否通过, 错误说明)）"""
    if not isinstance(obj, dict):
        return False, "顶层不是 JSON 对象"
    missing = [k for k in REQUIRED_TOP if k not in obj]
    if missing:
        return False, f"缺少必需字段：{missing}"
    if not isinstance(obj.get("cause_hypotheses"), list) or not obj["cause_hypotheses"]:
        return False, "cause_hypotheses 必须是非空数组"
    for i, h in enumerate(obj["cause_hypotheses"]):
        if not isinstance(h, dict):
            return False, f"cause_hypotheses[{i}] 不是对象"
        for k in ("rank", "cause", "confidence", "evidence", "mechanism", "rule_hits"):
            if k not in h:
                return False, f"cause_hypotheses[{i}] 缺少 {k}"
        if h.get("confidence") not in ("高", "中", "低", "无法判断"):
            return False, f"cause_hypotheses[{i}].confidence 取值非法：{h.get('confidence')}"
        if not isinstance(h.get("evidence"), list) or not h["evidence"]:
            return False, f"cause_hypotheses[{i}].evidence 必须是非空数组"
    if not isinstance(obj.get("excluded_causes"), list):
        return False, "excluded_causes 必须是数组"
    ma = obj.get("maintenance_analysis")
    if not isinstance(ma, dict):
        return False, "maintenance_analysis 必须是对象"
    if ma.get("failure_type") not in ("新发", "短期失效", "中长期复发", "接缝问题", "漏治", "不适用"):
        return False, f"failure_type 取值非法：{ma.get('failure_type')}"
    if not isinstance(obj.get("verification_suggestions"), list):
        return False, "verification_suggestions 必须是数组"
    dan = obj.get("data_availability")
    if not isinstance(dan, dict):
        return False, "data_availability 必须是对象"
    if not isinstance(obj.get("disease_summary"), dict):
        return False, "disease_summary 必须是对象"
    return True, ""


def scan_forbidden(obj) -> list[str]:
    """扫描禁用确定性措辞（递归文本字段）"""
    hits = []

    def walk(x):
        if isinstance(x, str):
            for w in FORBIDDEN:
                if w in x:
                    hits.append(w)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(obj)
    return sorted(set(hits))


def soften(obj):
    """把禁用措辞软化为概率表述（返回 (对象, 替换次数)）"""
    n = 0

    def fix(s: str) -> str:
        nonlocal n
        for w in FORBIDDEN:
            if w in s:
                s = s.replace(w, "分析表明")
                n += 1
        return s

    def walk(x):
        if isinstance(x, str):
            return fix(x)
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        return x

    return walk(obj), n


def evidence_levels(feat: dict) -> dict:
    """按"证据类别是否显著"给出程序判定的证据强度（用于校正 LLM 置信度）"""
    d = feat["disease"]
    w = feat["weather_context"]
    tq = feat["time_quality"]
    real_vars = [k for k, v in feat["lag_scan"].items() if v["significant"] and not v["pseudo_corr"]]
    ea = feat["event_alignment"]
    rain7_21 = ea["rain"]["windows"]["7-21"]["ratio_vs_baseline"] or 0
    levels = {
        "morph": bool(d["by_morph"]),                                 # 病害形态
        "weather_stat": bool(real_vars),                              # 环境序列显著且非伪相关
        "event_response": bool(rain7_21 >= 1.5),                      # 事件后增量明显上升
        "freeze_thaw": (w["freeze_thaw_days"] > 0 and
                        ea["temperature"]["freeze_thaw"]["mean_daily_increment"] > d["daily_mean"]),
        "coupling": bool(feat["water_load_coupling"]["superadditive"]),
        "maintenance": bool(feat["maintenance"]["has_maintenance_history"]),
        "time_reliable": tq["verdict"] != "batch",
    }
    strong = sum(1 for k, v in levels.items() if v and k != "time_reliable")
    if not levels["time_reliable"]:
        # 时间不可信 → 环境/事件类证据降权
        strong = sum(1 for k in ("morph", "maintenance", "coupling") if levels[k])
    return {**levels, "strong_categories": strong,
            "program_confidence": "高" if strong >= 3 else ("中" if strong >= 2 else "低"),
            "significant_vars": real_vars}


def calibrate_confidence(payload: dict, levels: dict) -> tuple[dict, list[str]]:
    """置信度校正：LLM 不得给出高于程序证据的等级（提示词 §4 / 自检⑦）"""
    order = {"无法判断": 0, "低": 1, "中": 2, "高": 3}
    cap = levels["program_confidence"]
    notes = []
    for h in payload.get("cause_hypotheses") or []:
        got = h.get("confidence", "低")
        if order.get(got, 1) > order.get(cap, 1):
            notes.append(f"「{h.get('cause')}」置信度由 {got} 下调为 {cap}（程序证据仅支持 {cap}）")
            h["confidence"] = cap
    return payload, notes


def coupling_analysis(feat: dict, merged: dict) -> dict:
    """耦合破坏判定（v3 §3.9 六类，**按已有数据逐类判定**；缺数据的如实标注"数据不足"）

    数据来源：程序特征（超加性/滞后显著性/累积降雨蒸发）+ 地质属性 + 管网档案 + 分时段车流。
    """
    wl = feat.get("water_load_coupling") or {}
    da = feat.get("data_availability") or {}
    geo = feat.get("geology") or {}
    util = feat.get("utility") or []
    traffic = feat.get("traffic") or {}
    lag = feat.get("lag_scan") or {}
    w = feat.get("weather_context") or {}
    morphs = (feat.get("disease") or {}).get("by_morph") or {}
    soil = str(geo.get("soil_type") or "")
    utility_kinds = {str(u.get("kind")) for u in util}
    detected: list[dict] = []
    candidates: list[dict] = []

    def sig(var: str) -> bool:
        v = lag.get(var) or {}
        return bool(v.get("significant") and not v.get("pseudo_corr"))

    # ① 水荷耦合（超加性，v1 已有）
    if wl.get("superadditive"):
        detected.append({
            "type": "水荷耦合",
            "evidence": (f"降雨∩高车流假期日均增量 {wl.get('mean_daily_increment', {}).get('rain_holiday')}"
                         f" 超过『仅降雨 {wl.get('mean_daily_increment', {}).get('rain_only')}』与"
                         f"『仅假期 {wl.get('mean_daily_increment', {}).get('holiday_only')}』之和"
                         f"（耦合比值 {wl.get('coupling_ratio')}）"),
            "note": "水软化结构层后重载碾压导致急剧破坏，破坏速度非线性",
        })
    # ② 水—盐耦合（干旱盐渍区：持续流动淡水 → 盐分溶解淋滤 → 空洞塌陷）
    if soil in ("sabkha", "saline") and ({"渗漏", "管网改造"} & utility_kinds):
        detected.append({
            "type": "水盐耦合",
            "evidence": (f"区域为 {soil} 地层（易溶盐 {geo.get('soil_salt_pct')}%、"
                         f"SO₄²⁻ {geo.get('soil_sulfate_pct')}%、地下水位 {geo.get('groundwater_depth_m')} m），"
                         f"管网档案含 {'、'.join(sorted(utility_kinds))} → 存在持续流动淡水源"),
            "note": "静止水相对无害、流动水才致命；表面修补无效，必须切断水源并处理路基",
        })
    # ③ 水—岩耦合（岩溶地层 + 塌陷类形态 → 土洞潜蚀）
    collapse = [m for m in ("突发塌陷", "沉陷", "井周沉陷") if morphs.get(m)]
    if soil == "karst" and collapse:
        detected.append({
            "type": "水岩耦合",
            "evidence": (f"区域为岩溶地层（岩溶程度 {geo.get('karst_degree') or '未标注'}），"
                         f"存在 {'、'.join(collapse)} 类形态 → 土洞潜蚀致塌机制"),
            "note": "须同时核对岩溶发育资料与采矿档案；表面修补无效",
        })
    # ④ 温度—荷载—老化耦合
    if (sig("tmax") or sig("road_temp_max") or (w.get("road_temp_extreme_days") or 0) > 0) and \
            (sig("holiday_load") or (traffic.get("avg_heavy_share") or 0) >= 0.15):
        detected.append({
            "type": "温度荷载老化耦合",
            "evidence": (f"路表 >70℃ 高温日 {w.get('road_temp_extreme_days')} 天、"
                         f"平均重载占比 {traffic.get('avg_heavy_share')}；{traffic.get('overlap_note', '')}"),
            "note": "持续高温降低抗剪强度 + 重载渠化 → 车辙/剪切；高温与紫外线同时加速胶结料老化",
        })
    # ⑤ 干湿循环—胀缩耦合（膨胀土/红黏土）
    if soil in ("expansive", "red_clay"):
        if (w.get("max_cum_rain_30d") or 0) > 0 and (w.get("max_cum_evap_30d") or 0) > 0:
            detected.append({
                "type": "干湿循环胀缩耦合",
                "evidence": (f"区域为 {soil} 地层（自由膨胀率 {geo.get('free_swell_rate_pct')}%、"
                             f"液限 {geo.get('liquid_limit_pct')}%），窗口内累积降雨峰值 "
                             f"{w.get('max_cum_rain_30d')} mm、累积蒸发峰值 {w.get('max_cum_evap_30d')} mm"),
                "note": "驱动变量是累积降雨与累积蒸发的交替（非单次降雨），呈年度周期",
            })
        else:
            candidates.append({"type": "干湿循环胀缩耦合", "status": "数据不足，无法判定",
                               "reason": "缺累积降雨/累积蒸发列"})
    # ⑥ 水汽运移—冷凝耦合（全年型高湿 + 水损害形态 + 降雨不显著）
    water_dmg = [m for m in ("坑槽", "唧浆", "松散掉粒") if morphs.get(m)]
    if (w.get("humidity_avg") or 0) >= 75 and water_dmg and not sig("rainfall_mm"):
        detected.append({
            "type": "水汽运移冷凝耦合",
            "evidence": (f"窗口内平均相对湿度 {w.get('humidity_avg')}%（结露 {w.get('dew_days')} 天），"
                         f"存在 {'、'.join(water_dmg)} 类水损害形态，但降雨序列不显著"),
            "note": "『水损害特征 + 降雨无相关』不等于排除水损害；须安排路基内部含水率剖面监测",
        })
    # 未判定项如实列出（不得把缺数据当"未发生"）
    all_types = ("水荷耦合", "水盐耦合", "水岩耦合", "温度荷载老化耦合",
                 "干湿循环胀缩耦合", "水汽运移冷凝耦合")
    found = {d["type"] for d in detected}
    reasons = {
        "水荷耦合": "降雨/节假日数据不足" if not da.get("holiday")
                    else "未检出超加性（降雨与假期增量未超出各自独立效应之和）",
        "水盐耦合": "未检出（无盐渍地层或无持续淡水源证据）" if soil
                    else "缺地质盐分/管网档案",
        "水岩耦合": "未检出（非岩溶地层或无塌陷类形态）" if soil else "缺岩溶/特殊土资料",
        "温度荷载老化耦合": "未检出（高温或重载指标不显著）"
                            if (w.get("road_temp_extreme_days") is not None or traffic)
                            else "缺路表温度与分时段车流数据",
        "干湿循环胀缩耦合": "未检出（非膨胀土/红黏土或无累积降雨蒸发）"
                            if soil else "缺特殊土资料",
        "水汽运移冷凝耦合": "未检出（湿度不足 75% 或降雨序列已显著相关）"
                            if w.get("humidity_avg") is not None else "缺湿度/露点数据",
    }
    for t in all_types:
        if t in found:
            continue
        r = reasons[t]
        candidates.append({"type": t,
                           "status": "数据不足，无法判定" if r.startswith("缺") else "数据具备但本次未检出",
                           "reason": r})
    return {
        "coupling_type": detected[0]["type"] if detected else "无",
        "evidence": detected[0]["evidence"] if detected else "未检出耦合证据",
        "note": detected[0]["note"] if detected else "不适用（或数据不足，见 candidates）",
        "detected": detected,
        "candidates": candidates,
        "detected_count": len(detected),
    }


def _finalize(payload: dict, feat: dict, region: dict, merged: dict,
              packs: list[cause_pack.Pack], levels: dict) -> tuple[dict, dict]:
    """把**程序算出来的**字段注入模型输出（v3 §5.1 契约：能算的都程序算）。

    注入：region_profile / holiday_analysis / coupling_analysis / data_availability /
          visualization，并补齐 hypotheses 的 category 与 evidence_tags。
    """
    tag_defs = {}
    try:
        conf_doc = registry().kernel.doc("confidence") or {}
        tag_defs = {t["id"]: t["name"] for t in (conf_doc.get("evidence_tags") or [])}
    except Exception:  # noqa: BLE001
        pass
    prog_tags = cause_visual._program_tags(feat, region, tag_defs)

    for h in payload.get("cause_hypotheses") or []:
        h.setdefault("category", "气候")
        if not h.get("evidence_tags"):
            h["evidence_tags"] = prog_tags[:2] if prog_tags else ["病害形态"]

    payload["region_profile"] = region
    payload["holiday_analysis"] = feat.get("holiday_analysis") or {}
    payload["coupling_analysis"] = coupling_analysis(feat, merged)
    payload["data_availability"] = dict(feat.get("data_availability") or {})
    # 分析单元口径（第 2 条）：单点模式与区段模式都把口径写进结果，便于前端与留痕核对
    payload["analysis_unit"] = dict(feat.get("analysis_unit") or {})
    if feat.get("risk_context"):
        payload["risk_context"] = dict(feat["risk_context"])
    payload["schema_version"] = SCHEMA_VERSION
    payload["visualization"] = cause_visual.build_visualization(payload, feat, region, merged, levels, packs)
    red = cause_validate.check(payload)
    payload["_redlines"] = cause_validate.summary(red)
    meta = payload.setdefault("_meta", {})
    meta["region"] = {
        "climate_type": region.get("climate_type"),
        "overlays": region.get("overlay_features"),
        "main_controls": region.get("main_controls"),
        "paradigm": region.get("analysis_paradigm"),
        "confidence": region.get("determination_confidence"),
    }
    meta["packs"] = [p.label() for p in packs]
    meta["schema_version"] = SCHEMA_VERSION
    return payload, meta


def _fallback_payload(feat: dict, reason: str) -> dict:
    """程序化兜底：无法判断（不依赖 LLM，保证接口永不失败）"""
    tq = feat["time_quality"]
    return {
        "segment_id": feat["segment_id"],
        "disease_summary": {
            "main_types": list(feat["disease"]["by_morph"].keys())[:3],
            "total_count": feat["disease"]["total"],
            "spatial_pattern": f"{feat['road_name']} {feat['stake']} 段内分布（共 {feat['disease']['total']} 点）",
            "temporal_pattern": (f"{feat['window']['start']} ~ {feat['window']['end']}，"
                                 f"{feat['window']['active_days']} 天有记录，时间可信度={tq['verdict']}"),
        },
        "data_availability": dict(feat["data_availability"]),
        "cause_hypotheses": [{
            "rank": 1, "cause": "无法判断（模型输出不可用）", "confidence": "无法判断",
            "evidence": [f"自动归因未通过校验：{reason}"],
            "mechanism": "需人工复核或补充数据后重新分析",
            "rule_hits": [],
        }],
        "excluded_causes": [],
        "maintenance_analysis": {
            "has_maintenance_history": feat["maintenance"]["has_maintenance_history"],
            "failure_type": "不适用", "recurrence_cycle": "不适用",
            "repeated_maintenance_alert": feat["maintenance"]["repeated_maintenance_alert"],
        },
        "verification_suggestions": [{
            "priority": "高", "method": "人工复核成因分析输入数据",
            "target": "确认数据完整性与时间口径（risk_time 为发现时间还是录入时间）",
        }],
        "risk_note": f"自动归因失败（{reason}）；{feat['data_availability']['missing_note']}",
    }


# ---------------------------------------------------------------- 主流程

def analyze(feat: dict, provider: str = "deepseek", max_retry: int = 2,
            save: bool = True, tenant_packs: list[str] | None = None,
            manual_region: dict | None = None) -> dict:
    """单路段成因分析：区域判定 → 组 prompt（内核 + 生效包）→ LLM JSON → 校验/重试 →
    程序注入（区域画像/可视化/节假日/耦合）→ 红线自检 → 落库（按引擎版本留痕）"""
    reg = cause_pack.default_registry() if not os.environ.get("CAUSE_PACK_DIRS") else registry(True)
    bound = tenant_packs if tenant_packs is not None else cause_store.tenant_packs(feat["tenant_code"])
    packs, rejected = cause_pack.select(reg, {"climate_type": []}, bound)
    merged = cause_pack.merge(packs)
    region = cause_region.detect(feat.get("region_metrics") or {}, packs, merged,
                                 data_availability=feat.get("data_availability"),
                                 manual=manual_region,
                                 data_source=(feat.get("weather_context") or {}).get("data_source", "real"))
    region["packs_rejected"] = rejected

    matrix = {"cells": dict(((reg.kernel.doc("variable_rules") or {}).get("matrix") or {}).get("cells") or {})}
    for morph, cells in (merged.get("matrix_patch") or {}).items():
        matrix["cells"].setdefault(morph, {}).update(cells)

    prompt = "\n\n".join([
        system_prompt(), SCHEMA_SPEC,
        cause_pack.pack_block(packs, merged, region, matrix),
        build_user_prompt(feat),
    ])
    levels = evidence_levels(feat)
    payload, err, used = None, "", []
    for attempt in range(max_retry + 1):
        res = ask_pipeline.call_llm(prompt if not err else
                                    prompt + f"\n\n【上次输出不合规，请修正】{err}\n只输出 JSON。",
                                    max_tokens=CAUSE_MAX_TOKENS, provider=provider, json_mode=True)
        used.append(res.get("provider"))
        txt = (res.get("content") or "").strip()
        m = re.search(r"\{.*\}", txt, re.S)
        obj = None
        if m:
            try:
                obj = json.loads(m.group(0))
            except Exception as e:  # noqa: BLE001
                err = f"JSON 解析失败：{e}"
        elif not txt:
            # 关键可诊断信息：推理模型可能把输出预算全用在"思考"上 → 正文为空
            rt = res.get("reasoning_tokens")
            err = ("模型未产出正文（finish_reason="
                   f"{res.get('finish_reason')}，reasoning_tokens={rt}）；"
                   f"若 reasoning 吃掉全部预算请调大 CAUSE_MAX_TOKENS 或关闭思考")
        else:
            err = "未找到 JSON 对象"
        if obj is not None:
            ok, err = validate_payload(obj, feat)
            if ok:
                payload = obj
                break
    if payload is None:
        payload = _fallback_payload(feat, err or "未知原因")
        payload["_meta"] = {"provider": used[-1] if used else provider, "fallback": True,
                            "degraded": True, "reason": err, "attempts": len(used)}
    else:
        payload["segment_id"] = feat["segment_id"]
        payload, fixes = calibrate_confidence(payload, levels)
        payload, softened = soften(payload)
        payload["_meta"] = {
            "provider": used[-1] if used else provider,
            "degraded": used[-1] != "deepseek" if used else True,
            "attempts": len(used),
            "confidence_calibrated": fixes,
            "forbidden_softened": softened,
            "engine_version": ENGINE_VERSION,
            "data_source": feat["weather_context"]["data_source"],
            "evidence_levels": levels,
        }
    payload, meta = _finalize(payload, feat, region, merged, packs, levels)
    engine_version = (f"cause-{SCHEMA_VERSION}+kernel{cause_pack.CORE_VERSION}"
                      + "".join(f"+{p.id}@{p.version}" for p in packs if p.kind != "kernel"))
    meta["engine_version"] = engine_version
    payload["_natural_language"] = render_nl(payload, feat)
    if save:
        cause_store.save_result(
            feat["tenant_code"], feat["segment_id"], payload,
            road_name=feat["road_name"], stake_start=feat["stake"], stake_end=feat["stake"],
            disease_total=feat["disease"]["total"],
            provider=payload["_meta"].get("provider", ""),
            data_source=feat["weather_context"]["data_source"],
            engine_version=engine_version,
            schema_version=SCHEMA_VERSION,
            pack_ids=[p.id for p in packs])
    return payload


def render_nl(payload: dict, feat: dict) -> str:
    """十段自然语言渲染（v3 §5.2）——确定性渲染，不额外调模型。
    顺序：①区域判定 ②现象概述 ③成因假设排序 ④节假日与荷载 ⑤耦合破坏 ⑥已排除方向
          ⑦养护情况 ⑧验证建议 ⑨风险提示 ⑩可视化数据"""
    d, w = feat["disease"], feat["weather_context"]
    ds = payload.get("disease_summary") or {}
    rp = payload.get("region_profile") or {}
    ha = payload.get("holiday_analysis") or {}
    ca = payload.get("coupling_analysis") or {}
    vis = payload.get("visualization") or {}
    out = []

    # 一、区域判定（第零步，v3 要求排在最前）
    out.append("**一、区域判定**")
    multi = rp.get("climate_type_multi") or []
    out.append(f"气候类型：**{rp.get('climate_type', '未判定')}**"
               + (f"（多重命中：{'、'.join(multi)}）" if len(multi) > 1 else "")
               + f"；叠加特征：{'、'.join(rp.get('overlay_features') or []) or '无'}；"
                 f"主控变量：{'、'.join(rp.get('main_controls') or []) or '未定'}；"
                 f"判定置信度：**{rp.get('determination_confidence', '')}**。")
    out.append(f"分析范式：{rp.get('analysis_paradigm', '')}；{rp.get('threshold_system', '')}")
    out.append(f"生效知识包：{rp.get('region_package', '')}；校准说明：{rp.get('calibration_note', '')}")
    di = rp.get("determination_inputs") or {}
    if di:
        out.append("判定依据（程序从数据算出）：")
        out.append("| 指标 | 取值 |")
        out.append("|---|---|")
        for k, v in di.items():
            out.append(f"| {k} | {v} |")
    if rp.get("data_missing"):
        out.append(f"**数据缺口**：{'、'.join(rp['data_missing'])}（相关判据未加载，不得据此下结论）")
    if rp.get("note"):
        out.append(f"判定提示：{rp['note']}")
    out.append("")

    out.append("**二、现象概述**")
    au = feat.get("analysis_unit") or {}
    if au.get("mode") == "risk":
        rc = feat.get("risk_context") or {}
        out.append(f"分析单元：**{au.get('label')}**（目标病害 risk_id={au.get('risk_id')}，"
                   f"{rc.get('disease_name') or '未标注'}·形态 {rc.get('morph') or '未识别'}·"
                   f"等级 {rc.get('risk_level')}·{rc.get('day')}）；"
                   f"上下文区段单元 {au.get('context_segment_id')}（共 {d['total']} 个路面病害点）。")
    types = "、".join(ds.get("main_types") or list(d["by_morph"].keys())[:3]) or "未识别主要类型"
    out.append(f"{feat['segment_id']} 段（{feat['road_name']}）共 {d['total']} 个病害点，"
               f"以 {types} 为主；{ds.get('spatial_pattern', '')}；{ds.get('temporal_pattern', '')}。")
    out.append("")

    out.append("**三、成因假设排序**")
    for h in payload.get("cause_hypotheses") or []:
        cat = f"（{h.get('category')}）" if h.get("category") else ""
        out.append(f"{h.get('rank')}. **{h.get('cause')}{cat}（置信度：{h.get('confidence')}）**")
        for e in h.get("evidence") or []:
            out.append(f"   - 支撑证据：{e}")
        if h.get("mechanism"):
            out.append(f"   - 破坏机理：{h['mechanism']}")
        if h.get("rule_hits"):
            out.append(f"   - 命中判据：{'；'.join(h['rule_hits'])}")
        if h.get("evidence_tags"):
            out.append(f"   - 证据类型：{'／'.join(h['evidence_tags'])}")
    out.append("")

    out.append("**四、节假日与荷载节律判断**")
    if ha.get("holidays_in_window"):
        out.append(f"命中假期：{'、'.join(ha.get('holidays_in_window') or [])}；峰值窗口：{ha.get('window')}；"
                   f"车型构成：{ha.get('traffic_composition')}；免费通行：{'是' if ha.get('toll_free') else '否'}；"
                   f"**效应方向（程序判定）：{ha.get('effect_direction')}**。")
        out.append(f"依据：{ha.get('evidence', '')}")
        out.append(f"共线性控制：{ha.get('collinearity_control', '')}")
        if ha.get("note"):
            out.append(f"精度限制：{ha['note']}")
    else:
        out.append("分析窗口内无节假日记录，节假日荷载方向不参与判断。")
    out.append("")

    out.append("**五、耦合破坏判断**")
    out.append(f"耦合类型：**{ca.get('coupling_type', '无')}**；依据：{ca.get('evidence', '')}")
    if ca.get("note") and ca.get("note") != "不适用":
        out.append(f"说明：{ca['note']}")
    cands = [c for c in (ca.get("candidates") or []) if c.get("status") == "数据不足，无法判定"]
    if cands:
        out.append("以下耦合机制因数据未接入而无法判定（不得视为『未发生』）："
                   + "、".join(f"{c['type']}（{c['reason']}）" for c in cands))
    out.append("")

    out.append("**六、已排除方向**")
    exc = payload.get("excluded_causes") or []
    out.append("；".join(f"{x.get('cause')}（{x.get('reason')}）" for x in exc) if exc else "无明确可排除项。")
    out.append("")

    out.append("**七、养护情况判断**")
    ma = payload.get("maintenance_analysis") or {}
    out.append(f"是否有养护痕迹：{'有' if ma.get('has_maintenance_history') else '未见'}；"
               f"病害性质：{ma.get('failure_type', '不适用')}；复发周期：{ma.get('recurrence_cycle', '不适用')}；"
               f"重复维修告警：{'是' if ma.get('repeated_maintenance_alert') else '否'}；"
               f"是否与管网相关：{'是' if ma.get('utility_related') else '未发现证据'}。")
    out.append("")

    out.append("**八、验证建议**")
    vs = payload.get("verification_suggestions") or []
    if vs:
        out.append("| 优先级 | 验证手段 | 验证目标 |")
        out.append("|---|---|---|")
        for v in vs:
            out.append(f"| {v.get('priority')} | {v.get('method')} | {v.get('target')} |")
    else:
        out.append("暂无需补充检测（不适用）。")
    out.append("")

    out.append("**九、风险提示**")
    out.append(payload.get("risk_note") or "无。")
    if ca.get("candidates"):
        out.append("**数据缺口导致的不可判断项**：" + "；".join(
            f"{c['type']}——{c['reason']}" for c in ca["candidates"]))
    red = (payload.get("_redlines") or {})
    if red.get("errors"):
        out.append(f"（自检提示：红线校验有 {red['errors']} 项错误，见 payload._redlines）")
    out.append("")

    out.append("**十、可视化数据（雷达图 + 置信度条形图）**")
    radar = vis.get("radar") or {}
    if radar.get("indicator"):
        out.append(f"取值口径：{radar.get('value_basis')}（{radar.get('formula', '')}）")
        out.append("雷达图分值表（变量显著度 0~1）：")
        out.append("| 维度 | 显著度 |")
        out.append("|---|---|")
        vals = ((radar.get("series") or [{}])[0] or {}).get("value") or []
        for i, ind in enumerate(radar.get("indicator") or []):
            v = vals[i] if i < len(vals) else None
            out.append(f"| {ind.get('name')} | {'—（缺数据，留缺口）' if v is None else v} |")
        if radar.get("null_dims"):
            out.append(f"未参与维度（缺数据，按 null 处理而非 0）：{'、'.join(radar['null_dims'])}")
    bars = vis.get("confidence_bars") or {}
    if bars.get("series"):
        out.append("置信度条形图数据表：")
        out.append("| 成因假设 | 分值 | 等级 | 证据标签 |")
        out.append("|---|---|---|---|")
        for s in bars["series"]:
            score = "—（无法判断）" if s.get("confidence") is None and not s.get("excluded") else (
                "—（已排除）" if s.get("excluded") else s.get("confidence"))
            level = "已排除" if s.get("excluded") else s.get("level")
            out.append(f"| {s.get('cause')} | {score} | {level} | {'／'.join(s.get('evidence_tags') or [])} |")
    cap = vis.get("caption") or {}
    if cap:
        out.append("图注：" + "；".join(f"{k}={cap.get(k)}" for k in
                                      ("value_basis", "region", "sample_size", "analysis_unit", "missing_note")))

    meta = payload.get("_meta") or {}
    if meta.get("data_source") == "mock":
        out.append("")
        out.append("> ⚠️ 本结论基于 **MOCK 气象与节假日数据**（data_source=mock），仅用于流程演示，"
                   "不得作为技术依据；接入真实数据后需重跑。")
    return "\n".join(out)
