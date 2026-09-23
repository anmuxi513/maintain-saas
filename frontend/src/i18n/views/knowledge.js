/**
 * knowledge 页面词条。
 *
 * 契约（见 ../business.js 头部注释，验收脚本会断言）：
 *   · key 前缀固定 `kb.`；三语 key 集合必须完全一致；
 *   · 只放界面文案，数据值（后端返回的名字/金额/路名/用户输入）不进词条；
 *   · 占位符 `{name}`；缺失会回退中文再回退 key。
 *
 * 说明：租户名、租户编码、集合名（collection_tenant_xxx）、id、状态码、导入错误的
 * 明细行（后端返回）都是数据，一律不进词条；这里只放界面框架文案。
 */
export default {
  zh: {
    // ---------- 左列：租户管理 ----------
    'kb.tenantTitle': '租户管理',
    'kb.tenantDescBefore': '每个租户独立向量集合（',
    'kb.tenantDescAfter': '），数据完全隔离。点击选中，右侧台账导入写入该租户。',
    'kb.nTenants': '{n} 个',
    'kb.tenantFallback': '租户',
    'kb.tenantMeta': 'id={id} · {status}',
    'kb.statusActive': '正常',
    'kb.statusDisabled': '禁用',
    'kb.rename': '改名',
    'kb.delete': '删除',
    'kb.save': '保存',
    'kb.cancel': '取消',
    'kb.tenantEmpty': '暂无租户，请在下方新增第一个租户',
    'kb.confirmDeleteText': '删除租户将同时清除其向量集合（含全部台账案例），且不可恢复。确认删除该租户？',
    'kb.confirmDelete': '确认删除',
    'kb.addTenant': '新增租户',
    'kb.adding': '新增中…',
    'kb.tenantName': '租户名称',
    'kb.tenantCode': '租户编码',
    'kb.namePlaceholder': '如：市政集团三分公司',
    'kb.codePlaceholder': '如：muni3（英文/数字）',

    // ---------- 右列：Excel 台账导入 ----------
    'kb.importTitle': 'Excel 台账导入',
    'kb.importDescBefore': '上传历史养护台账（.xlsx），自动清洗并向量化写入',
    'kb.importDescStrong': '当前选中租户',
    'kb.importDescAfter': '集合；之后提问即可引用该租户历史造价案例。',
    'kb.importToLabel': '导入到：',
    'kb.notSelected': '未选择',
    'kb.dropTitle': '选择 Excel 台账文件',
    'kb.dropSub': '支持 .xlsx / .xls，列结构见下方模板',
    'kb.chooseFile': '选择文件',
    'kb.startImport': '开始导入',
    'kb.importing': '导入中…',
    'kb.emptyTenant': '请先在左侧「租户管理」选择或新增一个租户，再导入台账。',
    'kb.downloadTemplate': '下载 Excel 导入模板',
    'kb.importDone': '导入完成：成功 {ok} / {total} 行',
    'kb.resultNote': '集合：{collection} · 可前往「病害问答」引用本租户案例提问',
    'kb.templateFilename': '台账导入模板.xlsx',

    // ---------- 提示与错误前缀 ----------
    'kb.err.fillNameCode': '请填写租户名称与编码',
    'kb.err.codePattern': '租户编码仅允许英文/数字/下划线/横线',
    'kb.err.nameRequired': '租户名称不能为空',
    'kb.err.chooseFirst': '请先选择 Excel 文件',
    'kb.err.selectTenant': '请先在左侧选择目标租户',
    'kb.err.templateDownload': '模板下载失败：{msg}',
    'kb.err.import': '导入失败：{msg}',
  },

  en: {
    // ---------- Left column: tenant admin ----------
    'kb.tenantTitle': 'Tenant Admin',
    'kb.tenantDescBefore': 'Each tenant has its own vector collection (',
    'kb.tenantDescAfter': '), fully isolated. Click to select; a ledger imported on the right is written into that tenant.',
    'kb.nTenants': '{n} tenants',
    'kb.tenantFallback': 'Tenant',
    'kb.tenantMeta': 'id={id} · {status}',
    'kb.statusActive': 'Active',
    'kb.statusDisabled': 'Disabled',
    'kb.rename': 'Rename',
    'kb.delete': 'Delete',
    'kb.save': 'Save',
    'kb.cancel': 'Cancel',
    'kb.tenantEmpty': 'No tenants yet — add the first one below',
    'kb.confirmDeleteText': 'Deleting a tenant also clears its vector collection (all ledger cases) and cannot be undone. Delete this tenant?',
    'kb.confirmDelete': 'Confirm delete',
    'kb.addTenant': 'Add tenant',
    'kb.adding': 'Adding…',
    'kb.tenantName': 'Tenant name',
    'kb.tenantCode': 'Tenant code',
    'kb.namePlaceholder': 'e.g. Municipal Group Branch 3',
    'kb.codePlaceholder': 'e.g. muni3 (letters/digits)',

    // ---------- Right column: Excel import ----------
    'kb.importTitle': 'Excel Ledger Import',
    'kb.importDescBefore': 'Upload historical maintenance ledgers (.xlsx); they are cleaned and vectorized into the ',
    'kb.importDescStrong': 'currently selected tenant',
    'kb.importDescAfter': ' collection; later questions can cite this tenant’s historical cost cases.',
    'kb.importToLabel': 'Import into: ',
    'kb.notSelected': 'Not selected',
    'kb.dropTitle': 'Choose an Excel ledger file',
    'kb.dropSub': 'Supports .xlsx / .xls; see the template below for the column structure',
    'kb.chooseFile': 'Choose file',
    'kb.startImport': 'Start import',
    'kb.importing': 'Importing…',
    'kb.emptyTenant': 'First select or add a tenant in "Tenant Admin" on the left, then import a ledger.',
    'kb.downloadTemplate': 'Download the Excel import template',
    'kb.importDone': 'Import finished: {ok} / {total} rows succeeded',
    'kb.resultNote': 'Collection: {collection} · go to "Disease Q&A" to ask with this tenant’s cases',
    'kb.templateFilename': 'ledger-import-template.xlsx',

    // ---------- Messages and errors ----------
    'kb.err.fillNameCode': 'Enter the tenant name and code',
    'kb.err.codePattern': 'Tenant code allows only letters/digits/underscore/hyphen',
    'kb.err.nameRequired': 'Tenant name cannot be empty',
    'kb.err.chooseFirst': 'Choose an Excel file first',
    'kb.err.selectTenant': 'Select a target tenant on the left first',
    'kb.err.templateDownload': 'Failed to download the template: {msg}',
    'kb.err.import': 'Import failed: {msg}',
  },

  ar: {
    // ---------- العمود الأيسر: إدارة المستأجرين ----------
    'kb.tenantTitle': 'إدارة المستأجرين',
    'kb.tenantDescBefore': 'لكل مستأجر مجموعة متجهات مستقلة (',
    'kb.tenantDescAfter': ')، مع عزل كامل للبيانات. انقر للاختيار؛ ويُكتب السجل المستورد من اليمين في هذا المستأجر.',
    'kb.nTenants': '{n} مستأجر',
    'kb.tenantFallback': 'مستأجر',
    'kb.tenantMeta': 'id={id} · {status}',
    'kb.statusActive': 'مُفعّل',
    'kb.statusDisabled': 'معطّل',
    'kb.rename': 'إعادة تسمية',
    'kb.delete': 'حذف',
    'kb.save': 'حفظ',
    'kb.cancel': 'إلغاء',
    'kb.tenantEmpty': 'لا يوجد مستأجرون؛ أضف الأول أدناه',
    'kb.confirmDeleteText': 'حذف المستأجر يمسح أيضًا مجموعة المتجهات الخاصة به (كل حالات السجل) ولا يمكن التراجع. هل تريد حذف هذا المستأجر؟',
    'kb.confirmDelete': 'تأكيد الحذف',
    'kb.addTenant': 'إضافة مستأجر',
    'kb.adding': 'جارٍ الإضافة…',
    'kb.tenantName': 'اسم المستأجر',
    'kb.tenantCode': 'رمز المستأجر',
    'kb.namePlaceholder': 'مثل: شركة البلدية — الفرع الثالث',
    'kb.codePlaceholder': 'مثل: muni3 (حروف/أرقام)',

    // ---------- العمود الأيمن: استيراد سجل Excel ----------
    'kb.importTitle': 'استيراد سجل Excel',
    'kb.importDescBefore': 'ارفع سجلات الصيانة التاريخية (.xlsx) لتُنظَّف وتُحوَّل إلى متجهات وتُكتب في مجموعة ',
    'kb.importDescStrong': 'المستأجر المحدد حاليًا',
    'kb.importDescAfter': '؛ وبعد ذلك يمكن للأسئلة الاستشهاد بحالات التكلفة التاريخية لهذا المستأجر.',
    'kb.importToLabel': 'الاستيراد إلى: ',
    'kb.notSelected': 'لم يُحدد',
    'kb.dropTitle': 'اختر ملف سجل Excel',
    'kb.dropSub': 'يدعم .xlsx و .xls؛ انظر بنية الأعمدة في القالب أدناه',
    'kb.chooseFile': 'اختر ملفًا',
    'kb.startImport': 'ابدأ الاستيراد',
    'kb.importing': 'جارٍ الاستيراد…',
    'kb.emptyTenant': 'اختر أو أضف مستأجرًا أولًا في «إدارة المستأجرين» على اليسار ثم استورد السجل.',
    'kb.downloadTemplate': 'تنزيل قالب استيراد Excel',
    'kb.importDone': 'اكتمل الاستيراد: نجح {ok} / {total} صفًا',
    'kb.resultNote': 'المجموعة: {collection} · يمكنك الانتقال إلى «أسئلة العيوب» للسؤال بحالات هذا المستأجر',
    'kb.templateFilename': 'قالب-استيراد-السجل.xlsx',

    // ---------- الرسائل والأخطاء ----------
    'kb.err.fillNameCode': 'أدخل اسم المستأجر ورمزه',
    'kb.err.codePattern': 'رمز المستأجر يقبل الحروف والأرقام والشرطة السفلية والشرطة فقط',
    'kb.err.nameRequired': 'لا يمكن أن يكون اسم المستأجر فارغًا',
    'kb.err.chooseFirst': 'اختر ملف Excel أولًا',
    'kb.err.selectTenant': 'اختر مستأجرًا مستهدفًا على اليسار أولًا',
    'kb.err.templateDownload': 'فشل تنزيل القالب: {msg}',
    'kb.err.import': 'فشل الاستيراد: {msg}',
  },
}
