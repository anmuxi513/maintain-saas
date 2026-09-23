/**
 * 卡塔尔养护决策大屏（阶段 7）页面词条 —— 养护历史 /maintenance、设施功能 /facility、
 * 养护规划页新增的「养护方案与资源投入」区块。
 *
 * 命名空间前缀固定 `qa.`（与 `views/qatar.js` 对应，和 price/kb/plan 等页同一套约定）。
 *
 * 为什么用「行数组」而不是三个手写对象：
 *   本文件词条量大（含 34 个资源名 + 27 个工艺名 + 一批自由文本枚举的显示名），
 *   手写 zh/en/ar 三个对象极易漏 key —— business.js 的校验会直接判红。
 *   这里把每种语言写成同一行的第 1/2/3 列，**三语 key 集合在构造上就不可能不一致**。
 *
 * 两类内容：
 *   1. ROWS       —— 纯界面文案（按钮、表头、标题、提示语）；
 *   2. VALUE_ROWS —— 「后端原值 → 显示名」的映射表。这些值的 zh 列**必须与库里/接口里的
 *      中文字面逐字一致**（`QA_VALUE_KEYS` 反向索引就是靠它），en/ar 列是展示用译文。
 *      背景：`qa_store.py` 对 `remark` / `resource_name` / 部分 `method` 等自由文本
 *      「不做臆造翻译」，EN/AR 下原样返回中文；页面要显示它们就不能留中文，
 *      所以在前端词条里补齐（zh 渲染结果与原来逐字相同，不改变中文口径）。
 */

/** 纯界面文案：[key, zh, en, ar] */
const ROWS = [
  /* ===================== 通用 ===================== */
  ['qa.common.none', '无', 'None', 'لا يوجد'],
  ['qa.common.loading', '加载中…', 'Loading…', 'جارٍ التحميل…'],
  ['qa.common.retry', '重试', 'Retry', 'إعادة المحاولة'],
  ['qa.common.retrying', '重试中…', 'Retrying…', 'جارٍ إعادة المحاولة…'],
  ['qa.common.refresh', '刷新', 'Refresh', 'تحديث'],
  ['qa.common.refreshing', '刷新中…', 'Refreshing…', 'جارٍ التحديث…'],
  ['qa.common.close', '关闭', 'Close', 'إغلاق'],
  ['qa.common.total', '共 {n} 条', '{n} records', 'الإجمالي {n}'],
  ['qa.common.tenant', '租户', 'Tenant', 'المستأجر'],
  ['qa.common.all', '全部', 'All', 'الكل'],
  ['qa.common.sum', '合计', 'Total', 'الإجمالي'],
  ['qa.common.currency', 'QAR', 'QAR', 'ريال قطري'],
  ['qa.common.sep', '：', ': ', ': '],
  ['qa.src.inspection', '巡检发现', 'Inspection', 'من التفتيش'],
  ['qa.src.plan', '计划安排', 'Planned', 'من الخطة'],

  /* ===================== 枚举：工单状态（6 种）===================== */
  ['qa.enum.status.open', '待处理', 'Open', 'مفتوح'],
  ['qa.enum.status.dispatched', '已派发', 'Dispatched', 'تم الإرسال'],
  ['qa.enum.status.repairing', '施工中', 'In Progress', 'قيد التنفيذ'],
  ['qa.enum.status.repaired', '已修复', 'Repaired', 'تم الإصلاح'],
  ['qa.enum.status.verified', '已验收', 'Verified', 'تم التحقق'],
  ['qa.enum.status.closed', '已关闭', 'Closed', 'مغلق'],

  /* ===================== 枚举：工单类型（4 种）===================== */
  ['qa.enum.orderType.disease_repair', '病害修复', 'Disease Repair', 'إصلاح عيوب الرصف'],
  ['qa.enum.orderType.routine', '日常养护', 'Routine Maintenance', 'الصيانة الروتينية'],
  ['qa.enum.orderType.preventive', '预防性养护', 'Preventive Maintenance', 'الصيانة الوقائية'],
  ['qa.enum.orderType.overlay', '罩面大修', 'Overlay', 'إعادة الرصف بطبقة تغطية'],

  /* ===================== 枚举：资源四类 ===================== */
  ['qa.resType.material', '材料', 'Material', 'مواد'],
  ['qa.resType.machine', '机械', 'Machine', 'آلات'],
  ['qa.resType.labor', '人力', 'Labor', 'عمالة'],
  ['qa.resType.tool', '工具', 'Tools', 'أدوات'],

  /* ===================== 枚举：设施状态（4 种）===================== */
  ['qa.fac.status.normal', '正常', 'Normal', 'طبيعي'],
  ['qa.fac.status.warning', '预警', 'Warning', 'تحذير'],
  ['qa.fac.status.fault', '故障', 'Fault', 'عطل'],
  ['qa.fac.status.offline', '离线', 'Offline', 'غير متصل'],

  /* ===================== 枚举：车牌 ===================== */
  ['qa.vehicle.car', '小客车', 'Car', 'سيارة'],
  ['qa.vehicle.truck', '货车', 'Truck', 'شاحنة'],
  ['qa.vehicle.taxi', '出租车', 'Taxi', 'سيارة أجرة'],
  ['qa.vehicle.bus', '客车', 'Bus', 'حافلة'],
  ['qa.country.QA', '卡塔尔', 'Qatar', 'قطر'],
  ['qa.country.BH', '巴林', 'Bahrain', 'البحرين'],
  ['qa.country.AE', '阿联酋', 'UAE', 'الإمارات'],
  ['qa.country.SA', '沙特', 'Saudi Arabia', 'السعودية'],
  ['qa.country.KW', '科威特', 'Kuwait', 'الكويت'],
  ['qa.country.OM', '阿曼', 'Oman', 'عُمان'],

  /* ===================== 枚举：遥测指标与单位 ===================== */
  ['qa.metric.light_on_count', '亮灭次数', 'On/off cycles', 'مرات الإضاءة والإطفاء'],
  ['qa.metric.power_kwh', '耗电量', 'Power consumption', 'استهلاك الطاقة'],
  ['qa.metric.volume', '交通流量', 'Traffic volume', 'حجم المرور'],
  ['qa.metric.plate_count', '识别车流量', 'Recognised vehicles', 'المركبات المتعرف عليها'],
  ['qa.metric.uptime_pct', '在线率', 'Uptime', 'نسبة التشغيل'],
  ['qa.metric.occupancy', '车道占有率', 'Lane occupancy', 'نسبة إشغال المسار'],
  ['qa.metric.speed_avg', '平均车速', 'Average speed', 'متوسط السرعة'],
  ['qa.metric.heavy_ratio', '重车比例', 'Heavy vehicle ratio', 'نسبة المركبات الثقيلة'],
  ['qa.metric.voltage', '电压', 'Voltage', 'الجهد'],

  /* ===================== 枚举：设施事件 ===================== */
  ['qa.fac.sev.warn', '告警', 'Warning', 'تحذير'],
  ['qa.fac.sev.critical', '严重', 'Critical', 'حرج'],
  ['qa.fac.sev.info', '提示', 'Info', 'معلومة'],

  /* ===================== 枚举：事件类型（接口只回 code）===================== */
  ['qa.evType.sla_breach', 'SLA 超期', 'SLA breach', 'تجاوز اتفاقية الخدمة'],
  ['qa.evType.light_off_detected', '夜间不亮告警', 'Light-off alert', 'تنبيه انطفاء الإنارة'],
  ['qa.evType.light_off', '灯不亮', 'Light off', 'الإنارة مطفأة'],
  ['qa.evType.camera_offline', '摄像机离线', 'Camera offline', 'الكاميرا غير متصلة'],
  ['qa.evType.device_fault', '设备故障', 'Device fault', 'عطل الجهاز'],
  ['qa.evType.loop_under_count', '线圈计数偏低', 'Loop under-count', 'انخفاض عدّاد الحلقة'],
  ['qa.evType.power_restore', '恢复供电', 'Power restored', 'استعادة التيار'],
  ['qa.evType.power_fail', '馈电柜失电', 'Power failure', 'انقطاع التيار'],
  ['qa.evType.device_damaged', '设备损坏', 'Device damaged', 'تضرر الجهاز'],

  /* ===================== 枚举：路况等级（地球屏指标卡用）===================== */
  ['qa.grade.excellent', '优', 'Excellent', 'ممتاز'],
  ['qa.grade.good', '良', 'Good', 'جيد'],
  ['qa.grade.fair', '中', 'Fair', 'متوسط'],
  ['qa.grade.poor', '次', 'Poor', 'ضعيف'],
  ['qa.grade.veryPoor', '差', 'Very poor', 'سيئ جدًا'],

  /* ===================== 养护历史页：头部与筛选 ===================== */
  ['qa.maint.title', '养护历史', 'Maintenance History', 'سجل الصيانة'],
  ['qa.maint.desc', '卡塔尔 Ashghal 养护工单 · 病害修复与整体养护（含流转、明细、四类资源与造价）',
   'Ashghal (Qatar) maintenance orders · disease repair and network works (flow, items, four resource classes, cost)',
   'أوامر الصيانة من أشغال (قطر) · إصلاح العيوب وأعمال الصيانة الشاملة (التدفق والبنود وفئات الموارد الأربع والتكلفة)'],
  ['qa.maint.filterRoad', '道路', 'Road', 'الطريق'],
  ['qa.maint.allRoads', '全部道路', 'All roads', 'كل الطرق'],
  ['qa.maint.filterType', '工单类型', 'Order type', 'نوع الأمر'],
  ['qa.maint.allTypes', '全部类型', 'All types', 'كل الأنواع'],
  ['qa.maint.filterStatus', '状态', 'Status', 'الحالة'],
  ['qa.maint.allStatus', '全部状态', 'All statuses', 'كل الحالات'],
  ['qa.maint.filterLimit', '每页', 'Page size', 'حجم الصفحة'],
  ['qa.maint.matched', '命中 {total} 条 · 已载入 {taken} 条', '{total} matched · {taken} loaded',
   'النتائج {total} · المحمّل {taken}'],
  ['qa.maint.typeDist', '类型分布', 'Type distribution', 'توزيع الأنواع'],
  ['qa.maint.statusDist', '状态分布', 'Status distribution', 'توزيع الحالات'],
  ['qa.maint.totalAmount', '工单金额合计', 'Total order amount', 'إجمالي مبالغ الأوامر'],
  ['qa.maint.loading', '工单加载中…', 'Loading orders…', 'جارٍ تحميل الأوامر…'],
  ['qa.maint.empty', '没有符合条件的工单', 'No orders match the filters', 'لا توجد أوامر مطابقة'],
  ['qa.maint.emptyHint', '换一个道路 / 类型 / 状态再试，或点「刷新」重新取数。',
   'Try another road / type / status, or press Refresh.', 'جرّب طريقًا أو نوعًا أو حالة أخرى، أو اضغط تحديث.'],
  ['qa.maint.loadFailed', '工单加载失败：{msg}', 'Failed to load orders: {msg}', 'فشل تحميل الأوامر: {msg}'],
  ['qa.maint.detailFailed', '工单详情加载失败：{msg}', 'Failed to load order detail: {msg}',
   'فشل تحميل تفاصيل الأمر: {msg}'],

  /* ===================== 养护历史页：列表列 ===================== */
  ['qa.maint.col.orderNo', '工单号', 'Order No.', 'رقم الأمر'],
  ['qa.maint.col.type', '类型', 'Type', 'النوع'],
  ['qa.maint.col.road', '道路', 'Road', 'الطريق'],
  ['qa.maint.col.stake', '桩号区间', 'Chainage', 'نطاق الكيلومترات'],
  ['qa.maint.col.length', '长度(m)', 'Length (m)', 'الطول (م)'],
  ['qa.maint.col.defects', '病害数', 'Defects', 'عدد العيوب'],
  ['qa.maint.col.mainDisease', '主导病害', 'Main disease', 'العيب الرئيسي'],
  ['qa.maint.col.plan', '方案名', 'Plan', 'الخطة'],
  ['qa.maint.col.amount', '金额(QAR)', 'Amount (QAR)', 'المبلغ (ريال)'],
  ['qa.maint.col.status', '状态', 'Status', 'الحالة'],
  ['qa.maint.col.planDate', '计划日期', 'Planned date', 'التاريخ المخطط'],
  ['qa.maint.col.finishTime', '施工完成时间', 'Completed at', 'وقت الإنجاز'],
  ['qa.maint.col.detail', '详情', 'Detail', 'التفاصيل'],
  ['qa.maint.openDetail', '查看详情', 'View detail', 'عرض التفاصيل'],

  /* ===================== 养护历史页：详情抽屉 ===================== */
  ['qa.maint.drawer.title', '工单详情', 'Order detail', 'تفاصيل الأمر'],
  ['qa.maint.sec.basic', '工单基本信息', 'Basic information', 'المعلومات الأساسية'],
  ['qa.maint.sec.flow', '处置流转时间线', 'Handling timeline', 'الجدول الزمني للمعالجة'],
  ['qa.maint.sec.items', '修复明细表', 'Repair items', 'بنود الإصلاح'],
  ['qa.maint.sec.resources', '资源投入（四类）', 'Resource inputs (four classes)', 'المدخلات من الموارد (أربع فئات)'],
  ['qa.maint.sec.cost', '造价构成', 'Cost breakdown', 'تفصيل التكلفة'],

  ['qa.maint.f.orderNo', '工单号', 'Order No.', 'رقم الأمر'],
  ['qa.maint.f.type', '工单类型', 'Order type', 'نوع الأمر'],
  ['qa.maint.f.source', '来源', 'Source', 'المصدر'],
  ['qa.maint.f.road', '道路', 'Road', 'الطريق'],
  ['qa.maint.f.segment', '路段编号', 'Segment', 'القطاع'],
  ['qa.maint.f.stake', '桩号区间', 'Chainage', 'نطاق الكيلومترات'],
  ['qa.maint.f.length', '长度(m)', 'Length (m)', 'الطول (م)'],
  ['qa.maint.f.defects', '病害数', 'Defects', 'عدد العيوب'],
  ['qa.maint.f.mainDisease', '主导病害', 'Main disease', 'العيب الرئيسي'],
  ['qa.maint.f.plan', '养护方案', 'Plan', 'الخطة'],
  ['qa.maint.f.planType', '方案型', 'Plan type', 'نوع الخطة'],
  ['qa.maint.f.qty', '工程量', 'Quantity', 'الكمية'],
  ['qa.maint.f.amount', '工单金额', 'Order amount', 'مبلغ الأمر'],
  ['qa.maint.f.status', '状态', 'Status', 'الحالة'],
  ['qa.maint.f.priority', '优先级', 'Priority', 'الأولوية'],
  ['qa.maint.f.crew', '作业班组', 'Crew', 'فريق العمل'],
  ['qa.maint.f.org', '管理单位', 'Organisation', 'الجهة المسؤولة'],
  ['qa.maint.f.planDate', '计划日期', 'Planned date', 'التاريخ المخطط'],
  ['qa.maint.f.dispatch', '派发时间', 'Dispatched at', 'وقت الإسناد'],
  ['qa.maint.f.finish', '施工完成时间', 'Completed at', 'وقت الإنجاز'],
  ['qa.maint.f.accept', '验收时间', 'Accepted at', 'وقت الاستلام'],
  ['qa.maint.f.pci', 'PCI 前后', 'PCI before / after', 'PCI قبل / بعد'],
  ['qa.maint.f.pqi', 'PQI 前后', 'PQI before / after', 'PQI قبل / بعد'],

  ['qa.maint.flow.seq', '序', 'Seq', 'التسلسل'],
  ['qa.maint.flow.operate', '处置环节', 'Step', 'الخطوة'],
  ['qa.maint.flow.time', '操作时间', 'Time', 'الوقت'],
  ['qa.maint.flow.handler', '处置人 / 单位', 'Handler', 'المنفذ'],
  ['qa.maint.flow.result', '处置结果', 'Result', 'النتيجة'],
  ['qa.maint.flow.remark', '备注', 'Remark', 'ملاحظة'],
  ['qa.maint.flow.empty', '该工单暂无流转记录', 'No workflow records for this order',
   'لا توجد سجلات تدفق لهذا الأمر'],

  ['qa.maint.items.defect', '病害', 'Disease', 'العيب'],
  ['qa.maint.items.severity', '等级', 'Severity', 'الدرجة'],
  ['qa.maint.items.stake', '桩号', 'Chainage', 'الكيلومتر'],
  ['qa.maint.items.method', '处置工艺', 'Method', 'أسلوب المعالجة'],
  ['qa.maint.items.qty', '数量', 'Quantity', 'الكمية'],
  ['qa.maint.items.unit', '单位', 'Unit', 'الوحدة'],
  ['qa.maint.items.unitCost', '单价', 'Unit rate', 'سعر الوحدة'],
  ['qa.maint.items.amount', '金额', 'Amount', 'المبلغ'],
  ['qa.maint.items.repairedAt', '修复时间', 'Repaired at', 'وقت الإصلاح'],
  ['qa.maint.items.empty', '该工单没有逐条修复明细（整体养护类工单通常只记流转与造价）',
   'No per-defect repair items (network-level orders usually record only flow and cost)',
   'لا توجد بنود إصلاح تفصيلية (أوامر الصيانة الشاملة تسجل التدفق والتكلفة فقط)'],

  ['qa.maint.res.name', '名称', 'Name', 'الاسم'],
  ['qa.maint.res.spec', '规格', 'Specification', 'المواصفات'],
  ['qa.maint.res.unit', '单位', 'Unit', 'الوحدة'],
  ['qa.maint.res.qty', '数量', 'Quantity', 'الكمية'],
  ['qa.maint.res.rate', '单价', 'Unit rate', 'سعر الوحدة'],
  ['qa.maint.res.amount', '金额', 'Amount', 'المبلغ'],
  ['qa.maint.res.none', '无', 'None', 'لا يوجد'],
  ['qa.maint.res.count', '{n} 项', '{n} items', '{n} بند'],

  ['qa.maint.cost.direct', '直接费', 'Direct cost', 'التكلفة المباشرة'],
  ['qa.maint.cost.indirect', '间接费', 'Indirect cost', 'التكلفة غير المباشرة'],
  ['qa.maint.cost.total', '合计', 'Total', 'الإجمالي'],
  ['qa.maint.cost.rate', '间接费率', 'Indirect rate', 'نسبة التكلفة غير المباشرة'],
  ['qa.maint.cost.byType', '四类金额', 'Amount by resource class', 'المبالغ حسب فئة المورد'],

  /* ===================== 设施功能页：外壳与 Tab ===================== */
  ['qa.fac.title', '设施功能', 'Facility Assets', 'المنشآت ووظائفها'],
  ['qa.fac.desc', '卡塔尔 Ashghal 设施台账 · 状态监控 · 特殊设施数据链接',
   'Ashghal (Qatar) asset ledger · condition monitoring · special facility data links',
   'سجل منشآت أشغال (قطر) · مراقبة الحالة · روابط بيانات المنشآت الخاصة'],
  ['qa.fac.tab.inventory', '设施盘点', 'Asset inventory', 'جرد المنشآت'],
  ['qa.fac.tab.status', '状态监控', 'Condition monitoring', 'مراقبة الحالة'],
  ['qa.fac.tab.links', '特殊设施数据链接', 'Special facility data links', 'روابط بيانات المنشآت الخاصة'],
  ['qa.fac.loadFailed', '设施数据加载失败：{msg}', 'Failed to load facility data: {msg}',
   'فشل تحميل بيانات المنشآت: {msg}'],

  /* ===================== 设施功能页：设施盘点 ===================== */
  ['qa.fac.inv.total', '资产总数', 'Total assets', 'إجمالي الأصول'],
  ['qa.fac.inv.byCategory', '按大类', 'By category', 'حسب الفئة'],
  ['qa.fac.inv.bySubCategory', '按子类', 'By sub-category', 'حسب الفئة الفرعية'],
  ['qa.fac.inv.col.asset', '资产编号', 'Asset code', 'رمز الأصل'],
  ['qa.fac.inv.col.category', '大类', 'Category', 'الفئة'],
  ['qa.fac.inv.col.subCategory', '子类', 'Sub-category', 'الفئة الفرعية'],
  ['qa.fac.inv.col.name', '名称', 'Name', 'الاسم'],
  ['qa.fac.inv.col.road', '道路', 'Road', 'الطريق'],
  ['qa.fac.inv.col.stake', '桩号', 'Chainage', 'الكيلومتر'],
  ['qa.fac.inv.col.defects', '缺陷数', 'Defects', 'عدد العيوب'],
  ['qa.fac.inv.col.lonlat', '经纬度', 'Longitude / Latitude', 'خط الطول / العرض'],
  ['qa.fac.inv.empty', '没有符合条件的设施资产', 'No assets match the filters', 'لا توجد أصول مطابقة'],

  /* ===================== 设施功能页：状态监控 ===================== */
  ['qa.fac.st.dist', '设备状态分布', 'Device status distribution', 'توزيع حالات الأجهزة'],
  ['qa.fac.st.byType', '按设备类型', 'By device type', 'حسب نوع الجهاز'],
  ['qa.fac.st.col.device', '设备编号', 'Device code', 'رمز الجهاز'],
  ['qa.fac.st.col.type', '类型', 'Type', 'النوع'],
  ['qa.fac.st.col.road', '道路', 'Road', 'الطريق'],
  ['qa.fac.st.col.status', '状态', 'Status', 'الحالة'],
  ['qa.fac.st.col.openDefect', '未处置缺陷', 'Open defects', 'العيوب غير المعالجة'],
  ['qa.fac.st.col.slaBreach', 'SLA 超期', 'SLA breaches', 'تجاوزات SLA'],
  ['qa.fac.st.col.uptime', '30 天可用率', '30-day uptime', 'التشغيل خلال 30 يومًا'],
  ['qa.fac.st.col.mtbf', 'MTBF(h)', 'MTBF (h)', 'MTBF (ساعة)'],
  ['qa.fac.st.col.lastEvent', '最后事件时间', 'Last event', 'آخر حدث'],
  ['qa.fac.st.empty', '没有符合条件的设备', 'No devices match the filters', 'لا توجد أجهزة مطابقة'],
  ['qa.fac.st.hint', '状态分布由后端按全部设备统计（不受下方筛选影响）',
   'Status distribution is computed over all devices by the backend (not affected by the filters below)',
   'يُحسب توزيع الحالات على جميع الأجهزة (لا يتأثر بالمرشحات أدناه)'],

  /* ===================== 设施功能页：特殊设施数据链接 ===================== */
  ['qa.fac.lk.devices', '{n} 台设备', '{n} devices', '{n} جهاز'],
  ['qa.fac.lk.sumTotal', '近 {days} 天累计{metric} {value} {unit}',
   'Last {days} days, total {metric}: {value} {unit}',
   'إجمالي {metric} خلال {days} يومًا: {value} {unit}'],
  ['qa.fac.lk.sumAvg', '近 {days} 天平均{metric} {value} {unit}',
   'Last {days} days, average {metric}: {value} {unit}',
   'متوسط {metric} خلال {days} يومًا: {value} {unit}'],
  ['qa.fac.lk.viewDevice', '遥测与事件', 'Telemetry & events', 'القياسات والأحداث'],
  ['qa.fac.lk.camera', '实时快照（后端 No-Auth 静态地址）', 'Live snapshot (backend No-Auth static URL)',
   'لقطة مباشرة (رابط ثابت بدون مصادقة من الخادم)'],
  ['qa.fac.lk.ptz', '云台', 'PTZ', 'كاميرا متحركة'],
  ['qa.fac.lk.ptzPresets', '预置位 {n} 个', '{n} presets', '{n} مواضع معدّة مسبقًا'],
  ['qa.fac.lk.snapshotFailed', '快照加载失败', 'Snapshot failed to load', 'فشل تحميل اللقطة'],
  ['qa.fac.lk.series', '近 {n} 点曲线', '{n}-point trend', 'منحنى {n} نقطة'],
  ['qa.fac.lk.platesTitle', '车牌识别 · 最近 {n} 条', 'Plate recognition · latest {n}',
   'التعرف على اللوحات · أحدث {n}'],
  ['qa.fac.lk.plate.empty', '暂无车牌识别记录', 'No plate records', 'لا توجد سجلات لوحات'],
  ['qa.fac.lk.empty', '该类别暂无设备', 'No devices in this category', 'لا توجد أجهزة في هذه الفئة'],
  ['qa.fac.lk.itemCount', '前 {n} 条', 'top {n}', 'أول {n}'],
  ['qa.fac.pl.col.plate', '车牌', 'Plate', 'اللوحة'],
  ['qa.fac.pl.col.country', '国家', 'Country', 'الدولة'],
  ['qa.fac.pl.col.vehicle', '车型', 'Vehicle type', 'نوع المركبة'],
  ['qa.fac.pl.col.lane', '车道', 'Lane', 'المسار'],
  ['qa.fac.pl.col.speed', '车速(km/h)', 'Speed (km/h)', 'السرعة (كم/س)'],
  ['qa.fac.pl.col.confidence', '置信度', 'Confidence', 'درجة الثقة'],
  ['qa.fac.pl.col.time', '识别时间', 'Recognised at', 'وقت التعرف'],

  /* ===================== 设施功能页：设备详情抽屉 ===================== */
  ['qa.fac.dev.title', '设备详情', 'Device detail', 'تفاصيل الجهاز'],
  ['qa.fac.dev.ledger', '设备台账', 'Device ledger', 'سجل الجهاز'],
  ['qa.fac.dev.telemetry', '遥测曲线', 'Telemetry', 'القياسات'],
  ['qa.fac.dev.events', '设备事件', 'Device events', 'أحداث الجهاز'],
  ['qa.fac.dev.noTelemetry', '该设备暂无遥测数据', 'No telemetry for this device', 'لا توجد قياسات لهذا الجهاز'],
  ['qa.fac.dev.noEvents', '该设备暂无事件记录', 'No events for this device', 'لا توجد أحداث لهذا الجهاز'],
  ['qa.fac.dev.col.time', '时间', 'Time', 'الوقت'],
  ['qa.fac.dev.col.value', '数值', 'Value', 'القيمة'],
  ['qa.fac.dev.col.eventType', '事件', 'Event', 'الحدث'],
  ['qa.fac.dev.col.severity', '级别', 'Severity', 'الخطورة'],
  ['qa.fac.dev.col.detail', '说明', 'Detail', 'التفصيل'],
  ['qa.fac.dev.f.code', '设备编号', 'Device code', 'رمز الجهاز'],
  ['qa.fac.dev.f.type', '设备类型', 'Device type', 'نوع الجهاز'],
  ['qa.fac.dev.f.road', '道路', 'Road', 'الطريق'],
  ['qa.fac.dev.f.stake', '桩号', 'Chainage', 'الكيلومتر'],
  ['qa.fac.dev.f.status', '状态', 'Status', 'الحالة'],
  ['qa.fac.dev.f.openDefect', '未处置缺陷', 'Open defects', 'العيوب غير المعالجة'],
  ['qa.fac.dev.f.slaBreach', 'SLA 超期', 'SLA breaches', 'تجاوزات SLA'],
  ['qa.fac.dev.f.uptime', '30 天可用率', '30-day uptime', 'التشغيل خلال 30 يومًا'],
  ['qa.fac.dev.f.mtbf', 'MTBF(h)', 'MTBF (h)', 'MTBF (ساعة)'],
  ['qa.fac.dev.f.municipality', '市政辖区', 'Municipality', 'البلدية'],
  ['qa.fac.dev.f.provider', '运维单位', 'Provider', 'الجهة المشغلة'],
  ['qa.fac.dev.f.manufacturer', '厂商', 'Manufacturer', 'الشركة المصنعة'],
  ['qa.fac.dev.f.model', '型号', 'Model', 'الطراز'],
  ['qa.fac.dev.f.installDate', '安装日期', 'Install date', 'تاريخ التركيب'],
  ['qa.fac.dev.f.ip', 'IP 地址', 'IP address', 'عنوان IP'],
  ['qa.fac.dev.f.lastEvent', '最后事件时间', 'Last event', 'آخر حدث'],
  ['qa.fac.dev.f.lastHeartbeat', '最后心跳', 'Last heartbeat', 'آخر نبضة'],
  ['qa.fac.dev.f.lonlat', '经纬度', 'Longitude / Latitude', 'خط الطول / العرض'],
  ['qa.fac.dev.f.segment', '路段编号', 'Segment', 'القطاع'],

  /* ===================== 养护规划页新增区块 ===================== */
  ['qa.plan.title', '养护方案与资源投入', 'Maintenance plans & resource inputs',
   'خطط الصيانة والمدخلات من الموارد'],
  ['qa.plan.desc', '卡塔尔 30 个养护方案（按病种分组、三型并列）· 点任一方案展开工具 / 器械 / 材料 / 人力四类明细',
   '30 Qatar maintenance plans (grouped by disease, three types side by side) · click a plan to expand tool / machine / material / labor details',
   '30 خطة صيانة في قطر (مجمعة حسب العيب وثلاثة أنواع جنبًا إلى جنب) · اضغط على خطة لعرض تفاصيل الأدوات والآلات والمواد والعمالة'],
  ['qa.plan.tenant', '租户', 'Tenant', 'المستأجر'],
  ['qa.plan.total', '方案 {n} 个', '{n} plans', '{n} خطة'],
  ['qa.plan.disease', '病种', 'Disease', 'العيب'],
  ['qa.plan.loading', '方案加载中…', 'Loading plans…', 'جارٍ تحميل الخطط…'],
  ['qa.plan.empty', '暂无养护方案', 'No maintenance plans', 'لا توجد خطط صيانة'],
  ['qa.plan.loadFailed', '方案加载失败：{msg}', 'Failed to load plans: {msg}', 'فشل تحميل الخطط: {msg}'],
  ['qa.plan.resFailed', '方案资源加载失败：{msg}', 'Failed to load plan resources: {msg}',
   'فشل تحميل موارد الخطة: {msg}'],
  ['qa.plan.col.type', '方案型', 'Plan type', 'نوع الخطة'],
  ['qa.plan.col.planName', '方案名', 'Plan name', 'اسم الخطة'],
  ['qa.plan.col.method', '工艺', 'Method', 'الأسلوب'],
  ['qa.plan.col.unit', '单位', 'Unit', 'الوحدة'],
  ['qa.plan.col.unitCost', '单价(QAR)', 'Unit cost (QAR)', 'تكلفة الوحدة (ريال)'],
  ['qa.plan.col.durability', '耐久年限', 'Durability (yr)', 'العمر (سنة)'],
  ['qa.plan.col.pciGain', 'PCI 提升', 'PCI gain', 'تحسن PCI'],
  ['qa.plan.col.decay', '年衰减', 'Decay / year', 'التدهور السنوي'],
  ['qa.plan.col.share', '四类造价占比', 'Cost share by class', 'نسبة التكلفة حسب الفئة'],
  ['qa.plan.col.resourceCount', '资源项', 'Resources', 'بنود الموارد'],
  ['qa.plan.col.detail', '资源明细', 'Resource detail', 'تفاصيل الموارد'],
  ['qa.plan.openDetail', '展开资源明细', 'Expand resource detail', 'عرض تفاصيل الموارد'],
  ['qa.plan.res.title', '资源明细（每 1 个方案单位）', 'Resource detail (per 1 plan unit)',
   'تفاصيل الموارد (لكل وحدة خطة)'],
  ['qa.plan.res.col.name', '名称', 'Name', 'الاسم'],
  ['qa.plan.res.col.spec', '规格', 'Specification', 'المواصفات'],
  ['qa.plan.res.col.unit', '单位', 'Unit', 'الوحدة'],
  ['qa.plan.res.col.qtyPerUnit', '用量 / 单位', 'Qty per unit', 'الكمية لكل وحدة'],
  ['qa.plan.res.col.rate', '单价', 'Unit rate', 'سعر الوحدة'],
  ['qa.plan.res.col.amount', '金额 / 单位', 'Amount per unit', 'المبلغ لكل وحدة'],
  ['qa.plan.res.none', '无', 'None', 'لا يوجد'],
  ['qa.plan.res.unitCostHint', '方案单价 {cost} QAR = 四类明细合计', 'Plan unit cost {cost} QAR = sum of the four classes',
   'تكلفة وحدة الخطة {cost} ريال = مجموع الفئات الأربع'],
]

/**
 * 后端原值 → 显示名：[key, zh(=库内/接口原文), en, ar]
 * zh 列**必须逐字等于库里的中文字面**（`QA_VALUE_KEYS` 就是用它做反向索引的）。
 */
const VALUE_ROWS = [
  /* ---- 流转环节 / 备注 / 处置结果（qa_maintenance_flow）---- */
  ['qa.op.dispatch', '任务派发', 'Task dispatch', 'إسناد المهمة'],
  ['qa.op.siteStart', '现场开工', 'Work start on site', 'بدء العمل في الموقع'],
  ['qa.op.feedback', '处置反馈', 'Handling feedback', 'ملاحظات المعالجة'],
  ['qa.op.complete', '工程完工', 'Works completed', 'إنجاز الأعمال'],
  ['qa.op.acceptance', '竣工验收', 'Final acceptance', 'الاستلام النهائي'],
  ['qa.op.remarkDispatch', '派发', 'Dispatched', 'تم الإسناد'],
  ['qa.op.remarkAccepted', '验收合格', 'Accepted', 'مقبول'],
  ['qa.op.resultDone', '处理完毕', 'Handled', 'تمت المعالجة'],
  ['qa.op.resultNormal', '道路通行恢复正常', 'Traffic restored to normal',
   'عودة حركة المرور إلى طبيعتها'],

  /* ---- 规格前缀（qa_plan_resource.spec = 前缀 + 资源名）---- */
  ['qa.spec.prefix', '卡塔尔养护标准', 'Qatar maintenance standard', 'معيار الصيانة القطري'],

  /* ---- 遥测单位原文（qa_device_telemetry.unit；不随 lang 解析，zh 列即接口原值）---- */
  ['qa.unitText.cyclesPerDay', '次/日', 'cycles/day', 'دورة/يوم'],
  ['qa.unitText.vehPerHour', '辆/h', 'veh/h', 'مركبة/ساعة'],
  ['qa.unitText.kwh', 'kWh', 'kWh', 'كيلوواط·ساعة'],
  ['qa.unitText.kmh', 'km/h', 'km/h', 'كم/س'],
  ['qa.unitText.ratio', '比例', 'ratio', 'نسبة'],
  ['qa.unitText.volt', 'V', 'V', 'فولت'],
  ['qa.unitText.lane', '车道', 'lane', 'مسار'],

  /* ---- 事件说明（qa_device_event.detail，库里为中文的 6 条）---- */
  ['qa.evDetail.slaBreach', 'SLA 超期未处置', 'SLA breached, not handled',
   'تجاوز اتفاقية مستوى الخدمة دون معالجة'],
  ['qa.evDetail.lightOffDetected', '夜间不亮（巡检告警）', 'Not lit at night (inspection alert)',
   'لا إضاءة ليلاً (تنبيه تفتيش)'],
  ['qa.evDetail.cameraOffline', '视频流中断', 'Video stream interrupted', 'انقطاع بث الفيديو'],
  ['qa.evDetail.loopUnderCount', '检测量显著偏低，疑似线圈故障',
   'Detected volume significantly low, suspected loop fault',
   'حجم الكشف منخفض بشكل ملحوظ، يُشتبه في خلل الحلقة'],
  ['qa.evDetail.powerFail', '馈电柜失电', 'Feeder pillar power loss', 'انقطاع التيار عن صندوق التغذية'],
  ['qa.evDetail.powerRestore', '恢复供电', 'Power restored', 'استعادة التيار'],

  /* ---- 工艺名（qa_treatment_catalog.method / qa_maintenance_item.method）---- */
  ['qa.method.routedSealTape', '开槽灌缝 + 封缝带', 'Routed crack sealing + Joint sealant tape',
   'تسوية وتعبئة الشقوق + شريط عزل الشقوق'],
  ['qa.method.slurrySeal', '稀浆封层', 'Slurry seal', 'طبقة ملاطية'],
  ['qa.method.modifiedSealing', '改性沥青灌缝', 'Modified-bitumen crack sealing',
   'تعبئة الشقوق بأسفلت محسّن'],
  ['qa.method.microSurfacing', '微表处', 'Micro-surfacing', 'الرصف الدقيق'],
  ['qa.method.cleanSealCoat', '表面清理 + 封涂', 'Surface cleaning + Seal coating',
   'تنظيف السطح + طلاء عازل'],
  ['qa.method.millAcOverlay', '铣刨 + AC 重铺', 'Milling + AC overlay', 'تفريز + إعادة رصف أسفلتي'],
  ['qa.method.mill60AcBase', '铣刨 60mm + AC 重铺 + 基层处理',
   'Milling 60 mm + AC overlay + Base course treatment',
   'تفريز 60 مم + إعادة رصف أسفلتي + معالجة طبقة الأساس'],
  ['qa.method.crackSealPatch', '裂缝灌缝 + 局部挖补', 'Crack sealing + Local patching',
   'تعبئة الشقوق + ترقيع موضعي'],
  ['qa.method.localPatchAcOverlay', '局部挖补 + AC 重铺', 'Local patching + AC overlay',
   'ترقيع موضعي + إعادة رصف أسفلتي'],
  ['qa.method.mill40AcOverlay', '铣刨 40mm + AC 重铺', 'Milling 40 mm + AC overlay',
   'تفريز 40 مم + إعادة رصف أسفلتي'],
  ['qa.method.shoulderDrainage', '路肩重建 + 排水改善', 'Shoulder reconstruction + Drainage improvement',
   'إعادة إنشاء الكتف + تحسين الصرف'],
  ['qa.method.fogSeal', '雾封层', 'Fog seal', 'طبقة ضبابية'],
  ['qa.method.slurrySealOverlay', '稀浆封层 + 罩面', 'Slurry seal + Overlay', 'طبقة ملاطية + طبقة تغطية'],
  ['qa.method.kerbFullReplace', '路缘石整段更换 + 基础修复',
   'Full-section kerb replacement + Base repair', 'استبدال كامل للأرصفة + إصلاح القاعدة'],
  ['qa.method.mill30AcOverlay', '铣刨 30mm + AC 重铺', 'Milling 30 mm + AC overlay',
   'تفريز 30 مم + إعادة رصف أسفلتي'],
  ['qa.method.edgeFillCompact', '边缘填补 + 压实', 'Edge filling + Compaction', 'ردم الحافة + دمك'],
  ['qa.method.emulsionSlurrySeal', '乳化沥青稀浆封层', 'Emulsified asphalt slurry seal',
   'طبقة إسفلتية مستحلبة'],
  ['qa.method.kerbRebuildDrainage', '路缘石重建 + 排水整治', 'Kerb reconstruction + Drainage rehabilitation',
   'إعادة إنشاء الأرصفة + تأهيل الصرف'],
  ['qa.method.coldMixPatch', '冷补料修补', 'Cold-mix patching', 'ترقيع بالخلطة الباردة'],
  ['qa.method.localPatch', '局部挖补', 'Local patching', 'ترقيع موضعي'],
  ['qa.method.mill50AcMarking', '铣刨 50mm + AC 重铺 + 标线恢复',
   'Milling 50 mm + AC overlay + Marking restoration',
   'تفريز 50 مم + إعادة رصف أسفلتي + إعادة تنفيذ العلامات'],
  ['qa.method.kerbPartialReplace', '路缘石局部更换', 'Partial kerb replacement', 'استبدال جزئي للأرصفة'],
  ['qa.method.edgeWidenCompact', '边缘加宽 + 压实', 'Edge widening + Compaction', 'توسيع الحافة + دمك'],
  ['qa.method.millAcGeogrid', '铣刨 + AC 重铺 + 土工格栅',
   'Milling + AC overlay + Geogrid reinforcement', 'تفريز + إعادة رصف أسفلتي + تقوية بالشبكة الجيولوجية'],
  ['qa.method.cutHotMixSealTest', '切割 + 热拌 + 封边 + 压实检测',
   'Saw cutting + Hot mix + Edge sealing + Compaction testing',
   'قطع + خلطة ساخنة + عزل الحواف + اختبار الدمك'],
  ['qa.method.cutHotMixPatch', '切割 + 热拌沥青修补', 'Saw cutting + Hot-mix asphalt patching',
   'قطع + ترقيع بالخلطة الساخنة'],
  ['qa.method.hotRecycleCompact', '就地热再生 + 局部压实', 'Hot in-place recycling + Local compaction',
   'إعادة تدوير حرارية موضعية + دمك موضعي'],

  /* ---- 资源名（qa_order_resource / qa_plan_resource.resource_name，全集 34 条）---- */
  ['qa.res.coneBarrier', '安全锥/围挡', 'Safety cones / barriers', 'أقماع السلامة والحواجز'],
  ['qa.res.trafficMarshal', '交通疏导员', 'Traffic marshal', 'منظّم المرور'],
  ['qa.res.worker', '养护工', 'Maintenance worker', 'عامل صيانة'],
  ['qa.res.siteEngineer', '现场工程师', 'Site engineer', 'مهندس موقع'],
  ['qa.res.water', '水', 'Water', 'ماء'],
  ['qa.res.generator', '移动发电机', 'Mobile generator', 'مولد كهربائي متنقل'],
  ['qa.res.roadCutter', '路面切割机', 'Road cutter', 'ماكينة قطع الرصف'],
  ['qa.res.cuttingBlade', '路面切割片', 'Cutting blade', 'شفرة قطع'],
  ['qa.res.sealingMachine', '沥青灌缝机', 'Bitumen crack sealing machine',
   'ماكينة تعبئة شقوق الأسفلت'],
  ['qa.res.sealingGun', '灌缝枪', 'Sealant gun', 'مسدس تعبئة الشقوق'],
  ['qa.res.sealTape', '封缝带', 'Joint sealant tape', 'شريط عزل الشقوق'],
  ['qa.res.bitumenSealant', '改性沥青密封胶', 'Modified bitumen sealant',
   'مانع تسرب أسفلتي محسّن'],
  ['qa.res.dumpTruck', '自卸运输车', 'Dump truck', 'شاحنة قلابة'],
  ['qa.res.machineOperator', '机械操作手', 'Machine operator', 'مشغل الآلات'],
  ['qa.res.inspector', '质检员', 'Quality inspector', 'مفتش الجودة'],
  ['qa.res.steelRuler', '钢尺/水准尺', 'Steel rule / level staff', 'مسطرة فولاذية / قضيب تسوية'],
  ['qa.res.emulsion', '改性乳化沥青', 'Modified emulsified asphalt', 'أسفلت مستحلب محسّن'],
  ['qa.res.pneumaticRoller', '胶轮压路机', 'Pneumatic tyre roller', 'مدحلة بإطارات مطاطية'],
  ['qa.res.markingPaint', '标线涂料', 'Road marking paint', 'دهان علامات الطريق'],
  ['qa.res.acMixture', 'AC 沥青混合料', 'AC asphalt mixture', 'خلطة أسفلتية (AC)'],
  ['qa.res.paver', '沥青摊铺机', 'Asphalt paver', 'ماكينة رصف الأسفلت'],
  ['qa.res.millingMachine', '铣刨机(W2000)', 'Milling machine (W2000)', 'ماكينة تفريز (W2000)'],
  ['qa.res.tandemRoller', '双钢轮压路机', 'Tandem steel-wheel roller',
   'مدحلة بأسطوانتين فولاذيتين'],
  ['qa.res.markingLayout', '标线放样工具', 'Marking layout tools', 'أدوات تخطيط العلامات'],
  ['qa.res.aggregate', '碎石骨料(3-5mm)', 'Crushed aggregate (3–5 mm)', 'ركام مكسر (3–5 مم)'],
  ['qa.res.distributor', '沥青洒布车', 'Bitumen distributor', 'شاحنة توزيع الأسفلت'],
  ['qa.res.blower', '吹尘机', 'Air blower', 'منفاخ هواء'],
  ['qa.res.slurryTruck', '稀浆封层车', 'Slurry seal truck', 'شاحنة الطبقة الملاطية'],
  ['qa.res.compactionTester', '压实检测仪', 'Compaction tester', 'جهاز اختبار الدمك'],
  ['qa.res.precastKerb', '预制路缘石', 'Precast kerb', 'حجر رصيف مسبق الصب'],
  ['qa.res.cement', '水泥', 'Cement', 'أسمنت'],
  ['qa.res.smallCompactor', '小型压实机具', 'Small compaction equipment', 'معدات دمك صغيرة'],
  ['qa.res.coldMix', '冷补料', 'Cold mix', 'خلطة باردة'],
  ['qa.res.hotRecycler', '热再生加热机', 'Hot recycling heater', 'ماكينة تسخين إعادة التدوير'],
]

/**
 * 计量单位显示名：[key, 单位 code（= 接口里的 `unit` 原值）, zh, en, ar]
 * 为什么单独一张表：接口里 `unit` 是 **code**（`m` / `m2` / `套`），而词典域 `unit` 的
 * zh 显示名是「米 / 平方米 / 套」——原值 ≠ 中文显示名，塞不进 VALUE_ROWS 的「原文→词条」口径。
 * 大多数接口同时给了随 lang 解析的 `unit_name`，这里是它缺失时的兜底。
 */
const UNIT_ROWS = [
  ['qa.unit.m', 'm', '米', 'm', 'م'],
  ['qa.unit.m2', 'm2', '平方米', 'm²', 'م²'],
  ['qa.unit.m3', 'm3', '立方米', 'm³', 'م³'],
  ['qa.unit.kg', 'kg', '千克', 'kg', 'كجم'],
  ['qa.unit.t', 't', '吨', 't', 'طن'],
  ['qa.unit.pcs', 'pcs', '件', 'pcs', 'قطعة'],
  ['qa.unit.person_day', 'person_day', '工日', 'person-day', 'يوم عمل'],
  ['qa.unit.machine_shift', 'machine_shift', '台班', 'machine-shift', 'وردية آلة'],
  ['qa.unit.set', '套', '套', 'set', 'طقم'],
  ['qa.unit.piece', '把', '把', 'piece', 'قطعة'],
  ['qa.unit.blade', '片', '片', 'blade', 'شفرة'],
  ['qa.unit.unit', '台', '台', 'unit', 'وحدة'],
  ['qa.unit.liter', 'L', '升', 'L', 'لتر'],
  ['qa.unit.roll', 'roll', '卷', 'roll', 'لفة'],
  ['qa.unit.bag', 'bag', '袋', 'bag', 'كيس'],
  ['qa.unit.lot', 'lot', '批', 'lot', 'دفعة'],
]

/**
 * 病种显示名：[key, 病种 code（= 接口 `main_disease` / `disease_code` 原值）, zh, en, ar]
 * 取自 `public.qa_dict_i18n` 的 `disease` 域（与后端 `_t(cur,'disease',...)` 同一份口径）。
 * 用途：工单里 `main_disease` 为空（整体养护类工单）时，方案名要按 plan_code 里的病种码回填，
 * 否则只能显示中文 `plan_name` → EN/AR 下就是残留。
 */
const DISEASE_ROWS = [
  ['qa.disease.long', 'long', '纵向裂缝', 'Longitudinal Crack', 'تشقق طولي'],
  ['qa.disease.tran', 'tran', '横向裂缝', 'Transverse Crack', 'تشقق عرضي'],
  ['qa.disease.mesh', 'mesh', '网状裂缝', 'Mesh Crack', 'تشقق شبكي'],
  ['qa.disease.allg', 'allg', '龟裂', 'Alligator Crack', 'تشقق تمساحي'],
  ['qa.disease.spall', 'spall', '表面剥落', 'Surface Spalling', 'تقشر سطحي'],
  ['qa.disease.kerb', 'kerb', '路缘石损坏', 'Kerb Damage', 'تلف حجر الرصيف'],
  ['qa.disease.poth', 'poth', '坑槽', 'Pothole', 'حفرة'],
  ['qa.disease.edge', 'edge', '边缘塌陷', 'Edge Failure', 'انهيار الحافة'],
  ['qa.disease.bled', 'bled', '泛油', 'Bleeding', 'نزف الأسفلت'],
  ['qa.disease.depr', 'depr', '凹陷', 'Depression', 'هبوط'],
  ['qa.disease.lanedrp', 'lanedrp', '车道凹陷', 'Lane Depression', 'هبوط مسار المرور'],
  ['qa.disease.patc', 'patc', '修补', 'Patching', 'ترقيع'],
  ['qa.disease.ravl', 'ravl', '松散', 'Ravelling', 'تناثر الحبيبات'],
  ['qa.disease.rut', 'rut', '车辙', 'Rutting', 'أخاديد العجلات'],
  ['qa.disease.shov', 'shov', '拥包', 'Shoving', 'زحف الأسفلت'],
  ['qa.disease.unclassified', 'unclassified', '未分类病害', 'Unclassified', 'غير مصنف'],
]

const buildLang = (rows, index) => {
  const out = {}

  for (const row of rows) out[row[0]] = row[index]

  return out
}

/** zh / en / ar 三语表（key 集合由同一份行数组生成，结构上不可能错位）
 *  列序：ROWS = [key, zh, en, ar]；VALUE_ROWS 同；UNIT_ROWS / DISEASE_ROWS = [key, code, zh, en, ar] */
export default {
  zh: {
    ...buildLang(ROWS, 1), ...buildLang(VALUE_ROWS, 1),
    ...buildLang(UNIT_ROWS, 2), ...buildLang(DISEASE_ROWS, 2),
  },
  en: {
    ...buildLang(ROWS, 2), ...buildLang(VALUE_ROWS, 2),
    ...buildLang(UNIT_ROWS, 3), ...buildLang(DISEASE_ROWS, 3),
  },
  ar: {
    ...buildLang(ROWS, 3), ...buildLang(VALUE_ROWS, 3),
    ...buildLang(UNIT_ROWS, 4), ...buildLang(DISEASE_ROWS, 4),
  },
}

/**
 * 「后端原值 → 词条 key」反向索引（**key 用 zh 原文**）。
 * 页面里所有「接口按原值返回、三语未解析」的字段（流转环节 / 备注 / 处置结果 /
 * 资源名 / 工艺名 / 事件说明 / 规格前缀）都过一遍这张表：
 * 命中就用当前语言的词条，未命中原样返回（后端以后自己解析成英文/阿语时也不会重复翻译）。
 */
export const QA_VALUE_KEYS = Object.fromEntries(VALUE_ROWS.map((row) => [row[1], row[0]]))

/** 资源名 → 词条 key（规格 / 名称两处复用） */
export const QA_RESOURCE_KEYS = Object.fromEntries(
  VALUE_ROWS.filter((row) => row[0].startsWith('qa.res.')).map((row) => [row[1], row[0]]),
)

/** 工艺名 → 词条 key */
export const QA_METHOD_KEYS = Object.fromEntries(
  VALUE_ROWS.filter((row) => row[0].startsWith('qa.method.')).map((row) => [row[1], row[0]]),
)

/** 计量单位 code（接口 `unit` 原值）→ 词条 key */
export const QA_UNIT_KEYS = Object.fromEntries(UNIT_ROWS.map((row) => [row[1], row[0]]))

/** 病种 code（接口 `main_disease` / `disease_code` 原值）→ 词条 key */
export const QA_DISEASE_KEYS = Object.fromEntries(DISEASE_ROWS.map((row) => [row[1], row[0]]))

/**
 * 方案名显示文本（三语）。
 *
 * 为什么要拼而不能直接用接口的 `plan_name`：`qa_treatment_catalog.plan_name` 是
 * **中文自由文本**（如「LONG 经济型方案」），后端在 EN/AR 下原样返回 → 直接显示就是中文残留。
 * 而 `disease_name` / `main_disease_name` / `plan_type_name` 都是随 lang 解析好的，
 * 用它们重组即可得到三语方案名。
 *
 * 病种名缺失时（整体养护类工单 `main_disease` 为空）依次回落到：
 *   `disease_code` → plan_code 中的病种码（`QA-LONG-ECON` → `long`）→ plan_name 前缀（`LONG`）。
 * 三条都拿不到才回落到接口原值（宁可显示原值也不显示空）。
 *
 * @param row 工单 / 方案行
 * @param t   词条函数（bizT）
 * @param lang 当前语言
 */
export const qaPlanLabel = (row, t, lang) => {
  if (!row) return '—'
  const typeName = row.plan_type_name || ''
  let disease = row.main_disease_name || row.disease_name || ''

  if (!disease) {
    const candidates = []
    const code = String(row.disease_code || row.main_disease || '')

    if (code) candidates.push(code)
    const fromPlan = /^QA-([A-Z]+)-/.exec(String(row.plan_code || ''))
    const fromName = /^([A-Z]+)\s/.exec(String(row.plan_name || ''))

    if (fromPlan) candidates.push(fromPlan[1].toLowerCase())
    if (fromName) candidates.push(fromName[1].toLowerCase())
    for (const c of candidates) {
      const key = QA_DISEASE_KEYS[String(c).toLowerCase()]

      if (key) {
        disease = t(key)
        break
      }
    }
  }

  if (!disease || !typeName) return row.plan_name || row.plan_code || '—'
  if (lang === 'zh') return `${disease} ${typeName}方案`
  if (lang === 'ar') return `خطة ${typeName} ${disease}`

  return `${disease} ${typeName} Plan`
}

/** 综合等级（后端 `composite_grade` 恒为中文）→ 词条 key */export const QA_GRADE_KEYS = {
  优: 'qa.grade.excellent',
  良: 'qa.grade.good',
  中: 'qa.grade.fair',
  次: 'qa.grade.poor',
  差: 'qa.grade.veryPoor',
}

/** 规格前缀（`spec = 前缀 + 资源名`）—— 单独导出便于页面判断 */
export const QA_SPEC_PREFIX = '卡塔尔养护标准'
