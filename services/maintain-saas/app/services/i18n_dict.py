# -*- coding: utf-8 -*-
"""卡塔尔养护决策大屏 · 数据字段多语言词典（**后端唯一一份**，零新依赖）。

定位
----
大屏要出中文 / 英文 / 阿拉伯语三套界面，但**病害名来自数据库**：
- 病害码（`pothole` / `crack` / …）→ 标准中文名：唯一权威在 `disease_map.CODE_NAMES`；
- 实际显示的病害名：`cockpit_store._norm_point()` 先在 `children_risk_type` 与
  `bvr_risk_type_map.disease_name` 之间取显示字面，再跑 `pavement_quality.resolve_disease_code()`
  得到病害码。**显示字面可能是别名或变体**（如 `拥包`=blowup、`松散掉粒`=raveling、
  `横向裂缝补丁`=crack），所以本模块同时提供两张表：
    · `CODE_I18N` 病害码 → 三语名（口径稳、可审计）
    · `NAME_I18N` 中文字面 → 三语名（覆盖字典表里真正会显示的字面）
  两者都查不到时**原样返回**，绝不返回空串、绝不臆造。

为什么不落库、不引第三方库
--------------------------
1. 词条数量是"受控词表"级别（十几个码 + 几十个字面），放代码里可 diff、可评审、可单测；
2. 零新依赖（不引 `babel` / `gettext` 的构建链），部署面不变；
3. `dump()` 可随时导出全量词典供前端/审计核对，将来替换成权威 BWD/BVR 词典时，
   只需换掉本模块的两张表，调用方（`cockpit_store` / `main.py`）不改。

语言集合：`zh` / `en` / `ar`（与前端大屏 i18n 一致）。阿语按现代标准阿拉伯语、界面化短词。

红线
----
本模块是**纯函数 + 常量**：不 import `app.db`，不读环境变量，不发网络请求。
"""
from __future__ import annotations

# ============================== 语言集合 ==============================

#: 词典版本（`dump()` / `/cockpit/i18n` 的 meta 里回显，便于前端缓存与审计）
DICT_VERSION = "i18n-v1.0"

LANGS = ("zh", "en", "ar")
DEFAULT_LANG = "zh"

#: 语言 → 展示名（接口 meta 用，便于前端做语言切换器兜底）
LANG_LABELS = {"zh": "中文", "en": "English", "ar": "العربية"}


def normalize_lang(lang) -> str:
    """语言归一：支持 `zh` / `en` / `ar`（大小写、`en-US` 这类地区后缀都能吃）。

    非法或空 → 返回 `""`（**调用方据此走"不本地化"的原行为**，绝不猜一种语言）。
    """
    s = str(lang or "").strip().lower()
    if not s:
        return ""
    if s in LANGS:
        return s
    head = s.replace("_", "-").split("-")[0]
    return head if head in LANGS else ""


# ============================== ① 病害码 → 三语名 ==============================
# 覆盖 `disease_map.CODE_NAMES` 的**全部** 13 个路面病种码（单测守卫），外加未分类码。
# 中文列与 disease_map 逐字一致；若哪天 disease_map 改了中文名，单测会立刻失败（防口径漂移）。

CODE_I18N = {
    "pothole":         {"zh": "坑槽",       "en": "Pothole",            "ar": "حفرة"},
    "pumping":         {"zh": "唧泥",       "en": "Mud pumping",        "ar": "ضخ الطين"},
    "void":            {"zh": "板底脱空",   "en": "Slab void",          "ar": "فراغ تحت البلاطة"},
    "settlement":      {"zh": "沉陷",       "en": "Settlement",         "ar": "هبوط"},
    "rut":             {"zh": "车辙",       "en": "Rutting",            "ar": "أخاديد العجلات"},
    "crack_alligator": {"zh": "龟裂",       "en": "Alligator cracking", "ar": "تشققات شبكية"},
    "crack":           {"zh": "裂缝",       "en": "Crack",              "ar": "شق"},
    "raveling":        {"zh": "松散",       "en": "Raveling",           "ar": "تفكك سطحي"},
    "faulting":        {"zh": "错台",       "en": "Faulting",           "ar": "اختلاف مستوى"},
    "blowup":          {"zh": "拱起",       "en": "Blow-up",            "ar": "انتفاخ"},
    "edge_break":      {"zh": "啃边",       "en": "Edge break",         "ar": "تفتت الحافة"},
    "patch":           {"zh": "补丁",       "en": "Patch",              "ar": "ترقيع"},
    "block_crack":     {"zh": "块状裂缝",   "en": "Block cracking",     "ar": "تشققات كتلية"},
    # ---- 卡塔尔（Ashghal）病种标准码 ----
    # 由 `disease_map.DISEASE_ALIASES` 的英文别名推导；中文名必须与 CODE_NAMES 逐字一致
    # （tests/test_cockpit_i18n.py::test_codes_cover_disease_map_all_langs 会校验）
    "crack_longitudinal": {"zh": "纵向裂缝",   "en": "Longitudinal cracking", "ar": "تشقق طولي"},
    "crack_transverse":   {"zh": "横向裂缝",   "en": "Transverse cracking",   "ar": "تشقق عرضي"},
    "crack_mesh":         {"zh": "网状裂缝",   "en": "Mesh cracking",         "ar": "تشققات شبكية"},
    "spalling":           {"zh": "表面剥落",   "en": "Surface spalling",      "ar": "تقشر سطحي"},
    "kerb_damage":        {"zh": "路缘石损坏", "en": "Damaged flush kerb",    "ar": "تلف الرصيف"},
    "edge_dropoff":       {"zh": "边缘塌陷",   "en": "Edge drop-off",         "ar": "هبوط الحافة"},
    "lane_dropoff":       {"zh": "车道凹陷",   "en": "Lane drop-off",         "ar": "هبوط المسار"},
    "bleeding":           {"zh": "泛油",       "en": "Bleeding",              "ar": "نزف الأسفلت"},
    "depression":         {"zh": "凹陷",       "en": "Depression",            "ar": "انخفاض"},
    "shoving":            {"zh": "拥包",       "en": "Shoving",               "ar": "انتفاخ موضعي"},
    # 兜底码（`pavement_quality.UNCLASSIFIED_CODE` 同值）；本模块不 import 它，避免拖进 DB 依赖
    "unclassified":    {"zh": "未分类病害", "en": "Unclassified distress", "ar": "ضرر غير مصنف"},
}


# ============================== ② 中文字面 → 三语名 ==============================
# 只收"字典表里会显示"的字面。分组便于将来对照 BVR 词典逐条核对。
# 注：同一病害码可以有多个字面（别名/变体），因此这里比 CODE_I18N 长很多。
NAME_I18N = {
    # ---- A. `disease_map.DISEASE_ALIASES` 的全部别名（录入端口径，含口语写法）----
    "坑槽":       {"zh": "坑槽",     "en": "Pothole",            "ar": "حفرة"},
    "坑洞":       {"zh": "坑洞",     "en": "Pothole",            "ar": "حفرة"},
    "唧泥":       {"zh": "唧泥",     "en": "Mud pumping",        "ar": "ضخ الطين"},
    "泥浆翻冒":   {"zh": "泥浆翻冒", "en": "Mud pumping",        "ar": "ضخ الطين"},
    "翻浆冒泥":   {"zh": "翻浆冒泥", "en": "Mud pumping",        "ar": "ضخ الطين"},
    "冒泥":       {"zh": "冒泥",     "en": "Mud pumping",        "ar": "ضخ الطين"},
    "板底脱空":   {"zh": "板底脱空", "en": "Slab void",          "ar": "فراغ تحت البلاطة"},
    "脱空":       {"zh": "脱空",     "en": "Slab void",          "ar": "فراغ تحت البلاطة"},
    "沉陷":       {"zh": "沉陷",     "en": "Settlement",         "ar": "هبوط"},
    "下陷":       {"zh": "下陷",     "en": "Settlement",         "ar": "هبوط"},
    "塌陷":       {"zh": "塌陷",     "en": "Settlement",         "ar": "هبوط"},
    "车辙":       {"zh": "车辙",     "en": "Rutting",            "ar": "أخاديد العجلات"},
    "龟裂":       {"zh": "龟裂",     "en": "Alligator cracking", "ar": "تشققات شبكية"},
    "网裂":       {"zh": "网裂",     "en": "Alligator cracking", "ar": "تشققات شبكية"},
    "裂缝":       {"zh": "裂缝",     "en": "Crack",              "ar": "شق"},
    "裂纹":       {"zh": "裂纹",     "en": "Crack",              "ar": "شق"},
    "松散":       {"zh": "松散",     "en": "Raveling",           "ar": "تفكك سطحي"},
    "麻面":       {"zh": "麻面",     "en": "Raveling",           "ar": "تفكك سطحي"},
    "剥落":       {"zh": "剥落",     "en": "Raveling",           "ar": "تفكك سطحي"},
    "错台":       {"zh": "错台",     "en": "Faulting",           "ar": "اختلاف مستوى"},
    "拱起":       {"zh": "拱起",     "en": "Blow-up",            "ar": "انتفاخ"},
    "鼓包":       {"zh": "鼓包",     "en": "Blow-up",            "ar": "انتفاخ"},
    "拥包":       {"zh": "拥包",     "en": "Blow-up",            "ar": "انتفاخ"},
    "啃边":       {"zh": "啃边",     "en": "Edge break",         "ar": "تفتت الحافة"},
    "边角破碎":   {"zh": "边角破碎", "en": "Edge break",         "ar": "تفتت الحافة"},
    "补丁":       {"zh": "补丁",     "en": "Patch",              "ar": "ترقيع"},
    "块状裂缝":   {"zh": "块状裂缝", "en": "Block cracking",     "ar": "تشققات كتلية"},
    # ---- 卡塔尔（Ashghal）英文病种名（`disease_map` 新增的英文别名，逐条对应）----
    # tests/test_cockpit_i18n.py::test_disease_map_aliases_covered 会校验每个别名都可翻
    "Longitudinal cracking": {"zh": "纵向裂缝",   "en": "Longitudinal cracking", "ar": "تشقق طولي"},
    "Transverse cracking":   {"zh": "横向裂缝",   "en": "Transverse cracking",   "ar": "تشقق عرضي"},
    "Mesh cracking":         {"zh": "网状裂缝",   "en": "Mesh cracking",         "ar": "تشققات شبكية"},
    "Alligator cracking":    {"zh": "龟裂",       "en": "Alligator cracking",    "ar": "تشقق تمساحي"},
    "Surface spalling":      {"zh": "表面剥落",   "en": "Surface spalling",      "ar": "تقشر سطحي"},
    "Damaged flush kerb":    {"zh": "路缘石损坏", "en": "Damaged flush kerb",    "ar": "تلف الرصيف"},
    "Edge drop-off":         {"zh": "边缘塌陷",   "en": "Edge drop-off",         "ar": "هبوط الحافة"},
    "Lane drop-off":         {"zh": "车道凹陷",   "en": "Lane drop-off",         "ar": "هبوط المسار"},
    "Potholes":              {"zh": "坑槽",       "en": "Potholes",              "ar": "حفر"},
    "Bleeding":              {"zh": "泛油",       "en": "Bleeding",              "ar": "نزف الأسفلت"},
    "Ravelling":             {"zh": "松散",       "en": "Ravelling",             "ar": "تفكك سطحي"},
    "Raveling":              {"zh": "松散",       "en": "Raveling",              "ar": "تفكك سطحي"},
    "Rutting":               {"zh": "车辙",       "en": "Rutting",               "ar": "أخاديد العجلات"},
    "Patching":              {"zh": "补丁",       "en": "Patching",              "ar": "ترقيع"},
    "Depression":            {"zh": "凹陷",       "en": "Depression",            "ar": "انخفاض"},
    "Shoving":               {"zh": "拥包",       "en": "Shoving",               "ar": "انتفاخ موضعي"},

    # ---- B. 精确名表 + 实测显示名（qa-demo 与 hneg 大屏真的会显示这些字面）----
    "突发塌陷":     {"zh": "突发塌陷",     "en": "Sudden collapse",   "ar": "انهيار مفاجئ"},
    "井周沉陷":     {"zh": "井周沉陷",     "en": "Manhole settlement", "ar": "هبوط حول المنهول"},
    "盐蚀酥松":     {"zh": "盐蚀酥松",     "en": "Salt erosion",       "ar": "تآكل ملحي"},
    "自上而下裂缝": {"zh": "自上而下裂缝", "en": "Top-down crack",     "ar": "شق من الأعلى للأسفل"},
    "功能性缺陷":   {"zh": "功能性缺陷",   "en": "Functional defect",  "ar": "خلل وظيفي"},
    "泛油":         {"zh": "泛油",         "en": "Bleeding",           "ar": "نزف الأسفلت"},
    "唧浆":         {"zh": "唧浆",         "en": "Mud pumping",        "ar": "ضخ الطين"},
    "翻浆":         {"zh": "翻浆",         "en": "Mud pumping",        "ar": "ضخ الطين"},
    "块状补丁":     {"zh": "块状补丁",     "en": "Block patch",        "ar": "ترقيع كتلي"},
    "条状修补":     {"zh": "条状修补",     "en": "Strip patch",        "ar": "ترقيع شريطي"},
    "抗滑不足":     {"zh": "抗滑不足",     "en": "Insufficient skid resistance", "ar": "مقاومة انزلاق غير كافية"},
    "平整度":       {"zh": "平整度",       "en": "Roughness",          "ar": "خشونة السطح"},
    "松散掉粒":     {"zh": "松散掉粒",     "en": "Raveling",           "ar": "تفكك سطحي"},
    "波浪":         {"zh": "波浪",         "en": "Corrugation",        "ar": "تموجات"},
    "横向裂缝":       {"zh": "横向裂缝",       "en": "Transverse crack",        "ar": "شق عرضي"},
    "纵向裂缝":       {"zh": "纵向裂缝",       "en": "Longitudinal crack",      "ar": "شق طولي"},
    "横向裂缝补丁":   {"zh": "横向裂缝补丁",   "en": "Transverse crack patch",  "ar": "ترقيع شق عرضي"},
    "纵向裂缝补丁":   {"zh": "纵向裂缝补丁",   "en": "Longitudinal crack patch", "ar": "ترقيع شق طولي"},
    "剥落_沥青":      {"zh": "剥落_沥青",      "en": "Asphalt peeling",         "ar": "تقشر الأسفلت"},

    # ---- C. 设施类（标志 / 标线 / 护栏 / 抛洒物 / 信号灯 …）----
    "标志":         {"zh": "标志",         "en": "Traffic sign",       "ar": "لافتة مرورية"},
    "标牌":         {"zh": "标牌",         "en": "Sign board",         "ar": "لوحة إرشادية"},
    "辅助标识":     {"zh": "辅助标识",     "en": "Auxiliary sign",     "ar": "علامة مساندة"},
    "标牌-倾斜":    {"zh": "标牌-倾斜",    "en": "Tilted sign",        "ar": "لوحة مائلة"},
    "标牌-破损":    {"zh": "标牌-破损",    "en": "Damaged sign",       "ar": "لوحة تالفة"},
    "标牌（立杆类）破损": {"zh": "标牌（立杆类）破损", "en": "Damaged post-mounted sign", "ar": "لوحة على عمود تالفة"},
    "标线破损":     {"zh": "标线破损",     "en": "Damaged road marking", "ar": "علامة طريق تالفة"},
    "标线磨损":     {"zh": "标线磨损",     "en": "Worn road marking",    "ar": "علامة طريق مهترئة"},
    "模糊类":       {"zh": "模糊类",       "en": "Blurred marking",      "ar": "علامة غير واضحة"},
    "颜色字体内容": {"zh": "颜色字体内容", "en": "Colour/font/content defect", "ar": "خلل اللون والخط والمحتوى"},
    "遮挡":         {"zh": "遮挡",         "en": "Obscured sign",       "ar": "لافتة محجوبة"},
    "百米牌":       {"zh": "百米牌",       "en": "Hectometre marker",   "ar": "لوحة الهكتومتر"},
    "示警桩损坏":   {"zh": "示警桩损坏",   "en": "Damaged delineator post", "ar": "عمود تحذيري تالف"},
    "电子眼":       {"zh": "电子眼",       "en": "Traffic camera",      "ar": "كاميرا مراقبة"},
    "行人信号灯":   {"zh": "行人信号灯",   "en": "Pedestrian signal",   "ar": "إشارة مشاة"},
    "车辆信号灯":   {"zh": "车辆信号灯",   "en": "Vehicle signal",      "ar": "إشارة مركبات"},

    # ---- D. 指路标牌类（BVR 字典里的完整长名，前端按长名直接显示）----
    "指路方向类-道路标牌_带线条的指路标牌": {"zh": "指路方向类-道路标牌_带线条的指路标牌",
                                             "en": "Directional sign (lined)", "ar": "لوحة إرشادية بخطوط"},
    "道路标牌_带线条的指路标牌": {"zh": "道路标牌_带线条的指路标牌",
                                 "en": "Directional sign (lined)", "ar": "لوحة إرشادية بخطوط"},
    "道路指示牌_地点方向":       {"zh": "道路指示牌_地点方向",       "en": "Place direction sign",        "ar": "لوحة اتجاه الأماكن"},
    "道路指示牌_电子地点指路":   {"zh": "道路指示牌_电子地点指路",   "en": "Electronic direction sign",   "ar": "لوحة إرشادية إلكترونية"},
    "道路指示牌_站点名称":       {"zh": "道路指示牌_站点名称",       "en": "Station name sign",           "ar": "لوحة اسم المحطة"},
    "道路指示牌_道路名称":       {"zh": "道路指示牌_道路名称",       "en": "Road name sign",              "ar": "لوحة اسم الطريق"},

    # ---- E. 护栏 / 防撞 / 隔离 / 抛洒物 / 伸缩缝 / 抛锚 ----
    "护栏":         {"zh": "护栏",         "en": "Guardrail",          "ar": "حاجز حماية"},
    "护栏损坏":     {"zh": "护栏损坏",     "en": "Damaged guardrail",  "ar": "حاجز حماية تالف"},
    "防撞设施":     {"zh": "防撞设施",     "en": "Crash barrier",      "ar": "حاجز تصادم"},
    "防眩设施":     {"zh": "防眩设施",     "en": "Anti-glare facility", "ar": "مانع الوهج"},
    "隔离栅":       {"zh": "隔离栅",       "en": "Fence",              "ar": "سياج"},
    "抛洒物":       {"zh": "抛洒物",       "en": "Spilled debris",     "ar": "مخلفات متناثرة"},
    "伸缩装置损坏": {"zh": "伸缩装置损坏", "en": "Damaged expansion joint", "ar": "تلف فاصل التمدد"},
    "设施倒地":     {"zh": "设施倒地",     "en": "Fallen facility",    "ar": "تجهيزة ساقطة"},
    "车辆抛锚":     {"zh": "车辆抛锚",     "en": "Vehicle breakdown",  "ar": "مركبة معطلة"},
    "高速行人":     {"zh": "高速行人",     "en": "Pedestrian on highway", "ar": "مشاة على الطريق السريع"},

    # ---- F. 箭头类（直行/左转/右转/掉头/合流 + 逆向；含"特殊箭头"兜底）----
    "特殊箭头":         {"zh": "特殊箭头",         "en": "Special arrow",                 "ar": "سهم خاص"},
    "直行箭头":         {"zh": "直行箭头",         "en": "Straight arrow",                "ar": "سهم مستقيم"},
    "左转箭头":         {"zh": "左转箭头",         "en": "Left-turn arrow",               "ar": "سهم يسار"},
    "右转箭头":         {"zh": "右转箭头",         "en": "Right-turn arrow",              "ar": "سهم يمين"},
    "左转直行箭头":     {"zh": "左转直行箭头",     "en": "Left/straight arrow",           "ar": "سهم يسار ومستقيم"},
    "左转掉头箭头":     {"zh": "左转掉头箭头",     "en": "Left-turn/U-turn arrow",        "ar": "سهم يسار ودوران"},
    "左转右转箭头":     {"zh": "左转右转箭头",     "en": "Left/right arrow",              "ar": "سهم يسار ويمين"},
    "右转直行箭头":     {"zh": "右转直行箭头",     "en": "Right/straight arrow",          "ar": "سهم يمين ومستقيم"},
    "直行掉头箭头":     {"zh": "直行掉头箭头",     "en": "Straight/U-turn arrow",         "ar": "سهم مستقيم ودوران"},
    "左合流箭头":       {"zh": "左合流箭头",       "en": "Left merge arrow",              "ar": "سهم اندماج يسار"},
    "逆向直箭头":       {"zh": "逆向直箭头",       "en": "Reverse straight arrow",        "ar": "سهم مستقيم معاكس"},
    "逆向左转箭头":     {"zh": "逆向左转箭头",     "en": "Reverse left-turn arrow",       "ar": "سهم يسار معاكس"},
    "逆向左转直行箭头": {"zh": "逆向左转直行箭头", "en": "Reverse left/straight arrow",   "ar": "سهم يسار ومستقيم معاكس"},
    "逆向右转直行箭头": {"zh": "逆向右转直行箭头", "en": "Reverse right/straight arrow",  "ar": "سهم يمين ومستقيم معاكس"},
    "逆向左右直行箭头": {"zh": "逆向左右直行箭头", "en": "Reverse left/right/straight arrow", "ar": "سهم يسار ويمين ومستقيم معاكس"},
}


# ============================== ③ 严重等级 ==============================

LEVEL_I18N = {
    1: {"zh": "轻", "en": "Light",  "ar": "خفيف"},
    2: {"zh": "中", "en": "Medium", "ar": "متوسط"},
    3: {"zh": "重", "en": "Severe", "ar": "شديد"},
}


# ============================== ④ 纯函数 API ==============================

def name_of(code, lang: str = DEFAULT_LANG) -> str:
    """病害码 → 该语言病名。**未知码或未知语言返回 `""`**（调用方自行兜底，不臆造）。"""
    lang = normalize_lang(lang) or DEFAULT_LANG
    rec = CODE_I18N.get(str(code or "").strip())
    if not rec:
        return ""
    return str(rec.get(lang) or "")


def has_name(zh_name) -> bool:
    """中文字面是否在词典里（供调用方决定"能否按字面翻"，避免用码去覆盖已有中文字面）"""
    return str(zh_name or "").strip() in NAME_I18N


def translate_name(zh_name, lang: str = DEFAULT_LANG) -> str:
    """中文字面 → 该语言名。

    **查不到就原样返回**（含纯数字雪花 ID、英文占位名），绝不返回空串、绝不臆造；
    空输入（`None` / `""` / 纯空白）一律返回 `""`；全程不抛异常。
    """
    raw = "" if zh_name is None else str(zh_name)
    key = raw.strip()
    if not key:
        return ""
    rec = NAME_I18N.get(key)
    if not rec:
        return raw
    lang = normalize_lang(lang) or DEFAULT_LANG
    return str(rec.get(lang) or raw)


def levels(lang: str = DEFAULT_LANG) -> dict:
    """严重等级三语：`{1: 轻, 2: 中, 3: 重}` 的该语言版本（键为等级号）。"""
    lang = normalize_lang(lang) or DEFAULT_LANG
    return {lv: str(rec.get(lang) or rec[DEFAULT_LANG]) for lv, rec in LEVEL_I18N.items()}


def dump(lang=None) -> dict:
    """词典快照。

    - `lang=None` → **三语全量** `{langs, codes:{code:{zh,en,ar}}, names:{zh:{zh,en,ar}}, levels}`；
    - `lang="en"` → 单语视图 `{lang, langs, codes:{code:name}, names:{zh:name}, levels:{1:name}}`。
    两种形态都带 `meta`（词条数 + 口径说明 + data_source），便于审计"哪些码、多少条、
    覆盖了哪些中文字面"。
    """
    lang_norm = normalize_lang(lang) if lang not in (None, "") else ""
    if lang_norm:
        return {
            "lang": lang_norm,
            "lang_label": LANG_LABELS.get(lang_norm, ""),
            "langs": list(LANGS),
            "codes": {c: str(rec.get(lang_norm) or rec[DEFAULT_LANG])
                      for c, rec in CODE_I18N.items()},
            "names": {zh: str(rec.get(lang_norm) or rec[DEFAULT_LANG])
                      for zh, rec in NAME_I18N.items()},
            "levels": levels(lang_norm),
            "meta": meta(lang_norm),
        }
    return {
        "lang": None,
        "langs": list(LANGS),
        "lang_labels": dict(LANG_LABELS),
        "codes": {c: dict(rec) for c, rec in CODE_I18N.items()},
        "names": {zh: dict(rec) for zh, rec in NAME_I18N.items()},
        "levels": {lv: dict(rec) for lv, rec in LEVEL_I18N.items()},
        "meta": meta(None),
    }


def meta(lang=None) -> dict:
    """词典元信息：条数、口径说明、数据源、以及**故意未收录**的原文字面。"""
    return {
        "lang": lang or None,
        "langs": list(LANGS),
        "code_count": len(CODE_I18N),
        "name_count": len(NAME_I18N),
        "level_count": len(LEVEL_I18N),
        "entry_total": len(CODE_I18N) + len(NAME_I18N) + len(LEVEL_I18N),
        "code_source": "app/services/disease_map.py 的 CODE_NAMES（13 个路面病种码）+ "
                       "unclassified（pavement_quality.UNCLASSIFIED_CODE 同值）",
        "name_source": "disease_map.DISEASE_ALIASES 全部别名 + pavement_quality.EXTRA_DISEASES "
                       "标准名 + bvr_risk_type_map 实测会在前端显示的设施/标线/箭头类字面"
                       "（口径见 docs/卡塔尔大屏-后端数据与模型层.md 第 9 节）",
        "level_source": "轻/中/重 ↔ light/medium/severe ↔ خفيف/متوسط/شديد",
        "fallback": "查不到 → 原样返回原文（绝不返回空串、绝不臆造）",
        "untranslated_basis": "disease_name 的显示口径与 cockpit_store._norm_point 一致："
                              "children_risk_type（非纯数字）优先，否则取 bvr_risk_type_map.disease_name",
        "not_included": [
            "bvr_risk_type_map 里的 'repair' / 'test2'：非中文字面（占位/测试行），不做翻译",
            "hneg 未解析的纯数字雪花 ID 病名（约 23 类）：无中文可查，原样返回（另见文档第 9 节）",
            "方案名 / 说明文案（plan_name、note、formula、assumptions 等）：属工艺文案，本次不翻",
        ],
        "data_source": "builtin",     # 自建轻量词典；将来接权威 BWD/BVR 词典时改为 bvr/bwd
        "dict_version": DICT_VERSION,
        "replace_with": "权威 BWD/BVR 多语言字典表（字段建议：code, lang, name, src, ver）",
    }
