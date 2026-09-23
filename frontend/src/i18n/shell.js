/**
 * 应用外壳（左侧导航 / 顶栏 / 页脚 / 品牌区）词条表 —— 自建轻量方案，零新依赖。
 *
 * 与浮层（`components/globe/i18n.js`）的关系（刻意这样设计）：
 *   · **词条完全独立**：外壳文案全部写在本文件，浮层文案全部写在 globe/i18n.js，
 *     两边互不引用对方的 key（改外壳不会碰浮层，反之亦然）；
 *   · **locale 是同一个单例**：这里 import 的就是 globe/i18n.js 里那个模块级 `locale` ref，
 *     所以「切一处、两处都变」——在大屏右上切 EN，回到后台页面导航也是 EN；反之亦然。
 *     同时共用一个 localStorage key（`maintain.globe.locale`），刷新后保持。
 *
 * 口径（与浮层一致）：
 *   1. **只翻译界面文案**（导航名/描述、页面标题与副标题、页脚、品牌名）；
 *   2. **数据一律保持后端/用户原样**：租户名、会话标题、路名、金额、模型名…
 *      这些不是文案，翻译了就等于篡改数据；
 *   3. **业务页面内部的文案不在本文件范围内**（本次只做外壳，见报告"遗留问题"）。
 */
import { computed } from 'vue'

// 复用浮层的 locale 单例（这是"共享同一语言"的唯一耦合点，刻意保留）
import { locale as sharedLocale } from '../components/globe/i18n'

/** 语言列表：与浮层同一份，直接复用（避免两处不一致） */
export { locales, setLocale } from '../components/globe/i18n'

/** 当前语言（与浮层同一个 ref） */
export const locale = sharedLocale

const DICT = {
  zh: {
    // ---------- 品牌区（侧边栏左上）----------
    'brand.name': '养护管理',
    'brand.sub': 'Maintain SaaS',
    /* 顶栏「养护大屏」入口（第七轮新增）：跳到唯一的大屏路由 /#/screen */
    'screen.enter': '养护大屏',
    'screen.enterTitle': '进入养护决策大屏（全屏）',
    'nav.aria': '主导航',

    // ---------- 左侧导航（名称 + 描述）----------
    'nav.chat': '病害问答',
    'nav.chat.desc': '养护建议 · 造价参考',
    'nav.tenants': '租户管理',
    'nav.tenants.desc': '租户增删改查 · 台账导入',
    'nav.vector': '向量知识库',
    'nav.vector.desc': '全库数据浏览',
    'nav.planning': '养护规划',
    'nav.planning.desc': '需求分析 · 项目库',
    'nav.pricing': '细目清单',
    'nav.pricing.desc': '标准单价浏览',
    'nav.patrol': '巡查数据',
    'nav.patrol.desc': '巡查看板 · 热区地图 · 病害问诊',
    'nav.cause': '成因分析',
    'nav.cause.desc': '病害成因假设 · 排除项 · 验证建议',
    'nav.coder': '代码生成',
    'nav.coder.desc': '对话生成网页 · 读取数据',
    'nav.maintenance': '养护历史',
    'nav.maintenance.desc': '工单流转 · 修复明细 · 资源投入',
    'nav.facility': '设施功能',
    'nav.facility.desc': '设施盘点 · 状态监控 · 数据链接',

    // ---------- 顶栏（标题 + 副标题）----------
    'title.default': '养护管理平台',
    'sub.chat.new': '开始新的对话',
    'sub.tenants': '租户管理 · 增删改查与台账导入',
    'sub.vector': '向量知识库 · 全库数据',
    'sub.planning': '养护规划 · 需求分析到项目库',
    'sub.pricing': '细目清单 · 标准单价',
    'sub.patrol.map': '巡查数据 · 热区地图',
    'sub.patrol.ask': '巡查数据 · 病害问诊',
    'sub.patrol': '巡查数据 · 巡查看板',
    'sub.coder': '代码生成 · 对话生成网页',
    'sub.maintenance': '养护历史 · 工单流转与资源投入',
    'sub.facility': '设施功能 · 盘点与状态监控',

    // ---------- 页脚 ----------
    'foot.status': '本地大模型已连接',

    // ---------- 语言切换（外壳入口）----------
    'lang.aria': '语言切换',
    'lang.switchTo': '切换到 {name}',
  },

  en: {
    'brand.name': 'Maintenance',
    'brand.sub': 'Maintain SaaS',
    'screen.enter': 'Big screen',
    'screen.enterTitle': 'Open the maintenance decision big screen (fullscreen)',
    'nav.aria': 'Main navigation',

    'nav.chat': 'Disease Q&A',
    'nav.chat.desc': 'Recommendations · cost reference',
    'nav.tenants': 'Tenant Admin',
    'nav.tenants.desc': 'Create/read/update/delete · ledger import',
    'nav.vector': 'Vector Knowledge Base',
    'nav.vector.desc': 'Browse the whole collection',
    'nav.planning': 'Maintenance Planning',
    'nav.planning.desc': 'Requirement analysis · project library',
    'nav.pricing': 'Price Items',
    'nav.pricing.desc': 'Standard unit prices',
    'nav.patrol': 'Patrol Data',
    'nav.patrol.desc': 'Patrol dashboard · hotspot map · disease consult',
    'nav.cause': 'Cause Analysis',
    'nav.cause.desc': 'Cause hypotheses · ruled out · verification advice',
    'nav.coder': 'Code Generation',
    'nav.coder.desc': 'Chat-generated pages · read data',
    'nav.maintenance': 'Maintenance History',
    'nav.maintenance.desc': 'Order flow · repair items · resource inputs',
    'nav.facility': 'Facility Assets',
    'nav.facility.desc': 'Asset inventory · condition monitoring · data links',

    'title.default': 'Maintenance Platform',
    'sub.chat.new': 'Start a new conversation',
    'sub.tenants': 'Tenant admin · CRUD and ledger import',
    'sub.vector': 'Vector knowledge base · whole collection',
    'sub.planning': 'Maintenance planning · from analysis to project library',
    'sub.pricing': 'Price items · standard unit prices',
    'sub.patrol.map': 'Patrol data · hotspot map',
    'sub.patrol.ask': 'Patrol data · disease consult',
    'sub.patrol': 'Patrol data · dashboard',
    'sub.coder': 'Code generation · chat-generated pages',
    'sub.maintenance': 'Maintenance history · order flow and resource inputs',
    'sub.facility': 'Facility assets · inventory and condition monitoring',

    'foot.status': 'Local LLM connected',

    'lang.aria': 'Language switch',
    'lang.switchTo': 'Switch to {name}',
  },

  ar: {
    'brand.name': 'إدارة الصيانة',
    'brand.sub': 'Maintain SaaS',
    'screen.enter': 'الشاشة الكبيرة',
    'screen.enterTitle': 'افتح شاشة اتخاذ قرارات الصيانة (ملء الشاشة)',
    'nav.aria': 'التنقل الرئيسي',

    'nav.chat': 'أسئلة العيوب',
    'nav.chat.desc': 'التوصيات · مرجع التكلفة',
    'nav.tenants': 'إدارة المستأجرين',
    'nav.tenants.desc': 'إضافة وتعديل وحذف · استيراد السجلات',
    'nav.vector': 'قاعدة المتجهات',
    'nav.vector.desc': 'تصفح كامل البيانات',
    'nav.planning': 'تخطيط الصيانة',
    'nav.planning.desc': 'تحليل المتطلبات · مكتبة المشاريع',
    'nav.pricing': 'بنود الأسعار',
    'nav.pricing.desc': 'أسعار الوحدة القياسية',
    'nav.patrol': 'بيانات المسح',
    'nav.patrol.desc': 'لوحة المسح · خريطة المناطق الساخنة · استشارة العيوب',
    'nav.cause': 'تحليل الأسباب',
    'nav.cause.desc': 'فرضيات الأسباب · المستبعدات · توصيات التحقق',
    'nav.coder': 'توليد الكود',
    'nav.coder.desc': 'توليد صفحات بالمحادثة · قراءة البيانات',
    'nav.maintenance': 'سجل الصيانة',
    'nav.maintenance.desc': 'تدفق الأوامر · بنود الإصلاح · المدخلات من الموارد',
    'nav.facility': 'المنشآت ووظائفها',
    'nav.facility.desc': 'جرد المنشآت · مراقبة الحالة · روابط البيانات',

    'title.default': 'منصة إدارة الصيانة',
    'sub.chat.new': 'ابدأ محادثة جديدة',
    'sub.tenants': 'إدارة المستأجرين · إضافة وتعديل وحذف واستيراد السجلات',
    'sub.vector': 'قاعدة المتجهات · كامل البيانات',
    'sub.planning': 'تخطيط الصيانة · من تحليل المتطلبات إلى مكتبة المشاريع',
    'sub.pricing': 'بنود الأسعار · أسعار الوحدة القياسية',
    'sub.patrol.map': 'بيانات المسح · خريطة المناطق الساخنة',
    'sub.patrol.ask': 'بيانات المسح · استشارة العيوب',
    'sub.patrol': 'بيانات المسح · لوحة المسح',
    'sub.coder': 'توليد الكود · صفحات بالمحادثة',
    'sub.maintenance': 'سجل الصيانة · تدفق الأوامر والمدخلات من الموارد',
    'sub.facility': 'المنشآت · الجرد ومراقبة الحالة',

    'foot.status': 'النموذج المحلي متصل',

    'lang.aria': 'تبديل اللغة',
    'lang.switchTo': 'التبديل إلى {name}',
  },
}

/** 当前语言是否 RTL（外壳布局用：`dir` 挂在 .app-shell 上，不动 documentElement） */
export const shellRtl = computed(() => locale.value === 'ar')

/** 外壳书写方向 */
export const shellDir = computed(() => (shellRtl.value ? 'rtl' : 'ltr'))

/**
 * 取外壳词条：shellT('nav.chat')
 *   · 支持 `{name}` 占位符；
 *   · 缺失词条回退中文，再回退 key 本身（绝不返回 undefined 让界面出现 "undefined"）；
 *   · 在模板/computed 里调用即自动依赖 locale → 切语言即时生效。
 */
export const shellT = (key, params) => {
  const table = DICT[locale.value] || DICT.zh
  let text = table[key]

  if (text === undefined) text = DICT.zh[key]
  if (text === undefined) return key
  if (!params) return text

  return text.replace(/\{(\w+)\}/g, (match, name) => {
    const value = params[name]

    return value === undefined || value === null || value === '' ? '—' : String(value)
  })
}

/** 外壳词条总数（自检用） */
export const shellDictSize = (key = 'zh') => Object.keys(DICT[key]).length
