<script setup>
/**
 * 卡塔尔**演示大屏**浮层（唯一大屏地址 `/#/screen`）。
 *
 * ★ 为什么是这个组件形态（架构约束，改之前先读）：
 *   WebGL 引擎是**全局单例**，`bootGlobe()` 只在第一次调用时 `ensureDomNodes(host)`，
 *   之后 `if (engine) return`。而引擎的 canvas 挂在 `GlobeView.vue` 的 `.globe-canvas-host` 里，
 *   `App.vue` 又把 `GlobeView` **常驻挂载**（`v-show="isGlobe"`，`isGlobe = meta.fullscreen === true`）。
 *   ⇒ 演示页**不能自己 `bootGlobe`**（拿不到 canvas），也**不能由 router-view 渲染**
 *     （`<router-view v-if="!isGlobe" />`）。
 *
 *   所以：`/#/screen` 的 `meta.fullscreen = true`（路由里只放占位组件），由 `GlobeView.vue`
 *   在 `route.path === '/screen'` 时把**它自己那套 HUD 换成这个组件**，
 *   两者共享**同一个**引擎 canvas 与 `useCockpit` 单例。
 *
 * ★ 本组件因此必须满足：
 *   1. 根节点 **透明**、`position:absolute; inset:0`，**不要**铺不透明背景（会盖住地图）；
 *   2. 根节点 `pointer-events: none`，只有卡片/按钮等实体控件 `pointer-events: auto`
 *      —— 否则地图拖拽、点击拾取会失效；
 *   3. **不要**调用 `bootGlobe` / 不要自己建 canvas；用 `globeBridge` 的
 *      `pickGlobeOverlay` / `getGlobeActions` / `getGlobeUI` 就够了；
 *   4. **不要**调用 `bootstrapCockpit()` —— 数据启动与租户切换由 `GlobeView.vue` 负责
 *      （进入 `/#/screen` 时会自动把租户切到 `qa-demo`）。
 *
 * ---------------------------------------------------------------------------
 * P3–P7 实现要点（五区 + 三层地图 + 居中弹框 + 三语）
 * ---------------------------------------------------------------------------
 * · 引擎按 **窗口尺寸**渲染（`RenderSystem.postInit` → `resolutionUI = innerWidth×dpr`，
 *   RenderSystem.ts:47、187-195），canvas 的绘制缓冲永远是整窗大小 ⇒ 地图宿主
 *   `[data-role="qd-map"]` 必须**铺满视口**；左右/底部面板以浮层叠在它上面
 *   （浮层 `pointer-events:none`、卡片 `auto`），中央留白处点击直达 canvas。
 * · 地图三层（`heat:` 面覆盖 α=0.30 / `disease:` 563 点 / `facility:` 438 点）由
 *   `useCockpit.syncOverlay` 推给引擎，本组件只读 `cockpitState.overlay.byPrefix` 与 `sample`。
 * · 业务面板的数据来自 8 个 `/qa/*` 接口（`useQatarDemo.js`），枚举显示名一律用后端
 *   按 `lang` 解析好的 `*_name`；三语词条在 `src/i18n/views/qatarDemo.js`（前缀 `qd.`）。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import QdDefectModal from './QdDefectModal.vue'
import QdBottomPanel from './QdBottomPanel.vue'
import QdColorBasis from './QdColorBasis.vue'
import QdFacilityAnalysis from './QdFacilityAnalysis.vue'
import QdFacilityModal from './QdFacilityModal.vue'
import QdManualModal from './QdManualModal.vue'
import QdRightPanel from './QdRightPanel.vue'
import QdRoadAnalysis from './QdRoadAnalysis.vue'
import QdSegmentModal from './QdSegmentModal.vue'
import { fmtNum, fmtTime } from './qdChart'
import {
  PICK_SLOP_PX,
  qatarDemoApi,
  reloadForLang,
  useQatarDemo,
} from './useQatarDemo'
// 第二轮：图层开关 + 设施 3D 模型（引擎侧接口见 components/globe/useFacilities.js 与 globeBridge）
import {
  LAYER_KEYS,
  // ★第八轮：路灯照明（白天/夜间档 + 当前是否晚上）—— 模板里的三枚 chip 与状态字读它
  LIGHT_MODES,
  facilityModelState,
  layersState,
  lightingState,
  tierOf,
  toggleFacilityModels,
} from './useQatarLayers'
// 右下角问答：**复用主屏（/#/globe）那一套 AskWidget**（本页原先自带的那套精简问答已下线；
// 旧组件文件按约束**保留未删**，只是不再被本组件引用）。
// 逻辑走 components/globe/useAsk.js 的模块级单例（SSE: POST /api/v1/assistant/stream，不传 tenant_id），
// 样式全部来自 styles/globe-hud.css 与 styles/theme.css 的 `.globe-hud …` 选择器 ——
// 所以模板里必须给它套一层 .globe-hud 祖先（见模板 ⑤ 与 <style> 末尾的 .qd-ask-scope）。
import AskWidget from '../globe/AskWidget.vue'
import ThemeToggle from '../globe/ThemeToggle.vue'
// 语言：问答面板（AskWidget / useAsk）的文案取自 globe i18n，与本页 qd 词条是两套单例，
// 这里引入 globe 的 setLocale / locale 把两边对齐（见下面 syncGlobeLocale 的取舍说明）。
import { locale as globeLocale, setLocale } from '../globe/i18n'
import { useAsk } from '../globe/useAsk'
// 主题（暗/浅）：与主屏 /#/globe 共用同一份状态单例。
//   initTheme() —— 把 <html data-theme> 与 localStorage 记录就位（幂等，见该文件注释）；
//   theme      —— 响应式单例 ref，window.__qatarDemo.theme 直接读它（不是硬编码）。
import { initTheme, theme } from '../globe/useTheme'
import { pickGlobeOverlay } from '../../globe3d/bridge/globeBridge'

const demo = useQatarDemo()
const { t, st } = demo

/** 地图宿主：引擎 `#canvas` 会被 `useQatarDemo.start()` 搬进这里（卸载时搬回 .globe-canvas-host） */
const mapHost = ref(null)

const roads = computed(() => demo.roads.value)
const defectRows = computed(() => demo.defectRows.value)
const segment = computed(() => demo.segment.value)

/**
 * 语言按钮标签**只用拉丁字母**：验收要求"切 en/ar 后页面可见文本零 CJK 残留"，
 * 而语言按钮在任何语言下都在屏上 —— 用「中 / EN / ع」会让 en/ar 页面固定残留 1 个 CJK 字符
 * （实测：CJK 计数恰为 1，来源就是这个「中」字）。改成 ZH / EN / AR 后 en/ar 计数为 0。
 */
const LANGS = [
  { key: 'zh', label: 'ZH' },
  { key: 'en', label: 'EN' },
  { key: 'ar', label: 'AR' },
]

const dataTime = computed(() => fmtTime(st.dashboard?.generated_at) || t('qd.common.na'))
const isAr = computed(() => demo.lang.value === 'ar')

// ---- 第二轮：顶栏统计条 / 图层条 / 左栏标签 ----
/** 统计条 6 项（顺序 = 参考图 ④；`data-key` 与句柄 `stats` 的字段名逐字一致） */
const STAT_KEYS = ['roads', 'defects', 'manual', 'facilities', 'special', 'avg_final']
/** 左栏三标签 */
const TABS = ['road', 'disease', 'facility']
/** 路网排序 chips（`data-sort` 取值与句柄 `sorts.road` 一致） */
const SORT_KEYS = ['score_final', 'pci', 'defect_count']
/* 第三轮：上色 / 统计口径的 5 个选项已收进 QdColorBasis.vue（el-select 版），
   顶栏与底部面板共用同一个组件实例状态（useQatarLayers.colorBasis 单例）。 */
/** 病害子标签 / 设施子标签 */
const DISEASE_SUBS = ['ai', 'manual']
const FACILITY_SUBS = ['inventory', 'status', 'links']

const stats = computed(() => demo.stats.value)
const ui = computed(() => st.ui)
const activeTab = computed(() => demo.activeTab.value)
const activeSubTab = computed(() => demo.activeSubTab.value)
const roadRows = computed(() => demo.roadRows.value)
const aiRows = computed(() => demo.aiRows.value)
const manualRows = computed(() => demo.manualRows.value)
const facilityTypes = computed(() => demo.facilityTypes.value)
const facilityRows = computed(() => demo.facilityRows.value)

/** 统计条数值显示：平均综合评分保留 2 位小数，其余整数（不做任何换算） */
const statValue = (key) => {
  const value = stats.value[key]

  return key === 'avg_final' ? fmtNum(value) : String(value)
}

/** 路网行「人工巡检 N」：`/qa/road-list.manual_count` 未就绪时显示「—」，不拿 0 冒充 */
const manualCountLabel = (row) => (Number.isFinite(Number(row?.manual_count)) ? String(row.manual_count) : t('qd.common.na'))

const onFacilityModel = () => {
  toggleFacilityModels()
}

const onResetView = () => {
  demo.resetView()
}

// ===========================================================================
// ★ 第五轮（§4）：「地图控件」弹出面板
// ---------------------------------------------------------------------------
// 用户第 6 条要求把"图层开关 + 上色口径 + 底图"这**一整行**收进一个按钮后面 ——
// 顶栏因此从 ~80px 压到 42px（省一半高度），把高度还给三栏内容。
//
// 交互口径（设计定稿 §4）：
//   · 按钮 `data-role="qd-map-controls"`、面板 `data-role="qd-map-panel"`；
//   · 既有的三个锚点**全部保留在面板内**：`qd-layer-toggle`×6 / `qd-color-by` / `qd-basemap`
//     （验收脚本的选择器不用改，只是要先点一下按钮把面板打开）；
//   · 点面板外部 / 按 Esc 关闭；层级 z-index 55（**低于居中弹框 60**）。
//
// 为什么要 `mapPanelRoot`：判"点在面板外"必须能区分"面板本身、它的按钮、以及它的后代"。
// 为什么忽略 `.el-select` 的点击：`QdColorBasis` 的 el-select 用 `:teleported="false"`
//   —— 下拉面板**就在这个 span 内部**，但它是 EP 自己渲染的浮层，DOM 上可能被挪到
//   body 之外（EP 版本的差异）。这里用"点到了 EP 的浮层"白名单兜住，避免"点一下选项、
//   面板先关掉、下拉跟着消失"这种"选了不生效"的假缺陷。
// ===========================================================================
const mapPanelRoot = ref(null)
const mapPanelOpen = ref(false)

const toggleMapPanel = () => {
  mapPanelOpen.value = !mapPanelOpen.value
}

const closeMapPanel = () => {
  mapPanelOpen.value = false
}

/** 点外部关闭（capture 阶段：任何点击都先经过这里，再走元素自己的处理） */
const onDocPointerDownCapture = (event) => {
  if (!mapPanelOpen.value) return

  const target = event.target

  if (mapPanelRoot.value?.contains(target)) return
  // Element Plus 的下拉 / 气泡浮层（可能挂在 body 下）不算"外部"
  if (target?.closest?.('.el-popper, .el-select-dropdown, .el-select__popper')) return

  closeMapPanel()
}

/** Esc 关闭（与居中弹框的 Esc 互不干扰：弹框自己那套监听照旧） */
const onDocKeydown = (event) => {
  if (event.key === 'Escape' && mapPanelOpen.value) closeMapPanel()
}

// ===========================================================================
// ★ 第五轮（§2）：左栏第三段「该路上的病害点列表」的折叠状态与标题
// ---------------------------------------------------------------------------
// 默认**展开**（用户第 2 条要求的是"点路段就能看到这条路上的病害点"，
// 默认收起来等于把这一层藏起来）。折叠只是给"想多看路段列表"时的手动开关。
// 标题口径 = 设计定稿 §2 的原文：「A 路上的病害点 · N」；未选路段时退回通用标题
// （此时 ③ 里显示的是"选择上方路段以查看其病害点"这条可见提示，不是空白）。
// ===========================================================================
const roadDefectsOpen = ref(true)

/**
 * 左栏**分区卡**的展开/收起（第六轮）。
 *
 * 口径与右栏 `QdCard` 完全一致：`[data-collapsed="0|1"]` 挂在分区根、`aria-expanded` 挂按钮、
 * 按钮就是同一枚 `.qd-card-toggle`（CSS 画的 ＋／－）。差别只在**折叠后的空间去哪**：
 *   · 右栏是"整列滚动、卡片各自塌陷"；
 *   · 左栏是"分区等分高度、区内各自滚动"—— 所以收起一个分区后，多出来的高度必须
 *     被其它分区吃掉（CSS 用 flex + `:has()` 实现，见 `.qd-left > .qd-zone` 那组规则）。
 * 次列表的折叠状态沿用既有的 `roadDefectsOpen`（不新开一份，避免两个真相）。
 */
const zoneOpen = reactive({ filter: true, primary: true })
const toggleZone = (key) => {
  zoneOpen[key] = !zoneOpen[key]
}

/**
 * 顶栏「后台管理」入口（本轮新增）。
 *
 * 跳转去向：`/chat` —— 它是管理后台导航的**第一项**（`App.vue` 的 `navItems` 首条），
 * 也就是"后台首页"。路由表里 `'/'` 被重定向到大屏 `/globe`，所以后台没有独立首页路径，
 * 这里明确指向首项而不是 `'/'`（否则会被弹回大屏）。
 * 大屏本体是常驻挂载的（`meta.fullscreen`），离开本页不会销毁 WebGL 引擎，
 * 再回来时相机与图层状态都还在 ✔
 */
const router = useRouter()
const goAdmin = () => {
  router.push('/chat')
}

const roadDefectsTitle = computed(() => (selectedRoadKey.value
  ? t('qd.left.roadDefects', { road: selectedRoadLabel.value })
  : t('qd.left.defects')))

// ===========================================================================
// ★ 第五轮（§2）：病害标签筛选区的「类型 / 严重度」两组 chips
// ---------------------------------------------------------------------------
// 设计定稿 §2 的归属表把「病害功能」的筛选区定义成"子标签 + 搜索 + **类型/严重度筛选**"，
// 本轮补齐后三者齐了（子标签在筛选卡上方、搜索与两组 chips 在卡内）。
//
// 口径（为什么这么写）：
//   · **默认不筛**（`disSev`/`disType` 都是空串）⇒ 与改之前的行为逐字一致，
//     不动既有验收断言（"AI 列表 563 行"等）；
//   · 标签文字**一律取接口返回的 `severity_name` / `disease_name`**（后端已按 lang 解析）
//     —— 页面上不出现自造的枚举名，也就不可能引入中文残留；
//     "不限"两项走本页词条 `qd.filter.all*`（三语都有）；
//   · 类型 chips 取**条数最多的前 3 个病种**（qa-demo 实测 8 个病种，前 3 个覆盖 ~97% 的病害），
//     320px 宽的左栏里再多会挤成三行、把筛选卡撑出 108px 的限高（§2 的硬口径）；
//   · 过滤是**纯前端筛选**（不改任何数据流、不重算业务值）：AI 行按 `disease_name` + 严重度筛，
//     人工巡检行只按严重度筛（它的"类型"是 `defect_type`，与病害病种不是一套字典）。
// ===========================================================================
const SEVERITY_OPTS = ['light', 'medium', 'severe']

const disSev = ref('')
const disType = ref('')

/** 严重度 key → 显示名：优先用接口在 AI 行里已经解析好的 `severity_name`，取不到才用词条 */
const sevLabelOf = (key) => aiRows.value.find((row) => row.severity === key)?.severity_name
  || t(`qd.sev.${key}`)

/** 类型 chips：现存病种按条数倒序取前 3（`disease_name` 就是接口返回的本地化名） */
const diseaseTypeOpts = computed(() => {
  const buckets = new Map()

  for (const row of aiRows.value) {
    const name = String(row.disease_name || '')

    if (!name) continue

    buckets.set(name, (buckets.get(name) || 0) + 1)
  }

  return [...buckets.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3)
    .map(([name, count]) => ({ name, count }))
})

/** 严重度命中判定：AI 行给的是 key，人工巡检行给的是 key 或显示名（两套都认） */
const matchSeverity = (row) => disSev.value === ''
  || String(row.severity || '') === disSev.value
  || String(row.severity_name || '') === sevLabelOf(disSev.value)

/** AI 列表（类型 + 严重度） */
const aiRowsFiltered = computed(() => aiRows.value.filter((row) => matchSeverity(row)
  && (disType.value === '' || String(row.disease_name || '') === disType.value)))

/** 人工巡检列表（只按严重度：它的类型字段与病害病种不是同一套字典） */
const manualRowsFiltered = computed(() => manualRows.value.filter(matchSeverity))

/** 点 chips：再点一次同一个 = 取消（与类别卡、排序 chips 同一套"可反选"手感） */
const toggleSeverity = (key) => {
  disSev.value = disSev.value === key ? '' : key
}

const toggleDiseaseType = (name) => {
  disType.value = disType.value === name ? '' : name
}

// ---- 右下角问答（与主屏 GlobeHud.vue 第 118/138 行完全同款接法）----
// 开合状态在本组件；对话内容 / 流式 / 停止 全部由 useAsk 单例负责。
const { currentContext, displayContext } = useAsk()
const askOpen = ref(false)
/** 面板顶部「当前上下文」（取 cockpit 选中：病害优先、其次路段；未选中时为空串 → 不渲染） */
const askContextText = computed(() => displayContext(currentContext()))

/**
 * 语言对齐：把本页当前语言推给 globe i18n（`maintain.globe.locale`）。
 *
 * ★ 取舍（**有意为之，不是 bug**）：两个大屏**共用同一份语言** —— 在卡塔尔页按 ZH/EN/AR，
 *   会同步改变回到 `/#/globe` 后主屏的界面语言。这么做是因为问答面板（AskWidget/useAsk）
 *   的文案只认 globe i18n 这一套单例，若不对齐，演示时会出现"卡塔尔页已是英文/阿语、
 *   问答面板仍是中文"的半截语言缺陷。
 *
 * 取值集合两边**完全一致**，无需任何映射：
 *   · 本页：`LANGS` 与 `useQatarDemo` 的 lang 都是 'zh' | 'en' | 'ar'
 *     （useQatarDemo.js:167 用 `['zh','en','ar'].includes(...)` 校验）；
 *   · globe i18n：`DICT` / `LOCALES` 同样只有 'zh' | 'en' | 'ar'（i18n.js:20-24、1065-1067）。
 *   即便将来出现非法值，`setLocale` 自己也会因 `!DICT[key]` 直接 return，不会写脏 localStorage。
 *
 * 只在**真的不同**时才写：避免每次挂载都无谓写 localStorage、也无谓触发全屏重渲染。
 */
const syncGlobeLocale = () => {
  const want = demo.lang.value

  if (globeLocale.value !== want) setLocale(want)
}

// ---- 地图点击拾取（自己这一份；与 GlobeView 同一套"位移 < 4px 才算点击"判定）----
let pressedAt = null

const onPointerDown = (event) => {
  if (event.button !== 0) {
    pressedAt = null

    return
  }

  pressedAt = { x: event.clientX, y: event.clientY }
}

const onPointerUp = async (event) => {
  const start = pressedAt

  pressedAt = null

  if (event.button !== 0 || !start) return
  if (Math.hypot(event.clientX - start.x, event.clientY - start.y) >= PICK_SLOP_PX) return
  if (event.target && event.target.id !== 'canvas') return

  let hit = null

  try {
    hit = await pickGlobeOverlay(event.clientX, event.clientY)
  } catch (error) {
    console.warn('[qatar-demo] 叠加层拾取失败', error)

    return
  }

  if (hit?.featureId) await demo.handleFeaturePick(String(hit.featureId))
}

// ---- ★2026-09-25：鼠标移入「可点要素」→ 指针变成"可点击"（用户要求）----
/**
 * 悬停拾取：把鼠标位置喂给**同一个** `pickGlobeOverlay`（与点击用的是同一条判定），
 * 命中就 `cursor: pointer`，移开就还原。
 *
 * ① **rAF 节流 + 单飞标志 + 最小间隔**：拾取是 async 的（内部要拿到叠加层通道，并逐个投影
 *    要素算屏幕距离 —— 一次要过 ~1800 条色带），每次 `pointermove` 都发起会把主线程塞满 ——
 *    所以一帧最多一次、上一次没回来之前不再发、且**两次之间至少隔 `HOVER_MIN_INTERVAL_MS`**
 *    （鼠标提示不需要 60 Hz；70 ms ≈ 14 Hz，肉眼看不出延迟，成本降到 1/4 以下）。
 * ② **不抢引擎的光标**：引擎 `CursorStyleSystem` 自己会把 canvas 设成 `grab` / `grabbing`
 *    / `pointer`。本侧只在"命中"时把值改成 `pointer` 并**记下改之前的原值**，移开时**精确还原**；
 *    按下鼠标（拖拽开始）时立刻交还所有权 —— 拖地图过程中鼠标样式仍由引擎决定。
 * ③ 命令式改 `canvas.style.cursor` 而不是绑 `:style`：canvas 是引擎的（还可能被引擎搬走
 *    宿主），Vue 不该接管它的内联样式。
 */
const HOVER_PICK_PX = 24
/** 两次悬停拾取之间的最小间隔（毫秒）：见 ① */
const HOVER_MIN_INTERVAL_MS = 70

let hoverFrame = 0
let hoverTimer = 0
let hoverBusy = false
let hoverPoint = null
let hoverLastAt = 0
/** 我们接管光标之前的原值（null = 当前没接管）；移开/按下时用它精确还原 */
let hoverSavedCursor = null

/** 交还光标所有权（还原成"我们改之前"的那个值；引擎没给过就退回它自己的静止态 grab） */
const releaseHoverCursor = () => {
  if (hoverSavedCursor === null) return

  const canvas = document.getElementById('canvas')

  if (canvas) canvas.style.cursor = hoverSavedCursor || 'grab'

  hoverSavedCursor = null
}

const applyHoverCursor = (hit) => {
  const canvas = document.getElementById('canvas')

  if (!canvas) return

  if (hit) {
    if (hoverSavedCursor === null) hoverSavedCursor = canvas.style.cursor || ''
    canvas.style.cursor = 'pointer'

    return
  }

  releaseHoverCursor()
}

const runHoverPick = async () => {
  hoverFrame = 0

  const point = hoverPoint

  hoverPoint = null

  if (!point || hoverBusy) return
  // 最小间隔（见 ①）：太密没意义，而且每次都要把整批要素投影一遍
  if (hoverLastAt && Date.now() - hoverLastAt < HOVER_MIN_INTERVAL_MS) {
    if (!hoverTimer) {
      hoverTimer = window.setTimeout(() => {
        hoverTimer = 0

        if (hoverPoint) hoverFrame = window.requestAnimationFrame(runHoverPick)
      }, HOVER_MIN_INTERVAL_MS)
    }

    return
  }

  hoverBusy = true

  try {
    const hit = await pickGlobeOverlay(point.x, point.y, HOVER_PICK_PX)

    applyHoverCursor(Boolean(hit?.featureId))
  } catch (error) {
    applyHoverCursor(false)
  } finally {
    hoverLastAt = Date.now()
    hoverBusy = false

    // 期间又移动过：补一帧（否则停在"上次结果"上）
    if (hoverPoint && !hoverFrame) hoverFrame = window.requestAnimationFrame(runHoverPick)
  }
}

const onPointerMove = (event) => {
  // 拖拽中不改光标（引擎会切 grabbing，先交还所有权）
  if (pressedAt) {
    hoverPoint = null
    releaseHoverCursor()

    return
  }

  if (event.target && event.target.id !== 'canvas') {
    hoverPoint = null
    applyHoverCursor(false)

    return
  }

  hoverPoint = { x: event.clientX, y: event.clientY }

  if (!hoverFrame) hoverFrame = window.requestAnimationFrame(runHoverPick)
}

const onPointerLeave = () => {
  hoverPoint = null
  applyHoverCursor(false)
}
// ---- 顶栏控件 ----
const toggleViewContainer = (event) => {
  // 容器本身也可点（验收脚本可能直接点 [data-role="qd-view-toggle"]）
  if (event.target?.closest?.('[data-mode]')) return

  demo.toggleView(demo.is3d.value ? '2d' : '3d')
}

const setMode = (mode) => demo.toggleView(mode)

// ---- window.__qatarDemo（字段名与简报逐字一致；用 getter 保证读到的永远是最新值）----
const installHandles = () => {
  window.__qatarDemo = {
    get ready() { return st.ready },
    get lang() { return demo.lang.value },
    get is3d() { return demo.is3d.value },
    get overlay() {
      const counts = demo.overlayCounts.value

      return { heat: counts.heat, disease: counts.disease, facility: counts.facility }
    },
    get heatAlpha() { return demo.heatAlpha.value },
    get roads() { return roads.value.map((r) => ({ ...r })) },
    get selectedRoad() { return st.selectedRoad },
    get selectedSegment() { return st.selectedSegment },
    get segmentDefects() { return demo.leftDefectRows.value.map((d) => ({ ...d })) },
    get segmentDetail() { return st.segmentDetail },
    get defectDetail() { return st.defectDetail },
    get modal() { return st.modal ? { type: st.modal.type, id: st.modal.id } : null },
    get carousel() {
      return { playing: st.carousel.playing, seq: st.carousel.seq, count: st.carousel.count }
    },
    get panels() { return { ...demo.panelCounts.value } },
    // ---- 第二轮追加的字段（名字与规格书 §7 逐字一致）----
    /** 当前左栏标签：'road' | 'disease' | 'facility' */
    get activeTab() { return demo.activeTab.value },
    /** 当前子标签 key：'ai' | 'manual' | 'inventory' | 'status' | 'links'（路网标签下为 ''） */
    get activeSubTab() { return demo.activeSubTab.value },
    /** 六个图层开关的当前状态 */
    get layers() {
      const out = {}

      for (const key of LAYER_KEYS) out[key] = Boolean(layersState[key])

      return out
    },
    /** 顶栏统计条 6 项（值来自 /qa/dashboard.stats） */
    get stats() { return { ...demo.stats.value } },
    /** 人工巡检列表（当前渲染的那一份；含 stake / asset_name / defect_type / severity / lat / lon） */
    get manualRows() { return demo.manualRows.value.map((row) => ({ ...row })) },
    /** 设施类别卡 [{code,name,count,provider}]（随设施子标签：盘点 7 类 / 特殊设施 9 类） */
    get facilityTypes() { return demo.facilityTypes.value.map((row) => ({ ...row })) },
    /** 右栏当前视角：与 activeTab 同值 */
    get rightView() { return demo.rightView.value },
    /** 路网排序键 + 方向 */
    get sorts() { return { road: st.ui.sort, roadDir: st.ui.sortDir } },
    /** ★ 第五轮追加：头部「地图控件」面板是否展开（DOM 上对应 `[data-role="qd-map-panel"]` 是否存在） */
    get mapPanel() { return { open: mapPanelOpen.value } },
    /** 每个图层的**实际要素数**（按开关过滤后推给引擎的那一批；"地图真的变了"可直接比它） */
    get layerCounts() { return { ...layersState.counts } },
    /** 引擎侧设施 3D 模型状态（置灰判定用） */
    get facilityModel() {
      return {
        available: facilityModelState.available,
        on: facilityModelState.on,
        features: facilityModelState.features,
        models: [...facilityModelState.models],
        instances: facilityModelState.instances,
      }
    },
    /** 后端尚未上线的接口（404 只记这里，不算本页失败；见 useQatarDemo.PENDING_APIS） */
    get pendingApis() { return [...st.pendingApis] },
    get ask() { return { open: st.ask.open, examples: demo.askExamples.value.length } },
    get errors() { return [...st.errors] },
    // ---- 第三轮追加的字段（名字与规格书 §5 逐字一致；既有字段一个都没动）----
    /** 设施类别卡 [{code,name,count,provider,unit}]（= 当前渲染的那一份） */
    get facilityCards() { return demo.facilityCards.value.map((row) => ({ ...row })) },
    /** `/qa/facility-metrics` 原样（未点设备时为 null） */
    get facilityMetrics() { return st.facilityMetrics },
    /** 底部横向条形图数据 [{label, value}]（当前口径 + 当前排序） */
    get lcmsBars() { return demo.lcmsBars.value.map((row) => ({ label: row.label, value: row.value })) },
    /** `/qa/lcms-radar` 原样 */
    get lcmsRadar() { return st.lcmsRadar },
    /** 当前上色 / 统计口径 */
    get colorBasisKey() { return demo.colorBasis.key },
    /** 路网色带的档位直方图（当前口径下**已推给地图**的那一批；切口径必变 —— 见 useQatarLayers） */
    get roadTiers() { return { basis: layersState.tierBasis, ...layersState.tiers } },
    /** 引擎自身抛的异常（与本页无关，见 useQatarDemo 里 engineErrors 的说明）；额外字段，不改既有字段名 */
    get engineErrors() { return [...st.engineErrors] },
    /** 真实当前主题（'dark' | 'light'）：取自 ../globe/useTheme 的模块级单例，
     *  **不再硬编码 'light'** —— 顶栏 [data-role="theme-toggle"] 一按这里就跟着变，
     *  验收脚本读该字段才不会拿到假结果（字段名与简报逐字一致，勿改）。 */
    get theme() { return theme.value },
    modalEl: () => qatarDemoApi.modalEl(),
    pick: (x, y) => qatarDemoApi.pick(x, y),
    goto: (lat, lon) => qatarDemoApi.goto(lat, lon),
    camera: () => qatarDemoApi.camera(),
    /** ★第八轮：路灯照明档（'auto' | 'day' | 'night'）与读数 —— 验收脚本要能直接切换与断言
     *  （完整读数（灯数 / 好灯 / 坏灯 / 本次点亮）见 `__qatarLayers.lighting()`）
     *  ⚠️ 走 `demo.*`（= `useQatarDemo()` 的返回值），不是下面那个低层 `qatarDemoApi`。 */
    setLightMode: (mode) => demo.setLightMode(mode),
    get lighting() { return { mode: lightingState.mode, isNight: lightingState.isNight } },
    st: st,
  }
}

const removeHandles = () => {
  if (window.__qatarDemo) delete window.__qatarDemo
}

onMounted(async () => {
  // 主题（暗/浅）：与主屏共用同一份状态单例（../globe/useTheme）。initTheme 幂等
  // （模块内只注册一次系统偏好监听），这里保底再调一次 —— 保证单独进入 /#/screen
  // （GlobeHud 不在屏上）时 <html data-theme> 也已就位，避免首帧跳色。
  initTheme()
  // 首屏对齐一次语言：让问答面板（globe i18n）与本页当前语言一致（详见 syncGlobeLocale）
  syncGlobeLocale()
  installHandles()
  demo.bindCockpitBridge()
  // 第二轮：图层开关要能接管 useCockpit 的叠加层重推（它每次推全量，本侧再过滤一次）
  demo.bindLayerSync()

  const host = mapHost.value

  if (host) {
    // 用 capture=false 的冒泡监听：引擎自己在 canvas 上的拖拽监听不受影响
    host.addEventListener('pointerdown', onPointerDown)
    host.addEventListener('pointerup', onPointerUp)
    // ★2026-09-25：悬停改光标（可点要素提示，见 onPointerMove 的注释）
    host.addEventListener('pointermove', onPointerMove)
    host.addEventListener('pointerleave', onPointerLeave)
  }

  // 第五轮：「地图控件」面板的点外部 / Esc 关闭（document 级，capture 保证先于业务点击判定）
  document.addEventListener('pointerdown', onDocPointerDownCapture, true)
  document.addEventListener('keydown', onDocKeydown)

  await demo.start(host)
})

onBeforeUnmount(() => {
  const host = mapHost.value

  if (host) {
    host.removeEventListener('pointerdown', onPointerDown)
    host.removeEventListener('pointerup', onPointerUp)
    host.removeEventListener('pointermove', onPointerMove)
    host.removeEventListener('pointerleave', onPointerLeave)
  }

  if (hoverFrame) {
    window.cancelAnimationFrame(hoverFrame)
    hoverFrame = 0
  }

  if (hoverTimer) {
    window.clearTimeout(hoverTimer)
    hoverTimer = 0
  }

  document.removeEventListener('pointerdown', onDocPointerDownCapture, true)
  document.removeEventListener('keydown', onDocKeydown)

  removeHandles()
  // stop() 会把 canvas 搬回 GlobeView 的 .globe-canvas-host（必须在 Vue 摘除本组件 DOM 之前）
  demo.stop()
})

// 切语言 → 重取（所有 *_name 都是后端按 lang 解析的；重取后页面不留旧语言文本）
watch(() => demo.lang.value, () => reloadForLang())

// 切语言 → 同步 globe i18n（问答面板文案随之切换；取舍见 syncGlobeLocale 的注释）
watch(() => demo.lang.value, () => syncGlobeLocale())

// ===========================================================================
// 左栏列表 ↔ 地图联动（口径与主屏 /#/globe 的列表卡一致；视觉仍是卡塔尔自己的浅色玻璃风）
// ---------------------------------------------------------------------------
// · 列表 → 地图：点行仍走**既有**的 demo.selectRoad / demo.openDefectModal（不改数据流），
//   行立即进入选中态（CSS 0.22s 过渡）并平滑滚入视野（block:'nearest'，只滚列表容器）。
// · 地图 → 列表：地图拾取 → useQatarDemo 写选中状态 → 下面的 watcher 把目标行
//   平滑滚入视野 + 放**一次** 0.78s 的「注意」呼吸动效（跑完自动摘 class，不循环）。
// · 选中项不在**当前已渲染的行**里 → 卡头下方给出可见提示（词条 qd.select.notInList，三语）。
// · 无障碍：要求 prefers-reduced-motion: reduce 时不平滑滚动、不放动效；
//   静态选中态（强调条 + 内描边 + 加粗 + 主题选中底）不受影响，可辨识度不依赖动画。
// ===========================================================================
const hudRoot = ref(null)

/** 系统是否要求「减少动效」（与 QdAnalysis / QdSegmentPanels / QdStakeChart 同一判定） */
const motionReduced = () => typeof window !== 'undefined'
  && typeof window.matchMedia === 'function'
  && window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** 属性选择器取值转义：路名 / risk_id 里可能带引号或反斜杠（与主屏 rowElement 同口径） */
const attrSafe = (value) => String(value ?? '').replace(/["\\]/g, '')

/** 行选择器：只认本组件根节点内、且带 data-role 的那些行（不误伤弹框里的同名元素） */
const roadSelector = (name) => `[data-role="qd-road-row"][data-road="${attrSafe(name)}"]`
const defectSelector = (id) => `[data-role="qd-defect-row"][data-risk-id="${attrSafe(id)}"]`
/** ★ 第四轮：设备行的选择器（地图点设施点 / 点行 → 滚入视野） */
const facilitySelector = (code) => `[data-role="qd-facility-row"][data-device-code="${attrSafe(code)}"]`

/**
 * 「注意」动效的当前目标：'road:<路名>' | 'defect:<risk_id>'，空串 = 没有动效。
 * 780ms 与样式里 @keyframes qd-row-notice 的时长逐字一致（结束时正好回到常态选中态）。
 */
const attentionKey = ref('')
let attentionTimer = null

const isAttention = (type, id) => attentionKey.value !== '' && attentionKey.value === `${type}:${id}`

/**
 * 「本次变化来自列表点击」的标记：Vue 的 watcher 是异步（pre-flush）跑的，
 * 点行时先打上标记，watcher 命中它就**不放**注意动效（用户本来就在看这一行）。
 * 清标记的定时器排在下一个宏任务 ⇒ 一定晚于 watcher 的微任务，不会被提前清掉。
 */
let localPickKey = ''

const markLocalPick = (key) => {
  localPickKey = key
  window.setTimeout(() => { if (localPickKey === key) localPickKey = '' }, 0)
}

/** 把行平滑滚入视野，并按需放一次「注意」动效；目标行不在当前 DOM 里时返回 false */
const revealRow = (selector, key, withAttention) => {
  const el = hudRoot.value ? hudRoot.value.querySelector(selector) : null

  if (!el) return false

  // block:'nearest'：已可见时不动；需要滚也只滚最近的滚动容器
  // （.qd-road-list / .qd-defect-list），不带动整页
  el.scrollIntoView({ block: 'nearest', behavior: motionReduced() ? 'auto' : 'smooth' })

  if (!withAttention || motionReduced()) return true

  attentionKey.value = key

  if (attentionTimer) window.clearTimeout(attentionTimer)

  attentionTimer = window.setTimeout(() => {
    attentionKey.value = ''
    attentionTimer = null
  }, 780)

  return true
}

/**
 * 当前地图选中路段所属的规范路名（`demo.segments` 是只读投影，拿不到时退回段详情）。
 * ★ 为什么要这一段：地图色带的 featureId 就是 segment_code（见 useQatarDemo.handleFeaturePick），
 *   所以「地图点色带」只改 `st.selectedSegment`、**不动** `st.selectedRoad` ——
 *   路网列表要跟着地图走，就得在这里把"段"翻成"路名"（**只读**，不写回数据层）。
 */
const segmentRoadName = computed(() => {
  const code = String(st.selectedSegment || '')

  if (!code) return ''

  const hit = (demo.segments.value || []).find((row) => String(row.segment_code) === code)

  return String(hit?.road_name || st.segmentDetail?.segment?.road_name || '')
})

/**
 * 本组件刚点过的路名：只用来兜住一个边界 —— 这条路没有路段时 `selectRoad` 会把
 * `selectSegment('')` 传进去，而后者对空串**直接 return**，于是 `st.selectedSegment`
 * 仍是上一条路的值；有了它，"刚点的行"依然一定是选中行。
 */
const pickedRoad = ref('')

/** 当前路段的「路名 + 桩号区间」标签（★ 第五轮起只作为数据标签用在左栏 ③ 的上下文里；
 *  原来它还当"病害列表 · 当前路段 X"的表头用 —— 那个表头已按设计定稿 §2
 *  换成"该路上的病害点"口径，见 `roadDefectsTitle`）。 */
const segmentLabel = computed(() => {
  const seg = segment.value

  return seg ? `${seg.road_name} ${seg.stake_start}~${seg.stake_end}` : ''
})

/** 路网列表的「有效选中路名」：地图选中的段所属路 > 刚点过的行 > st.selectedRoad */
const selectedRoadKey = computed(() => segmentRoadName.value || pickedRoad.value || String(st.selectedRoad || ''))

/** 当前选中的病害 risk_id（地图点病害点 / 点行 / 切路段都会写它；空串 = 没有选中） */
const selectedDefectKey = computed(() => String(st.activeDefectRiskId || ''))

/** 路网卡：选中的路不在**当前已渲染的行**里（被搜索过滤掉等）→ 给提示，不静默 */
const roadNotInList = computed(() => {
  const key = selectedRoadKey.value

  if (!key) return false
  if (st.loading.roads) return false // 加载中不判定，避免误报
  if (!roadRows.value.length) return false // 列表空 / 未就绪时不说"不在列表内"

  return !roadRows.value.some((row) => String(row.road_name) === key)
})

/**
 * 左栏"病害卡"当前渲染的行：只有「路网」标签下的段病害列表、
 * 以及「病害 / AI」子标签的全量列表才认 risk_id（人工巡检按 object_id 走，另一套）。
 */
const visibleDefectRows = computed(() => {
  if (ui.value.tab === 'road') return defectRows.value
  if (ui.value.tab === 'disease' && ui.value.sub.disease === 'ai') return aiRows.value

  return []
})

/** 病害卡：选中的病害不在当前渲染的行里 → 给提示（口径同主屏 DiseaseListCard.showNotInList） */
const defectNotInList = computed(() => {
  const id = selectedDefectKey.value

  if (!id) return false
  if (ui.value.tab === 'road' && st.loading.segmentDetail) return false // 加载中不判定

  const rows = visibleDefectRows.value

  if (!rows.length) return false

  return !rows.some((row) => String(row.risk_id) === id)
})

/** 提示里的"当前选中"标签：全取后端已有字段（id · 桩号 · 病名），不编造值 */
const selectedDefectLabel = computed(() => {
  const id = selectedDefectKey.value

  if (!id) return ''

  const row = aiRows.value.find((r) => String(r.risk_id) === id)
    || defectRows.value.find((r) => String(r.risk_id) === id)
    || null
  // `/qa/defect-detail` 的病害本体在 `.defect` 下（与 QdRightPanel / QdDefectModal 同一口径）
  const detail = st.defectDetail?.defect || null
  const parts = [id]
  const stake = row?.stake || detail?.stake
  const name = row?.disease_name || detail?.disease_name

  if (stake) parts.push(String(stake))
  if (name) parts.push(String(name))

  return parts.join(' · ')
})

/** 路网提示的标签：优先用列表里的显示名（display_name），拿不到再用规范路名 */
const selectedRoadLabel = computed(() => {
  const key = selectedRoadKey.value

  if (!key) return ''

  const hit = (demo.roads.value || []).find((row) => String(row.road_name) === key)

  return String(hit?.display_name || key)
})

/** 点路网行：沿用既有 demo.selectRoad（数据流不变）+ 立即滚入视野（不放动效） */
const onRoadRowClick = (row) => {
  const name = String(row?.road_name || '')

  if (!name) return

  pickedRoad.value = name
  markLocalPick(`road:${name}`)
  revealRow(roadSelector(name), `road:${name}`, false)
  demo.selectRoad(name)
}

/** 点病害行：沿用既有 demo.openDefectModal（数据流不变）+ 立即滚入视野（不放动效）
 *  ★ 第四轮：行上同时挂 `@dblclick` 同一处理 —— 设计定稿 §6「列表 → 弹窗」允许
 *    "行内详情按钮（或**双击行**）"，而三栏的行本身就是 `<button>`（不能再套 button），
 *    所以统一用双击作为"打开详情弹框"的入口。单击与双击都开同一个居中弹框。 */
const onDefectRowClick = (riskId) => {
  const id = String(riskId || '')

  if (!id) return

  markLocalPick(`defect:${id}`)
  revealRow(defectSelector(id), `defect:${id}`, false)
  demo.openDefectModal(id)
}

/** 双击路网行 → 该路病害最多那一段的**居中路段弹框**（列表 → 弹窗，§6） */
const onRoadRowOpen = (row) => {
  if (!row?.road_name) return

  // 与单击同一条数据流（选中 + 相机飞过去），再开弹框
  onRoadRowClick(row)
  demo.openSegmentModalForRoad(row.road_name)
}

/** 点设施行 → 选中该设备（取 `/qa/facility-metrics` 详情）+ 相机飞过去（§6 列表 → 地图） */
const onFacilityRowClick = (row) => {
  const code = String(row?.device_code || '')

  if (!code) return

  markLocalPick(`facility:${code}`)
  demo.selectDevice(code, { withMetrics: true })
}

/** 双击设施行 → 居中「设施详情」弹框（列表 → 弹窗，§6） */
const onFacilityRowOpen = async (row) => {
  const code = String(row?.device_code || '')

  if (!code) return

  markLocalPick(`facility:${code}`)
  await demo.selectDevice(code, { withMetrics: true })
  demo.openFacilityModal(code)
}

// 地图（或任何其它路径）改了选中的路 → 目标行平滑滚入视野 + 一次「注意」动效
watch(selectedRoadKey, async (key) => {
  if (!key) return

  await nextTick()
  revealRow(roadSelector(key), `road:${key}`, localPickKey !== `road:${key}`)
})

// 地图点了病害点 / 选中的病害变了 → 同理；换路段时 useQatarDemo 会把它清成空串，这里直接跳过
watch(selectedDefectKey, async (id) => {
  if (!id) {
    attentionKey.value = ''

    return
  }

  await nextTick()
  revealRow(defectSelector(id), `defect:${id}`, localPickKey !== `defect:${id}`)
})

/**
 * 列表「后到」时补一次定位：地图拾取可能发生在列表还在加载（或搜索/切标签重建列表）时，
 * 那一刻选中态早就写好了、上面的 watcher 不会再触发 —— 这里按行数变化补一次**静默滚动**
 * （只滚入视野，不再放动效，避免同一行反复闪；与主屏 DiseaseListCard 同口径）。
 */
watch([() => roadRows.value.length, () => visibleDefectRows.value.length,
  () => facilityRows.value.length], async () => {
  await nextTick()

  const roadKey = selectedRoadKey.value

  if (roadKey) revealRow(roadSelector(roadKey), `road:${roadKey}`, false)

  const defectKey = selectedDefectKey.value

  if (defectKey) revealRow(defectSelector(defectKey), `defect:${defectKey}`, false)

  const deviceKey = String(st.selectedDevice || '')

  if (deviceKey) revealRow(facilitySelector(deviceKey), `facility:${deviceKey}`, false)
})

/**
 * ★ 第四轮「地图 → 列表」（设施）：点了地图上的设施点（或任意要素）后，
 * `st.selectedDevice` 变化 → 设备行平滑滚入视野 + 一次「注意」动效。
 * 与前两条（路网 / 病害）同一套实现，只是多了一路"设施"。
 */
watch(() => String(st.selectedDevice || ''), async (code) => {
  if (!code) return

  await nextTick()
  revealRow(facilitySelector(code), `facility:${code}`, localPickKey !== `facility:${code}`)
})

onBeforeUnmount(() => {
  if (attentionTimer) window.clearTimeout(attentionTimer)

  attentionTimer = null
  attentionKey.value = ''
})
</script>

<template>
  <!-- ref="hudRoot"：左栏行联动的查询根（只看本组件内部的行，不误伤弹框里的同名元素） -->
  <div ref="hudRoot" class="qd-root" :dir="isAr ? 'rtl' : 'ltr'" :data-lang="demo.lang.value">
    <!-- ① 地图宿主：引擎 #canvas 的宿主（全视口，尺寸与引擎渲染口径一致，见文件头注释） -->
    <div ref="mapHost" class="qd-map" data-role="qd-map"></div>

    <!-- 数据加载提示（引擎/租户数据未就绪时；pointer-events:none，不挡地图）
         2026-09 起改成**隐形式**：从"屏幕正中一块白胶囊"移到地图区下缘的小胶囊
         （24px 高、11.5px 小字、半透明玻璃底、无阴影，见下面 .qd-map-boot 的样式）。
         `v-if="!st.ready"` 的时机逻辑与 aria-hidden 口径都没动。 -->
    <div
      v-if="!st.ready"
      class="qd-map-boot"
      data-role="qd-map-boot"
      :data-state="st.bootPhase === 'error' ? 'error' : 'loading'"
      aria-hidden="true"
    >
      <span>{{ st.bootPhase === 'error' ? t('qd.dataNotReady') : t('qd.dataLoading') }}</span>
    </div>

    <!-- ② 五区浮层 -->
    <div class="qd-overlay">
      <!-- 顶栏（★ 第五轮：**压到 42px 的单行**——品牌 | KPI×6 | 全局控件。
           原第二行（图层条 + 上色口径 + 底图）整行删除，收进「地图控件」按钮的弹出面板，
           这就是设计定稿 §4 说的"省一半高度"的来源）。 -->
      <header class="qd-topbar" data-role="qd-topbar">
        <div class="qd-topbar-row is-main">
          <div class="qd-brand">
            <span class="qd-brand-icon" aria-hidden="true">🗺</span>
            <h1>{{ t('qd.title') }}</h1>
            <span class="qd-brand-meta mono">qa-demo</span>
            <span class="qd-brand-sep" aria-hidden="true"></span>
            <span class="qd-brand-meta">
              <em>{{ t('qd.dataAt') }}</em>
              <b class="mono">{{ dataTime }}</b>
            </span>
          </div>

          <!-- KPI 带：6 项等宽，竖分隔线，占满中间空白（第五轮：值 16→13px、标签 9px） -->
          <div class="qd-stats">
            <span
              v-for="key in STAT_KEYS"
              :key="key"
              class="qd-stat"
              data-role="qd-stat"
              :data-key="key"
            >
              <em>{{ t(`qd.stat.${key}`) }}</em>
              <b class="mono">{{ statValue(key) }}</b>
            </span>
          </div>

          <div class="qd-topbar-right">
            <!-- ★ 第五轮（§4）：「地图控件」= 一个按钮 + 弹出面板。
                 原第二行那三件东西（6 个图层开关 / 上色口径 / 底图）全部收进面板，
                 三个既有锚点原样保留在面板内 ⇒ 验收脚本的选择器不用改。 -->
            <span ref="mapPanelRoot" class="qd-map-ctrl">
              <button
                type="button"
                class="qd-chip qd-map-controls"
                data-role="qd-map-controls"
                :data-open="mapPanelOpen ? '1' : '0'"
                :aria-expanded="mapPanelOpen ? 'true' : 'false'"
                :title="t('qd.ctrl.mapControls')"
                @click="toggleMapPanel"
              >
                <span class="qd-map-controls-icon" aria-hidden="true">🗺</span>
                <span class="qd-map-controls-text">{{ t('qd.ctrl.mapControls') }}</span>
                <i class="qd-map-controls-caret" aria-hidden="true">{{ mapPanelOpen ? '▴' : '▾' }}</i>
              </button>

              <div
                v-if="mapPanelOpen"
                class="qd-map-panel"
                data-role="qd-map-panel"
                role="dialog"
                :data-open="mapPanelOpen ? '1' : '0'"
                :aria-label="t('qd.ctrl.mapPanelAria')"
              >
                <div class="qd-map-panel-block">
                  <span class="qd-map-panel-label">{{ t('qd.layer.title') }}</span>
                  <span class="qd-layers" role="group" :aria-label="t('qd.layer.title')">
                    <button
                      v-for="key in LAYER_KEYS"
                      :key="key"
                      type="button"
                      class="qd-chip qd-layer-btn"
                      :class="{ 'is-active': layersState[key] }"
                      data-role="qd-layer-toggle"
                      :data-layer="key"
                      :aria-pressed="layersState[key] ? 'true' : 'false'"
                      @click="demo.toggleLayer(key)"
                    >{{ t(`qd.layer.${key}`) }}</button>
                  </span>
                </div>

                <div class="qd-map-panel-block is-row">
                  <!-- ★ 上色口径（el-select）：与底部面板右上角那枚共用同一份状态，
                       锚点 `qd-color-by` + `colorBasisKey` 句柄都保留 -->
                  <QdColorBasis
                    class="qd-basis is-panel"
                    label-key="qd.ctrl.colorBy"
                    data-role="qd-color-by"
                  />

                  <!-- 底图：引擎贴图源不可切换 ⇒ 只显示当前值、不弹选项（规格书 §3.3） -->
                  <button
                    type="button"
                    class="qd-chip qd-select is-fixed"
                    data-role="qd-basemap"
                    :title="t('qd.ctrl.basemapTitle')"
                    disabled
                  >Stadia Outdoors</button>
                </div>

                <!-- ★第八轮：**路灯照明**（用户要求「白天不亮灯、晚上亮灯、坏的路灯不亮」）。
                     `auto` = 跟着**引擎发布的光照状态**（`sunHeight`，见 useQatarLayers.computeIsNight）；
                     白天/夜间是给演示现场用的手动档（评审时不必等到天黑也能看到亮灯效果）。
                     ★第九轮（用户：「路灯照明那个控件样式优化一下」）：
                       三档从"三枚独立 chip"改成**一个紧凑分段控件**（与顶栏 2D/3D 同一形制：
                       底槽 + 浮起的小块），"当前状态"缩成**一个状态点 + 两个字的轻提示**
                       （原来那枚和 chip 同级的孤立状态字已被撤掉）。
                       验收锚点一个没动：`data-role="qd-light-toggle"` + `data-light`、
                       `data-role="qd-light-state"` + `data-night`。 -->
                <div class="qd-map-panel-block is-row qd-light-row">
                  <span class="qd-map-panel-label">{{ t('qd.light.title') }}</span>
                  <span class="qd-light-seg" role="group" :aria-label="t('qd.light.title')">
                    <button
                      v-for="mode in LIGHT_MODES"
                      :key="mode"
                      type="button"
                      class="qd-light-seg-btn"
                      :class="{ 'is-active': lightingState.mode === mode }"
                      data-role="qd-light-toggle"
                      :data-light="mode"
                      :aria-pressed="lightingState.mode === mode ? 'true' : 'false'"
                      @click="demo.setLightMode(mode)"
                    >{{ t(`qd.light.${mode}`) }}</button>
                  </span>
                  <!-- 现在到底按白天还是晚上处理：`auto` 档下跟着引擎走，这里给个明示 -->
                  <span
                    class="qd-light-state"
                    data-role="qd-light-state"
                    :data-night="lightingState.isNight ? '1' : '0'"
                    :title="t('qd.light.title')"
                  >
                    <i class="qd-light-dot" aria-hidden="true"></i>
                    <span class="qd-light-state-text">{{ lightingState.isNight ? t('qd.light.night') : t('qd.light.day') }}</span>
                  </span>
                </div>
              </div>
            </span>

            <span class="qd-lang" role="group" :aria-label="t('qd.lang.aria')" data-role="qd-lang">
              <button
                v-for="item in LANGS"
                :key="item.key"
                type="button"
                class="qd-lang-btn"
                :class="{ 'is-active': demo.lang.value === item.key }"
                :data-locale="item.key"
                @click="demo.setLang(item.key)"
              >{{ item.label }}</button>
            </span>

            <span
              class="qd-view-toggle"
              role="group"
              :aria-label="t('qd.view.aria')"
              data-role="qd-view-toggle"
              :data-mode="demo.is3d.value ? '3d' : '2d'"
              @click="toggleViewContainer"
            >
              <button
                type="button"
                class="qd-view-btn"
                data-mode="3d"
                :class="{ 'is-active': demo.is3d.value }"
                :title="t('qd.view.3dTitle')"
                @click="setMode('3d')"
              >{{ t('qd.view.3d') }}</button>
              <button
                type="button"
                class="qd-view-btn"
                data-mode="2d"
                :class="{ 'is-active': !demo.is3d.value }"
                :title="t('qd.view.2dTitle')"
                @click="setMode('2d')"
              >{{ t('qd.view.2d') }}</button>
            </span>

            <!-- 设施模型：引擎侧 GLB 实例（FacilityInstances）。拿不到模型资源时置灰禁用 -->
            <button
              type="button"
              class="qd-mini-btn"
              data-role="qd-facility-model"
              :class="{ 'is-active': facilityModelState.on }"
              :disabled="!facilityModelState.available"
              :title="facilityModelState.available ? t('qd.ctrl.facilityModel') : t('qd.ctrl.facilityModelOff')"
              @click="onFacilityModel"
            >{{ t('qd.ctrl.facilityModel') }}</button>

            <!-- 重置视角：相机回到卡塔尔路网初始框选（8 条路质心均值，/qa/road-list）
                 `is-primary` = 全屏**唯一的主操作**（实心强调色）：一屏只有一个实心按钮，
                 其余控件都是描边+浮起，层级才立得住（见 .qd-root 里的 --qd-ctl-* 口径）。 -->
            <button
              type="button"
              class="qd-mini-btn is-primary"
              data-role="qd-reset-view"
              :title="t('qd.ctrl.resetViewTitle')"
              @click="onResetView"
            >{{ t('qd.ctrl.resetView') }}</button>

            <!-- 后台管理入口（本轮新增）：跳管理后台首屏 `/chat`；
                 与「重置视角」同族控件（同高同圆角同描边），只是语义上不是主操作，故不加 is-primary -->
            <button
              type="button"
              class="qd-mini-btn"
              data-role="qd-admin-entry"
              :title="t('qd.ctrl.adminTitle')"
              @click="goAdmin"
            >{{ t('qd.ctrl.admin') }}</button>

            <!-- 主题切换（暗 / 浅）：**直接复用主屏 /#/globe 的现成组件**（状态单例 ./globe/useTheme）。
                 它自己 onMounted 里会调一次幂等的 initTheme()，这里再在 onMounted 保底调一次；
                 按钮样式走 --hud-* 变量，本页没有 .globe-hud 祖先 → 取组件内置的浅色兜底值，
                 正好和卡塔尔这套"白卡 + 深蓝字"的浅色玻璃风一致。 -->
            <ThemeToggle />
          </div>
        </div>
      </header>

      <!-- ====================================================================
           ★ 中间列容器（第五轮新增，设计定稿 §1）
           --------------------------------------------------------------------
           为什么需要它：本轮桩号曲线从"横跨整页的第三行"改成**浮在中间列底部**，
           而"中间列"在栅格上本来是一个**没有内容的列**（地图是铺满视口的独立层）。
           所以给中间列一个定位容器（模板里它包着底部面板，见文件下方 `.qd-bottom`）：
             · 它只负责"给出中间列这块矩形"（宽度 = 1fr，格线由 grid 决定）；
             · 自身 `pointer-events: none`、无背景 ⇒ 地图的拖拽/拾取完全不受影响；
             · `.qd-bottom` 在里面 `position:absolute; left:0; right:0; bottom:0`
               ⇒ 曲线的左右边界**就是**中间列的左右边界（验收 §7-1 的口径：
               `.qd-bottom.left ≥ 左栏右边界`、`.qd-bottom.right ≤ 右栏左边界`）。
           ==================================================================== -->
      <!-- ====================================================================
           左栏（★ 第四轮统一骨架 —— 三个标签共用，**列表永远可见**；第五轮加第三段）

           设计定稿 §2 的硬性 CSS 口径（现在就是这里坏的）：
             .qd-left            { display:flex; flex-direction:column; min-height:0 }
             .qd-left > .qd-filters        { flex:0 0 auto; max-height:108px; overflow:auto }
             .qd-left > .qd-list-primary   { flex:1 1 0; min-height:0; overflow:auto }
             .qd-left > .qd-list-secondary { flex:0 0 auto; max-height:40%; overflow:auto }
           所以 **三个区都必须是 `.qd-left` 的直接子节点**（Vue 的 `<template>`
           不产生 DOM 节点，所以下面用 `<template v-if>` 分标签渲染它们）。
           用户投诉的"选了上面的筛选，下面的表格压根看不见"，根因就是原来
           "卡片 + 列表"竖向堆叠、列表没有 `flex:1 1 0; overflow:auto`，被挤出视口。
           ==================================================================== -->
      <aside class="qd-left" data-role="qd-left">
        <div class="qd-tabs" role="tablist">
          <button
            v-for="key in TABS"
            :key="key"
            type="button"
            class="qd-tab-btn"
            :class="{ 'is-active': ui.tab === key }"
            role="tab"
            :aria-selected="ui.tab === key ? 'true' : 'false'"
            data-role="qd-tab"
            :data-tab="key"
            @click="demo.setTab(key)"
          >{{ t(`qd.tab.${key}`) }}</button>
        </div>

        <!-- ① 路网功能：筛选 = 搜索 + 排序 chips；列表 = 8 条路 + 该路段病害 -->
        <template v-if="ui.tab === 'road'">
          <div
            class="qd-filter-zone qd-zone"
            data-role="qd-filter-zone"
            data-scope="road"
            data-zone="filter"
            :data-collapsed="zoneOpen.filter ? '0' : '1'"
          >
            <div class="qd-zone-head">
              <span class="qd-zone-title">{{ t('qd.zone.filters') }}</span>
              <button
                type="button"
                class="qd-card-toggle"
                data-role="qd-zone-toggle"
                data-zone="filter"
                :data-collapsed="zoneOpen.filter ? '0' : '1'"
                :aria-expanded="zoneOpen.filter ? 'true' : 'false'"
                :title="zoneOpen.filter ? t('qd.card.collapse') : t('qd.card.expand')"
                @click="toggleZone('filter')"
              ><i aria-hidden="true"></i></button>
            </div>
            <div class="qd-zone-body">
              <input
              class="qd-input"
              type="search"
              data-role="qd-search"
              data-scope="road"
              :placeholder="t('qd.search.road')"
              :value="ui.search.road"
              @input="demo.setSearch('road', $event.target.value)"
            />

            <div class="qd-sort-bar">
              <button
                v-for="key in SORT_KEYS"
                :key="key"
                type="button"
                class="qd-chip qd-sort-chip"
                :class="{ 'is-active': ui.sort === key }"
                data-role="qd-sort"
                :data-sort="key"
                @click="demo.toggleSort(key)"
              >{{ t(`qd.color.${key}`) }}<i v-if="ui.sort === key">{{ ui.sortDir === 'desc' ? '↓' : '↑' }}</i></button>
            </div>
            </div>
          </div>

          <!-- ② 主列表（flex:1，永远吃掉剩余高度并自己滚）：8 条路 / 下钻时 1020 段 -->
          <div
            class="qd-list-zone qd-list-primary qd-zone"
            data-role="qd-list-zone"
            data-scope="road"
            data-zone="primary"
            :data-collapsed="zoneOpen.primary ? '0' : '1'"
          >
            <div class="qd-list-head is-group">
              <span>{{ t('qd.left.roads') }}</span>
              <span>{{ t('qd.left.roadsSub', { n: roadRows.length }) }}</span>
              <button
                type="button"
                class="qd-card-toggle"
                data-role="qd-zone-toggle"
                data-zone="primary"
                :data-collapsed="zoneOpen.primary ? '0' : '1'"
                :aria-expanded="zoneOpen.primary ? 'true' : 'false'"
                :title="zoneOpen.primary ? t('qd.card.collapse') : t('qd.card.expand')"
                @click="toggleZone('primary')"
              ><i aria-hidden="true"></i></button>
            </div>
            <div class="qd-zone-body">

            <!-- ★ 选中的路不在当前列表里（被搜索过滤掉等）：紧贴列表上方给一条可见提示，
                 不静默（文案口径与主屏列表卡一致，词条 qd.select.notInList 三语都有） -->
            <p
              v-if="roadNotInList"
              class="qd-sel-hint"
              data-role="qd-road-not-in-list"
              :data-selected-road="selectedRoadKey"
              :title="t('qd.select.notInList', { label: selectedRoadLabel })"
            >
              <span class="qd-sel-hint-icon" aria-hidden="true">!</span>
              <span class="qd-sel-hint-text">{{ t('qd.select.notInList', { label: selectedRoadLabel }) }}</span>
            </p>

            <button
              v-for="row in roadRows"
              :key="row.road_name"
              type="button"
              class="qd-road-row"
              :class="{
                'is-active': selectedRoadKey === String(row.road_name),
                'is-attention': isAttention('road', row.road_name),
              }"
              data-role="qd-road-row"
              :data-road="row.road_name"
              :data-selected="selectedRoadKey === String(row.road_name) ? 'true' : 'false'"
              @click="onRoadRowClick(row)"
              @dblclick="onRoadRowOpen(row)"
            >
              <span class="qd-road-line">
                <span class="qd-road-name">{{ row.display_name }}</span>
                <span class="qd-road-badges">
                  <span class="qd-score-badge" :data-tier="tierOf(row, 'score_final')">{{ t('qd.badge.final', { v: fmtNum(row.score_final) }) }}</span>
                  <span class="qd-score-badge is-pci" :data-tier="tierOf(row, 'pci')">{{ t('qd.badge.pci', { v: fmtNum(row.pci) }) }}</span>
                </span>
              </span>
              <span class="qd-road-metrics">
                {{ t('qd.road.meta', {
                  seg: row.segment_count,
                  len: fmtNum(row.length_km),
                  def: row.defect_count,
                  man: manualCountLabel(row),
                }) }}
              </span>
            </button>
            <p v-if="!roadRows.length" class="qd-empty">{{ st.loading.roads ? t('qd.common.loading') : t('qd.common.empty') }}</p>
            </div>
          </div>

          <!-- ================================================================
               ③ 次列表（★ 第五轮新增，设计定稿 §2）：**该路上的病害点列表**
               用户第 2 条要求的层级就是这一层："点上面的路段 → 下面出这条路上的病害点"。
               口径：`max-height: 40%`、`flex: 0 0 auto`（筛多少都不挤压上面的路段列表），
                    表头一行可折叠（`data-collapsed` / `aria-expanded` 暴露状态）。
               ================================================================ -->
          <div
            class="qd-list-secondary qd-zone"
            data-role="qd-list-secondary"
            data-scope="road"
            data-zone="secondary"
            :data-collapsed="roadDefectsOpen ? '0' : '1'"
          >
            <button
              type="button"
              class="qd-list-secondary-head"
              data-role="qd-list-secondary-toggle"
              :data-collapsed="roadDefectsOpen ? '0' : '1'"
              :aria-expanded="roadDefectsOpen ? 'true' : 'false'"
              @click="roadDefectsOpen = !roadDefectsOpen"
            >
              <span class="qd-list-secondary-title">{{ roadDefectsTitle }}</span>
              <span v-if="selectedRoadKey" class="qd-list-secondary-count mono">
                · {{ t('qd.left.defectTotal', { n: demo.defectRowTotal.value }) }}
              </span>
              <i class="qd-list-secondary-caret" aria-hidden="true"></i>
            </button>

            <div v-show="roadDefectsOpen" class="qd-list-secondary-body">
              <!-- 默认态（还没选路段）：给出可见的下一步，而不是一片空白 -->
              <p v-if="!selectedRoadKey" class="qd-empty" data-role="qd-road-defects-empty">
                {{ t('qd.left.pickRoad') }}
              </p>

              <template v-else>
                <!-- ★ 地图上点的病害不在"本路段病害"列表里（多半是别的路段/被搜索过滤掉）：
                     与路网卡同一条提示，锚点 qd-defect-not-in-list -->
                <p
                  v-if="defectNotInList"
                  class="qd-sel-hint"
                  data-role="qd-defect-not-in-list"
                  :data-selected-id="selectedDefectKey"
                  :title="t('qd.select.notInList', { label: selectedDefectLabel })"
                >
                  <span class="qd-sel-hint-icon" aria-hidden="true">!</span>
                  <span class="qd-sel-hint-text">{{ t('qd.select.notInList', { label: selectedDefectLabel }) }}</span>
                </p>

                <button
                  v-for="row in defectRows"
                  :key="row.risk_id"
                  type="button"
                  class="qd-defect-row"
                  :class="{
                    'is-active': selectedDefectKey === String(row.risk_id),
                    'is-attention': isAttention('defect', row.risk_id),
                  }"
                  data-role="qd-defect-row"
                  :data-risk-id="row.risk_id"
                  :data-selected="selectedDefectKey === String(row.risk_id) ? 'true' : 'false'"
                  @click="onDefectRowClick(row.risk_id)"
                  @dblclick="onDefectRowClick(row.risk_id)"
                >
                  <span class="qd-defect-line">
                    <span class="qd-defect-stake mono">{{ row.stake }}</span>
                    <span class="qd-defect-name">{{ row.disease_name }}</span>
                    <i class="qd-sev-dot" :data-severity="row.severity" />
                  </span>
                  <span class="qd-defect-line is-meta">
                    <span class="qd-badge" :data-severity="row.severity">{{ row.severity_name || t('qd.common.na') }}</span>
                    <span class="qd-badge is-status" :data-status="row.status">{{ row.status_name }}</span>
                    <span class="qd-defect-road">{{ row.road_name }}</span>
                  </span>
                </button>
                <p v-if="!defectRows.length" class="qd-empty">{{ st.loading.segmentDetail ? t('qd.common.loading') : t('qd.common.empty') }}</p>
                <!-- ★ 只留结果数据：这里原先两行说明性文案（"兜底口径" / "仅列前 N 条"）已删除，
                     只保留"共 N 个病害"这一条计数（列表被截断时用它交代总数）。 -->
                <p v-else class="qd-count">{{ t('qd.left.defectTotal', { n: demo.defectRowTotal.value }) }}</p>
              </template>
            </div>
          </div>
        </template>

        <!-- ② 病害功能：子标签（AI / 人工巡检）→ 搜索 → 列表 -->
        <template v-else-if="ui.tab === 'disease'">
          <div class="qd-subtabs">
            <button
              v-for="key in DISEASE_SUBS"
              :key="key"
              type="button"
              class="qd-chip qd-subtab-btn"
              :class="{ 'is-active': ui.sub.disease === key }"
              data-role="qd-subtab"
              :data-subtab="key"
              @click="demo.setSubTab(key)"
            >{{ t(`qd.subtab.${key}`) }}</button>
          </div>

          <div
            class="qd-filter-zone qd-zone"
            data-role="qd-filter-zone"
            data-scope="disease"
            data-zone="filter"
            :data-collapsed="zoneOpen.filter ? '0' : '1'"
          >
            <div class="qd-zone-head">
              <span class="qd-zone-title">{{ t('qd.zone.filters') }}</span>
              <button
                type="button"
                class="qd-card-toggle"
                data-role="qd-zone-toggle"
                data-zone="filter"
                :data-collapsed="zoneOpen.filter ? '0' : '1'"
                :aria-expanded="zoneOpen.filter ? 'true' : 'false'"
                :title="zoneOpen.filter ? t('qd.card.collapse') : t('qd.card.expand')"
                @click="toggleZone('filter')"
              ><i aria-hidden="true"></i></button>
            </div>
            <div class="qd-zone-body">
              <input
              v-if="ui.sub.disease === 'ai'"
              class="qd-input"
              type="search"
              data-role="qd-search"
              data-scope="disease"
              :placeholder="t('qd.search.disease')"
              :value="ui.search.disease"
              @input="demo.setSearch('disease', $event.target.value)"
            />
            <input
              v-else
              class="qd-input"
              type="search"
              data-role="qd-search"
              data-scope="manual"
              :placeholder="t('qd.search.manual')"
              :value="ui.search.manual"
              @input="demo.setSearch('manual', $event.target.value)"
            />

            <!-- ★ 第五轮（§2）：类型 / 严重度筛选 chips（与路网标签的排序 chips 同一套
                 类名 `qd-chip qd-sort-chip`、同一套尺寸与令牌；再点一次 = 取消）。
                 锚点：`qd-disease-filter`（整组）/ `qd-disease-severity` / `qd-disease-type`。 -->
            <div
              class="qd-chip-bar"
              data-role="qd-disease-filter"
              :data-severity="disSev"
              :data-type="disType"
            >
              <button
                type="button"
                class="qd-chip qd-sort-chip"
                :class="{ 'is-active': disSev === '' }"
                data-role="qd-disease-severity"
                data-severity=""
                @click="disSev = ''"
              >{{ t('qd.filter.allSeverity') }}</button>
              <button
                v-for="key in SEVERITY_OPTS"
                :key="key"
                type="button"
                class="qd-chip qd-sort-chip"
                :class="{ 'is-active': disSev === key }"
                data-role="qd-disease-severity"
                :data-severity="key"
                @click="toggleSeverity(key)"
              >{{ sevLabelOf(key) }}</button>

              <!-- 病种 chips 只在 AI 子标签下给（人工巡检的"类型"是资产缺陷类型，不是病种） -->
              <template v-if="ui.sub.disease === 'ai'">
                <button
                  type="button"
                  class="qd-chip qd-sort-chip"
                  :class="{ 'is-active': disType === '' }"
                  data-role="qd-disease-type"
                  data-type=""
                  @click="disType = ''"
                >{{ t('qd.filter.allTypes') }}</button>
                <button
                  v-for="opt in diseaseTypeOpts"
                  :key="opt.name"
                  type="button"
                  class="qd-chip qd-sort-chip"
                  :class="{ 'is-active': disType === opt.name }"
                  data-role="qd-disease-type"
                  :data-type="opt.name"
                  :data-count="opt.count"
                  @click="toggleDiseaseType(opt.name)"
                >{{ opt.name }}</button>
              </template>
            </div>
            </div>
          </div>

          <div
            class="qd-list-zone qd-list-primary qd-zone"
            data-role="qd-list-zone"
            data-scope="disease"
            data-zone="primary"
            :data-collapsed="zoneOpen.primary ? '0' : '1'"
          >
            <div class="qd-list-head is-group">
              <span>{{ t('qd.col.stake') }}</span>
              <span>{{ ui.sub.disease === 'ai' ? t('qd.col.disease') : t('qd.col.asset') }}</span>
              <button
                type="button"
                class="qd-card-toggle"
                data-role="qd-zone-toggle"
                data-zone="primary"
                :data-collapsed="zoneOpen.primary ? '0' : '1'"
                :aria-expanded="zoneOpen.primary ? 'true' : 'false'"
                :title="zoneOpen.primary ? t('qd.card.collapse') : t('qd.card.expand')"
                @click="toggleZone('primary')"
              ><i aria-hidden="true"></i></button>
            </div>
            <div class="qd-zone-body">

            <!-- ★ 选中的病害不在当前 AI 列表里（搜索过滤掉等）：同一条提示，锚点 qd-defect-not-in-list -->
            <p
              v-if="defectNotInList"
              class="qd-sel-hint"
              data-role="qd-defect-not-in-list"
              :data-selected-id="selectedDefectKey"
              :title="t('qd.select.notInList', { label: selectedDefectLabel })"
            >
              <span class="qd-sel-hint-icon" aria-hidden="true">!</span>
              <span class="qd-sel-hint-text">{{ t('qd.select.notInList', { label: selectedDefectLabel }) }}</span>
            </p>

            <!-- AI 道路病害识别：全量 563 条（`/cockpit/diseases`，与地图病害点同一批），
                 ★ 第五轮：再叠一层「类型 / 严重度」筛选（默认不筛 ⇒ 与改前逐字一致） -->
            <template v-if="ui.sub.disease === 'ai'">
              <button
                v-for="row in aiRowsFiltered"
                :key="row.risk_id"
                type="button"
                class="qd-defect-row qd-thumb-row"
                :class="{
                  'is-active': selectedDefectKey === String(row.risk_id),
                  'is-attention': isAttention('defect', row.risk_id),
                }"
                data-role="qd-defect-row"
                :data-risk-id="row.risk_id"
                :data-selected="selectedDefectKey === String(row.risk_id) ? 'true' : 'false'"
                @click="onDefectRowClick(row.risk_id)"
                @dblclick="onDefectRowClick(row.risk_id)"
              >
                <!-- ★ 第六轮：AI 病害行也做成「**左图 + 右信息**」（`/cockpit/diseases` 每条都带
                     `image_url` 实拍图）。与人工巡检行同一套版式（`.qd-thumb-row`）：
                     缩略图固定 58×44、右侧文字列自适应；缺图时留同尺寸占位块，行高不跳。 -->
                <img
                  v-if="row.image_url"
                  class="qd-row-thumb"
                  :src="row.image_url"
                  :alt="row.disease_name"
                  data-role="qd-defect-thumb"
                  loading="lazy"
                />
                <span v-else class="qd-row-thumb is-empty" />
                <span class="qd-thumb-body">
                  <span class="qd-defect-line">
                    <span class="qd-defect-stake mono">{{ row.stake }}</span>
                    <span class="qd-defect-name">{{ row.disease_name }}</span>
                    <i class="qd-sev-dot" :data-severity="row.severity" />
                  </span>
                  <span class="qd-defect-sub">
                    <span class="qd-badge is-status" :data-status="row.status">{{ row.status_name }}</span>
                    <span v-if="row.risk_time" class="qd-defect-time mono">{{ fmtTime(row.risk_time) }}</span>
                  </span>
                </span>
              </button>
              <p v-if="!aiRowsFiltered.length" class="qd-empty">{{ t('qd.common.empty') }}</p>
              <p v-else class="qd-count">{{ t('qd.left.defectTotal', { n: aiRowsFiltered.length }) }}</p>
            </template>

            <!-- 人工巡检数据：`/qa/manual-list` 339 条（点行 → 居中弹框 + 相机飞过去）
                 ★ 第五轮：同一组严重度 chips 也作用于它（类型 chips 不作用于它，见上） -->
            <template v-else>
              <button
                v-for="row in manualRowsFiltered"
                :key="row.object_id"
                type="button"
                class="qd-defect-row qd-manual-row qd-thumb-row"
                data-role="qd-manual-row"
                :data-object-id="row.object_id"
                :data-match-level="row.match_level"
                @click="demo.openManualModal(row)"
                @dblclick="demo.openManualModal(row)"
              >
                <!-- ★ 第六轮：现场照片缩略图（`/qa/manual-list.cover_thumb_url`，来自
                     `qa_manual_photo`；339 条全部有图，缺图时才退化成一个占位块）。
                     与 AI 病害行共用 `.qd-thumb-row` 版式（左图右信息，尺寸/圆角/描边同一套）。 -->
                <img
                  v-if="row.cover_thumb_url"
                  class="qd-row-thumb"
                  :src="row.cover_thumb_url"
                  :alt="row.defect_type || row.asset_name"
                  data-role="qd-manual-thumb"
                  loading="lazy"
                />
                <span v-else class="qd-row-thumb is-empty" />
                <span class="qd-thumb-body">
                  <span class="qd-defect-line">
                    <span class="qd-defect-stake mono">{{ row.stake }}</span>
                    <span class="qd-defect-name">{{ row.asset_name }}<template v-if="row.defect_type"> · {{ row.defect_type }}</template></span>
                    <i class="qd-sev-dot" :data-severity="row.severity" />
                  </span>
                  <!-- AI 视觉复核角标：类型 + 严重度色点 + 照片张数（无结论的行不显示，不编造） -->
                  <span v-if="row.ai?.defectCode" class="qd-manual-ai" data-role="qd-manual-ai-tag">
                    <em>{{ t('qd.manual.aiTag') }}</em>
                    <span class="qd-manual-ai-name">{{ row.ai.defectName }}</span>
                    <i v-if="row.ai.severity" class="qd-sev-dot" :data-severity="row.ai.severity" />
                    <span v-if="row.photo_count > 1" class="mono">{{ row.photo_count }}×</span>
                  </span>
                </span>
              </button>
              <p v-if="!manualRowsFiltered.length" class="qd-empty">
                {{ st.loading.manual ? t('qd.common.loading') : t('qd.common.empty') }}
              </p>
              <p v-else class="qd-count">{{ t('qd.left.manualTotal', { n: manualRowsFiltered.length }) }}</p>
            </template>
            </div>
          </div>
        </template>

        <!-- ③ 设施功能：子标签 → 搜索 → **类别紧凑卡（限高内部滚动）** → 设备明细列表 -->
        <template v-else>
          <div class="qd-subtabs">
            <button
              v-for="key in FACILITY_SUBS"
              :key="key"
              type="button"
              class="qd-chip qd-subtab-btn"
              :class="{ 'is-active': ui.sub.facility === key }"
              data-role="qd-subtab"
              :data-subtab="key"
              @click="demo.setSubTab(key)"
            >{{ t(`qd.subtab.${key}`) }}</button>
          </div>

          <div
            class="qd-filter-zone qd-zone"
            data-role="qd-filter-zone"
            data-scope="facility"
            data-zone="filter"
            :data-collapsed="zoneOpen.filter ? '0' : '1'"
          >
            <div class="qd-zone-head">
              <span class="qd-zone-title">{{ t('qd.fac.category') }}</span>
              <button
                type="button"
                class="qd-card-toggle"
                data-role="qd-zone-toggle"
                data-zone="filter"
                :data-collapsed="zoneOpen.filter ? '0' : '1'"
                :aria-expanded="zoneOpen.filter ? 'true' : 'false'"
                :title="zoneOpen.filter ? t('qd.card.collapse') : t('qd.card.expand')"
                @click="toggleZone('filter')"
              ><i aria-hidden="true"></i></button>
            </div>
            <div class="qd-zone-body">
              <input
              class="qd-input"
              type="search"
              data-role="qd-search"
              data-scope="facility"
              :placeholder="t('qd.search.facility')"
              :value="ui.search.facility"
              @input="demo.setSearch('facility', $event.target.value)"
            />

            <!-- 类别紧凑卡网格（2 列，高 ≈ 38px，参考图 ① 的类别名 + 数量 + 提供方）
                 数据：第三轮新接口 `/qa/facility-summary`（11 类，含 unit/provider 真值）；
                 接口未就绪时回落到第二轮的类别口径（盘点 by_category / 特殊设施 9 类）。
                 点卡片 = 按该类别过滤下方设备明细（再点一次取消）。
                 ★ 第四轮压成紧凑卡：卡片区限高 132px 内部滚动（`.qd-filter-zone`），
                   这样"筛完之后下面的设备列表仍在视口内"。 -->
            <div
              v-if="ui.sub.facility !== 'status'"
              class="qd-type-grid"
              data-role="qd-facility-grid"
              :data-category="ui.facCategory"
            >
              <button
                v-for="card in facilityTypes"
                :key="card.code"
                type="button"
                class="qd-type-card"
                :class="{ 'is-active': ui.facCategory === card.code }"
                data-role="qd-facility-card"
                :data-code="card.code"
                :data-count="card.count"
                :aria-pressed="ui.facCategory === card.code ? 'true' : 'false'"
                @click="demo.setFacCategory(card.code)"
              >
                <!-- 第二轮锚点 `qd-facility-type`（`verify_qatar_demo_r2.py` 按它计数）保留在卡内 -->
                <span class="qd-type-body" data-role="qd-facility-type" :data-type="card.code">
                  <b class="qd-type-name">{{ card.name }}</b>
                  <span class="qd-type-meta">
                    <em class="qd-type-count mono">
                      {{ card.count }}<i v-if="card.unit" class="qd-type-unit">{{ card.unit }}</i>
                    </em>
                    <span class="qd-type-provider">{{ card.provider }}</span>
                  </span>
                </span>
              </button>
            </div>

            <!-- 类别过滤生效时的可见提示（再点一次 = 取消） -->
            <button
              v-if="ui.sub.facility !== 'status' && ui.facCategory"
              type="button"
              class="qd-sort-chip is-active"
              data-role="qd-fac-clear"
              :data-code="ui.facCategory"
              @click="demo.setFacCategory(ui.facCategory)"
            >{{ t('qd.fac.all') }} ×</button>
            </div>
          </div>

          <!-- 设备明细列表（`设备码 + 类型`，点行 → 右侧设施详情；双击 → 居中弹框）
               ★ 第三轮口径：**三个子标签下都渲染**（原来盘点标签下被 v-if 掐掉了）。
               依据是参考图 ①（类别卡网格 + 下方设备明细同屏）与第二轮规格书 §设施
               "设施盘点：类别卡网格 … 下方**设备明细列表**"——盘点页点不到设备行，
               "点设备 → 右侧出详情"这条演示链路就断在第一步。 -->
          <div
            class="qd-list-zone qd-list-primary qd-zone"
            data-role="qd-list-zone"
            data-scope="facility"
            data-zone="primary"
            :data-collapsed="zoneOpen.primary ? '0' : '1'"
          >
            <div class="qd-list-head is-group is-fac">
              <span>{{ t('qd.fac.device') }}</span>
              <span>{{ t('qd.fac.type') }}</span>
              <span>{{ t('qd.fac.statusCol') }}</span>
              <button
                type="button"
                class="qd-card-toggle"
                data-role="qd-zone-toggle"
                data-zone="primary"
                :data-collapsed="zoneOpen.primary ? '0' : '1'"
                :aria-expanded="zoneOpen.primary ? 'true' : 'false'"
                :title="zoneOpen.primary ? t('qd.card.collapse') : t('qd.card.expand')"
                @click="toggleZone('primary')"
              ><i aria-hidden="true"></i></button>
            </div>
            <div class="qd-zone-body">

            <button
              v-for="row in facilityRows"
              :key="`${row.device_code}-${row.device_type}`"
              type="button"
              class="qd-defect-row qd-facility-row"
              :class="{
                'is-active': st.selectedDevice === row.device_code,
                'is-attention': isAttention('facility', row.device_code),
              }"
              data-role="qd-facility-row"
              :data-device-code="row.device_code"
              :data-selected="st.selectedDevice === row.device_code ? 'true' : 'false'"
              @click="onFacilityRowClick(row)"
              @dblclick="onFacilityRowOpen(row)"
            >
              <span class="qd-defect-line">
                <span class="qd-fac-stake mono">{{ row.device_code }}</span>
                <span class="qd-defect-name">{{ row.device_type_name }}</span>
                <i class="qd-status-dot" :data-status="row.status" />
              </span>
              <span class="qd-defect-line is-meta">
                <span class="qd-badge is-status" :data-status="row.status">{{ row.status_name || t('qd.common.na') }}</span>
                <span class="qd-defect-road">{{ row.road_name }}<template v-if="row.stake"> · {{ row.stake }}</template></span>
                <span v-if="row.metric_name" class="qd-metric-chip">{{ row.metric_name }} {{ fmtNum(row.value) }}{{ row.unit }}</span>
              </span>
            </button>
            <p v-if="!facilityRows.length" class="qd-empty">{{ t('qd.common.empty') }}</p>
            <p v-else class="qd-count">{{ t('qd.count.devices', { n: facilityRows.length }) }}</p>
            </div>
          </div>
        </template>
      </aside>

      <!-- ====================================================================
           右栏（★ 第四轮：**严格按标签，不混内容** —— 设计定稿 §4）

             data-view="road"      ① 综合评分构成 ② 等级分布 ③ 路段 LCMS 评分（横向条形图）
                                   ④ 分数分档区间表 ⑤ LCMS 病种雷达
                                   + 共享分析区（病害级 5 卡 + 路段级 3 卡，均为**路段/病害**数据）
             data-view="disease"   成因雷达 · 置信度 · 文字成因 · 三型方案 + 四类资源
                                   · 未来 1 年演化 · 未来 3 年衰减 · 历史病害×气候/交通
             data-view="facility"  **只**显示设施详情（通用分析卡 `v-if` 掉、不在 DOM）

           用户原话："左侧选择了设施，右侧就展示设施详情就可以了，其他的不需要展示"。
           ==================================================================== -->
      <aside class="qd-right" data-role="qd-right">
        <div class="qd-right-view" data-role="qd-right-view" :data-view="demo.rightView.value">
          <!-- 设施标签：只有设施详情（其余一概不挂） -->
          <QdFacilityAnalysis v-if="ui.tab === 'facility'" />

          <template v-else>
            <!-- 路网标签：路网专项分析（含从底部搬过来的「路段 LCMS 评分」） -->
            <QdRoadAnalysis v-if="ui.tab === 'road'" />

            <!-- ★ 第六轮：删掉这里那条「病害级分析」分区标题条。
                 用户原话："大屏的右侧有这种标题但是没内容的，这些都不需要全部删除。"
                 它只渲染"标题 + 一行病害名/桩号"，下面并没有内容；而且同一份标题
                 `QdRightPanel.vue` 里还渲染了一遍 ⇒ 右栏顶部出现两条光秃秃的标题。
                 两处都已去掉，只留下有内容的卡片（卡片自带卡头，信息层级不丢）。
                 注意：`QdRightPanel` 仍然**不在 `v-if/v-else` 链里**（路网标签下与
                 `QdRoadAnalysis` 并存），删标题不改变任何标签下的卡片组成。 -->

            <!-- 共享分析区（病害级 5 卡 + 路段级 3 卡）：第一轮的 8 个模块与锚点原样保留 -->
            <QdRightPanel />
          </template>
        </div>
      </aside>

      <!-- 底部（第三轮：面板 + 「LCMS 横向条形图 ⇄ 桩号曲线」两个视图，见 QdBottomPanel.vue）
           ★ 第五轮：**只在中间列底部**（父级 `.qd-center` 就是中间列那块矩形），
             左右栏因此不再被它挤窄，并且"一直到底"（设计定稿 §1）。 -->
      <div class="qd-center" data-role="qd-center">
        <footer class="qd-bottom" data-role="qd-bottom">
          <QdBottomPanel />
        </footer>
      </div>
    </div>

    <!-- ③ 路段弹框入口（左栏已选中路段时可用；弹框本身居中） -->
    <button
      v-if="st.selectedSegment && !st.modal"
      type="button"
      class="qd-segment-entry"
      data-role="qd-segment-open"
      @click="demo.openSegmentModal(st.selectedSegment)"
    >{{ t('qd.modal.segment.title') }} · {{ st.selectedSegment }}</button>

    <!-- ④ 居中弹框（互斥：同一时刻只有一个；全部 `data-role="qd-modal"` 的居中口径）
         · 病害：点左栏病害行 / 双击 / 点地图病害点
         · 路段：点左栏路网行「详情」（双击）/ 点地图色带 / 浮出的 qd-segment-open 入口
         · 巡检：点左栏人工巡检行
         · 设施详情（第四轮新增）：双击左栏设备行 / 点地图设施点 -->
    <QdDefectModal v-if="st.modal?.type === 'disease'" />
    <QdSegmentModal v-if="st.modal?.type === 'segment'" />
    <QdManualModal v-if="st.modal?.type === 'manual'" />
    <QdFacilityModal v-if="st.modal?.type === 'facility'" />

    <!-- ⑤ 右下角悬浮问答（★ 用主屏 /#/globe 同款 AskWidget，不再用本页自带的那套精简问答）
         外层的 .globe-hud 只为两件事：① 提供 --hud-* 变量作用域（AskWidget 的样式全部
         写在 `.globe-hud …` 下，没这层变量取不到、观感会崩）；② 提供 RTL 钩子
         （`.globe-hud[dir='rtl']` 的阿语字体与输入方向）。该层本身是透明、
         inset:0、pointer-events:none 的浮层，不会遮地图；位置与层级由 <style>
         末尾的 `.qd-root .qd-ask-scope` 微调（只覆盖位置，不改观感）。
         `data-role="qd-ask"` 是验收锚点（与 .qd-root/.qd-left/.qd-right 同一套），
         保持"这一层就是问答层"的可定位性。 -->
    <div class="globe-hud qd-ask-scope" data-role="qd-ask" :dir="isAr ? 'rtl' : 'ltr'">
      <AskWidget v-model:open="askOpen" :context-text="askContextText" />
    </div>
  </div>
</template>

<!--
  非 scoped 的全局样式：右栏各卡片是**子组件**渲染的，scoped 样式到不了子组件内部；
  全部类名统一 `qd-` 前缀，避免与 /globe 的 .globe-* / .hud-* 冲突。

  ==========================================================================
  ★ 显示层级口径（**本页唯一权威，改层级只改这里**）
  ==========================================================================
  页面级（都在 `.globe-root` 这个层叠上下文里，见 GlobeView.vue）：

      200  .globe-overlay        启动加载遮罩 / 启动失败态（只在启动期间存在）
        4  .qd-root              本演示浮层（含地图 canvas —— canvas 被搬进了 .qd-map）
        3  .globe-topbar/.globe-hud   主屏浮层（本页 v-if 掉了，不参与）
        1  #ui                   引擎注入的 UI 容器
        0  #canvas               引擎画布

    ⇒ `.qd-root` 必须 **小于 .globe-overlay**：否则刷新进入 `/#/screen` 时整层（连同地图）
      压在加载遮罩之上，就看不到"地球 + 轨道 + 进度条"那套加载效果了
      （实测症状：屏幕正中命中 `CANVAS` 而不是 `globe-orb-halo`）。

  本页内部（都在 `.qd-root` 之内）：

       60  .qd-backdrop          居中弹框（遮罩 + 弹框本体）—— **本页最高层**
       40  .qd-ask-scope         病害问答（复用主屏 AskWidget）—— 压卡片、被弹框盖住
       30  .qd-segment-entry     路段弹框入口按钮
       10  .qd-overlay           五区浮层（顶栏 / 左栏 / 右栏 / 底部）
        2  .qd-map-boot          地图上的"数据加载中"提示
        0  .qd-map               地图宿主

    ⇒ 口径：**地图最底 → 五区卡片 → 问答 → 居中弹框最高**；启动遮罩在一切之上。
      AskWidget 自带的 `.hud-modal-mask`(40) 被 `.qd-ask-scope` 这个层叠上下文收在 40 以内，
      所以它永远越不过本页的居中弹框 —— 不要给 `.qd-ask-scope` 调高到 60 以上。
  ==========================================================================
-->
<style>
.qd-root {
  --qd-card: #ffffff;
  --qd-ink: #0f2447;
  --qd-sub: #5b6b8c;
  --qd-line: #d7e3f5;
  --qd-accent: #1e40af;
  --qd-accent-2: #3b82f6;

  /* ==========================================================================
   * 语义色令牌（**暗色主题就靠它们，新控件请一律用令牌、不要再写死颜色**）
   *
   * 为什么要有这一层：本页原先散着 31 处写死的 `#fff` / `rgba(255,255,255,…)`，
   * 暗色下这些地方不会变 → 屏幕上一片白块（用户实测反馈）。
   * 收敛成令牌后，暗色只需覆盖下面这几行，新增控件只要用令牌就自动跟随主题。
   *
   * 覆盖位置：`styles/theme.css` 的 `:root[data-theme='dark'] .qd-root` 块。
   * 浅色值为**基准**，改动前请先确认暗色那份也一起改。
   * ========================================================================== */
  --qd-sfc: #ffffff;                       /* 控件 / 列表行底（实心） */
  --qd-sfc-strong: rgba(255, 255, 255, 0.96); /* 卡片 / 浮层底（近实心） */
  --qd-sfc-2: #f7faff;                     /* 次级底：行 hover、渐变收尾 */
  --qd-sheen: rgba(255, 255, 255, 0.6);    /* 顶部高光 / 浅白渐变 */
  --qd-track: #e7eef8;                     /* 进度条 / 比例条底槽（第六轮：浅色也改实色） */
  --qd-on-accent: #ffffff;                 /* 渐变按钮上的文字（两套主题都不变） */

  /* ---- 第三轮新增：语义色令牌（设施详情磁贴的 tone / 条形图警示色）-----------------
   * 为什么必须补这一层：本轮磁贴要按接口给的 `tone ∈ warn|danger|ok|muted` 上色
   * （对应参考图黄/红/绿/灰），而 .qd-root 上**没有**通用语义色令牌；写死色值的话
   * 深色下必然出问题（本项目深色不是简单反色）。取值与 `charts/chartPalette.js`
   * 的两套色板**同源**（浅色取 --hud-ok-ink/--hud-warn/--color-destructive/--hud-muted，
   * 深色取暗色那套），深色值见本文件末尾 `:root[data-theme='dark'] .qd-root` 块。
   * -------------------------------------------------------------------------------- */
  --qd-ok: #15803d;
  --qd-warn: #b45309;
  --qd-danger: #dc2626;
  --qd-muted-ink: #5b7290;

  /* ---- 第六轮新增：**全大屏统一控件体系**令牌 ----------------------------------------
   * 用户要求（第六轮 1/3 条）：头部筛选、下拉、左右栏按钮 / 标签页 / 分段开关 / 卡片折叠
   * 一律**同一套"高级简约"观感**，并参考后台 UI 的克制风格。之前这些控件各写各的：
   * 有的 `border-radius: 999px` 胶囊、有的 9px、有的 12px；选中态一律糊一层
   * `linear-gradient(accent, accent-2)` 的饱和蓝 —— 一屏里出现三种圆角、两种选中逻辑。
   *
   * 现在的口径（改控件**只动这几行**，不要再在别处写颜色/圆角）：
   *   · 形：圆角矩形 `--qd-ctl-r`（8px，不再是 999px 胶囊）、统一高度 `--qd-ctl-h`（26px）；
   *   · 面：实心 `--qd-sfc` + 1px `--qd-line` 描边 + 极浅投影（"贴在卡上"的层次）；
   *   · 态：hover 换次级面；**选中 = 低饱和强调色底 + 强调色文字 + 强调色描边**（不再用渐变填充）；
   *        主操作（重置视角 / 设施模型开）才用实心强调色，一屏只有一两处，层级才立得住；
   *   · 聚焦：`--qd-ctl-ring` 一圈，键盘 Tab 可见（无障碍）。
   * 深浅两套主题都靠 `color-mix` 从既有令牌算出来 ⇒ 不需要在 theme.css 里再抄一份。
   * -------------------------------------------------------------------------------- */
  --qd-ctl-h: 26px;                                  /* 控件统一高度 */
  --qd-ctl-r: 8px;                                   /* 控件统一圆角 */
  --qd-ctl-r-sm: 6px;                                /* 分段控件里的小块 */
  --qd-ctl-bd: var(--qd-line);
  --qd-ctl-fg: var(--qd-sub);
  --qd-ctl-fg-hover: var(--qd-ink);
  /* ★ 控件面**一律实心**：`--qd-sfc` 浅色 #fff / 深色 #1b2537（比卡面 #131c2e 亮一档）——
     两个主题都是**实色**，层级靠"亮度差 + 1px 描边 + 极浅投影"表达，不靠透明度。
     这就是用户那两条「暗色下很多接近透明的背景」「整个大屏背景要一致」的解法：
     令牌本身已经在 theme.css 里改成实色，控件只要统一认这一个令牌，全屏就不会再有玻璃块。 */
  --qd-ctl-bg: var(--qd-sfc);
  --qd-ctl-bg-2: var(--qd-sfc-2);
  --qd-ctl-hover-bg: var(--qd-sfc-2);
  --qd-ctl-track: var(--qd-sfc-2);                   /* 分段控件底槽 */
  --qd-ctl-on-bg: color-mix(in srgb, var(--qd-accent) 16%, var(--qd-card));
  --qd-ctl-on-bd: color-mix(in srgb, var(--qd-accent) 34%, transparent);
  --qd-ctl-ring: color-mix(in srgb, var(--qd-accent-2) 34%, transparent);
  --qd-ctl-shadow: 0 1px 2px rgba(0, 0, 0, 0.18);
  --qd-ctl-ease: var(--transition-fast);

  /* ---- --hud-* 桥变量（浅色基准；深色值见 theme.css 的同名暗色块） ------------------
   * 为什么需要：本页**直接复用主屏的两个组件** —— `ThemeToggle` 与 `AskWidget`。
   * 它们的样式全走 `--hud-*`（定义在 `styles/globe-hud.css` 的 `.globe-hud` 上）。
   * `AskWidget` 外面套了 `.globe-hud`，变量取得到；但 `ThemeToggle` 是直接挂在顶栏里的，
   * 没有 `.globe-hud` 祖先 → 只能落到组件内部写死的**浅色兜底值**（`rgba(255,255,255,0.7)`），
   * 于是深色主题下顶栏会多出一个白块（实测确认）。
   * 这里把用到的几个令牌在 `.qd-root` 上补一份，两个主题各一套，组件就跟着主题走了。
   * 只列实际用到的 6 个；`.globe-hud` 内部会重新定义完整的一套，不会互相污染。
   * -------------------------------------------------------------------------------- */
  --hud-sfc: rgba(255, 255, 255, 0.7);          /* 玻璃小控件底（主题按钮收起态） */
  --hud-sfc-hover: rgba(255, 255, 255, 0.95);   /* 同上 hover */
  --hud-border: rgba(30, 64, 175, 0.14);
  --hud-border-strong: rgba(30, 64, 175, 0.22);
  --hud-primary: #1e40af;                       /* 品牌主色（文字/描边） */
  --hud-primary-2: #3b82f6;

  position: absolute;
  inset: 0;
  /*
   * ★ 层级必须**低于启动遮罩**（`.globe-root .globe-overlay` 现在是 **z-index: 200**，
   *   全屏最高层；本页内部最高只到 60）。完整层级表见文件头 `<style>` 上方那段注释。
   *
   * 为什么：本组件把引擎的 `#canvas` 搬进了自己的 `.qd-map`，于是**地图也在这个层叠上下文里**。
   * 早先这里是 z-index: 20，结果刷新进入 `/#/screen` 时整个演示层（含 canvas）压在加载遮罩之上
   * —— 实测屏幕正中命中的是 `CANVAS` 而不是 `globe-orb-halo`，也就是**看不到湖南那套加载画面**，
   * 只看到裸露的地图 + 一行"正在加载…"。
   * 调到 4 之后：遮罩（5）盖住演示层，加载过程与 `/#/globe` 完全一致；遮罩淡出后本层自然露出。
   * 遮罩只在启动期间存在（`v-if="!overlayGone"`），所以启动完成后这个数值不再有任何影响。
   */
  z-index: 4;
  /* 透明 + 不吃事件：地图仍可拖拽 / 点击拾取（实体卡片各自 pointer-events:auto） */
  pointer-events: none;
  color: var(--qd-ink);
  font-family: var(--font-body);
}

/* ---- 地图宿主：全视口（引擎按 window 尺寸渲染，不能压缩成小盒子）----
   `#canvas` / `#ui` 的定位样式由 GlobeView.vue 的全局规则（.globe-root #canvas）兜住；
   这里只负责"让 canvas 能收到指针事件"（父节点 pointer-events:auto）。*/
.qd-map {
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: auto;
}

/* 地图上的「数据加载中 / 数据未就绪」提示。
   2026-09 按用户要求（"不要那么显眼，隐藏式，让用户知道就可以"）从
   **屏幕正中一块白胶囊**（padding 10/18 + 13px + var(--shadow-lg)）改成**隐形式**：
     · 位置：地图区**下缘**（底栏上沿的地图空白处），与 .qd-segment-entry 同一个
       `bottom: 196px` 锚点口径（底栏 176px + 容器 padding 10 + 间隙 10）；
       加载态下 .qd-segment-entry 不会渲染（要选中路段才出现），所以这块是空的。
     · 尺寸：24px 高小胶囊、11.5px 小字、圆角 999px、无阴影、半透明玻璃底；
     · 动效：只有极淡的呼吸透明度（0.55↔0.92，2.6s），不做位移/闪烁；
     · 颜色：全部走 --qd-*（浅色 / 暗色两套都有定义；暗色下背景由 theme.css 的
       `:root[data-theme='dark'] .qd-map-boot` 接管，这里不与之争夺）；
     · pointer-events:none（不挡地图）与 aria-hidden 口径不变。 */
.qd-map-boot {
  position: absolute;
  left: 50%;
  bottom: 210px;
  transform: translateX(-50%);
  z-index: 2;
  display: inline-flex;
  align-items: center;
  box-sizing: border-box;
  max-width: min(280px, 56vw);
  height: 24px;
  padding: 0 10px;
  border-radius: 999px;
  border: 1px solid var(--qd-line);
  /* 半透明玻璃底：不支持 color-mix 的浏览器退回 --qd-card 实底（两个都是主题令牌） */
  background: var(--qd-card);
  background: color-mix(in srgb, var(--qd-card) 78%, transparent);
  box-shadow: none;
  color: var(--qd-sub);
  font-size: 11.5px;
  line-height: 1;
  white-space: nowrap;
  overflow: hidden;
  pointer-events: none;
  animation: qdMapBootBreath 2.6s ease-in-out infinite alternate;
}
/* 窄屏兜底：文案过长时省略号收尾，胶囊不会横向撑出画面 */
.qd-map-boot > span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
/* 错误态（qd.dataNotReady）：只比加载态"稍微醒目一点"——换主题强调色 + 更实的底 + 不动，
   仍然是同一枚 24px 小胶囊，不做大色块。 */
.qd-map-boot[data-state='error'] {
  border-color: var(--qd-accent);
  background: var(--qd-card);
  background: color-mix(in srgb, var(--qd-card) 92%, transparent);
  color: var(--qd-accent);
  animation: none;
  opacity: 1;
}
@keyframes qdMapBootBreath {
  from {
    opacity: 0.55;
  }
  to {
    opacity: 0.92;
  }
}
@media (prefers-reduced-motion: reduce) {
  .qd-map-boot {
    animation: none !important;
    opacity: 0.85;
  }
}

/* ---- 三栏浮层 ----
   ★ 第五轮（设计定稿 §1）：**两行**栅格 —— 42px 顶栏 + 吃掉全部剩余高度的内容行。
   改之前是 `auto / minmax(0,1fr) / 216px`（第三行是横跨整页的底栏），
   于是左右栏只能长到"底栏上沿"，白丢约 190px；
   现在底栏改成中间列内绝对定位的浮层（见 `.qd-bottom`），三条栅格线只剩两条。
   ★ 与底栏高度**成对**的三个锚点（都是"底栏上沿 + 10px 间隙"口径，210 = 10 + 190 + 10）：
     `.qd-map-boot{bottom}` / `.qd-segment-entry{bottom}` / `.qd-root .qd-ask-scope{--hud-bottom-h}`。 */
.qd-overlay {
  position: absolute;
  inset: 0;
  z-index: 10;
  display: grid;
  grid-template-columns: 320px minmax(0, 1fr) 380px;
  grid-template-rows: 42px minmax(0, 1fr);
  gap: 10px;
  padding: 10px;
  box-sizing: border-box;
  pointer-events: none;
}

/* 顶栏：42px 单行（grid 第 1 行写死高度，这里不再有纵向 padding）
   `overflow: visible` 是**必须**的：地图控件面板要从这里弹出来。 */
.qd-topbar {
  grid-column: 1 / -1;
  grid-row: 1;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 12px;
  border-radius: 12px;
  background: var(--qd-sfc-strong);
  border: 1px solid var(--qd-line);
  box-shadow: var(--shadow-md);
  backdrop-filter: blur(10px);
  pointer-events: auto;
  min-width: 0;
  overflow: visible;
}
/* ==========================================================================
   顶栏 · 企业级三区布局
   --------------------------------------------------------------------------
   口径（改之前先读）：顶栏是**三行同左边界**的结构，不是"一行塞满"。
     ① 品牌条（34px）标题 + 事实信息 | 全局控件（语言 / 2D-3D / 主题 / 设施模型 / 重置视角）
     ② KPI 带（46px）6 项等宽指标，竖分隔线，无独立卡片底 —— 读起来是一条指标带
     ③ 工具条（30px）图层开关 | 上色口径 + 底图

   为什么这样改：原先是"标题 + 6 个统计卡 + 一排控件"混在同一行再折行，
   换行位置随语言/视口乱跳，右对齐控件组也会被挤走。
   现在三行各自 `display:grid` / flex + 固定行高 + 统一控件高度（26px），
   无论切到 EN/AR 还是 1440 宽，三行的左边界与控件基线都对得齐。
   ========================================================================== */
/* ==========================================================================
   顶栏 · 企业级**单行 42px**布局（★ 第五轮：设计定稿 §4）
   --------------------------------------------------------------------------
   口径（改之前先读）：
     一行 = 品牌（图标 + 标题 14px + 租户 + 数据时点）│ KPI 带（6 项，flex:1 吃满中间）
            │ 全局控件（🗺 地图控件 / 语言 / 2D-3D / 设施模型 / 重置视角 / 主题）
   高度：`.qd-overlay` 第 1 行写死 **42px**（验收 §7-2 要求 ≤ 46px）；
        顶栏本身不再有纵向 padding（`padding: 0 12px`），靠 grid 行高撑满 42px。

   为什么能从两行降到一行：原第二行（图层开关条 + 上色口径 + 底图）**整行删除**，
   三件东西收进「地图控件」按钮的弹出面板（`.qd-map-panel`）—— 这就是设计定稿 §4
   说的"省下的一半高度"的来源；同时保留企业级观感的关键特征：
   **左边界对齐 + 等宽 KPI + 竖分隔线 + 统一控件高度（24px）**。
   ========================================================================== */
.qd-topbar-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-width: 0; width: 100%; }
.qd-topbar-row.is-main { min-height: 0; }
/* 第二行（图层条）已随 §4 删除 —— 保留这条规则会让"工具行"这种历史写法继续生效，
   所以**有意删掉** `.qd-topbar-row.is-layers`；若将来有人把行加回来，这里必须同步补样式。 */

/* 品牌块：标题与事实信息同排在一条基线上 */
.qd-brand { display: flex; align-items: center; gap: 10px; min-width: 0; flex-shrink: 0; }
/* 品牌图标（第五轮 §4 的"图标 + 标题"）：纯装饰，不吃事件 */
.qd-brand-icon { font-size: 15px; line-height: 1; flex: 0 0 auto; }
.qd-brand h1,
.qd-topbar-left h1 {
  margin: 0;
  font-family: var(--font-heading);
  font-size: 14px;
  font-weight: 700;
  color: var(--qd-ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.qd-brand-meta { display: inline-flex; align-items: baseline; gap: 4px; font-size: 10.5px; color: var(--qd-sub); white-space: nowrap; }
.qd-brand-meta em { font-style: normal; }
.qd-brand-meta b { font-weight: 700; color: var(--qd-ink); }
.qd-brand-sep { width: 1px; height: 12px; background: var(--qd-line); flex: 0 0 auto; }
.qd-topbar-left { min-width: 0; flex-shrink: 0; }

/* ==========================================================================
   KPI 带（路数 / AI病害识别 / 人工巡检 / 设施总数 / 特殊设施 / 平均综合评分）
   --------------------------------------------------------------------------
   观感口径（**只改样式，不动数据与锚点**）：
     · 层级：**数值在上、标签在下**（值大而重、标签小而淡）。
       模板里 DOM 顺序是 `<em>标签</em><b>数值</b>`，这里用 `column-reverse` 翻转显示顺序
       —— 不改模板，就不动任何 `data-role`/`data-key`（验收按它们定位）。
     · 分隔：**每项左侧一条语义色条**（3px 圆角），颜色按指标含义取主题令牌；
       去掉原来 6 条一模一样的灰竖线（同权重、无信息量，看起来像表格线）。
     · 数字用 tabular-nums 等宽数字，切换数值时不左右跳。
   色条取色（全部来自 tokens.css / theme.css 的现有令牌，不新造颜色）：
     路数=主色 · AI病害=警示红 · 人工巡检=次色 · 设施总数=强调绿 · 特殊设施=环色 · 综合评分=主色
   ========================================================================== */
.qd-stats {
  flex: 1 1 auto;
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  align-items: center;
  gap: 0;
  min-width: 0;
  overflow: hidden;
}
.qd-stat {
  --qd-stat-accent: var(--qd-accent);
  position: relative;
  display: flex;
  /* 翻转：DOM 是 [标签, 数值]，视觉上变成"数值在上、标签在下" */
  flex-direction: column-reverse;
  justify-content: center;
  gap: 0;
  padding: 0 12px;
  min-width: 0;
}
/* 左侧语义色条（替代灰色竖线） */
.qd-stat::before {
  content: '';
  position: absolute;
  inset-inline-start: 0;
  top: 50%;
  transform: translateY(-50%);
  width: 3px;
  height: 20px;
  border-radius: 2px;
  background: var(--qd-stat-accent);
  opacity: 0.85;
}
.qd-stat[data-key='roads'] { --qd-stat-accent: var(--color-primary); }
.qd-stat[data-key='defects'] { --qd-stat-accent: var(--color-destructive); }
.qd-stat[data-key='manual'] { --qd-stat-accent: var(--color-secondary); }
.qd-stat[data-key='facilities'] { --qd-stat-accent: var(--color-accent); }
.qd-stat[data-key='special'] { --qd-stat-accent: var(--color-ring); }
.qd-stat[data-key='avg_final'] { --qd-stat-accent: var(--color-primary); }

.qd-stat em {
  font-style: normal;
  font-size: 9px;
  line-height: 1.2;
  letter-spacing: 0.2px;
  color: var(--qd-sub);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.qd-stat b {
  font-size: 13px;
  line-height: 1.15;
  font-weight: 700;
  color: var(--qd-ink);
  font-variant-numeric: tabular-nums;
}

/* ==========================================================================
   ★ 第五轮（§3）筛选控件「一套类名 + 一套令牌」
   --------------------------------------------------------------------------
   用户原话："有的按钮不是暗色系" —— 根因是筛选控件散落在多处、各写一份颜色：
     · 有的底写 `--color-muted`（主题令牌），有的写 `--qd-sfc`（本页令牌），
       还有的带 EP 默认蓝 / 写死的浅色；于是深色主题下总有几个"发白的方块"。
   口径（设计定稿 §3 的逐字要求，新增控件请一律照抄这一段）：
     · 底 = `--qd-sfc`（深色下 = rgba(255,255,255,.08)）
     · 边 = 1px `--qd-line`，文字 = `--qd-sub`
     · 高 24px、圆角 999px（胶囊）或 9px（方形），间距 6px
     · 选中态 = `linear-gradient(135deg, var(--qd-accent), var(--qd-accent-2))`
       + `--qd-on-accent` 文字 + 透明边
       —— **不写死颜色**：换主题/换主色只改令牌，控件自动跟随。
   覆盖的类名：`.qd-chip`（本轮统一的语义类）/ `.qd-pill` / `.qd-sort-chip` /
   `.qd-layer-btn` / `.qd-mini-btn` / `.qd-subtab-btn` / `.qd-view-switch-btn` / `.qd-seg-btn`。
   ========================================================================== */
/* ==========================================================================
   ★ 第六轮：**全大屏统一控件层**（用户第 1/3 条：「头部筛选 + 所有按钮切换，风格一致、高级简约」）
   --------------------------------------------------------------------------
   一套形制覆盖：顶栏筛选（搜索/排序 chips、地图控件、上色下拉、底图）、
   左右栏按钮（标签页、子标签、图层开关、列表行内的操作）、卡片折叠按钮（见下方 .qd-card-toggle）。
   形制全部来自 `--qd-ctl-*` 令牌（定义在 .qd-root 里）⇒ 改一处，全屏跟随；深浅主题都对。
   与旧版的三点区别：
     ① 圆角 999px 胶囊 → 8px 圆角矩形（后台 UI 那种克制的方角，一屏不再混三种圆角）；
     ② 选中态 `linear-gradient(accent, accent-2)` 饱和填充 → **低饱和强调底 + 强调色文字/描边**
        （一排开关全开时不会变成一堵蓝墙）；只有"主操作"才实心强调色，见 `.is-primary`；
     ③ hover / focus / disabled 三态补齐（旧版没有 focus ring，键盘操作看不见焦点）。
   ========================================================================== */
.qd-chip,
.qd-pill,
.qd-sort-chip,
.qd-layer-btn,
.qd-mini-btn,
.qd-subtab-btn,
.qd-seg-btn,
.qd-select {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: var(--qd-ctl-h);
  min-height: var(--qd-ctl-h);
  padding: 0 10px;
  box-sizing: border-box;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-sfc);
  color: var(--qd-ctl-fg);
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.01em;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
  box-shadow: var(--qd-ctl-shadow);
  transition:
    background var(--qd-ctl-ease),
    border-color var(--qd-ctl-ease),
    color var(--qd-ctl-ease),
    box-shadow var(--qd-ctl-ease);
}

.qd-chip:hover:not(:disabled),
.qd-pill:hover:not(:disabled),
.qd-sort-chip:hover:not(:disabled),
.qd-layer-btn:hover:not(:disabled),
.qd-mini-btn:hover:not(:disabled),
.qd-subtab-btn:hover:not(:disabled),
.qd-seg-btn:hover:not(:disabled) {
  background: var(--qd-ctl-hover-bg);
  border-color: var(--qd-ctl-on-bd);
  color: var(--qd-ctl-fg-hover);
}

.qd-chip:focus-visible,
.qd-pill:focus-visible,
.qd-sort-chip:focus-visible,
.qd-layer-btn:focus-visible,
.qd-mini-btn:focus-visible,
.qd-subtab-btn:focus-visible,
.qd-seg-btn:focus-visible,
.qd-tab-btn:focus-visible,
.qd-lang-btn:focus-visible,
.qd-view-btn:focus-visible,
.qd-card-toggle:focus-visible,
.qd-input:focus-visible {
  outline: none;
  box-shadow: 0 0 0 2px var(--qd-ctl-ring);
}

/* 选中态（第六轮二次调整 —— 用户："整个大屏的切换按钮选中效果不显眼"）
   --------------------------------------------------------------------------
   从"低饱和强调底 + 强调色文字"（暗色下几乎看不出开没开）改成
   **实心强调色 + on-accent 文字 + 同色描边**，与「重置视角」（`.qd-mini-btn.is-primary`）
   和「设施模型」开关（`.qd-mini-btn.is-active`）**完全同一套**——
   全屏的"选中/开启"只有一个视觉答案，扫一眼就知道哪些是打开的。
   暗色下 `--qd-on-accent` 是深色墨（见 theme.css），所以浅蓝底上是深字，对比度够。 */
.qd-chip.is-active,
.qd-pill.is-active,
.qd-sort-chip.is-active,
.qd-layer-btn.is-active,
.qd-subtab-btn.is-active,
.qd-seg-btn.is-active {
  background: var(--qd-accent);
  border-color: var(--qd-accent);
  color: var(--qd-on-accent);
  box-shadow: 0 1px 3px color-mix(in srgb, var(--qd-accent) 34%, transparent);
}
.qd-chip.is-active:hover,
.qd-sort-chip.is-active:hover,
.qd-layer-btn.is-active:hover,
.qd-subtab-btn.is-active:hover,
.qd-seg-btn.is-active:hover {
  background: var(--qd-accent-2);
  border-color: var(--qd-accent-2);
  color: var(--qd-on-accent);
}

/* 主操作（一屏只留一两处）：实心强调色，承担"最重要的那一下" */
.qd-mini-btn.is-primary,
.qd-mini-btn.is-active,
.qd-chip.is-primary {
  background: var(--qd-accent);
  border-color: var(--qd-accent);
  color: var(--qd-on-accent);
  box-shadow: 0 1px 3px color-mix(in srgb, var(--qd-accent) 32%, transparent);
}
.qd-mini-btn.is-primary:hover,
.qd-mini-btn.is-active:hover,
.qd-chip.is-primary:hover {
  background: var(--qd-accent-2);
  border-color: var(--qd-accent-2);
  color: var(--qd-on-accent);
}

.qd-chip:disabled,
.qd-mini-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  box-shadow: none;
}

/* 「地图控件」按钮：与其余控件同族，只多一个箭头（展开时箭头朝上、字色转强调） */
.qd-map-controls {
  padding: 0 9px;
}
.qd-map-controls-icon { font-size: 12px; line-height: 1; }
.qd-map-controls-caret { font-style: normal; font-size: 10px; line-height: 1; }
.qd-map-controls[data-open='1'] {
  background: var(--qd-ctl-on-bg);
  border-color: var(--qd-ctl-on-bd);
  color: var(--qd-accent);
}

/* 控件统一高度由 `--qd-ctl-h` 给出（第六轮：24px → 26px，顶栏与面板里的控件同高同基线；
   旧版这里写死 24px，会盖掉上面那层的令牌，故删除） */
.qd-topbar-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }

/* ==========================================================================
   ★ 第五轮（§4）「地图控件」弹出面板
   --------------------------------------------------------------------------
   位置：`.qd-map-ctrl` 是 position:relative，面板绝对定位挂在按钮**正下方**并右对齐；
   层级：z-index 55 —— **低于居中弹框（60）**、高于其余卡片（10）与问答层（40）；
   观感：暗色玻璃底（`--qd-sfc-strong` + blur）与左右栏卡片同一套；
   关闭：点外部 / Esc（见 QatarDemoHud 的 onDocPointerDownCapture / onDocKeydown）。
   ========================================================================== */
.qd-map-ctrl { position: relative; display: inline-flex; flex-shrink: 0; }

/* ★第九轮（用户：「路灯照明那个控件样式优化一下，现在看着有点奇怪」）
   --------------------------------------------------------------------------
   原来这一行是"标签 + 三枚 `.qd-chip qd-layer-btn` + 一枚 `.qd-light-state` 小字"：
   · 三枚 chip 走的是**图层开关**那套（`justify-content: flex-start` 的 2 列网格），
     放进 `is-row` 里既不占满也不是分段控件，看着像"三个没对齐的按钮"；
   · 那枚状态字和 chip **同级**孤立在右边，既不是控件也不是标签，最容易读成"第四枚按钮"。
   现在：
   · 三档 = **一个分段控件**（`.qd-light-seg`，与顶栏 2D/3D 的 `.qd-view-toggle` 同一形制：
     底槽 `--qd-ctl-track` + 1px 描边 + 内 2px 边距 + 浮起小块），选中块与全屏选中态同一套；
   · 状态 = **一个 6px 圆点 + 两个字的轻提示**（`.qd-light-state` 收紧成"点 + 小字"，
     不再和 chip 抢视觉权重），`margin-inline-start: auto` 贴右边缘。
   颜色只用 `--qd-*` 令牌 ⇒ 深浅两套主题都正常，也不会出现 Element Plus 默认蓝。 */
.qd-light-row { justify-content: flex-start; gap: 8px; }

.qd-light-seg {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  height: calc(var(--qd-ctl-h) + 2px);
  box-sizing: border-box;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-ctl-track);
  box-shadow: var(--qd-ctl-shadow);
  flex: 0 0 auto;
}
.qd-light-seg-btn {
  min-width: 0;
  padding: 0 10px;
  border: none;
  border-radius: var(--qd-ctl-r-sm);
  background: transparent;
  color: var(--qd-ctl-fg);
  font-family: inherit;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.01em;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
  transition: background var(--qd-ctl-ease), color var(--qd-ctl-ease), box-shadow var(--qd-ctl-ease);
}
.qd-light-seg-btn:hover:not(.is-active) { color: var(--qd-ctl-fg-hover); }
/* 选中块与全屏选中态**同一套**（实心强调色 + on-accent 文字）—— 不再有第二套视觉答案 */
.qd-light-seg-btn.is-active {
  background: var(--qd-accent);
  color: var(--qd-on-accent);
  box-shadow: 0 1px 3px color-mix(in srgb, var(--qd-accent) 34%, transparent);
}
.qd-light-seg-btn:focus-visible {
  outline: none;
  box-shadow: 0 0 0 2px var(--qd-ctl-ring);
}

/* 「当前状态」：小圆点 + 极短状态字（不是一枚按钮，所以不画边框、不吃 hover） */
.qd-light-state {
  margin-inline-start: auto;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: 0 0 auto;
  padding: 0;
  color: var(--qd-sub);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.02em;
  white-space: nowrap;
  cursor: default;
}
.qd-light-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--qd-sub);
  opacity: 0.5;
}
.qd-light-state[data-night='1'] { color: var(--qd-accent); }
.qd-light-state[data-night='1'] .qd-light-dot {
  background: var(--qd-accent);
  opacity: 1;
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--qd-accent) 22%, transparent);
}
.qd-map-panel {
  position: absolute;
  top: calc(100% + 6px);
  inset-inline-end: 0;
  z-index: 55;
  display: flex;
  flex-direction: column;
  gap: 8px;
  /* 面板加宽到 296px（原 268px）：里面那一行要同时放「上色口径下拉（≥104px）」+「底图按钮」，
     268px 减去内边距只剩 ~240px，两件东西挤在一起时下拉会被压到只剩一个箭头。 */
  width: 296px;
  padding: 10px;
  box-sizing: border-box;
  border-radius: 12px;
  border: 1px solid var(--qd-line);
  background: var(--qd-sfc-strong);
  box-shadow: var(--shadow-lg);
  backdrop-filter: blur(12px);
  pointer-events: auto;
}
.qd-map-panel-block { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
/* ★ 允许换行：窄到放不下时「底图按钮」换到下一行，而不是把上色口径下拉挤扁。
   （下拉被挤扁时 EP 的选项面板会一起变窄 ⇒ 选项被压成"一行一个字"的竖排，用户实测截图） */
.qd-map-panel-block.is-row {
  flex-direction: row;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  row-gap: 6px;
}
/* 面板内的小标题：统一成"分组标签"口径（10px / 600 / 字距 .06em / 次级色），
   与左栏 `.qd-list-head`、卡头副标题是同一套排版语言 */
.qd-map-panel-label {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--qd-sub);
  opacity: 0.9;
}

/* 图层选择条（点一下真的重推叠加层，见 useQatarLayers）—— 面板内 2 列铺满 */
.qd-layers { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
.qd-layer-btn { justify-content: flex-start; }

/* 面板里的 el-select（QdColorBasis）：与其余控件同高同基线 */
.qd-basis.is-panel { min-width: 0; }
.qd-basis.is-panel .qd-basis-label { font-size: 10px; color: var(--qd-sub); }

/* 顶栏下拉（上色口径 / 底图）——与 chips 同高同族（第六轮：圆角 9px → 令牌圆角 8px） */
.qd-select {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 9px;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-sfc);
  box-shadow: var(--qd-ctl-shadow);
  font-family: inherit;
  font-size: 11.5px;
  color: var(--qd-ink);
}
.qd-select-label { font-size: 10px; color: var(--qd-sub); }
.qd-select-input { border: none; background: transparent; font-family: inherit; font-size: 11.5px; font-weight: 600; color: var(--qd-ink); }
.qd-select.is-fixed { cursor: not-allowed; opacity: 0.6; font-weight: 600; }

/* ---- 分段开关（语言 EN/AR · 视图 2D/3D）----------------------------------------
   第六轮：从"胶囊里塞渐变块"改成**底槽 + 浮起的小块**（后台 UI 那种分段控件）：
   · 底槽 `--qd-ctl-track` + 1px 描边 + 内 2px 边距；
   · 选中块 = 实心面 + 强调色文字 + 极浅投影（读作"被按下去的那一格"），不再用饱和蓝填充。 */
.qd-lang, .qd-view-toggle {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  height: calc(var(--qd-ctl-h) + 2px);
  box-sizing: border-box;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-ctl-track);
  box-shadow: var(--qd-ctl-shadow);
}
.qd-lang-btn, .qd-view-btn {
  min-width: 34px;
  padding: 0 9px;
  border: none;
  border-radius: var(--qd-ctl-r-sm);
  background: transparent;
  color: var(--qd-ctl-fg);
  font-family: inherit;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.01em;
  cursor: pointer;
  transition: background var(--qd-ctl-ease), color var(--qd-ctl-ease), box-shadow var(--qd-ctl-ease);
}
.qd-lang-btn:hover, .qd-view-btn:hover { color: var(--qd-ctl-fg-hover); }
/* 分段控件的选中块：与全屏选中态同一套（实心强调色） */
.qd-lang-btn.is-active, .qd-view-btn.is-active {
  background: var(--qd-accent);
  color: var(--qd-on-accent);
  box-shadow: 0 1px 3px color-mix(in srgb, var(--qd-accent) 34%, transparent);
}
.qd-meta { display: inline-flex; align-items: baseline; gap: 5px; font-size: 11px; color: var(--qd-sub); }
.qd-meta em { font-style: normal; }
.qd-meta b { font-weight: 700; color: var(--qd-ink); }

/* ==========================================================================
   ★ 第五轮（§1）三栏骨架：左右栏**一直到底**，中间列底部浮着桩号曲线
   --------------------------------------------------------------------------
   栅格（.qd-overlay 里）：
     列 320px / minmax(0,1fr) / 380px，行 42px / minmax(0,1fr)；
     顶栏跨整行占第 1 行，左栏第 1 列、中间列第 2 列、右栏第 3 列都占满第 2 行。
   ⇒ 与改之前（第 3 行是 216px 的底栏）相比，左右栏多出约 190px 可用高度，
     曲线宽度变成"中间列宽度"，左右栏也不再被它挤窄。
   ========================================================================== */
.qd-left, .qd-right {
  pointer-events: auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.qd-left { grid-column: 1; grid-row: 2; }
.qd-right { grid-column: 3; grid-row: 2; overflow: auto; }

/* 中间列容器：只提供"中间列这块矩形"给底部面板定位（无背景、不吃事件 ⇒ 地图照常可拖可点） */
.qd-center {
  grid-column: 2;
  grid-row: 2;
  position: relative;
  min-width: 0;
  min-height: 0;
  pointer-events: none;
}

/* 底栏：**不再横跨整页**，只在中间列内、贴底 190px（设计定稿 §1 的定稿值） */
.qd-bottom {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 190px;
  box-sizing: border-box;
  pointer-events: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
}

/* ==========================================================================
   左栏统一骨架（★ 第四轮立骨架、第五轮补第三段；设计定稿 §2 的**硬性 CSS 口径**）
   --------------------------------------------------------------------------
   现象（用户投诉 ②）："左侧的设施功能/路网功能，我选择了上面的路段或者设施筛选，
   下面的表格我压根看不见 —— 给我好好设计一下"。
   根因：左栏原来是"面板卡片 + 列表"竖向堆叠，卡片区没有限高、列表没有
        `flex: 1 1 0; overflow: auto`，内容一多就把列表挤到视口外面去了。
   口径：`筛选区` / `主列表` / `次列表` 都是 `.qd-left` 的**直接子节点**（`<template v-if>`
        不产生 DOM 节点，所以三标签可以直接在这里分支）：
          · `.qd-filter-zone`   flex:0 0 auto，max-height 108px（自己滚）—— 筛选区
          · `.qd-list-zone`     flex:1 1 0（= 主列表，永远吃掉剩余高度并自己滚）
          · `.qd-list-secondary` flex:0 0 auto，max-height 40%（= 次列表，路网标签下是
                                "该路上的病害点"），**可折叠**
        ⇒ **筛完之后主列表一定还在视口内**，次列表也永远不超过左栏的四成。
   ========================================================================== */
.qd-left {
  display: flex;
  flex-direction: column;
  min-height: 0;
  gap: 8px;
}
.qd-left > .qd-list-zone {
  flex: 1 1 0;
  min-height: 0;
  overflow: auto;
}
.qd-left > .qd-filter-zone {
  flex: 0 0 auto;
  max-height: 108px;
  overflow: auto;
}
/* ★ 第五轮：第三段「次列表」（路网标签 = 该路上的病害点）
   `flex: 0 0 auto` + `max-height: 40%` ⇒ 它永远不超过左栏高度的四成，
   上面的主列表仍占着 `flex: 1 1 0` 的剩余空间（主列表另有 min-height 兜底）。 */
.qd-left > .qd-list-secondary {
  flex: 0 0 auto;
  max-height: 40%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.qd-left > .qd-list-secondary > .qd-list-secondary-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
/* 次列表的表头 = 折叠按钮（整行可点；箭头在右） */
.qd-list-secondary-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 4px;
  width: 100%;
  padding: 0 0 4px;
  border: none;
  border-bottom: 1px solid var(--qd-line);
  background: transparent;
  color: var(--qd-ink);
  font-family: inherit;
  text-align: start;
  cursor: pointer;
}
.qd-list-secondary-title { font-size: 11px; font-weight: 600; color: var(--qd-sub); }
.qd-list-secondary-count { font-size: 10px; color: var(--qd-sub); }
/* 次级列表表头的折叠图标：与卡片折叠按钮**同一形制**（＋／－，CSS 画），
   保证"全大屏折叠语言只有一种"。`data-collapsed` 同时挂在外层与按钮上（既有口径）。 */
.qd-list-secondary-caret {
  margin-inline-start: auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  flex: 0 0 auto;
  border: 1px solid var(--qd-ctl-bd);
  border-radius: var(--qd-ctl-r-sm);
  background: var(--qd-sfc);
  color: var(--qd-sub);
  box-shadow: var(--qd-ctl-shadow);
  font-style: normal;
  transition: background var(--qd-ctl-ease), border-color var(--qd-ctl-ease), color var(--qd-ctl-ease);
}
.qd-list-secondary-head:hover .qd-list-secondary-caret {
  background: var(--qd-ctl-on-bg);
  border-color: var(--qd-ctl-on-bd);
  color: var(--qd-accent);
}
.qd-list-secondary-caret::before,
.qd-list-secondary-caret::after {
  content: '';
  position: absolute;
  background: currentColor;
  border-radius: 1px;
}
.qd-list-secondary-caret { position: relative; }
.qd-list-secondary-caret::before { width: 9px; height: 1.5px; }
.qd-list-secondary-caret::after {
  width: 1.5px;
  height: 9px;
  transition: transform var(--qd-ctl-ease), opacity var(--qd-ctl-ease);
}
.qd-list-secondary-head[data-collapsed='0'] .qd-list-secondary-caret::after {
  transform: scaleY(0);
  opacity: 0;
}
/* 两个区各自成卡（原来卡面由 `.qd-panel` 承担，拆成两区后由它们自己承担） */
.qd-left > .qd-filter-zone,
.qd-left > .qd-list-zone,
.qd-left > .qd-list-secondary {
  box-sizing: border-box;
  padding: 6px 8px;
  border-radius: 12px;
  background: var(--qd-sfc-strong);
  border: 1px solid var(--qd-line);
  box-shadow: var(--shadow-md);
}
/* 列表区：行距 6px（行的视觉高度由下面的 min-height: 44px 保证） */
.qd-left > .qd-list-zone {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
/* 主列表的兜底高度：次列表占满 40% 时，路段列表仍留得住若干行 */
.qd-left > .qd-list-zone { min-height: 120px; }
/* 筛选区里的搜索框吸顶：类别卡在 132px 里滚动时，搜索框始终可见 */
.qd-left > .qd-filter-zone > .qd-input {
  position: sticky;
  top: 0;
  z-index: 2;
  background: var(--qd-sfc);
}
/* 列表里的**分组表头**（路网标签有"道路列表"与"该路段病害"两组）：
   吸顶 + 不参与行距，滚起来时始终知道自己在看哪一组 */
.qd-left > .qd-list-zone > .qd-list-head.is-group:first-child {
  position: sticky;
  top: -6px;
  z-index: 1;
  background: var(--qd-sfc-strong);
}
/* 行高（第六轮：44px → 38px）—— 用户："数据卡片高度太大"。
   44px 是第五轮为"两行文字 + 徽标"定的硬口径，但行内 padding 收紧到 5px、
   字号降到 12/10px 之后，44px 就变成了**纯空白**：一屏只能看到 5~6 行。
   38px = 两行文字（12px×1.25 + 10px×1.25 ≈ 28px）+ 上下各 5px，正好贴住内容。 */
.qd-left > .qd-list-zone > .qd-road-row,
.qd-left > .qd-list-zone > .qd-defect-row {
  flex: 0 0 auto;
  min-height: 38px;
  box-sizing: border-box;
}

/* ==========================================================================
   ★ 第六轮：左栏**分区卡**（标题固定 + 内容独立滚动 + 收起后自适应腾挪）
   --------------------------------------------------------------------------
   用户第 1/3 条：「标题和展开隐藏在一起、**不被滚动条控制**；只需要标题下面的内容滚动；
   左侧收缩展开还要跟右侧一样的自适应」。
   结构（模板里已经是这个形状，6 个 `.qd-zone-body`）：
       .qd-zone   display:flex; flex-direction:column; **overflow:hidden**
       ├─ .qd-zone-head / .qd-list-head / .qd-list-secondary-head   ← 头部：恒在，不滚动
       └─ .qd-zone-body                                             ← **唯一的滚动容器**
   为什么必须换结构、而不是"给头部加 sticky"：sticky 只解决"标题不被滚走"，
   **滚动条仍然横跨整张卡片的高度**（标题那一行旁边照样有滑块）；
   用户要的正是"只有标题下面的内容有滚动条"，所以必须把内容包进独立滚动容器。
   自适应分配：
     · 展开时按各自配额分高度（筛选区按内容长、最多 42%；主列表填充；次列表最多 40%）；
     · 收起时塌成只有标题条（`flex: 0 0 auto`）；
     · **主列表收起时次列表接管填充**（`:has()`）⇒ 无论收哪个都不留空白。
   ========================================================================== */
.qd-left > .qd-zone {
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;              /* 滚动交给 .qd-zone-body，别让整张卡自己滚 */
}
.qd-left > .qd-zone[data-collapsed='1'] { flex: 0 0 auto; max-height: none; }

/* 头部三条（筛选区 / 列表区 / 次列表）统一：不参与滚动 + 与内容之间一条发丝分界线 */
.qd-left > .qd-zone > .qd-zone-head,
.qd-left > .qd-zone > .qd-list-head,
.qd-left > .qd-zone > .qd-list-secondary-head {
  flex: 0 0 auto;
  padding-bottom: 5px;
  margin-bottom: 0;
  border-bottom: 1px solid var(--qd-ctl-bd);
}
/* 内容区：**只有它滚** */
.qd-zone-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-top: 4px;
}
/* 次列表的内容区是它既有那个容器（`v-show` 控制），同样只让它滚 */
.qd-left > .qd-list-secondary > .qd-list-secondary-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-top: 4px;
}
/* 筛选区里的搜索框：进内容区后依旧吸顶（滚类别卡时搜索框始终可见） */
.qd-zone-body > .qd-input {
  position: sticky;
  top: 0;
  z-index: 2;
  flex-shrink: 0;
}
/* 收起态：只留"头"，其余（也就是内容区）隐藏 */
.qd-zone[data-collapsed='1'] > :not(.qd-list-head):not(.qd-list-secondary-head):not(.qd-zone-head) {
  display: none;
}
/* 筛选与类别：按内容长（最多左栏 42%） */
.qd-left > .qd-filter-zone.qd-zone { flex: 0 1 auto; max-height: 42%; }
/* 主列表：默认的"填充者" */
.qd-left > .qd-list-primary.qd-zone { flex: 1 1 0; min-height: 0; }
/* 次列表：默认最多四成；主列表收起时它接管填充 */
.qd-left > .qd-list-secondary.qd-zone { flex: 0 1 auto; max-height: 40%; }
.qd-left:has(> .qd-list-primary.qd-zone[data-collapsed='1']) > .qd-list-secondary.qd-zone[data-collapsed='0'] {
  flex: 1 1 0;
  max-height: none;
}

/* 分区头（筛选区新增的那一行）：标题 + 折叠按钮，排版与右栏卡头、列表分组头同一套 */
.qd-zone-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 0 2px 5px;
  margin-bottom: 4px;
  flex-shrink: 0;
}
.qd-zone-title {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--qd-sub);
}
/* 分区头里的折叠按钮：与卡头那枚同一形制，只是**不绝对定位**（在流内，占位不压标题） */
.qd-zone-head .qd-card-toggle,
.qd-list-head .qd-card-toggle {
  position: static;
  margin-inline-start: auto;
  width: 20px;
  height: 20px;
  flex: 0 0 auto;
}
/* 设施设备列表的表头是 3 列网格：折叠按钮固定落在最后一列 */
.qd-list-head.is-fac { grid-template-columns: repeat(2, minmax(0, 1fr)) auto auto; }
.qd-list-head.is-fac .qd-card-toggle { grid-column: 4; justify-self: end; }

/* ---- 左栏标签（路网 / 病害 / 设施）----------------------------------------------
   第六轮：与顶栏「语言 / 视图」**同一个分段控件形制**（底槽 + 浮起小块的选中态），
   不再用"active 糊一层渐变蓝"——那是全屏最跳的一块，也是用户说"不够高级"的主因。 */
.qd-tabs {
  display: flex;
  gap: 3px;
  padding: 3px;
  border-radius: var(--qd-ctl-r);
  background: var(--qd-ctl-track);
  border: 1px solid var(--qd-ctl-bd);
  box-shadow: var(--qd-ctl-shadow);
  flex-shrink: 0;
}
.qd-tab-btn {
  flex: 1;
  min-height: 26px;
  padding: 0 8px;
  border: none;
  border-radius: var(--qd-ctl-r-sm);
  background: transparent;
  color: var(--qd-ctl-fg);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.01em;
  cursor: pointer;
  transition: background var(--qd-ctl-ease), color var(--qd-ctl-ease), box-shadow var(--qd-ctl-ease);
}
.qd-tab-btn:hover { color: var(--qd-ctl-fg-hover); }
/* 选中标签：与全屏选中态同一套（实心强调色 + on-accent 文字） */
.qd-tab-btn.is-active {
  background: var(--qd-accent);
  color: var(--qd-on-accent);
  box-shadow: 0 1px 3px color-mix(in srgb, var(--qd-accent) 34%, transparent);
}

/* ---- 子标签（病害：AI / 人工巡检；设施：盘点 / 状态 / 链接）----
   ★ 第五轮：尺寸/配色与排序 chips、图层开关**同一套**（统一令牌 + 24px 高），
   这里只留特有的排布（与 `qd-chip` 组规则一致，不重复声明颜色/字号）。 */
.qd-subtabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 6px; flex-shrink: 0; }

/* ---- 搜索框 / 排序 chips ---- */
.qd-input {
  width: 100%;
  height: var(--qd-ctl-h);
  box-sizing: border-box;
  padding: 0 10px;
  margin-bottom: 6px;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-sfc);
  color: var(--qd-ink);
  font-family: inherit;
  font-size: 11.5px;
  box-shadow: var(--qd-ctl-shadow);
  flex-shrink: 0;
  transition: border-color var(--qd-ctl-ease), box-shadow var(--qd-ctl-ease);
}
.qd-input::placeholder { color: var(--qd-sub); opacity: 0.8; }
.qd-input:hover { border-color: var(--qd-ctl-on-bd); }
/* 排序 chips 的形制一律来自上面那层「统一控件层」，这里只留间距与方向箭头 */
.qd-sort-bar { display: flex; gap: 6px; margin-bottom: 6px; flex-shrink: 0; }
.qd-sort-chip i { font-style: normal; margin-inline-start: 3px; }
/* ★ 第五轮：排序 chips 的尺寸/配色一律由上面那组「筛选控件统一令牌」给出，
   这里**只留它自己特有的部分**（间距 + 方向箭头）—— 不再重复声明底/边/字号，
   否则同一控件会有两套来源，又回到"有的按钮不是暗色系"的老问题上。 */
.qd-sort-bar { display: flex; gap: 6px; margin-bottom: 6px; flex-shrink: 0; }
.qd-sort-chip i { font-style: normal; margin-inline-start: 3px; }

/* ---- 分组表头（桩号 / 资产；设备码 / 类型 / 状态）--------------------------------
   第六轮：从"一条实线 + 10px 灰字"改成**排版标签**（无底线、字距拉开、降低对比），
   与卡片头、面板标签同一套语言；列表分隔交给行本身的描边，不再叠两层横线。 */
.qd-list-head {
  display: flex;
  justify-content: space-between;
  gap: 6px;
  padding: 0 2px 5px;
  margin-bottom: 4px;
  border-bottom: none;
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--qd-sub);
  opacity: 0.9;
  flex-shrink: 0;
}
.qd-list-head.is-fac { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)) auto; }

/* ---- 设施类别卡网格（第六轮二次调整：卡**再加高**，用户反馈"高度还是太小"）---------
   第一版：`padding 5/7`、名称 10.5px、数字 13px（每张≈34px）；
   第六轮第一版：最小高 60px、数字 17px —— 用户仍反馈偏小（在 2 列网格里读起来像小标签）。
   现在：**最小高 78px**、内边距 11/12、名称 11.5px、**数字 20px**（`qd-type-count`）、
   数字与"提供方"分成两行（不再挤在同一行），层级 = 名称(次级色小字) → 数字(强调色大字) → 提供方(最浅小字)。
   网格自身仍不滚（滚动交给 `.qd-filter-zone` 分区卡，区卡现在可折叠）。 */
.qd-type-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
  margin-bottom: 7px;
  flex-shrink: 0;
}
.qd-type-card {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 3px;
  min-height: 78px;
  padding: 11px 12px;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-ctl-bg);
  color: inherit;
  font-family: inherit;
  text-align: start;
  cursor: pointer;
  box-shadow: var(--qd-ctl-shadow);
  transition: background var(--qd-ctl-ease), border-color var(--qd-ctl-ease), box-shadow var(--qd-ctl-ease);
}
.qd-type-card:hover { background: var(--qd-ctl-hover-bg); border-color: var(--qd-ctl-on-bd); }
.qd-type-card.is-active {
  background: var(--qd-ctl-on-bg);
  border-color: var(--qd-ctl-on-bd);
  box-shadow: inset 0 0 0 1px var(--qd-ctl-on-bd), var(--qd-ctl-shadow);
}
.qd-type-name { font-size: 11.5px; font-weight: 600; color: var(--qd-sub); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.qd-type-count { font-style: normal; font-size: 20px; font-weight: 700; line-height: 1.15; color: var(--qd-accent); }
.qd-type-unit { font-style: normal; font-size: 10px; font-weight: 600; color: var(--qd-sub); margin-inline-start: 3px; }
.qd-type-meta { display: flex; align-items: baseline; justify-content: space-between; gap: 4px; }
.qd-type-provider { font-size: 9.5px; color: var(--qd-sub); opacity: 0.9; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; text-align: end; }

/* ---- 第三轮：类别卡（点卡 = 按类别过滤设备明细）与卡内排版 --------------------
   卡片本体仍是 `.qd-type-card`（那套观感不变），第三轮只做三件事：
     ① 锚点/交互：`data-role="qd-facility-card"` + `data-code`/`data-count`（规格书 §5），
        第二轮的 `qd-facility-type` 锚点保留在卡内的 `.qd-type-body` 上；
     ② 单位小字（接口给 `unit`，如「台」）跟在 15px 大数字后面（9px、次级色）；
     ③ 选中态：卡底换成次级面 + 强调色描边（与左栏行的选中节奏一致）。 */
.qd-type-body {
  display: flex;
  flex-direction: column;
  gap: 0;
  min-width: 0;
  width: 100%;
}
/* 紧凑卡的"数量 + 提供方"一行（数量左、提供方右对齐截断） */
.qd-type-meta {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  min-width: 0;
}
.qd-type-unit {
  margin-inline-start: 3px;
  font-style: normal;
  font-size: 9px;
  font-weight: 600;
  color: var(--qd-sub);
}
.qd-type-card.is-active {
  border-color: var(--qd-accent);
  background: var(--qd-sfc-2);
}
.qd-type-card.is-active .qd-type-count { color: var(--qd-accent); }

/* ---- 第三轮：设施详情（4 个 KPI 磁贴 + 满灭次数统计）--------------------------
   磁贴配色一律走 `--qd-*` 语义色令牌（浅/深两套都在 .qd-root 上定义，见文件上方）：
   参考图的黄 / 红 / 绿 / 灰 = 接口给的 tone = warn / danger / ok / muted。 */
.qd-fac-asset {
  display: flex;
  align-items: baseline;
  gap: 5px;
  margin: 0 0 7px;
  font-size: 10.5px;
  color: var(--qd-sub);
}
.qd-fac-asset b { font-size: 11.5px; color: var(--qd-ink); }
.qd-fac-asset-sep { color: var(--qd-line); }

.qd-metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
}
.qd-metric-tile {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 6px 7px;
  border-radius: 10px;
  border: 1px solid var(--qd-line);
  /* 底衬取当前 tone 的淡色（color-mix 不支持时退回实心面，不写死颜色） */
  background: var(--qd-sfc);
  background: color-mix(in srgb, var(--qd-tone, var(--qd-accent)) 8%, var(--qd-sfc));
  border-inline-start: 3px solid var(--qd-tone, var(--qd-accent));
}
.qd-metric-tile b { font-size: 15px; line-height: 1.1; color: var(--qd-tone, var(--qd-ink)); }
.qd-metric-tile span { font-size: 9.5px; color: var(--qd-sub); }
.qd-metric-tile[data-tone='warn'] { --qd-tone: var(--qd-warn); }
.qd-metric-tile[data-tone='danger'] { --qd-tone: var(--qd-danger); }
.qd-metric-tile[data-tone='ok'] { --qd-tone: var(--qd-ok); }
.qd-metric-tile[data-tone='muted'] { --qd-tone: var(--qd-muted-ink); }

.qd-fac-energy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin-top: 8px;
  padding: 7px 9px;
  border-radius: 10px;
  border: 1px solid var(--qd-line);
  background: var(--qd-sfc);
}
.qd-fac-energy-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}
.qd-fac-energy-head em { font-style: normal; font-size: 10.5px; color: var(--qd-sub); }
.qd-fac-energy-head b { font-size: 10px; font-weight: 600; color: var(--qd-sub); }
.qd-fac-energy-value { font-size: 17px; font-weight: 700; color: var(--qd-ink); }
.qd-fac-energy-value i {
  margin-inline-start: 4px;
  font-style: normal;
  font-size: 10.5px;
  font-weight: 600;
  color: var(--qd-sub);
}
.qd-fac-kwh { margin-top: 6px; }
.qd-fac-hint { font-size: 10.5px; }

/* 卡片本体：★ 第五轮统一节奏 —— 内边距 10px、圆角 12px（设计定稿 §6.3）。
   注：`.qd-bottom-grid` 仍走这一组底/边/圆角，但它自己那条 190px 高度由 `.qd-bottom` 决定。 */
.qd-panel, .qd-card, .qd-bottom-grid {
  background: var(--qd-sfc-strong);
  border: 1px solid var(--qd-line);
  border-radius: 12px;
  box-shadow: var(--shadow-md);
  padding: 10px;
  min-height: 0;
  box-sizing: border-box;
}
.qd-panel { display: flex; flex-direction: column; min-height: 0; }
.qd-panel.is-defects { flex: 1; }

/* ==========================================================================
   ★ 第五轮（§6.1）大标题**不透明**
   --------------------------------------------------------------------------
   用户原话："`Mesh cracking · K0+431` 那种大标题是透明底、压在地图上，观感差"。
   口径（设计定稿 §6.1 逐字）：`background: var(--qd-sfc-strong); border-bottom: 1px solid var(--qd-line);`
   —— 浅色下是 rgba(255,255,255,.96)、深色下是 rgba(14,22,38,.92)，两者 α 都 ≥ 0.5，
   所以"压在地图上透出地图"这件事从根上没了（验收 §7-7 直接读计算样式的 alpha）。
   ========================================================================== */
.qd-panel-title {
  display: flex;
  flex-direction: column;
  gap: 1px;
  margin-bottom: 8px;
  padding: 6px 8px;
  border-radius: 10px;
  border-bottom: 1px solid var(--qd-line);
  background: var(--qd-sfc-strong);
  flex-shrink: 0;
}
.qd-panel-title-main { font-family: var(--font-heading); font-size: 13px; font-weight: 700; color: var(--qd-ink); }
.qd-panel-title-sub { font-size: 10.5px; color: var(--qd-sub); }

/* ==========================================================================
   ★ 第五轮（§6.2/§6.3）小卡骨架：卡头（可折叠）+ 卡体
   --------------------------------------------------------------------------
   由 `QdCard.vue` 渲染，样式在这里（本文件是**非 scoped 全局块**，子组件的
   `qd-*` 类名本来就靠它；scoped 样式到不了子组件内部）。
   统一节奏（设计定稿 §6.3，"不要一个大一个小"）：
     · 卡片间距 8px、内边距 10px、圆角 12px、卡头字号 12px —— 一条都不许各自为政；
     · 高度成比例：雷达/条形 ≥ 160px、文本类 ≥ 72px、表格类 ≤ 240px（见下面的 `is-*`）；
     · **右栏统一滚动**（`.qd-right { overflow: auto }`），卡内不各自滚
       —— 唯一例外是表格类（行数会随路段长度长到很大），它按 §6.3 的"≤ 240px"上限内滚。
   ========================================================================== */
/* 卡头 = **一整条不透明标题带**（设计定稿 §6.1 的原文口径）：
   `background: var(--qd-sfc-strong)` + `border-bottom: 1px solid var(--qd-line)`。
   为什么用负边距铺满卡片一圈：卡片内边距是 10px，卡头负边距 -10px 后正好与卡片
   左右上三条边齐平 —— 看起来是"卡片自己的标题带"，而不是"卡片里又塞了一张小卡"；
   同时它让计算样式里的 background-color 是**实色**（验收 §7-7 直接读 alpha ≥ 0.5），
   而不是继承父级（继承的话 backgroundColor 会是 rgba(0,0,0,0)）。
   弹框里的紧凑卡（padding 6/9）另有覆盖，见 `.qd-modal .qd-card-head`。 */
.qd-card-head {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 1px;
  margin: -10px -10px 6px;
  padding: 6px 10px;
  /* 右上角给折叠箭头留位（箭头是绝对定位，不参与卡头排版 ⇒ 卡片高度只多这一条标题带） */
  padding-inline-end: 34px;
  border-bottom: 1px solid var(--qd-line);
  border-radius: 11px 11px 0 0;
  background: var(--qd-sfc-strong);
  cursor: pointer;
}
.qd-card-head.is-row { flex-direction: row; align-items: center; gap: 8px; }
.qd-card-head.is-row .qd-card-sub { margin-inline-end: auto; }
/* ★ 第六轮：横排卡头**不许换行** —— 用户反馈「路况 LCMS 评分 / 8 条路段·低于阈值 2 条」那类标题
   在 380px 的右栏里被挤成两三行，看着很碎。规则：标题与右侧控件占固定宽度（nowrap），
   副标题吃掉剩余空间、超出用省略号 —— 一行之内解决，永远只有一行高度。 */
.qd-card-head.is-row h3 { flex: 0 0 auto; white-space: nowrap; }
.qd-card-head.is-row .qd-card-sub {
  flex: 1 1 auto;
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-variant-numeric: tabular-nums;
}
.qd-card-head.is-row > :last-child { flex: 0 0 auto; }
.qd-card-head h3 { margin: 0; font-family: var(--font-heading); font-size: 12px; font-weight: 700; color: var(--qd-ink); }
.qd-card-sub { font-size: 10.5px; color: var(--qd-sub); }

/* 折叠按钮（第六轮：`▾/▸` 字符 → **CSS 画的 +/−**，用户第 2 条要求）----------------------
   为什么不用箭头字符：字符号在不同字体/字号下基线不齐，且"展开态=▾"读起来像"还能往下滚"。
   +/− 是后台 UI 里最常见的折叠语义："＋ 展开 / − 收缩"，一眼就懂。
   实现：一个 11×11 的 `<i>`，用 ::before/::after 画两条 1.5px 的杠；
   **竖杠 scaleY(0) 就是减号** —— 靠 `[data-collapsed]` 切换，天然带过渡动画（不做 JS 动画）。
   形制与全屏其余控件同族（同令牌圆角/描边/投影），静止时克制，hover 才转强调色。 */
.qd-card-toggle {
  position: absolute;
  top: 5px;
  inset-inline-end: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 1px solid var(--qd-ctl-bd);
  border-radius: var(--qd-ctl-r-sm);
  background: var(--qd-sfc);
  color: var(--qd-sub);
  box-shadow: var(--qd-ctl-shadow);
  cursor: pointer;
  transition: background var(--qd-ctl-ease), border-color var(--qd-ctl-ease), color var(--qd-ctl-ease);
}
.qd-card-toggle:hover {
  background: var(--qd-ctl-on-bg);
  border-color: var(--qd-ctl-on-bd);
  color: var(--qd-accent);
}
.qd-card-toggle i {
  position: relative;
  display: block;
  width: 11px;
  height: 11px;
}
.qd-card-toggle i::before,
.qd-card-toggle i::after {
  content: '';
  position: absolute;
  inset-inline-start: 50%;
  inset-block-start: 50%;
  background: currentColor;
  border-radius: 1px;
  transform: translate(-50%, -50%);
}
/* 横杠：恒在（减号的那一横） */
.qd-card-toggle i::before { width: 11px; height: 1.5px; }
/* 竖杠：展开时缩到 0 ⇒ 加号变减号（收缩态才是 ＋ = "点它可以展开"） */
.qd-card-toggle i::after {
  width: 1.5px;
  height: 11px;
  transition: transform var(--qd-ctl-ease), opacity var(--qd-ctl-ease);
}
.qd-card-toggle[data-collapsed='0'] i::after { transform: translate(-50%, -50%) scaleY(0); opacity: 0; }

/* 卡体：**不自己滚**（滚交给右栏整列），只做高度节奏 */
.qd-card-body { min-width: 0; }
.qd-card-body.is-chart { min-height: 160px; }
.qd-card-body.is-text { min-height: 72px; }
.qd-card-body.is-table { max-height: 240px; overflow: auto; }

.qd-road-list, .qd-defect-list { overflow: auto; min-height: 0; display: flex; flex-direction: column; gap: 5px; }
.qd-road-list { max-height: 32vh; flex-shrink: 0; }

/* 数据行（路段 / 病害 / 设备）：第六轮**收紧**——用户："数据卡片高度太大"。
   旧值 `padding: 7px 9px` + `gap: 2px` + 圆角 10px，一屏只能放 5~6 行；
   新值 5px 内边距 + 1px 行内间距 + 令牌圆角：同样信息量下多出约 1.5 行可见高度，
   并且与上面的"加高后的统计卡"形成明确的主次（统计卡厚、数据行薄）。 */
.qd-road-row, .qd-defect-row {
  display: flex;
  flex-direction: column;
  gap: 1px;
  width: 100%;
  text-align: start;
  padding: 5px 9px;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-sfc);
  color: inherit;
  font-family: inherit;
  cursor: pointer;
  box-shadow: var(--qd-ctl-shadow);
  transition: background var(--qd-ctl-ease), border-color var(--qd-ctl-ease);
}
.qd-road-row:hover, .qd-defect-row:hover { background: var(--qd-ctl-hover-bg); }
.qd-road-row.is-active, .qd-defect-row.is-active {
  border-color: var(--qd-accent-2);
  background: var(--qd-ctl-on-bg);
  box-shadow: inset 0 0 0 1px var(--qd-ctl-on-bd);
}
.qd-road-name { font-size: 12px; font-weight: 700; line-height: 1.25; }
.qd-road-org { font-size: 10px; color: var(--qd-sub); line-height: 1.25; }
.qd-road-line { display: flex; align-items: center; justify-content: space-between; gap: 6px; line-height: 1.3; }
.qd-road-badges { display: inline-flex; gap: 4px; flex-shrink: 0; }
/* 两个分数徽标：按分档上色（分档阈值与地图色带同一套，见 useQatarLayers.TIER_RULES）
   ★ 第五轮：常态底从全局 `--color-muted` 换成本页令牌 `--qd-sfc-2`（§3 的口径）。 */
.qd-score-badge {
  padding: 1px 6px;
  border-radius: 999px;
  border: 1px solid var(--qd-line);
  background: var(--qd-sfc-2);
  color: var(--qd-sub);
  font-size: 9.5px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
/* ★第八轮：分数类口径的分档改成后端 5 档等级（优/良/中/次/差，JTG 5210）
   ⇒ 徽标多了 5 个 grade 键；非分数口径（病害数 / 交通疏导）仍是三档颜色名。 */
.qd-score-badge[data-tier='excellent'] { background: rgba(23, 153, 63, 0.14); color: #0f7a30; border-color: rgba(23, 153, 63, 0.42); }
.qd-score-badge[data-tier='good'] { background: rgba(69, 199, 92, 0.16); color: #2f8f43; border-color: rgba(69, 199, 92, 0.42); }
.qd-score-badge[data-tier='fair'] { background: rgba(245, 193, 17, 0.18); color: #8d6b00; border-color: rgba(245, 193, 17, 0.42); }
.qd-score-badge[data-tier='poor'] { background: rgba(245, 119, 20, 0.16); color: #a35107; border-color: rgba(245, 119, 20, 0.42); }
.qd-score-badge[data-tier='bad'] { background: rgba(227, 48, 41, 0.15); color: #a81f1a; border-color: rgba(227, 48, 41, 0.42); }
.qd-score-badge[data-tier='green'] { background: rgba(34, 197, 94, 0.14); color: #15803d; border-color: rgba(34, 197, 94, 0.4); }
.qd-score-badge[data-tier='yellow'] { background: rgba(245, 159, 0, 0.16); color: #9a6700; border-color: rgba(245, 159, 0, 0.4); }
.qd-score-badge[data-tier='red'] { background: rgba(240, 62, 62, 0.14); color: #b02020; border-color: rgba(240, 62, 62, 0.4); }
.qd-road-metrics { display: flex; flex-wrap: wrap; gap: 8px; font-size: 10.5px; color: var(--qd-sub); }
.qd-road-metrics em { font-style: normal; }

/* 严重度圆点（行尾）：轻 / 中 / 重三色，与地图病害点、巡检点同一套色 */
.qd-sev-dot {
  width: 9px;
  height: 9px;
  flex-shrink: 0;
  margin-inline-start: auto;
  border-radius: 50%;
  display: inline-block;
  background: #94a3b8;
}
.qd-sev-dot[data-severity='light'] { background: #22b8cf; }
.qd-sev-dot[data-severity='medium'] { background: #f59f00; }
.qd-sev-dot[data-severity='severe'] { background: #f03e3e; }
/* 设施状态点（按状态上色，与地图设施点同一套） */
.qd-status-dot {
  width: 9px;
  height: 9px;
  flex-shrink: 0;
  margin-inline-start: auto;
  border-radius: 50%;
  display: inline-block;
  background: #94a3b8;
}
.qd-status-dot[data-status='normal'] { background: #22c55e; }
.qd-status-dot[data-status='warning'] { background: #f59f00; }
.qd-status-dot[data-status='fault'] { background: #e8590c; }
.qd-status-dot[data-status='offline'] { background: #94a3b8; }
.qd-fac-stake { font-size: 10.5px; font-weight: 700; }
.qd-metric-chip { font-size: 9.5px; color: var(--qd-sub); font-variant-numeric: tabular-nums; }

.qd-defect-line { display: flex; align-items: center; gap: 6px; }
.qd-defect-line.is-meta { flex-wrap: wrap; }
.qd-defect-stake { font-size: 11px; font-weight: 700; }
.qd-defect-name { font-size: 12px; }
.qd-defect-road { font-size: 10px; color: var(--qd-sub); }

.qd-badge {
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  /* ★ 第五轮：常态底换成 --qd-sfc-2（与其它控件同族令牌） */
  background: var(--qd-sfc-2);
  color: var(--qd-sub);
  border: 1px solid var(--qd-line);
}
.qd-badge[data-severity='light'] { background: rgba(34, 184, 207, 0.14); color: #0b7285; border-color: rgba(34, 184, 207, 0.4); }
.qd-badge[data-severity='medium'] { background: rgba(245, 159, 0, 0.16); color: #9a6700; border-color: rgba(245, 159, 0, 0.4); }
.qd-badge[data-severity='severe'] { background: rgba(240, 62, 62, 0.14); color: #b02020; border-color: rgba(240, 62, 62, 0.4); }
.qd-badge.is-status[data-status='pending'] { background: rgba(220, 38, 38, 0.1); color: #b02020; }
.qd-badge.is-status[data-status='repaired'], .qd-badge.is-status[data-status='verified'] { background: rgba(22, 163, 74, 0.12); color: #15803d; }

.qd-empty { margin: 4px 0; font-size: 11px; color: var(--qd-sub); }
.qd-note { margin: 6px 0 0; font-size: 10px; line-height: 1.45; color: var(--qd-sub); }
/* 左栏病害列表末尾的"共 N 个病害"：结果数据口径（替代原先的说明性文案），所以加重一档显示 */
.qd-count { margin: 6px 0 0; font-size: 10.5px; font-weight: 700; color: var(--qd-accent); }

/* ---- 右栏卡片 ----
   ★ 第五轮（§6.3）：右栏**统一节奏 + 统一滚动** —— 三层层层都是 8px 间距，
   整列 `.qd-right` 是**唯一**的滚动容器（卡片内部不再各自滚）。 */
.qd-right-inner { display: flex; flex-direction: column; gap: 8px; }
/* 右栏视口（第二轮）：`data-view` 随左栏标签切换成 road|disease|facility */
.qd-right-view { display: flex; flex-direction: column; gap: 8px; }
.qd-stack { display: flex; flex-direction: column; gap: 8px; }
.qd-stack.is-compact { gap: 8px; }

/* 告警清单（设施分析④） */
.qd-alert-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.qd-alert-row { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr) auto; align-items: center; gap: 6px; font-size: 10px; }
.qd-alert-code { font-family: var(--font-mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.qd-alert-type { color: var(--qd-sub); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.qd-alert-sla { font-variant-numeric: tabular-nums; color: var(--qd-accent); font-weight: 700; }

/* 键值表（设备遥测摘要⑤ / 巡检弹框） */
.qd-kv { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px 10px; margin: 0; }
.qd-kv > div { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px dashed var(--qd-line); padding-bottom: 2px; }
.qd-kv dt { font-size: 10px; color: var(--qd-sub); white-space: nowrap; }
.qd-kv dd { margin: 0; font-size: 11px; text-align: end; overflow: hidden; text-overflow: ellipsis; }

.qd-radar { width: 100%; height: auto; max-height: 190px; }
.qd-radar-grid { fill: none; stroke: var(--qd-line); stroke-width: 1; }
.qd-radar-axis { stroke: var(--qd-line); stroke-width: 1; }
.qd-radar-value { fill: rgba(30, 64, 175, 0.22); stroke: var(--qd-accent); stroke-width: 1.4; }
.qd-radar-dot { fill: var(--qd-accent); }
.qd-radar-label { font-size: 9px; fill: var(--qd-ink); text-anchor: middle; }

.qd-bars { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 5px; }
.qd-bar-row { display: grid; grid-template-columns: 66px 1fr 40px; align-items: center; gap: 6px; font-size: 10.5px; }
.qd-bar-label { color: var(--qd-sub); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.qd-bar-track { height: 7px; border-radius: 999px; background: var(--qd-track); overflow: hidden; }
.qd-bar-track i { display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, #3b82f6, #1e40af); }
.qd-bar-value { text-align: end; font-variant-numeric: tabular-nums; }

.qd-cause-text { margin: 0; font-size: 11.5px; line-height: 1.6; color: var(--qd-ink); }

.qd-plan-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }
.qd-plan-card {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 7px 8px;
  border-radius: 10px;
  border: 1px solid var(--qd-line);
  background: var(--qd-sfc);
  color: inherit;
  font-family: inherit;
  text-align: start;
  cursor: pointer;
}
.qd-plan-card.is-active { border-color: var(--qd-accent-2); background: rgba(59, 130, 246, 0.1); }
.qd-plan-card.is-missing { opacity: 0.62; }
.qd-plan-name { font-size: 11.5px; font-weight: 700; }
.qd-plan-amount { font-size: 12px; font-weight: 700; color: var(--qd-accent); }
.qd-plan-amount em { font-style: normal; font-size: 9.5px; font-weight: 500; }
.qd-plan-amount.is-missing { font-size: 10px; font-weight: 500; color: var(--qd-sub); }
.qd-plan-meta { font-size: 9.5px; color: var(--qd-sub); }

.qd-res-title { margin: 8px 0 4px; font-size: 10.5px; font-weight: 700; color: var(--qd-sub); }
.qd-res-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }
.qd-res-group { border: 1px dashed var(--qd-line); border-radius: 9px; padding: 5px 7px; }
.qd-res-head { font-size: 10.5px; font-weight: 700; }
.qd-res-group ul { list-style: none; margin: 3px 0 0; padding: 0; }
.qd-res-group li { display: flex; justify-content: space-between; gap: 6px; font-size: 10px; }
.qd-res-qty { color: var(--qd-sub); font-variant-numeric: tabular-nums; white-space: nowrap; }
.qd-res-qty em { font-style: normal; }

.qd-chart-wrap { display: flex; flex-direction: column; gap: 3px; }
.qd-chart { width: 100%; height: 96px; }
.qd-chart-grid { stroke: var(--qd-line); stroke-width: 1; stroke-dasharray: 3 4; }
.qd-chart-line { fill: none; stroke-width: 1.7; }
.qd-chart-line.is-dashed { stroke-dasharray: 5 4; }
.qd-c0 { stroke: #1e40af; }
.qd-c1 { stroke: #e8590c; }
.qd-c2 { stroke: #0b7285; }
.qd-c3 { stroke: #7048e8; }
.qd-c4 { stroke: #c2255c; }
.qd-legend { display: flex; flex-wrap: wrap; gap: 8px; font-size: 9.5px; color: var(--qd-sub); }
.qd-legend-item { display: inline-flex; align-items: center; gap: 3px; }
.qd-legend-item em { font-style: normal; color: var(--qd-ink); font-variant-numeric: tabular-nums; }
.qd-legend-dot { width: 8px; height: 2px; border-radius: 2px; display: inline-block; background: currentColor; }
.qd-legend-dot.qd-c0 { background: #1e40af; }
.qd-legend-dot.qd-c1 { background: #e8590c; }
.qd-legend-dot.qd-c2 { background: #0b7285; }
.qd-legend-dot.qd-c3 { background: #7048e8; }
.qd-legend-dot.qd-c4 { background: #c2255c; }
.qd-axis { display: flex; justify-content: space-between; font-size: 9px; color: var(--qd-sub); }

/* ★ 第五轮（§2）：筛选区里的 chips 行（病害标签的「类型 / 严重度」——
   与路网标签的排序 chips 同一套类名（`qd-chip qd-sort-chip`）、同一套尺寸与令牌） */
.qd-chip-bar { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 6px; flex-shrink: 0; }

/* ★ 第五轮：分段按钮的尺寸/配色同样归「筛选控件统一令牌」那组规则，这里只留排布 */
.qd-seg { display: flex; gap: 6px; margin-bottom: 6px; flex-wrap: wrap; }

.qd-table { width: 100%; border-collapse: collapse; font-size: 10.5px; }
.qd-table th, .qd-table td { padding: 4px 5px; border-bottom: 1px solid var(--qd-line); text-align: start; }
.qd-table th { color: var(--qd-sub); font-weight: 600; }
.qd-table .qd-num { text-align: end; font-variant-numeric: tabular-nums; }
.qd-table tr.is-own { background: rgba(59, 130, 246, 0.08); }
.qd-tag { margin-inline-start: 4px; padding: 0 4px; border-radius: 999px; font-size: 9px; background: rgba(59, 130, 246, 0.16); color: var(--qd-accent); }

/* ---- 底部桩号曲线 ---- */
.qd-bottom-grid { display: flex; flex-direction: column; gap: 2px; height: 100%; }
.qd-stake-wrap { position: relative; flex: 1; min-height: 0; display: flex; flex-direction: column; }
.qd-stake { width: 100%; height: 96px; }
.qd-stake-area { fill: rgba(59, 130, 246, 0.32); stroke: none; cursor: pointer; }
.qd-stake-area.is-active { fill: rgba(30, 64, 175, 0.7); }
.qd-stake-line { stroke: #1e40af; stroke-width: 1.4; }
.qd-stake-dot { fill: #1e40af; cursor: pointer; }
.qd-stake-dot.is-active { fill: #e8590c; r: 4; }
.qd-stake-foot { font-size: 10.5px; color: var(--qd-accent); }

/* ---- 底部面板右上角控件（排序按钮 / 视图切换）-----------------------------------
   第六轮：与顶栏、左栏**共用同一套控件令牌**（高度 --qd-ctl-h、圆角 --qd-ctl-r、
   描边/投影/选中态同族），不再是"底部另有一套 24px + 渐变选中"。 */
.qd-sort-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: var(--qd-ctl-h);
  padding: 0 10px;
  box-sizing: border-box;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-sfc);
  color: var(--qd-ctl-fg);
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.01em;
  white-space: nowrap;
  cursor: pointer;
  box-shadow: var(--qd-ctl-shadow);
  transition: background var(--qd-ctl-ease), border-color var(--qd-ctl-ease), color var(--qd-ctl-ease);
}
.qd-sort-btn i { font-style: normal; font-size: 12px; color: var(--qd-accent); }
.qd-sort-btn:hover { background: var(--qd-ctl-hover-bg); border-color: var(--qd-ctl-on-bd); color: var(--qd-ctl-fg-hover); }
/* 选中态与全屏一致：实心强调色 + on-accent 文字（原来只有一层淡底，看不出排序列） */
.qd-sort-btn.is-active {
  background: var(--qd-accent);
  border-color: var(--qd-accent);
  color: var(--qd-on-accent);
  box-shadow: 0 1px 3px color-mix(in srgb, var(--qd-accent) 34%, transparent);
}
.qd-sort-btn.is-active i { color: var(--qd-on-accent); }

/* 分段视图开关（底部面板：「走势 / 列表」之类）：与顶栏 EN/AR、2D/3D 同一形制 */
.qd-view-switch {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  height: calc(var(--qd-ctl-h) + 2px);
  box-sizing: border-box;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-ctl-track);
  box-shadow: var(--qd-ctl-shadow);
}
.qd-view-switch-btn {
  height: calc(var(--qd-ctl-h) - 2px);
  padding: 0 10px;
  border: none;
  border-radius: var(--qd-ctl-r-sm);
  background: transparent;
  color: var(--qd-ctl-fg);
  font-family: inherit;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.01em;
  white-space: nowrap;
  cursor: pointer;
  transition: background var(--qd-ctl-ease), color var(--qd-ctl-ease), box-shadow var(--qd-ctl-ease);
}
.qd-view-switch-btn:hover { color: var(--qd-ctl-fg-hover); }
.qd-view-switch-btn.is-active {
  background: var(--qd-accent);
  color: var(--qd-on-accent);
  box-shadow: 0 1px 3px color-mix(in srgb, var(--qd-accent) 34%, transparent);
}

/* LCMS 雷达容器：EChart 自带高度（164px），这里只保证宽度撑满 */
.qd-lcms-radar { display: flex; flex-direction: column; }
.qd-lcms-radar-chart { width: 100%; }

/* ---- 居中弹框 ---- */
.qd-backdrop {
  position: absolute;
  inset: 0;
  z-index: 60;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(15, 36, 71, 0.32);
  padding: 24px;
  box-sizing: border-box;
  pointer-events: auto;
}
.qd-modal {
  /* ★ 加宽（展示优化）：1920 宽取 1560px；1440 宽取 1440-88=1352px（两侧各留 44px，不贴边）。
     原来 min(1180px, 94vw) 太窄 —— 右侧 5 个分析模块只能竖排，于是必须靠内部滚动才放得下。
     为什么留 88px 而不是 64px：验收脚本 check_modal_centered 要求弹框宽度 < 视口宽度的一半的
     1.9 倍（1440 → 1368px），1376px 会踩线，所以留出 16px 余量。 */
  width: min(1560px, calc(100vw - 88px));
  /* 高度上限 = 视口减去遮罩内边距（.qd-backdrop padding 24px）：内容靠多列栅格一次放下，
     弹框内不再留滚动区。 */
  max-height: calc(100vh - 48px);
  display: flex;
  flex-direction: column;
  background: var(--qd-sfc);
  border: 1px solid var(--qd-line);
  border-radius: 16px;
  box-shadow: var(--shadow-xl);
  overflow: hidden;
}
/* 路段弹框比病害弹框略窄（没有右侧那 5 个分析模块），仍然远宽于原来的 980px */
.qd-modal-segment { width: min(1420px, calc(100vw - 88px)); }
/* 人工巡检弹框（第二轮）：单列字段 + 现场备注，居中口径与其余弹框一致（.qd-backdrop = 60） */
.qd-modal-manual { width: min(980px, calc(100vw - 88px)); }
.qd-modal-manual .qd-modal-body.is-single {
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow-y: auto;
}
.qd-modal-manual .qd-fields.is-single { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.qd-modal-head {
  flex: 0 0 auto;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 16px;
  border-bottom: 1px solid var(--qd-line);
  background: linear-gradient(180deg, var(--qd-sfc-2), var(--qd-sfc));
}
.qd-modal-head h2 { margin: 0; font-family: var(--font-heading); font-size: 15.5px; color: var(--qd-ink); }
.qd-modal-sub { margin: 2px 0 0; font-size: 11.5px; color: var(--qd-sub); }
.qd-modal-body {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
  gap: 12px 14px;
  padding: 12px 14px 14px;
  align-content: start;
  /* ★ 弹框内容一律靠"加宽 + 多列栅格"一次放下：这里**不留内部滚动区**，
     所以是 overflow:hidden 而不是 auto（超高时宁可压缩字号/行高，见下面的紧凑刻度）。 */
  overflow: hidden;
}
.qd-modal-body > * { min-width: 0; }
/* 右侧不再自己滚动 —— 原先 `.qd-modal-right { overflow: auto }` 就是那个滚动条的来源 */
.qd-modal-right { min-width: 0; }

/* ---- 病害弹框版面：左[照片 + 字段] · 右[成因分析 5 卡改成 2 列栅格] ----
   ★ 2026-09 浏览器实测修正（量到 .qd-modal-body overflowY:hidden、scrollHeight 752 >
     clientHeight 695 ⇒ 底部 57px 被硬裁掉、滚不到）：根因是"跨 2 列"的方案卡在自动排布下
     会把演化卡挤到第 4 行，第 2 行右格与第 4 行左格全空 —— 白白多出一整行 ≈124px。
     故这里改成**显式定位**：radar / confidence 第 1 行，cause / evolution 第 2 行，
     plans 第 3 行跨 2 列。既不留空格子，也把高度压回可用区间。
     显式定位对数据缺失是安全的：5 张卡都是静态 section（内部各自渲染空态），永远存在。 */
.qd-modal-disease .qd-modal-body { grid-template-columns: minmax(0, 0.86fr) minmax(0, 1.14fr); }
.qd-modal-disease .qd-modal-right .qd-stack {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  align-content: start;
}
.qd-modal-disease .qd-modal-right [data-role='qd-panel-radar'] { grid-column: 1; grid-row: 1; }
.qd-modal-disease .qd-modal-right [data-role='qd-panel-confidence'] { grid-column: 2; grid-row: 1; }
.qd-modal-disease .qd-modal-right [data-role='qd-panel-cause'] { grid-column: 1; grid-row: 2; }
.qd-modal-disease .qd-modal-right [data-role='qd-panel-evolution'] { grid-column: 2; grid-row: 2; }
/* 方案与投入清单是最宽的一张卡：独占第 3 行、四类投入排 4 列 —— 又压掉 ~100px 高度，
   也给"工具 / 器械 / 材料 / 人力"四组留出足够宽度。 */
.qd-modal-disease .qd-modal-right [data-role='qd-panel-plans'] {
  grid-column: 1 / -1;
  grid-row: 3;
}
.qd-modal-disease .qd-modal-right [data-role='qd-panel-plans'] .qd-res-grid {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

/* ---- 路段弹框版面：左[字段(2 列) + 等级/指标并排] · 右[轨迹图片轮播] ---- */
.qd-modal-segment .qd-modal-body { grid-template-columns: minmax(0, 1.02fr) minmax(0, 1fr); }
.qd-modal-segment .qd-modal-left {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 12px;
  align-content: start;
}
.qd-modal-segment .qd-modal-left .qd-fields {
  grid-column: 1 / -1;
  /* 字段保持 2 列（不是 3 列）：管理单位名（"Ashghal – Roads Maintenance Dept."）在 3 列下
     会被 dd 的 text-overflow: ellipsis 截掉；而弹框高度由右侧轮播决定，这里宽一点不花额外高度。 */
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
/* 评定日期是**结果数据**（保留），只是不再用"小字说明"的样式：与三个指标一起当数据展示 */
.qd-assess { display: flex; align-items: baseline; gap: 6px; margin: 6px 0 0; font-size: 11px; }
.qd-assess em { font-style: normal; color: var(--qd-sub); }
.qd-assess b { font-size: 12px; color: var(--qd-ink); }

/* ---- 弹框内的紧凑刻度（只作用于 .qd-modal，浮层卡片 / 右栏完全不受影响）----
   目的：把每块高度压下来，配合上面的多列栅格做到 1440×900 / 1424×805 等常见视口下
   **既不滚动也不裁切**（浏览器实测口径：.qd-modal-body 的 scrollHeight ≤ clientHeight）。
   ★ 2026-09 按两次实测收敛（视口 1424×805 下 .qd-modal-body 可视 695px）：
       照片上限 320→300→264→**240**；雷达 190→148→132→**120**；演化曲线 96→74→68→**62**；
       轮播图 240→268→**210**（路段弹框最大的一笔）；卡内边距 10/12→8/10→**6/9**；
       字段 gap 5/12→4/10→**3/8**、行高 1.3 + 下沿 2px。
     现状（算术见提交报告）：病害弹框右侧分析栈 ≈520px、正文含内边距 ≈546px，
     对 695px 的可视高度留 ~149px 余量（给 EN/AR 更长文案与换行留的）。 */
.qd-modal .qd-block { margin-top: 0; }
.qd-modal .qd-block h4 { margin-bottom: 4px; font-size: 12px; }
.qd-modal .qd-fields { gap: 3px 8px; }
.qd-modal .qd-fields > div { padding-bottom: 2px; }
.qd-modal .qd-fields dt { font-size: 10px; line-height: 1.3; }
.qd-modal .qd-fields dd { font-size: 11px; line-height: 1.3; }
.qd-modal .qd-photo { margin-bottom: 8px; }
.qd-modal .qd-photo img { max-height: 240px; }
.qd-modal .qd-card { padding: 6px 9px; }
/* ★ 第五轮：弹框里的卡内边距是 6/9（不是 10），所以卡头这条"铺满卡片一圈"的负边距
   必须跟着变 —— 否则标题带会横向/纵向溢出卡片 1~4px。 */
.qd-modal .qd-card-head { margin: -6px -9px 4px; padding: 4px 9px; padding-inline-end: 30px; }
.qd-modal .qd-card-head h3 { font-size: 12px; }
.qd-modal .qd-radar { max-height: 120px; }
.qd-modal .qd-chart { height: 62px; }
.qd-modal .qd-bars { gap: 3px; }
.qd-modal .qd-bar-row { font-size: 10px; }
.qd-modal .qd-cause-text { font-size: 11px; line-height: 1.5; }
.qd-modal .qd-plan-card { padding: 6px 7px; }
.qd-modal .qd-res-title { margin: 6px 0 3px; }
.qd-modal .qd-res-group { padding: 4px 6px; }
.qd-modal .qd-res-group li { font-size: 9.5px; }
.qd-modal .qd-carousel-stage { height: 210px; }
/* 轨迹帧图块：后端每段最多 12 帧（实测 12 帧在加宽后正好一行），所以不再需要滚动区 */
.qd-modal .qd-frames { max-height: none; overflow: visible; }
.qd-icon-btn {
  width: 26px;
  height: 26px;
  border-radius: 8px;
  border: 1px solid var(--qd-line);
  background: var(--qd-sfc);
  color: var(--qd-ink);
  font-family: inherit;
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
}
.qd-icon-btn:disabled { opacity: 0.4; cursor: default; }

.qd-photo { margin: 0 0 10px; border: 1px solid var(--qd-line); border-radius: 12px; overflow: hidden; background: var(--qd-sfc-2); }
/* 兜底（老的非 el-image 用法）：宽度撑满、不裁 —— 具体尺寸交给下面的 el-image 规则 */
.qd-photo img { display: block; width: 100%; object-fit: cover; }
/* ★ 第七轮：弹窗照片**按图片真实宽高比给容器**，不再写死高度。
   用户给了两张图的原始尺寸：
     · 病害详情实拍（阿里图像）1290 × 720 ；
     · 人工巡检现场照片 1600 × 900（在 QdManualModal.vue 里单独覆盖）。
   `aspect-ratio` + `width:100%` ⇒ 容器高度随栏宽自动算出，**图与容器严丝合缝**：
   既不会像定高 260px 那样"图被裁 / 容器多出一块底色"，也不会因为换栏宽而错位。
   同时把 `max-height` 全部解掉 —— 旧规则 `.qd-photo img{max-height:320px}` 与
   `.qd-modal .qd-photo img{max-height:240px}` 会反过来压扁这张按比例排好的图。 */
.qd-photo .qd-photo-img {
  display: block;
  width: 100%;
  height: auto;
  aspect-ratio: 1290 / 720;
  background: var(--qd-ctl-bg-2);
  cursor: zoom-in;              /* 可点击放大（EP 预览层） */
}
.qd-photo .qd-photo-img .el-image__inner {
  width: 100%;
  height: 100%;
  max-height: none !important;
}
.qd-photo .qd-photo-img .el-image__error {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;
  font-size: 11px;
}
/* 路段弹窗的轨迹轮播图同理：el-image 容器要撑满舞台，否则图只占一角 */
.qd-carousel-stage .qd-carousel-img {
  display: block;
  width: 100%;
  height: 100%;
  background: var(--qd-ctl-bg-2);
  cursor: zoom-in;
}
.qd-carousel-stage .qd-carousel-img .el-image__inner {
  width: 100%;
  height: 100%;
}
.qd-photo figcaption { padding: 8px 10px; font-size: 11px; color: var(--qd-sub); }

.qd-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 5px 12px; margin: 0; }
.qd-fields > div { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px dashed var(--qd-line); padding-bottom: 3px; }
.qd-fields dt { font-size: 10.5px; color: var(--qd-sub); white-space: nowrap; }
.qd-fields dd { margin: 0; font-size: 11.5px; text-align: end; overflow: hidden; text-overflow: ellipsis; }
.mono { font-family: var(--font-mono); }

.qd-block { margin-top: 12px; }
.qd-block h4 { margin: 0 0 6px; font-family: var(--font-heading); font-size: 12.5px; color: var(--qd-ink); }
.qd-sev-list { list-style: none; margin: 0; padding: 0; display: flex; gap: 12px; flex-wrap: wrap; }
.qd-sev-list li { display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; }
.qd-sev-list em { font-style: normal; font-weight: 700; }
.qd-sev-dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
.qd-metrics { display: flex; gap: 16px; }
.qd-metrics span { display: flex; flex-direction: column; }
.qd-metrics em { font-style: normal; font-size: 10.5px; color: var(--qd-sub); }
.qd-metrics b { font-size: 17px; font-family: var(--font-heading); }

.qd-carousel-stage {
  height: 240px;
  border: 1px solid var(--qd-line);
  border-radius: 12px;
  overflow: hidden;
  background: var(--qd-sfc-2);
  display: flex;
  align-items: center;
  justify-content: center;
}
.qd-carousel-stage img { width: 100%; height: 100%; object-fit: cover; display: block; }
.qd-carousel-caption { margin: 6px 0 0; font-size: 11px; color: var(--qd-sub); }
.qd-carousel-bar { display: flex; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.qd-play-btn {
  padding: 4px 14px;
  border-radius: 999px;
  border: none;
  background: linear-gradient(135deg, #1e40af, #3b82f6);
  color: var(--qd-on-accent);
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
}
.qd-play-btn:disabled { opacity: 0.5; cursor: default; }
.qd-carousel-state { font-size: 10.5px; color: var(--qd-sub); }
.qd-frames { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 8px; max-height: 74px; overflow: auto; }
.qd-frame-chip {
  width: 24px;
  height: 22px;
  border-radius: 7px;
  border: 1px solid var(--qd-line);
  background: var(--qd-sfc);
  color: var(--qd-sub);
  font-family: inherit;
  font-size: 10.5px;
  cursor: pointer;
}
.qd-frame-chip.is-active { background: linear-gradient(135deg, #1e40af, #3b82f6); color: var(--qd-on-accent); border-color: transparent; }

/* ---- 悬浮问答 ---- */
.qd-ask {
  position: absolute;
  inset-inline-end: 22px;
  bottom: 200px;
  /*
   * 本页自带的精简问答**已下线**（现复用主屏 AskWidget，见 `.qd-ask-scope`）。
   * 这里留 40 = 与问答层同档、且**低于居中弹框(60)**：
   * 万一以后有人复用 `.qd-ask*` 这套类名，也不会出现"问答浮层盖住弹框"的层级事故。
   */
  z-index: 40;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 8px;
  pointer-events: none;
}
.qd-ask > * { pointer-events: auto; }
.qd-ask-panel {
  width: 336px;
  max-height: 62vh;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border-radius: 16px;
  background: var(--qd-sfc-strong);
  border: 1px solid var(--qd-line);
  box-shadow: var(--shadow-xl);
}
.qd-ask-head { display: flex; align-items: center; justify-content: space-between; }
.qd-ask-title { font-family: var(--font-heading); font-size: 13px; font-weight: 700; color: var(--qd-ink); }
.qd-ask-log { overflow: auto; max-height: 26vh; display: flex; flex-direction: column; gap: 6px; }
.qd-ask-q { margin: 0; font-size: 11.5px; font-weight: 700; color: var(--qd-ink); }
.qd-ask-a { margin: 0; font-size: 11.5px; line-height: 1.6; white-space: pre-wrap; color: var(--qd-ink); }
.qd-ask-thinking { margin: 0; font-size: 11px; color: var(--qd-sub); }
.qd-ask-error { margin: 0; font-size: 11px; color: var(--color-destructive); }
.qd-ask-examples-title { margin: 0; font-size: 10.5px; color: var(--qd-sub); }
.qd-ask-examples { display: flex; flex-direction: column; gap: 5px; }
.qd-ask-example {
  text-align: start;
  padding: 6px 9px;
  border-radius: 9px;
  border: 1px solid var(--qd-line);
  background: var(--qd-sfc);
  color: inherit;
  font-family: inherit;
  font-size: 11px;
  cursor: pointer;
}
.qd-ask-example:hover { background: var(--color-muted); }
.qd-ask-bar { display: flex; gap: 6px; }
.qd-ask-input {
  flex: 1;
  min-width: 0;
  padding: 6px 9px;
  border-radius: 9px;
  border: 1px solid var(--qd-line);
  font-family: inherit;
  font-size: 11.5px;
  color: var(--qd-ink);
}
.qd-ask-send {
  padding: 6px 12px;
  border-radius: 9px;
  border: none;
  background: linear-gradient(135deg, #1e40af, #3b82f6);
  color: var(--qd-on-accent);
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 700;
  cursor: pointer;
}
.qd-ask-foot { margin: 0; font-size: 9.5px; color: var(--qd-sub); }
.qd-ask-ball {
  width: 48px;
  height: 48px;
  border-radius: 50%;
  border: none;
  background: linear-gradient(135deg, #1e40af, #3b82f6);
  color: var(--qd-on-accent);
  font-family: var(--font-heading);
  font-size: 19px;
  font-weight: 700;
  cursor: pointer;
  box-shadow: var(--shadow-lg);
}

/* ---- 路段弹框入口 ---- */
.qd-segment-entry {
  position: absolute;
  inset-inline-start: 342px;
  bottom: 210px;
  z-index: 30;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--qd-line);
  background: var(--qd-sfc-strong);
  color: var(--qd-accent);
  font-family: inherit;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  box-shadow: var(--shadow-md);
  pointer-events: auto;
}

/* ---- 问答浮层作用域（★ 本页只用它调「位置 + 层级」，观感一律归 globe-hud.css / theme.css）----
   AskWidget 的每条样式都挂在 `.globe-hud …` 下：globe-hud.css 把 --hud-* 令牌定义在
   .globe-hud 上（globe-hud.css:16-67），theme.css 的深/浅两套令牌（:145 / :96）与
   一批 `.globe-hud .hud-ask-*` 细节同样以 .globe-hud 为锚 —— 而本页根容器是 .qd-root，
   所以模板里给它套了一层 .globe-hud（透明、pointer-events:none，不遮地图）。
   这里只覆盖两件事：
   1) 层级 z-index:40 —— .qd-overlay 是 10、.qd-segment-entry 是 30、居中弹框遮罩
      .qd-backdrop 是 60 ⇒ 取 40：问答压得住普通卡片，又会被弹框遮罩盖住
      （保持"居中弹框最高"的既有口径）。本层仍整体处于 .qd-root（z-index:4）之内，
      启动遮罩（.globe-root .globe-overlay，**z-index:200**）依旧能盖住它。
   2) 锚点 —— .hud-ask 的 right/bottom 是按**主屏两列布局**算的
      （right = --hud-side + --hud-col-w + --hud-gap），而本页 .qd-overlay 网格是
      320px / 1fr / 380px + 10px 内边距 + 10px 间隙。把三个变量对齐本页网格后
      （10 + 380 + 10 = 400px），收起态圆钮正好落在右栏左侧 10px 的空白地图区：
      既不压右栏卡片，也不压底部卡（bottom = 10 + 176 + 10 = 196px，比底部卡上沿高 10px）。
      阿语（RTL）下网格会镜像、物理右侧换成本页左栏（宽 320px，只占 330px），
      400px > 330px ⇒ 这一组数值在 RTL 下横向同样不压卡片（竖向另见下面
      `.qd-root[dir='rtl'] .qd-ask-scope` 的防御性上移）。
      ★ 展开态面板仍恒贴视口右下角 12px：.hud-ask-panel 的负偏移用的就是这同一组变量，
        两个 calc 互相抵消（与主屏行为一致，面板会盖住右栏卡片 —— 主屏也是这个取舍）。
   ★ 为什么用两个类（.qd-root .qd-ask-scope）而不是单类：globe-hud.css 的矮屏
     媒体查询 `@media (max-height:800px){ .globe-hud { --hud-col-w / --hud-bottom-h …} }`
     与它的基础规则同为单类权重，而该文件是组件 import 进来的、注入顺序不受本文件控制
     （theme.css 头部也记录了这一点）；提高一层权重就不必依赖顺序，也不用写 !important。 */
.qd-root .qd-ask-scope {
  z-index: 40;
  --hud-side: 10px;
  --hud-col-w: 380px;
  --hud-gap: 10px;
  /* ★ 第五轮：底栏不再是"第 3 行的 216px"，而是**中间列内贴着底边的 190px 浮层**，
     所以这里改成 10 + 190 + 10 = 210px（= 底栏上沿 + 10px 间隙）——
     与 `.qd-map-boot{bottom}` / `.qd-segment-entry{bottom}` **同值**，三处必须一起改。 */
  --hud-bottom-h: 210px;
}

/* ---- 阿语（RTL）下的防御性上移 ----
   为什么需要：RTL 时 .qd-overlay 网格镜像 ⇒ 物理右侧变成 320px 宽的本页左栏（只占 330px），
   而 `.qd-segment-entry` 用的是 `inset-inline-start: 342px`，镜像后落到**物理右侧 342px 起**、
   底边同样在 210px —— 与收起态圆钮所在带位（距右 400~476px、距底 196~272px）相交。
   （仅当"已选中路段且无弹框"时该按钮才渲染。）
   处理：只把锚点抬高到 10 + 250 + 10 = 270px ⇒ 圆钮整体上移一档，两个方向都不打架。
   ★ 这是**防御性取值**；若实测仍重叠，
     继续抬高 --hud-bottom-h（例如 300px）即可 —— 只动位置变量，不改任何观感。
   ★ 展开态面板不受影响：.hud-ask-panel 的负偏移用同一组变量，两个 calc 互相抵消，
     面板照旧恒贴视口右下角 12px（与主屏一致）。
   权重 (0,3,0) 高于上面基础规则 (0,2,0) 与 globe-hud.css 的单类媒体查询，与顺序无关。 */
.qd-root[dir='rtl'] .qd-ask-scope {
  --hud-bottom-h: 250px;
}

/* ===========================================================================
   滚动条（★ 追加块，不改上面任何既有规则）
   细、圆角、半透明、悬停加深 —— 与主屏 styles/globe-hud.css 的滚动条规则
   （同文件 227-256 行：.hud-card-body / .hud-ask-body / .hud-modal-body /
   .hud-carousel-strip 的 ::-webkit-scrollbar*）同一套精致度，观感对齐。
   ---------------------------------------------------------------------------
   · 颜色**一律走变量 + 兜底值**，主题任务只要定义同名变量即可接管（无需改本文件）：
       --qd-scroll-track      轨道底色
       --qd-scroll-thumb      拇指
       --qd-scroll-thumb-hover 拇指悬停
     本文件**不定义**这三个变量（那是主题任务的领地），谁在 :root / .qd-root 上定义谁生效；
     没人定义就落到下面 var() 的兜底值（浅色玻璃风：低饱和深蓝）。
   · 覆盖本页**所有**可滚动容器：
       左栏 .qd-road-list / .qd-defect-list、右栏整列 .qd-right、
       轨迹帧条 .qd-frames、旧问答日志 .qd-ask-log、
       弹框 .qd-modal-body / .qd-modal-left / .qd-modal-right（小屏溢出时同样生效）、
       本页复用的主屏 AskWidget 滚动区 .hud-ask-body。
       ★ .hud-ask-body 那条写成 `.qd-ask-scope .hud-ask-body`（两个类，权重 0,2,1），
         一是**只在本页作用域内**生效、不碰主屏，二是权重高于 globe-hud.css 的
         (0,1,1)，从而让本页的问答日志也能吃到 --qd-scroll-* 变量。
   · WebKit（Chrome / Edge / Safari）走 ::-webkit-scrollbar-*：
     槽宽 10px、拇指 3px 透明描边 + content-box 裁剪 ⇒ 视觉上是一条 4px 圆角胶囊。
   · Firefox 等不支持上面伪元素的环境走标准属性，用 @supports 守卫隔开：
     为什么要守卫 —— Chrome 121+ 同时支持两套写法，而标准属性会**压掉**伪元素写法，
     不加守卫会把 Chrome 里那条胶囊条换成系统细条，与主屏观感不一致。
   =========================================================================== */

/* ---- ① 槽宽（横竖一致：10px，其中 6px 是透明描边）---- */
.qd-right::-webkit-scrollbar,
.qd-list-zone::-webkit-scrollbar,
.qd-list-secondary-body::-webkit-scrollbar,
.qd-card-body::-webkit-scrollbar,
.qd-road-list::-webkit-scrollbar,
.qd-defect-list::-webkit-scrollbar,
.qd-frames::-webkit-scrollbar,
.qd-ask-log::-webkit-scrollbar,
.qd-modal-body::-webkit-scrollbar,
.qd-modal-left::-webkit-scrollbar,
.qd-modal-right::-webkit-scrollbar,
.qd-ask-scope .hud-ask-body::-webkit-scrollbar {
  width: 10px;
  height: 10px;
}

/* ---- ② 轨道：一层极淡的蓝底 + 全圆角（而不是系统灰条）---- */
.qd-right::-webkit-scrollbar-track,
.qd-list-zone::-webkit-scrollbar-track,
.qd-list-secondary-body::-webkit-scrollbar-track,
.qd-card-body::-webkit-scrollbar-track,
.qd-road-list::-webkit-scrollbar-track,
.qd-defect-list::-webkit-scrollbar-track,
.qd-frames::-webkit-scrollbar-track,
.qd-ask-log::-webkit-scrollbar-track,
.qd-modal-body::-webkit-scrollbar-track,
.qd-modal-left::-webkit-scrollbar-track,
.qd-modal-right::-webkit-scrollbar-track,
.qd-ask-scope .hud-ask-body::-webkit-scrollbar-track {
  background: var(--qd-scroll-track, rgba(30, 64, 175, 0.045));
  border-radius: 999px;
}

/* ---- ③ 拇指：半透明深蓝，3px 透明描边 + content-box 裁剪 = 细胶囊 ---- */
.qd-right::-webkit-scrollbar-thumb,
.qd-list-zone::-webkit-scrollbar-thumb,
.qd-list-secondary-body::-webkit-scrollbar-thumb,
.qd-card-body::-webkit-scrollbar-thumb,
.qd-road-list::-webkit-scrollbar-thumb,
.qd-defect-list::-webkit-scrollbar-thumb,
.qd-frames::-webkit-scrollbar-thumb,
.qd-ask-log::-webkit-scrollbar-thumb,
.qd-modal-body::-webkit-scrollbar-thumb,
.qd-modal-left::-webkit-scrollbar-thumb,
.qd-modal-right::-webkit-scrollbar-thumb,
.qd-ask-scope .hud-ask-body::-webkit-scrollbar-thumb {
  border: 3px solid transparent;
  border-radius: 999px;
  background: var(--qd-scroll-thumb, rgba(30, 64, 175, 0.22));
  background-clip: content-box;
}

/* ---- ④ 悬停加深（主屏同一手感：0.3 → 0.5，本页 0.22 → 0.45）---- */
.qd-right::-webkit-scrollbar-thumb:hover,
.qd-list-zone::-webkit-scrollbar-thumb:hover,
.qd-list-secondary-body::-webkit-scrollbar-thumb:hover,
.qd-card-body::-webkit-scrollbar-thumb:hover,
.qd-road-list::-webkit-scrollbar-thumb:hover,
.qd-defect-list::-webkit-scrollbar-thumb:hover,
.qd-frames::-webkit-scrollbar-thumb:hover,
.qd-ask-log::-webkit-scrollbar-thumb:hover,
.qd-modal-body::-webkit-scrollbar-thumb:hover,
.qd-modal-left::-webkit-scrollbar-thumb:hover,
.qd-modal-right::-webkit-scrollbar-thumb:hover,
.qd-ask-scope .hud-ask-body::-webkit-scrollbar-thumb:hover {
  background: var(--qd-scroll-thumb-hover, rgba(30, 64, 175, 0.45));
  background-clip: content-box;
}

/* ---- ⑤ 两轴都能滚时右下角不留白块 ---- */
.qd-right::-webkit-scrollbar-corner,
.qd-list-zone::-webkit-scrollbar-corner,
.qd-list-secondary-body::-webkit-scrollbar-corner,
.qd-card-body::-webkit-scrollbar-corner,
.qd-road-list::-webkit-scrollbar-corner,
.qd-defect-list::-webkit-scrollbar-corner,
.qd-frames::-webkit-scrollbar-corner,
.qd-ask-log::-webkit-scrollbar-corner,
.qd-modal-body::-webkit-scrollbar-corner,
.qd-modal-left::-webkit-scrollbar-corner,
.qd-modal-right::-webkit-scrollbar-corner,
.qd-ask-scope .hud-ask-body::-webkit-scrollbar-corner {
  background: transparent;
}

/* ---- ⑥ Firefox / 不支持 ::-webkit-scrollbar 的环境：标准属性（细条 + 同一套颜色）----
   @supports not selector(...) 让 Chrome/Edge/Safari 继续走上面的胶囊条，不互相压制。 */
@supports not selector(::-webkit-scrollbar) {
  .qd-right,
  .qd-list-zone,
  .qd-list-secondary-body,
  .qd-card-body,
  .qd-road-list,
  .qd-defect-list,
  .qd-frames,
  .qd-ask-log,
  .qd-modal-body,
  .qd-modal-left,
  .qd-modal-right,
  .qd-ask-scope .hud-ask-body {
    scrollbar-width: thin;
    scrollbar-color:
      var(--qd-scroll-thumb, rgba(30, 64, 175, 0.22))
      var(--qd-scroll-track, rgba(30, 64, 175, 0.045));
  }
}

/* ===========================================================================
   暗色下「硬编码颜色」的对比度修正（★ 追加块，只覆盖深色，绝不改浅色观感）
   ---------------------------------------------------------------------------
   为什么单独写一段：下面这些颜色的值是**写死的**，不是 --qd-* 变量，所以主题任务
   在 theme.css 里换变量也换不动它们；深色底（#131c2e 一带）下实测：
     · #1e40af → 对比度约 1.95:1（几乎看不见）
     · rgba(30,64,175,.22) / .7 → 面积/选中态比未选中更暗（语义反了）
     · #3b82f6 → #1e40af 渐变的后半段在深底上直接消失
   处理口径：**不改原规则**（浅色会被带偏），只追加 `:root[data-theme='dark'] .qd-root …`
   的深色覆盖（权重 0,3,0~0,4,0，稳赢原规则，与顺序无关），与主题任务的锚点写法一致。
   保留不动（有意为之）：.qd-c1~c4 数据语义色（#e8590c/#0b7285/#7048e8/#c2255c 深色下仍可辨）、
   品牌渐变按钮（.qd-lang-btn/.qd-seg-btn/.qd-frame-chip/.qd-play-btn 的 is-active）、
   等级淡染底（.qd-badge[data-severity]）—— 这些都不在本次修正范围。
   =========================================================================== */

/* ① 主色折线（第 0 条曲线）与它的图例色块：#1e40af → #7cb2ff（与主屏深色强调字色一致） */
:root[data-theme='dark'] .qd-root .qd-c0 { stroke: #7cb2ff; }
:root[data-theme='dark'] .qd-root .qd-legend-dot.qd-c0 { background: #7cb2ff; }

/* ② 底部桩号曲线：折线 + 数据点 #1e40af → #7cb2ff */
:root[data-theme='dark'] .qd-root .qd-stake-line { stroke: #7cb2ff; }
:root[data-theme='dark'] .qd-root .qd-stake-dot { fill: #7cb2ff; }

/* ③ 桩号曲线的选中面积：原来是"选中比未选中更暗"（rgba(30,64,175,.7)）→ 改成更亮的半透明蓝 */
:root[data-theme='dark'] .qd-root .qd-stake-area.is-active { fill: rgba(124, 178, 255, 0.6); }

/* ④ 成因雷达的填充面积：rgba(30,64,175,.22) 在深底上近乎不可见 → 同色系提亮
      （描边仍走 --qd-accent，由主题变量负责，这里不碰） */
:root[data-theme='dark'] .qd-root .qd-radar-value { fill: rgba(124, 178, 255, 0.2); }

/* ⑤ 置信度条的进度渐变：右半段 #1e40af 在深底消失 → 换成亮端 #7cb2ff */
:root[data-theme='dark'] .qd-root .qd-bar-track i {
  background: linear-gradient(90deg, #3b82f6, #7cb2ff);
}

/* ⑥ 第三轮：语义色令牌的深色值（与 charts/chartPalette.js 的 DARK 色板同源） */
:root[data-theme='dark'] .qd-root {
  --qd-ok: #7ee2a8;
  --qd-warn: #f0b45e;
  --qd-danger: #ef4444;
  --qd-muted-ink: #9fb0c9;
}

/* ===========================================================================
   矮 / 窄视口的「优雅降级」：只在命中小视口时给弹框正文开纵向滚动
   ---------------------------------------------------------------------------
   为什么需要：1440×900 与 1920×1080 上内容本来就全部放得下（CDP 多分辨率实测：
   1440×900 正文 752/752、1920×1080 正文 736/736，裁切 0）。而 1280×720 下正文可视
   只有 610px、内容 752px ⇒ 原来的 overflow:hidden 会把 142px 内容**裁掉且滚不到**
   ——"看不见且够不着"比"有滚动条"更糟，所以这里只在矮/窄视口放开纵向滚动。
   ★ 铁律：**不要**把它挪到媒体查询外面 —— 1440×1920 必须保持零滚动条（那是验收口径）。
   ★ 滚动条外观不用在这里写：上面的 `::-webkit-scrollbar` 组规则里已经包含
     `.qd-modal-body`，颜色走 `var(--qd-scroll-*)`（主题变量或兜底值）。
   ★ 为什么不顺带把 `.qd-backdrop` 的 padding 24px 收小来多挤一点高度：验收脚本
     `check_modal_centered` 有 `rh < vy*1.9` 的上界（720 → 684px），而当前
     max-height 在 720 下正好是 672 < 684，只留 12px 余量；一收 padding 就会越界。
   =========================================================================== */
@media (max-height: 820px), (max-width: 1360px) {
  /* 权重 (0,2,0) > 基础规则 `.qd-modal-body` (0,1,0)，与顺序无关，稳赢 */
  .qd-modal .qd-modal-body {
    overflow-y: auto;
    overflow-x: hidden;
  }
}

/* ===========================================================================
   左栏列表 ↔ 地图联动：选中反馈 / 一次性「注意」动效 / 「不在列表内」提示
   ---------------------------------------------------------------------------
   本节**只在文件末尾追加**：不改上面任何既有 qd-* 几何规则，也不动主题文件。
   三级视觉层次（与主屏 /#/globe 列表卡同口径，配色仍走卡塔尔的 --qd-* 令牌）：
     hover（既有 .qd-road-row:hover）   = 指针落在哪 —— 平的浅底、无边界，最轻
     常态选中（.is-active，本节补层次）  = 左侧 3px 强调条 + 1px 内描边
                                          + 行内主文字加粗压强调色 + 主题选中底
     注意（.is-attention）              = 刚刚被（地图点击等）选中 —— 0.78s 一次的
                                          强调环「呼吸」，结束时**正好回到常态选中态**；
                                          不循环、不保留类名（JS 侧 780ms 后摘掉）
   为什么选中底不在这里写渐变：theme.css 7.2 用
   `:root[data-theme='dark'] .qd-road-row { background: var(--qd-card) }`（权重 0,3,0）
   把行的实底铺了一遍，7.2b 再用 (0,4,0) 的 `… .is-active { background: var(--qdb-tint) }`
   补回选中底 —— 组件里的渐变（0,2,0）会被它整条重置掉。所以这里只做
   「强调条 + 内描边 + 文字」，底色浅色走本节的 color-mix、暗色交给那两节。
   无障碍：动画全部写在 @media (prefers-reduced-motion: no-preference) 内；
   要求「减少动效」时只剩静态选中态，可辨识度不依赖动画。
   =========================================================================== */

/* ---- 行的过渡：hover / 选中 / 取消选中都是渐变而不是硬切（0.22s，与主屏同口径）---- */
.qd-road-row,
.qd-defect-row {
  transition: background 0.22s ease, border-color 0.22s ease, box-shadow 0.22s ease, color 0.22s ease;
}

/* ---- 常态选中：3px 强调色条（RTL 下镜像）+ 1px 内描边 + 主题选中底 ----
   --qd-bar-x 只承载「强调条在左还是在右」这一个方向差异，关键帧动画随之自动镜像。
   底色用 color-mix 从主题令牌派生：浅色 = --qd-accent-2(#3b82f6) @10%，与原写死的
   rgba(59, 130, 246, 0.1) 逐字等价（浅色观感零变化）；暗色由 theme.css 的 --qdb-tint 接管。 */
.qd-road-row.is-active,
.qd-defect-row.is-active {
  --qd-bar-x: 3px;

  border-color: var(--qd-accent-2);
  background: color-mix(in srgb, var(--qd-accent-2) 10%, transparent);
  box-shadow:
    inset var(--qd-bar-x) 0 0 var(--qd-accent),
    inset 0 0 0 1px color-mix(in srgb, var(--qd-accent-2) 25%, transparent);
}

/* RTL（阿拉伯语）：强调条镜像到右侧 —— 与根节点 dir="rtl" 一致 */
.qd-root[dir='rtl'] .qd-road-row.is-active,
.qd-root[dir='rtl'] .qd-defect-row.is-active {
  --qd-bar-x: -3px;
}

/* ---- 选中行内的主文字：加粗 + 压强调色（层次靠"字"，不靠更重的底）---- */
.qd-road-row.is-active .qd-road-name,
.qd-defect-row.is-active .qd-defect-name {
  font-weight: 700;
  color: var(--qd-accent);
}

@media (prefers-reduced-motion: no-preference) {
  /* 「刚被选中」的一次性注意动效：强调环 0 → 2px → 0 → 2px → 0（0.78s，只跑一次）。
     只动 box-shadow：不触发布局、不改行高列宽，且只作用于被选中的那一行；
     100% 关键帧与常态选中态逐字相同 ⇒ 动画结束时不会"跳"一下。 */
  @keyframes qd-row-notice {
    0%, 50%, 100% {
      box-shadow:
        inset var(--qd-bar-x, 3px) 0 0 var(--qd-accent),
        inset 0 0 0 1px color-mix(in srgb, var(--qd-accent-2) 25%, transparent),
        0 0 0 0 var(--qd-accent-2);
    }

    20%, 74% {
      box-shadow:
        inset var(--qd-bar-x, 3px) 0 0 var(--qd-accent),
        inset 0 0 0 1px color-mix(in srgb, var(--qd-accent-2) 25%, transparent),
        0 0 0 2px var(--qd-accent-2);
    }
  }

  .qd-road-row.is-attention,
  .qd-defect-row.is-attention {
    --qd-bar-x: 3px;

    animation: qd-row-notice 0.78s ease-out 1 both;
  }

  .qd-root[dir='rtl'] .qd-road-row.is-attention,
  .qd-root[dir='rtl'] .qd-defect-row.is-attention {
    --qd-bar-x: -3px;
  }
}

/* ---- 紧贴列表第一行之前的「选中项不在本列表内」提示条 ----
   为什么不用卡头：卡头（.qd-panel-title）里已经放了标题 + 计数，再塞一条会挤压既有元素；
   放在列表容器之前，视觉上仍属卡头区域，且不改变任何卡片几何。
   配色：--color-destructive 是深浅两套都定义的全局令牌（tokens.css / theme.css），不写死颜色。
   文字允许换行（左栏很窄，截断会让"提示"失效）。 */
.qd-sel-hint {
  display: flex;
  align-items: center;
  gap: 6px;
  /* 卡片是 flex 列（.qd-panel）：不让提示条被挤扁/压缩，永远整条可见 */
  flex: 0 0 auto;
  margin: 0 0 8px;
  padding: 5px 8px;
  border-radius: 8px;
  border: 1px dashed color-mix(in srgb, var(--color-destructive) 34%, transparent);
  background: color-mix(in srgb, var(--color-destructive) 10%, transparent);
  color: var(--color-destructive);
  font-size: 10.5px;
  line-height: 1.45;
}

.qd-sel-hint-icon {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  border-radius: 999px;
  border: 1px solid currentColor;
  font-size: 10px;
  font-weight: 700;
  line-height: 1;
}

.qd-sel-hint-text {
  min-width: 0;
}

/* ---------------------------------------------------------------------------
   第六轮：人工巡检行 = 现场照片缩略图 + 两行文字（桩号/资产 · 然后 AI 复核角标）
   · `.qd-defect-row` 现在是 flex 容器：缩略图 44×32 + 右侧自适应文本列；
   · 缩略图固定尺寸（不给百分比高度），行高才不会因为图片先后加载而跳动 —— 339 行同款，
     列表滚动时不会有"高一行矮一行"的抖动；
   · AI 角标只在后端真的给了 `ai.defect_code` 时渲染（无结论的行不编造）。
   --------------------------------------------------------------------------- */
.qd-thumb-row,
.qd-manual-row {
  display: flex;
  /* ★ 必须显式写 row：基础规则 `.qd-road-row, .qd-defect-row` 是 `flex-direction: column`
     （纯文字行是竖排两行），不覆盖的话缩略图会跑到信息**上面**、行高翻倍（实测 96~100px）。 */
  flex-direction: row;
  align-items: center;
  gap: 9px;
}

.qd-row-thumb,
.qd-manual-thumb {
  flex: 0 0 auto;
  width: 58px;
  height: 44px;
  border-radius: var(--qd-ctl-r);
  border: 1px solid var(--qd-ctl-bd);
  background: var(--qd-ctl-bg-2);
  object-fit: cover;
  box-shadow: var(--qd-ctl-shadow);
}

.qd-row-thumb.is-empty,
.qd-manual-thumb.is-empty {
  display: block;
  background: linear-gradient(135deg, var(--qd-ctl-bg-2), var(--qd-track));
}

.qd-thumb-body,
.qd-manual-body {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1 1 auto;
}

/* 行内第二行（状态徽标 + 时间）：AI 病害行用；人工行那一行是 AI 复核角标 */
.qd-defect-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 10px;
  color: var(--qd-sub);
}

.qd-defect-time {
  opacity: 0.85;
  white-space: nowrap;
}

.qd-manual-ai {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 10px;
  color: var(--qd-sub);
  min-width: 0;
}

.qd-manual-ai em {
  flex: 0 0 auto;
  font-style: normal;
  padding: 0 4px;
  border-radius: 999px;
  background: var(--qd-track);
  font-size: 9px;
}

.qd-manual-ai-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>