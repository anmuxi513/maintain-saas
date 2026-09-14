# -*- coding: utf-8 -*-
"""病种受控词表与别名归一（录入端 + 提问端双端使用）。

- 录入端：导入台账时把"病害类型"原文归一为标准码（泥浆翻冒→唧泥），消除同义。
- 提问端：解析 query 命中的病种（别名全表扫描，最长优先），供结构化过滤与证据评分。
- 处置术语归一：回答输出统一工艺名（换板/凿除重筑→局部换板）。
"""
import re
# 别名 → (code, 标准名)。录入端与提问端共用同一张表，保证两端语义一致。
DISEASE_ALIASES = {
    "坑槽": ("pothole", "坑槽"),
    "坑洞": ("pothole", "坑槽"),
    "唧泥": ("pumping", "唧泥"),
    "泥浆翻冒": ("pumping", "唧泥"),
    "翻浆冒泥": ("pumping", "唧泥"),
    "冒泥": ("pumping", "唧泥"),
    "板底脱空": ("void", "板底脱空"),
    "脱空": ("void", "板底脱空"),
    "沉陷": ("settlement", "沉陷"),
    "下陷": ("settlement", "沉陷"),
    "塌陷": ("settlement", "沉陷"),
    "车辙": ("rut", "车辙"),
    "龟裂": ("crack_alligator", "龟裂"),
    "网裂": ("crack_alligator", "龟裂"),
    "裂缝": ("crack", "裂缝"),
    "裂纹": ("crack", "裂缝"),
    "松散": ("raveling", "松散"),
    "麻面": ("raveling", "松散"),
    "剥落": ("raveling", "松散"),
    "错台": ("faulting", "错台"),
    "拱起": ("blowup", "拱起"),
    "鼓包": ("blowup", "拱起"),
    "拥包": ("blowup", "拱起"),
    "啃边": ("edge_break", "啃边"),
    "边角破碎": ("edge_break", "啃边"),
    # BVR 巡查类型新增（2026-09 业务确认：单列病种，暂不挂细目单价 → 只出方案不出金额）
    "补丁": ("patch", "补丁"),
    "块状裂缝": ("block_crack", "块状裂缝"),
}

# 标准码 → 标准名
CODE_NAMES = {code: name for code, name in DISEASE_ALIASES.values()}

# 处置方式术语归一：别名 → 标准输出名
TREATMENT_TERMS = {
    "换板": "局部换板",
    "凿除重筑": "局部换板",
    "局部挖补": "局部挖补",
    "挖补": "局部挖补",
    "灌缝": "开槽灌缝",
    "贴缝": "贴缝",
    "铣刨重铺": "铣刨重铺",
    "压浆": "板底压浆",
    "灌浆": "板底压浆",
}


def normalize_disease(raw: str) -> tuple:
    """录入端归一：原文病害 → (code, 标准名)。未知原文 → (None, 原文去空白)。
    匹配规则：原文包含任一别名（最长优先），解决"泥浆翻冒""翻浆冒泥"等口语写法。
    """
    text = (raw or "").strip()
    if not text:
        return None, ""
    for alias in sorted(DISEASE_ALIASES, key=len, reverse=True):
        if alias in text:
            code, name = DISEASE_ALIASES[alias]
            return code, name
    return None, text


def resolve_query(query: str) -> list:
    """提问端解析：扫描 query 命中哪些病种别名。
    返回 [{code, name, word}]，多个并存（多病害场景）；按别名长度降序去重。
    """
    out = []
    seen = set()
    for alias in sorted(DISEASE_ALIASES, key=len, reverse=True):
        if alias in (query or ""):
            code, name = DISEASE_ALIASES[alias]
            if code not in seen:
                seen.add(code)
                out.append({"code": code, "name": name, "word": alias})
    return out


def norm_treatment(text: str) -> str:
    """处置术语归一：输出统一标准工艺名（占位法防叠加，如 灌缝→开槽灌缝 不再二次替换）。
    仅替换"整体独立工艺词"：词边界为 开始/结束/+/、 等分隔符。
    """
    t = (text or "").strip()
    if not t:
        return t
    parts = []
    for seg in re.split(r"[+＋、/·,，\s]+", t):
        parts.append(TREATMENT_TERMS.get(seg, seg))
    return "+".join(p for p in parts if p)
