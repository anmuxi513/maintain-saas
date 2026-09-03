# -*- coding: utf-8 -*-
"""速答质量门槛：确定性校验规则（纯函数，可单测）。

职责：决定"程序化提取的处置方式是否可信 / 问题复杂程度 / LLM 短答是否合格"，
杜绝"建议方案：水泥"这类残词孤词，把不可信结果交给管道升级（L0→L3）。
"""
import re

# 病害关键词（用于同病校验与复杂度判断）
DISEASE_WORDS = (
    "龟裂", "坑槽", "坑洞", "沉陷", "车辙", "松散", "麻面", "裂缝",
    "断板", "错台", "唧浆", "脱空", "拱起", "坑洼", "网裂", "唧泥", "啃边",
)

# 深度疑问/规范依据类信号（出现即视为需要详细回答）
DEEP_SIGNALS = (
    "流程", "步骤", "程序", "依据", "规范", "标准", "为什么", "要求",
    "等级划分", "阈值", "工艺要点", "验收", "材料要求",
)

# 非路面养护对象（明显不属于路面病害问答主场景 → 起步高档）
NON_PAVEMENT_OBJECTS = (
    "边坡", "桥梁", "隧道", "护栏", "路灯", "标志", "标线", "绿化",
    "边沟", "涵洞", "路肩", "挡墙", "挡土墙", "排水设施", "井盖",
)

# 残词/孤词黑名单：知识句被截出的碎片，命中即不合格
RESIDUAL_WORDS = {
    "水泥", "浆", "灌浆", "压浆", "封层", "罩面", "材料", "工艺",
    "采用", "宜", "应", "需", "处理", "修复", "处治", "养护",
    "填充", "施工", "加铺", "铺筑", "洒布", "铣刨",
}

# 短但语义完整的处置方式白名单（≤3 字也放行）
SHORT_ALLOW = {
    "开槽灌缝", "灌缝", "换板", "挖补", "贴缝", "灌浆稳板", "板底压浆",
    "错台磨平", "表面刻槽", "更换填缝料", "稀浆封层", "微表处", "薄层罩面",
    "铣刨重铺", "局部换板", "压浆稳板", "就地热再生", "冷再生", "雾封层",
    "碎石封层", "超薄磨耗层", "含砂雾封层", "复合封层",
}

# 短答退避语（LLM 含糊其辞 → 升级全量）
EVASIVE_PHRASES = (
    "无法确定", "无法判断", "没有找到", "未检索到", "不清楚",
    "建议咨询", "无法给出", "不确定", "需要现场查看后才能确定",
)


def clean_text(text: str) -> str:
    """清洗候选处置方式：去前缀/金额/免责/空格，只留短句本体"""
    t = (text or "").strip()
    t = re.sub(r"^建议方案[:：]\s*", "", t)
    t = re.sub(r"^处置方式[:：]\s*", "", t)
    t = re.sub(r"^.*预估维修金额[:：][^\n]*$", "", t, flags=re.MULTILINE)
    t = re.sub(r"^>?\s*造价来自[^\n]*$", "", t, flags=re.MULTILINE)
    t = re.sub(r"[，,。;；\s]*[\d.]+\s*元[^，,。;；\n]*", "", t)
    t = t.replace(">", "").strip()
    t = re.sub(r"\s+", "", t)
    t = re.sub(r"\n+", "", t)
    t = t.strip("，,。;；:：-—")
    return t


def disease_of(text: str) -> str:
    """提取文本中首个病害关键词（无则空串）"""
    for d in DISEASE_WORDS:
        if d in (text or ""):
            return d
    return ""


def validate_disposal(disposal: str, query: str = "", source: str = "", case_text: str = "") -> tuple:
    """校验程序化提取的处置方式是否可信。
    返回 (ok: bool, reason: str)。不合格 → 管道升级。
    """
    t = clean_text(disposal)
    if not t:
        return False, "empty"
    if t in SHORT_ALLOW:
        pass  # 白名单短词直接放行
    elif len(t) <= 3:
        return False, f"孤词/残词: {t}"
    if len(t) > 40:
        return False, "过长"
    if t in RESIDUAL_WORDS:
        return False, f"残词: {t}"
    if re.search(r"[等或及、，。;；:：]$", t):
        return False, "未结束句式"
    if "、" in t:
        return False, "含顿号枚举(截断风险)"
    if re.search(r"^(宜|应|需|采用|建议)", t):
        return False, "以引导词开头(不完整)"
    # 租户案例来源：案例病害与问题病害不一致 → 不信任（防拿水泥坑槽单价答沥青坑槽）
    if source == "tenant" and case_text and query:
        qd = disease_of(query)
        cd = disease_of(case_text)
        if qd and cd and qd != cd:
            return False, f"病种不一致(q={qd},c={cd})"
    return True, "ok"


def complexity(query: str) -> str:
    """问题复杂程度 → low|mid|high，决定梯级起步档。
    low: 病害+面积明确（程序化最擅长）；high: 多病害/需详细依据/非路面对象；其余 mid。
    """
    q = query or ""
    for w in NON_PAVEMENT_OBJECTS:
        if w in q:
            return "high"
    # 多病害同时出现 → 情况复杂，跳程序化
    hit_diseases = [d for d in DISEASE_WORDS if d in q]
    if len(hit_diseases) >= 2:
        return "high"
    has_area = bool(re.search(r"\d+(\.\d+)?\s*(平方米|平米|㎡|m²|m2|平方|平|立方)", q))
    if hit_diseases and has_area:
        return "low"
    for w in DEEP_SIGNALS:
        if w in q:
            return "high"
    return "mid"


def validate_llm_short(text: str) -> tuple:
    """校验 LLM 限幅短答输出是否合格。
    返回 (ok, cleaned)。不合格（空/过长/含糊）→ 升级全量。
    """
    t = clean_text(text)
    if not t:
        return False, ""
    if len(t) > 45:
        return False, ""
    for w in EVASIVE_PHRASES:
        if w in t:
            return False, ""
    return True, t
