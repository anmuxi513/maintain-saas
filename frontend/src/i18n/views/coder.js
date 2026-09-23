/**
 * coder 页面词条。
 *
 * 契约（见 ../business.js 头部注释，验收脚本会断言）：
 *   · key 前缀固定 `coder.`（**前缀写在 key 里**，如 `'coder.title'`）；三语 key 集合必须完全一致；
 *   · 只放界面文案，数据值（后端返回的名字/金额/路名/用户输入/模型名/token 数/耗时）不进词条；
 *   · 占位符 `{name}`；缺失会回退中文再回退 key。
 */
export default {
  zh: {
    'coder.title': '代码生成',
    'coder.desc': '描述需求（可勾选后台数据源）→ AI 逐段生成 HTML → 实时预览；生成过程可见、可停止、可迭代',

    'coder.statusIdle': '待命',
    'coder.statusMeta': '连接模型…',
    'coder.statusGenerating': '生成中',
    'coder.statusDone': '生成完成',
    'coder.statusError': '失败',
    'coder.statusStopped': '已停止',

    'coder.modelReady': 'DeepSeek 就绪',
    'coder.modelNotReady': '未启用 · 需配置 Key',

    'coder.promptLabel': '页面需求描述',
    'coder.promptPlaceholder': '例如：给「巡检风险」做一个统计分析看板：总数与等级卡片、等级分布、路段Top、14日趋势…',

    'coder.srcTitle': '数据源（页面 fetch /api 只读接口）',
    'coder.srcTenant': '租户台账',
    'coder.srcCollection': '规范/通用集合',
    'coder.srcNone': '不使用',

    'coder.btnUpdate': '按新需求更新',
    'coder.btnGenerate': '生成页面',
    'coder.btnRegenerate': '重新生成',
    'coder.btnStop': '■ 停止',
    'coder.btnClear': '清空',

    'coder.historyTitle': '生成历史（共 {n}）',
    'coder.historyEmpty': '暂无生成记录，输入需求开始生成',
    'coder.histRunning': '生成中',
    'coder.histDone': '完成',
    'coder.histStopped': '已停止',
    'coder.histFailed': '失败',

    'coder.tabPreview': '预览',
    'coder.tabCode': '代码',

    'coder.btnCopy': '复制',
    'coder.btnCopyTitle': '复制完整 HTML',
    'coder.btnSnapshot': '离线快照',
    'coder.btnSnapshotTitle': '数据内联，双击即可显示',
    'coder.btnWord': 'Word',
    'coder.btnWordBusy': '生成中…',
    'coder.btnPdf': 'PDF',
    'coder.btnPdfBusy': '导出中…',
    'coder.btnPrint': '打印',
    'coder.btnPrintTitle': '浏览器打印（可另存 PDF）',

    'coder.previewFrameTitle': '生成预览',
    'coder.regenVeil': '正在重新生成…（可切「代码」查看过程）',
    'coder.emptyStreaming': 'AI 正在生成页面（代码在「代码」视图逐段输出）…',
    'coder.emptyIdle': '还没有生成内容：左侧描述需求 → 点「生成页面」，生成过程与结果会显示在这里。',
    'coder.noCode': '// 尚未生成代码',
    'coder.streamingChars': '生成中… 已输出 {n} 字符',
    'coder.totalChars': '共 {n} 字符',

    'coder.snapshotDone': '✓ 离线快照已下载（含 {n} 个数据快照，双击即可查看）',
    'coder.snapshotFail': '快照失败：{msg}',
    'coder.wordDone': '✓ Word(.doc) 已下载（静态版，Word 可直接打开）',
    'coder.wordFail': 'Word 失败：{msg}',
    'coder.pdfExporting': '正在导出 PDF（页面将短暂全屏，完成后自动恢复）…',
    'coder.pdfDone': '✓ PDF 已下载（{n} 页）',
    'coder.pdfFail': 'PDF 失败：{msg}（可点「打印」另存为 PDF）',
    'coder.previewUnavailable': '预览区不可用',
    'coder.staticGenFail': '静态版生成失败',
    'coder.printBlocked': '打印被拦截，请允许弹窗后重试',
    'coder.copied': '✓ 已复制 HTML',
    'coder.copyFail': '复制失败',

    'coder.fileSnapshot': '代码生成-离线快照-{ts}.html',
    'coder.fileWord': '代码生成报告-{ts}.doc',
    'coder.filePdf': '代码生成-{ts}.pdf',
  },
  en: {
    'coder.title': 'Code Generation',
    'coder.desc': 'Describe your needs (optionally pick backend data sources) → AI writes the HTML section by section → live preview; watch the process, stop it, or iterate',

    'coder.statusIdle': 'Idle',
    'coder.statusMeta': 'Connecting to model…',
    'coder.statusGenerating': 'Generating',
    'coder.statusDone': 'Generated',
    'coder.statusError': 'Failed',
    'coder.statusStopped': 'Stopped',

    'coder.modelReady': 'DeepSeek ready',
    'coder.modelNotReady': 'Not enabled · API key required',

    'coder.promptLabel': 'Page requirements',
    'coder.promptPlaceholder': 'e.g. Build a statistics dashboard for "inspection risk": total and level cards, level distribution, top road sections, 14-day trend…',

    'coder.srcTitle': 'Data sources (the page fetches read-only /api endpoints)',
    'coder.srcTenant': 'Tenant ledger',
    'coder.srcCollection': 'Standard/general collections',
    'coder.srcNone': 'None',

    'coder.btnUpdate': 'Update for new request',
    'coder.btnGenerate': 'Generate page',
    'coder.btnRegenerate': 'Regenerate',
    'coder.btnStop': '■ Stop',
    'coder.btnClear': 'Clear',

    'coder.historyTitle': 'Generation history ({n})',
    'coder.historyEmpty': 'No generations yet — enter a request to start',
    'coder.histRunning': 'Generating',
    'coder.histDone': 'Done',
    'coder.histStopped': 'Stopped',
    'coder.histFailed': 'Failed',

    'coder.tabPreview': 'Preview',
    'coder.tabCode': 'Code',

    'coder.btnCopy': 'Copy',
    'coder.btnCopyTitle': 'Copy the full HTML',
    'coder.btnSnapshot': 'Offline snapshot',
    'coder.btnSnapshotTitle': 'Data inlined — double-click to open',
    'coder.btnWord': 'Word',
    'coder.btnWordBusy': 'Generating…',
    'coder.btnPdf': 'PDF',
    'coder.btnPdfBusy': 'Exporting…',
    'coder.btnPrint': 'Print',
    'coder.btnPrintTitle': 'Browser print (can save as PDF)',

    'coder.previewFrameTitle': 'Generated preview',
    'coder.regenVeil': 'Regenerating… (switch to "Code" to watch)',
    'coder.emptyStreaming': 'AI is generating the page (code streams in the "Code" view)…',
    'coder.emptyIdle': 'Nothing generated yet: describe your needs on the left → click "Generate page"; the process and the result appear here.',
    'coder.noCode': '// No code generated yet',
    'coder.streamingChars': 'Generating… {n} characters output',
    'coder.totalChars': '{n} characters in total',

    'coder.snapshotDone': '✓ Offline snapshot downloaded ({n} data snapshots included, double-click to open)',
    'coder.snapshotFail': 'Snapshot failed: {msg}',
    'coder.wordDone': '✓ Word (.doc) downloaded (static version, opens directly in Word)',
    'coder.wordFail': 'Word failed: {msg}',
    'coder.pdfExporting': 'Exporting PDF (the page goes full screen briefly, then restores)…',
    'coder.pdfDone': '✓ PDF downloaded ({n} pages)',
    'coder.pdfFail': 'PDF failed: {msg} (you can use "Print" to save as PDF)',
    'coder.previewUnavailable': 'Preview area unavailable',
    'coder.staticGenFail': 'Static version generation failed',
    'coder.printBlocked': 'Print was blocked — allow pop-ups and try again',
    'coder.copied': '✓ HTML copied',
    'coder.copyFail': 'Copy failed',

    'coder.fileSnapshot': 'code-generation-offline-snapshot-{ts}.html',
    'coder.fileWord': 'code-generation-report-{ts}.doc',
    'coder.filePdf': 'code-generation-{ts}.pdf',
  },
  ar: {
    'coder.title': 'توليد الكود',
    'coder.desc': 'صف احتياجك (مع إمكانية تحديد مصادر بيانات الخادم) ← يولّد الذكاء الاصطناعي HTML مقطعًا بمقطع ← معاينة فورية؛ العملية مرئية ويمكن إيقافها وتحسينها',

    'coder.statusIdle': 'جاهز',
    'coder.statusMeta': 'جارٍ الاتصال بالنموذج…',
    'coder.statusGenerating': 'جارٍ التوليد',
    'coder.statusDone': 'اكتمل التوليد',
    'coder.statusError': 'فشل',
    'coder.statusStopped': 'متوقف',

    'coder.modelReady': 'DeepSeek جاهز',
    'coder.modelNotReady': 'غير مُفعّل · يلزم مفتاح API',

    'coder.promptLabel': 'وصف المطلوب في الصفحة',
    'coder.promptPlaceholder': 'مثال: أنشئ لوحة إحصائية «مخاطر الفحص»: بطاقات الإجمالي والمستويات، توزيع المستويات، أعلى المقاطع، اتجاه 14 يومًا…',

    'coder.srcTitle': 'مصادر البيانات (تجلب الصفحة واجهات /api للقراءة فقط)',
    'coder.srcTenant': 'سجل المستأجر',
    'coder.srcCollection': 'المجموعات المعيارية/العامة',
    'coder.srcNone': 'بدون استخدام',

    'coder.btnUpdate': 'تحديث حسب الطلب الجديد',
    'coder.btnGenerate': 'توليد الصفحة',
    'coder.btnRegenerate': 'إعادة التوليد',
    'coder.btnStop': '■ إيقاف',
    'coder.btnClear': 'تفريغ',

    'coder.historyTitle': 'سجل التوليد (الإجمالي {n})',
    'coder.historyEmpty': 'لا توجد عمليات توليد — أدخل الطلب للبدء',
    'coder.histRunning': 'جارٍ التوليد',
    'coder.histDone': 'مكتمل',
    'coder.histStopped': 'متوقف',
    'coder.histFailed': 'فشل',

    'coder.tabPreview': 'معاينة',
    'coder.tabCode': 'الكود',

    'coder.btnCopy': 'نسخ',
    'coder.btnCopyTitle': 'نسخ كامل HTML',
    'coder.btnSnapshot': 'لقطة دون اتصال',
    'coder.btnSnapshotTitle': 'البيانات مدمجة — انقر مرتين للعرض',
    'coder.btnWord': 'Word',
    'coder.btnWordBusy': 'جارٍ التوليد…',
    'coder.btnPdf': 'PDF',
    'coder.btnPdfBusy': 'جارٍ التصدير…',
    'coder.btnPrint': 'طباعة',
    'coder.btnPrintTitle': 'طباعة المتصفح (يمكن حفظها PDF)',

    'coder.previewFrameTitle': 'معاينة الناتج',
    'coder.regenVeil': 'جارٍ إعادة التوليد… (بدّل إلى «الكود» للمتابعة)',
    'coder.emptyStreaming': 'يولّد الذكاء الاصطناعي الصفحة الآن (يظهر الكود تدريجيًا في «الكود»)…',
    'coder.emptyIdle': 'لا يوجد ناتج بعد: صف المطلوب يسارًا ← اضغط «توليد الصفحة»، وستظهر العملية والنتيجة هنا.',
    'coder.noCode': '// لم يتم توليد كود بعد',
    'coder.streamingChars': 'جارٍ التوليد… تم إخراج {n} حرفًا',
    'coder.totalChars': 'الإجمالي {n} حرفًا',

    'coder.snapshotDone': '✓ تم تنزيل اللقطة دون اتصال (تتضمن {n} لقطة بيانات، انقر مرتين للعرض)',
    'coder.snapshotFail': 'فشل إنشاء اللقطة: {msg}',
    'coder.wordDone': '✓ تم تنزيل ملف Word (.doc) (نسخة ثابتة تُفتح مباشرة في Word)',
    'coder.wordFail': 'فشل Word: {msg}',
    'coder.pdfExporting': 'جارٍ تصدير PDF (تصبح الصفحة بملء الشاشة لحظيًا ثم تعود تلقائيًا)…',
    'coder.pdfDone': '✓ تم تنزيل PDF ({n} صفحة)',
    'coder.pdfFail': 'فشل PDF: {msg} (يمكن استخدام «طباعة» للحفظ بصيغة PDF)',
    'coder.previewUnavailable': 'منطقة المعاينة غير متاحة',
    'coder.staticGenFail': 'فشل توليد النسخة الثابتة',
    'coder.printBlocked': 'تم منع الطباعة — اسمح بالنوافذ المنبثقة ثم أعد المحاولة',
    'coder.copied': '✓ تم نسخ HTML',
    'coder.copyFail': 'فشل النسخ',

    'coder.fileSnapshot': 'توليد-الكود-لقطة-دون-اتصال-{ts}.html',
    'coder.fileWord': 'تقرير-توليد-الكود-{ts}.doc',
    'coder.filePdf': 'توليد-الكود-{ts}.pdf',
  },
}
