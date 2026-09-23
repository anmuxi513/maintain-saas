# -*- coding: utf-8 -*-
"""卡塔尔养护决策大屏 · 阶段 7 只读取数层（`qa_store`）。

定位
----
`docs/卡塔尔大屏-API契约-阶段7.md` 的 **16 个接口**在本模块里一一对应一个函数：

    ①  road_condition          路况评估三套口径 + 综合分（1020 段）
    ②  maintenance_history     养护历史（236 工单，含类型/状态/时间过滤）
    ③  maintenance_order       单工单详情（流转 + 明细 + 造价 + 四类资源）
    ④  plan_resources          单方案资源投入（工具/器械/材料/人力）
    ⑤  plan_cost               三型方案对比（30 条）
    ⑥  facility_inventory      设施盘点（1296 条资产）
    ⑦  facility_status         设施状态监控（438 台设备）
    ⑧  facility_links          特殊设施数据链接集合（9 类设备）
    ⑨  facility_device         单设备台账 + 遥测 + 事件 + 车牌
    ⑩  cause_features          成因 6 轴雷达数据源（1020 段）
    ⑪  cause_datasets          6 类数据集概览
    ⑫  predict                 4 情景 × 37 月预测曲线
    ⑬  predict_alerts          预测预警清单（713 条）
    ⑭  disease_evolution       未修复病害演化链（39 个病害）
    ⑮  road_segments           地球屏路网层（真几何 WGS84）
    ⑯  facility_points         地球屏设施/设备点层

红线
----
1. **只读**：本模块只有 SELECT，不建表、不写数据、不改结构。
2. **不新建连接**：一律走既有 `app.db.get_conn()` / `db.dict_cursor()`。
3. **三语不硬编码词条**：展示名一律经内部 `_t(cur, domain, code, lang)` 查
   `public.qa_dict_i18n`（按 domain 一次性缓存），查不到回落数据库原始值，**绝不返回空串**。
   唯一例外见下方"已知词典缺口"。
4. **性能**：`qa_predict_index` 有 15 万行、`qa_device_telemetry` 有 20 万行，
   列表接口一律 **分页 + 索引命中 + 只取所需列**；禁止 `select *` 全表拉取。

已知词典缺口（契约与库对不上的地方，已在交付报告里列出，代码里用最小内建三语表兜底）
----------------------------------------------------------------------------------
- `qa_dict_i18n` **没有** `metric` / `group` 域 → `facility_links` 的 `metric_name` /
  `title` / `group` 用模块内 `METRIC_I18N` / `GROUP_I18N`。
- `qa_dict_i18n` **没有** `grade` 域 → 综合等级用内建 `GRADE_I18N`，同时原样返回
  `composite_grade`（中文字面，契约断言口径）。
- `qa_dict_i18n` **没有** `event_type` 域 → `event_type_name` 回落原始 code（非空）。
- 自由文本字段（`plan_name` / `method` / `crew` / `org_name` / `resource_name` / `remark`）
  库里就是中文字面或英文编号，按"原始值"返回，不做臆造翻译。
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from app import db
from app.services import i18n_dict as i18n

# ============================== 常量 ==============================

#: 本模块模型版本（响应里回显，便于前端做缓存与审计）
MODEL_VERSION = "qa-api-v1.0"

DEFAULT_LANG = "zh"
DEFAULT_LIMIT = 50
MAX_LIMIT = 500

#: 工单间接费（人工机械附加费）费率：阶段 4 口径，`total = direct × (1 + rate)`
INDIRECT_RATE = 0.18

#: 成因 6 轴：**顺序固定**，雷达图直接按序绘制
AXES = ("traffic", "climate", "aging", "construction", "drainage", "subgrade")
AXIS_DOMAIN = "cause_axis"

#: 轴权重兜底值（与 `qa_cause_feature.weights_json->'weights'` 一致）；
#: 有数据时以库内权重为准，不硬编码生效。
DEFAULT_AXIS_WEIGHTS = {"traffic": 0.22, "climate": 0.15, "aging": 0.20,
                        "construction": 0.15, "drainage": 0.16, "subgrade": 0.12}

#: 4 个预测情景（与 `qa_dict_i18n.domain='scenario'` 一致）
SCENARIOS = ("no_repair", "economic", "performance", "longterm")
SCENARIO_DOMAIN = "scenario"

#: 设备状态：**4 个键恒定存在**（库里只有 normal/warning/fault，offline 补 0）
DEVICE_STATUS_KEYS = ("normal", "warning", "fault", "offline")

#: `qa_dict_i18n.domain='status'` 是**工单状态**（open/dispatched/…），
#: 设备状态（normal/warning/fault/offline）不在词典里 → 内建三语兜底
DEVICE_STATUS_I18N = {
    "normal": {"zh": "正常", "en": "Normal", "ar": "طبيعي"},
    "warning": {"zh": "预警", "en": "Warning", "ar": "تحذير"},
    "fault": {"zh": "故障", "en": "Fault", "ar": "عطل"},
    "offline": {"zh": "离线", "en": "Offline", "ar": "غير متصل"},
}

#: 综合等级 5 档（契约：优/良/中/次/差，与 `qa_road_condition.composite_grade` 同值）
GRADE_KEYS = ("优", "良", "中", "次", "差")
GRADE_I18N = {
    "优": {"zh": "优", "en": "Excellent", "ar": "ممتاز"},
    "良": {"zh": "良", "en": "Good", "ar": "جيد"},
    "中": {"zh": "中", "en": "Fair", "ar": "متوسط"},
    "次": {"zh": "次", "en": "Poor", "ar": "ضعيف"},
    "差": {"zh": "差", "en": "Very poor", "ar": "سيئ جدًا"},
}

#: 资源四类（次序固定）；`/maintenance-order` 与 `/plan-resources` 的四个键恒存在
RESOURCE_TYPES = ("material", "machine", "labor", "tool")

# ---------------------------------------------------------------------------
# 方案名与工艺名的三语拼装
#
# 为什么必须做：`qa_treatment_catalog.plan_name` / `method` 是**页面上要显示**的方案名与
# 工艺名（需求文档第 127 行「点击具体养护方案需要列出养护所需…」），EN/AR 下留中文属于
# 三语残留。它们不是自由文本，而是"结构化短语"，可以按术语表精确拼出来。
# 库里的中文值**不改**（缺省 zh 必须与现状逐字一致），只在返回时按 lang 转换。
# ---------------------------------------------------------------------------

#: 方案名模板：{d} = 病种展示名，{p} = 型别展示名（如 经济型）
PLAN_NAME_TPL = {
    "zh": "{d} {p}方案",
    "en": "{d} {p} Plan",
    "ar": "خطة {p} {d}",
}
PLAN_NAME_SEP = {"zh": " ", "en": " ", "ar": " "}

#: 工艺术语（`method` 按 + / ＋ / 、 拆分后逐词翻译；数值部分原样保留）
METHOD_TERM_I18N = {
    "乳化沥青稀浆封层": {"en": "Emulsified asphalt slurry seal", "ar": "طبقة إسفلتية مستحلبة"},
    "冷补料修补": {"en": "Cold-mix patching", "ar": "ترقيع بالخلطة الباردة"},
    "就地热再生": {"en": "Hot in-place recycling", "ar": "إعادة تدوير حرارية موضعية"},
    "局部压实": {"en": "Local compaction", "ar": "دمك موضعي"},
    "局部挖补": {"en": "Local patching", "ar": "ترقيع موضعي"},
    "热拌沥青修补": {"en": "Hot-mix asphalt patching", "ar": "ترقيع بالخلطة الساخنة"},
    "开槽灌缝": {"en": "Routed crack sealing", "ar": "تسوية وتعبئة الشقوق"},
    "裂缝灌缝": {"en": "Crack sealing", "ar": "تعبئة الشقوق"},
    "改性沥青灌缝": {"en": "Modified-bitumen crack sealing", "ar": "تعبئة الشقوق بأسفلت محسّن"},
    "封缝带": {"en": "Joint sealant tape", "ar": "شريط عزل الشقوق"},
    "表面清理": {"en": "Surface cleaning", "ar": "تنظيف السطح"},
    "封涂": {"en": "Seal coating", "ar": "طلاء عازل"},
    "路缘石局部更换": {"en": "Partial kerb replacement", "ar": "استبدال جزئي للأرصفة"},
    "路缘石整段更换": {"en": "Full-section kerb replacement", "ar": "استبدال كامل للأرصفة"},
    "路缘石重建": {"en": "Kerb reconstruction", "ar": "إعادة إنشاء الأرصفة"},
    "基础修复": {"en": "Base repair", "ar": "إصلاح القاعدة"},
    "路肩重建": {"en": "Shoulder reconstruction", "ar": "إعادة إنشاء الكتف"},
    "排水整治": {"en": "Drainage rehabilitation", "ar": "تأهيل الصرف"},
    "排水改善": {"en": "Drainage improvement", "ar": "تحسين الصرف"},
    "边缘加宽": {"en": "Edge widening", "ar": "توسيع الحافة"},
    "边缘填补": {"en": "Edge filling", "ar": "ردم الحافة"},
    "压实": {"en": "Compaction", "ar": "دمك"},
    "压实检测": {"en": "Compaction testing", "ar": "اختبار الدمك"},
    "基层处理": {"en": "Base course treatment", "ar": "معالجة طبقة الأساس"},
    "土工格栅": {"en": "Geogrid reinforcement", "ar": "تقوية بالشبكة الجيولوجية"},
    "标线恢复": {"en": "Marking restoration", "ar": "إعادة تنفيذ العلامات"},
    "罩面": {"en": "Overlay", "ar": "طبقة تغطية"},
    "稀浆封层": {"en": "Slurry seal", "ar": "طبقة ملاطية"},
    "微表处": {"en": "Micro-surfacing", "ar": "الرصف الدقيق"},
    "雾封层": {"en": "Fog seal", "ar": "طبقة ضبابية"},
    "冷补料": {"en": "Cold mix", "ar": "خلطة باردة"},
    # `AC 重铺` 的实际 token 是「AC + 空格 + 重铺」（分隔符只切 +/＋/、，不切空白），
    # 所以三种写法都要收录，否则 EN 下会残留中文
    "AC 重铺": {"en": "AC resurfacing", "ar": "إعادة رصف بالخرسانة الإسفلتية"},
    "AC重铺": {"en": "AC resurfacing", "ar": "إعادة رصف بالخرسانة الإسفلتية"},
    "重铺": {"en": "resurfacing", "ar": "إعادة الرصف"},
    "切割": {"en": "Saw cutting", "ar": "قطع"},
    "热拌": {"en": "Hot mix", "ar": "خلطة ساخنة"},
    "封边": {"en": "Edge sealing", "ar": "عزل الحواف"},
}
#: `铣刨 NNmm` / `铣刨` 单独处理（带厚度的铣刨）
METHOD_MILL_RE = re.compile(r"^铣刨(?:\s*(\d+)\s*mm)?$")
METHOD_MILL_I18N = {"en": "Milling{thk}", "ar": "تفريز{thk}"}
METHOD_MILL_THK = {"en": " {v} mm", "ar": " {v} مم"}

# ---------------------------------------------------------------------------
# 其余"展示名"的三语表（词典优先：`qa_dict_i18n` 有该域就用词典条目，
# 没有则用这里的兜底表；两者都查不到 → 原样返回，**绝不返回空串**）。
#
# 为什么这些没进 `qa_dict_i18n`：设备遥测单位、工艺/流转词、资源名都是**派生数据的
# 封闭词表**（不是业务码表），放进代码可 diff、可评审；同时 `deploy/qa/007_i18n_extra.sql`
# 把这些条目**幂等**写库，需要以库为准时直接执行即可（执行后词典自动优先）。
# ---------------------------------------------------------------------------

#: 病害演化 `trigger`（`qa_disease_evolution.trigger`）
TRIGGER_I18N = {
    "自然劣化": {"en": "Natural deterioration", "ar": "تدهور طبيعي"},
    "修补后转化": {"en": "Post-repair transformation", "ar": "تحول بعد الإصلاح"},
}

#: 工单流转动作：按 `operate_type` 码（BVR 口径 2/13/9/14/15）三语，名称兜底
FLOW_OPERATE_I18N = {
    "2": {"zh": "任务派发", "en": "Task dispatch", "ar": "إرسال المهمة"},
    "13": {"zh": "现场开工", "en": "Works start", "ar": "بدء الأعمال"},
    "9": {"zh": "处置反馈", "en": "Handling feedback", "ar": "تغذية راجعة بالمعالجة"},
    "14": {"zh": "工程完工", "en": "Works completion", "ar": "إنجاز الأعمال"},
    "15": {"zh": "竣工验收", "en": "Final acceptance", "ar": "الاستلام النهائي"},
}
FLOW_OPERATE_NAME_I18N = {
    "任务派发": {"en": "Task dispatch", "ar": "إرسال المهمة"},
    "现场开工": {"en": "Works start", "ar": "بدء الأعمال"},
    "处置反馈": {"en": "Handling feedback", "ar": "تغذية راجعة بالمعالجة"},
    "工程完工": {"en": "Works completion", "ar": "إنجاز الأعمال"},
    "竣工验收": {"en": "Final acceptance", "ar": "الاستلام النهائي"},
}
FLOW_RESULT_I18N = {
    "处理完毕": {"en": "Handled", "ar": "تمت المعالجة"},
    "道路通行恢复正常": {"en": "Traffic flow restored", "ar": "عادت حركة المرور إلى طبيعتها"},
}
FLOW_REMARK_I18N = {
    "派发": {"en": "Dispatched", "ar": "تم الإرسال"},
    "验收合格": {"en": "Accepted", "ar": "مقبول"},
}

#: 设备台账 `provider`（库里混了中/英机构名：Ashghal / 交通局 / Kahramaa）
PROVIDER_I18N = {
    "交通局": {"en": "Transport Authority", "ar": "هيئة المواصلات"},
}

#: 遥测单位（`qa_device_telemetry.unit`，含中文的几项）
TELEMETRY_UNIT_I18N = {
    "次/日": {"en": "cycles/day", "ar": "دورة/يوم"},
    "辆/h": {"en": "veh/h", "ar": "مركبة/ساعة"},
    "比例": {"en": "ratio", "ar": "نسبة"},
}

#: 设备事件描述（`qa_device_event.detail` 的中文封闭集）
EVENT_DETAIL_I18N = {
    "SLA 超期未处置": {"en": "SLA breached, not handled", "ar": "تجاوز SLA دون معالجة"},
    "夜间不亮（巡检告警）": {"en": "Not lit at night (patrol alert)",
                            "ar": "غير مضاء ليلاً (تنبيه جولة تفتيشية)"},
    "恢复供电": {"en": "Power restored", "ar": "استعادة التغذية الكهربائية"},
    "检测量显著偏低，疑似线圈故障": {"en": "Detection volume unusually low, suspected loop fault",
                                    "ar": "حجم الكشف منخفض بشكل ملحوظ، يُشتبه في عطل الحلقة"},
    "视频流中断": {"en": "Video stream interrupted", "ar": "انقطاع بث الفيديو"},
    "馈电柜失电": {"en": "Feeder cabinet power loss",
                   "ar": "انقطاع التغذية عن خزانة التغذية"},
}

#: 历史施工层位描述（`qa_construction_history.layer_desc`，10 个封闭值）
LAYER_DESC_I18N = {
    "AC 罩面": {"en": "AC overlay", "ar": "طبقة تغطية AC"},
    "AC 面层 + 基层": {"en": "AC surface + base course", "ar": "طبقة سطحية AC + طبقة أساس"},
    "micro-surfacing 罩面": {"en": "Micro-surfacing overlay",
                             "ar": "طبقة تغطية بالرصف الدقيق"},
    "micro-surfacing 面层 + 基层": {"en": "Micro-surfacing surface + base course",
                                    "ar": "طبقة سطحية بالرصف الدقيق + طبقة أساس"},
    "SMA 罩面": {"en": "SMA overlay", "ar": "طبقة تغطية SMA"},
    "SMA 面层 + 基层": {"en": "SMA surface + base course", "ar": "طبقة سطحية SMA + طبقة أساس"},
    "surface-treatment 罩面": {"en": "Surface-treatment overlay",
                               "ar": "طبقة تغطية بالمعالجة السطحية"},
    "surface-treatment 面层 + 基层": {"en": "Surface-treatment surface + base course",
                                      "ar": "طبقة سطحية بالمعالجة السطحية + طبقة أساس"},
    "局部修补": {"en": "Local patching", "ar": "ترقيع موضعي"},
    "管网开挖回填": {"en": "Utility trench excavation and backfill",
                     "ar": "حفر وردم لخطوط الخدمات"},
}

#: 资源名（`qa_plan_resource.resource_name` / `qa_order_resource.resource_name`，33 个）
RESOURCE_NAME_I18N = {
    # 人力
    "养护工": {"en": "Maintenance worker", "ar": "عامل صيانة"},
    "交通疏导员": {"en": "Traffic marshal", "ar": "منظم مرور"},
    "现场工程师": {"en": "Site engineer", "ar": "مهندس موقع"},
    "机械操作手": {"en": "Machine operator", "ar": "مشغل آلات"},
    "质检员": {"en": "Quality inspector", "ar": "مراقب جودة"},
    # 器械
    "双钢轮压路机": {"en": "Tandem steel-wheel roller", "ar": "مدحلة أسطوانية مزدوجة"},
    "小型压实机具": {"en": "Small compaction equipment", "ar": "معدات دمك صغيرة"},
    "沥青摊铺机": {"en": "Asphalt paver", "ar": "راصفة أسفلت"},
    "沥青洒布车": {"en": "Asphalt distributor", "ar": "شاحنة توزيع الأسفلت"},
    "沥青灌缝机": {"en": "Asphalt crack-sealing machine", "ar": "آلة تعبئة الشقوق"},
    "热再生加热机": {"en": "Hot-recycling heater", "ar": "ماكينة إعادة التسخين"},
    "移动发电机": {"en": "Mobile generator", "ar": "مولد كهربائي متنقل"},
    "稀浆封层车": {"en": "Slurry seal truck", "ar": "شاحنة الطبقة الملاطية"},
    "胶轮压路机": {"en": "Pneumatic tyre roller", "ar": "مدحلة بإطارات هوائية"},
    "自卸运输车": {"en": "Dump truck", "ar": "شاحنة قلابة"},
    "路面切割机": {"en": "Road saw cutter", "ar": "منشار قطع الرصف"},
    "铣刨机(W2000)": {"en": "Milling machine (W2000)", "ar": "ماكينة تفريز (W2000)"},
    # 材料
    "AC 沥青混合料": {"en": "AC asphalt mix", "ar": "خلطة أسفلتية AC"},
    "冷补料": {"en": "Cold patch material", "ar": "خلطة ترقيع باردة"},
    "封缝带": {"en": "Joint sealant tape", "ar": "شريط عزل الشقوق"},
    "改性乳化沥青": {"en": "Modified emulsified asphalt", "ar": "أسفلت مستحلب محسّن"},
    "改性沥青密封胶": {"en": "Modified-bitumen sealant", "ar": "مانع تسرب أسفلتي محسّن"},
    "标线涂料": {"en": "Road marking paint", "ar": "دهان العلامات الأرضية"},
    "水": {"en": "Water", "ar": "ماء"},
    "水泥": {"en": "Cement", "ar": "أسمنت"},
    "碎石骨料(3-5mm)": {"en": "Crushed aggregate (3-5 mm)", "ar": "ركام مكسر (3-5 مم)"},
    "预制路缘石": {"en": "Precast kerb", "ar": "أرصفة مسبقة الصب"},
    # 工具
    "压实检测仪": {"en": "Compaction tester", "ar": "جهاز اختبار الدمك"},
    "吹尘机": {"en": "Air blower", "ar": "منفاخ هواء"},
    "安全锥/围挡": {"en": "Traffic cones / barriers", "ar": "أقماع وحواجز مرورية"},
    "标线放样工具": {"en": "Marking layout tools", "ar": "أدوات تخطيط العلامات"},
    "灌缝枪": {"en": "Sealant gun", "ar": "مسدس تعبئة الشقوق"},
    "路面切割片": {"en": "Road saw blade", "ar": "شفرة منشار الرصف"},
    "钢尺/水准尺": {"en": "Steel rule / level staff", "ar": "مسطرة فولاذية وقضيب تسوية"},
}

#: 方案资源 `spec` 的固定前缀（库内 440/440 都是「前缀 + 资源名」）
SPEC_PREFIX_I18N = {
    "zh": "卡塔尔养护标准 ",
    "en": "Qatar maintenance standard ",
    "ar": "معيار صيانة قطر ",
}

#: 预警 `remark` 是**模板句**（库内 713 条只有一种句式），按结构化字段重新生成而不是逐句翻译
ALERT_REMARK_RE = re.compile(r"^不修复情景下第\s*(\d+)\s*个月（(\d{4}-\d{2}-\d{2})）跌破\s*(\d+)$")
ALERT_REMARK_TPL = {
    "zh": "不修复情景下第 {m} 个月（{d}）跌破 {thr}",
    "en": "PCI drops below {thr} in month {m} ({d}) under the no-repair scenario",
    "ar": "ينخفض PCI دون {thr} في الشهر {m} ({d}) في سيناريو عدم المعالجة",
}


def method_i18n(method, lang: str) -> str:
    """工艺名三语化：按分隔符拆分逐词翻译；未收录的词原样保留（**绝不返回空串**）。

    `lang` 先走 `_norm_lang()`：调用方传 `""`（契约缺省）时按 zh 处理，
    否则 `METHOD_MILL_I18N[""]` / `hit[""]` 会 KeyError（缺省路径必须与现状逐字一致）。
    """
    lang = _norm_lang(lang)
    raw = str(method or "").strip()
    if not raw or lang == "zh":
        return raw
    parts, out = re.split(r"([+＋、])", raw), []
    for seg in parts:
        if seg in ("+", "＋", "、"):          # 分隔符统一成 " + "
            if out and out[-1] != " + ":
                out.append(" + ")
            continue
        term = seg.strip()
        if not term:
            continue
        m = METHOD_MILL_RE.match(term)
        if m:
            thk = METHOD_MILL_THK[lang].format(v=m.group(1)) if m.group(1) else ""
            out.append(METHOD_MILL_I18N[lang].format(thk=thk))
            continue
        hit = METHOD_TERM_I18N.get(term)
        out.append(hit[lang] if hit and hit.get(lang) else term)
    while out and out[-1] == " + ":
        out.pop()
    return "".join(out).replace(" +  + ", " + ")


def plan_name_i18n(raw_name, disease_code, plan_type, lang: str, cur=None) -> str:
    """方案名三语化。优先按「病种展示名 + 型别名」重组；重组不出来则原样返回。

    `lang` 先走 `_norm_lang()`：调用方传 `""`（契约缺省）时按 zh 处理，
    否则 `PLAN_NAME_TPL[""]` 会 KeyError（缺省路径必须与库内中文逐字一致）。
    """
    lang = _norm_lang(lang)
    raw = str(raw_name or "").strip()
    if not raw or lang == "zh":
        return raw
    d_name = _t(cur, "disease", disease_code, lang) or str(disease_code or "")
    p_name = _t(cur, "plan_type", plan_type, lang) or str(plan_type or "")
    if not d_name or not p_name:
        return raw
    return PLAN_NAME_TPL[lang].format(d=d_name, p=p_name).strip()

#: 设施数据链接：9 类设备的展示口径（metric 取自 `qa_device_telemetry.metric`）
LINK_GROUPS = (
    {"device_type": "StreetLight Pole", "group": "light",
     "metric": "light_on_count", "agg": "sum", "days": 30, "title_key": "light_pole"},
    {"device_type": "StreetLight FeederPillar", "group": "power",
     "metric": "power_kwh", "agg": "sum", "days": 30, "title_key": "power"},
    {"device_type": "Induction Loop", "group": "traffic",
     "metric": "volume", "agg": "avg", "days": 30, "title_key": "traffic"},
    {"device_type": "Magnetometer Detection System", "group": "traffic",
     "metric": "volume", "agg": "avg", "days": 30, "title_key": "traffic"},
    {"device_type": "Microwave Vehicle Detection System", "group": "traffic",
     "metric": "volume", "agg": "avg", "days": 30, "title_key": "traffic"},
    {"device_type": "Overhead Vehicle Detection System", "group": "traffic",
     "metric": "volume", "agg": "avg", "days": 30, "title_key": "traffic"},
    {"device_type": "CCTV Camera", "group": "camera",
     "metric": "uptime_pct", "agg": "avg", "days": 30, "title_key": "camera"},
    {"device_type": "Pan Tilt Zoom CCTV Camera", "group": "camera",
     "metric": "uptime_pct", "agg": "avg", "days": 30, "title_key": "camera"},
    {"device_type": "License Plate Reader", "group": "plate",
     "metric": "plate_count", "agg": "sum", "days": 30, "title_key": "plate"},
)

#: 每类设备最多返回 20 个（契约硬性要求：避免响应过大）
LINK_ITEMS_MAX = 20

#: 车牌最近记录条数（契约硬性要求：恰好 20 条，倒序）
RECENT_PLATES_MAX = 20

#: `qa_dict_i18n` 无 `metric` 域 → 指标展示名内建三语（数值/单位取自数据）
METRIC_I18N = {
    "light_on_count": {"zh": "亮灭次数", "en": "On/off cycles", "ar": "مرات الإضاءة والإطفاء"},
    "power_kwh": {"zh": "耗电量", "en": "Power consumption", "ar": "استهلاك الطاقة"},
    "volume": {"zh": "交通流量", "en": "Traffic volume", "ar": "حجم المرور"},
    "plate_count": {"zh": "识别车流量", "en": "Recognised vehicles", "ar": "المركبات المتعرف عليها"},
    "uptime_pct": {"zh": "在线率", "en": "Uptime", "ar": "نسبة التشغيل"},
}

#: `qa_dict_i18n` 无 `group` 域 → 分组标题内建三语
GROUP_I18N = {
    "light_pole": {"zh": "路灯杆运行监测", "en": "Streetlight pole operation",
                   "ar": "تشغيل أعمدة الإنارة"},
    "power": {"zh": "路灯馈电柱供电监测", "en": "Feeder pillar power supply",
              "ar": "إمداد الطاقة لصندوق التغذية"},
    "traffic": {"zh": "车流检测设备", "en": "Traffic detection devices",
                "ar": "أجهزة كشف المرور"},
    "camera": {"zh": "视频监控设备", "en": "Video surveillance devices",
               "ar": "أجهزة المراقبة بالفيديو"},
    "plate": {"zh": "车牌识别设备", "en": "License plate recognition",
              "ar": "التعرف على لوحات المركبات"},
}

#: summary 文案模板（3 语 × 累计/平均）
_LINK_SUMMARY_TMPL = {
    "sum": {"zh": "近 {days} 天累计{metric} {value} {unit}",
            "en": "Last {days} days, total {metric}: {value} {unit}",
            "ar": "إجمالي {metric} خلال {days} يومًا: {value} {unit}"},
    "avg": {"zh": "近 {days} 天平均{metric} {value} {unit}",
            "en": "Last {days} days, average {metric}: {value} {unit}",
            "ar": "متوسط {metric} خلال {days} يومًا: {value} {unit}"},
}

#: `/cause/datasets` 6 类数据集的取数口径（表名/时间列/统计列/样本列）
DATASET_SPECS = (
    {"key": "traffic", "source": "qa_traffic_daily", "date_col": "day",
     "road_filter": "road_name",
     "stats": [("aadt", "avg"), ("heavy_ratio", "avg"),
               ("esal_18k", "avg"), ("peak_hour_volume", "max")],
     "samples": ["road_name", "day", "aadt", "heavy_count", "heavy_ratio",
                 "peak_hour", "peak_hour_volume", "esal_18k", "is_weekend"]},
    {"key": "climate", "source": "qa_climate_daily", "date_col": "day",
     "road_filter": None,
     "stats": [("tmax", "avg"), ("tmin", "avg"), ("rainfall_mm", "sum"),
               ("humidity_avg", "avg"), ("road_temp_max", "max")],
     "samples": ["day", "tmax", "tmin", "tavg", "rainfall_mm", "humidity_avg",
                 "wind_speed", "is_dust_day", "road_temp_max", "season"]},
    {"key": "aging", "source": "qa_material_age", "date_col": None,
     "road_filter": "road_name",
     "stats": [("age_years", "avg"), ("aging_ratio", "avg"),
               ("oxidation_index", "avg"), ("raveling_index", "avg"),
               ("overlay_count", "avg")],
     "samples": ["segment_code", "road_name", "surface_type", "build_year",
                 "last_overlay_year", "overlay_count", "age_years",
                 "aging_ratio", "oxidation_index", "binder_grade"]},
    {"key": "construction", "source": "qa_construction_history",
     "date_col": "event_date", "road_filter": "road_name",
     "stats": [("area_m2", "sum"), ("thickness_mm", "avg")],
     "samples": ["segment_code", "road_name", "event_date", "kind", "layer_desc",
                 "thickness_mm", "area_m2", "quality_grade", "is_excavation"]},
    {"key": "drainage", "source": "qa_drainage", "date_col": None,
     "road_filter": "road_name",
     "stats": [("ponding_risk", "avg"), ("drainage_score", "avg"),
               ("seepage_coeff_road_temp", "avg"), ("inlet_spacing_m", "avg")],
     "samples": ["segment_code", "road_name", "drainage_type", "curb_height_mm",
                 "culvert_count", "inlet_spacing_m", "groundwater_depth_m",
                 "ponding_risk", "seepage_coeff_road_temp", "drainage_score"]},
    {"key": "subgrade", "source": "qa_subgrade", "date_col": None,
     "road_filter": "road_name",
     "stats": [("cbr_pct", "avg"), ("deflection_mm", "avg"),
               ("ssi_score", "avg"), ("sci_score", "avg")],
     "samples": ["segment_code", "road_name", "subgrade_type", "soil_class",
                 "cbr_pct", "deflection_mm", "ssi_score", "sci_score",
                 "water_table_depth_m"]},
)

#: 数据集展示名后缀（axis 名由词典解析，不硬编码）
_DATASET_NAME_TMPL = {"zh": "{axis}数据", "en": "{axis} data", "ar": "بيانات {axis}"}


class QANotFound(Exception):
    """未知业务标识（工单号 / 方案码 / 设备码 / 病害号）→ 由 main.py 转 404"""


# ============================== 基础设施 ==============================

def _ph() -> str:
    """占位符：PostgreSQL `%s` / SQLite `?`（与既有数据层一致）"""
    return "%s" if db.is_pg() else "?"


def _s(v) -> str:
    return "" if v is None else str(v)


def _f(v, nd=None, default=0.0) -> float:
    """数值归一：None/非数 → default；nd 非空时按位取整（避免 float 噪声进 JSON）"""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return float(default)
    return round(x, nd) if nd is not None else x


def _i(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return int(default)


def _lim(limit, default=DEFAULT_LIMIT, maximum=MAX_LIMIT) -> int:
    """分页 limit：缺省 50、上限 500（契约；负数归 0）

    `maximum` 供整体下发型接口（路网层 / 点层）放宽——它们本就要求全量。
    """
    try:
        n = int(limit)
    except (TypeError, ValueError):
        n = default
    return max(0, min(n, maximum))


def _off(offset) -> int:
    try:
        n = int(offset)
    except (TypeError, ValueError):
        n = 0
    return max(0, n)


def _day(v) -> str:
    """date/datetime → `YYYY-MM-DD`（None → 空串）"""
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return _s(v)


def _ts(v) -> str:
    """时间戳 → `YYYY-MM-DDTHH:MM:SSZ`（统一 UTC、秒精度，与契约示例一致）"""
    if v is None:
        return ""
    if isinstance(v, datetime):
        dt = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(v, date):
        return v.isoformat()
    return _s(v)


def _json(v):
    """jsonb 列在不同驱动下可能是 dict/str/None，统一成 Python 对象"""
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return None


def _plain(v):
    """任意 DB 值 → JSON 可序列化值（Decimal/bool → int/float；日期 → ISO 串）"""
    if v is None or isinstance(v, (str, bool, int)):
        return v
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, float):
        return round(v, 6)
    if isinstance(v, datetime):
        return _ts(v)
    if isinstance(v, date):
        return v.isoformat()
    return _s(v)


def _norm_lang(lang) -> str:
    """`lang` 归一：缺省/非法 → `zh`（契约：不得报错）"""
    return i18n.normalize_lang(lang) or DEFAULT_LANG


def _pick_lang(rec: dict, lang: str, fallback: str = "") -> str:
    if not rec:
        return fallback
    return _s(rec.get(lang) or rec.get(DEFAULT_LANG) or fallback)


# ---------- 三语词典（`qa_dict_i18n`，按 domain 索引，进程内缓存） ----------

_DICT_TTL = 300.0
_DICT = {"at": 0.0, "table": {}}


def _dict_table(cur=None) -> dict:
    """整表读入内存（148 行）→ `{domain: {code: {zh,en,ar}}}`。

    缓存 TTL 300 s；传入 cursor 时复用同一条连接，避免为一个字典再开连接。
    """
    now = time.time()
    if _DICT["table"] and (now - _DICT["at"]) < _DICT_TTL:
        return _DICT["table"]
    conn = getattr(cur, "connection", None)
    own = False
    if conn is None:
        conn = db.get_conn()
        own = True
    table: dict = {}
    try:
        c = db.dict_cursor(conn)
        c.execute("SELECT domain, code, zh, en, ar FROM qa_dict_i18n")
        for row in c.fetchall():
            dom = _s(row["domain"]).strip()
            code = _s(row["code"]).strip()
            if not dom or not code:
                continue
            table.setdefault(dom, {})[code] = {
                "zh": _s(row["zh"]), "en": _s(row["en"]), "ar": _s(row["ar"]),
            }
    except Exception:
        # 字典表缺失/权限不足时不影响主流程：全部走"回落原始值"
        table = _DICT["table"] or {}
    finally:
        if own:
            conn.close()
    _DICT["table"] = table
    _DICT["at"] = now
    return table


def refresh_dict() -> dict:
    """清缓存后重读（词典表更新后可即时生效，无需重启）"""
    _DICT["table"] = {}
    _DICT["at"] = 0.0
    return dict_meta(_dict_table())


def dict_meta(table: dict | None = None) -> dict:
    t = table if table is not None else _DICT["table"]
    return {"dict_version": i18n.DICT_VERSION, "domains": sorted(t.keys()),
            "domain_count": len(t), "entry_count": sum(len(v) for v in t.values()),
            "cached_at": _DICT["at"], "ttl_seconds": _DICT_TTL,
            "source": "public.qa_dict_i18n"}


def _t(cur, domain: str, code, lang: str) -> str:
    """`code` → 该语言展示名（**统一三语解析入口**）。

    规则：字典命中且该语言非空 → 用它；该语言缺列 → 回落 zh 列；
    字典未命中 → **回落数据库原始值**（`None`/空 → 空串）。绝不返回空串以外的臆造值。
    """
    raw = _s(code).strip()
    if not raw:
        return ""
    lg = _norm_lang(lang)
    rec = _dict_table(cur).get(domain, {}).get(raw)
    if rec:
        return _pick_lang(rec, lg, raw) or raw
    return raw


def _t_builtin(mapping: dict, code, lang: str) -> str:
    """内建三语表（`qa_dict_i18n` 无对应 domain 时兜底），未命中回落原始 code"""
    raw = _s(code).strip()
    if not raw:
        return ""
    return _pick_lang(mapping.get(raw, {}), _norm_lang(lang), raw) or raw


def _unit(cur, code, lang: str) -> str:
    return _t(cur, "unit", code, lang)


def _device_status_name(cur, code, lang: str) -> str:
    """设备状态展示名：先查词典 `status` 域，未命中用内建三语，最后回落原始 code"""
    raw = _s(code).strip()
    if not raw:
        return ""
    hit = _dict_table(cur).get("status", {}).get(raw)
    if hit:
        return _pick_lang(hit, _norm_lang(lang), raw) or raw
    return _t_builtin(DEVICE_STATUS_I18N, raw, lang)


def _td(cur, domain: str, code, lang: str, builtin: dict) -> str:
    """通用"词典优先 + 内建兜底"展示名解析。

    顺序：`qa_dict_i18n.<domain>.<code>` → 内建 `builtin[code]` → **原始值**。
    `zh` 列缺失时回落原始值，因此打开/关闭词典都不会改变缺省（zh）输出。
    """
    raw = _s(code).strip()
    if not raw:
        return ""
    if _norm_lang(lang) == DEFAULT_LANG and domain not in _dict_table(cur):
        return raw                       # 缺省中文：不必查（内建表 zh 列 == 原始值）
    hit = _dict_table(cur).get(domain, {}).get(raw)
    if hit:
        return _pick_lang(hit, _norm_lang(lang), raw) or raw
    return _t_builtin(builtin, raw, lang)


def _flow_operate_name(cur, operate_type, operate_name, lang: str) -> str:
    """工单流转动作名：先按 `operate_type` 码解析（口径稳定），再按名称兜底"""
    lang_n = _norm_lang(lang)
    if lang_n == DEFAULT_LANG:
        return _s(operate_name)
    key = _s(operate_type).strip()
    table = _dict_table(cur).get("flow_operate", {})
    if key and key in table:
        return _pick_lang(table[key], lang_n, _s(operate_name)) or _s(operate_name)
    if key and key in FLOW_OPERATE_I18N:
        return _pick_lang(FLOW_OPERATE_I18N[key], lang_n, _s(operate_name)) or _s(operate_name)
    return _t_builtin(FLOW_OPERATE_NAME_I18N, operate_name, lang_n)


def _telemetry_unit(cur, unit, lang: str) -> str:
    """遥测单位三语（`%` / `kWh` / `V` / `km/h` 这类本来就通行的单位原样返回）"""
    return _td(cur, "telemetry_unit", unit, lang, TELEMETRY_UNIT_I18N)


def _plan_spec(cur, spec, resource_name, lang: str) -> str:
    """方案资源 `spec` = 固定前缀 + 资源名（库内 440/440 成立）→ 按 lang 重组"""
    raw = _s(spec)
    lang_n = _norm_lang(lang)
    if not raw or lang_n == DEFAULT_LANG:
        return raw
    name = _s(resource_name)
    prefix = SPEC_PREFIX_I18N[DEFAULT_LANG]
    if name and raw.startswith(prefix):
        tail = raw[len(prefix):].strip()
        loc_tail = _td(cur, "resource_name", tail, lang_n, RESOURCE_NAME_I18N)
        return (SPEC_PREFIX_I18N.get(lang_n, "") + loc_tail).strip()
    return _td(cur, "spec", raw, lang_n, {})


def _alert_remark(remark, lang: str) -> str:
    """预警 `remark`：库内是模板句 → 按 lang 用结构化字段重新生成（不成句则原样返回）"""
    raw = _s(remark)
    lang_n = _norm_lang(lang)
    if not raw or lang_n == DEFAULT_LANG:
        return raw
    m = ALERT_REMARK_RE.match(raw)
    if not m:
        return raw
    tmpl = ALERT_REMARK_TPL.get(lang_n) or ALERT_REMARK_TPL[DEFAULT_LANG]
    return tmpl.format(m=int(m.group(1)), d=m.group(2), thr=m.group(3))


def _dist(rows, code_key: str, keys=None) -> dict:
    """分组计数 → `{code: count}`；给定 keys 时保证键恒存在（缺补 0）"""
    out = {k: 0 for k in keys} if keys else {}
    for r in rows:
        c = _s(r[code_key])
        out[c] = _i(r.get("n"))
    return out


# ============================== ① 路况评估 ==============================

_RC_COLS = ("segment_code, road_name, stake_start, stake_end, length_m, defect_count, "
            "defect_density, defect_count_score, pci_measured, pci_score, lcms_weighted, "
            "lcms_score, composite_score, composite_grade, severity, main_disease, model_version")


def _rc_filters(ph: str, tenant_code: str, road_name: str, grade: str):
    where, args = [f"tenant_code = {ph}"], [tenant_code]
    if road_name:
        where.append(f"road_name = {ph}")
        args.append(road_name)
    if grade:
        where.append(f"composite_grade = {ph}")
        args.append(grade)
    return " AND ".join(where), args


def road_condition(tenant_code: str, *, road_name="", grade="", lang="",
                   limit=DEFAULT_LIMIT, offset=0) -> dict:
    """三套路况评估列表：病害数量 / 实测 PCI / LCMS 12 病种综合 + 综合分与等级。"""
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where, args = _rc_filters(ph, tenant_code, road_name, grade)
        cur.execute(f"SELECT count(*) AS n FROM qa_road_condition WHERE {where}",
                    tuple(args))
        total = _i(cur.fetchone()["n"])
        cur.execute(
            f"""SELECT {_RC_COLS} FROM qa_road_condition WHERE {where}
                ORDER BY composite_score ASC, segment_code ASC
                LIMIT {ph} OFFSET {ph}""",
            tuple(args + [_lim(limit), _off(offset)]))
        rows = cur.fetchall()
        # 汇总一律由 SQL 算（不把 1020 行拉进 Python 再聚合）
        cur.execute(
            f"""SELECT composite_grade, count(*) AS n FROM qa_road_condition
                WHERE {where} GROUP BY composite_grade""", tuple(args))
        grades = _dist(cur.fetchall(), "composite_grade", GRADE_KEYS)
        cur.execute(
            f"""SELECT round(avg(pci_measured), 2) AS avg_pci,
                       round(avg(composite_score), 2) AS avg_composite,
                       coalesce(sum(defect_count), 0) AS defects,
                       round(avg(defect_density), 2) AS density
                FROM qa_road_condition WHERE {where}""", tuple(args))
        agg = cur.fetchone() or {}
        cur.execute(
            f"""SELECT max(model_version) AS mv FROM qa_road_condition WHERE {where}""",
            tuple(args))
        mv = _s((cur.fetchone() or {}).get("mv")) or "qc-v1.0"

        items = []
        for r in rows:
            grade_v = _s(r["composite_grade"])
            items.append({
                "segment_code": _s(r["segment_code"]),
                "road_name": _s(r["road_name"]),
                "stake_start": _s(r["stake_start"]),
                "stake_end": _s(r["stake_end"]),
                "length_m": _f(r["length_m"], 2),
                "defect_count": _i(r["defect_count"]),
                "defect_density": _f(r["defect_density"], 2),
                "defect_count_score": _f(r["defect_count_score"], 2),
                "pci_measured": _f(r["pci_measured"], 2),
                "pci_score": _f(r["pci_score"], 2),
                "lcms_weighted": _f(r["lcms_weighted"], 3),
                "lcms_score": _f(r["lcms_score"], 2),
                "composite_score": _f(r["composite_score"], 2),
                "composite_grade": grade_v,
                # 附加：字典无 grade 域，内建三语（契约断言的仍是上面的中文字面）
                "composite_grade_name": _t_builtin(GRADE_I18N, grade_v, lang),
                "severity": _i(r["severity"]),
                "main_disease": _s(r["main_disease"]),
                "main_disease_name": _t(cur, "disease", r["main_disease"], lang),
            })
        return {
            "total": total,
            "items": items,
            "summary": {
                "grade_dist": grades,
                "avg_pci": _f(agg.get("avg_pci"), 2),
                "avg_composite": _f(agg.get("avg_composite"), 2),
                "defect_total": _i(agg.get("defects")),
                "avg_defect_density": _f(agg.get("density"), 2),
            },
            "model_version": mv,
            "lang": _norm_lang(lang),
        }
    finally:
        conn.close()


# ============================== ②③ 养护历史 / 工单 ==============================

def _order_base(ph: str, tenant_code: str, order_no: str = ""):
    """工单主表 + 明细数 + 流转数（明细/流转用子查询聚合，避免行放大）"""
    where = [f"o.tenant_code = {ph}"]
    args = [tenant_code]
    if order_no:
        where.append(f"o.order_no = {ph}")
        args.append(order_no)
    sql = f"""
        SELECT o.order_no, o.order_type, o.source, o.road_name, o.segment_code,
               o.is_branch, o.stake_start, o.stake_end, o.length_m, o.defect_count,
               o.main_disease, o.plan_code, o.plan_name, o.plan_type, o.quantity,
               o.unit, o.amount, o.currency, o.status, o.priority, o.crew,
               o.org_name, o.plan_date, o.dispatch_time, o.finish_time,
               o.accept_time, o.pci_before, o.pci_after, o.pqi_before, o.pqi_after,
               o.data_source,
               coalesce(i.cnt, 0) AS item_count,
               coalesce(f.cnt, 0) AS flow_count,
               tc.disease_code AS plan_disease_code
        FROM qa_maintenance_order o
        LEFT JOIN (SELECT order_no, count(*) AS cnt FROM qa_maintenance_item
                   WHERE tenant_code = {ph} GROUP BY order_no) i ON i.order_no = o.order_no
        LEFT JOIN (SELECT order_no, count(*) AS cnt FROM qa_maintenance_flow
                   WHERE tenant_code = {ph} GROUP BY order_no) f ON f.order_no = o.order_no
        LEFT JOIN qa_treatment_catalog tc
               ON tc.plan_code = o.plan_code AND tc.tenant_code = o.tenant_code
        WHERE {" AND ".join(where)}
    """
    return sql, [tenant_code, tenant_code] + args


def _order_item(cur, r, lang: str) -> dict:
    return {
        "order_no": _s(r["order_no"]),
        "order_type": _s(r["order_type"]),
        "order_type_name": _t(cur, "order_type", r["order_type"], lang),
        "source": _s(r["source"]),
        "road_name": _s(r["road_name"]),
        "segment_code": _s(r["segment_code"]),
        "is_branch": bool(r["is_branch"]),
        "stake_start": _s(r["stake_start"]),
        "stake_end": _s(r["stake_end"]),
        "length_m": _f(r["length_m"], 2),
        "defect_count": _i(r["defect_count"]),
        "main_disease": _s(r["main_disease"]),
        "main_disease_name": _t(cur, "disease", r["main_disease"], lang),
        "plan_code": _s(r["plan_code"]),
        # 本查询（maintenance-history）里没有 disease_code 列，病种取 main_disease
        "plan_name": plan_name_i18n(r["plan_name"],
                                    r.get("plan_disease_code") or r.get("main_disease") or "",
                                    r["plan_type"], lang, cur),
        "plan_type": _s(r["plan_type"]),
        "plan_type_name": _t(cur, "plan_type", r["plan_type"], lang),
        "quantity": _f(r["quantity"], 3),
        "unit": _s(r["unit"]),
        "unit_name": _unit(cur, r["unit"], lang),
        "amount": _f(r["amount"], 2),
        "currency": _s(r["currency"]) or "QAR",
        "status": _s(r["status"]),
        "status_name": _t(cur, "status", r["status"], lang),
        "priority": _i(r["priority"]),
        "crew": _s(r["crew"]),
        "org_name": _s(r["org_name"]),
        "plan_date": _day(r["plan_date"]),
        "dispatch_time": _ts(r["dispatch_time"]),
        "finish_time": _ts(r["finish_time"]),
        "accept_time": _ts(r["accept_time"]),
        "pci_before": _f(r["pci_before"], 2),
        "pci_after": _f(r["pci_after"], 2),
        "pqi_before": _f(r["pqi_before"], 2),
        "pqi_after": _f(r["pqi_after"], 2),
        "item_count": _i(r["item_count"]),
        "flow_count": _i(r["flow_count"]),
    }


def maintenance_history(tenant_code: str, *, road_name="", order_type="", status="",
                        date_from="", date_to="", lang="", limit=DEFAULT_LIMIT,
                        offset=0) -> dict:
    """养护历史列表（病害修复 + 整体养护），支持类型/状态/路/时间（plan_date）过滤。"""
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql, args = _order_base(ph, tenant_code)
        extra = []
        if road_name:
            extra.append(f"o.road_name = {ph}")
            args.append(road_name)
        if order_type:
            extra.append(f"o.order_type = {ph}")
            args.append(order_type)
        if status:
            extra.append(f"o.status = {ph}")
            args.append(status)
        if date_from:
            extra.append(f"o.plan_date >= {ph}")
            args.append(date_from)
        if date_to:
            extra.append(f"o.plan_date <= {ph}")
            args.append(date_to)
        tail = (" AND " + " AND ".join(extra)) if extra else ""

        cur.execute(f"SELECT count(*) AS n FROM ({sql}{tail}) t", tuple(args))
        total = _i(cur.fetchone()["n"])
        cur.execute(
            f"SELECT t.* FROM ({sql}{tail}) t "
            f"ORDER BY t.plan_date DESC, t.order_no DESC LIMIT {ph} OFFSET {ph}",
            tuple(args + [_lim(limit), _off(offset)]))
        items = [_order_item(cur, r, lang) for r in cur.fetchall()]

        cur.execute(
            f"""SELECT order_type, count(*) AS n FROM ({sql}{tail}) t
                GROUP BY order_type ORDER BY n DESC""", tuple(args))
        type_rows = cur.fetchall()
        type_dist = {_s(r["order_type"]): _i(r["n"]) for r in type_rows}
        by_type = [{"order_type": _s(r["order_type"]),
                    "order_type_name": _t(cur, "order_type", r["order_type"], lang),
                    "count": _i(r["n"])} for r in type_rows]
        cur.execute(
            f"""SELECT status, count(*) AS n FROM ({sql}{tail}) t
                GROUP BY status ORDER BY n DESC""", tuple(args))
        status_dist = {_s(r["status"]): _i(r["n"]) for r in cur.fetchall()}
        cur.execute(f"SELECT coalesce(sum(amount), 0) AS amt FROM ({sql}{tail}) t",
                    tuple(args))
        total_amount = _f(cur.fetchone()["amt"], 2)

        return {
            "total": total,
            "items": items,
            "summary": {"type_dist": type_dist, "status_dist": status_dist,
                        "total_amount": total_amount, "by_type": by_type},
            "lang": _norm_lang(lang),
        }
    finally:
        conn.close()


def maintenance_order(tenant_code: str, *, order_no: str, lang="") -> dict:
    """单工单全景：流转 + 病害明细 + 造价（直接费=四类资源之和，间接费 18%）+ 四类资源。

    未知 `order_no` → `QANotFound`。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        sql, args = _order_base(ph, tenant_code, order_no)
        cur.execute(sql, tuple(args))
        row = cur.fetchone()
        if not row:
            raise QANotFound(f"工单不存在：{order_no}")
        order = _order_item(cur, row, lang)

        cur.execute(
            f"""SELECT seq, operate_type, operate_name, handler_type, handler_name,
                       handle_result, remark, operate_time
                FROM qa_maintenance_flow WHERE tenant_code = {ph} AND order_no = {ph}
                ORDER BY seq""", (tenant_code, order_no))
        flow = [{
            "seq": _i(r["seq"]),
            "operate_type": _i(r["operate_type"]),
            "operate_name": _flow_operate_name(cur, r["operate_type"], r["operate_name"], lang),
            "handler_type": _s(r["handler_type"]),
            "handler_name": _s(r["handler_name"]),
            "handle_result": None if r["handle_result"] is None else
                             _td(cur, "flow_result", r["handle_result"], lang,
                                 FLOW_RESULT_I18N),
            "remark": None if r["remark"] is None else
                      _td(cur, "flow_remark", r["remark"], lang, FLOW_REMARK_I18N),
            "operate_time": _ts(r["operate_time"]),
        } for r in cur.fetchall()]

        cur.execute(
            f"""SELECT defect_risk_id, defect_type, severity, segment_code, road_name,
                       stake, plan_code, method, quantity, unit, unit_cost, amount,
                       repaired_at, before_image, after_image
                FROM qa_maintenance_item WHERE tenant_code = {ph} AND order_no = {ph}
                ORDER BY id""", (tenant_code, order_no))
        items = []
        for r in cur.fetchall():
            items.append({
                "defect_risk_id": _s(r["defect_risk_id"]),
                "defect_type": _s(r["defect_type"]),
                "defect_type_name": _t(cur, "disease", r["defect_type"], lang),
                "severity": _s(r["severity"]),
                "severity_name": _t(cur, "severity", r["severity"], lang),
                "segment_code": _s(r["segment_code"]),
                "road_name": _s(r["road_name"]),
                "stake": _s(r["stake"]),
                "plan_code": _s(r["plan_code"]),
                "method": method_i18n(r["method"], lang),
                "quantity": _f(r["quantity"], 3),
                "unit": _s(r["unit"]),
                "unit_name": _unit(cur, r["unit"], lang),
                "unit_cost": _f(r["unit_cost"], 2),
                "amount": _f(r["amount"], 2),
                "repaired_at": _ts(r["repaired_at"]),
                "before_image": _s(r["before_image"]),
                "after_image": _s(r["after_image"]),
            })

        # ---- 资源：四类键**必须全部存在**（空类给 []，不得省略键）----
        resources = {k: [] for k in RESOURCE_TYPES}
        cur.execute(
            f"""SELECT resource_type, resource_name, unit, unit_rate, quantity, amount
                FROM qa_order_resource WHERE tenant_code = {ph} AND order_no = {ph}
                ORDER BY resource_type, id""", (tenant_code, order_no))
        for r in cur.fetchall():
            rt = _s(r["resource_type"])
            resources.setdefault(rt, []).append({
                "resource_name": _td(cur, "resource_name", r["resource_name"], lang,
                                     RESOURCE_NAME_I18N),
                "resource_name_zh": _s(r["resource_name"]),
                "spec": "",
                "unit": _s(r["unit"]),
                "unit_name": _unit(cur, r["unit"], lang),
                "unit_rate": _f(r["unit_rate"], 2),
                "quantity": _f(r["quantity"], 6),
                "amount": _f(r["amount"], 2),
            })
        # 分类金额直接由返回的资源行汇总（保证 direct_amount == Σ 四类金额，逐行可复算）
        cat = {k: _f(sum(line["amount"] for line in resources[k]), 2)
               for k in RESOURCE_TYPES}
        direct = _f(sum(cat.values()), 2)
        indirect = _f(direct * INDIRECT_RATE, 2)
        cost = {
            "direct_amount": direct,
            "indirect_amount": indirect,
            "total_amount": _f(direct * (1 + INDIRECT_RATE), 2),
            "material_amount": cat["material"],
            "machine_amount": cat["machine"],
            "labor_amount": cat["labor"],
            "tool_amount": cat["tool"],
            "indirect_rate": INDIRECT_RATE,
            "currency": order["currency"],
            "order_amount": order["amount"],
        }
        return {"order": order, "flow": flow, "items": items,
                "cost": cost, "resources": resources,
                "lang": _norm_lang(lang)}
    finally:
        conn.close()


# ============================== ④⑤ 方案资源 / 方案对比 ==============================

def plan_resources(tenant_code: str, *, plan_code: str, lang="") -> dict:
    """单方案（`qa_treatment_catalog` + `qa_plan_resource`）四类资源投入。

    口径：`unit_cost = Σ(qty_per_unit × unit_rate)`（阶段 4 由资源反算，逐条可复算）。
    未知 `plan_code` → `QANotFound`。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(
            f"""SELECT plan_code, plan_name, plan_type, disease_code, severity, method,
                       unit, unit_cost, durability_years, pci_gain, decay_per_year
                FROM qa_treatment_catalog WHERE tenant_code = {ph} AND plan_code = {ph}""",
            (tenant_code, plan_code))
        p = cur.fetchone()
        if not p:
            raise QANotFound(f"方案不存在：{plan_code}")

        resources = {k: [] for k in RESOURCE_TYPES}
        cur.execute(
            f"""SELECT resource_type, resource_name, spec, unit, unit_rate, qty_per_unit,
                       amount_per_unit, sort_order
                FROM qa_plan_resource WHERE tenant_code = {ph} AND plan_code = {ph}
                ORDER BY resource_type, sort_order, id""", (tenant_code, plan_code))
        for r in cur.fetchall():
            rt = _s(r["resource_type"])
            qty = _f(r["qty_per_unit"])
            rate = _f(r["unit_rate"])
            resources.setdefault(rt, []).append({
                "resource_name": _td(cur, "resource_name", r["resource_name"], lang,
                                     RESOURCE_NAME_I18N),
                "resource_name_zh": _s(r["resource_name"]),
                "spec": _plan_spec(cur, r["spec"], r["resource_name"], lang),
                "spec_zh": _s(r["spec"]),
                "unit": _s(r["unit"]),
                "unit_name": _unit(cur, r["unit"], lang),
                "unit_rate": rate,
                "qty_per_unit": qty,
                "amount_per_unit": _f(r["amount_per_unit"]),
                # 与 `/maintenance-order` 的资源字段名对齐（便于前端复用同一组件）
                "quantity": qty,
                "amount": _f(r["amount_per_unit"]),
                "sort_order": _i(r["sort_order"]),
            })

        cur.execute(
            f"""SELECT unit_cost, material_cost, machine_cost, labor_cost, tool_cost,
                       material_share, machine_share, labor_share, tool_share
                FROM qa_plan_cost WHERE tenant_code = {ph} AND plan_code = {ph}""",
            (tenant_code, plan_code))
        c = cur.fetchone() or {}
        res_sum = _f(sum(line["amount_per_unit"] for lst in resources.values() for line in lst), 4)
        return {
            "plan": {
                "plan_code": _s(p["plan_code"]),
                "plan_name": plan_name_i18n(p["plan_name"], p["disease_code"],
                                       p["plan_type"], lang, cur),
                "plan_type": _s(p["plan_type"]),
                "plan_type_name": _t(cur, "plan_type", p["plan_type"], lang),
                "disease_code": _s(p["disease_code"]),
                "disease_name": _t(cur, "disease", p["disease_code"], lang),
                "severity": _s(p["severity"]),
                "severity_name": _t(cur, "severity", p["severity"], lang) if p["severity"] else "",
                "method": method_i18n(p["method"], lang),
                "unit": _s(p["unit"]),
                "unit_name": _unit(cur, p["unit"], lang),
                "unit_cost": _f(p["unit_cost"], 4),
                "durability_years": _f(p["durability_years"], 1),
                "pci_gain": _f(p["pci_gain"], 1),
                "decay_per_year": _f(p["decay_per_year"], 2),
            },
            "resources": resources,
            "cost": {
                "material_amount": _f(c.get("material_cost"), 2),
                "machine_amount": _f(c.get("machine_cost"), 2),
                "labor_amount": _f(c.get("labor_cost"), 2),
                "tool_amount": _f(c.get("tool_cost"), 2),
                "unit_cost": _f(c.get("unit_cost") or p["unit_cost"], 4),
                "resource_sum": res_sum,
                "currency": "QAR",
            },
            "lang": _norm_lang(lang),
        }
    finally:
        conn.close()


def plan_cost(tenant_code: str, *, disease_code="", lang="") -> dict:
    """三型方案对比（经济型 / 性能型 / 长远型），30 条。"""
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"pc.tenant_code = {ph}"]
        args = [tenant_code]
        if disease_code:
            where.append(f"pc.disease_code = {ph}")
            args.append(disease_code)
        cur.execute(
            f"""SELECT pc.plan_code, pc.plan_type, pc.disease_code, pc.plan_unit,
                       pc.unit_cost, pc.durability_years, pc.pci_gain, pc.decay_per_year,
                       pc.material_share, pc.machine_share, pc.labor_share, pc.tool_share,
                       pc.resource_count, tc.plan_name, tc.method
                FROM qa_plan_cost pc
                LEFT JOIN qa_treatment_catalog tc
                       ON tc.plan_code = pc.plan_code AND tc.tenant_code = pc.tenant_code
                WHERE {" AND ".join(where)}
                ORDER BY pc.disease_code,
                         CASE pc.plan_type WHEN 'economic' THEN 1
                                           WHEN 'performance' THEN 2
                                           WHEN 'longterm' THEN 3 ELSE 4 END""",
            tuple(args))
        rows = cur.fetchall()
        items = [{
            "plan_code": _s(r["plan_code"]),
            "plan_name": plan_name_i18n(r["plan_name"], r["disease_code"],
                                       r["plan_type"], lang, cur),
            "plan_type": _s(r["plan_type"]),
            "plan_type_name": _t(cur, "plan_type", r["plan_type"], lang),
            "disease_code": _s(r["disease_code"]),
            "disease_name": _t(cur, "disease", r["disease_code"], lang),
            "method": method_i18n(r["method"], lang),
            "unit": _s(r["plan_unit"]),
            "unit_name": _unit(cur, r["plan_unit"], lang),
            "unit_cost": _f(r["unit_cost"], 2),
            "durability_years": _f(r["durability_years"], 1),
            "pci_gain": _f(r["pci_gain"], 1),
            "decay_per_year": _f(r["decay_per_year"], 2),
            "material_share": _f(r["material_share"], 4),
            "machine_share": _f(r["machine_share"], 4),
            "labor_share": _f(r["labor_share"], 4),
            "tool_share": _f(r["tool_share"], 4),
            "resource_count": _i(r["resource_count"]),
        } for r in rows]
        return {"total": len(items), "items": items, "lang": _norm_lang(lang)}
    finally:
        conn.close()


# ============================== ⑥ 设施盘点 ==============================

def facility_inventory(tenant_code: str, *, category="", sub_category="", road_name="",
                       lang="", limit=DEFAULT_LIMIT, offset=0) -> dict:
    """设施盘点（1296 条 Ashghal 资产）。分类/子类展示名走 `asset_category` 词典域。"""
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"tenant_code = {ph}"]
        args = [tenant_code]
        for col, val in (("category", category), ("sub_category", sub_category),
                         ("road_name", road_name)):
            if val:
                where.append(f"{col} = {ph}")
                args.append(val)
        w = " AND ".join(where)

        cur.execute(f"SELECT count(*) AS n FROM qa_asset WHERE {w}", tuple(args))
        total = _i(cur.fetchone()["n"])
        cur.execute(
            f"""SELECT asset_code, category, sub_category, name, road_name, stake,
                       longitude, latitude, defect_count, municipality, data_source
                FROM qa_asset WHERE {w}
                ORDER BY category, sub_category, asset_code
                LIMIT {ph} OFFSET {ph}""", tuple(args + [_lim(limit), _off(offset)]))
        items = [{
            "asset_code": _s(r["asset_code"]),
            "category": _s(r["category"]),
            "category_name": _t(cur, "asset_category", r["category"], lang),
            "sub_category": _s(r["sub_category"]),
            "sub_category_name": _t(cur, "asset_sub_category", r["sub_category"], lang),
            "name": _s(r["name"]),
            "road_name": _s(r["road_name"]),
            "stake": _s(r["stake"]),
            "longitude": _f(r["longitude"], 7),
            "latitude": _f(r["latitude"], 7),
            "defect_count": _i(r["defect_count"]),
            "municipality": _s(r["municipality"]),
            "data_source": _s(r["data_source"]),
        } for r in cur.fetchall()]

        cur.execute(f"""SELECT category, count(*) AS n FROM qa_asset WHERE {w}
                        GROUP BY category ORDER BY n DESC""", tuple(args))
        by_category = [{"category": _s(r["category"]),
                        "category_name": _t(cur, "asset_category", r["category"], lang),
                        "count": _i(r["n"])} for r in cur.fetchall()]
        cur.execute(f"""SELECT sub_category, count(*) AS n FROM qa_asset WHERE {w}
                        GROUP BY sub_category ORDER BY n DESC""", tuple(args))
        by_sub = [{"sub_category": _s(r["sub_category"]),
                   "sub_category_name": _t(cur, "asset_sub_category", r["sub_category"], lang),
                   "count": _i(r["n"])} for r in cur.fetchall()]
        cur.execute(f"""SELECT road_name, count(*) AS n, coalesce(sum(defect_count), 0) AS d
                        FROM qa_asset WHERE {w}
                        GROUP BY road_name ORDER BY n DESC LIMIT 50""", tuple(args))
        by_road = [{"road_name": _s(r["road_name"]), "count": _i(r["n"]),
                    "defect_count": _i(r["d"])} for r in cur.fetchall()]

        return {"total": total, "items": items,
                "summary": {"by_category": by_category, "by_sub_category": by_sub,
                            "by_road": by_road},
                "lang": _norm_lang(lang)}
    finally:
        conn.close()


# ============================== ⑦ 设施状态 ==============================

def facility_status(tenant_code: str, *, road_name="", status="", device_type="",
                    lang="", limit=DEFAULT_LIMIT, offset=0) -> dict:
    """设施状态监控：`qa_facility_status` 主表 + `qa_facility_device` 台账补充字段。

    `summary.status_dist` **四个键恒定存在**（normal/warning/fault/offline；库内无 offline 时补 0）。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"s.tenant_code = {ph}"]
        args = [tenant_code]
        if road_name:
            where.append(f"s.road_name = {ph}")
            args.append(road_name)
        if status:
            where.append(f"s.status = {ph}")
            args.append(status)
        if device_type:
            where.append(f"s.device_type = {ph}")
            args.append(device_type)
        w = " AND ".join(where)
        base = f"""
            FROM qa_facility_status s
            LEFT JOIN qa_facility_device d
                   ON d.device_code = s.device_code AND d.tenant_code = s.tenant_code
            WHERE {w}
        """
        cur.execute(f"SELECT count(*) AS n {base}", tuple(args))
        total = _i(cur.fetchone()["n"])
        cur.execute(
            f"""SELECT s.device_code, s.device_type, s.road_name, s.status,
                       s.open_defect_count, s.sla_breach_count, s.uptime_pct_30d,
                       s.mtbf_hours, s.last_event_time, s.last_heartbeat,
                       s.data_source AS status_source,
                       d.function_group, d.stake, d.provider, d.data_source,
                       d.municipality, d.longitude, d.latitude, d.stream_url
                {base}
                ORDER BY s.status DESC, s.device_code
                LIMIT {ph} OFFSET {ph}""", tuple(args + [_lim(limit), _off(offset)]))
        items = [{
            "device_code": _s(r["device_code"]),
            "device_type": _s(r["device_type"]),
            "device_type_name": _t(cur, "asset_sub_category", r["device_type"], lang),
            "function_group": _s(r["function_group"]),
            "road_name": _s(r["road_name"]),
            "stake": _s(r["stake"]),
            "status": _s(r["status"]),
            "status_name": _device_status_name(cur, r["status"], lang),
            "open_defect_count": _i(r["open_defect_count"]),
            "sla_breach_count": _i(r["sla_breach_count"]),
            "uptime_pct_30d": _f(r["uptime_pct_30d"], 2),
            "mtbf_hours": _f(r["mtbf_hours"], 1),
            "last_event_time": _ts(r["last_event_time"]),
            "last_heartbeat": _ts(r["last_heartbeat"]),
            "provider": _s(r["provider"]),
            "data_source": _s(r["data_source"]) or _s(r["status_source"]),
        } for r in cur.fetchall()]

        cur.execute(f"SELECT s.status, count(*) AS n {base} GROUP BY s.status ORDER BY n DESC",
                    tuple(args))
        status_dist = _dist(cur.fetchall(), "status", None)
        # 契约硬性要求：4 个键都存在
        status_dist = {k: _i(status_dist.get(k, 0)) for k in DEVICE_STATUS_KEYS} | {
            k: _i(v) for k, v in status_dist.items() if k not in DEVICE_STATUS_KEYS}
        cur.execute(f"SELECT s.device_type, count(*) AS n {base} "
                    f"GROUP BY s.device_type ORDER BY n DESC", tuple(args))
        by_type = [{"device_type": _s(r["device_type"]),
                    "device_type_name": _t(cur, "asset_sub_category", r["device_type"], lang),
                    "count": _i(r["n"])} for r in cur.fetchall()]
        return {"total": total, "items": items,
                "summary": {"status_dist": status_dist, "by_type": by_type},
                "lang": _norm_lang(lang)}
    finally:
        conn.close()


# ============================== ⑧ 特殊设施数据链接 ==============================

def _telemetry_anchor(cur, tenant_code: str, metric: str):
    """遥测最新时点（数据相对锚，避免依赖机器时钟与时区）"""
    ph = _ph()
    cur.execute(
        f"""SELECT max(ts) AS mx FROM qa_device_telemetry
            WHERE tenant_code = {ph} AND metric = {ph}""", (tenant_code, metric))
    row = cur.fetchone() or {}
    return row.get("mx")


def _telemetry_series(cur, tenant_code: str, metric: str, codes, points: int, lang=""):
    """每台设备最近 `points` 个点（按 ts 倒序取，返回时按时间升序）；单位按 lang 解析"""
    if not codes:
        return {}
    ph = _ph()
    marks = ",".join([ph] * len(codes))
    cur.execute(
        f"""SELECT device_code, ts, value, unit FROM (
                SELECT device_code, ts, value, unit,
                       row_number() OVER (PARTITION BY device_code ORDER BY ts DESC) AS rn
                FROM qa_device_telemetry
                WHERE tenant_code = {ph} AND metric = {ph} AND device_code IN ({marks})
            ) t WHERE t.rn <= {ph} ORDER BY t.device_code, t.ts""",
        tuple([tenant_code, metric] + list(codes) + [points]))
    out: dict = {}
    for r in cur.fetchall():
        out.setdefault(_s(r["device_code"]), []).append({
            "ts": _ts(r["ts"]), "value": _f(r["value"], 4),
            "unit": _telemetry_unit(cur, r["unit"], lang),
        })
    return out


def _telemetry_agg(cur, tenant_code: str, metric: str, codes, days: int):
    """近 `days` 天聚合（窗口以该指标最新时点为锚，数据相对而非机器时钟）"""
    if not codes:
        return {}
    anchor = _telemetry_anchor(cur, tenant_code, metric)
    if anchor is None:
        return {}
    if not isinstance(anchor, datetime):
        anchor = datetime.combine(anchor, datetime.min.time())
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=timezone.utc)
    since = anchor - timedelta(days=days)
    ph = _ph()
    marks = ",".join([ph] * len(codes))
    cur.execute(
        f"""SELECT device_code, sum(value) AS total, avg(value) AS average,
                   max(unit) AS unit, count(*) AS n
            FROM qa_device_telemetry
            WHERE tenant_code = {ph} AND metric = {ph} AND device_code IN ({marks})
              AND ts >= {ph}
            GROUP BY device_code""",
        tuple([tenant_code, metric] + list(codes) + [since]))
    return {_s(r["device_code"]): {
        "total": _f(r["total"], 4), "average": _f(r["average"], 4),
        "unit": _s(r["unit"]), "n": _i(r["n"]),
    } for r in cur.fetchall()}


def _link_summary(agg: dict, metric_name: str, mode: str, days: int, lang: str,
                  unit: str) -> str:
    val = agg.get("total") if mode == "sum" else agg.get("average")
    if val is None:
        return ""
    v = f"{_f(val, 2):g}"
    tmpl = _LINK_SUMMARY_TMPL.get(mode, _LINK_SUMMARY_TMPL["sum"])
    return _pick_lang(tmpl, _norm_lang(lang), tmpl[DEFAULT_LANG]).format(
        days=days, metric=metric_name, value=v, unit=unit or "").strip()


def facility_links(tenant_code: str, *, device_type="", lang="") -> dict:
    """9 类特殊设施的数据链接集合（车流 4 类 + 路灯 2 类 + 摄像机 2 类 + 车牌 1 类）。

    - 每类最多 20 个设备（契约）；
    - CCTV / PTZ 带 `stream_url`（No-Auth 静态图，来自 `qa_cctv_channel`）；
    - PTZ 带 `ptz_capable=true` 且 `preset_count>0`；
    - 车牌类带 `recent_plates`（**恰好 20 条**，按 `recognize_time` 倒序）。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        want = [g for g in LINK_GROUPS if not device_type or g["device_type"] == device_type]
        groups = []
        for spec in want:
            dt = spec["device_type"]
            cur.execute(
                f"""SELECT d.device_code, d.device_type, d.road_name, d.stake, d.status,
                           d.function_group, d.provider, d.stream_url,
                           s.status AS status_s, s.open_defect_count, s.uptime_pct_30d,
                           s.last_event_time
                    FROM qa_facility_device d
                    LEFT JOIN qa_facility_status s
                           ON s.device_code = d.device_code AND s.tenant_code = d.tenant_code
                    WHERE d.tenant_code = {ph} AND d.device_type = {ph}
                    ORDER BY d.device_code LIMIT {LINK_ITEMS_MAX}""", (tenant_code, dt))
            devs = cur.fetchall()
            codes = [_s(r["device_code"]) for r in devs]
            series = _telemetry_series(cur, tenant_code, spec["metric"], codes, 24, lang)
            aggs = _telemetry_agg(cur, tenant_code, spec["metric"], codes, spec["days"])

            # 摄像机/车牌类补充信息
            cams = {}
            if spec["group"] == "camera" and codes:
                marks = ",".join([ph] * len(codes))
                cur.execute(
                    f"""SELECT device_code, camera_type, stream_url, snapshot_url,
                               resolution, fps, ptz_capable, preset_count
                        FROM qa_cctv_channel
                        WHERE tenant_code = {ph} AND device_code IN ({marks})""",
                    tuple([tenant_code] + codes))
                for r in cur.fetchall():
                    cams[_s(r["device_code"])] = r

            metric_name = _t_builtin(METRIC_I18N, spec["metric"], lang)
            items = []
            for r in devs:
                code = _s(r["device_code"])
                a = aggs.get(code, {})
                unit = _s(a.get("unit")) or _s((series.get(code) or [{}])[0].get("unit"))
                st = _s(r["status_s"]) or _s(r["status"])
                it = {
                    "device_code": code,
                    "device_type": dt,
                    "device_type_name": _t(cur, "asset_sub_category", dt, lang),
                    "function_group": _s(r["function_group"]),
                    "road_name": _s(r["road_name"]),
                    "stake": _s(r["stake"]),
                    "status": st,
                    "status_name": _device_status_name(cur, st, lang),
                    "open_defect_count": _i(r["open_defect_count"]),
                    "uptime_pct_30d": _f(r["uptime_pct_30d"], 2),
                    "last_event_time": _ts(r["last_event_time"]),
                    "metric": spec["metric"],
                    "metric_name": metric_name,
                    "value": _f(a.get("total") if spec["agg"] == "sum" else a.get("average"), 4),
                    # 单位与 summary 都要三语：库里 `unit` 有「次/日」「辆/h」「比例」这类中文
                    "unit": _telemetry_unit(cur, unit, lang),
                    "unit_zh": unit,
                    "summary": _link_summary(a, metric_name, spec["agg"], spec["days"],
                                             lang, _telemetry_unit(cur, unit, lang)),
                    "series": series.get(code, []),
                    "provider": _td(cur, "provider", r["provider"], lang, PROVIDER_I18N),
                }
                if spec["group"] == "camera":
                    c = cams.get(code) or {}
                    it.update({
                        "camera_type": _s(c.get("camera_type")),
                        "stream_url": _s(c.get("stream_url")) or _s(r["stream_url"]),
                        "snapshot_url": _s(c.get("snapshot_url")),
                        "resolution": _s(c.get("resolution")),
                        "fps": _i(c.get("fps")),
                        "ptz_capable": bool(c.get("ptz_capable")),
                        "preset_count": _i(c.get("preset_count")),
                    })
                items.append(it)

            group_obj = {
                "device_type": dt,
                "device_type_name": _t(cur, "asset_sub_category", dt, lang),
                "group": spec["group"],
                "title": _t_builtin(GROUP_I18N, spec["title_key"], lang),
                "metric": spec["metric"],
                "metric_name": metric_name,
                "unit": (items[0]["unit"] if items else ""),
                "count": len(items),
                "items": items,
            }
            if spec["group"] == "camera":
                group_obj["stream_url"] = next(
                    (i["stream_url"] for i in items if i.get("stream_url")), "")
                group_obj["ptz_capable"] = any(i.get("ptz_capable") for i in items)
                group_obj["preset_count"] = max(
                    [i.get("preset_count", 0) for i in items] or [0])
            if spec["group"] == "plate":
                group_obj["recent_plates"] = _recent_plates(cur, tenant_code, dt, lang)
            groups.append(group_obj)

        return {"groups": groups, "total": len(groups), "lang": _norm_lang(lang)}
    finally:
        conn.close()


def _recent_plates(cur, tenant_code: str, device_type: str = "", lang: str = "",
                   device_code: str = "", limit: int = RECENT_PLATES_MAX) -> list:
    """车牌最近记录（默认**恰好 20 条**，按 `recognize_time` 倒序）。

    支持按 `device_type`（设施数据链接的车牌类）或 `device_code`（单设备详情）取数。
    """
    ph = _ph()
    where = [f"p.tenant_code = {ph}"]
    args = [tenant_code]
    if device_code:
        where.append(f"p.device_code = {ph}")
        args.append(device_code)
    elif device_type:
        where.append(f"d.device_type = {ph}")
        args.append(device_type)
    cur.execute(
        f"""SELECT p.device_code, p.plate, p.plate_country, p.vehicle_type, p.lane,
                   p.speed_kmh, p.confidence, p.image_url, p.recognize_time
            FROM qa_plate_record p
            JOIN qa_facility_device d
              ON d.device_code = p.device_code AND d.tenant_code = p.tenant_code
            WHERE {" AND ".join(where)}
            ORDER BY p.recognize_time DESC, p.id DESC
            LIMIT {_lim(limit, RECENT_PLATES_MAX, RECENT_PLATES_MAX)}""", tuple(args))
    return [{
        "device_code": _s(r["device_code"]),
        "plate": _s(r["plate"]),
        "plate_country": _s(r["plate_country"]),
        "vehicle_type": _s(r["vehicle_type"]),
        "lane": _i(r["lane"]),
        "speed_kmh": _f(r["speed_kmh"], 1),
        "confidence": _f(r["confidence"], 4),
        "image_url": _s(r["image_url"]),
        "recognize_time": _ts(r["recognize_time"]),
    } for r in cur.fetchall()]


# ============================== ⑨ 单设备详情 ==============================

#: 单设备遥测每个指标最多返回的点数（小时级 7 天），避免 720 点把响应撑大
DEVICE_TELEMETRY_MAX = 168


def facility_device(tenant_code: str, *, device_code: str, lang="") -> dict:
    """单设备台账 + 遥测序列（按指标分组）+ 事件 + 车牌。

    未知 `device_code` → `QANotFound`。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(
            f"""SELECT d.device_code, d.asset_code, d.device_type, d.function_group,
                       d.road_name, d.segment_code, d.stake, d.longitude, d.latitude,
                       d.municipality, d.provider, d.manufacturer, d.model,
                       d.install_date, d.ip_address, d.stream_url, d.status, d.remark,
                       d.last_heartbeat, d.data_source,
                       s.status AS status_s, s.open_defect_count, s.sla_breach_count,
                       s.uptime_pct_30d, s.mtbf_hours, s.last_event_time
                FROM qa_facility_device d
                LEFT JOIN qa_facility_status s
                       ON s.device_code = d.device_code AND s.tenant_code = d.tenant_code
                WHERE d.tenant_code = {ph} AND d.device_code = {ph}""",
            (tenant_code, device_code))
        d = cur.fetchone()
        if not d:
            raise QANotFound(f"设备不存在：{device_code}")
        st = _s(d["status_s"]) or _s(d["status"])
        device = {
            "device_code": _s(d["device_code"]),
            "asset_code": _s(d["asset_code"]),
            "device_type": _s(d["device_type"]),
            "device_type_name": _t(cur, "asset_sub_category", d["device_type"], lang),
            "function_group": _s(d["function_group"]),
            "road_name": _s(d["road_name"]),
            "segment_code": _s(d["segment_code"]),
            "stake": _s(d["stake"]),
            "longitude": _f(d["longitude"], 7),
            "latitude": _f(d["latitude"], 7),
            "municipality": _s(d["municipality"]),
            "provider": _td(cur, "provider", d["provider"], lang, PROVIDER_I18N),
            "manufacturer": _s(d["manufacturer"]),
            "model": _s(d["model"]),
            "install_date": _day(d["install_date"]),
            "ip_address": _s(d["ip_address"]),
            "stream_url": _s(d["stream_url"]),
            "status": st,
            "status_name": _device_status_name(cur, st, lang),
            "open_defect_count": _i(d["open_defect_count"]),
            "sla_breach_count": _i(d["sla_breach_count"]),
            "uptime_pct_30d": _f(d["uptime_pct_30d"], 2),
            "mtbf_hours": _f(d["mtbf_hours"], 1),
            "last_event_time": _ts(d["last_event_time"]),
            "last_heartbeat": _ts(d["last_heartbeat"]),
            "remark": _s(d["remark"]),
            "data_source": _s(d["data_source"]),
        }

        # 摄像机通道补充（stream_url / PTZ）
        cur.execute(
            f"""SELECT camera_type, stream_url, snapshot_url, resolution, fps,
                       ptz_capable, preset_count, channel_name
                FROM qa_cctv_channel WHERE tenant_code = {ph} AND device_code = {ph}""",
            (tenant_code, device_code))
        ch = cur.fetchone()
        if ch:
            device.update({
                "camera_type": _s(ch["camera_type"]),
                "channel_name": _s(ch["channel_name"]),
                "stream_url": _s(ch["stream_url"]) or device["stream_url"],
                "snapshot_url": _s(ch["snapshot_url"]),
                "resolution": _s(ch["resolution"]),
                "fps": _i(ch["fps"]),
                "ptz_capable": bool(ch["ptz_capable"]),
                "preset_count": _i(ch["preset_count"]),
            })

        cur.execute(
            f"""SELECT DISTINCT metric FROM qa_device_telemetry
                WHERE tenant_code = {ph} AND device_code = {ph} ORDER BY metric""",
            (tenant_code, device_code))
        metrics = [_s(r["metric"]) for r in cur.fetchall()]
        telemetry = {}
        for m in metrics:
            telemetry[m] = _telemetry_series(cur, tenant_code, m, [device_code],
                                             DEVICE_TELEMETRY_MAX, lang).get(device_code, [])

        cur.execute(
            f"""SELECT event_type, severity, event_time, detail, related_defect
                FROM qa_device_event WHERE tenant_code = {ph} AND device_code = {ph}
                ORDER BY event_time DESC LIMIT 100""", (tenant_code, device_code))
        events = [{
            "event_type": _s(r["event_type"]),
            # 字典表无 event_type 域 → 回落原始 code（非空）
            "event_type_name": _t(cur, "event_type", r["event_type"], lang),
            "severity": _s(r["severity"]),
            "event_time": _ts(r["event_time"]),
            "detail": _td(cur, "event_detail", r["detail"], lang, EVENT_DETAIL_I18N),
            "related_defect": _s(r["related_defect"]),
        } for r in cur.fetchall()]

        return {"device": device, "telemetry": telemetry, "events": events,
                "recent_plates": _recent_plates(cur, tenant_code,
                                                device_code=device_code, lang=lang),
                "lang": _norm_lang(lang)}
    finally:
        conn.close()


# ============================== ⑩ 成因 6 轴 ==============================

def _axis_weights(cur, tenant_code: str) -> dict:
    """轴权重：以库内 `weights_json->'weights'` 为准，缺则回落常量"""
    ph = _ph()
    cur.execute(
        f"""SELECT weights_json FROM qa_cause_feature
            WHERE tenant_code = {ph} AND weights_json IS NOT NULL
            ORDER BY id LIMIT 1""", (tenant_code,))
    row = cur.fetchone()
    w = (_json(row["weights_json"]) or {}).get("weights") if row else None
    if not isinstance(w, dict):
        return dict(DEFAULT_AXIS_WEIGHTS)
    out = {}
    for a in AXES:
        out[a] = _f(w.get(a), 4, DEFAULT_AXIS_WEIGHTS.get(a, 0.0))
    return out


def cause_features(tenant_code: str, *, segment_code="", road_name="", lang="",
                   limit=DEFAULT_LIMIT, offset=0) -> dict:
    """成因分析 6 轴（雷达图数据源）。

    `axes` **恰好 6 条、顺序固定**（traffic, climate, aging, construction, drainage, subgrade），
    且 `Σ contrib == cause_score / 100`（contrib 取自库内 `weights_json->'contrib'`，
    该字段就是 `cause_score` 的分解，阶段 5 已逐段校验；缺失时回落 `factor × weight`）。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        weights = _axis_weights(cur, tenant_code)
        where = [f"tenant_code = {ph}"]
        args = [tenant_code]
        if segment_code:
            where.append(f"segment_code = {ph}")
            args.append(segment_code)
        if road_name:
            where.append(f"road_name = {ph}")
            args.append(road_name)
        w = " AND ".join(where)
        cur.execute(f"SELECT count(*) AS n FROM qa_cause_feature WHERE {w}", tuple(args))
        total = _i(cur.fetchone()["n"])
        cur.execute(
            f"""SELECT segment_code, road_name, stake_start, pci_measured, defect_count,
                       cause_score, main_cause, raw_json, weights_json,
                       model_version, calibrated_to,
                       traffic_factor, climate_factor, aging_factor,
                       construction_factor, drainage_factor, subgrade_factor
                FROM qa_cause_feature WHERE {w}
                ORDER BY cause_score DESC, segment_code
                LIMIT {ph} OFFSET {ph}""", tuple(args + [_lim(limit), _off(offset)]))
        items = []
        for r in cur.fetchall():
            wj = _json(r["weights_json"]) or {}
            contribs = wj.get("contrib") if isinstance(wj.get("contrib"), dict) else {}
            axes = []
            for a in AXES:
                factor = _f(r.get(f"{a}_factor"), 4)
                weight = _f(weights.get(a), 4)
                c = contribs.get(a)
                contrib = _f(c, 4) if c is not None else _f(factor * weight, 4)
                axes.append({
                    "axis": a,
                    "axis_name": _t(cur, AXIS_DOMAIN, a, lang),
                    "factor": factor,
                    "weight": weight,
                    "contrib": contrib,
                })
            items.append({
                "segment_code": _s(r["segment_code"]),
                "road_name": _s(r["road_name"]),
                "stake_start": _s(r["stake_start"]),
                "pci_measured": _f(r["pci_measured"], 2),
                "defect_count": _i(r["defect_count"]),
                "cause_score": _f(r["cause_score"], 2),
                "main_cause": _s(r["main_cause"]),
                "main_cause_name": _t(cur, AXIS_DOMAIN, r["main_cause"], lang),
                "axes": axes,
                "raw": _json(r["raw_json"]) or {},
                "model_version": _s(r["model_version"]),
                "calibrated_to": _s(r["calibrated_to"]),
            })
        return {
            "total": total,
            "items": items,
            "axis_meta": [{"axis": a, "axis_name": _t(cur, AXIS_DOMAIN, a, lang),
                           "weight": _f(weights.get(a), 4)} for a in AXES],
            "lang": _norm_lang(lang),
        }
    finally:
        conn.close()


# ============================== ⑪ 6 类数据集 ==============================

def cause_datasets(tenant_code: str, *, road_name="", lang="") -> dict:
    """成因 6 类数据集概览：来源表 / 行数 / 时间窗 / 统计 / 样本（每类 5 行）。

    `name` 由 `cause_axis` 词典名 + 语言后缀模板拼出（不硬编码词条）。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        out = []
        for spec in DATASET_SPECS:
            table = spec["source"]
            where = [f"tenant_code = {ph}"]
            args = [tenant_code]
            if road_name and spec.get("road_filter"):
                where.append(f"{spec['road_filter']} = {ph}")
                args.append(road_name)
            w = " AND ".join(where)

            cur.execute(f"SELECT count(*) AS n FROM {table} WHERE {w}", tuple(args))
            rows_n = _i(cur.fetchone()["n"])

            window = {"from": None, "to": None}
            if spec["date_col"]:
                cur.execute(
                    f"""SELECT min({spec['date_col']}) AS a, max({spec['date_col']}) AS b
                        FROM {table} WHERE {w}""", tuple(args))
                wr = cur.fetchone() or {}
                window = {"from": _day(wr.get("a")) or None,
                          "to": _day(wr.get("b")) or None}

            stats = []
            for col, agg_fn in spec["stats"]:
                cur.execute(
                    f"""SELECT round(min({col})::numeric, 4) AS mn,
                               round(max({col})::numeric, 4) AS mx,
                               round(avg({col})::numeric, 4) AS av,
                               round(({agg_fn}({col}))::numeric, 4) AS v
                        FROM {table} WHERE {w}""", tuple(args))
                s = cur.fetchone() or {}
                stats.append({"key": col, "agg": agg_fn, "value": _f(s.get("v"), 4),
                              "min": _f(s.get("mn"), 4), "max": _f(s.get("mx"), 4),
                              "avg": _f(s.get("av"), 4)})

            cols = ", ".join(spec["samples"])
            cur.execute(
                f"""SELECT {cols} FROM {table} WHERE {w} ORDER BY id LIMIT 5""", tuple(args))
            samples = [{k: _plain(v) for k, v in dict(r).items()} for r in cur.fetchall()]
            # 样本里的层位描述是中文封闭词表 → 按 lang 解析（`layer_desc_zh` 保留原值）
            for s in samples:
                if s.get("layer_desc"):
                    s["layer_desc_zh"] = s["layer_desc"]
                    s["layer_desc"] = _td(cur, "layer_desc", s["layer_desc"], lang,
                                          LAYER_DESC_I18N)

            axis_name = _t(cur, AXIS_DOMAIN, spec["key"], lang)
            name = _pick_lang(_DATASET_NAME_TMPL, _norm_lang(lang),
                              _DATASET_NAME_TMPL[DEFAULT_LANG]).format(axis=axis_name)
            out.append({
                "key": spec["key"],
                "name": name,
                "axis_name": axis_name,
                "source": table,
                "rows": rows_n,
                "window": window,
                "stats": stats,
                "samples": samples,
            })
        return {"datasets": out, "total": len(out), "lang": _norm_lang(lang)}
    finally:
        conn.close()


# ============================== ⑫ 预测曲线 ==============================

def predict(tenant_code: str, *, segment_code="", road_name="", lang="",
            limit=DEFAULT_LIMIT, offset=0) -> dict:
    """4 情景 × 37 月（`qa_predict_index`，15 万行）预测曲线。

    分页口径：**按段分页**（锚点行 = `scenario='no_repair' AND month_offset=0`，
    恰好一段一行，走唯一索引），再只为当前页的段取全部曲线 → 单次最多 50×4×37 行。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"tenant_code = {ph}", f"scenario = {ph}", "month_offset = 0"]
        args = [tenant_code, "no_repair"]
        if segment_code:
            where.append(f"segment_code = {ph}")
            args.append(segment_code)
        if road_name:
            where.append(f"road_name = {ph}")
            args.append(road_name)
        w = " AND ".join(where)
        cur.execute(f"SELECT count(*) AS n FROM qa_predict_index WHERE {w}", tuple(args))
        total = _i(cur.fetchone()["n"])
        cur.execute(
            f"""SELECT segment_code, road_name, pci AS pci_now, treatment_indicated
                FROM qa_predict_index WHERE {w}
                ORDER BY segment_code LIMIT {ph} OFFSET {ph}""",
            tuple(args + [_lim(limit), _off(offset)]))
        anchors = cur.fetchall()
        codes = [_s(r["segment_code"]) for r in anchors]
        if not codes:
            return {"total": total, "items": [],
                    "scenarios": _scenario_meta(cur, lang), "lang": _norm_lang(lang)}

        # 桩号：同段号在 qa_road_condition 里唯一
        marks = ",".join([ph] * len(codes))
        cur.execute(
            f"""SELECT segment_code, stake_start, stake_end, road_name
                FROM qa_road_condition WHERE tenant_code = {ph}
                  AND segment_code IN ({marks})""", tuple([tenant_code] + codes))
        meta = {_s(r["segment_code"]): r for r in cur.fetchall()}

        marks = ",".join([ph] * len(codes))
        cur.execute(
            f"""SELECT segment_code, scenario, month_offset, predict_month, pci, rqi, pqi,
                       treatment_indicated
                FROM qa_predict_index
                WHERE tenant_code = {ph} AND segment_code IN ({marks})
                ORDER BY segment_code, scenario, month_offset""",
            tuple([tenant_code] + codes))
        series: dict = {}
        for r in cur.fetchall():
            sc = _s(r["scenario"])
            series.setdefault(_s(r["segment_code"]), {}).setdefault(sc, []).append({
                "month_offset": _i(r["month_offset"]),
                "predict_month": _day(r["predict_month"]),
                "pci": _f(r["pci"], 2),
                "rqi": _f(r["rqi"], 2),
                "pqi": _f(r["pqi"], 2),
            })

        items = []
        for a in anchors:
            code = _s(a["segment_code"])
            per = series.get(code, {})
            m = meta.get(code) or {}
            pci_at_36 = {}
            for sc in SCENARIOS:
                arr = per.get(sc) or []
                pci_at_36[sc] = _f(arr[-1]["pci"], 2) if arr else None
            items.append({
                "segment_code": code,
                "road_name": _s(a["road_name"]) or _s(m.get("road_name")),
                "stake_start": _s(m.get("stake_start")),
                "stake_end": _s(m.get("stake_end")),
                "pci_now": _f(a["pci_now"], 2),
                "treatment_indicated": bool(a["treatment_indicated"]),
                "series": {sc: per.get(sc, []) for sc in SCENARIOS},
                "pci_at_36": pci_at_36,
            })
        return {"total": total, "items": items,
                "scenarios": _scenario_meta(cur, lang), "lang": _norm_lang(lang)}
    finally:
        conn.close()


def _scenario_meta(cur, lang: str) -> list:
    out = []
    for sc in SCENARIOS:
        nm = _t(cur, SCENARIO_DOMAIN, sc, lang)
        out.append({"scenario": sc, "scenario_name": nm})
    return out


# ============================== ⑬ 预测预警 ==============================

def predict_alerts(tenant_code: str, *, road_name="", alert_level="", alert_type="",
                   lang="", limit=DEFAULT_LIMIT, offset=0) -> dict:
    """预测预警清单（713 条）：跌破阈值 / 快速劣化 + 推荐方案。"""
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"a.tenant_code = {ph}"]
        args = [tenant_code]
        if road_name:
            where.append(f"a.road_name = {ph}")
            args.append(road_name)
        if alert_level:
            where.append(f"a.alert_level = {ph}")
            args.append(alert_level)
        if alert_type:
            where.append(f"a.alert_type = {ph}")
            args.append(alert_type)
        w = " AND ".join(where)
        cur.execute(f"SELECT count(*) AS n FROM qa_predict_alert a WHERE {w}", tuple(args))
        total = _i(cur.fetchone()["n"])
        cur.execute(
            f"""SELECT a.segment_code, a.road_name, a.stake_start, a.alert_type,
                       a.alert_level, a.trigger_month, a.trigger_date, a.pci_at_trigger,
                       a.pci_now, a.recommended_plan, a.recommended_by, a.defect_count,
                       a.remark, a.model_version, a.data_source,
                       tc.plan_name AS recommended_plan_name,
                       tc.disease_code AS recommended_disease_code,
                       tc.plan_type AS recommended_plan_type
                FROM qa_predict_alert a
                LEFT JOIN qa_treatment_catalog tc
                       ON tc.plan_code = a.recommended_plan AND tc.tenant_code = a.tenant_code
                WHERE {w}
                ORDER BY CASE a.alert_level WHEN 'critical' THEN 1 WHEN 'high' THEN 2
                                            WHEN 'warn' THEN 3 ELSE 4 END,
                         a.trigger_month, a.segment_code
                LIMIT {ph} OFFSET {ph}""", tuple(args + [_lim(limit), _off(offset)]))
        items = [{
            "segment_code": _s(r["segment_code"]),
            "road_name": _s(r["road_name"]),
            "stake_start": _s(r["stake_start"]),
            "alert_type": _s(r["alert_type"]),
            "alert_type_name": _t(cur, "alert_type", r["alert_type"], lang),
            "alert_level": _s(r["alert_level"]),
            "trigger_month": _i(r["trigger_month"]),
            "trigger_date": _day(r["trigger_date"]),
            "pci_at_trigger": _f(r["pci_at_trigger"], 2),
            "pci_now": _f(r["pci_now"], 2),
            "recommended_plan": _s(r["recommended_plan"]),
            "recommended_plan_name": plan_name_i18n(
                r["recommended_plan_name"],
                r.get("recommended_disease_code") or "",
                r.get("recommended_plan_type") or "",
                lang, cur),
            "recommended_by": _i(r["recommended_by"]),
            "defect_count": _i(r["defect_count"]),
            "remark": _alert_remark(r["remark"], lang),
            "model_version": _s(r["model_version"]),
            "data_source": _s(r["data_source"]),
        } for r in cur.fetchall()]

        cur.execute(f"SELECT a.alert_level, count(*) AS n FROM qa_predict_alert a "
                    f"WHERE {w} GROUP BY a.alert_level ORDER BY n DESC", tuple(args))
        by_level = {_s(r["alert_level"]): _i(r["n"]) for r in cur.fetchall()}
        cur.execute(f"SELECT a.alert_type, count(*) AS n FROM qa_predict_alert a "
                    f"WHERE {w} GROUP BY a.alert_type ORDER BY n DESC", tuple(args))
        by_type_rows = cur.fetchall()
        by_type = {_s(r["alert_type"]): _i(r["n"]) for r in by_type_rows}
        type_names = [{"alert_type": _s(r["alert_type"]),
                       "alert_type_name": _t(cur, "alert_type", r["alert_type"], lang),
                       "count": _i(r["n"])} for r in by_type_rows]
        return {"total": total, "items": items,
                "summary": {"by_level": by_level, "by_type": by_type,
                            "by_type_name": type_names},
                "lang": _norm_lang(lang)}
    finally:
        conn.close()


# ============================== ⑭ 病害演化 ==============================

def disease_evolution(tenant_code: str, *, risk_id="", road_name="", lang="",
                      limit=DEFAULT_LIMIT, offset=0) -> dict:
    """未修复病害演化链（39 个病害 / 49 条边）。

    `risk_id` 给定但库内不存在 → `QANotFound`（契约：未知标识 404）。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"tenant_code = {ph}"]
        args = [tenant_code]
        if risk_id:
            where.append(f"defect_risk_id = {ph}")
            args.append(risk_id)
        if road_name:
            where.append(f"road_name = {ph}")
            args.append(road_name)
        w = " AND ".join(where)
        cur.execute(
            f"""SELECT count(DISTINCT defect_risk_id) AS n FROM qa_disease_evolution
                WHERE {w}""", tuple(args))
        total = _i(cur.fetchone()["n"])
        if risk_id and total == 0:
            raise QANotFound(f"病害不存在：{risk_id}")
        cur.execute(
            f"""SELECT defect_risk_id, min(segment_code) AS segment_code,
                       min(road_name) AS road_name, min(stake) AS stake,
                       min(severity) AS severity, min(model_version) AS model_version
                FROM qa_disease_evolution WHERE {w}
                GROUP BY defect_risk_id ORDER BY defect_risk_id
                LIMIT {ph} OFFSET {ph}""", tuple(args + [_lim(limit), _off(offset)]))
        heads = cur.fetchall()
        ids = [_s(r["defect_risk_id"]) for r in heads]
        chains: dict = {}
        if ids:
            marks = ",".join([ph] * len(ids))
            cur.execute(
                f"""SELECT defect_risk_id, seq, from_disease, to_disease, edge_type,
                           probability, expected_month, expected_date, trigger
                    FROM qa_disease_evolution
                    WHERE tenant_code = {ph} AND defect_risk_id IN ({marks})
                    ORDER BY defect_risk_id, seq""", tuple([tenant_code] + ids))
            for r in cur.fetchall():
                chains.setdefault(_s(r["defect_risk_id"]), []).append({
                    "seq": _i(r["seq"]),
                    "from_disease": _s(r["from_disease"]),
                    "from_disease_name": _t(cur, "disease", r["from_disease"], lang),
                    "to_disease": _s(r["to_disease"]),
                    "to_disease_name": _t(cur, "disease", r["to_disease"], lang),
                    "edge_type": _s(r["edge_type"]),
                    "edge_type_name": _t(cur, "edge_type", r["edge_type"], lang),
                    "probability": _f(r["probability"], 4),
                    "expected_month": _i(r["expected_month"]),
                    "expected_date": _day(r["expected_date"]),
                    "trigger": _td(cur, "trigger", r["trigger"], lang, TRIGGER_I18N),
                })
        items = []
        for h in heads:
            rid = _s(h["defect_risk_id"])
            chain = chains.get(rid, [])
            cur_dev = chain[0]["from_disease"] if chain else ""
            items.append({
                "defect_risk_id": rid,
                "segment_code": _s(h["segment_code"]),
                "road_name": _s(h["road_name"]),
                "stake": _s(h["stake"]),
                "severity": _s(h["severity"]),
                "severity_name": _t(cur, "severity", h["severity"], lang),
                "current_disease": cur_dev,
                "current_disease_name": _t(cur, "disease", cur_dev, lang),
                "model_version": _s(h["model_version"]),
                "chain": chain,
            })
        return {"total": total, "items": items, "lang": _norm_lang(lang)}
    finally:
        conn.close()


# ============================== ⑮ 路网层（地球屏） ==============================

def road_segments(tenant_code: str, *, road_name="", lang="", limit=2000) -> dict:
    """地球屏路网层：真几何（WGS84 `[lon, lat]` 折线）+ 路况。

    `coordinates` 直接由 `geom_geojson` 解析，**不返回 WKT**；支线（`is_branch=true`）也返回。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"s.tenant_code = {ph}"]
        args = [tenant_code]
        if road_name:
            where.append(f"s.road_name = {ph}")
            args.append(road_name)
        w = " AND ".join(where)
        cur.execute(f"SELECT count(*) AS n FROM qa_road_segment s WHERE {w}", tuple(args))
        total = _i(cur.fetchone()["n"])
        cur.execute(
            f"""SELECT s.segment_code, s.road_name, s.road_name_ar, s.road_name_en,
                       s.stake_start, s.stake_end, s.length_m, s.road_start_m, s.road_end_m,
                       s.is_branch, s.highway, s.width_m, s.survey_date, s.pci, s.iri,
                       s.rut, s.geom_geojson, s.centroid_lon, s.centroid_lat,
                       s.start_lon, s.start_lat, s.end_lon, s.end_lat,
                       s.mainline_len_m, s.data_source,
                       c.composite_score, c.composite_grade, c.defect_count
                FROM qa_road_segment s
                LEFT JOIN qa_road_condition c
                       ON c.segment_code = s.segment_code AND c.tenant_code = s.tenant_code
                WHERE {w}
                ORDER BY s.road_name, s.seq_in_road, s.segment_code
                LIMIT {_lim(limit, 2000, 5000)}""", tuple(args))
        items = []
        for r in cur.fetchall():
            gj = _json(r["geom_geojson"]) or {}
            coords = gj.get("coordinates") if isinstance(gj, dict) else None
            if not isinstance(coords, list):
                coords = []
            items.append({
                "segment_code": _s(r["segment_code"]),
                "road_name": _s(r["road_name"]),
                "road_name_ar": _s(r["road_name_ar"]),
                "road_name_en": _s(r["road_name_en"]),
                "stake_start": _s(r["stake_start"]),
                "stake_end": _s(r["stake_end"]),
                "length_m": _f(r["length_m"], 2),
                "road_start_m": _f(r["road_start_m"], 2),
                "road_end_m": _f(r["road_end_m"], 2),
                "is_branch": bool(r["is_branch"]),
                "highway": _s(r["highway"]),
                "width_m": _f(r["width_m"], 2),
                "survey_date": _day(r["survey_date"]),
                "pci": _f(r["pci"], 2),
                "iri": _f(r["iri"], 3),
                "rut": _f(r["rut"], 3),
                "composite_score": _f(r["composite_score"], 2),
                "composite_grade": _s(r["composite_grade"]),
                "composite_grade_name": _t_builtin(GRADE_I18N, r["composite_grade"], lang),
                "defect_count": _i(r["defect_count"]),
                # `[经度, 纬度]` 数组（WGS84），前端直接画
                "coordinates": [[_f(p[0], 7), _f(p[1], 7)] for p in coords
                                if isinstance(p, (list, tuple)) and len(p) >= 2],
                "centroid_lon": _f(r["centroid_lon"], 7),
                "centroid_lat": _f(r["centroid_lat"], 7),
                "start_lon": _f(r["start_lon"], 7),
                "start_lat": _f(r["start_lat"], 7),
                "end_lon": _f(r["end_lon"], 7),
                "end_lat": _f(r["end_lat"], 7),
                "data_source": _s(r["data_source"]),
            })

        cur.execute(
            f"""SELECT s.road_name, max(s.road_name_ar) AS road_name_ar,
                       count(*) AS n,
                       round(sum(s.length_m), 2) AS len_all,
                       round(sum(CASE WHEN s.is_branch THEN 0 ELSE s.length_m END), 2) AS len_main,
                       max(s.mainline_len_m) AS mainline_len_m,
                       round(avg(s.pci), 2) AS avg_pci,
                       coalesce(sum(c.defect_count), 0) AS defects
                FROM qa_road_segment s
                LEFT JOIN qa_road_condition c
                       ON c.segment_code = s.segment_code AND c.tenant_code = s.tenant_code
                WHERE {w}
                GROUP BY s.road_name ORDER BY n DESC""", tuple(args))
        roads = [{
            "road_name": _s(r["road_name"]),
            "road_name_ar": _s(r["road_name_ar"]),
            "segment_count": _i(r["n"]),
            "length_m": _f(r["len_all"], 2),
            "mainline_len_m": _f(r["mainline_len_m"] if r["mainline_len_m"] is not None
                                 else r["len_main"], 2),
            "avg_pci": _f(r["avg_pci"], 2),
            "defect_count": _i(r["defects"]),
        } for r in cur.fetchall()]

        return {"total": total, "items": items, "roads": roads, "lang": _norm_lang(lang)}
    finally:
        conn.close()


# ============================== ⑯ 设施点层（地球屏） ==============================

def facility_points(tenant_code: str, *, device_type="", lang="", limit=1000) -> dict:
    """地球屏设施/设备点层（438 台设备，含经纬度与状态）。"""
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"d.tenant_code = {ph}"]
        args = [tenant_code]
        if device_type:
            where.append(f"d.device_type = {ph}")
            args.append(device_type)
        w = " AND ".join(where)
        cur.execute(f"SELECT count(*) AS n FROM qa_facility_device d WHERE {w}", tuple(args))
        total = _i(cur.fetchone()["n"])
        cur.execute(
            f"""SELECT d.device_code, d.device_type, d.function_group, d.road_name,
                       d.stake, d.longitude, d.latitude, d.status, d.provider,
                       d.municipality, d.asset_code, d.data_source,
                       s.status AS status_s, s.open_defect_count
                FROM qa_facility_device d
                LEFT JOIN qa_facility_status s
                       ON s.device_code = d.device_code AND s.tenant_code = d.tenant_code
                WHERE {w}
                ORDER BY d.device_type, d.device_code
                LIMIT {_lim(limit, 1000, 5000)}""", tuple(args))
        items = []
        for r in cur.fetchall():
            st = _s(r["status_s"]) or _s(r["status"])
            items.append({
                "device_code": _s(r["device_code"]),
                "device_type": _s(r["device_type"]),
                "device_type_name": _t(cur, "asset_sub_category", r["device_type"], lang),
                "function_group": _s(r["function_group"]),
                "road_name": _s(r["road_name"]),
                "stake": _s(r["stake"]),
                "longitude": _f(r["longitude"], 7),
                "latitude": _f(r["latitude"], 7),
                "status": st,
                "status_name": _device_status_name(cur, st, lang),
                "open_defect_count": _i(r["open_defect_count"]),
                "provider": _td(cur, "provider", r["provider"], lang, PROVIDER_I18N),
                "municipality": _s(r["municipality"]),
                "asset_code": _s(r["asset_code"]),
                "data_source": _s(r["data_source"]),
            })
        return {"total": total, "items": items, "lang": _norm_lang(lang)}
    finally:
        conn.close()

# ===========================================================================
# P2 · 演示大屏专用接口（8 个）
#
# 面向独立路由 `/#/qatar` 的卡塔尔演示大屏（需求见 docs/卡塔尔演示大屏-需求分析.md）。
# 全部只读、全部支持 `?lang=zh|en|ar`。
# ===========================================================================

_STAKE_RE = re.compile(r"K(\d+)\+(\d+)")


def _stake_m(stake):
    """`K1+250` → 1250（米）；解析不出来返回 None。"""
    m = _STAKE_RE.search(str(stake or ""))
    return None if not m else int(m.group(1)) * 1000 + int(m.group(2))


def _sev_dist(rows, field="risk_level"):
    d = {"light": 0, "medium": 0, "severe": 0}
    for r in rows:
        lv = _i(r[field])
        d["light" if lv == 1 else "medium" if lv == 2 else "severe"] += 1
    return d


# --------------------------------------------------------------------------- 1
def dashboard(tenant_code: str, *, lang: str = "") -> dict:
    """一次拿全屏：stats + grades + 按路列表（减少首屏请求数）。"""
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)

        def one(sql, args=()):
            cur.execute(sql, args)
            return cur.fetchone() or {}

        st = {
            "roads": _i(one(f"SELECT count(DISTINCT road_name) AS n FROM qa_road_segment WHERE tenant_code = {ph}", (tenant_code,)).get("n")),
            "segments": _i(one(f"SELECT count(*) AS n FROM qa_road_segment WHERE tenant_code = {ph}", (tenant_code,)).get("n")),
            "defects": _i(one(f"SELECT count(*) AS n FROM patrol_risk_point WHERE tenant_code = {ph} AND src = 'ashghal_gpkg'", (tenant_code,)).get("n")),
            "manual": _i(one(f"SELECT count(*) AS n FROM qa_manual_inspection WHERE tenant_code = {ph}", (tenant_code,)).get("n")),
            "facilities": _i(one(f"SELECT count(*) AS n FROM qa_asset WHERE tenant_code = {ph}", (tenant_code,)).get("n")),
            "devices": _i(one(f"SELECT count(*) AS n FROM qa_facility_device WHERE tenant_code = {ph}", (tenant_code,)).get("n")),
            "special_devices": _i(one(f"SELECT count(*) AS n FROM qa_facility_device WHERE tenant_code = {ph} AND data_source = 'ashghal-gpkg'", (tenant_code,)).get("n")),
            "maintenance_orders": _i(one(f"SELECT count(*) AS n FROM qa_maintenance_order WHERE tenant_code = {ph}", (tenant_code,)).get("n")),
            "alerts": _i(one(f"SELECT count(*) AS n FROM qa_predict_alert WHERE tenant_code = {ph}", (tenant_code,)).get("n")),
            "track_frames": _i(one(f"SELECT count(*) AS n FROM qa_seg_track WHERE tenant_code = {ph}", (tenant_code,)).get("n")),
        }
        # ★ 长度一律用**几何实测**（62.91 km）。源 src_length_m 偏大 1.945 倍，只作对账。
        st["total_length_km"] = round(float(one(f"SELECT coalesce(sum(length_m),0) AS v FROM qa_road_segment WHERE tenant_code = {ph}", (tenant_code,)).get("v") or 0) / 1000.0, 2)
        st["src_length_km"] = round(float(one(f"SELECT coalesce(sum(src_length_m),0) AS v FROM qa_road_segment WHERE tenant_code = {ph}", (tenant_code,)).get("v") or 0) / 1000.0, 2)
        q = one(f"""SELECT round(avg(pci_measured)::numeric,2) AS pci,
                           round(avg(lcms_score)::numeric,2) AS lcms,
                           round(avg(defect_count_score)::numeric,2) AS cnt,
                           round(avg(composite_score)::numeric,2) AS fin
                      FROM qa_road_condition WHERE tenant_code = {ph}""", (tenant_code,))
        st["avg_pci"] = _f(q.get("pci"), 2)
        st["avg_lcms"] = _f(q.get("lcms"), 2)
        st["avg_count"] = _f(q.get("cnt"), 2)
        st["avg_final"] = _f(q.get("fin"), 2)
        lv = one(f"""SELECT count(*) FILTER (WHERE risk_level = 1) AS a,
                            count(*) FILTER (WHERE risk_level = 2) AS b,
                            count(*) FILTER (WHERE risk_level = 3) AS c,
                            count(*) FILTER (WHERE repair_state = 'pending') AS p,
                            count(*) FILTER (WHERE repair_state = 'repaired') AS r
                       FROM patrol_risk_point WHERE tenant_code = {ph} AND src = 'ashggal_gpkg'""".replace("ashggal_gpkg", "ashghal_gpkg"), (tenant_code,))
        st["slight"], st["moderate"], st["severe"] = _i(lv.get("a")), _i(lv.get("b")), _i(lv.get("c"))
        st["unrepaired"], st["repaired"] = _i(lv.get("p")), _i(lv.get("r"))

        cur.execute(f"""SELECT composite_grade AS g, count(*) AS n FROM qa_road_condition
                        WHERE tenant_code = {ph} GROUP BY 1""", (tenant_code,))
        grades = {_s(r["g"]): _i(r["n"]) for r in cur.fetchall()}
        return {"tenant_code": tenant_code, "lang": _norm_lang(lang), "stats": st,
                "grades": grades,
                "roads": road_list(tenant_code, granularity="road", lang=lang)["items"],
                "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    finally:
        conn.close()


# --------------------------------------------------------------------------- 2
def road_list(tenant_code: str, *, granularity="road", road_name="", lang="",
              limit=2000, offset=0) -> dict:
    """路段列表。`granularity=road` → 8 条路；`=segment` → 1,020 段。

    字段对齐需求第 11 行（路段名称/管理单位/长度/病害数量/PCI）+ 第 49–53 行三套打分。
    """
    ph = _ph()
    seg_mode = (granularity == "segment")
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"SELECT road_name, org_name FROM segment_org WHERE tenant_code = {ph}", (tenant_code,))
        org = {_s(r["road_name"]): _s(r["org_name"]) for r in cur.fetchall()}
        cur.execute(f"""SELECT road_name, min(municipality) AS m FROM qa_asset
                        WHERE tenant_code = {ph} AND municipality IS NOT NULL GROUP BY 1""", (tenant_code,))
        muni = {_s(r["road_name"]): _s(r["m"]) for r in cur.fetchall()}

        if not seg_mode:
            rw = f" AND s.road_name = {ph}" if road_name else ""
            cur.execute(f"""
                SELECT s.road_name, max(s.road_name_ar) AS ar, max(s.road_name_en) AS en,
                       count(*) AS seg_n, round(sum(s.length_m)::numeric,1) AS len_m,
                       round(avg(s.width_m)::numeric,2) AS width_m, max(s.lanes) AS lanes,
                       round(avg(s.centroid_lon)::numeric,6) AS lon,
                       round(avg(s.centroid_lat)::numeric,6) AS lat,
                       min(s.centroid_lon) AS x0, max(s.centroid_lon) AS x1,
                       min(s.centroid_lat) AS y0, max(s.centroid_lat) AS y1,
                       round(avg(c.pci_measured)::numeric,2) AS pci,
                       round(avg(c.defect_count_score)::numeric,2) AS sc,
                       round(avg(c.pci_score)::numeric,2) AS sp,
                       round(avg(c.lcms_score)::numeric,2) AS sl,
                       round(avg(c.composite_score)::numeric,2) AS sf,
                       sum(c.defect_count) AS def_n, max(s.mainline_len_m) AS ml,
                       min(s.survey_date) AS sd
                  FROM qa_road_segment s
                  LEFT JOIN qa_road_condition c
                         ON c.segment_code = s.segment_code AND c.tenant_code = s.tenant_code
                 WHERE s.tenant_code = {ph}{rw}
                 GROUP BY s.road_name ORDER BY s.road_name""",
                (tenant_code, road_name) if road_name else (tenant_code,))
            base = cur.fetchall()
            cur.execute(f"""
                SELECT s.road_name, count(*) AS n,
                       count(*) FILTER (WHERE p.repair_state = 'pending') AS unrep,
                       count(*) FILTER (WHERE p.risk_level = 1) AS l1,
                       count(*) FILTER (WHERE p.risk_level = 2) AS l2,
                       count(*) FILTER (WHERE p.risk_level = 3) AS l3
                  FROM patrol_risk_point p
                  JOIN qa_road_segment s
                    ON s.segment_code = p.segment_code AND s.tenant_code = p.tenant_code
                 WHERE p.tenant_code = {ph} GROUP BY s.road_name""", (tenant_code,))
            stat = {_s(r["road_name"]): r for r in cur.fetchall()}
            # 人工巡检数（`qa_manual_inspection` 339 条，按规范路名聚合）。
            # 演示大屏左栏「道路列表」要把「人工巡检 N」与 AI 病害数并列显示。
            cur.execute(f"""SELECT road_name, count(*) AS n FROM qa_manual_inspection
                            WHERE tenant_code = {ph} GROUP BY 1""", (tenant_code,))
            manual = {_s(r["road_name"]): _i(r["n"]) for r in cur.fetchall()}
            # 交通量（交通疏导口径）：`qa_traffic_daily.aadt` 按路求均值。
            # ★ 别用"最新一天"：实测 8 条路各有 30 天，均值才代表该路常态负荷。
            cur.execute(f"""SELECT road_name, round(avg(aadt)::numeric, 0) AS a
                            FROM qa_traffic_daily WHERE tenant_code = {ph}
                           GROUP BY 1""", (tenant_code,))
            road_aadt = {_s(r["road_name"]): _i(r["a"]) for r in cur.fetchall()}
            cur.execute(f"""
                SELECT p.road_name, round(avg(p.pqi)::numeric,2) AS pqi,
                       round(avg(p.rqi)::numeric,2) AS rqi
                  FROM pavement_quality p
                 WHERE p.tenant_code = {ph}
                   AND p.assess_date = (SELECT max(assess_date) FROM pavement_quality
                                         WHERE tenant_code = {ph})
                 GROUP BY p.road_name""", (tenant_code, tenant_code))
            pq = {_s(r["road_name"]): r for r in cur.fetchall()}

            items = []
            for r in base:
                rn = _s(r["road_name"])
                sr = stat.get(rn) or {}
                p = pq.get(rn) or {}
                items.append({
                    "road_name": rn, "road_name_zh": "", "road_name_en": _s(r["en"]),
                    "road_name_ar": _s(r["ar"]),
                    "org_name": org.get(rn, ""), "municipality": muni.get(rn, ""),
                    "segment_count": _i(r["seg_n"]),
                    "length_m": _f(r["len_m"], 2),
                    "length_km": round(_f(r["len_m"], 2) / 1000.0, 2),
                    "width_m": _f(r["width_m"], 2), "lanes": _i(r["lanes"]),
                    "mainline_len_m": _f(r["ml"], 2), "survey_date": str(r["sd"] or ""),
                    "defect_count": _i(r["def_n"]),
                    # 人工巡检数（qa_manual_inspection，按路聚合）；演示大屏左栏要它
                    "manual_count": manual.get(rn, 0),
                    # 交通疏导口径的取数（AADT 越高越需要疏导）
                    "aadt": road_aadt.get(rn, 0),
                    "unrepaired_count": _i(sr.get("unrep")),
                    "repaired_count": _i(r["def_n"]) - _i(sr.get("unrep")),
                    "severity_dist": {"light": _i(sr.get("l1")), "medium": _i(sr.get("l2")),
                                      "severe": _i(sr.get("l3"))},
                    "pci": _f(r["pci"], 2), "pqi": _f(p.get("pqi"), 2), "rqi": _f(p.get("rqi"), 2),
                    "score_count": _f(r["sc"], 2), "score_pci": _f(r["sp"], 2),
                    "score_lcms": _f(r["sl"], 2), "score_final": _f(r["sf"], 2),
                    "centroid_lon": _f(r["lon"], 6), "centroid_lat": _f(r["lat"], 6),
                    "bbox": [_f(r["x0"], 6), _f(r["y0"], 6), _f(r["x1"], 6), _f(r["y1"], 6)],
                })
            return {"tenant_code": tenant_code, "lang": _norm_lang(lang),
                    "granularity": "road", "total": len(items), "count": len(items),
                    "items": items}

        rw = f" AND s.road_name = {ph}" if road_name else ""
        cur.execute(f"SELECT count(*) AS n FROM qa_road_segment s WHERE s.tenant_code = {ph}{rw}",
                    (tenant_code, road_name) if road_name else (tenant_code,))
        total = _i(cur.fetchone()["n"])
        cur.execute(f"""
            SELECT s.segment_code, s.road_name, s.road_name_ar, s.road_name_en,
                   s.stake_start, s.stake_end, s.length_m, s.width_m, s.lanes, s.highway,
                   s.road_start_m, s.road_end_m, s.is_branch, s.survey_date, s.pci, s.iri, s.rut,
                   s.centroid_lon, s.centroid_lat, s.mainline_len_m,
                   c.defect_count, c.pci_measured, c.defect_count_score, c.pci_score,
                   c.lcms_score, c.composite_score, c.composite_grade, c.severity
              FROM qa_road_segment s
              LEFT JOIN qa_road_condition c
                     ON c.segment_code = s.segment_code AND c.tenant_code = s.tenant_code
             WHERE s.tenant_code = {ph}{rw}
             ORDER BY s.road_name, s.seq_in_road
             LIMIT {_lim(limit, 2000, 5000)} OFFSET {int(offset or 0)}""",
            (tenant_code, road_name) if road_name else (tenant_code,))
        items = [{
            "segment_code": _s(r["segment_code"]), "road_name": _s(r["road_name"]),
            "road_name_zh": "", "road_name_en": _s(r["road_name_en"]),
            "road_name_ar": _s(r["road_name_ar"]),
            "org_name": org.get(_s(r["road_name"]), ""),
            "municipality": muni.get(_s(r["road_name"]), ""),
            "stake_start": _s(r["stake_start"]), "stake_end": _s(r["stake_end"]),
            "length_m": _f(r["length_m"], 2), "width_m": _f(r["width_m"], 2),
            "lanes": _i(r["lanes"]), "highway": _s(r["highway"]),
            "is_branch": bool(r["is_branch"]), "survey_date": str(r["survey_date"] or ""),
            "road_start_m": _f(r["road_start_m"], 2), "road_end_m": _f(r["road_end_m"], 2),
            "mainline_len_m": _f(r["mainline_len_m"], 2),
            "pci": _f(r["pci"], 2), "iri": _f(r["iri"], 3), "rut": _f(r["rut"], 3),
            "centroid_lon": _f(r["centroid_lon"], 6), "centroid_lat": _f(r["centroid_lat"], 6),
            "defect_count": _i(r["defect_count"]), "unrepaired_count": 0,
            "score_count": _f(r["defect_count_score"], 2), "score_pci": _f(r["pci_score"], 2),
            "score_lcms": _f(r["lcms_score"], 2), "score_final": _f(r["composite_score"], 2),
            "composite_grade": _s(r["composite_grade"]), "severity": _i(r["severity"]),
            "severity_dist": None, "bbox": None,
        } for r in cur.fetchall()]
        return {"tenant_code": tenant_code, "lang": _norm_lang(lang),
                "granularity": "segment", "total": total, "count": len(items), "items": items}
    finally:
        conn.close()


# --------------------------------------------------------------------------- 3
def _radar(cur, disease_key, segment_code, tenant_code, ph):
    """病害成因雷达：优先用参考站点内容（按 `children_risk_type` 匹配），否则用段级 6 轴因子兜底。"""
    rad, src = None, "dmp.vanstk.com"
    if disease_key:
        cur.execute(f"""SELECT radar_json, cause_zh, cause_en, cause_ar FROM qa_ref_cause
                        WHERE tenant_code = {ph} AND disease_code = {ph}""",
                    (tenant_code, disease_key))
        r = cur.fetchone()
        if r:
            rad = _json(r["radar_json"]) or []
            text = {"zh": _s(r["cause_zh"]), "en": _s(r["cause_en"]), "ar": _s(r["cause_ar"])}
        else:
            text = {}
    else:
        text = {}
    if not rad and segment_code:
        cur.execute(f"""SELECT traffic_factor, climate_factor, aging_factor, construction_factor,
                               drainage_factor, subgrade_factor FROM qa_cause_feature
                        WHERE tenant_code = {ph} AND segment_code = {ph}""",
                    (tenant_code, segment_code))
        f = cur.fetchone()
        if f:
            rad = [round(_f(f[k], 4), 4) for k in
                   ("traffic_factor", "climate_factor", "aging_factor", "construction_factor",
                    "drainage_factor", "subgrade_factor")]
            src = "derived"
    cur.execute(f"""SELECT code, zh, en, ar, sort_order FROM qa_ref_dict
                    WHERE tenant_code = {ph} AND domain = 'cause_dim' ORDER BY sort_order""",
                (tenant_code,))
    dims = cur.fetchall()
    return rad or [], text, dims, src


def _confidence(rad, risk_id, factor_names):
    """置信度条形图：参考站点未给 → 由雷达值 + risk_id 确定性生成（同一病害每次一致）。"""
    seed = sum(ord(c) for c in str(risk_id or "x"))
    out = []
    for i, v in enumerate(rad):
        base = _f(v, 4)
        jitter = ((seed * (i + 3)) % 17) / 100.0
        val = min(1.0, max(0.05, base * 0.75 + 0.2 + jitter * 0.6))
        out.append({"key": factor_names[i] if i < len(factor_names) else f"dim{i}",
                    "value": round(val, 4), "weight": round(_f(v, 4), 4)})
    out.sort(key=lambda x: -x["value"])
    return out


def defect_detail(tenant_code: str, *, risk_id: str, lang="") -> dict:
    """病害详情一屏：字段 + 图片 + 雷达 + 置信度 + 文字成因 + 三型方案 + 1 年演化 + 病害演化。"""
    ph = _ph()
    lg = _norm_lang(lang)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"""SELECT p.*, COALESCE(c.composite_score, 0) AS comp,
                               COALESCE(c.pci_measured, 0) AS seg_pci
                          FROM patrol_risk_point p
                          LEFT JOIN qa_road_condition c
                                 ON c.segment_code = p.segment_code AND c.tenant_code = p.tenant_code
                         WHERE p.tenant_code = {ph} AND p.risk_id = {ph} AND p.src = 'ashghal_gpkg'""",
                    (tenant_code, risk_id))
        r = cur.fetchone()
        if not r:
            raise QANotFound(f"病害不存在：{risk_id}")
        dcode = _s(r["risk_type"]).replace("qa-", "") or "unclassified"
        seg = _s(r["segment_code"])
        rad, ctext, dims, rsrc = _radar(cur, _s(r["children_risk_type"]), seg, tenant_code, ph)
        dim_names = [(_s(d["code"]), d) for d in dims]

        confidence = _confidence(rad, risk_id, [k for k, _ in dim_names])

        # 三型方案（该病种）
        cur.execute(f"""SELECT plan_code, plan_type, plan_name, unit, unit_cost,
                               durability_years, pci_gain, decay_per_year, method
                          FROM qa_treatment_catalog
                         WHERE tenant_code = {ph} AND disease_code = {ph}
                         ORDER BY unit_cost""", (tenant_code, dcode))
        plans = [{
            "plan_code": _s(p["plan_code"]), "plan_type": _s(p["plan_type"]),
            "plan_type_name": _t(cur, "plan_type", p["plan_type"], lg),
            "plan_name": _s(p["plan_name"]), "unit": _s(p["unit"]),
            "unit_cost": _f(p["unit_cost"], 2),
            "durability_years": _f(p["durability_years"], 1),
            "pci_gain": _f(p["pci_gain"], 1), "method": _s(p["method"]),
            "amount": round(_f(p["unit_cost"], 2) * 6.0, 2),   # 单点病害按 6 m² 估
        } for p in cur.fetchall()]

        # 未来 1 年演化（4 情景，month_offset 0..12）
        ev = {}
        if seg:
            cur.execute(f"""SELECT scenario, month_offset, pci FROM qa_predict_index
                            WHERE tenant_code = {ph} AND segment_code = {ph} AND month_offset <= 12
                            ORDER BY scenario, month_offset""", (tenant_code, seg))
            for x in cur.fetchall():
                ev.setdefault(_s(x["scenario"]), []).append(_f(x["pci"], 2))

        # 未修复病害演化链
        cur.execute(f"""SELECT seq, from_disease, to_disease, edge_type, probability,
                               expected_month, expected_date, trigger
                          FROM qa_disease_evolution WHERE tenant_code = {ph} AND defect_risk_id = {ph}
                         ORDER BY seq""", (tenant_code, risk_id))
        chain = [{
            "seq": _i(x["seq"]), "from_disease": _s(x["from_disease"]),
            "from_disease_name": _t(cur, "disease", x["from_disease"], lg),
            "to_disease": _s(x["to_disease"]),
            "to_disease_name": _t(cur, "disease", x["to_disease"], lg),
            "edge_type": _s(x["edge_type"]),
            "edge_type_name": _t(cur, "edge_type", x["edge_type"], lg),
            "probability": _f(x["probability"], 4),
            "expected_month": _i(x["expected_month"]),
            "expected_date": str(x["expected_date"] or ""),
            "trigger": _s(x["trigger"]),
        } for x in cur.fetchall()]

        return {
            "tenant_code": tenant_code, "lang": lg,
            "defect": {
                "risk_id": _s(r["risk_id"]), "segment_code": seg,
                "road_name": _s(r["road_name"]), "stake": _s(r["stake"]),
                "longitude": _f(r["longitude"], 6), "latitude": _f(r["latitude"], 6),
                "disease_code": dcode,
                "disease_name": _t(cur, "disease", _s(r["children_risk_type"]) or dcode, lg),
                "risk_level": _i(r["risk_level"]),
                "severity": _s(r["severity_label"]),
                "severity_name": _t(cur, "severity", r["severity_label"], lg),
                "status": _s(r["repair_state"] or "pending"),
                "status_name": _t(cur, "status", "open" if _s(r["repair_state"]) == "pending" else "repaired", lg),
                "risk_time": str(r["risk_time"] or ""),
                "dispose_type": _s(r["dispose_type"]),
                "image_url": _s(r["image_url"]),
                "dist_m": _f(r["dist_m"], 3),
            },
            "image": _s(r["image_url"]),
            "radar": {
                # 维度名走 qa_ref_dict(domain='cause_dim') 的三语解析（不是 'cause_axis'）
                "dims": [{"key": _s(d["code"]),
                          "name": _t(cur, "cause_dim", _s(d["code"]), lg) or _s(d["zh"])}
                         for _, d in dim_names],
                "values": [_f(v, 4) for v in rad],
                "source": rsrc,
            },
            "confidence": confidence,
            "cause_text": ctext.get(lg) or ctext.get("zh") or "",
            "plans": plans,
            "evolution": {"months": list(range(0, 13)), "series": ev},
            "disease_evolution": chain,
        }
    finally:
        conn.close()


# --------------------------------------------------------------------------- 5
def segment_trend(tenant_code: str, *, segment_code="", road_name="", months=12, lang="") -> dict:
    """历史病害 × 温度/降雨/交通量（同一时间轴）。"""
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        rn = road_name
        if not rn and segment_code:
            cur.execute(f"SELECT road_name FROM qa_road_segment WHERE tenant_code = {ph} AND segment_code = {ph}",
                        (tenant_code, segment_code))
            row = cur.fetchone()
            rn = _s(row["road_name"]) if row else ""
        n = max(6, min(60, _i(months, 12)))

        # 病害按月计数（可选按段/按路过滤）
        dw, dargs = "", [tenant_code]
        if segment_code:
            dw = f" AND segment_code = {ph}"
            dargs.append(segment_code)
        elif rn:
            dw = f" AND road_name = {ph}"
            dargs.append(rn)
        cur.execute(f"""SELECT to_char(date_trunc('month', risk_time), 'YYYY-MM') AS ym,
                               count(*) AS n
                          FROM patrol_risk_point
                         WHERE tenant_code = {ph} AND src = 'ashghal_gpkg' AND risk_time IS NOT NULL{dw}
                         GROUP BY 1 ORDER BY 1""", tuple(dargs))
        defmap = {_s(x["ym"]): _i(x["n"]) for x in cur.fetchall()}

        cur.execute(f"""SELECT to_char(day, 'YYYY-MM') AS ym, round(avg(tmax)::numeric,1) AS tmax,
                               round(avg(tmin)::numeric,1) AS tmin, round(sum(rainfall_mm)::numeric,1) AS rain
                          FROM qa_climate_daily WHERE tenant_code = {ph}
                         GROUP BY 1 ORDER BY 1 DESC LIMIT {n}""", (tenant_code,))
        cli = {_s(x["ym"]): x for x in cur.fetchall()}

        cur.execute(f"""SELECT to_char(day, 'YYYY-MM') AS ym, round(avg(aadt)::numeric,0) AS aadt
                          FROM qa_traffic_daily WHERE tenant_code = {ph}
                           {"AND road_name = " + ph if rn else ""}
                         GROUP BY 1 ORDER BY 1 DESC LIMIT {n}""",
                    (tenant_code, rn) if rn else (tenant_code,))
        tra = {_s(x["ym"]): _i(x["aadt"]) for x in cur.fetchall()}

        axis = sorted(set(cli) | set(tra))[-n:]
        return {
            "tenant_code": tenant_code, "lang": _norm_lang(lang),
            "segment_code": segment_code, "road_name": rn, "months": len(axis),
            "axis": [{"ym": m} for m in axis],
            "defect": [defmap.get(m, 0) for m in axis],
            "tmax": [_f((cli.get(m) or {}).get("tmax"), 1) for m in axis],
            "tmin": [_f((cli.get(m) or {}).get("tmin"), 1) for m in axis],
            "rain": [_f((cli.get(m) or {}).get("rain"), 1) for m in axis],
            "traffic": [tra.get(m, 0) for m in axis],
        }
    finally:
        conn.close()


# --------------------------------------------------------------------------- 6
def slice_plans(tenant_code: str, *, road_name="", lang="", limit=500, offset=0) -> dict:
    """路段级养护方案，**按百米桩切分**（需求第 11 行）。

    列表仅展示：路段名称 / 桩号范围 / 养护方案名称 / 维修金额。
    """
    ph = _ph()
    lg = _norm_lang(lang)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"""SELECT road_name, count(*) AS n FROM qa_road_segment
                        WHERE tenant_code = {ph} {"AND road_name = " + ph if road_name else ""}
                        GROUP BY 1 ORDER BY 1""",
                    (tenant_code, road_name) if road_name else (tenant_code,))
        roads = cur.fetchall()

        cur.execute(f"""SELECT s.segment_code, s.road_name, s.road_start_m, s.road_end_m,
                               s.length_m, s.width_m, c.main_disease, c.defect_count,
                               c.pci_measured
                          FROM qa_road_segment s
                          LEFT JOIN qa_road_condition c
                                 ON c.segment_code = s.segment_code AND c.tenant_code = s.tenant_code
                         WHERE s.tenant_code = {ph} AND s.road_start_m IS NOT NULL
                           {"AND s.road_name = " + ph if road_name else ""}
                         ORDER BY s.road_name, s.road_start_m""",
                    (tenant_code, road_name) if road_name else (tenant_code,))
        buckets = {}
        for r in cur.fetchall():
            k = (_s(r["road_name"]), int(_f(r["road_start_m"], 2) // 100))
            b = buckets.setdefault(k, {
                "road_name": k[0], "k": k[1], "defect_count": 0, "segments": [],
                "diseases": {}, "pci": [], "amount": 0.0,
            })
            b["defect_count"] += _i(r["defect_count"])
            b["segments"].append(_s(r["segment_code"]))
            if r["main_disease"]:
                b["diseases"][_s(r["main_disease"])] = b["diseases"].get(_s(r["main_disease"]), 0) + 1
            if r["pci_measured"] is not None:
                b["pci"].append(_f(r["pci_measured"], 2))

        # 计划价（按主导病种选型）
        cur.execute(f"""SELECT disease_code, plan_type, plan_code, plan_name, unit_cost
                          FROM qa_treatment_catalog WHERE tenant_code = {ph}""", (tenant_code,))
        cat = {}
        for c in cur.fetchall():
            cat.setdefault(_s(c["disease_code"]), {})[_s(c["plan_type"])] = c

        # 实际发生过的人工费（工单明细）作为"维修金额"的参考
        cur.execute(f"""SELECT s.road_name, floor(s.road_start_m / 100) AS k, sum(i.amount) AS amt
                          FROM qa_maintenance_item i
                          JOIN qa_road_segment s
                            ON s.segment_code = i.segment_code AND s.tenant_code = i.tenant_code
                         WHERE i.tenant_code = {ph} GROUP BY 1, 2""", (tenant_code,))
        amt = {(_s(x["road_name"]), _i(x["k"])): _f(x["amt"], 2) for x in cur.fetchall()}

        items = []
        for k in sorted(buckets, key=lambda x: (x[0], x[1])):
            b = buckets[k]
            dis = max(b["diseases"], key=b["diseases"].get) if b["diseases"] else "long"
            avg_pci = round(sum(b["pci"]) / len(b["pci"]), 2) if b["pci"] else 0.0
            # 选型：PCI 低 → 长远型；中 → 性能型；高 → 经济型
            ptype = "longterm" if avg_pci and avg_pci < 70 else ("performance" if avg_pci and avg_pci < 85 else "economic")
            plan = (cat.get(dis) or cat.get("long") or {}).get(ptype) or {}
            price = _f(plan.get("unit_cost"), 2)
            area = 100.0 * 3.5
            amount = amt.get(k) or round(price * area / 100.0 * 100, 2)
            items.append({
                "road_name": b["road_name"],
                "stake_start": f"K{b['k']}", "stake_end": f"K{b['k'] + 1}",
                "chainage_start_m": b["k"] * 100, "chainage_end_m": b["k"] * 100 + 100,
                "plan_code": _s(plan.get("plan_code")),
                "plan_name": _s(plan.get("plan_name")),
                "plan_type": ptype, "plan_type_name": _t(cur, "plan_type", ptype, lg),
                "amount": round(amount, 2), "currency": "QAR",
                "defect_count": b["defect_count"], "segment_count": len(b["segments"]),
                "avg_pci": avg_pci, "main_disease": dis,
            })
        total = len(items)
        off = int(offset or 0)
        items = items[off:off + _lim(limit, 500, 2000)]
        return {"tenant_code": tenant_code, "lang": lg, "total": total, "count": len(items),
                "slice_width_m": 100, "roads": [_s(r["road_name"]) for r in roads], "items": items}
    finally:
        conn.close()


# --------------------------------------------------------------------------- 7
def stake_curve(tenant_code: str, *, road_name="", lang="") -> dict:
    """底部桩号病害曲线（按「道路 + 百米桩」聚合，带 lat/lon 供点击联动地图）。"""
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"""SELECT p.road_name, p.stake, p.risk_level, p.repair_state,
                               p.longitude, p.latitude, p.risk_type,
                               s.road_name AS canon_road
                          FROM patrol_risk_point p
                          LEFT JOIN qa_road_segment s
                                 ON s.segment_code = p.segment_code AND s.tenant_code = p.tenant_code
                         WHERE p.tenant_code = {ph} AND p.src = 'ashghal_gpkg'
                           {"AND s.road_name = " + ph if road_name else ""}""",
                    (tenant_code, road_name) if road_name else (tenant_code,))
        buckets = {}
        for r in cur.fetchall():
            ch = _stake_m(r["stake"])
            if ch is None:
                continue
            k = ch // 100
            # 分组键用**规范路名**（qa_road_segment.road_name），不用源里 30 种拼写
            road = _s(r["canon_road"]) or _s(r["road_name"])
            key = (road, k)
            b = buckets.setdefault(key, {"road_name": road, "stake": f"K{k}", "stake_m": k * 100,
                                         "count": 0, "pending": 0, "heavy": 0,
                                         "lat": 0.0, "lon": 0.0, "n": 0})
            b["count"] += 1
            if _s(r["repair_state"]) == "pending":
                b["pending"] += 1
            if _i(r["risk_level"]) >= 3:
                b["heavy"] += 1
            if r["latitude"] is not None and r["longitude"] is not None:
                b["lat"] += _f(r["latitude"], 6)
                b["lon"] += _f(r["longitude"], 6)
                b["n"] += 1
        pts = []
        for b in buckets.values():
            if not b["n"]:
                continue
            b["lat"] = round(b["lat"] / b["n"], 6)
            b["lon"] = round(b["lon"] / b["n"], 6)
            pts.append(b)
        pts.sort(key=lambda x: (x["road_name"], x["stake_m"]))
        return {"tenant_code": tenant_code, "lang": _norm_lang(lang),
                "points": pts, "max_count": max((p["count"] for p in pts), default=0),
                "total_points": len(pts), "defect_total": sum(p["count"] for p in pts),
                "source": "patrol_risk_point 按「规范路名 + 百米桩」聚合"}
    finally:
        conn.close()


# --------------------------------------------------------------------------- 8
def ref_dict(tenant_code: str, *, domain="", lang="") -> dict:
    """参考站点词典（8 个域，每条三语齐全；severity 带 color/weight）。"""
    ph = _ph()
    lg = _norm_lang(lang)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        dw = f" AND domain = {ph}" if domain else ""
        cur.execute(f"""SELECT domain, code, zh, en, ar, sort_order, extra_json
                          FROM qa_ref_dict WHERE tenant_code = {ph}{dw}
                         ORDER BY domain, sort_order, code""",
                    (tenant_code, domain) if domain else (tenant_code,))
        domains = {}
        for r in cur.fetchall():
            domains.setdefault(_s(r["domain"]), []).append({
                "code": _s(r["code"]), "zh": _s(r["zh"]), "en": _s(r["en"]), "ar": _s(r["ar"]),
                "name": _s(r[lg]) or _s(r["zh"]),
                "sort_order": _i(r["sort_order"]), "extra": _json(r["extra_json"]) or {},
            })
        # 成因雷达也一并给出（前端可直接查表）
        cur.execute(f"""SELECT disease_code, radar_json, cause_zh, cause_en, cause_ar
                          FROM qa_ref_cause WHERE tenant_code = {ph} ORDER BY disease_code""",
                    (tenant_code,))
        causes = [{"disease_code": _s(x["disease_code"]),
                   "radar": _json(x["radar_json"]) or [],
                   "text": {"zh": _s(x["cause_zh"]), "en": _s(x["cause_en"]), "ar": _s(x["cause_ar"])}}
                  for x in cur.fetchall()]
        cur.execute(f"""SELECT plan_key, plan_category, name_zh, name_en, name_ar,
                               desc_zh, desc_en, desc_ar, unit, life_years, pci_gain, color,
                               level, resources_json, resource_count
                          FROM qa_ref_plan WHERE tenant_code = {ph} ORDER BY plan_category, unit""",
                    (tenant_code,))
        plans = [{
            "plan_key": _s(p["plan_key"]), "plan_category": _s(p["plan_category"]),
            "name": {"zh": _s(p["name_zh"]), "en": _s(p["name_en"]), "ar": _s(p["name_ar"])},
            "desc": {"zh": _s(p["desc_zh"]), "en": _s(p["desc_en"]), "ar": _s(p["desc_ar"])},
            "unit_cost": _f(p["unit"], 2), "life_years": _f(p["life_years"], 2),
            "pci_gain": _f(p["pci_gain"], 2), "color": _s(p["color"]), "level": _s(p["level"]),
            "resources": _json(p["resources_json"]) or {}, "resource_count": _i(p["resource_count"]),
        } for p in cur.fetchall()]
        return {"tenant_code": tenant_code, "lang": lg, "domains": domains,
                "causes": causes, "plans": plans}
    finally:
        conn.close()

# --------------------------------------------------------------------------- 9
def _slice_ctx(cur, tenant_code, ph):
    """百米桩切片所需的公共上下文：`(病种×方案型 目录, 已发生人工费)`。"""
    cur.execute(f"""SELECT disease_code, plan_type, plan_code, plan_name, unit_cost
                      FROM qa_treatment_catalog WHERE tenant_code = {ph}""", (tenant_code,))
    cat = {}
    for c in cur.fetchall():
        cat.setdefault(_s(c["disease_code"]), {})[_s(c["plan_type"])] = c

    cur.execute(f"""SELECT s.road_name, floor(s.road_start_m / 100) AS k, sum(i.amount) AS amt
                      FROM qa_maintenance_item i
                      JOIN qa_road_segment s
                        ON s.segment_code = i.segment_code AND s.tenant_code = i.tenant_code
                     WHERE i.tenant_code = {ph} GROUP BY 1, 2""", (tenant_code,))
    amt = {(_s(x["road_name"]), _i(x["k"])): _f(x["amt"], 2) for x in cur.fetchall()}
    return cat, amt


def _pick_slice(cat, amt, road_name, k, *, lg, cur, defect_count=0, avg_pci=0.0,
                diseases=None, segment_count=1):
    """给一个百米桩桶算「方案 + 金额」（与 `slice_plans` 完全同一套口径）。"""
    dis = (max(diseases, key=diseases.get) if diseases else "long")
    ptype = ("longterm" if avg_pci and avg_pci < 70
             else "performance" if avg_pci and avg_pci < 85 else "economic")
    plan = (cat.get(dis) or cat.get("long") or {}).get(ptype) or {}
    price = _f(plan.get("unit_cost"), 2)
    amount = amt.get((road_name, k)) or round(price * (100.0 * 3.5) / 100.0 * 100, 2)
    return {
        "road_name": road_name,
        "stake_start": f"K{k}", "stake_end": f"K{k + 1}",
        "chainage_start_m": k * 100, "chainage_end_m": k * 100 + 100,
        "plan_code": _s(plan.get("plan_code")),
        "plan_name": _s(plan.get("plan_name")),
        "plan_type": ptype, "plan_type_name": _t(cur, "plan_type", ptype, lg),
        "amount": round(amount, 2), "currency": "QAR",
        "defect_count": _i(defect_count), "segment_count": _i(segment_count),
        "avg_pci": round(_f(avg_pci, 2), 2), "main_disease": dis,
    }


def _nearest_frames(cur, tenant_code, ph, rn, target_m, limit=12):
    """同路**最近**的轨迹帧（段内没有帧时的兜底；需求原文「最近的轨迹图片」）。

    `qa_seg_track.chainage_m` 为 NULL，故用 `stake` 解析出的米数排序。
    """
    cur.execute(f"""SELECT t.segment_code, t.seq, t.stake, t.image_url, t.frame_kind,
                           t.defect_risk_id, t.captured_at, t.data_source
                      FROM qa_seg_track t
                      JOIN qa_road_segment s
                        ON s.segment_code = t.segment_code AND s.tenant_code = t.tenant_code
                     WHERE t.tenant_code = {ph} AND s.road_name = {ph}""", (tenant_code, rn))
    rows = []
    for x in cur.fetchall():
        m = _stake_m(x["stake"])
        if m is None:
            continue
        rows.append((abs(m - target_m), m, x))
    rows.sort(key=lambda y: (y[0], y[1]))
    out = []
    for gap, m, x in rows[:limit]:
        out.append({
            "seq": 0, "stake": _s(x["stake"]), "chainage_m": float(m),
            "image_url": _s(x["image_url"]), "frame_kind": _s(x["frame_kind"]),
            "defect_risk_id": _s(x["defect_risk_id"]),
            "captured_at": str(x["captured_at"] or ""),
            "data_source": _s(x["data_source"]),
            "from_segment": _s(x["segment_code"]), "gap_m": round(gap, 1),
        })
    out.sort(key=lambda y: y["chainage_m"])
    for i, f in enumerate(out, 1):
        f["seq"] = i
    return out


def segment_detail(tenant_code: str, *, segment_code: str, lang="") -> dict:
    """单路段详情：三值 + 四套打分 + 严重度分布 + 轨迹图片轮播 + 百米桩养护方案。"""
    ph = _ph()
    lg = _norm_lang(lang)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"""
            SELECT s.*, c.defect_count, c.defect_density, c.defect_count_score, c.pci_measured,
                   c.pci_score, c.lcms_score, c.composite_score, c.composite_grade, c.severity,
                   c.main_disease, c.main_disease_share
              FROM qa_road_segment s
              LEFT JOIN qa_road_condition c
                     ON c.segment_code = s.segment_code AND c.tenant_code = s.tenant_code
             WHERE s.tenant_code = {ph} AND s.segment_code = {ph}""", (tenant_code, segment_code))
        r = cur.fetchone()
        if not r:
            raise QANotFound(f"路段不存在：{segment_code}")
        rn = _s(r["road_name"])
        start_m = _f(r["road_start_m"], 2)
        k = int(start_m // 100)

        # ---- 三值（最新）：优先段级 `pavement_quality`，兜底全路当月均值 ----
        cur.execute(f"""SELECT assess_date, pci, pqi, rqi
                          FROM pavement_quality
                         WHERE tenant_code = {ph} AND split_part(stake, '|', 2) = {ph}
                         ORDER BY assess_date DESC LIMIT 1""", (tenant_code, segment_code))
        q = cur.fetchone()
        qsrc = "pavement_quality.segment"
        if not q:
            cur.execute(f"""SELECT max(assess_date) AS d, round(avg(pci)::numeric,2) AS pci,
                                   round(avg(pqi)::numeric,2) AS pqi, round(avg(rqi)::numeric,2) AS rqi
                              FROM pavement_quality
                             WHERE tenant_code = {ph} AND road_name = {ph}""", (tenant_code, rn))
            q = cur.fetchone()
            qsrc = "pavement_quality.road"
        pci = _f((q or {}).get("pci"), 2) or _f(r["pci_measured"], 2) or _f(r["pci"], 2)
        pqi = _f((q or {}).get("pqi"), 2) or pci
        rqi = _f((q or {}).get("rqi"), 2) or pci

        # ---- 病害 + 严重度分布 ----
        cur.execute(f"""SELECT count(*) AS n,
                               count(*) FILTER (WHERE repair_state = 'pending') AS unrep,
                               count(*) FILTER (WHERE risk_level = 1) AS l1,
                               count(*) FILTER (WHERE risk_level = 2) AS l2,
                               count(*) FILTER (WHERE risk_level = 3) AS l3
                          FROM patrol_risk_point
                         WHERE tenant_code = {ph} AND src = 'ashghal_gpkg'
                           AND segment_code = {ph}""", (tenant_code, segment_code))
        ds = cur.fetchone() or {}
        cur.execute(f"""SELECT risk_id, risk_type, children_risk_type, risk_level, severity_label,
                               repair_state, stake, risk_time, image_url, longitude, latitude
                          FROM patrol_risk_point
                         WHERE tenant_code = {ph} AND src = 'ashghal_gpkg'
                           AND segment_code = {ph}
                         ORDER BY risk_level DESC, risk_time DESC LIMIT 50""",
                    (tenant_code, segment_code))
        defects = [{
            "risk_id": _s(x["risk_id"]),
            "disease_code": _s(x["children_risk_type"]) or _s(x["risk_type"]).replace("qa-", ""),
            "disease_name": _t(cur, "disease",
                               _s(x["children_risk_type"]) or _s(x["risk_type"]).replace("qa-", ""), lg),
            "risk_level": _i(x["risk_level"]), "severity": _s(x["severity_label"]),
            "severity_name": _t(cur, "severity", x["severity_label"], lg),
            "status": _s(x["repair_state"] or "pending"),
            "stake": _s(x["stake"]), "risk_time": str(x["risk_time"] or ""),
            "image_url": _s(x["image_url"]),
            "longitude": _f(x["longitude"], 6), "latitude": _f(x["latitude"], 6),
        } for x in cur.fetchall()]

        # ---- 轨迹图片轮播（段内优先，否则同路最近）----
        cur.execute(f"""SELECT seq, stake, chainage_m, image_url, frame_kind, defect_risk_id,
                               captured_at, data_source
                          FROM qa_seg_track
                         WHERE tenant_code = {ph} AND segment_code = {ph} ORDER BY seq""",
                    (tenant_code, segment_code))
        frames = [{
            "seq": _i(x["seq"]), "stake": _s(x["stake"]),
            "chainage_m": _f(x["chainage_m"], 2) or float(_stake_m(x["stake"]) or 0),
            "image_url": _s(x["image_url"]), "frame_kind": _s(x["frame_kind"]),
            "defect_risk_id": _s(x["defect_risk_id"]),
            "captured_at": str(x["captured_at"] or ""), "data_source": _s(x["data_source"]),
            "from_segment": segment_code, "gap_m": 0.0,
        } for x in cur.fetchall()]
        scope = "segment"
        if not frames:
            frames = _nearest_frames(cur, tenant_code, ph, rn, start_m)
            scope = "nearest_on_road" if frames else "none"

        # ---- 百米桩养护方案（本段所在 100 m 桶）----
        cat, amt = _slice_ctx(cur, tenant_code, ph)
        cur.execute(f"""SELECT c.main_disease, c.pci_measured
                          FROM qa_road_segment s
                          LEFT JOIN qa_road_condition c
                                 ON c.segment_code = s.segment_code AND c.tenant_code = s.tenant_code
                         WHERE s.tenant_code = {ph} AND s.road_name = {ph}
                           AND floor(s.road_start_m / 100) = {k}""", (tenant_code, rn))
        diseases, pcis, nseg = {}, [], 0
        for x in cur.fetchall():
            nseg += 1
            if x["main_disease"]:
                diseases[_s(x["main_disease"])] = diseases.get(_s(x["main_disease"]), 0) + 1
            if x["pci_measured"] is not None:
                pcis.append(_f(x["pci_measured"], 2))
        slice_plan = _pick_slice(
            cat, amt, rn, k, lg=lg, cur=cur,
            defect_count=_i(ds.get("n")),
            avg_pci=(sum(pcis) / len(pcis)) if pcis else 0.0,
            diseases=diseases, segment_count=nseg)
        slice_plan["is_own_bucket"] = True

        org = ""
        cur.execute(f"""SELECT org_name FROM segment_org
                         WHERE tenant_code = {ph} AND road_name = {ph}""", (tenant_code, rn))
        o = cur.fetchone()
        if o:
            org = _s(o["org_name"])

        md = _s(r["main_disease"])
        return {
            "tenant_code": tenant_code, "lang": lg,
            "segment": {
                "segment_code": _s(r["segment_code"]), "road_name": rn,
                "road_name_en": _s(r["road_name_en"]), "road_name_ar": _s(r["road_name_ar"]),
                "org_name": org,
                "stake_start": _s(r["stake_start"]), "stake_end": _s(r["stake_end"]),
                "length_m": _f(r["length_m"], 2), "width_m": _f(r["width_m"], 2),
                "lanes": _i(r["lanes"]), "highway": _s(r["highway"]),
                "is_branch": bool(r["is_branch"]),
                "road_start_m": start_m, "road_end_m": _f(r["road_end_m"], 2),
                "survey_date": str(r["survey_date"] or ""),
                "iri": _f(r["iri"], 3), "rut": _f(r["rut"], 3),
                "centroid_lon": _f(r["centroid_lon"], 6), "centroid_lat": _f(r["centroid_lat"], 6),
                "main_disease": md,
                "main_disease_name": _t(cur, "disease", md, lg),
                "main_disease_share": _f(r["main_disease_share"], 4),
            },
            "quality_latest": {
                "assess_date": str((q or {}).get("assess_date") or r["survey_date"] or ""),
                "pci": pci, "pqi": pqi, "rqi": rqi, "source": qsrc,
            },
            "score": {
                "defect_count": _i(r["defect_count"]),
                "defect_density": _f(r["defect_density"], 4),
                "score_count": _f(r["defect_count_score"], 2),
                "score_pci": _f(r["pci_score"], 2),
                "score_lcms": _f(r["lcms_score"], 2),
                "score_final": _f(r["composite_score"], 2),
                "composite_grade": _s(r["composite_grade"]),
                "composite_grade_name": _td(cur, "grade", r["composite_grade"], lg, GRADE_I18N),
                "severity": _i(r["severity"]),
            },
            "severity_dist": {"light": _i(ds.get("l1")), "medium": _i(ds.get("l2")),
                              "severe": _i(ds.get("l3"))},
            "defect_total": _i(ds.get("n")), "unrepaired_count": _i(ds.get("unrep")),
            "defects": defects,
            "track_frames": frames, "track_scope": scope, "track_count": len(frames),
            "slice_plans": [slice_plan],
        }
    finally:
        conn.close()

# --------------------------------------------------------------------------- 10
#: 人工巡检严重度（`qa_manual_inspection`）。
#:
#: ★ 真实取值只有**两档**，且是「紧急度分类」而不是三级缺陷等级（实测全表 339 条）：
#:     severity_code = 'CAT1' / 'CAT2'（187 / 152 条）
#:     severity      = 'Urgent (CAT1)' / 'Non Urgent (CAT2)'
#:   所以这里按 CAT1/CAT2 建词条；同时保留下面的通用档位（1/2/3、low/medium/high）
#:   作为容错 —— 万一上游换口径，也不会退回成空串。
#: 为什么内建：`qa_dict_i18n` 里没有 `manual_severity` 域，而这两个值必须显示成三语。
MANUAL_SEVERITY_I18N = {
    "cat1": {"zh": "紧急", "en": "Urgent", "ar": "عاجل"},
    "cat2": {"zh": "非紧急", "en": "Non-Urgent", "ar": "غير عاجل"},
    # 容错档位
    "1": {"zh": "轻微", "en": "Slight", "ar": "طفيف"},
    "2": {"zh": "中等", "en": "Moderate", "ar": "متوسط"},
    "3": {"zh": "严重", "en": "Severe", "ar": "شديد"},
    "low": {"zh": "轻微", "en": "Slight", "ar": "طفيف"},
    "medium": {"zh": "中等", "en": "Moderate", "ar": "متوسط"},
    "high": {"zh": "严重", "en": "Severe", "ar": "شديد"},
}

#: 归一档位（给前端的圆点/上色用）：**CAT1 比 CAT2 严重**。
#: 前端的严重度三色是 1 轻 / 2 中 / 3 重 —— CAT1→3（红）、CAT2→2（黄），
#: 这样两级数据在三级视觉里也能一眼分出来。
MANUAL_SEVERITY_RANK = {
    "cat1": 3, "urgent": 3,
    "cat2": 2, "non urgent": 2, "non-urgent": 2,
    "1": 1, "low": 1, "slight": 1, "minor": 1,
    "2": 2, "medium": 2, "moderate": 2, "mid": 2,
    "3": 3, "high": 3, "severe": 3, "major": 3, "critical": 3,
}

#: AI 视觉分析的严重度（`qa_manual_inspection.ai_severity`）：直接就是三级口径，
#: 与 `qa_dict_i18n(domain='severity')` 的键一致（light/medium/severe）。
MANUAL_AI_SEVERITY_RANK = {"light": 1, "medium": 2, "severe": 3}


def manual_list(tenant_code: str, *, road_name="", severity="", defect_type="", q="",
                ai_defect_code="", lang="", limit=50, offset=0) -> dict:
    """人工巡检清单（`qa_manual_inspection`，339 条，**全部带经纬度/资产/缺陷类型/严重度**）。

    用途：演示大屏左栏「病害功能 → 人工巡检数据管理」列表 + 地图上的 `manual:` 点位层
    （点位坐标直接给接口原值，前端不推算）。

    ★ 2026-09-22 追加「现场照片 + AI 视觉分析」：339 条全部挂上 `_MATCH_INFO` 的匹配元数据、
    照片封面与逐条 AI 结论（`qa_manual_photo` 405 张 / `deepseek-flash` 视觉识别）。
    口径见 `docs/卡塔尔演示大屏-改版需求-第六轮.md`：**类型名走词典、描述走模型**。
    """
    ph = _ph()
    lg = _norm_lang(lang)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = [f"tenant_code = {ph}"]
        args = [tenant_code]
        if road_name:
            where.append(f"road_name = {ph}")
            args.append(road_name)
        if defect_type:
            where.append(f"defect_type = {ph}")
            args.append(defect_type)
        if ai_defect_code:
            where.append(f"ai_defect_code = {ph}")
            args.append(ai_defect_code)
        if q:
            where.append(
                f"(coalesce(asset_name,'') ILIKE {ph} OR coalesce(defect_type,'') ILIKE {ph}"
                f" OR coalesce(stake,'') ILIKE {ph} OR coalesce(object_id,'') ILIKE {ph}"
                f" OR coalesce(ai_defect_name_zh,'') ILIKE {ph}"
                f" OR coalesce(xlsx_comments,'') ILIKE {ph})")
            like = f"%{q}%"
            args += [like, like, like, like, like, like]
        w = " AND ".join(where)

        cur.execute(f"SELECT count(*) AS n FROM qa_manual_inspection WHERE {w}", tuple(args))
        total = _i(cur.fetchone()["n"])

        cur.execute(f"""
            SELECT object_id, maximo_asset_id, asset_category, asset_sub_category, asset_name,
                   defect_type, other_defects, severity, severity_code, sla_breach,
                   length_m, breadth_m, height_m, zone, street, municipality,
                   longitude, latitude, road_name, segment_code, stake, chainage_m,
                   survey_date, field_notes, pci, iri, rut,
                   photo_count, cover_url, cover_thumb_url, match_level, picture_name,
                   xlsx_row, gpkg_defect_type, xlsx_defect_type, xlsx_asset_sub_category,
                   xlsx_comments, ai_status, ai_defect_code, ai_asset_kind,
                   ai_defect_name_zh, ai_defect_name_en, ai_defect_name_ar,
                   ai_severity, ai_severity_rank, ai_confidence, ai_agree,
                   ai_summary_zh, ai_summary_en, ai_summary_ar,
                   ai_treatment_zh, ai_treatment_en, ai_treatment_ar, ai_extent,
                   ai_watermark, ai_photo_count, ai_defect_photo_count, ai_no_defect_count,
                   ai_geo_delta_m, ai_model, disease_code, ref_cause_key
              FROM qa_manual_inspection
             WHERE {w}
             ORDER BY CASE WHEN severity_code IN ('3', 'high', 'High') THEN 0
                           WHEN severity_code IN ('2', 'medium', 'Medium') THEN 1 ELSE 2 END,
                      survey_date DESC NULLS LAST, object_id
             LIMIT {_lim(limit, 50, 5000)} OFFSET {int(offset or 0)}""", tuple(args))
        items = []
        for r in cur.fetchall():
            raw = _s(r["severity_code"]) or _s(r["severity"])
            items.append({
                "object_id": _s(r["object_id"]),
                "asset_id": _s(r["maximo_asset_id"]),
                "asset_category": _s(r["asset_category"]),
                "asset_sub_category": _s(r["asset_sub_category"]),
                "asset_name": _s(r["asset_name"]),
                "defect_type": _s(r["defect_type"]),
                "other_defects": _s(r["other_defects"]),
                "severity": MANUAL_SEVERITY_RANK.get(raw.strip().lower(), 0),
                "severity_raw": raw,
                "severity_name": _t_builtin(MANUAL_SEVERITY_I18N, raw.strip().lower(), lg) or raw,
                "sla_breach": _s(r["sla_breach"]),
                "length_m": _f(r["length_m"], 2), "breadth_m": _f(r["breadth_m"], 2),
                "height_m": _f(r["height_m"], 2),
                "zone": _s(r["zone"]), "street": _s(r["street"]),
                "municipality": _s(r["municipality"]),
                "longitude": _f(r["longitude"], 7), "latitude": _f(r["latitude"], 7),
                "road_name": _s(r["road_name"]), "segment_code": _s(r["segment_code"]),
                "stake": _s(r["stake"]), "chainage_m": _f(r["chainage_m"], 2),
                "survey_date": str(r["survey_date"] or ""),
                "field_notes": _s(r["field_notes"]),
                "pci": _f(r["pci"], 2), "iri": _f(r["iri"], 3), "rut": _f(r["rut"], 3),
                # ---- 现场照片（`qa_manual_photo` 封面）----
                "photo_count": _i(r["photo_count"]),
                "cover_url": _s(r["cover_url"]),
                "cover_thumb_url": _s(r["cover_thumb_url"]),
                # ---- 源文件匹配元数据（`_MATCH_INFO.txt`）----
                "match_level": _s(r["match_level"]),
                "picture_name": _s(r["picture_name"]),
                "xlsx_row": _i(r["xlsx_row"]),
                "gpkg_defect_type": _s(r["gpkg_defect_type"]),
                "xlsx_defect_type": _s(r["xlsx_defect_type"]),
                "xlsx_asset_sub_category": _s(r["xlsx_asset_sub_category"]),
                "xlsx_comments": _s(r["xlsx_comments"]),
                "ai": _manual_ai_block(cur, r, lg),
            })

        # 分路计数（左栏顶部/筛选用）+ 按路的严重度分布
        cur.execute(f"""SELECT road_name, count(*) AS n,
                               count(*) FILTER (WHERE severity_code IN ('3','high','High')) AS hi
                          FROM qa_manual_inspection WHERE tenant_code = {ph}
                         GROUP BY 1 ORDER BY n DESC""", (tenant_code,))
        by_road = [{"road_name": _s(x["road_name"]), "count": _i(x["n"]),
                    "severe": _i(x["hi"])} for x in cur.fetchall()]

        # 按 AI 病种计数（左栏「AI 复核」筛选用）
        cur.execute(f"""SELECT coalesce(ai_defect_code,'') AS c, count(*) AS n,
                               coalesce(ai_defect_name_zh,'') AS zh
                          FROM qa_manual_inspection WHERE tenant_code = {ph}
                         GROUP BY 1, 3 ORDER BY n DESC""", (tenant_code,))
        by_ai = [{"code": _s(x["c"]), "count": _i(x["n"]), "name_zh": _s(x["zh"])}
                 for x in cur.fetchall()]

        return {"tenant_code": tenant_code, "lang": lg, "total": total, "count": len(items),
                "items": items, "by_road": by_road, "by_ai": by_ai,
                "filters": {"road_name": road_name, "severity": severity,
                            "defect_type": defect_type, "q": q,
                            "ai_defect_code": ai_defect_code}}
    finally:
        conn.close()


#: 人工巡检「AI 视觉分析」字段（列表行与详情页共用同一套键名）。
#: 为什么把三语全给前端：演示页切换中/英/阿时**不重新请求**，避免列表闪一下。
def _manual_ai_block(cur, r, lg: str) -> dict:
    """把 `qa_manual_inspection` 的 ai_* 列整理成前端要的形状。"""
    code = _s(r["ai_defect_code"])
    sev = _s(r["ai_severity"])
    names = {"zh": _s(r["ai_defect_name_zh"]),
             "en": _s(r["ai_defect_name_en"]),
             "ar": _s(r["ai_defect_name_ar"])}
    sums = {"zh": _s(r["ai_summary_zh"]), "en": _s(r["ai_summary_en"]),
            "ar": _s(r["ai_summary_ar"])}
    return {
        "status": _s(r["ai_status"]),
        "defect_code": code,
        "defect_name": names.get(lg) or names["zh"],
        "defect_name_zh": names["zh"], "defect_name_en": names["en"], "defect_name_ar": names["ar"],
        "asset_kind": _s(r["ai_asset_kind"]),
        "severity": sev,
        "severity_rank": _i(r["ai_severity_rank"]),
        "severity_name": _t(cur, "severity", sev, lg) if sev else "",
        "confidence": _f(r["ai_confidence"], 3),
        "agree": (None if r["ai_agree"] is None else bool(r["ai_agree"])),
        "summary": sums.get(lg) or sums["zh"],
        "summary_zh": sums["zh"], "summary_en": sums["en"], "summary_ar": sums["ar"],
        # 建议处置：模型只回中文，EN/AR 由 `_manual_ai_translate.py` 批量补（三语齐）
        "treatment": {"zh": _s(r["ai_treatment_zh"]), "en": _s(r["ai_treatment_en"]),
                      "ar": _s(r["ai_treatment_ar"])}.get(lg) or _s(r["ai_treatment_zh"]),
        "treatment_zh": _s(r["ai_treatment_zh"]),
        "treatment_en": _s(r["ai_treatment_en"]),
        "treatment_ar": _s(r["ai_treatment_ar"]),
        "extent": _s(r["ai_extent"]),
        "watermark": _json(r["ai_watermark"]) or {},
        "photo_count": _i(r["ai_photo_count"]),
        "defect_photo_count": _i(r["ai_defect_photo_count"]),
        "no_defect_count": _i(r["ai_no_defect_count"]),
        "geo_delta_m": (_f(r["ai_geo_delta_m"], 1)
                        if r["ai_geo_delta_m"] is not None else None),
        "model": _s(r["ai_model"]),
        "disease_code": _s(r["disease_code"]),
        "ref_cause_key": _s(r["ref_cause_key"]),
    }



def manual_detail(tenant_code: str, *, object_id: str, lang="") -> dict:
    """单条人工巡检详情（居中弹框用）。

    ★ 2026-09-22 追加：`photos`（该 OBJECTID 的全部现场照片 + 每张的 AI 结论）、
    `match`（`_MATCH_INFO.txt` 的匹配元数据）、`ai`（汇总，与列表行同一形状）、
    `analysis`（成因雷达 + 三型方案 —— 与 `defect_detail` 同一套复用口径，
    病种取 AI 归一后的 `disease_code`，雷达键取 `ref_cause_key`）。
    """
    ph = _ph()
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        cur.execute(f"""SELECT * FROM qa_manual_inspection
                         WHERE tenant_code = {ph} AND object_id = {ph}""",
                    (tenant_code, object_id))
        row = cur.fetchone()
        if not row:
            raise QANotFound(f"巡检记录不存在：{object_id}")
        raw = _s(row["severity_code"]) or _s(row["severity"])
        lg = _norm_lang(lang)
        ai = _manual_ai_block(cur, row, lg)
        dcode = ai["disease_code"] or "unclassified"

        # ---- 现场照片（按页序；每张带自己的 AI 结论）----
        cur.execute(f"""SELECT page, url, thumb_url, width, height, file_bytes, src_name,
                               ai_status, ai_defect_code, ai_asset_kind,
                               ai_defect_name_zh, ai_defect_name_en, ai_defect_name_ar,
                               ai_severity, ai_confidence, ai_agree, ai_extent,
                               ai_summary_zh, ai_summary_en, ai_summary_ar,
                               ai_treatment_zh, ai_treatment_en, ai_treatment_ar,
                               ai_watermark, ai_evidence, ai_secondary,
                               geo_delta_m, disease_code
                          FROM qa_manual_photo
                         WHERE tenant_code = {ph} AND object_id = {ph}
                         ORDER BY page""", (tenant_code, object_id))
        photos = []
        for p in cur.fetchall():
            nm = {"zh": _s(p["ai_defect_name_zh"]), "en": _s(p["ai_defect_name_en"]),
                  "ar": _s(p["ai_defect_name_ar"])}
            sm = {"zh": _s(p["ai_summary_zh"]), "en": _s(p["ai_summary_en"]),
                  "ar": _s(p["ai_summary_ar"])}
            photos.append({
                "page": _i(p["page"]), "url": _s(p["url"]), "thumb_url": _s(p["thumb_url"]),
                "width": _i(p["width"]), "height": _i(p["height"]),
                "bytes": _i(p["file_bytes"]), "src_name": _s(p["src_name"]),
                "status": _s(p["ai_status"]),
                "defect_code": _s(p["ai_defect_code"]),
                "defect_name": nm.get(lg) or nm["zh"],
                "defect_name_zh": nm["zh"], "defect_name_en": nm["en"], "defect_name_ar": nm["ar"],
                "asset_kind": _s(p["ai_asset_kind"]),
                "severity": _s(p["ai_severity"]),
                "severity_rank": MANUAL_AI_SEVERITY_RANK.get(_s(p["ai_severity"]), 0),
                "severity_name": _t(cur, "severity", _s(p["ai_severity"]), lg),
                "confidence": _f(p["ai_confidence"], 3),
                "agree": (None if p["ai_agree"] is None else bool(p["ai_agree"])),
                "extent": _s(p["ai_extent"]),
                "summary": sm.get(lg) or sm["zh"],
                "summary_zh": sm["zh"], "summary_en": sm["en"], "summary_ar": sm["ar"],
                "treatment": {"zh": _s(p["ai_treatment_zh"]), "en": _s(p["ai_treatment_en"]),
                              "ar": _s(p["ai_treatment_ar"])}.get(lg) or _s(p["ai_treatment_zh"]),
                "treatment_zh": _s(p["ai_treatment_zh"]),
                "treatment_en": _s(p["ai_treatment_en"]),
                "treatment_ar": _s(p["ai_treatment_ar"]),
                "watermark": _json(p["ai_watermark"]) or {},
                "evidence": _json(p["ai_evidence"]) or [],
                "secondary": _json(p["ai_secondary"]) or [],
                "geo_delta_m": (_f(p["geo_delta_m"], 1) if p["geo_delta_m"] is not None else None),
                "disease_code": _s(p["disease_code"]),
            })

        # ---- 成因雷达 + 三型方案（与 defect_detail 同口径复用）----
        rad, ctext, dims, rsrc = _radar(cur, ai["ref_cause_key"], _s(row["segment_code"]),
                                        tenant_code, ph)
        radar = {
            "dims": [{"key": _s(d["code"]),
                      "name": _t(cur, "cause_dim", _s(d["code"]), lg) or _s(d["zh"])}
                     for d in dims],
            "values": [_f(v, 4) for v in rad],
            "source": rsrc,
        } if rad else {"dims": [], "values": [], "source": "none"}
        cur.execute(f"""SELECT plan_code, plan_type, plan_name, unit, unit_cost,
                               durability_years, pci_gain, decay_per_year, method
                          FROM qa_treatment_catalog
                         WHERE tenant_code = {ph} AND disease_code = {ph}
                         ORDER BY unit_cost""", (tenant_code, dcode))
        plans = [{
            "plan_code": _s(p["plan_code"]),
            "plan_type": _s(p["plan_type"]),
            "plan_type_name": _t(cur, "plan_type", p["plan_type"], lg),
            "plan_name": _s(p["plan_name"]), "unit": _s(p["unit"]),
            #: 计量单位走 `qa_dict_i18n(domain='unit')` 三语解析（实测取值 m / m2 / pcs，
            #: 原文是 ASCII，但阿语要显示 م / م² / قطعة，所以必须解析而不是直接透传）
            "unit_name": _unit(cur, p["unit"], lg),
            "unit_cost": _f(p["unit_cost"], 2),
            "durability_years": _f(p["durability_years"], 1),
            "pci_gain": _f(p["pci_gain"], 1), "method": _s(p["method"]),
        } for p in cur.fetchall()]

        return {
            "tenant_code": tenant_code, "lang": lg,
            "item": {
                "object_id": _s(row["object_id"]),
                "asset_id": _s(row["maximo_asset_id"]),
                "asset_category": _s(row["asset_category"]),
                "asset_sub_category": _s(row["asset_sub_category"]),
                "asset_name": _s(row["asset_name"]),
                "asset_status": _s(row["maximo_asset_status"]),
                "defect_type": _s(row["defect_type"]),
                "other_defects": _s(row["other_defects"]),
                "severity": MANUAL_SEVERITY_RANK.get(raw.strip().lower(), 0),
                "severity_name": _t_builtin(MANUAL_SEVERITY_I18N, raw.strip().lower(), lg) or raw,
                "sla_breach": _s(row["sla_breach"]),
                "length_m": _f(row["length_m"], 2), "breadth_m": _f(row["breadth_m"], 2),
                "height_m": _f(row["height_m"], 2),
                "zone": _s(row["zone"]), "street": _s(row["street"]),
                "municipality": _s(row["municipality"]),
                "framework_zone": _s(row["framework_zone"]),
                "longitude": _f(row["longitude"], 7), "latitude": _f(row["latitude"], 7),
                "road_name": _s(row["road_name"]), "segment_code": _s(row["segment_code"]),
                "stake": _s(row["stake"]), "chainage_m": _f(row["chainage_m"], 2),
                "survey_date": str(row["survey_date"] or ""),
                "created_user": _s(row["created_user"]),
                "last_edited_user": _s(row["last_edited_user"]),
                "last_edited_date": str(row["last_edited_date"] or ""),
                "pwa_approval": _s(row["pwa_approval"]),
                "pwa_comments": _s(row["pwa_comments"]),
                "field_notes": _s(row["field_notes"]),
                "pci": _f(row["pci"], 2), "iri": _f(row["iri"], 3), "rut": _f(row["rut"], 3),
                "data_source": _s(row["data_source"]),
                "photo_count": _i(row["photo_count"]),
                "cover_url": _s(row["cover_url"]),
                "cover_thumb_url": _s(row["cover_thumb_url"]),
            },
            "photos": photos,
            "ai": ai,
            "match": {
                "level": _s(row["match_level"]),
                "picture_name": _s(row["picture_name"]),
                "xlsx_row": _i(row["xlsx_row"]),
                "gpkg_defect_type": _s(row["gpkg_defect_type"]),
                "xlsx_defect_type": _s(row["xlsx_defect_type"]),
                "xlsx_asset_sub_category": _s(row["xlsx_asset_sub_category"]),
                "xlsx_comments": _s(row["xlsx_comments"]),
            },
            "analysis": {"radar": radar, "plans": plans, "disease_code": dcode},
        }
    finally:
        conn.close()


# --------------------------------------------------------------------------- 11
# 第三轮：设施聚合 + 设施电参 + LCMS 雷达
# ---------------------------------------------------------------------------

def _device_type_name(cur, code, lang):
    """设备类型展示名：词典优先（asset_sub_category 域），否则回落原始 code。"""
    return _td(cur, "asset_sub_category", code, lang,
               {
                   "StreetLight Pole": {"zh": "路灯杆", "en": "Street Light Pole", "ar": "عمود إنارة"},
                   "StreetLight FeederPillar": {"zh": "路灯供电箱", "en": "Feeder Pillar", "ar": "صندوق تغذية"},
                   "Induction Loop": {"zh": "感应线圈", "en": "Induction Loop", "ar": "حلقة حثية"},
                   "Magnetometer Detection System": {"zh": "磁力车流检测系统", "en": "Magnetometer Detection", "ar": "نظام كشف مغناطيسي"},
                   "Microwave Vehicle Detection System": {"zh": "微波车辆检测系统", "en": "Microwave Detection", "ar": "نظام كشف بالموجات"},
                   "Overhead Vehicle Detection System": {"zh": "顶部车辆检测系统", "en": "Overhead Detection", "ar": "نظام كشف علوي"},
                   "Point Traffic Detection": {"zh": "交通点检测", "en": "Point Traffic Detection", "ar": "كشف مروري نقطي"},
                   "CCTV Camera": {"zh": "监控摄像（无鉴权）", "en": "CCTV Camera", "ar": "كاميرا مراقبة"},
                   "Pan Tilt Zoom CCTV Camera": {"zh": "云台摄像机（无鉴权）", "en": "PTZ Camera", "ar": "كاميرا متحركة"},
                   "License Plate Reader": {"zh": "车牌识别", "en": "License Plate Reader", "ar": "قارئ لوحات"},
                   "Dynamic Message Sign": {"zh": "可变情报板", "en": "Dynamic Message Sign", "ar": "لوحة رسائل"},
               })


#: 设施提供方的**别名归一**：库里存的是中文/专名，词典里是 code。
#: 只归一能对上的（交通局→traffic、供电局→power）；
#: 专名（Ashghal = 卡塔尔公共工程署、Kahramaa = 卡塔尔水电公司）**保持原样不翻译**。
PROVIDER_ALIAS = {
    "交通局": "traffic", "交通局提供": "traffic",
    "供电局": "power", "供电局提供": "power"} if False else {
    "交通局": "traffic", "交通局提供": "traffic",
    "供电局": "power", "供电局提供": "power"}


def _provider_name(cur, raw, lang, tenant_code):
    """提供方展示名：先按别名映射到词典 code 再按 lang 解析；专名回落原值。"""
    text = _s(raw).strip()
    if not text:
        return ""
    code = PROVIDER_ALIAS.get(text)
    if code:
        # ★ provider 的三语在 **qa_ref_dict**（P1 落的参考词典），不在 qa_dict_i18n。
        #   用 _t() 会查不到、并按它的契约回落成 code 本身（实测返回过 "traffic"），所以这里直查 ref_dict。
        cur.execute(
            f"""SELECT zh, en, ar FROM qa_ref_dict
                 WHERE tenant_code = {_ph()} AND domain = 'provider' AND code = {_ph()}""",
            (tenant_code, code))
        row = cur.fetchone()
        if row:
            return _s(row.get(_norm_lang(lang))) or _s(row.get("zh")) or text
    return text


def facility_summary(tenant_code: str, *, category="", lang="") -> dict:
    """设施类别卡（演示大屏左栏「设施功能」的 2 列卡片）。

    每张卡 = 类别名 + 数量 + 提供方（`provider` 是库里的**事实字段**，不是解释性文案）。
    数据源：`qa_facility_device`（438 台设备，device_type 11 类）+ `qa_asset`（1296 条资产）。
    """
    ph = _ph()
    lg = _norm_lang(lang)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        where = f" AND device_type = {ph}" if category else ""
        args = (tenant_code, category) if category else (tenant_code,)
        cur.execute(f"""
            SELECT device_type, count(*) AS n,
                   count(*) FILTER (WHERE status = 'fault') AS fault,
                   min(provider) AS provider, min(function_group) AS fg
              FROM qa_facility_device
             WHERE tenant_code = {ph}{where}
             GROUP BY device_type ORDER BY n DESC""", args)
        cards = []
        for r in cur.fetchall():
            code = _s(r["device_type"])
            cards.append({
                "code": code,
                "name": _device_type_name(cur, code, lg),
                "count": _i(r["n"]),
                "fault": _i(r["fault"]),
                "provider": _s(r["provider"]),
                "provider_name": _provider_name(cur, r["provider"], lg, tenant_code),
                "function_group": _s(r["fg"]),
                "unit": "台",
            })
        cur.execute(f"SELECT count(*) AS n FROM qa_facility_device WHERE tenant_code = {ph}",
                    (tenant_code,))
        total = _i(cur.fetchone()["n"])
        cur.execute(f"SELECT count(*) AS n FROM qa_asset WHERE tenant_code = {ph}", (tenant_code,))
        assets = _i(cur.fetchone()["n"])
        return {"tenant_code": tenant_code, "lang": lg, "cards": cards,
                "total": total, "asset_total": assets, "category": category}
    finally:
        conn.close()


def facility_metrics(tenant_code: str, *, device_code="", device_type="", lang="") -> dict:
    """设施详情：4 个 KPI 磁贴（亮/灭/亮灯率/故障）+ 满灭次数统计（kWh）+ 能耗序列。

    数值口径（全部真数据，不推算）：
      on        最新 `qa_device_telemetry.light_on_count`（该设备；取不到则按同类型聚合）
      off       `qa_device_event.event_type = 'light_off'` 计数
      uptime_pct 最新 `uptime_pct` 遥测（取不到则用 light_on/(light_on+off) 的比例）
      fault     `qa_device_event.event_type = 'device_fault'` 计数 + `status='fault'` 设备数
      energy    `power_kwh` 累计（`energy.label` 用「满灭次数统计」这一事实名，日期取最新 ts）
    """
    ph = _ph()
    lg = _norm_lang(lang)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)

        code, dtype, road, stake, asset, provider, lon, lat = ("", "", "", "", "", "", 0.0, 0.0)
        if device_code:
            cur.execute(f"""SELECT * FROM qa_facility_device
                             WHERE tenant_code = {ph} AND device_code = {ph}""",
                        (tenant_code, device_code))
            row = cur.fetchone()
            if not row:
                raise QANotFound(f"设备不存在：{device_code}")
            code = _s(row["device_code"])
            dtype = _s(row["device_type"])
            road = _s(row["road_name"])
            stake = _s(row["stake"])
            asset = _s(row["asset_code"])
            provider = _s(row["provider"])
            lon = _f(row["longitude"], 7)
            lat = _f(row["latitude"], 7)
        else:
            dtype = device_type
            cur.execute(f"""SELECT * FROM qa_facility_device
                             WHERE tenant_code = {ph} AND device_type = {ph}
                             ORDER BY device_code LIMIT 1""", (tenant_code, dtype))
            row = cur.fetchone()
            if row:
                code, road, stake = _s(row["device_code"]), _s(row["road_name"]), _s(row["stake"])
                asset, provider = _s(row["asset_code"]), _s(row["provider"])
                lon, lat = _f(row["longitude"], 7), _f(row["latitude"], 7)

        # ★ 作用域判定**只看调用方传了什么**（`by_device`），不能用 `code` 是否被赋值来判断：
        #   传 device_type 时上面会顺手取一台样本设备用于展示，若拿 code 当判据，
        #   聚合就悄悄从"这一类的 288 台"缩成"这 1 台"（实测：亮 2514 → 亮 2，这个坑踩过）。
        by_device = bool(device_code)
        dw = f" AND device_code = {ph}" if by_device else (f" AND device_type = {ph}" if dtype else "")
        # ⚠️ 这里**只放 dw 对应的那个值**：SQL 里的 `tenant_code = {ph}` 已经单独占一个占位符，
        #    早先把 tenant_code 也塞进 dargs 会导致 "not all arguments converted"（实测 500）。
        dargs = (code,) if by_device else ((dtype,) if dtype else ())

        #: 「当日」取**数据最全的那一天**，而不是 max(ts) 那一天。
        #: 实测坑：`max(ts::date)` 可能只落在一台设备上报的稀疏日（于是"亮"=2、亮灯率=0），
        #: 而按上报行数最多的那天聚合才代表这一类设备的真实日常水平。
        best_day = (f"(SELECT ts::date FROM qa_device_telemetry "
                    f"WHERE tenant_code = {ph} AND metric = {ph}{dw} "
                    f"GROUP BY 1 ORDER BY count(*) DESC, ts::date DESC LIMIT 1)")

        def agg(metric, how="day_sum"):
            """按指标的真实语义聚合（**这几个口径踩过坑，别改回去**）。

            这些指标在库里是**按天的序列**（`light_on_count` 8,640 行 = 288 根灯杆 × 30 天），
            不是"一个设备一条最新值"。所以：
              day_sum 当日合计（"亮"= 代表性一天的全范围点亮数）
              day_avg 当日均值（"亮灯率"）
              total   区间累计（"满灭次数统计"kWh —— 每条是当日电量，累计才对得上）
            """
            if how == "total":
                cur.execute(f"""SELECT sum(value) AS v, min(unit) AS u, max(ts) AS t
                                  FROM qa_device_telemetry
                                 WHERE tenant_code = {ph} AND metric = {ph}{dw}""",
                            (tenant_code, metric) + dargs)
            elif how == "day_avg":
                cur.execute(f"""SELECT round(avg(value)::numeric, 2) AS v, min(unit) AS u,
                                       max(ts) AS t
                                  FROM qa_device_telemetry
                                 WHERE tenant_code = {ph} AND metric = {ph}{dw}
                                   AND ts::date = {best_day}""",
                            (tenant_code, metric) + dargs + (tenant_code, metric) + dargs)
            else:  # day_sum
                cur.execute(f"""SELECT sum(value) AS v, min(unit) AS u, max(ts) AS t
                                  FROM qa_device_telemetry
                                 WHERE tenant_code = {ph} AND metric = {ph}{dw}
                                   AND ts::date = {best_day}""",
                            (tenant_code, metric) + dargs + (tenant_code, metric) + dargs)
            r = cur.fetchone()
            # ★ 没有数据时必须返回 None，**不能**返回 `_f(None, 2)`（那是 0.0）——
            #   否则上层 `if upt_v is None: 用 亮/(亮+灭) 兜底` 永远不会触发，
            #   灯杆这类没有 uptime_pct 指标的类型会显示成"亮灯率 0%"（实测踩过）。
            if not r or r["v"] is None:
                return (None, _s(r["u"]) if r else "", "")
            return (_f(r["v"], 2), _s(r["u"]), str(r["t"] or ""))

        def evcount(etype):
            cur.execute(f"""SELECT count(*) AS n FROM qa_device_event
                             WHERE tenant_code = {ph} AND event_type = {ph}{dw}""",
                        (tenant_code, etype) + dargs)
            return _i(cur.fetchone()["n"])

        on_v, on_u, on_ts = agg("light_on_count", "day_sum")
        upt_v, _, _ = agg("uptime_pct", "day_avg")
        kwh_v, kwh_u, kwh_ts = agg("power_kwh", "total")

        # 「灭」用**掉线事件数**（`light_off` / `light_off_detected`）：
        # `light_off_count` 这个遥测列在库里恒为 0（实测），拿它当"灭"会永远显示 0。
        off = evcount("light_off") + evcount("light_off_detected")
        if not off:
            off_v, _, _ = agg("light_off_count", "day_sum")
            off = off_v or 0

        if upt_v is None and on_v:
            denom = (on_v or 0) + (off or 0)
            upt_v = round((on_v or 0) / denom * 100, 1) if denom else None

        cur.execute(f"""SELECT count(*) AS n FROM qa_facility_device
                         WHERE tenant_code = {ph} AND status = 'fault'{dw}""",
                    (tenant_code,) + dargs)
        fault_dev = _i(cur.fetchone()["n"])
        # 「故障」= 台账里 status='fault' 的设备 + 各类故障事件。
        # 摄像头那类没有 light_off 事件，但 `camera_offline`(65) / `power_fail` / `device_damaged`
        # 就是它们的故障；不含进来的话非照明类设施的"故障"会恒为 0（实测 License Plate Reader 全 0）。
        fault = fault_dev + sum(evcount(t) for t in
                                ("device_fault", "device_damaged", "camera_offline", "power_fail"))

        series = []
        cur.execute(f"""SELECT to_char(ts, 'YYYY-MM-DD') AS d, round(sum(value)::numeric, 1) AS kwh
                          FROM qa_device_telemetry
                         WHERE tenant_code = {ph} AND metric = 'power_kwh'{dw}
                         GROUP BY 1 ORDER BY 1""", (tenant_code,) + dargs)
        series = [{"ts": _s(x["d"]), "kwh": _f(x["kwh"], 1)} for x in cur.fetchall()]

        latest_ts = max([t for t in (on_ts, kwh_ts) if t] or [""])
        return {
            "tenant_code": tenant_code, "lang": lg,
            "device": {
                "device_code": code,
                "device_type": dtype,
                "device_type_name": _device_type_name(cur, dtype, lg) if dtype else "",
                "asset_code": asset, "road_name": road, "stake": stake,
                "provider": provider,
                "provider_name": _provider_name(cur, provider, lg, tenant_code),
                "longitude": lon, "latitude": lat,
            },
            "metrics": [
                {"key": "on", "value": on_v, "unit": on_u or "", "tone": "warn"},
                {"key": "off", "value": off, "unit": "", "tone": "danger"},
                {"key": "uptime_pct", "value": upt_v, "unit": "%", "tone": "ok"},
                {"key": "fault", "value": fault, "unit": "", "tone": "muted"},
            ],
            "energy": {"label": "满灭次数统计", "value": kwh_v, "unit": kwh_u or "kWh",
                       "date": latest_ts[:10]},
            "series": series,
        }
    finally:
        conn.close()


#: LCMS 6 轴（按病种占比取前 6）——展示名三语内建表；数量口径来自 qa_lcms_disease_count
LCMS_AXIS_I18N = {
    "rut": {"zh": "车辙", "en": "Rutting", "ar": "التخدد"},
    "long": {"zh": "纵向裂缝", "en": "Longitudinal crack", "ar": "شق طولي"},
    "ravl": {"zh": "剥落", "en": "Ravelling", "ar": "تفتت"},
    "depr": {"zh": "沉陷", "en": "Depression", "ar": "هبوط"},
    "tran": {"zh": "横向裂缝", "en": "Transverse crack", "ar": "شق عرضي"},
    "allg": {"zh": "龟裂", "en": "Alligator crack", "ar": "تشقق شبكي"},
    "patc": {"zh": "修补", "en": "Patch", "ar": "ترقيع"},
    "bled": {"zh": "泛油", "en": "Bleeding", "ar": "نزف"},
    "poth": {"zh": "坑槽", "en": "Pothole", "ar": "حفرة"},
}


def lcms_radar(tenant_code: str, *, road_name="", segment_code="", lang="", top=6) -> dict:
    """LCMS 雷达：6 轴 = LCMS 病种占比（真数据 `qa_lcms_disease_count`）。

    `value` = 该病种计数 / 该范围内所有病种计数之和（0~1，前端直接当雷达半径用）。
    另附 `lcms_score` / `lcms_weighted` / `lcms_density`（来自 `qa_road_condition`）。
    """
    ph = _ph()
    lg = _norm_lang(lang)
    conn = db.get_conn()
    try:
        cur = db.dict_cursor(conn)
        if segment_code:
            gw, gargs = f" AND segment_code = {ph}", (tenant_code, segment_code)
        elif road_name:
            gw, gargs = f" AND road_name = {ph}", (tenant_code, road_name)
        else:
            gw, gargs = "", (tenant_code,)

        cur.execute(f"""SELECT disease_code, sum(count_value) AS s
                          FROM qa_lcms_disease_count
                         WHERE tenant_code = {ph}{gw}
                         GROUP BY 1 HAVING sum(count_value) > 0
                         ORDER BY s DESC""", gargs)
        rows = cur.fetchall()
        total = sum(_f(r["s"], 4) for r in rows) or 0.0
        axes = [{
            "code": _s(r["disease_code"]),
            "name": _t_builtin(LCMS_AXIS_I18N, _s(r["disease_code"]), lg) or _s(r["disease_code"]),
            "value": round(_f(r["s"], 4) / total, 4) if total else 0.0,
            "count": round(_f(r["s"], 4), 4),
        } for r in rows[: max(3, min(12, _i(top, 6) or 6))]]

        cur.execute(f"""SELECT round(avg(lcms_score)::numeric,2) AS sc,
                               round(avg(lcms_weighted)::numeric,3) AS w,
                               round(avg(lcms_density)::numeric,3) AS d
                          FROM qa_road_condition
                         WHERE tenant_code = {ph}{gw.replace('segment_code', 'segment_code')}""", gargs)
        agg = cur.fetchone() or {}
        return {"tenant_code": tenant_code, "lang": lg, "road_name": road_name,
                "segment_code": segment_code, "axes": axes, "axes_total": len(rows),
                "lcms_score": _f(agg.get("sc"), 2),
                "lcms_weighted": _f(agg.get("w"), 3),
                "lcms_density": _f(agg.get("d"), 3)}
    finally:
        conn.close()
