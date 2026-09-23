/**
 * vectorKb 页面词条。
 *
 * 契约（见 ../business.js 头部注释，验收脚本会断言）：
 *   · key 前缀固定 `vec.`；三语 key 集合必须完全一致；
 *   · 只放界面文案，数据值（后端返回的名字/金额/路名/用户输入）不进词条；
 *   · 占位符 `{name}`；缺失会回退中文再回退 key。
 *
 * 说明：租户名、租户编码、集合名、条目正文与 payload 标签（category/source 等）都是数据，
 * 一律不进词条；这里只放模块名与说明、空状态、筛选器、统计句式、错误前缀等界面文案。
 */
export default {
  zh: {
    // ---------- 页头 ----------
    'vec.title': '向量知识库',
    'vec.desc': '按业务模块查阅：租户台账案例 / 通用知识 / 路面规范，支持关键词与分类筛选',

    // ---------- 模块（一级） ----------
    'vec.modulesAria': '知识模块',
    'vec.mod.tenant': '租户数据',
    'vec.mod.tenantDesc': '各租户历史台账案例（Excel 导入后进入对应租户集合）',
    'vec.mod.general': '通用知识',
    'vec.mod.generalDesc': '通用养护规范精选条目（全局共享知识）',
    'vec.mod.spec': '路面规范',
    'vec.mod.specDesc': '行业规范全文（JTG5310 / CJJ36 / 水泥 / 沥青）',

    // ---------- 知识包（集合名 → 易读名） ----------
    'vec.pack.generalMaintain': '通用养护规范',
    'vec.pack.jtg5310': 'JTG5310 决策规范',
    'vec.pack.cjj36': 'CJJ36 城镇道路',
    'vec.pack.cement': 'JTJ073.1 水泥路面',
    'vec.pack.asphalt': 'JTG5142 沥青路面',

    // ---------- 数据源与筛选 ----------
    'vec.srcEmpty': '该模块暂无数据源（注册租户/导入数据/seed 后出现）',
    'vec.querying': '查询中…',
    'vec.nPoints': '{shown} / {total} 条',
    'vec.searchPlaceholder': '关键词筛选（如：坑槽 / 灌缝 / 强度）',
    'vec.allCategories': '全部分类',

    // ---------- 状态与空态 ----------
    'vec.loading': '加载数据…',
    'vec.pickSource': '从左侧选择一个数据源查看内容',
    'vec.noKeywordMatch': '无符合关键词的数据',
    'vec.sourceEmpty': '该数据源暂无内容',
    'vec.noCategoryMatch': '当前分类下无匹配数据',
    'vec.noBody': '（无正文）',

    // ---------- 错误 ----------
    'vec.err.load': '加载失败：{msg}',
    'vec.err.points': '数据加载失败：{msg}',
  },

  en: {
    // ---------- Header ----------
    'vec.title': 'Vector Knowledge Base',
    'vec.desc': 'Browse by business module: tenant ledger cases / general knowledge / pavement specs, with keyword and category filters',

    // ---------- Modules ----------
    'vec.modulesAria': 'Knowledge modules',
    'vec.mod.tenant': 'Tenant data',
    'vec.mod.tenantDesc': 'Tenant ledger case history (Excel imports go into the matching tenant collection)',
    'vec.mod.general': 'General knowledge',
    'vec.mod.generalDesc': 'Selected general maintenance spec entries (globally shared knowledge)',
    'vec.mod.spec': 'Pavement specs',
    'vec.mod.specDesc': 'Full industry specs (JTG5310 / CJJ36 / cement / asphalt)',

    // ---------- Knowledge packs ----------
    'vec.pack.generalMaintain': 'General maintenance spec',
    'vec.pack.jtg5310': 'JTG5310 decision spec',
    'vec.pack.cjj36': 'CJJ36 urban roads',
    'vec.pack.cement': 'JTJ073.1 cement pavement',
    'vec.pack.asphalt': 'JTG5142 asphalt pavement',

    // ---------- Sources and filters ----------
    'vec.srcEmpty': 'No data source in this module yet (appears after registering a tenant / importing data / seeding)',
    'vec.querying': 'Querying…',
    'vec.nPoints': '{shown} / {total} items',
    'vec.searchPlaceholder': 'Filter by keyword (e.g. pothole / crack sealing / strength)',
    'vec.allCategories': 'All categories',

    // ---------- States ----------
    'vec.loading': 'Loading data…',
    'vec.pickSource': 'Select a data source on the left to view its content',
    'vec.noKeywordMatch': 'No data matches the keyword',
    'vec.sourceEmpty': 'This data source has no content yet',
    'vec.noCategoryMatch': 'No matching data in this category',
    'vec.noBody': '(no text)',

    // ---------- Errors ----------
    'vec.err.load': 'Load failed: {msg}',
    'vec.err.points': 'Failed to load data: {msg}',
  },

  ar: {
    // ---------- الترويسة ----------
    'vec.title': 'قاعدة المتجهات',
    'vec.desc': 'تصفح حسب وحدة العمل: حالات سجلات المستأجرين / المعرفة العامة / مواصفات الرصف، مع تصفية بالكلمات والمصنفات',

    // ---------- الوحدات ----------
    'vec.modulesAria': 'وحدات المعرفة',
    'vec.mod.tenant': 'بيانات المستأجرين',
    'vec.mod.tenantDesc': 'حالات سجلات المستأجرين (تُضاف استيرادات Excel إلى مجموعة المستأجر المطابقة)',
    'vec.mod.general': 'معرفة عامة',
    'vec.mod.generalDesc': 'بنود مختارة من مواصفات الصيانة العامة (معرفة مشتركة)',
    'vec.mod.spec': 'مواصفات الرصف',
    'vec.mod.specDesc': 'النصوص الكاملة للمواصفات (JTG5310 / CJJ36 / الأسمنت / الإسفلت)',

    // ---------- حزم المعرفة ----------
    'vec.pack.generalMaintain': 'مواصفات الصيانة العامة',
    'vec.pack.jtg5310': 'مواصفات القرار JTG5310',
    'vec.pack.cjj36': 'CJJ36 للطرق الحضرية',
    'vec.pack.cement': 'JTJ073.1 للرصف الأسمنتي',
    'vec.pack.asphalt': 'JTG5142 للرصف الإسفلتي',

    // ---------- المصادر والتصفية ----------
    'vec.srcEmpty': 'لا يوجد مصدر بيانات في هذه الوحدة بعد (يظهر بعد تسجيل مستأجر أو استيراد بيانات أو seed)',
    'vec.querying': 'جارٍ الاستعلام…',
    'vec.nPoints': '{shown} / {total} عنصر',
    'vec.searchPlaceholder': 'تصفية بالكلمة (مثل: حفرة / تعبئة الشقوق / المقاومة)',
    'vec.allCategories': 'كل المصنفات',

    // ---------- الحالات ----------
    'vec.loading': 'جارٍ تحميل البيانات…',
    'vec.pickSource': 'اختر مصدر بيانات من اليسار لعرض محتواه',
    'vec.noKeywordMatch': 'لا توجد بيانات مطابقة للكلمة',
    'vec.sourceEmpty': 'لا يحتوي مصدر البيانات هذا على محتوى',
    'vec.noCategoryMatch': 'لا توجد بيانات مطابقة في هذا المصنف',
    'vec.noBody': '(لا يوجد نص)',

    // ---------- الأخطاء ----------
    'vec.err.load': 'فشل التحميل: {msg}',
    'vec.err.points': 'فشل تحميل البيانات: {msg}',
  },
}
