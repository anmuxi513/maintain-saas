/**
 * planning 页面词条。
 *
 * 契约（见 ../business.js 头部注释，验收脚本会断言）：
 *   · key 前缀固定 `plan.`（**前缀写在 key 里**，如 `'plan.title'`）；三语 key 集合必须完全一致；
 *   · 只放界面文案，数据值（后端返回的名字/金额/路名/用户输入）不进词条；
 *   · 占位符 `{name}`；缺失会回退中文再回退 key。
 *
 * 说明：公路等级 / 路面类型的**选项文本**属于界面文案（下拉里给人看的），
 * 词条只用于显示；其 `value` 仍是原中文枚举（接口参数不变）。
 */
export default {
  zh: {
    'plan.title': '养护规划',
    'plan.desc': 'JTG/T 5310-2026 · 输入路网技术状况 → 养护需求分析 → 项目库（规范 5.6 / 6.3）',
    'plan.needsBadge': '需求 {n} 项',

    /* 输入：路网路段技术状况 */
    'plan.inputTitle': '路网路段技术状况',
    'plan.addSegment': '+ 添加路段',
    'plan.colSegId': '路段编号',
    'plan.colRoadClass': '公路等级',
    'plan.colRoadType': '路面类型',
    'plan.colLength': '长度(km)',
    'plan.segIdPlaceholder': '如 S101-K0',
    'plan.removeSegment': '删除路段',

    /* 公路等级（选项显示文本） */
    'plan.roadClassHighway': '高速',
    'plan.roadClassL1': '一级',
    'plan.roadClassL2': '二级',
    'plan.roadClassL3': '三级',
    'plan.roadClassL4': '四级',

    /* 路面类型（选项显示文本） */
    'plan.roadTypeAsphalt': '沥青',
    'plan.roadTypeCement': '水泥',

    /* 操作按钮与错误提示 */
    'plan.analyze': '① 养护需求分析',
    'plan.analyzing': '分析中…',
    'plan.buildProjects': '② 生成项目库',
    'plan.building': '生成中…',
    'plan.analyzeFailed': '需求分析失败：{msg}',
    'plan.projectsFailed': '项目库生成失败：{msg}',

    /* 输出：需求清单 */
    'plan.needsTitle': '养护需求清单',
    'plan.totalNeeds': '共 {n} 项',
    'plan.colSegment': '路段',
    'plan.colClassType': '等级/类型',
    'plan.colIndicator': '触发指标',
    'plan.colIndicatorValue': '指标值',
    'plan.colThreshold': '阈值',
    'plan.colNeedType': '需求类型',
    'plan.colCountermeasure': '对策',
    'plan.colQuantity': '工程量',
    'plan.colFunds': '资金(万)',

    /* 输出：项目库 */
    'plan.projectsTitle': '养护工程项目库',
    'plan.projectsHint': '按优先级排序（规范 6.3）',
    'plan.colPriority': '优先级',
    'plan.colPlanYear': '计划年份',
    'plan.colReason': '排序理由',
  },

  en: {
    'plan.title': 'Maintenance Planning',
    'plan.desc': 'JTG/T 5310-2026 · Enter road network condition → Maintenance needs analysis → Project library (Spec. 5.6 / 6.3)',
    'plan.needsBadge': '{n} needs',

    /* Input: road network segments */
    'plan.inputTitle': 'Road Network Segment Condition',
    'plan.addSegment': '+ Add segment',
    'plan.colSegId': 'Segment ID',
    'plan.colRoadClass': 'Road class',
    'plan.colRoadType': 'Pavement type',
    'plan.colLength': 'Length (km)',
    'plan.segIdPlaceholder': 'e.g. S101-K0',
    'plan.removeSegment': 'Delete segment',

    /* Road class (option labels) */
    'plan.roadClassHighway': 'Expressway',
    'plan.roadClassL1': 'Class I',
    'plan.roadClassL2': 'Class II',
    'plan.roadClassL3': 'Class III',
    'plan.roadClassL4': 'Class IV',

    /* Pavement type (option labels) */
    'plan.roadTypeAsphalt': 'Asphalt',
    'plan.roadTypeCement': 'Cement',

    /* Actions and errors */
    'plan.analyze': '① Maintenance needs analysis',
    'plan.analyzing': 'Analyzing…',
    'plan.buildProjects': '② Build project library',
    'plan.building': 'Building…',
    'plan.analyzeFailed': 'Needs analysis failed: {msg}',
    'plan.projectsFailed': 'Project library generation failed: {msg}',

    /* Output: needs list */
    'plan.needsTitle': 'Maintenance Needs List',
    'plan.totalNeeds': '{n} items',
    'plan.colSegment': 'Segment',
    'plan.colClassType': 'Class / type',
    'plan.colIndicator': 'Trigger indicator',
    'plan.colIndicatorValue': 'Indicator value',
    'plan.colThreshold': 'Threshold',
    'plan.colNeedType': 'Need type',
    'plan.colCountermeasure': 'Countermeasure',
    'plan.colQuantity': 'Quantity',
    'plan.colFunds': 'Funds (10k)',

    /* Output: project library */
    'plan.projectsTitle': 'Maintenance Project Library',
    'plan.projectsHint': 'Sorted by priority (Spec. 6.3)',
    'plan.colPriority': 'Priority',
    'plan.colPlanYear': 'Planned year',
    'plan.colReason': 'Ranking reason',
  },

  ar: {
    'plan.title': 'تخطيط الصيانة',
    'plan.desc': 'JTG/T 5310-2026 · أدخل الحالة الفنية لشبكة الطرق → تحليل احتياجات الصيانة → مكتبة المشاريع (اللائحة 5.6 / 6.3)',
    'plan.needsBadge': 'الاحتياجات: {n}',

    /* الإدخال: قطاعات شبكة الطرق */
    'plan.inputTitle': 'الحالة الفنية لقطاعات شبكة الطرق',
    'plan.addSegment': '+ إضافة قطاع',
    'plan.colSegId': 'رقم القطاع',
    'plan.colRoadClass': 'فئة الطريق',
    'plan.colRoadType': 'نوع الرصف',
    'plan.colLength': 'الطول (كم)',
    'plan.segIdPlaceholder': 'مثال S101-K0',
    'plan.removeSegment': 'حذف القطاع',

    /* فئة الطريق (نص الخيار) */
    'plan.roadClassHighway': 'طريق سريع',
    'plan.roadClassL1': 'الفئة الأولى',
    'plan.roadClassL2': 'الفئة الثانية',
    'plan.roadClassL3': 'الفئة الثالثة',
    'plan.roadClassL4': 'الفئة الرابعة',

    /* نوع الرصف (نص الخيار) */
    'plan.roadTypeAsphalt': 'أسفلتي',
    'plan.roadTypeCement': 'أسمنتي',

    /* الإجراءات والأخطاء */
    'plan.analyze': '① تحليل احتياجات الصيانة',
    'plan.analyzing': 'جارٍ التحليل…',
    'plan.buildProjects': '② إنشاء مكتبة المشاريع',
    'plan.building': 'جارٍ الإنشاء…',
    'plan.analyzeFailed': 'فشل تحليل الاحتياجات: {msg}',
    'plan.projectsFailed': 'فشل إنشاء مكتبة المشاريع: {msg}',

    /* المخرجات: قائمة الاحتياجات */
    'plan.needsTitle': 'قائمة احتياجات الصيانة',
    'plan.totalNeeds': 'الإجمالي: {n}',
    'plan.colSegment': 'القطاع',
    'plan.colClassType': 'الفئة / النوع',
    'plan.colIndicator': 'المؤشر المُحفِّز',
    'plan.colIndicatorValue': 'قيمة المؤشر',
    'plan.colThreshold': 'الحد',
    'plan.colNeedType': 'نوع الاحتياج',
    'plan.colCountermeasure': 'الإجراء',
    'plan.colQuantity': 'الكمية',
    'plan.colFunds': 'التمويل (عشرة آلاف)',

    /* المخرجات: مكتبة المشاريع */
    'plan.projectsTitle': 'مكتبة مشاريع الصيانة',
    'plan.projectsHint': 'مرتبة حسب الأولوية (اللائحة 6.3)',
    'plan.colPriority': 'الأولوية',
    'plan.colPlanYear': 'السنة المخططة',
    'plan.colReason': 'سبب الترتيب',
  },
}
