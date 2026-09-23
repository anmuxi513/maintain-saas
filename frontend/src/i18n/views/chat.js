/**
 * chat 页面词条。
 *
 * 契约（见 ../business.js 头部注释，验收脚本会断言）：
 *   · key 前缀固定 `chat.`；三语 key 集合必须完全一致；
 *   · 只放界面文案，数据值（后端返回的名字/金额/路名/用户输入）不进词条；
 *   · 占位符 `{name}`；缺失会回退中文再回退 key。
 *
 * 覆盖范围：ChatView.vue（含会话列表面板、欢迎屏、检索命中面板、输入区）+ ChatMessage.vue（本页专用组件）。
 * 注意：会话标题 / 检索命中正文 / 模型降级说明等来自后端或用户输入的**数据值**，一律不进词条。
 */
export default {
  zh: {
    /* ---- 会话列表面板 ---- */
    'chat.panelAria': '会话列表',
    'chat.new': '新建对话',
    'chat.searchPlaceholder': '搜索会话…',
    'chat.searchAria': '搜索会话',
    'chat.clearSearch': '清除搜索',
    'chat.deleteSession': '删除会话 {title}',
    'chat.emptySessions': '暂无会话，点击上方「新建对话」开始',
    'chat.noMatch': '没有匹配「{kw}」的会话',

    /* ---- 会话时间分组（内部键固定，仅显示层翻译） ---- */
    'chat.grp.today': '今天',
    'chat.grp.yesterday': '昨天',
    'chat.grp.week': '最近 7 天',
    'chat.grp.earlier': '更早',

    /* ---- 相对时间 ---- */
    'chat.time.justNow': '刚刚',
    'chat.time.minutes': '{n} 分钟前',
    'chat.time.hours': '{n} 小时前',
    'chat.time.yesterday': '昨天',
    'chat.time.monthDay': '{m}月{d}日',

    /* ---- 回答档位徽标 ---- */
    'chat.level.fast_l0': '速答 · 案例直答',
    'chat.level.fast_l1': '速答 · 知识工艺',
    'chat.level.fast_l2': '速答 · 智能短答',
    'chat.level.full': '全量 · 详细',
    'chat.level.refuse': '未检索到依据',

    /* ---- 取价来源（细目清单） ---- */
    'chat.price.tenantCase': '本租户历史案例价',
    'chat.price.tenant': '本租户合同清单',
    'chat.price.public': '公共清单标准价',
    'chat.price.standard': '细目标准价',

    /* ---- 会话信息条 ---- */
    'chat.ragBadge': 'RAG 养护建议',
    'chat.tenant': '租户',
    'chat.defaultTenant': '默认租户 1',
    'chat.clearConv': '清空对话',

    /* ---- 欢迎屏 ---- */
    'chat.welcomeTitle': '输入病害信息，获取养护建议',
    'chat.welcomeSub': '本地大模型 RAG · 通用养护规范 + 本租户历史台账 · 数据不出本地',
    'chat.capAria': '能力标签',
    'chat.cap.diagnose': '病害诊断',
    'chat.cap.stream': '流式输出',
    'chat.cap.cost': '造价参考',
    'chat.cap.isolation': '租户隔离',
    'chat.sug.1': '沥青路面龟裂，缝宽3mm，面积120平米，怎么养护？',
    'chat.sug.2': '水泥路面坑槽40平米，坑深30mm，处理方案和造价？',
    'chat.sug.3': '沥青路面沉陷深度50mm，面积200平米，如何处置？',
    'chat.sug.4': '沥青路面纵向裂缝50米，缝宽4mm，如何处置？',

    /* ---- 回答提示条 ---- */
    'chat.upgraded': '速答模式已自动升级为更详细的回答',
    'chat.fallbackNote': '本次已自动改用本地模型：{note}',
    'chat.cloudUnavailable': '云端模型不可用',

    /* ---- 检索命中面板 ---- */
    'chat.hits.summary': '已检索：通用库 {general} 条 · 规范全文 {full} 条 · 租户库 {tenant} 条 · 检索耗时 {sec}s',
    'chat.hits.colGeneral': '【通用养护规范】',
    'chat.hits.colFull': '【JTG5310 规范全文】',
    'chat.hits.colTenant': '【本租户历史案例】',
    'chat.hits.none': '无匹配',
    'chat.hits.notTriggered': '未触发（技术类问题或精选库已覆盖）',
    'chat.hits.noneTenant': '无匹配（将按规则提示暂无历史造价）',

    /* ---- 消息区 ---- */
    'chat.scrollBottom': '回到底部',

    /* ---- 输入区 ---- */
    'chat.placeholderStreaming': 'AI 正在回复…（可继续输入，Enter 将在生成结束后发送）',
    'chat.placeholderIdle': '给 AI 发送消息…（Enter 发送，Shift+Enter 换行）',
    'chat.modeAria': '回答方式',
    'chat.mode.fast': '⚡ 速答',
    'chat.mode.fastTitle': '速答：案例命中秒回方案+金额；未命中自动升级',
    'chat.mode.full': '📋 全量',
    'chat.mode.fullTitle': '全量：完整诊断+工艺+造价（较慢）',
    'chat.providerAria': '回答模型',
    'chat.provider.local': '本地',
    'chat.provider.localTitle': '本地 qwen3:1.7b（免费不出网）',
    'chat.provider.cloudTitle': 'DeepSeek v4-flash（云端，质量高速度快，内容会上云）',
    'chat.chip.cloudTitle': 'DeepSeek v4-flash（云端）',
    'chat.chip.localTitle': '本地大模型 qwen3:1.7b',
    'chat.chip.local': '本地模型',
    'chat.stopAria': '停止生成',
    'chat.sendAria': '发送',
    'chat.inputHint': '本地 RAG · 通用规范 + 本租户台账 · 造价仅供参考，以现场踏勘为准',

    /* ---- ChatMessage 组件（仅本页使用） ---- */
    'chat.typingAria': '正在输入',
    'chat.copied': '已复制',
    'chat.copyReply': '复制回复',
  },

  en: {
    /* ---- Session panel ---- */
    'chat.panelAria': 'Session list',
    'chat.new': 'New chat',
    'chat.searchPlaceholder': 'Search sessions…',
    'chat.searchAria': 'Search sessions',
    'chat.clearSearch': 'Clear search',
    'chat.deleteSession': 'Delete session {title}',
    'chat.emptySessions': 'No sessions yet — click “New chat” above to start',
    'chat.noMatch': 'No sessions match “{kw}”',

    /* ---- Time groups ---- */
    'chat.grp.today': 'Today',
    'chat.grp.yesterday': 'Yesterday',
    'chat.grp.week': 'Last 7 days',
    'chat.grp.earlier': 'Earlier',

    /* ---- Relative time ---- */
    'chat.time.justNow': 'Just now',
    'chat.time.minutes': '{n} min ago',
    'chat.time.hours': '{n} h ago',
    'chat.time.yesterday': 'Yesterday',
    'chat.time.monthDay': '{m}/{d}',

    /* ---- Answer level ---- */
    'chat.level.fast_l0': 'Quick · Case answer',
    'chat.level.fast_l1': 'Quick · Knowledge method',
    'chat.level.fast_l2': 'Quick · Short AI answer',
    'chat.level.full': 'Full · Detailed',
    'chat.level.refuse': 'No supporting evidence',

    /* ---- Price source ---- */
    'chat.price.tenantCase': 'Tenant historical case price',
    'chat.price.tenant': 'Tenant contract list',
    'chat.price.public': 'Public list standard price',
    'chat.price.standard': 'Item standard price',

    /* ---- Session info bar ---- */
    'chat.ragBadge': 'RAG maintenance advice',
    'chat.tenant': 'Tenant',
    'chat.defaultTenant': 'Default tenant 1',
    'chat.clearConv': 'Clear conversation',

    /* ---- Welcome screen ---- */
    'chat.welcomeTitle': 'Enter defect details to get maintenance advice',
    'chat.welcomeSub': 'Local LLM RAG · General maintenance specs + tenant history · Data stays on-premises',
    'chat.capAria': 'Capability tags',
    'chat.cap.diagnose': 'Defect diagnosis',
    'chat.cap.stream': 'Streaming output',
    'chat.cap.cost': 'Cost reference',
    'chat.cap.isolation': 'Tenant isolation',
    'chat.sug.1': 'Asphalt pavement alligator cracking, crack width 3mm, area 120 m² — how to maintain?',
    'chat.sug.2': 'Cement concrete pavement potholes, area 40 m², depth 30mm — repair plan and cost?',
    'chat.sug.3': 'Asphalt pavement settlement, depth 50mm, area 200 m² — how to treat?',
    'chat.sug.4': 'Asphalt pavement longitudinal crack, 50m long, 4mm wide — how to treat?',

    /* ---- Answer notices ---- */
    'chat.upgraded': 'Quick mode was automatically upgraded to a more detailed answer',
    'chat.fallbackNote': 'Switched to the local model automatically: {note}',
    'chat.cloudUnavailable': 'Cloud model unavailable',

    /* ---- Retrieval hits panel ---- */
    'chat.hits.summary': 'Retrieved: general library {general} · full spec text {full} · tenant library {tenant} · search took {sec}s',
    'chat.hits.colGeneral': '[General maintenance specs]',
    'chat.hits.colFull': '[JTG5310 full spec text]',
    'chat.hits.colTenant': '[Tenant historical cases]',
    'chat.hits.none': 'No matches',
    'chat.hits.notTriggered': 'Not triggered (technical question or covered by the curated library)',
    'chat.hits.noneTenant': 'No matches (no historical cost will be reported)',

    /* ---- Message area ---- */
    'chat.scrollBottom': 'Back to bottom',

    /* ---- Composer ---- */
    'chat.placeholderStreaming': 'AI is replying… (you can keep typing; Enter sends after generation finishes)',
    'chat.placeholderIdle': 'Message the AI… (Enter to send, Shift+Enter for a new line)',
    'chat.modeAria': 'Answer mode',
    'chat.mode.fast': '⚡ Quick',
    'chat.mode.fastTitle': 'Quick: instant plan + cost when a case matches; auto-upgrades otherwise',
    'chat.mode.full': '📋 Full',
    'chat.mode.fullTitle': 'Full: complete diagnosis + method + cost (slower)',
    'chat.providerAria': 'Answer model',
    'chat.provider.local': 'Local',
    'chat.provider.localTitle': 'Local qwen3:1.7b (free, no network)',
    'chat.provider.cloudTitle': 'DeepSeek v4-flash (cloud, high quality and fast, content is sent to the cloud)',
    'chat.chip.cloudTitle': 'DeepSeek v4-flash (cloud)',
    'chat.chip.localTitle': 'Local LLM qwen3:1.7b',
    'chat.chip.local': 'Local model',
    'chat.stopAria': 'Stop generating',
    'chat.sendAria': 'Send',
    'chat.inputHint': 'Local RAG · General specs + tenant records · Costs are for reference only; confirm on site',

    /* ---- ChatMessage component ---- */
    'chat.typingAria': 'Typing',
    'chat.copied': 'Copied',
    'chat.copyReply': 'Copy reply',
  },

  ar: {
    /* ---- لوحة المحادثات ---- */
    'chat.panelAria': 'قائمة المحادثات',
    'chat.new': 'محادثة جديدة',
    'chat.searchPlaceholder': 'بحث في المحادثات…',
    'chat.searchAria': 'بحث في المحادثات',
    'chat.clearSearch': 'مسح البحث',
    'chat.deleteSession': 'حذف المحادثة {title}',
    'chat.emptySessions': 'لا توجد محادثات بعد — انقر «محادثة جديدة» أعلاه للبدء',
    'chat.noMatch': 'لا توجد محادثات تطابق «{kw}»',

    /* ---- مجموعات الوقت ---- */
    'chat.grp.today': 'اليوم',
    'chat.grp.yesterday': 'أمس',
    'chat.grp.week': 'آخر 7 أيام',
    'chat.grp.earlier': 'أقدم',

    /* ---- الوقت النسبي ---- */
    'chat.time.justNow': 'الآن',
    'chat.time.minutes': 'قبل {n} دقيقة',
    'chat.time.hours': 'قبل {n} ساعة',
    'chat.time.yesterday': 'أمس',
    'chat.time.monthDay': '{d}/{m}',

    /* ---- مستوى الإجابة ---- */
    'chat.level.fast_l0': 'سريع · إجابة حالة مباشرة',
    'chat.level.fast_l1': 'سريع · أسلوب معرفي',
    'chat.level.fast_l2': 'سريع · إجابة ذكية موجزة',
    'chat.level.full': 'كامل · مفصّل',
    'chat.level.refuse': 'لا يوجد سند مرجعي',

    /* ---- مصدر السعر ---- */
    'chat.price.tenantCase': 'سعر حالة تاريخية لهذا المستأجر',
    'chat.price.tenant': 'قائمة عقد هذا المستأجر',
    'chat.price.public': 'السعر القياسي للقائمة العامة',
    'chat.price.standard': 'السعر القياسي للبند',

    /* ---- شريط معلومات المحادثة ---- */
    'chat.ragBadge': 'توصيات صيانة RAG',
    'chat.tenant': 'المستأجر',
    'chat.defaultTenant': 'المستأجر الافتراضي 1',
    'chat.clearConv': 'مسح المحادثة',

    /* ---- شاشة الترحيب ---- */
    'chat.welcomeTitle': 'أدخل بيانات العيب للحصول على توصيات الصيانة',
    'chat.welcomeSub': 'نموذج محلي RAG · مواصفات الصيانة العامة + سجل هذا المستأجر · البيانات لا تغادر الموقع',
    'chat.capAria': 'وسوم القدرات',
    'chat.cap.diagnose': 'تشخيص العيوب',
    'chat.cap.stream': 'إخراج متدفق',
    'chat.cap.cost': 'مرجع التكلفة',
    'chat.cap.isolation': 'عزل المستأجرين',
    'chat.sug.1': 'تشقق شبكي في رصف الأسفلت، عرض الشق 3mm، المساحة 120 m² — كيف تتم الصيانة؟',
    'chat.sug.2': 'حفر في الرصف الأسمنتي بمساحة 40 m² وعمق 30mm — ما خطة المعالجة والتكلفة؟',
    'chat.sug.3': 'هبوط في رصف الأسفلت بعمق 50mm ومساحة 200 m² — كيف يُعالج؟',
    'chat.sug.4': 'شق طولي في رصف الأسفلت بطول 50m وعرض 4mm — كيف يُعالج؟',

    /* ---- تنبيهات الإجابة ---- */
    'chat.upgraded': 'تمت ترقية الوضع السريع تلقائيًا إلى إجابة أكثر تفصيلاً',
    'chat.fallbackNote': 'تم التحويل تلقائيًا إلى النموذج المحلي: {note}',
    'chat.cloudUnavailable': 'النموذج السحابي غير متاح',

    /* ---- لوحة نتائج الاسترجاع ---- */
    'chat.hits.summary': 'تم الاسترجاع: المكتبة العامة {general} · النص الكامل للمواصفات {full} · مكتبة المستأجر {tenant} · زمن الاسترجاع {sec}s',
    'chat.hits.colGeneral': '【مواصفات الصيانة العامة】',
    'chat.hits.colFull': '【النص الكامل لمواصفة JTG5310】',
    'chat.hits.colTenant': '【الحالات التاريخية لهذا المستأجر】',
    'chat.hits.none': 'لا توجد نتائج',
    'chat.hits.notTriggered': 'لم يُفعَّل (سؤال تقني أو مغطى بالمكتبة المختارة)',
    'chat.hits.noneTenant': 'لا توجد نتائج (سيُذكر عدم توفر تكلفة تاريخية)',

    /* ---- منطقة الرسائل ---- */
    'chat.scrollBottom': 'العودة إلى الأسفل',

    /* ---- منطقة الإدخال ---- */
    'chat.placeholderStreaming': 'الذكاء الاصطناعي يرد… (يمكنك متابعة الكتابة؛ سيُرسل Enter بعد انتهاء التوليد)',
    'chat.placeholderIdle': 'أرسل رسالة إلى الذكاء الاصطناعي… (Enter للإرسال، Shift+Enter لسطر جديد)',
    'chat.modeAria': 'طريقة الإجابة',
    'chat.mode.fast': '⚡ سريع',
    'chat.mode.fastTitle': 'سريع: خطة ومبلغ فوريان عند مطابقة حالة؛ ويُرقّى تلقائيًا عند عدم المطابقة',
    'chat.mode.full': '📋 كامل',
    'chat.mode.fullTitle': 'كامل: تشخيص شامل + الأسلوب + التكلفة (أبطأ)',
    'chat.providerAria': 'نموذج الإجابة',
    'chat.provider.local': 'محلي',
    'chat.provider.localTitle': 'qwen3:1.7b محلي (مجاني وبدون اتصال)',
    'chat.provider.cloudTitle': 'DeepSeek v4-flash (سحابي، جودة عالية وسريع، يُرسل المحتوى إلى السحابة)',
    'chat.chip.cloudTitle': 'DeepSeek v4-flash (سحابي)',
    'chat.chip.localTitle': 'النموذج المحلي qwen3:1.7b',
    'chat.chip.local': 'النموذج المحلي',
    'chat.stopAria': 'إيقاف التوليد',
    'chat.sendAria': 'إرسال',
    'chat.inputHint': 'RAG محلي · المواصفات العامة + سجل المستأجر · التكلفة للمرجعية فقط وتُتحقق ميدانيًا',

    /* ---- مكوّن ChatMessage ---- */
    'chat.typingAria': 'يكتب الآن',
    'chat.copied': 'تم النسخ',
    'chat.copyReply': 'نسخ الرد',
  },
}
