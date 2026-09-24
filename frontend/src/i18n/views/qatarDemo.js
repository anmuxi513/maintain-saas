/**
 * 卡塔尔演示大屏（唯一地址 `/#/screen`）页面词条 —— 独立命名空间前缀 `qd.`。
 *
 * 为什么用 `qd.` 而不是 `qa.`：`views/qatar.js`（阶段 7 的 /maintenance、/facility）已经占用
 * `qa.` 前缀；business.js 合并时**同名 key 会判为冲突并 console.error**，所以本页必须另起前缀。
 *
 * 三语 key 集合由**同一份行数组**生成（[key, zh, en, ar]），构造上不可能缺翻。
 *
 * 与后端的分工（重要）：
 *   枚举/实体显示名（病害名、严重程度、状态、方案类型、成因维度、主病害名、设施类别、
 *   设施状态、设备类型、专业类别…）**一律用接口按 lang 解析好的 `*_name` 字段**，不进本表；
 *   本表只放**界面文案**（标题、表头、按钮、空态、统计项名、图层名）。
 *   唯一例外是后端未本地化的三处：
 *     ① `plans[].method` / `plan_name`（EN/AR 下仍是中文）→ **不展示**；
 *     ② `/qa/facility/links` 的 `unit_zh`（恒中文）与 `/cockpit/diseases` 的 `note`（恒中文）
 *        → **不展示**（实测见 local/backup/oneoff/_qd2_probe/_langsafety.txt）；
 *     ③ 资源行里的中文计量单位（人/台/把/辆）→ 走 `qd.unit.*` 映射。
 *   否则 EN/AR 页面会出现中文残留（验收硬要求「零 CJK 残留」）。
 *
 * ★ 第二轮改版（2026-09）：**去掉所有说明性文案**。判定口径见
 *   `docs/卡塔尔演示大屏-改版需求-第二轮.md` §2：页面上只允许出现
 *   字段名 / 数值 / 单位 / 枚举名 / 操作词。因此：
 *     · 顶栏副标题（原 `qd.subtitle`）整行删除；
 *     · 右下衰减卡的「37 个月点来自 /qa/predict（qa_predict_index，后端模型推算）」
 *       （原 `qd.decay.note`）整行删除；
 *     · 各卡片原来那些"这张图讲什么 / 数据来自哪 / 怎么算"的小字**全部换成结果数据**
 *       （`qd.count.*`，形如「6 轴」「4 条」「12 个月」）；
 *     · 底部曲线标题里的「点击曲线上的点 → 相机飞向该桩号（联动地图）」整行删除。
 */

/** [key, zh, en, ar] */
const ROWS = [
  /* ---------------- 通用 ---------------- */
  ['qd.common.loading', '加载中…', 'Loading…', 'جارٍ التحميل…'],
  ['qd.common.empty', '暂无数据', 'No data', 'لا توجد بيانات'],
  ['qd.common.na', '—', '—', '—'],
  ['qd.common.error', '接口异常：{error}', 'API error: {error}', 'خطأ في الواجهة: {error}'],
  ['qd.common.enabled', '已开启', 'On', 'مُفعّل'],
  ['qd.common.total', '共 {n} 条', '{n} records', 'الإجمالي {n}'],
  ['qd.unit.km', 'km', 'km', 'كم'],
  ['qd.unit.m', 'm', 'm', 'م'],
  ['qd.unit.m2', 'm²', 'm²', 'م²'],
  ['qd.unit.qar', 'QAR', 'QAR', 'ريال قطري'],
  /* 结果数据口径的小字（替代原来的说明性文案：数值 + 单位，不是解释句） */
  ['qd.count.axes', '{n} 轴', '{n} axes', '{n} محاور'],
  ['qd.count.items', '{n} 项', '{n} items', '{n} عناصر'],
  ['qd.count.lines', '{n} 条', '{n} lines', '{n} خطوط'],
  ['qd.count.months', '{n} 个月', '{n} months', '{n} أشهر'],
  ['qd.count.roads', '{n} 条', '{n} roads', '{n} طريقًا'],
  ['qd.count.devices', '{n} 台', '{n} units', '{n} وحدة'],
  ['qd.count.records', '{n} 条', '{n} records', '{n} سجلًا'],

  /* ---------------- 顶栏 ---------------- */
  ['qd.title', '卡塔尔路网养护决策演示大屏', 'Qatar Road Network Maintenance Cockpit', 'لوحة قرارات صيانة شبكة الطرق في قطر'],
  ['qd.lang.aria', '语言切换', 'Language switch', 'تبديل اللغة'],
  ['qd.view.aria', '地图视角', 'Map view', 'منظور الخريطة'],
  ['qd.view.3d', '3D', '3D', 'ثلاثي'],
  ['qd.view.2d', '2D', '2D', 'ثنائي'],
  ['qd.view.3dTitle', '三维近景（贴地路网面覆盖）', 'Close-range 3D (ground-plane road coverage)', 'عرض ثلاثي قريب (تغطية أرضية للشبكة)'],
  ['qd.view.2dTitle', '二维栅格俯视', 'Raster top-down 2D', 'عرض ثنائي من الأعلى'],
  ['qd.dataAt', '数据时点', 'Data as of', 'تاريخ البيانات'],
  ['qd.dataLoading', '正在加载路网 / 病害 / 成因数据…', 'Loading network / defects / cause data…', 'جارٍ تحميل بيانات الشبكة والعيوب والأسباب…'],
  ['qd.dataNotReady', '数据尚未就绪，请稍后重试', 'Data not ready yet — please retry shortly', 'البيانات غير جاهزة بعد — أعد المحاولة بعد قليل'],
  /* 顶部统计条 6 项（数据来自 /qa/dashboard.stats，键名与验收句柄一致） */
  ['qd.stat.roads', '路数', 'Roads', 'الطرق'],
  ['qd.stat.defects', 'AI病害识别', 'AI defects', 'عيوب الذكاء الاصطناعي'],
  ['qd.stat.manual', '人工巡检', 'Manual inspections', 'الفحص اليدوي'],
  ['qd.stat.facilities', '设施总数', 'Facilities', 'المرافق'],
  ['qd.stat.special', '特殊设施', 'Special facilities', 'المرافق الخاصة'],
  ['qd.stat.avg_final', '平均综合评分', 'Avg. composite', 'متوسط الدرجة المركبة'],
  /* 顶栏控件组 */
  ['qd.ctrl.resetView', '重置视角', 'Reset view', 'إعادة ضبط العرض'],
  ['qd.ctrl.resetViewTitle', '相机回到卡塔尔路网初始框选', 'Camera returns to the Qatar network framing', 'تعود الكاميرا إلى تأطير الشبكة القطري'],
  ['qd.ctrl.facilityModel', '设施模型', 'Facility models', 'نماذج المرافق'],
  ['qd.ctrl.facilityModelOff', '三维设施模型资源未就绪（引擎侧未接入卡塔尔点位）', 'Facility 3D models unavailable (engine side not wired for Qatar)', 'نماذج المرافق ثلاثية الأبعاد غير متاحة'],
  /* 顶栏「后台管理」入口（本轮新增）：跳管理后台首屏 `/chat` */
  ['qd.ctrl.admin', '后台管理', 'Admin', 'لوحة التحكم'],
  ['qd.ctrl.adminTitle', '进入养护管理后台', 'Open the maintenance admin console', 'افتح لوحة تحكم الصيانة'],
  ['qd.ctrl.colorBy', '上色口径', 'Colour by', 'التلوين حسب'],
  /* ★ 第五轮（§4）：头部「地图控件」按钮（6 图层开关 + 上色口径 + 底图收进一个弹出面板） */
  ['qd.ctrl.mapControls', '地图控件', 'Map controls', 'عناصر الخريطة'],
  ['qd.ctrl.mapPanelAria', '地图控件面板', 'Map controls panel', 'لوحة عناصر الخريطة'],
  ['qd.ctrl.basemap', '底图', 'Basemap', 'الخريطة الأساسية'],
  ['qd.ctrl.basemapTitle', '底图：引擎贴图源，本页不可切换', 'Basemap: engine tileset, not switchable here', 'الخريطة الأساسية: مصدر المحرك، غير قابل للتبديل هنا'],
  ['qd.color.score_final', '综合评分', 'Composite score', 'الدرجة المركبة'],
  ['qd.color.pci', 'PCI', 'PCI', 'PCI'],
  /* 第三轮：文案对齐参考图 ③ 的选项名（原「AI病害数」→「病害数」；key 与含义不变） */
  ['qd.color.defect_count', '病害数', 'Defects', 'العيوب'],
  /* 图层选择条 6 项 */
  ['qd.layer.title', '地图内容', 'Map layers', 'طبقات الخريطة'],
  ['qd.layer.heat', '病害热力', 'Defect heatmap', 'الخريطة الحرارية للعيوب'],
  ['qd.layer.disease', '病害点', 'Defect points', 'نقاط العيوب'],
  ['qd.layer.manual', '人工巡检', 'Manual inspections', 'الفحص اليدوي'],
  ['qd.layer.facility', '设施点', 'Facility points', 'نقاط المرافق'],
  ['qd.layer.special', '特殊设施', 'Special facilities', 'المرافق الخاصة'],
  ['qd.layer.road', '路网', 'Road network', 'شبكة الطرق'],

  /* ---------------- 左栏：标签 / 子标签 ---------------- */
  ['qd.tab.road', '路网功能', 'Network', 'الشبكة'],
  ['qd.tab.disease', '病害功能', 'Defects', 'العيوب'],
  ['qd.tab.facility', '设施功能', 'Facilities', 'المرافق'],
  ['qd.subtab.ai', 'AI道路病害识别数据管理', 'AI road defect data', 'بيانات عيوب الطرق بالذكاء الاصطناعي'],
  ['qd.subtab.manual', '人工巡检数据管理', 'Manual inspection data', 'بيانات الفحص اليدوي'],
  ['qd.subtab.inventory', '设施盘点', 'Asset inventory', 'جرد الأصول'],
  ['qd.subtab.status', '设施状态监控', 'Device status', 'حالة الأجهزة'],
  ['qd.subtab.links', '特殊设施数据链接', 'Special facility links', 'روابط المرافق الخاصة'],

  /* ---------------- 搜索框 ---------------- */
  ['qd.search.road', '搜索道路…', 'Search roads…', 'ابحث عن طريق…'],
  ['qd.search.disease', '搜索病害 / 资产 / 缺陷…', 'Search defect / asset…', 'ابحث عن العيب أو الأصل…'],
  ['qd.search.manual', '搜索桩号 / 资产 / 缺陷…', 'Search stake / asset / defect…', 'ابحث عن الموقع أو الأصل أو العيب…'],
  ['qd.search.facility', '搜索设备 / 类型…', 'Search device / type…', 'ابحث عن جهاز أو نوع…'],

  /* ---------------- 左栏：路网 ---------------- */
  /* 第六轮新增：左栏"筛选/类别"分区卡的标题（分区卡现在可折叠，必须有个标题可点） */
  ['qd.zone.filters', '筛选与类别', 'Filters & categories', 'التصفية والفئات'],
  ['qd.left.roads', '道路列表', 'Road list', 'قائمة الطرق'],
  ['qd.left.roadsSub', '{n} 条道路', '{n} roads', '{n} طريقًا'],
  ['qd.left.defects', '病害列表', 'Defect list', 'قائمة العيوب'],
  ['qd.left.defectsSub', '当前路段 {segment}', 'Segment {segment}', 'المقطع {segment}'],
  ['qd.col.road', '路段名称', 'Road', 'الطريق'],
  ['qd.col.org', '管理单位', 'Authority', 'الجهة المشرفة'],
  ['qd.col.length', '长度', 'Length', 'الطول'],
  ['qd.col.unrepaired', '未修复', 'Pending', 'غير مُصلَح'],
  ['qd.col.pci', 'PCI', 'PCI', 'PCI'],
  ['qd.col.stake', '桩号', 'Stake', 'الموقع'],
  ['qd.col.asset', '资产', 'Asset', 'الأصل'],
  ['qd.col.disease', '病害名称', 'Defect', 'العيب'],
  ['qd.col.status', '状态', 'Status', 'الحالة'],
  ['qd.col.severity', '严重程度', 'Severity', 'الخطورة'],
  ['qd.left.defectTotal', '{n} 个病害', '{n} defects', '{n} عيبًا'],
  ['qd.left.manualTotal', '{n} 条巡检记录', '{n} inspections', '{n} فحصًا'],
  /* ★ 第五轮（布局重构 §2）：左栏第三段「该路上的病害点列表」用的两条词条 */
  ['qd.left.roadDefects', '{road} 路上的病害点', 'Defects on {road}', 'العيوب على {road}'],
  ['qd.left.pickRoad', '选择上方路段以查看其病害点', 'Select a road above to see its defects', 'اختر طريقًا في الأعلى لعرض عيوبه'],
  /* 路网行的副行：{seg}路段 · {len} km · AI病害 {def} · 人工巡检 {man} */
  ['qd.road.meta', '{seg}路段 · {len} km · AI病害 {def} · 人工巡检 {man}',
    '{seg} segments · {len} km · AI defects {def} · Manual {man}',
    '{seg} مقطعًا · {len} كم · عيوب {def} · فحص يدوي {man}'],
  ['qd.badge.final', '综合 {v}', 'Score {v}', 'الدرجة {v}'],
  ['qd.badge.pci', 'PCI {v}', 'PCI {v}', 'PCI {v}'],

  /* ---------------- 左栏：设施 ---------------- */
  ['qd.fac.category', '设施类别', 'Facility categories', 'فئات المرافق'],
  ['qd.fac.provider', '提供方', 'Provider', 'المزوّد'],
  ['qd.fac.device', '设备码', 'Device code', 'رمز الجهاز'],
  ['qd.fac.type', '类型', 'Type', 'النوع'],
  ['qd.fac.openDefects', '缺陷', 'Defects', 'العيوب'],
  ['qd.fac.categoryTitle', '类别', 'Category', 'الفئة'],
  ['qd.fac.specialTitle', '特殊设施类别', 'Special facility categories', 'فئات المرافق الخاصة'],

  /* ---------------- 底部曲线 ---------------- */
  ['qd.bottom.title', '桩号病害曲线', 'Defect curve by stake', 'منحنى العيوب حسب الموقع'],
  ['qd.bottom.sub', '{n} 个桩号点 · 峰值 {peak}', '{n} stake points · peak {peak}', '{n} نقطة · الذروة {peak}'],
  ['qd.bottom.flew', '已飞向 {road} {stake}（病害 {count} 个）', 'Flew to {road} {stake} ({count} defects)', 'تم الانتقال إلى {road} {stake} ({count} عيبًا)'],

  /* ---------------- 右栏：病害级 ---------------- */
  ['qd.right.disease', '病害级分析', 'Defect-level analysis', 'تحليل مستوى العيب'],
  ['qd.right.segment', '路段级分析', 'Segment-level analysis', 'تحليل مستوى المقطع'],
  ['qd.panel.radar.title', '成因分析雷达', 'Cause radar', 'رادار الأسباب'],
  ['qd.panel.confidence.title', '成因置信度', 'Cause confidence', 'ثقة الأسباب'],
  ['qd.panel.cause.title', '文字成因分析', 'Cause narrative', 'السرد التحليلي للأسباب'],
  ['qd.panel.plans.title', '建议养护方案与造价', 'Recommended plans & cost', 'الخطط الموصى بها والتكلفة'],
  ['qd.panel.plans.sub', '经济型 / 性能型 / 长远型', 'Economic / Performance / Long-term', 'اقتصادي / أداء / طويل الأجل'],
  ['qd.panel.evolution.title', '未来 1 年演化预测', 'Next-12-month evolution', 'تطور الأشهر الاثني عشر القادمة'],
  ['qd.panel.trend.title', '历史病害 × 气候 / 交通', 'Historical defects × climate / traffic', 'العيوب التاريخية × المناخ / المرور'],
  ['qd.panel.slices.title', '百米桩切分方案', '100 m slice plan', 'خطة تقطيع 100 م'],
  ['qd.panel.decay.title', '养护后未来 3 年衰减', '3-year decay after treatment', 'التدهور خلال 3 سنوات بعد المعالجة'],

  /* ---------------- 右栏：路网分析（随「路网功能」标签） ---------------- */
  ['qd.right.road', '路网分析', 'Network analysis', 'تحليل الشبكة'],
  /* ★ 第五轮（§6）：右栏小卡的折叠 / 展开按钮（只在 aria-label，不进可见文本） */
  ['qd.card.collapse', '收起', 'Collapse', 'طيّ'],
  ['qd.card.expand', '展开', 'Expand', 'توسيع'],
  ['qd.panel.score.title', '综合评分构成', 'Composite score breakdown', 'مكوّنات الدرجة المركبة'],
  ['qd.panel.grades.title', '等级分布', 'Grade distribution', 'توزيع التقييم'],
  ['qd.panel.tiers.title', '分数分档区间表', 'Score tier table', 'جدول فئات الدرجات'],
  ['qd.score.count', '病害数', 'Defects', 'العيوب'],
  ['qd.score.pci', 'PCI', 'PCI', 'PCI'],
  ['qd.score.lcms', 'LCMS', 'LCMS', 'LCMS'],
  ['qd.score.final', '综合评分', 'Composite', 'مركّبة'],
  ['qd.grade.excellent', '优', 'Excellent', 'ممتاز'],
  ['qd.grade.good', '良', 'Good', 'جيد'],
  ['qd.grade.fair', '中', 'Fair', 'متوسط'],
  ['qd.grade.poor', '次', 'Poor', 'ضعيف'],
  ['qd.grade.bad', '差', 'Bad', 'سيئ'],
  ['qd.tier.basis', '分档基准 {basis}', 'Tier basis: {basis}', 'أساس الفئة: {basis}'],
  ['qd.tier.range', '区间', 'Range', 'النطاق'],
  ['qd.tier.level', '档位', 'Tier', 'الفئة'],
  ['qd.tier.green', '绿', 'Green', 'أخضر'],
  ['qd.tier.yellow', '黄', 'Amber', 'كهرماني'],
  ['qd.tier.red', '红', 'Red', 'أحمر'],
  ['qd.tier.roads', '路数', 'Roads', 'الطرق'],
  /* ★第八轮：分档区间表的计数单位改成**段**（地图上色是按 1020 个段铺的，
     用"路数"做图例解释不了地图；改成段后切「综合评分」与「等级分布」卡逐档一致）。 */
  ['qd.tier.segments', '段数', 'Segments', 'المقاطع'],
  /* ★第八轮：路灯照明（「地图控件」面板里的日光档 + 当前状态字） */
  ['qd.light.title', '路灯照明', 'Street lighting', 'إضاءة الشوارع'],
  ['qd.light.auto', '自动', 'Auto', 'تلقائي'],
  ['qd.light.day', '白天', 'Day', 'نهار'],
  ['qd.light.night', '夜间', 'Night', 'ليل'],
  ['qd.road.current', '当前道路', 'Current road', 'الطريق الحالي'],
  ['qd.road.network', '全网', 'Whole network', 'كامل الشبكة'],

  /* ---------------- 右栏：设施分析（随「设施功能」标签） ---------------- */
  ['qd.right.facility', '设施分析', 'Facility analysis', 'تحليل المرافق'],
  ['qd.panel.facCategory.title', '类别构成', 'Category composition', 'تركيبة الفئات'],
  ['qd.panel.facStatus.title', '状态分布', 'Status distribution', 'توزيع الحالة'],
  ['qd.panel.facDefect.title', '缺陷构成', 'Defect composition', 'تركيبة العيوب'],
  ['qd.panel.facAlert.title', '告警清单', 'Alert list', 'قائمة التنبيهات'],
  ['qd.panel.facTelemetry.title', '设备遥测摘要', 'Device telemetry', 'ملخص القياسات'],
  ['qd.fac.metric', '指标', 'Metric', 'المؤشر'],
  ['qd.fac.value', '数值', 'Value', 'القيمة'],
  ['qd.fac.events', '事件数', 'Events', 'الأحداث'],
  ['qd.fac.heartbeat', '最后心跳', 'Last heartbeat', 'آخر نبضة'],
  ['qd.fac.noDevice', '未选设备', 'No device selected', 'لم يتم اختيار جهاز'],
  ['qd.status.normal', '正常', 'Normal', 'عادي'],
  ['qd.status.warning', '预警', 'Warning', 'تحذير'],
  ['qd.status.fault', '故障', 'Fault', 'عطل'],
  ['qd.status.offline', '离线', 'Offline', 'غير متصل'],

  /* ---------------- 方案与资源 ---------------- */
  ['qd.plan.type.economic', '经济型', 'Economic', 'اقتصادي'],
  ['qd.plan.type.performance', '性能型', 'Performance', 'أداء'],
  ['qd.plan.type.longterm', '长远型', 'Long-term', 'طويل الأجل'],
  ['qd.plan.unitCost', '单价', 'Unit cost', 'سعر الوحدة'],
  ['qd.plan.durability', '耐久', 'Durability', 'المتانة'],
  ['qd.plan.pciGain', 'PCI 增益', 'PCI gain', 'مكسب PCI'],
  ['qd.plan.amount', '造价', 'Amount', 'المبلغ'],
  ['qd.plan.years', '{n} 年', '{n} yr', '{n} سنة'],
  ['qd.plan.resources', '投入清单', 'Resources', 'الموارد'],
  ['qd.plan.noAmount', '—', '—', '—'],
  ['qd.res.labor', '人力', 'Labour', 'العمالة'],
  ['qd.res.tools', '工具', 'Tools', 'الأدوات'],
  ['qd.res.equipment', '器械', 'Equipment', 'المعدات'],
  ['qd.res.materials', '材料', 'Materials', 'المواد'],
  ['qd.unit.person', '人', 'person', 'شخص'],
  ['qd.unit.machine', '台', 'unit', 'وحدة'],
  ['qd.unit.piece', '把 / 件', 'pcs', 'قطعة'],
  ['qd.unit.vehicle', '辆', 'vehicle', 'مركبة'],
  ['qd.unit.ton', '吨', 't', 'طن'],
  ['qd.unit.set', '套', 'set', 'طقم'],
  /* ★ 第四轮补：`/qa/facility-metrics` 的磁贴单位后端**恒返回中文**「次/日」
     （实测 zh/en/ar 三种 lang 一字不变），EN/AR 下直接渲染会命中「零 CJK 残留」验收项。
     与 `qd.fac.energyLabel` 同一处置口径：走本表词条，不直接用接口的中文字符串。 */
  ['qd.unit.perDay', '次/日', 'times/day', 'مرة/يوم'],
  ['qd.unit.times', '次', 'times', 'مرة'],
  /* ---------------- 演化 / 衰减 ---------------- */
  ['qd.curve.no_repair', '不修复', 'No treatment', 'بدون معالجة'],
  ['qd.curve.economic', '经济型', 'Economic', 'اقتصادي'],
  ['qd.curve.performance', '性能型', 'Performance', 'أداء'],
  ['qd.curve.longterm', '长远型', 'Long-term', 'طويل الأجل'],
  ['qd.evo.axis', '月', 'month', 'شهر'],
  ['qd.evo.month', '第 {m} 月', 'M{m}', 'شهر {m}'],
  ['qd.decay.pci', 'PCI', 'PCI', 'PCI'],
  ['qd.decay.pqi', 'PQI', 'PQI', 'PQI'],
  ['qd.decay.baseline', '不修复基线', 'No-treatment baseline', 'خط الأساس بدون معالجة'],
  ['qd.decay.year', '{y} 年', 'Y{y}', 'سنة {y}'],

  /* ---------------- 趋势系列 ---------------- */
  ['qd.trend.defect', '历史病害', 'Defects', 'العيوب'],
  ['qd.trend.tmax', '最高温', 'T-max', 'الحرارة العظمى'],
  ['qd.trend.tmin', '最低温', 'T-min', 'الحرارة الصغرى'],
  ['qd.trend.rain', '降雨', 'Rain', 'الأمطار'],
  ['qd.trend.traffic', '交通量', 'Traffic', 'المرور'],
  ['qd.trend.unit.celsius', '℃', '℃', '℃'],
  ['qd.trend.unit.mm', 'mm', 'mm', 'مم'],
  ['qd.trend.unit.vpd', '辆/日', 'veh/day', 'مركبة/يوم'],

  /* ---------------- 切分方案表头 ---------------- */
  ['qd.slice.range', '桩号区间', 'Stake range', 'نطاق الموقع'],
  ['qd.slice.planType', '方案类型', 'Plan type', 'نوع الخطة'],
  ['qd.slice.amount', '金额', 'Amount', 'المبلغ'],
  ['qd.slice.defects', '病害数', 'Defects', 'العيوب'],
  ['qd.slice.own', '当前段', 'This segment', 'هذا المقطع'],

  /* ---------------- 弹框：病害 ---------------- */
  ['qd.modal.disease.title', '病害详情', 'Defect detail', 'تفاصيل العيب'],
  ['qd.modal.segment.title', '路段详情', 'Segment detail', 'تفاصيل المقطع'],
  ['qd.modal.close', '关闭', 'Close', 'إغلاق'],
  ['qd.modal.photo', '现场照片', 'Site photo', 'صورة ميدانية'],
  ['qd.modal.photoFailed', '图片加载失败', 'Image failed to load', 'فشل تحميل الصورة'],
  ['qd.modal.fields', '病害字段', 'Defect fields', 'حقول العيب'],
  ['qd.field.risk', '病害编号', 'Defect ID', 'معرّف العيب'],
  ['qd.field.road', '所属路段', 'Road', 'الطريق'],
  ['qd.field.segment', '路段编码', 'Segment code', 'رمز المقطع'],
  ['qd.field.stake', '桩号', 'Stake', 'الموقع'],
  ['qd.field.type', '病害类型', 'Defect type', 'نوع العيب'],
  ['qd.field.severity', '严重程度', 'Severity', 'الخطورة'],
  ['qd.field.status', '病害状态', 'Status', 'الحالة'],
  ['qd.field.time', '发现时间', 'Detected at', 'وقت الرصد'],
  ['qd.field.geo', '经纬度', 'Coordinates', 'الإحداثيات'],
  ['qd.field.dispose', '处置方式', 'Treatment', 'المعالجة'],

  /* ---------------- 弹框：人工巡检（第二轮新增） ---------------- */
  ['qd.modal.manual.title', '人工巡检详情', 'Manual inspection detail', 'تفاصيل الفحص اليدوي'],
  ['qd.manual.asset', '资产', 'Asset', 'الأصل'],
  ['qd.manual.assetCategory', '资产类别', 'Asset category', 'فئة الأصل'],
  ['qd.manual.defectType', '缺陷类型', 'Defect type', 'نوع العيب'],
  ['qd.manual.otherDefects', '其他缺陷', 'Other defects', 'عيوب أخرى'],
  ['qd.manual.sla', 'SLA', 'SLA', 'الاتفاقية'],
  ['qd.manual.slaBreach', '超期', 'Breached', 'متجاوز'],
  ['qd.manual.slaOk', '未超期', 'Within SLA', 'داخل الاتفاقية'],
  ['qd.manual.size', '尺寸', 'Dimensions', 'الأبعاد'],
  ['qd.manual.zone', '区域', 'Zone', 'المنطقة'],
  ['qd.manual.street', '街道', 'Street', 'الشارع'],
  ['qd.manual.municipality', '市政区', 'Municipality', 'البلدية'],
  ['qd.manual.date', '巡检日期', 'Survey date', 'تاريخ الفحص'],
  ['qd.manual.notes', '现场备注', 'Field notes', 'ملاحظات ميدانية'],

  /* ---------------- 弹框：人工巡检 → 现场照片 + AI 视觉复核（第六轮新增） ---------------- */
  ['qd.manual.photos', '现场照片', 'Site photos', 'صور ميدانية'],
  ['qd.manual.photoCount', '共 {n} 张', '{n} photos', '{n} صور'],
  ['qd.manual.photoOf', '第 {i} / {n} 张', 'Photo {i} / {n}', 'الصورة {i} / {n}'],
  ['qd.manual.photoPrev', '上一张（← 键）', 'Previous photo (←)', 'الصورة السابقة (←)'],
  ['qd.manual.photoNext', '下一张（→ 键）', 'Next photo (→)', 'الصورة التالية (→)'],
  ['qd.manual.photoLoading', '照片加载中…', 'Loading photos…', 'جارٍ تحميل الصور…'],
  ['qd.manual.aiTitle', 'AI 视觉复核', 'AI visual review', 'المراجعة البصرية بالذكاء الاصطناعي'],
  ['qd.manual.aiDefect', 'AI 病害类型', 'AI defect type', 'نوع العيب (AI)'],
  ['qd.manual.aiSeverity', 'AI 严重程度', 'AI severity', 'الخطورة (AI)'],
  ['qd.manual.aiConfidence', '置信度', 'Confidence', 'الثقة'],
  ['qd.manual.aiSummary', 'AI 描述', 'AI description', 'وصف الذكاء الاصطناعي'],
  ['qd.manual.aiTreatment', '建议处置', 'Suggested action', 'الإجراء المقترح'],
  ['qd.manual.aiExtent', '分布范围', 'Extent', 'الامتداد'],
  ['qd.manual.aiPhotos', '已分析照片', 'Photos analysed', 'الصور المحلَّلة'],
  ['qd.manual.aiNoDefect', '未见病害 {n} 张', '{n} with no visible defect', '{n} بدون عيب ظاهر'],
  ['qd.manual.aiPending', '分析中…', 'Analysing…', 'جارٍ التحليل…'],
  ['qd.manual.model', '分析模型', 'Model', 'النموذج'],
  ['qd.manual.perPhoto', '本张结论', 'This photo', 'هذه الصورة'],
  ['qd.manual.matchTitle', '源文件匹配', 'Source matching', 'مطابقة الملف المصدر'],
  ['qd.manual.matchLevel', '匹配等级', 'Match level', 'مستوى المطابقة'],
  ['qd.manual.matchMapped', '字段匹配', 'Field match', 'مطابقة الحقول'],
  ['qd.manual.matchSub', '子类匹配', 'Sub-category match', 'مطابقة الفئة الفرعية'],
  ['qd.manual.matchType', '仅类型匹配', 'Type-only match', 'مطابقة النوع فقط'],
  ['qd.manual.pictureName', '照片编号', 'Photo reference', 'مرجع الصورة'],
  ['qd.manual.gpkgType', '台账缺陷类型', 'Register defect type', 'نوع العيب في السجل'],
  ['qd.manual.xlsxType', '报告缺陷类型', 'Report defect type', 'نوع العيب في التقرير'],
  ['qd.manual.xlsxComments', '报告描述', 'Report description', 'وصف التقرير'],
  ['qd.manual.watermark', '照片水印', 'Photo stamp', 'ختم الصورة'],
  ['qd.manual.watermarkTime', '拍摄时间', 'Shot at', 'وقت التصوير'],
  ['qd.manual.geoDelta', '与登记点位距离', 'Distance to registered point', 'المسافة إلى النقطة المسجَّلة'],
  ['qd.manual.causeTitle', '成因分析', 'Cause analysis', 'تحليل الأسباب'],
  ['qd.manual.plansTitle', '处置方案', 'Treatment plans', 'خطط المعالجة'],
  ['qd.manual.planCost', '单价', 'Unit cost', 'سعر الوحدة'],
  ['qd.manual.planLife', '耐久年限', 'Service life', 'العمر التشغيلي'],
  ['qd.manual.planGain', 'PCI 提升', 'PCI gain', 'تحسّن PCI'],
  ['qd.manual.radarSource', '雷达口径', 'Radar basis', 'أساس الرادار'],
  ['qd.manual.radarRef', '参考站点病种成因', 'Reference-site cause profile', 'ملف أسباب من الموقع المرجعي'],
  ['qd.manual.radarDerived', '本路段六轴因子', 'Segment six-axis factors', 'عوامل المقطع الستة'],
  /* AI 分布范围四档（后端 `extent` 枚举；前端映射，不改接口） */
  ['qd.extent.point', '点状', 'Point', 'نقطي'],
  ['qd.extent.local', '局部', 'Local', 'موضعي'],
  ['qd.extent.continuous', '连续', 'Continuous', 'مستمر'],
  ['qd.extent.network', '整体', 'Network-wide', 'شامل الشبكة'],
  /* 左栏人工巡检行内的 AI 角标 */
  ['qd.manual.aiTag', 'AI 复核', 'AI review', 'مراجعة AI'],

  /* ---------------- 弹框：路段 ---------------- */
  ['qd.seg.stakeRange', '桩号范围', 'Stake range', 'نطاق المواقع'],
  ['qd.seg.org', '管理单位', 'Authority', 'الجهة المشرفة'],
  ['qd.seg.length', '长度', 'Length', 'الطول'],
  ['qd.seg.defects', '病害数量', 'Defect count', 'عدد العيوب'],
  ['qd.seg.defectDetail', '共 {total} 个（未修复 {pending}）', '{total} total ({pending} pending)', '{total} إجماليًا ({pending} غير مُصلَح)'],
  ['qd.seg.severity', '严重程度分类', 'Severity classes', 'تصنيف الخطورة'],
  ['qd.seg.metrics', '最新检测指标', 'Latest indices', 'أحدث المؤشرات'],
  ['qd.seg.assessDate', '评定日期', 'Assessed on', 'تاريخ التقييم'],
  ['qd.seg.mainDisease', '主要病害', 'Dominant defect', 'العيب السائد'],
  ['qd.seg.track', '轨迹图片轮播', 'Trajectory photo carousel', 'عرض صور المسار'],

  /* ---------------- 轮播 ---------------- */
  ['qd.carousel.play', '播放', 'Play', 'تشغيل'],
  ['qd.carousel.pause', '暂停', 'Pause', 'إيقاف'],
  ['qd.carousel.prev', '上一帧（← 键）', 'Previous frame (←)', 'الإطار السابق (←)'],
  ['qd.carousel.next', '下一帧（→ 键）', 'Next frame (→)', 'الإطار التالي (→)'],
  ['qd.carousel.frame', '第 {i} / {n} 帧', 'Frame {i} / {n}', 'الإطار {i} / {n}'],
  ['qd.carousel.playing', '播放中 · 第 {i} / {n} 帧', 'Playing · frame {i} / {n}', 'قيد التشغيل · الإطار {i} / {n}'],
  ['qd.carousel.empty', '该路段无可用轨迹图片', 'No trajectory photos for this segment', 'لا توجد صور مسار لهذا المقطع'],
  ['qd.carousel.caption', '{stake} · {kind} · {time}', '{stake} · {kind} · {time}', '{stake} · {kind} · {time}'],

  /* ---------------- 悬浮问答 ---------------- */
  ['qd.ask.title', '智能问答', 'AI assistant', 'المساعد الذكي'],
  ['qd.ask.open', '展开智能问答', 'Open the AI assistant', 'افتح المساعد الذكي'],
  ['qd.ask.close', '收起', 'Collapse', 'طيّ'],
  ['qd.ask.placeholder', '输入养护问题…（Enter 发送）', 'Ask a maintenance question… (Enter to send)', 'اكتب سؤال الصيانة… (Enter للإرسال)'],
  ['qd.ask.send', '发送', 'Send', 'إرسال'],
  ['qd.ask.stop', '停止', 'Stop', 'إيقاف'],
  ['qd.ask.thinking', '生成中…', 'Generating…', 'جارٍ التوليد…'],
  ['qd.ask.examples', '示例问题', 'Example questions', 'أسئلة نموذجية'],
  ['qd.ask.error', '请求失败：{error}', 'Request failed: {error}', 'فشل الطلب: {error}'],
  ['qd.ask.disclaimer', 'AI 生成内容仅供参考，方案与造价须现场核实。', 'AI content is indicative only; verify plans and costs on site.', 'محتوى الذكاء الاصطناعي إرشادي فقط؛ يجب التحقق ميدانيًا.'],
  ['qd.ask.q1', '卡塔尔路网上的网状裂缝主要成因是什么？应如何处置？', 'What causes mesh cracking on Ashghal roads and how should it be treated?', 'ما أسباب التشقق الشبكي في طرق أشغال وكيف يُعالَج؟'],
  ['qd.ask.q2', '每花一个里亚尔，哪种养护方案的 PCI 增益最高？', 'Which maintenance plan gives the best PCI gain per QAR spent?', 'أي خطة صيانة تعطي أفضل مكسب PCI لكل ريال؟'],
  ['qd.ask.q3', '与重载交通相比，卡塔尔气候对路面老化的影响有多大？', 'How does the Qatari climate affect pavement ageing compared with heavy traffic?', 'كيف يؤثر المناخ القطري على تقادم الرصف مقارنة بالمرور الثقيل؟'],
  ['qd.ask.q4', '为什么经济型方案第三年可能反而不如不修复？', 'Why can economic treatment be worse than no treatment in year three?', 'لماذا قد تكون المعالجة الاقتصادية أسوأ من عدم المعالجة في السنة الثالثة؟'],

  /* ---------------- 状态 / 严重程度 / 帧类型（后端缺陷件的兜底显示名）---------------- */
  ['qd.status.pending', '待处理', 'Pending', 'قيد المعالجة'],
  ['qd.status.repaired', '已修复', 'Repaired', 'مُصلَح'],
  ['qd.status.verified', '已验收', 'Verified', 'تم التحقق'],
  ['qd.status.other', '其他状态', 'Other', 'أخرى'],
  ['qd.sev.light', '轻微', 'Light', 'طفيف'],
  ['qd.sev.medium', '中等', 'Medium', 'متوسط'],
  ['qd.sev.severe', '严重', 'Severe', 'شديد'],
  /* ★ 第五轮（§2）：病害标签筛选区「类型 / 严重度」chips 的"不限"项 */
  ['qd.filter.allSeverity', '全部严重度', 'All severity', 'كل الخطورة'],
  ['qd.filter.allTypes', '全部病种', 'All types', 'كل الأنواع'],
  ['qd.frame.defect_photo', '病害照片', 'Defect photo', 'صورة عيب'],
  ['qd.frame.other', '轨迹帧', 'Trajectory frame', 'إطار مسار'],
  ['qd.road.segmentCount', '{n} 段', '{n} segments', '{n} مقطعًا'],

  /* ---------------- 列表联动：选中项不在当前列表范围内（可见提示条）----------------
     口径与主屏 /#/globe 的 `select.notInList` 逐字一致，只换前缀（qd.）。
     **纯新增**：既有的 qd.* key 一个都没动，含义也没变。 */
  ['qd.select.notInList', '当前选中：{label}（不在当前列表范围内）', 'Selected: {label} (not in the current list range)', 'المحدد: {label} (ليس ضمن نطاق القائمة الحالية)'],

  /* ================= 第三轮新增（2026-09）=================
     口径不变：只放界面文案；枚举/实体显示名仍用接口按 lang 解析的 `*_name`。
     例外一处（有意为之）：`/qa/facility-metrics.energy.label` 后端**恒返回中文**
     「满灭次数统计」，EN/AR 下直接渲染会命中「零 CJK 残留」验收项 —— 所以这一块
     的标签改用本表词条 `qd.fac.energyLabel`（zh 文案与接口逐字一致）。 */
  /* 上色 / 统计口径（5 个口径；顺序 = 参考图 ③） */
  ['qd.color.lcms', 'LCMS评分', 'LCMS score', 'درجة LCMS'],
  ['qd.color.traffic', '交通疏导', 'Traffic guidance', 'إدارة المرور'],
  /* 底部「路段 LCMS 评分」横向条形图 */
  ['qd.lcms.title', '路段 LCMS 评分', 'Road LCMS score', 'درجة LCMS للطريق'],
  ['qd.lcms.sub', '{n} 条路段 · 低于阈值 {w} 条', '{n} roads · {w} below threshold', '{n} طريقًا · {w} دون الحد'],
  ['qd.lcms.basis', '统计口径', 'Basis', 'الأساس'],
  ['qd.lcms.sortAsc', '升序（差在前）', 'Ascending (worst first)', 'تصاعدي (الأسوأ أولًا)'],
  ['qd.lcms.sortDesc', '降序（好在前）', 'Descending (best first)', 'تنازلي (الأفضل أولًا)'],
  // 按钮上只放短文案（长文案进 tooltip）：380px 的右栏里"升序（差在前）"会把卡头挤到换行
  ['qd.lcms.sortAscShort', '升序', 'Asc', 'تصاعدي'],
  ['qd.lcms.sortDescShort', '降序', 'Desc', 'تنازلي'],
  ['qd.lcms.sortTitle', '切换排序', 'Toggle sort order', 'تبديل الترتيب'],
  ['qd.lcms.axis', '数值轴', 'Value axis', 'محور القيمة'],
  /* 底部视图切换（LCMS 条形图 ⇄ 桩号曲线） */
  ['qd.bottom.viewLcms', 'LCMS 评分', 'LCMS score', 'درجة LCMS'],
  ['qd.bottom.viewStake', '桩号曲线', 'Stake curve', 'منحنى المواقع'],
  ['qd.bottom.viewTitle', '底部视图', 'Bottom view', 'عرض الأسفل'],
  /* 设施详情（4 个 KPI 磁贴 + 满灭次数统计） */
  ['qd.panel.facDetail.title', '设施详情', 'Facility detail', 'تفاصيل المرفق'],
  ['qd.field.assetCode', '资产唯一标识', 'Asset ID', 'معرّف الأصل'],
  ['qd.field.deviceCount', '设备数', 'Devices', 'الأجهزة'],
  ['qd.metric.on', '亮', 'On', 'مضاء'],
  ['qd.metric.off', '灭', 'Off', 'منطفئ'],
  ['qd.metric.uptime_pct', '亮灯率', 'Uptime', 'نسبة الإضاءة'],
  ['qd.metric.fault', '故障', 'Faults', 'الأعطال'],
  ['qd.fac.energyLabel', '满灭次数统计', 'Power consumption', 'إحصاء الإطفاء الكامل'],
  ['qd.fac.pickDevice', '点击左侧设备行查看详情', 'Select a device on the left', 'اختر جهازًا من اليسار'],
  /* 设施类别卡：点卡按类别过滤设备明细 */
  ['qd.fac.all', '全部类别', 'All categories', 'كل الفئات'],
  /* 提供方显示名（接口 `/qa/facility-summary.provider` 的中文项在 EN/AR 下的译名） */
  ['qd.provider.traffic', '交通局', 'Traffic Department', 'إدارة المرور'],
  ['qd.provider.power', '供电局提供', 'Power utility', 'شركة الكهرباء'],
  /* LCMS 病种雷达 */
  ['qd.panel.lcmsRadar.title', 'LCMS 病种雷达', 'LCMS disease radar', 'رادار أمراض LCMS'],
  ['qd.panel.lcmsRadar.sub', 'LCMS {score} · {n} 轴', 'LCMS {score} · {n} axes', 'LCMS {score} · {n} محاور'],

  /* ================= 第四轮新增（2026-09-22）=================
     口径：只放界面文案。设施类别名 / 道路名 / 病害名等实体显示名仍用接口按 lang 解析的
     `*_name`（后端给什么就显示什么），这里不重译。 */
  /* 底部面板按标签切换：设施标签下是「设施类别分布」横向条形图 */
  ['qd.panel.facDistribution.title', '设施类别分布', 'Facility distribution by category', 'توزيع المرافق حسب الفئة'],
  ['qd.panel.facDistribution.sub', '{n} 类 · 合计 {total}', '{n} categories · {total} total', '{n} فئة · الإجمالي {total}'],
  ['qd.panel.facDistribution.basis', '统计口径', 'Basis', 'الأساس'],
  ['qd.panel.facDistribution.byCount', '台数', 'Units', 'العدد'],
  ['qd.panel.facDistribution.byFault', '故障台数', 'Faulty units', 'الوحدات المعطلة'],
  /* 底部桩号曲线：人工巡检子标签下按百米桩聚合，要与 AI 那份区分开 */
  ['qd.bottom.subManual', '{n} 个百米桩 · 峰值 {peak}', '{n} 100 m stakes · peak {peak}', '{n} موقعًا (100 م) · الذروة {peak}'],
  ['qd.bottom.source.ai', 'AI 病害序列', 'AI defect series', 'سلسلة عيوب الذكاء الاصطناعي'],
  ['qd.bottom.source.manual', '人工巡检序列', 'Manual inspection series', 'سلسلة الفحص اليدوي'],
  /* 设施详情居中弹框（第四轮新增的第三态弹框） */
  ['qd.modal.facility.title', '设施详情', 'Facility detail', 'تفاصيل المرفق'],

  /* ================= 第九轮新增（路段弹框内容扩容 + 企业级栅格）=================
     口径不变：只放**界面文案**。道路名 / 管理单位 / 病害名 / 方案类型名这些实体显示名
     仍用接口按 lang 解析的 `*_name`（后端给什么就显示什么），本表不重译。

     ★ 口径点名（改之前先读）：下面 `qd.seg.cause.*` / `qd.seg.plans.title` 这几条对应的
       卡片数据是**病害级**的（`/qa/defect-detail`），分析对象 =
       **该段未被修复的第一条病害**（见 `useQatarDemo.openSegmentModal`）。
       文案里必须点出"病害级 / 分析对象 = 病害 N 号"，**不许说成路段级**。 */
  /* ① 段概况带：基本信息 + 关键分数 */
  ['qd.seg.overview', '路段概况', 'Segment overview', 'نظرة عامة على المقطع'],
  ['qd.seg.width', '宽度', 'Width', 'العرض'],
  ['qd.seg.lanes', '车道数', 'Lanes', 'المسارات'],
  ['qd.seg.highway', '公路等级', 'Road class', 'تصنيف الطريق'],
  ['qd.seg.surveyDate', '调查日期', 'Survey date', 'تاريخ المسح'],
  ['qd.seg.grade', '综合等级', 'Composite grade', 'الدرجة المركبة'],
  ['qd.seg.density', '病害密度', 'Defect density', 'كثافة العيوب'],
  ['qd.seg.share', '占比 {p}', '{p} share', 'الحصة {p}'],
  ['qd.seg.frames', '轨迹帧', 'Track frames', 'إطارات المسار'],
  ['qd.seg.kpi.lcms', 'LCMS', 'LCMS', 'LCMS'],
  ['qd.seg.kpi.final', '综合评分', 'Composite score', 'الدرجة المركبة'],
  ['qd.seg.kpi.defects', '病害数', 'Defects', 'العيوب'],
  ['qd.seg.pending', '未修复 {n}', '{n} pending', '{n} غير مُصلَح'],
  /* ② 该段病害清单（行点击沿用既有 openDefectModal 联动，不另造联动） */
  ['qd.seg.defectList.title', '该段病害清单', 'Defects in this segment', 'عيوب هذا المقطع'],
  ['qd.seg.defectList.sub', '本段 {total} 条 · 未修复 {pending}', '{total} here · {pending} pending', '{total} هنا · {pending} غير مُصلَح'],
  ['qd.seg.defectList.empty', '本段暂无病害记录', 'No defects recorded for this segment', 'لا توجد عيوب مسجلة لهذا المقطع'],
  ['qd.seg.col.type', '病种', 'Defect type', 'نوع العيب'],
  ['qd.seg.col.severity', '严重程度', 'Severity', 'الخطورة'],
  ['qd.seg.col.stake', '桩号', 'Stake', 'الموقع'],
  ['qd.seg.col.status', '状态', 'Status', 'الحالة'],
  /* ③ 分数分档区间表：本段落在哪一档（口径 = 地图色带 / 右栏那张表同一套 TIER_RULES + tierOf） */
  ['qd.seg.tier.own', '本段', 'This segment', 'هذا المقطع'],
  /* ④ 近 12 个月趋势 + 未来 3 年衰减（弹框专属取的那一份，与右栏口径同一映射函数） */
  ['qd.seg.trend.title', '近 12 个月趋势', 'Last-12-month trend', 'اتجاه آخر 12 شهرًا'],
  ['qd.seg.predict.title', '未来 3 年衰减预测', '3-year decay forecast', 'توقع التدهور خلال 3 سنوات'],
  ['qd.seg.predict.sub', 'PCI 现值 {now} · 36 月后 {at36}', 'PCI now {now} · {at36} at 36 mo', 'PCI الآن {now} · {at36} بعد 36 شهرًا'],
  /* ⑤ 现场照片：`/qa/segment-detail.track_scope` 的真值口径（本段 / 同路最近） */
  ['qd.seg.photos.sub', '共 {n} 帧', '{n} frames', '{n} إطارًا'],
  ['qd.seg.photos.scope.segment', '本段轨迹帧', 'Segment frames', 'إطارات هذا المقطع'],
  ['qd.seg.photos.scope.road', '同路最近轨迹帧', 'Nearest frames on the same road', 'أقرب إطارات على نفس الطريق'],
  /* ⑥ **病害级**成因分析 + 三型方案（分析对象是一条病害，不是路段） */
  ['qd.seg.cause.title', '成因分析（病害级）', 'Cause analysis (defect level)', 'تحليل الأسباب (مستوى العيب)'],
  ['qd.seg.cause.target', '分析对象 = 病害 {id}', 'Analysis target = defect {id}', 'هدف التحليل = العيب {id}'],
  ['qd.seg.cause.targetFull', '分析对象 = 病害 {id} · {disease} · {stake}', 'Analysis target = defect {id} · {disease} · {stake}', 'هدف التحليل = العيب {id} · {disease} · {stake}'],
  ['qd.seg.cause.empty', '本段暂无病害，无法做病害级成因分析', 'No defect in this segment — defect-level cause analysis unavailable', 'لا يوجد عيب في هذا المقطع — يتعذر تحليل الأسباب على مستوى العيب'],
  ['qd.seg.plans.title', '三型方案对比（病害级）', 'Plan comparison (defect level)', 'مقارنة الخطط (مستوى العيب)'],
]

const buildLang = (index) => Object.fromEntries(ROWS.map((row) => [row[0], row[index]]))

export default {
  zh: buildLang(1),
  en: buildLang(2),
  ar: buildLang(3),
}
