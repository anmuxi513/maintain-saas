<script setup>
/**
 * 右下角 · 智能问答（**极简大尺寸版**：只留一个聊天对话）。
 *
 * 与 /chat 病害问答页（ChatView.vue + ChatMessage.vue）**同一套聊天视觉**：
 *   · 助手 = 圆形品牌头像 + 白底气泡，正文用 marked + DOMPurify 渲染 markdown（标题/粗体/列表/表格）；
 *   · 用户 = 主题蓝气泡右对齐；
 *   · 生成中：三点打字指示 + 闪烁光标；
 *   · 输入区：圆角 composer + 圆形发送钮，Enter 发送 / Shift+Enter 换行 / 随内容增高（最多 5 行）。
 *
 * 尺寸（2026-09 加宽加大；2026-09-18 调整展开态几何）：
 *   · 圆钮仍钉在地图空白区（默认态不压任何卡片）；
 *   · **面板**展开后贴视口右下角（四周恒留 12px），宽 clamp(480px,38vw,720px)、
 *     高 clamp(520px,72vh,800px)；矮屏（≤800px 高）单独降级为 clamp(560px,80vh,700px)，
 *     并用 max-width/max-height: calc(100vw/100vh - 24px) 兜底，保证任何窗口都不溢出视口；
 *   · **展开时圆钮隐藏**（`.hud-ask.is-open .hud-ask-btn{display:none}`），于是面板下缘
 *     直接贴到距视口 12px —— 右下角不再白留 100px；关闭入口是面板头部的「×」，
 *     关闭后圆钮回到原位（位置与几何完全不变）。
 *
 * ★★ 2026-09 追加：**可拖动 + 可全屏**（四项能力，交互契约一行未动）★★
 *   1. 收起态圆钮可拖动（Pointer Events，鼠标 + 触摸都走同一条链路）；
 *   2. 面板位置跟随圆钮被拖到的地方（"贴着球所在的那个视口角展开"），且四边恒完整落在视口内；
 *   3. 面板可全屏（头部新增全屏按钮，Esc 退出）；
 *   4. 面板可**长按头部 250ms** 拖动（头部即拖动手柄；关闭/全屏按钮已排除）。
 *
 *   定位模型（关键）：**位置一律用 JS 写内联样式**——
 *     根 `.hud-ask` 由内联 `left/top(0) + transform: translate3d(x, y, 0)` 决定；
 *     面板 `.hud-ask-panel` 由内联 `left/top`（相对根）决定，并把 CSS 的 `right/bottom`
 *     显式置成 `auto`（否则 RTL 下 CSS 的 right 会反过来压住内联 left）。
 *     「未拖动时」的默认位置**仍然取自 CSS**：临时清掉内联定位 → 读 computed right/bottom
 *     （已是 px 绝对值）→ 还原。这样主屏 / 卡塔尔两套宿主的 --hud-* 覆写、
 *     矮屏媒体查询、圆钮尺寸降级都自动跟随，宿主侧（QatarDemoHud.vue / GlobeHud.vue）零改动。
 *   位置**只在本次会话内保持**（组件状态，不写 localStorage）；窗口 resize / 宿主变化时夹回视口。
 *
 * 刻意**不做**（用户要求极简）：
 *   · 没有会话列表 / 租户选择 / 模式（速答·全量）/ 模型（本地·DeepSeek）选择器 / 检索命中摘要；
 *   · 没有「重发」「清空」按钮；
 *   · 没有接口说明句（POST /api/v1/assistant/stream…）、没有免责声明（AI 生成内容仅供参考…）。
 * 保留：发送、生成中的「停止」（长回答没有中止手段体验很差，故保留）、3 个示例问题小胶囊。
 *
 * 接口与数据逻辑**一行未改**（见 ./useAsk.js）：
 *   POST /api/v1/assistant/stream，body = { query, history }，SSE token × N → done。
 *
 * 面板用 v-show 而非 v-if —— 收起时标题仍留在 DOM 里，
 * 便于自动化自检直接抓「智能问答」这个卡片标题。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'

import { t, locale } from './i18n'
import { useAsk } from './useAsk'

const props = defineProps({
  open: { type: Boolean, default: false },
  /** 当前上下文（已按当前语言格式化，数据为后端原值） */
  contextText: { type: String, default: '' },
})

const emit = defineEmits(['update:open'])

const { state, amountText, priceSourceLabel, sendAsk, stopAsk, sampleLabels } = useAsk()

const draft = ref('')
const bodyRef = ref(null)
const inputRef = ref(null)

// ---- 拖动 / 全屏用到的元素引用 ----
const rootRef = ref(null)
const ballRef = ref(null)
const panelRef = ref(null)
const headRef = ref(null)
const fsBtnRef = ref(null)

// ---- 拖动 / 全屏状态（只在本次会话内有效）----
const fullscreen = ref(false)   // 面板是否全屏（全屏时禁用拖动）
const dragging = ref(false)     // 正在拖动（给了明确的可拖/拖中反馈用）
const holding = ref(false)      // 指针已按下（长按等待期内也算），用于关闭文本选择

const samples = computed(() => sampleLabels())

// 金额条：只有后端确实返回了金额原文才显示（新接口通常不返回 → 不显示金额条）
const hasAmount = computed(() => !!amountText.value)

/** markdown 渲染（与 components/ChatMessage.vue 同款做法，不新增依赖） */
const renderMarkdown = (text) => DOMPurify.sanitize(marked.parse(text || ''))

/** 助手消息内容（含流式增量）——每条消息单独缓存，避免每次重渲染都重新解析 */
const htmlCache = new Map()

const mdOf = (message, index) => {
  const key = `${index}:${message.content?.length || 0}`

  if (!htmlCache.has(key)) htmlCache.set(key, renderMarkdown(message.content))

  return htmlCache.get(key)
}

// ---- 自动滚到底：只在用户本来就贴底时跟随，用户手动上滚时不抢滚动 ----
const userScrolledUp = ref(false)
let scrollRaf = null

/**
 * 滚到底。
 * @param {boolean} smooth 仅「展开面板」时用平滑；流式跟随必须瞬时到底
 *   （CSS 里刻意不写 scroll-behavior:smooth，否则平滑动画未走完会被判成「没到底」）。
 */
let programmaticScroll = false

function scrollToBottom(smooth = false) {
  const el = bodyRef.value

  if (!el) return

  // 标记"这次滚动是程序自己做的"：下面的 onBodyScroll 里要把这类滚动事件排除，
  // 否则流式期间内容一涨、滚动事件先到、间隔 >60px 就会被误判成"用户往上翻了"，
  // 于是后续 token 全部不再跟随（实测：答完之后停在半路，差 256px 到底）。
  programmaticScroll = true

  if (smooth) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  else el.scrollTop = el.scrollHeight

  window.requestAnimationFrame(() => {
    programmaticScroll = false
  })
}

function onBodyScroll() {
  const el = bodyRef.value

  if (!el) return

  if (programmaticScroll) return

  userScrolledUp.value = el.scrollHeight - el.scrollTop - el.clientHeight > 60
}

watch(
  () => [state.messages.length, state.messages[state.messages.length - 1]?.content, state.streaming],
  (_, __) => {
    // 流式**结束**时无条件贴底：这一轮已经答完，用户此刻就该看到答案末尾；
    // 期间即使用户往上翻过（userScrolledUp），收尾这一下也要拉回来。
    if (!state.streaming) {
      userScrolledUp.value = false
      nextTick(() => {
        scrollToBottom()
        // done 会整段覆盖正文，长度可能再跳一次 → 再补一次
        nextTick(() => scrollToBottom())
      })

      return
    }

    if (userScrolledUp.value) return
    if (scrollRaf) return

    scrollRaf = requestAnimationFrame(() => {
      scrollRaf = null
      nextTick(() => {
        scrollToBottom()
      })
    })
  }
)

// 每次重新展开时平滑回到最新一条（保留已有消息）
watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) nextTick(() => scrollToBottom(true))
  }
)

// ---- 输入框随内容增高（Enter 发送 / Shift+Enter 换行）----
// 上限 136px = 5 行（14.5px × 1.62 行高 × 5 ≈ 117px + 上下 padding 18px），与 CSS max-height 对齐
const INPUT_MAX_H = 136

function autoResize() {
  const el = inputRef.value

  if (!el) return

  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, INPUT_MAX_H)}px`
}

watch(draft, () => nextTick(autoResize))
watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) nextTick(autoResize)
  }
)

const submit = () => {
  const text = draft.value.trim()

  if (!text || state.streaming) return

  draft.value = ''
  sendAsk(text)
  userScrolledUp.value = false
  nextTick(() => {
    autoResize()
    scrollToBottom()
  })
}

/** 点击示例 = 直接送出（示例文案随界面语言，回答语言跟随提问语言） */
const pickSample = (item) => {
  if (state.streaming) return

  sendAsk(item.query)
  userScrolledUp.value = false
  nextTick(scrollToBottom)
}

const onKeydown = (event) => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    submit()
  }
}

const close = () => emit('update:open', false)
const toggle = () => emit('update:open', !props.open)

// ===========================================================================
// 拖动 / 自适应展开 / 全屏（2026-09 新增）
// ===========================================================================

/**
 * 内部三语提示语（与 ThemeToggle.vue 的 LABELS 同一口径）：
 * 只在本文件里按当前语言选一条，**不往 ./i18n.js 加词条**（那边有并行改动）。
 */
const LABELS = {
  zh: { fullscreen: '全屏', exitFullscreen: '退出全屏', headDrag: '长按拖动面板', ballDrag: '按住可拖动' },
  en: {
    fullscreen: 'Fullscreen',
    exitFullscreen: 'Exit fullscreen',
    headDrag: 'Long-press to drag',
    ballDrag: 'Press and drag to move',
  },
  ar: {
    fullscreen: 'ملء الشاشة',
    exitFullscreen: 'الخروج من ملء الشاشة',
    headDrag: 'اضغط مطولاً لسحب اللوحة',
    ballDrag: 'اضغط واسحب لتغيير الموضع',
  },
}

/** 语言取不到（异常环境）时按中文 */
const lang = computed(() => (LABELS[locale?.value] ? locale.value : 'zh'))

const L = computed(() => LABELS[lang.value])

const ballTitle = computed(() => `${t('ask.button')} · ${L.value.ballDrag}`)

/** 圆钮距视口边缘的最小间距（拖动夹取用） */
const BALL_MARGIN = 8

/** 面板距视口边缘的最小间距（需求：≥12px，与 CSS 的 --ask-side 同口径） */
const PANEL_MARGIN = 12

/** 圆钮：位移 < 4px 视为「点击」（仍然展开面板），≥4px 才当拖动 */
const CLICK_SLOP = 4

/** 头部：长按 250ms 才进入拖动（避免误触） */
const HOLD_MS = 250

/** 头部：长按等待期内位移 > 5px 视为误触 → 取消长按 */
const HOLD_SLOP = 5

/**
 * 几何量放在普通对象里（不参与渲染）：
 * 拖动过程中直接写内联样式，不触发 Vue 更新，也就不存在「渲染落后于指针」的抖动。
 * 坐标统一是**视口坐标**（页面无滚动，视口坐标 = clientX/Y 口径）。
 */
const geom = {
  cb: null,          // 定位祖先（.globe-hud 层）的视口矩形，用于把视口坐标换算成内联 left/top
  base: null,        // 收起态圆钮槽的**默认**位置（来自 CSS，未拖动时就用它）
  basePanel: null,   // 面板的**默认**位置（= 贴视口右下角 --ask-side）
  ball: { w: 76, h: 76 },
  panel: { w: 0, h: 0 },
  panelSide: PANEL_MARGIN,
  pos: null,         // 圆钮左上角当前位置（拖动改这个）
}

const clamp = (value, min, max) => Math.min(Math.max(value, min), max)

/** 圆钮夹取：整体（含圆钮自身尺寸）留在视口内，四周至少 BALL_MARGIN */
function clampBall(x, y) {
  const maxX = Math.max(BALL_MARGIN, window.innerWidth - BALL_MARGIN - geom.ball.w)
  const maxY = Math.max(BALL_MARGIN, window.innerHeight - BALL_MARGIN - geom.ball.h)

  return { x: clamp(x, BALL_MARGIN, maxX), y: clamp(y, BALL_MARGIN, maxY) }
}

/**
 * 读一次「未拖动时」的默认几何 —— 全部来自 CSS，因此宿主侧零改动：
 *   · 主屏：--hud-side / --hud-col-w / --hud-gap / --hud-bottom-h（含矮屏媒体查询）；
 *   · 卡塔尔：`.qd-root .qd-ask-scope` 覆写后的同一组变量（computed 值自然是覆写后的）。
 * 做法：临时清掉本组件写的内联定位 → 读 computed `right`/`bottom`（已是 px 绝对值；
 * 自定义属性里的 clamp(…vw…) 在计算值阶段就已经解析成 px）→ 立刻还原。
 * 全程同步完成，浏览器不会在中间绘制，用户看不到任何跳动。
 */
function measureBase() {
  const el = rootRef.value

  if (!el) return

  const inline = el.style
  const saved = { left: inline.left, top: inline.top, right: inline.right, bottom: inline.bottom, transform: inline.transform }

  inline.left = ''
  inline.top = ''
  inline.right = ''
  inline.bottom = ''
  inline.transform = ''

  const cs = getComputedStyle(el)
  // position:fixed（全屏态）时 offsetParent 为 null，其包含块就是视口 —— 但全屏时内联 right/bottom
  // 会被一起清掉、读到的仍是 CSS 默认值，所以这里只需挑对「包含块矩形」即可。
  const parent = cs.position === 'fixed' ? null : el.offsetParent
  const pr = parent
    ? parent.getBoundingClientRect()
    : { left: 0, top: 0, width: window.innerWidth, height: window.innerHeight }

  // 圆钮尺寸：优先量真实矩形（矮屏媒体查询会把它降到 58px）；收起态圆钮可见时最准，
  // 展开态（圆钮 display:none）退回 computed 值（因为 `width: var(--ask-btn)` 有确定长度，
  // 即使不参与布局也读得到 px 值），再兜底到默认 76px。
  const ballRect = ballRef.value?.getBoundingClientRect?.()
  const ballCs = ballRef.value ? getComputedStyle(ballRef.value) : null
  const bw = (ballRect && ballRect.width > 0 ? ballRect.width : parseFloat(ballCs?.width)) || geom.ball.w
  const bh = (ballRect && ballRect.height > 0 ? ballRect.height : parseFloat(ballCs?.height)) || geom.ball.h
  const right = parseFloat(cs.right)
  const bottom = parseFloat(cs.bottom)
  const side = parseFloat(cs.getPropertyValue('--ask-side'))

  inline.left = saved.left
  inline.top = saved.top
  inline.right = saved.right
  inline.bottom = saved.bottom
  inline.transform = saved.transform

  geom.cb = { left: pr.left, top: pr.top, width: pr.width, height: pr.height }
  geom.ball = { w: bw, h: bh }
  geom.panelSide = Number.isFinite(side) ? side : PANEL_MARGIN
  // 圆钮槽默认位置 = 包含块右下角 减去 CSS 的 right/bottom 偏移 再减去圆钮自身尺寸
  // （`.hud-ask` 收起态由这个圆钮撑开，所以盒子的左上角就是圆钮左上角）
  geom.base = Number.isFinite(right) && Number.isFinite(bottom)
    ? { x: pr.left + pr.width - right - bw, y: pr.top + pr.height - bottom - bh }
    : { x: pr.left + pr.width - BALL_MARGIN - bw, y: pr.top + pr.height - BALL_MARGIN - bh }
}

/**
 * 量面板尺寸，并据此算出「面板默认位置」（贴视口右下角 --ask-side，与改动前一致）。
 * 面板的宽高只由 CSS 决定（clamp + 矮屏媒体查询 + max-width/height 兜底），
 * 内联 left/top 不影响尺寸，所以展开态任何时刻量都是准的。
 */
function measurePanel() {
  const el = panelRef.value

  if (!el || !props.open) return

  if (!geom.cb) measureBase()

  const rect = el.getBoundingClientRect()

  geom.panel = { w: rect.width || geom.panel.w, h: rect.height || geom.panel.h }

  const side = geom.panelSide

  geom.basePanel = {
    x: geom.cb.left + geom.cb.width - side - geom.panel.w,
    y: geom.cb.top + geom.cb.height - side - geom.panel.h,
  }
}

/**
 * 面板展开位置：**跟着圆钮被拖到的地方走**（贴到圆钮所在的那个视口角），再夹回视口内。
 *   面板位置 = 默认位置(右下角) + 圆钮相对其默认位置的位移，然后 clamp 到
 *   [PANEL_MARGIN, 视口 - PANEL_MARGIN - 面板尺寸]。
 *   · 没拖动过 → 位移为 0 → 与改动前**同一像素位置**（右下角 12px）；
 *   · 圆钮拖到左上 → 位移把它拉到左上，再被 clamp 在 12px 边距上 ⇒ 面板从左上往右下展开；
 *   · 圆钮拖到右下 → 位移被右下边界吃掉 ⇒ 面板仍贴在右下角，即从右下往左上展开；
 *   · 任何情况下四条边都被夹在视口内（不越界、不被裁）。
 */
function panelTarget() {
  const dx = geom.pos.x - geom.base.x
  const dy = geom.pos.y - geom.base.y
  const maxX = Math.max(PANEL_MARGIN, window.innerWidth - PANEL_MARGIN - geom.panel.w)
  const maxY = Math.max(PANEL_MARGIN, window.innerHeight - PANEL_MARGIN - geom.panel.h)

  return {
    x: clamp(geom.basePanel.x + dx, PANEL_MARGIN, maxX),
    y: clamp(geom.basePanel.y + dy, PANEL_MARGIN, maxY),
  }
}

/** 圆钮（= 根 .hud-ask）位置：内联 left/top(0) + translate3d，CSS 的 right/bottom 一律让位 */
function applyRoot() {
  const el = rootRef.value

  if (!el || !geom.pos || !geom.cb) return

  el.style.left = '0px'
  el.style.top = '0px'
  el.style.right = 'auto'
  el.style.bottom = 'auto'
  el.style.transform = `translate3d(${geom.pos.x - geom.cb.left}px, ${geom.pos.y - geom.cb.top}px, 0)`
}

/** 面板位置：内联 left/top（相对根；根此时是 0×0，原点就在圆钮的 (x, y)）+ right/bottom:auto */
function applyPanel() {
  const el = panelRef.value

  if (!el || !props.open || fullscreen.value || !geom.pos || !geom.basePanel) return

  const target = panelTarget()

  el.style.right = 'auto'
  el.style.bottom = 'auto'
  el.style.left = `${target.x - geom.pos.x}px`
  el.style.top = `${target.y - geom.pos.y}px`
}

/** 全屏：根变成 fixed inset:0（transform 必须置 none，否则它会给固定定位子元素当包含块），面板铺满 */
function applyFullscreenStyles() {
  const root = rootRef.value
  const panel = panelRef.value

  if (!root || !panel) return

  if (fullscreen.value) {
    root.style.position = 'fixed'
    root.style.left = '0px'
    root.style.top = '0px'
    root.style.right = '0px'
    root.style.bottom = '0px'
    root.style.transform = 'none'

    panel.style.left = '0px'
    panel.style.top = '0px'
    panel.style.right = '0px'
    panel.style.bottom = '0px'
    panel.style.width = '100%'
    panel.style.height = '100%'
    panel.style.maxWidth = 'none'
    panel.style.maxHeight = 'none'
    panel.style.borderRadius = '0px'

    return
  }

  root.style.position = ''
  panel.style.width = ''
  panel.style.height = ''
  panel.style.maxWidth = ''
  panel.style.maxHeight = ''
  panel.style.borderRadius = ''

  // 退出全屏必须先重新量面板：全屏时它铺满整个视口，那时量到的 "尺寸" 是视口尺寸，
  // 拿它算默认位置会把右下角算成左上角（basePanel 变成负值后被夹到 12px）。
  measureBase()
  measurePanel()
  applyRoot()
  applyPanel()
}

/** 量一次 + 夹一次 + 落一次（挂载 / resize / 展开时都会走这条路，幂等） */
function syncLayout() {
  if (!rootRef.value) return

  measureBase()

  if (!geom.pos) geom.pos = { x: geom.base.x, y: geom.base.y }

  geom.pos = clampBall(geom.pos.x, geom.pos.y)

  // 全屏下面板铺满视口，量它没有意义（会污染默认位置），所以只量常态
  if (props.open && !fullscreen.value) measurePanel()

  if (fullscreen.value) applyFullscreenStyles()
  else {
    applyRoot()
    applyPanel()
  }
}

// ---------------------------------------------------------------------------
// 拖动：Pointer Events（鼠标 / 触摸 / 触控笔同一套）+ setPointerCapture
// ---------------------------------------------------------------------------
let dragSession = null
let holdTimer = null
let suppressClick = false
let resizeRaf = null

const listenersOn = () => {
  window.addEventListener('pointermove', onDragMove)
  window.addEventListener('pointerup', onDragEnd)
  window.addEventListener('pointercancel', onDragEnd)
}

const listenersOff = () => {
  window.removeEventListener('pointermove', onDragMove)
  window.removeEventListener('pointerup', onDragEnd)
  window.removeEventListener('pointercancel', onDragEnd)
}

function endDragSession() {
  if (holdTimer) {
    clearTimeout(holdTimer)
    holdTimer = null
  }

  if (dragSession?.capture?.hasPointerCapture?.(dragSession.id)) {
    try {
      dragSession.capture.releasePointerCapture(dragSession.id)
    } catch {
      /* 指针已释放（例如指针被系统回收）—— 忽略 */
    }
  }

  dragSession = null
  listenersOff()
  dragging.value = false
  holding.value = false
}

/** 圆钮：按下即可能拖动；抬起时位移 < CLICK_SLOP 视为「点击」（仍然展开/收起面板） */
function onBallPointerDown(event) {
  if (fullscreen.value) return
  if (event.pointerType === 'mouse' && event.button !== 0) return

  // 极端时序兜底（按下发生在首次量位之前）：先补一次量位，仍拿不到几何就不接这次拖动
  if (!geom.pos || !geom.cb) syncLayout()
  if (!geom.pos || !geom.cb) return

  endDragSession()
  suppressClick = false
  holding.value = true

  dragSession = {
    kind: 'ball',
    id: event.pointerId,
    // 按下点（用于「点击 or 拖动」判定）
    downX: event.clientX,
    downY: event.clientY,
    // 拖动基准点：按下点 + 按下时的位置（长按场景会重设成「进入拖动的瞬间」）
    baseX: event.clientX,
    baseY: event.clientY,
    originX: geom.pos.x,
    originY: geom.pos.y,
    lastX: event.clientX,
    lastY: event.clientY,
    moved: false,
    armed: true,
    capture: ballRef.value,
  }

  ballRef.value?.setPointerCapture?.(event.pointerId)
  listenersOn()
}

/** 头部：pointerdown 起算 250ms 才进入拖动（长按）；关闭 / 全屏按钮已用 stopPropagation 排除 */
function onHeadPointerDown(event) {
  if (fullscreen.value || !props.open) return
  if (event.pointerType === 'mouse' && event.button !== 0) return

  if (!geom.pos || !geom.cb) syncLayout()
  if (!geom.pos || !geom.cb) return

  endDragSession()
  holding.value = true

  dragSession = {
    kind: 'head',
    id: event.pointerId,
    downX: event.clientX,
    downY: event.clientY,
    baseX: event.clientX,
    baseY: event.clientY,
    originX: geom.pos.x,
    originY: geom.pos.y,
    lastX: event.clientX,
    lastY: event.clientY,
    moved: true,     // 头部没有「点击」语义，拖动与否只看 armed
    armed: false,
    capture: headRef.value,
  }

  holdTimer = setTimeout(armHeadDrag, HOLD_MS)
  listenersOn()
}

/** 长按到点 → 进入拖动：基准点重设成「此刻的指针位置」，因此面板不会跳一下 */
function armHeadDrag() {
  holdTimer = null

  if (!dragSession || dragSession.kind !== 'head' || dragSession.armed) return
  // 长按等待期内面板被关掉 / 进了全屏 → 不再进入拖动
  if (!props.open || fullscreen.value) return

  dragSession.armed = true
  dragSession.baseX = dragSession.lastX
  dragSession.baseY = dragSession.lastY
  dragSession.originX = geom.pos.x
  dragSession.originY = geom.pos.y
  dragging.value = true
  dragSession.capture?.setPointerCapture?.(dragSession.id)
}

function onDragMove(event) {
  const s = dragSession

  if (!s || event.pointerId !== s.id) return

  s.lastX = event.clientX
  s.lastY = event.clientY

  // 长按等待期内乱动 → 判定为误触，直接取消（不会拖到面板）
  if (s.kind === 'head' && !s.armed) {
    if (Math.hypot(event.clientX - s.downX, event.clientY - s.downY) > HOLD_SLOP) endDragSession()

    return
  }

  const dx = event.clientX - s.baseX
  const dy = event.clientY - s.baseY

  if (s.kind === 'ball' && !s.moved) {
    if (Math.hypot(dx, dy) < CLICK_SLOP) return

    s.moved = true
    dragging.value = true
  }

  geom.pos = clampBall(s.originX + dx, s.originY + dy)
  applyRoot()
  applyPanel()
}

function onDragEnd(event) {
  const s = dragSession

  if (!s || event.pointerId !== s.id) return

  const wasDrag = s.kind === 'ball' ? s.moved : s.armed

  endDragSession()

  if (s.kind === 'ball' && wasDrag) {
    // 拖完就抬起 → 紧跟其后的 click 必须被吃掉（否则会顺手把面板打开/关掉）。
    // click 与 pointerup 在同一个任务里同步派发，所以 0ms 计时器足够兜底；
    // 万一某个环境压根没派发 click，这里也会在下一帧复位，不会长期吞掉点击。
    suppressClick = true
    setTimeout(() => {
      suppressClick = false
    }, 0)
  }
}

function onBallClick() {
  if (suppressClick) {
    suppressClick = false

    return
  }

  toggle()
}

// ---------------------------------------------------------------------------
// 全屏
// ---------------------------------------------------------------------------
function toggleFullscreen() {
  if (!props.open) return

  fullscreen.value = !fullscreen.value
}

function exitFullscreen() {
  if (!fullscreen.value) return

  fullscreen.value = false
  // 退出后把焦点还给全屏按钮：Esc 只在本组件是交互目标时才响应，焦点在这里最稳
  nextTick(() => fsBtnRef.value?.focus?.())
}

/**
 * Esc 退出全屏。只在**全屏 + 面板打开**时才挂监听，且要求键盘目标是本组件
 * （事件目标在组件内、焦点在组件内，或焦点压根不在任何控件上）——
 * 不去抢别的控件的全局键盘；也**不** stopPropagation，其它监听者照常收到。
 */
function onWindowKeydown(event) {
  if (event.key !== 'Escape' && event.key !== 'Esc') return
  if (!fullscreen.value || !props.open) return

  const root = rootRef.value
  const target = event.target
  const active = document.activeElement
  const inside = !!root && (
    (target instanceof Node && root.contains(target)) ||
    (active instanceof Node && root.contains(active))
  )
  const passive = !active || active === document.body || active === document.documentElement

  if (!inside && !passive) return

  event.preventDefault()
  exitFullscreen()
}

watch(fullscreen, (isFull) => {
  if (isFull) {
    endDragSession()
    window.addEventListener('keydown', onWindowKeydown, true)
  } else {
    window.removeEventListener('keydown', onWindowKeydown, true)
  }

  applyFullscreenStyles()
})

// 收起时同步退出全屏（否则下次展开会直接是全屏，用户会困惑），并收掉可能还在进行的拖动
watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) return

    endDragSession()

    if (fullscreen.value) fullscreen.value = false
  }
)

// 展开 / 收起时重新落位：首次展开要量面板尺寸（v-show 刚翻成可见，同一任务内量完再落位，
// 浏览器不会画出「先出现在默认位置」的那一帧）
watch(
  () => props.open,
  (isOpen) => {
    nextTick(() => {
      if (isOpen && !fullscreen.value) measurePanel()

      if (fullscreen.value) applyFullscreenStyles()
      else {
        applyRoot()
        applyPanel()
      }
    })
  }
)

/** resize / 宿主变化：重新量 + 夹回视口（rAF 去抖，同一帧只做一次） */
function onViewportResize() {
  if (resizeRaf) return

  resizeRaf = requestAnimationFrame(() => {
    resizeRaf = null
    syncLayout()
  })
}

onMounted(() => {
  autoResize()

  nextTick(() => {
    measureBase()

    geom.pos = clampBall(geom.base.x, geom.base.y)
    applyRoot()

    if (props.open) {
      measurePanel()
      applyPanel()
    }
  })

  // 宿主样式/字体可能晚一帧才落定 → 再量一次（幂等）
  requestAnimationFrame(() => syncLayout())

  window.addEventListener('resize', onViewportResize)
  window.addEventListener('orientationchange', onViewportResize)
})

onBeforeUnmount(() => {
  endDragSession()
  window.removeEventListener('resize', onViewportResize)
  window.removeEventListener('orientationchange', onViewportResize)
  window.removeEventListener('keydown', onWindowKeydown, true)

  if (resizeRaf) cancelAnimationFrame(resizeRaf)

  resizeRaf = null
})
</script>

<template>
  <div
    ref="rootRef"
    class="hud-ask"
    :class="{ 'is-open': open, 'is-dragging': dragging, 'is-holding': holding, 'is-fullscreen': fullscreen }"
    data-role="ask-root"
    :data-fullscreen="fullscreen ? '1' : '0'"
  >
    <!-- 进场动画由 CSS keyframes 驱动（见 .hud-ask-panel 的 animation）：
         v-show 把 display 从 none 翻成 flex 时，渲染引擎会**自己**重放这条动画，
         不依赖 Vue <Transition> 的 rAF 时序 —— 3D 大屏刚启动、主线程被瓦片/WebGL
         抢占时，rAF 会被饿死几百毫秒，用 <Transition> 挂类的方式进场会明显迟到。 -->
    <section ref="panelRef" v-show="open" class="hud-ask-panel" role="dialog" data-role="ask-panel" :aria-label="t('ask.title')">
      <!-- 头部 = 拖动手柄（长按 250ms 才生效）；关闭 / 全屏按钮用 stopPropagation 排除在长按之外 -->
      <header
        ref="headRef"
        class="hud-ask-head"
        data-role="ask-drag-handle"
        :title="L.headDrag"
        @pointerdown="onHeadPointerDown"
      >
        <span class="hud-ask-dot" aria-hidden="true"></span>
        <span class="hud-ask-title">{{ t('ask.title') }}</span>

        <button
          ref="fsBtnRef"
          type="button"
          class="hud-ask-fs"
          data-role="ask-fullscreen"
          :data-fullscreen="fullscreen ? '1' : '0'"
          :title="fullscreen ? L.exitFullscreen : L.fullscreen"
          :aria-label="fullscreen ? L.exitFullscreen : L.fullscreen"
          :aria-pressed="fullscreen"
          @pointerdown.stop
          @click.stop="toggleFullscreen"
        >
          <!-- 退出全屏：四角向内收 -->
          <svg v-if="fullscreen" width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
            <path d="M9 4v5H4M15 20v-5h5M15 4v5h5M9 20v-5H4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          <!-- 进入全屏：四角向外张 -->
          <svg v-else width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
            <path d="M4 9V4h5M20 15v5h-5M20 9V4h-5M4 15v5h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </button>

        <button type="button" class="hud-ask-close" :title="t('action.close')" :aria-label="t('action.close')" @pointerdown.stop @click="close">×</button>
      </header>

      <div ref="bodyRef" class="hud-ask-body" data-role="ask-body" @scroll="onBodyScroll">
        <!-- 当前上下文（数据原值；未选中任何范围时不渲染） -->
        <p v-if="contextText" class="hud-ask-context" data-role="ask-context">{{ contextText }}</p>

        <!-- 错误态（极简文案，不白屏） -->
        <p v-if="state.error" class="hud-state is-error" role="alert" data-role="ask-error">
          {{ t('ask.error', { error: state.error }) }}
        </p>

        <!-- 空态：居中一句话欢迎 + 3 个示例问题小胶囊（不放大段说明） -->
        <div v-if="!state.messages.length && !state.error" class="hud-ask-empty" data-role="ask-empty">
          <p class="hud-ask-welcome">{{ t('ask.welcome') }}</p>

          <div class="hud-ask-samples">
            <button
              v-for="(item, index) in samples"
              :key="index"
              type="button"
              class="hud-ask-sample"
              data-role="qd-ask-example"
              :data-query="item.query"
              :title="item.query"
              @click="pickSample(item)"
            >
              {{ item.label }}
            </button>
          </div>
        </div>

        <!-- 消息流（助手 = 品牌头像 + markdown 渲染 + 流式光标；用户 = 纯文本右对齐） -->
        <div v-for="(message, index) in state.messages" :key="index" class="hud-ask-msg" :class="`is-${message.role}`">
          <span v-if="message.role !== 'user'" class="hud-ask-avatar" aria-hidden="true">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
              <circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.9" />
              <path d="M3.2 12h17.6" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" />
              <path d="M12 3.2c2.7 3.1 2.7 14.5 0 17.6M12 3.2c-2.7 3.1-2.7 14.5 0 17.6" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" />
            </svg>
          </span>

          <div class="hud-ask-bubble" :class="message.role === 'user' ? 'is-user' : 'is-assistant'">
            <div v-if="message.role !== 'user' && !message.content" class="hud-ask-typing" aria-hidden="true">
              <span></span><span></span><span></span>
            </div>
            <div v-else-if="message.role !== 'user'" class="md-body" data-role="ask-md" v-html="mdOf(message, index)"></div>
            <span v-else class="hud-ask-text">{{ message.content }}</span>

            <span v-if="message.role !== 'user' && message.content && state.streaming && index === state.messages.length - 1" class="hud-ask-cursor" aria-hidden="true"></span>
            <i v-if="message.stopped" class="hud-ask-stopped">{{ t('ask.stopped') }}</i>
          </div>
        </div>

        <!-- 金额（仅当后端确实返回 done.price_amount 时显示；本接口通常不返回） -->
        <div v-if="hasAmount" class="hud-ask-amountrow" data-role="ask-amount-row">
          <span class="hud-ask-amount-label">{{ priceSourceLabel }}</span>
          <b class="hud-ask-amount" data-role="ask-amount">{{ amountText }}</b>
        </div>

        <!-- 已在出字后发生上游中断：正文保留，另给一条最小提示 -->
        <p v-if="state.meta?.api_error" class="hud-ask-warntext">{{ t('ask.apiError', { note: state.meta.api_error }) }}</p>
      </div>

      <footer class="hud-ask-foot">
        <div class="hud-ask-composer">
          <textarea
            ref="inputRef"
            v-model="draft"
            class="hud-ask-input"
            rows="1"
            :placeholder="t('ask.placeholder')"
            :aria-label="t('ask.inputAria')"
            @keydown="onKeydown"
          ></textarea>

          <button v-if="!state.streaming" type="button" class="hud-ask-send" :disabled="!draft.trim()" :title="t('ask.send')" :aria-label="t('ask.send')" @click="submit">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M4 12l16-7-7 16-2-7-7-2z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" />
            </svg>
          </button>
          <!-- 生成中：同一个圆形按钮位换成「停止」（红色，图标形态同发送钮） -->
          <button v-else type="button" class="hud-ask-send is-stop" data-role="ask-stop" :title="t('ask.stop')" :aria-label="t('ask.stop')" @click="stopAsk">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" />
            </svg>
          </button>
        </div>
      </footer>
    </section>

    <button
      ref="ballRef"
      type="button"
      class="hud-ask-btn"
      data-role="ask-ball"
      :class="{ 'is-open': open }"
      :aria-expanded="open"
      :title="ballTitle"
      :aria-label="t('ask.openAria')"
      @pointerdown="onBallPointerDown"
      @click="onBallClick"
    >
      <span class="hud-ask-glyph" aria-hidden="true">{{ open ? '×' : t('ask.glyph') }}</span>
      <span class="hud-ask-label">{{ t('ask.button') }}</span>
    </button>
  </div>
</template>

<style scoped>
/* ===========================================================================
   拖动 / 全屏 —— 只补「交互反馈」与控件的观感
   ---------------------------------------------------------------------------
   · 位置**一律由 JS 内联样式决定**（见上面 <script> 的定位模型），这里不写 left/right/bottom，
     所以与 globe-hud.css 的 `.hud-ask*` 规则不冲突；
   · 颜色/边框/阴影一律走 --hud-* 令牌（theme.css 有深浅两套），深色主题自动跟随；
   · scoped 选择器带 [data-v-*]，权重 (0,2,0) 及以上，足以盖住 globe-hud.css 的单类规则，
     因此**不需要 !important**。
   =========================================================================== */

/* ---- 圆钮：作为拖动手柄 ---- */
.hud-ask-btn {
  /* 触摸拖动的前提：不在圆钮上触发浏览器的滚动/缩放手势 */
  touch-action: none;
  /* 拖动时不要选中「智能问答」四个字 */
  user-select: none;
  -webkit-user-select: none;
  cursor: grab;
}

/* 指针已按下（可能马上就是拖动）→ 抓取手势；拖动中恒定 grabbing */
.hud-ask.is-holding .hud-ask-btn,
.hud-ask.is-dragging .hud-ask-btn {
  cursor: grabbing;
}

/* 拖动中不要 hover 抬起动画（会让圆钮在指针下"飘"，给人一种没跟手的错觉） */
.hud-ask.is-dragging .hud-ask-btn {
  transition: none;
}

/* 拖动中：整个问答浮层都不参与文本选择（指针跨到消息区也不会随机选出一段文字） */
.hud-ask.is-dragging {
  user-select: none;
  -webkit-user-select: none;
}

/* ---- 头部：长按拖动手柄 ---- */
.hud-ask-head {
  cursor: grab;
  /* 手柄区域不参与文本选择；长按等待期就要生效，否则会先选中标题再开始拖 */
  user-select: none;
  -webkit-user-select: none;
  touch-action: none;
}

.hud-ask.is-holding .hud-ask-head,
.hud-ask.is-dragging .hud-ask-head {
  cursor: grabbing;
}

/* 拖动中的明确反馈：头部轻微提亮 + 面板整圈强调环（令牌色，深色主题同样可见） */
.hud-ask.is-dragging .hud-ask-head {
  background: linear-gradient(180deg, var(--hud-bg-soft), transparent);
}

.hud-ask.is-dragging .hud-ask-panel {
  outline: 2px solid var(--hud-primary);
  outline-offset: 2px;
}

/* ---- 全屏按钮（观感对齐头部既有的 .hud-ask-close：30×30 透明底、hover 有点色）----
   头部尾部对齐：globe-hud.css 把 `margin-inline-start: auto` 挂在 .hud-ask-close 上，
   于是「全屏 / 关闭」两个按钮会被自由空间拆到两头。这里把这段 auto 边距挪到全屏按钮上，
   两个按钮就始终贴同一个尾部（LTR = 物理右，RTL = 物理左），且只用提升权重、不用 !important：
   作用在选择器上的是 .hud-ask-head .hud-ask-close[data-v-*] ⇒ (0,3,0) > globe-hud.css 的 (0,2,0)。 */
.hud-ask-head .hud-ask-close {
  margin-inline-start: 0;
}

.hud-ask-fs {
  flex: 0 0 auto;
  margin-inline-start: auto;
  width: 30px;
  height: 30px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border-radius: 9px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--hud-muted);
  font-family: inherit;
  cursor: pointer;
  transition: background 0.16s ease, color 0.16s ease, border-color 0.16s ease;
}

.hud-ask-fs:hover {
  background: var(--hud-bg-soft);
  border-color: transparent;
  color: var(--hud-primary);
}

/* 键盘可达性：聚焦框保留（与 ThemeToggle.vue 的 :focus-visible 口径一致） */
.hud-ask-fs:focus-visible {
  outline: 2px solid var(--hud-primary);
  outline-offset: 1px;
}

/* 全屏时头部不再可拖（拖动在全屏下被禁用），光标还原成默认 */
.hud-ask.is-fullscreen .hud-ask-head {
  cursor: default;
}

/* ---- 降级：要求「减少动效」时，进场动画与过渡全部去掉（面板直接出现在终态）---- */
@media (prefers-reduced-motion: reduce) {
  .hud-ask-panel {
    animation: none;
    transition: none;
  }

  .hud-ask-btn {
    transition: none;
  }
}
</style>
