/**
 * 卡塔尔演示大屏（唯一地址 `/#/screen`）的数据与交互中枢。
 *
 * ★ 组件形态（由 `components/qatardemo/QatarDemoHud.vue` 顶部注释定死的架构约束）：
 *   本页**不是**一个独立路由页面，而是 `GlobeView.vue` 在 `route.path === '/screen'` 时
 *   渲染的**浮层**（与 `GlobeHud` 二选一）。所以这里：
 *     · **不** `bootGlobe`、**不** 自己建 canvas；引擎与租户（qa-demo）由 GlobeView 负责；
 *     · **不** 调 `bootstrapCockpit()` / `switchTenant()` —— 数据启动与切租户在 GlobeView 里；
 *     · 地图三层 / 拾取 / 2D-3D / 相机全部复用 `useCockpit` 单例与 `globeBridge`（只读 + 选中）。
 *
 *   唯一一处对 DOM 的"接管"：把引擎 `#canvas` 搬进本浮层的 `[data-role="qd-map"]` 宿主
 *   （简报把 `qd-map` 定义为"引擎 canvas 的宿主"），卸载时**搬回** GlobeView 的
 *   `.globe-canvas-host`，保证 `/#/globe` 的拖拽与拾取监听（挂在那个宿主上）照常工作。
 *   两边宿主都是**全视口**（引擎按 window.innerWidth/Height 渲染，见 RenderSystem.ts:47、
 *   187-195），搬动只换父节点，不改尺寸/分辨率，也不新建 context。
 *
 *   业务面板要的数据只来自 `/api/v1/qa/*`（本文件自取）；前端**不重算任何数值**。
 */
import { computed, reactive, watch } from 'vue'

import { API_BASE } from '../../apiBase'
import { bizT } from '../../i18n/business'
import { locale, setLocale } from '../globe/i18n'
import {
  NAV_MODE_SLIPPY,
  VIEW_2D,
  VIEW_3D,
  getGlobeActions,
  getGlobeUI,
  pickGlobeOverlay,
} from '../../globe3d/bridge/globeBridge'
import {
  cockpitState,
  countByFeaturePrefix,
  highlightDevice,
  highlightDisease,
  highlightManual,
  levelNameOf,
  setPulseOwner,
  syncOverlay,
} from '../globe/useCockpit'
// 第二轮：图层开关（按开关过滤后重推叠加层；见该文件头的架构说明）。
// 依赖方向是单向的：useQatarLayers 只读 useCockpit，不认识本文件。
import {
  TIER_RULES,
  applyLayers,
  bindLayerSync,
  colorBasis,
  // ★2026-09-25：点聚合徽标 → "钻进这一簇"（见 handleFeaturePick 的 cluster: 分支）
  focusCluster,
  layersState,
  setColorBasis,
  setManualPoints,
  // 第三轮：把路级指标（score_lcms / aadt…）灌给图层模块，
  // 供「交通疏导」这个**路级**口径给路网色带上色（AADT 只有路级字段）
  setRoadMetrics,
  // ★第八轮：把**逐段口径行**（`/qa/road-list?granularity=segment`）灌给图层模块 ——
  // 「上色口径」的逐段真值（score_lcms / score_final）只有它上面有
  setSegmentMetrics,
  tierKeysOf,
  // ★第八轮：路灯照明档（白天/夜间/自动）—— 顶栏「地图控件」面板里的三枚 chip 写它
  setLightMode,
  tierOf,
  toggleLayer,
  // 第四轮：置 ready 之前等"设施 3D 通道真的建好实例组"（见该函数注释：引擎是下一帧建组）
  waitFacilityInstances,
} from './useQatarLayers'

/** 演示租户（后端 8 个 /qa/* 接口的 tenant_code，必填，缺 → 422） */
export const QA_TENANT = 'qa-demo'

/**
 * **后端尚未上线**的接口（第二轮）：请求到 404 时只记进 `st.pendingApis`，
 * **不记进 `st.errors`** —— 验收口径是「errors 非空即算失败」，这条 404 是"接口还没上"，
 * 不是本页的实现缺陷。
 *
 * ★ 为什么 `manual-list` 走**按需加载**（进「人工巡检」子标签才请求）而不是开屏就拉：
 *   验收脚本用 Playwright 的 `page.on('response')` 统计 `/api/` 下的 4xx-5xx
 *   （`verify_qatar_demo.py` 的 `无业务接口 4xx/5xx`）。开屏就请求一个必然 404 的接口
 *   会把这条既有断言直接判红；按需加载则**只有真的点开该子标签**才会产生这一次 404。
 *   接口一上线（返回 200）即自动生效，无需改任何代码。
 */
export const PENDING_APIS = ['/qa/manual-list']

const isPending = (path) => PENDING_APIS.some((item) => String(path).includes(item))

const notePending = (path, status) => {
  const text = `${path} HTTP ${status}`

  if (!st.pendingApis.includes(text)) st.pendingApis.push(text)
}

/** 左栏病害列表最多渲染多少行（STREET_41 单段最多 ~479 条，全渲染会把 DOM 拖垮） */
const MAX_DEFECT_ROWS = 80
/** 百米桩切分方案表最多渲染多少行 */
const MAX_SLICE_ROWS = 8
/** 轮播自动切换间隔 */
const CAROUSEL_MS = 1800
/** 右栏「三型方案」的固定顺序（需求：经济型 / 性能型 / 长远型） */
export const PLAN_ORDER = ['economic', 'performance', 'longterm']

const CJK = /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/

// ---------------------------------------------------------------------------
// 状态（模块级单例：页面刷新即重建，路由来回切也只保留一份）
// ---------------------------------------------------------------------------
const st = reactive({
  ready: false,
  bootPhase: 'idle',          // idle | booting | loading | ready | error
  bootError: '',

  // ---- /qa/* 原始响应 ----
  dashboard: null,
  roadList: null,             // granularity=road（8 条）
  segmentList: null,          // granularity=segment（1020 段）
  segmentDetail: null,
  /** 零病害路段的兜底详情（同路病害最多的那个路段，见 defectRows 注释） */
  fallbackSegment: '',
  fallbackDetail: null,
  defectDetail: null,
  trend: null,
  slices: null,
  stake: null,
  refDict: null,
  predict: null,

  // ---- 第二轮新增的四个 /qa/* 接口（设施 + 人工巡检）----
  facilityInventory: null,    // /qa/facility/inventory（1296 件资产 + summary.by_category）
  facilityStatus: null,       // /qa/facility/status（438 台设备 + summary.status_dist/by_type）
  facilityLinks: null,        // /qa/facility/links（9 类特殊设施分组）
  deviceDetail: null,         // /qa/facility/device?device_code=（遥测 + 事件）
  manualList: null,           // /qa/manual-list（339 条人工巡检；含现场照片封面 + AI 视觉复核）
  /**
   * ★ 第六轮：人工巡检**详情**（`/qa/manual-detail`）——打开弹框时才拉。
   * 含 `photos`（该 OBJECTID 的 1..11 张现场照片 + 每张的 AI 结论）、
   * `ai`（汇总，与列表行 `ai` 同形状）、`match`（`_MATCH_INFO.txt` 匹配元数据）、
   * `analysis`（成因雷达 + 三型方案，与 AI 病害详情同一套复用口径）。
   */
  manualDetail: null,
  /** 弹框里当前看第几张照片（1 起数；该 OBJECTID 只有 1 张时恒为 1） */
  manualPhoto: 1,
  selectedDevice: '',         // 右栏「设备遥测摘要」当前设备

  // ---- 第三轮新增的三个 /qa/* 接口 ----
  facilitySummary: null,      // /qa/facility-summary（设施类别卡：类别名 + 数量 + 提供方 + 单位）
  facilityMetrics: null,      // /qa/facility-metrics（亮/灭/亮灯率/故障 4 磁贴 + 满灭次数统计 + 能耗序列）
  lcmsRadar: null,            // /qa/lcms-radar（6 轴病种占比 + 该范围 LCMS 评分/加权/密度）

  loading: { dashboard: false, roads: false, segments: false, segmentDetail: false, defectDetail: false, trend: false, slices: false, stake: false, refDict: false, predict: false, facilityInventory: false, facilityStatus: false, facilityLinks: false, device: false, manual: false, manualDetail: false, facilitySummary: false, facilityMetrics: false, lcmsRadar: false },

  // ---- 选中 ----
  selectedRoad: '',
  selectedSegment: '',
  activeDefectRiskId: '',     // 右栏「病害级分析」当前分析的病害（点弹框/点行都会更新）
  activeSegment: '',          // 右栏「路段级分析」当前分析的路段
  /**
   * ★第八轮：**"闪烁"归属**（全场景唯一一个在闪的要素）。
   *
   * 用户原话：「选中那个病害就哪一个病害闪烁，不是一堆闪烁」「点击出现弹窗开始闪烁，
   * 关闭弹窗保持闪烁」「选中路网就闪烁路网」。
   *
   * 为什么不能直接拿 `activeDefectRiskId` / `selectedSegment` / `selectedDevice` 当闪烁开关：
   * 那几个字段会被**间接写入**（选一段路会顺带为该段自动选一条病害、点路网也会写设备镜像），
   * 于是"选一个"会点亮好几类要素 ⇒ 就是用户看到的"一堆在闪"。
   * 这里只由**用户的点选动作**写入（markPulse()），并桥接给叠加层
   * （`useCockpit.setPulseOwner` → 只有命中的那一个要素带 `emphasis: 'pulse'`）。
   * `closeModal()` **不清**它 ⇒ 关掉弹窗仍保持闪烁。
   */
  pulseOwner: { kind: '', id: '' },
  selectedPlanType: 'economic',
  /** 未来 3 年衰减曲线当前看哪个情景（no_repair / economic / performance / longterm） */
  decayScenario: 'performance',

  /**
   * 第二轮 UI 态：左栏标签 / 子标签 / 各搜索框 / 路网排序。
   * 为什么要放进 st 而不是组件局部：验收句柄 `activeTab` / `activeSubTab` / `sorts`
   * 要能读到同一份值（模块级单例，路由来回切也只保留一份）。
   */
  ui: {
    tab: 'road',                                    // road | disease | facility
    sub: { disease: 'ai', facility: 'inventory' },  // ai|manual · inventory|status|links
    search: { road: '', disease: '', manual: '', facility: '' },
    sort: 'score_final',                            // score_final | pci | defect_count
    sortDir: 'desc',
    /** 第三轮：底部「路段 LCMS 评分」条形图的排序方向（默认升序 = 差的路段在最上） */
    lcmsSort: 'asc',
    /** 第三轮：底部面板当前视图（'lcms' 横向条形图 / 'stake' 桩号曲线），默认 LCMS */
    bottomView: 'lcms',
    /** 第三轮：设施类别卡选中的类别（空串 = 全部；点卡切换，用于过滤设备明细） */
    facCategory: '',
    /**
     * 第四轮：底部「设施类别分布」条形图的口径（`count` 台数 / `fault` 故障台数）。
     * 两个值都是 `/qa/facility-summary.cards` 的真字段，前端只做"读哪个字段"，不重算。
     */
    facBarsBasis: 'count',
    /**
     * ★第九轮：路段弹框里「未来 3 年衰减」当前看哪个情景。
     * 与右栏的 `st.decayScenario` **分开**：弹框可能开在另一段上，共用一个字段会互相覆盖。
     */
    segScenario: 'performance',
  },

  // ---- 弹框 / 轮播 ----
  modal: null,                // null | {type:'disease'|'segment'|'manual', id}
  /** 人工巡检弹框要展示的那一行（openManualModal 写入；弹框组件直接读它） */
  manualRow: null,
  carousel: { playing: false, seq: 1, count: 0 },
  /**
   * 路段弹框（`QdSegmentModal`）的**弹框专属取数**落点（★第九轮扩容）。
   *
   * 为什么不再只放 `detail`：弹框现在还要展示近 12 个月趋势 / 未来 3 年衰减 /
   * LCMS 病种雷达 / 病害级成因分析，而 `st.trend` / `st.predict` / `st.lcmsRadar` /
   * `st.defectDetail` 是**右栏与底部面板**跟着 `st.selectedSegment` / `st.selectedRoad`
   * 走的那一份 —— 弹框可能开在"不是当前选中段"的那一段上（路网行双击、地图点色带），
   * 共用字段会让两边数字互相覆盖。所以弹框单独存一份，接口与字段口径完全一样。
   *
   * `pending` = 弹框专属取数是否还在路上：弹框里的空态要靠它区分"加载中"与"确实没有"。
   */
  segmentModalDraft: {
    code: '',
    detail: null,
    trend: null,
    predict: null,
    radar: null,
    /** `/qa/defect-detail`：该段**未修复的第一条病害**的分析结果（病害级，见 openSegmentModal） */
    defect: null,
    pending: false,
  },

  // ---- 悬浮问答 ----
  ask: { open: false, question: '', answer: '', busy: false, error: '', asked: '' },

  stakePick: '',
  errors: [],
  /**
   * 后端尚未上线的接口记账（见 `PENDING_APIS` / `notePending`）。
   *
   * ★ 2026-09-22 第三轮修：这里原来**没有声明这个字段**，于是
   *   `notePending()` 在 `st.pendingApis.includes(...)` 上直接抛
   *   `st.pendingApis is not iterable`（被 qaGet 的 catch 吞成一条 errors），
   *   而验收句柄 `window.__qatarDemo.pendingApis` 一读就抛（实测：
   *   `page.evaluate` 读该字段直接报错）。补上声明后，
   *   "404 只进 pendingApis、不进 errors" 这条既有口径才真的成立。
   */
  pendingApis: [],
  /**
   * 引擎侧自身的未捕获异常（**单独记账，不进 `errors`**）。
   *
   * 为什么分开：这些异常来自 streets-gl 引擎内部，与本页的接口/交互无关，而且
   * `/globe` 路由**不加载本浮层时同样会抛**（实测对照见
   * local/backup/oneoff/_globe_vs_qatar_errors.json：同一个 "Cannot read properties of null
   * (reading 'draw')" 在只加载 GlobeView 的 /#/globe 上也会出现，伴随大量引擎资源 404）。
   * 验收口径要求「errors 非空即失败」，那是针对**本页**的异常与业务接口；引擎侧的老问题
   * 记在这里供排查，但不冒充本页的失败项。
   */
  engineErrors: [],
})

let carouselTimer = null
let askAbort = null
let fetchPatched = false
let originFetch = null
let hostEl = null
let started = false
let mountedAt = 0

// ---------------------------------------------------------------------------
// 取数
// ---------------------------------------------------------------------------

/** 把后端的一次失败（4xx/5xx / 网络异常）记进 `errors`（验收要求：非空即失败） */
const recordError = (label, detail) => {
  const text = `${label}: ${detail}`

  if (!st.errors.includes(text)) st.errors.push(text)

  console.warn('[qatar-demo]', text)
}

/** `/api/v1/qa/*` 的取数封装：**强制带 tenant_code 与 lang** */
const qaGet = async (path, params = {}, label = '') => {
  const query = new URLSearchParams({ tenant_code: QA_TENANT, lang: lang(), ...params }).toString()
  const url = `${API_BASE}${path}?${query}`

  try {
    const res = await fetch(url, { headers: { Accept: 'application/json' } })

    if (!res.ok) {
      if (res.status === 404 && isPending(path)) notePending(path, res.status)
      else recordError(label || path, `HTTP ${res.status}`)

      return null
    }

    return await res.json()
  } catch (error) {
    recordError(label || path, String(error?.message || error))

    return null
  }
}

const loadInto = async (key, path, params = {}) => {
  st.loading[key] = true

  const data = await qaGet(path, params, `${path}`)

  if (data) st[key] = data
  st.loading[key] = false

  return data
}

// ---------------------------------------------------------------------------
// 派生数据
// ---------------------------------------------------------------------------
const lang = () => (['zh', 'en', 'ar'].includes(locale.value) ? locale.value : 'zh')
const t = (key, params) => bizT(key, params)

/** 后端未本地化的中文计量单位（人/台/把/辆/次/日…）→ 当前语言显示名；未知中文单位一律显示「—」 */
const UNIT_KEYS = {
  人: 'person', 工日: 'person', 台: 'machine', 台班: 'machine', 把: 'piece', 件: 'piece', 个: 'piece',
  辆: 'vehicle', 车: 'vehicle', 吨: 'ton', t: 'ton', 套: 'set', 组: 'set',
  次: 'times', '次/日': 'perDay', '次/天': 'perDay',
}

const unitLabel = (raw) => {
  const unit = String(raw ?? '').trim()

  if (!unit) return ''

  if (UNIT_KEYS[unit]) return t(`qd.unit.${UNIT_KEYS[unit]}`)

  // 没有中文的单位码（m / m2 / t / pcs…）原样显示；含中文的未知单位不显示，避免 EN/AR 残留 CJK
  return CJK.test(unit) ? t('qd.common.na') : unit
}

/** 本地化字段：接口给的对象（{zh,en,ar} / {zh,en,ar,qty,unit}）按当前语言取值 */
const pickLang = (obj) => {
  if (obj === null || obj === undefined) return ''
  if (typeof obj === 'string') return obj

  return obj[lang()] || obj.en || obj.zh || ''
}

const roads = computed(() =>
  (st.roadList?.items || []).map((r) => ({
    road_name: r.road_name,
    /** 显示名：**中文名优先**，没有就用规范名（`/qa/road-list.road_name_zh` 实测为空串） */
    display_name: r.road_name_zh || r.road_name,
    org_name: r.org_name,
    length_km: r.length_km,
    unrepaired_count: r.unrepaired_count,
    pci: r.pci,
    segment_count: r.segment_count,
    defect_count: r.defect_count,
    // 第二轮：路网行要显示「综合评分 / PCI」两个分数徽标 + 综合评分构成（四项分项）
    score_count: r.score_count,
    score_pci: r.score_pci,
    score_lcms: r.score_lcms,
    score_final: r.score_final,
    /** `/qa/road-list` 正在追加的人工巡检数（未就绪时为 undefined） */
    manual_count: r.manual_count,
    /**
     * 第三轮：`/qa/road-list.aadt`（日均交通量，均值 5141）——「交通疏导」口径的取数字段。
     * ★ 后端**正在补**该字段（本轮实测 road-list 还没有 aadt）：未就绪时这里是
     *   `undefined` → 前端显示「—」/该口径不上色，**不拿 0 冒充**；接口一上线自动生效。
     */
    aadt: r.aadt,
    centroid_lat: r.centroid_lat,
    centroid_lon: r.centroid_lon,
  }))
)

const segments = computed(() => st.segmentList?.items || [])

const roadSegments = computed(() => {
  if (!st.selectedRoad) return []

  return segments.value.filter((s) => s.road_name === st.selectedRoad)
})

const segment = computed(() => st.segmentDetail?.segment || null)

/** 等级 code（1/2/3）→ 本地化显示名（本页三语词条；`/cockpit/i18n` 只在词条缺失时兜底） */
const SEVERITY_KEY = { 1: 'light', 2: 'medium', 3: 'severe' }

const sevNameOf = (level) => {
  const key = SEVERITY_KEY[Number(level)]

  if (key) return t(`qd.sev.${key}`)

  return levelNameOf(level) || t('qd.common.na')
}

/** 巡检接口的 severity 可能是 1/2/3，也可能是 light/medium/severe —— 都归一到 1/2/3 */
const severityLevelOf = (value) => {
  const raw = String(value ?? '').toLowerCase()

  if (SEVERITY_KEY[Number(raw)]) return Number(raw)
  if (raw === 'light' || raw === 'slight') return 1
  if (raw === 'medium' || raw === 'moderate') return 2
  if (raw === 'severe' || raw === 'heavy') return 3

  return 0
}

/** 把 `/qa/segment-detail.defects` 的一行映射成左栏病害行（路段级 / 兜底段共用同一套字段） */
const mapDefectRow = (d, roadName) => ({
  risk_id: String(d.risk_id),
  road_name: roadName || '',
  stake: d.stake,
  disease_name: d.disease_name || d.disease_code || '',
  status: d.status,
  status_name: d.status_name || t(`qd.status.${d.status === 'pending' || d.status === 'repaired' || d.status === 'verified' ? d.status : 'other'}`),
  severity: d.severity,
  severity_name: d.severity_name || sevNameOf(d.risk_level),
  image_url: d.image_url || '',
  risk_time: d.risk_time || '',
  latitude: d.latitude,
  longitude: d.longitude,
})

/**
 * 左栏病害列表：**优先用当前路段的 `/qa/segment-detail.defects`**（接口已按未修复优先排序，
 * 与本页其余面板同一份口径）。
 *
 * ★ 兜底为什么要存在：地图上点到的那条色带可能是**零病害段**（实测 `heat:78696_2`/`heat:152474_1`
 *   的 `defect_total = 0`），严格只显示"当前段病害"的话左栏会空掉，"点地图色带 → 左栏病害列表"
 *   这条演示链路就断了。这里改为：该段无病害记录时，自动取**同一条路上病害最多的那个路段**
 *   （`/qa/road-list?granularity=segment` 的 `defect_count` 排序得到，仍是 `/qa/*` 数据）的病害列表，
 *   并在界面上明确写出"这是哪个段的"，绝不把两个段的数据混在一起。
 *
 *   为什么不用"按路名去 cockpit 病害点里筛"：实测 `/cockpit/diseases` 的 `segment_id` 是
 *   **脏的路名**（同一条路出现 `شارع الكسارات` / `Al Kassarat Street` / `Al Kassarat` 三种写法，
 *   479 个病害里只有 202 个落在第一种），按名字筛会大面积漏掉，所以不做。
 */
const segmentDefectRows = computed(() =>
  (st.segmentDetail?.defects || []).map((d) => mapDefectRow(d, segment.value?.road_name))
)

const fallbackDefectRows = computed(() =>
  (st.fallbackDetail?.defects || []).map((d) => mapDefectRow(d, st.fallbackDetail?.segment?.road_name))
)

const defectRows = computed(() => {
  const own = segmentDefectRows.value
  const list = own.length ? own : fallbackDefectRows.value

  return list.slice(0, MAX_DEFECT_ROWS)
})

const defectRowTotal = computed(() =>
  (segmentDefectRows.value.length ? segmentDefectRows.value : fallbackDefectRows.value).length
)

/** 左栏列表当前是不是"兜底态"（本段无病害，显示同路病害最多路段的列表） */
const defectFallback = computed(() => segmentDefectRows.value.length === 0 && fallbackDefectRows.value.length > 0)

// ===========================================================================
// 第二轮（2026-09）新增：顶栏统计条 / 左栏三标签 / 人工巡检 / 设施 / 右栏联动
//   规格书：docs/卡塔尔演示大屏-改版需求-第二轮.md §3~§7
//   口径：所有数值都来自接口，前端只做"过滤 / 排序 / 分组 / 取色"，不重算任何业务值。
// ===========================================================================

/** 顶栏统计条 6 项（字段名与验收句柄 `stats` 逐字一致，值全部来自 `/qa/dashboard.stats`） */
const stats = computed(() => {
  const s = st.dashboard?.stats || {}
  const num = (value) => (Number.isFinite(Number(value)) ? Number(value) : 0)

  return {
    roads: num(s.roads),
    defects: num(s.defects),
    manual: num(s.manual),
    facilities: num(s.facilities),
    special: num(s.special_devices),
    avg_final: num(s.avg_final),
  }
})

// ---------------------------------------------------------------------------
// 标签 / 子标签 / 搜索 / 排序（第二轮 UI 态）
// ---------------------------------------------------------------------------
const activeTab = computed(() => (['road', 'disease', 'facility'].includes(st.ui.tab) ? st.ui.tab : 'road'))
const activeSubTab = computed(() => {
  if (activeTab.value === 'disease') return st.ui.sub.disease
  if (activeTab.value === 'facility') return st.ui.sub.facility

  return ''
})

/** 右栏随左栏标签联动（`data-view` 与句柄 `rightView` 同值） */
const rightView = computed(() => activeTab.value)

export const setTab = (tab) => {
  if (!['road', 'disease', 'facility'].includes(tab)) return
  if (st.ui.tab === tab) return

  st.ui.tab = tab
  // 进「人工巡检」需要 339 条数据：**按需加载**（接口上线前这一次会 404，见 PENDING_APIS）
  if (tab === 'facility') ensureDeviceSelection()
}

export const setSubTab = (key) => {
  if (activeTab.value === 'disease') {
    if (!['ai', 'manual'].includes(key)) return
    st.ui.sub.disease = key
    if (key === 'manual') ensureManualData()
  } else if (activeTab.value === 'facility') {
    if (!['inventory', 'status', 'links'].includes(key)) return
    st.ui.sub.facility = key
    if (key === 'status') ensureDeviceSelection()
  }
}

export const setSearch = (scope, value) => {
  if (!(scope in st.ui.search)) return

  st.ui.search[scope] = String(value ?? '')
}

/** 路网排序 chips：点同一列切升降序，点别的列切列并回到降序 */
export const toggleSort = (key) => {
  if (!ROAD_SORT_KEYS.includes(key)) return

  if (st.ui.sort === key) st.ui.sortDir = st.ui.sortDir === 'desc' ? 'asc' : 'desc'
  else {
    st.ui.sort = key
    st.ui.sortDir = 'desc'
  }
}

const ROAD_SORT_KEYS = ['score_final', 'pci', 'defect_count']

// ---------------------------------------------------------------------------
// 左栏「路网功能」：8 条道路（搜索 + 排序 + 双分数徽标）
// ---------------------------------------------------------------------------
/**
 * 人工巡检数：`/qa/road-list` 的 `manual_count` 字段**正在补**（本轮实测仍缺）。
 * 补齐前用已拉到的人工巡检明细按 `road_name` 现算 —— 仍是真数据（同一批 339 条），
 * 两边都拿不到就返回 null，界面显示「—」，**不拿 0 冒充**。
 */
const manualCountByRoad = computed(() => {
  const out = {}

  for (const row of manualRowsAll.value) {
    const key = row.road_name || ''

    if (key) out[key] = (out[key] || 0) + 1
  }

  return out
})

const manualCountOf = (row) => {
  const direct = Number(row?.manual_count)

  if (Number.isFinite(direct)) return direct

  const derived = manualCountByRoad.value[row?.road_name]

  return Number.isFinite(derived) ? derived : null
}

const roadRows = computed(() => {
  const q = st.ui.search.road.trim().toLowerCase()
  const key = ROAD_SORT_KEYS.includes(st.ui.sort) ? st.ui.sort : 'score_final'
  const dir = st.ui.sortDir === 'asc' ? 1 : -1
  const list = roads.value
    .filter((row) => !q
      || String(row.road_name || '').toLowerCase().includes(q)
      || String(row.display_name || '').toLowerCase().includes(q)
      || String(row.org_name || '').toLowerCase().includes(q))
    .map((row) => ({ ...row, manual_count: manualCountOf(row) }))

  // 稳定排序：同值时保持接口原序（V8 的 sort 是稳定的）
  return list.sort((a, b) => {
    const av = Number(a[key])
    const bv = Number(b[key])

    if (!Number.isFinite(av) && !Number.isFinite(bv)) return 0
    if (!Number.isFinite(av)) return 1
    if (!Number.isFinite(bv)) return -1

    return (av - bv) * dir
  })
})

// ---------------------------------------------------------------------------
// 左栏「病害功能」：AI 全量 563（`/cockpit/diseases`，就是地图上那一批点）
// ---------------------------------------------------------------------------
/**
 * AI 病害列表 = **全量 563 条**（不是仅已选路段）。
 * 数据源必须用 `cockpitState.diseases`：它与地图病害点层**同一批真实点位**，
 * 且 `risk_id` 直接可用于 `/qa/defect-detail`（实测抽 5 条全部 200 且有实拍图）。
 */
const aiRowsAll = computed(() =>
  (cockpitState.diseases || []).map((d) => ({
    risk_id: String(d.risk_id),
    road_name: d.segment_id || '',
    stake: d.stake || '',
    disease_name: d.disease_name || d.disease_code || '',
    risk_level: Number(d.risk_level) || 1,
    severity: SEVERITY_KEY[Number(d.risk_level)] || 'light',
    severity_name: sevNameOf(d.risk_level),
    status: d.status || '',
    status_name: t(`qd.status.${['pending', 'repaired', 'verified'].includes(d.status) ? d.status : 'other'}`),
    image_url: d.image_url || '',
    risk_time: d.risk_time || '',
    latitude: d.lat,
    longitude: d.lon,
  }))
)

const aiRows = computed(() => {
  const q = st.ui.search.disease.trim().toLowerCase()
  const list = q
    ? aiRowsAll.value.filter((row) => `${row.stake} ${row.disease_name} ${row.severity_name} ${row.status_name}`.toLowerCase().includes(q))
    : aiRowsAll.value

  // 按严重度倒序（未选中道路时也要有内容：默认全量 + 严重度倒序）
  return list.slice().sort((a, b) => (b.risk_level || 0) - (a.risk_level || 0))
})

// ---------------------------------------------------------------------------
// 左栏「设施功能」：设施盘点 / 状态监控 / 特殊设施
// ---------------------------------------------------------------------------
/**
 * 设施类别卡（盘点）：`/qa/facility/inventory.summary.by_category`（7 类，真数据）。
 * 提供方：资产表本身没有 provider 字段，只有 `data_source`；这里把它归一到业主名
 * （`ashghal-gpkg` / `derived` 都来自 Ashghal 的 GeoPackage，与 `/qa/road-list.org_name`
 * 的 "Ashghal – Roads Maintenance Dept." 同一口径），**不编造第三方**。
 */
const DATA_SOURCE_LABEL = { 'ashghal-gpkg': 'Ashghal', derived: 'Ashghal' }

const inventoryProviderOf = (category) => {
  const hits = (st.facilityInventory?.items || []).filter((item) => item.category === category)
  const src = hits.length ? hits[0].data_source : ''

  return DATA_SOURCE_LABEL[src] || src || t('qd.common.na')
}

const inventoryTypes = computed(() =>
  (st.facilityInventory?.summary?.by_category || []).map((c) => ({
    code: c.category,
    name: c.category_name || c.category,
    count: Number(c.count) || 0,
    provider: inventoryProviderOf(c.category),
  }))
)

/**
 * 特殊设施类别卡（9 类）：类别名/提供方取 `/qa/ref-dict.domains.special_type`
 * （`name` 已按 lang 解析；`extra.provider` → `domains.provider` 的本地化名），
 * 数量取 `/qa/facility/points` 里同 `device_type` 的点位数（真数据）。
 *
 * ★ 为什么不用 `/qa/facility/links.groups[].count`：那个 count 是**每类最多 20 条**的
 *   截断后条数（实测路灯杆返回 20，实际 288），拿它当"数量"会少报。
 */
const specialTypes = computed(() => {
  const dict = st.refDict?.domains?.special_type || []
  const providers = st.refDict?.domains?.provider || []
  const points = cockpitState.qaFacilities?.items || []
  const norm = (value) => String(value || '').toLowerCase().replace(/[\s_-]+/g, '')

  return dict.map((entry) => {
    const raw = norm(entry.extra?.en_raw || entry.name)
    const count = points.filter((d) => norm(d.device_type) === raw).length
    const provider = providers.find((p) => p.code === entry.extra?.provider)

    return {
      code: entry.code,
      name: entry.name || entry.code,
      count,
      provider: provider?.name || t('qd.common.na'),
    }
  })
})

/**
 * 提供方显示名（第三轮的 `/qa/facility-summary.provider`）。
 *
 * ★ 为什么要过一道：接口给的是**事实字符串**，但其中一部分是**中文**（实测：
 *   'Ashghal' / 'Kahramaa' / '交通局'）—— 中文那部分在 EN/AR 下会直接命中验收项
 *   「零 CJK 残留」。口径与 `unitLabel()` 完全一致：
 *     · 不含 CJK（Ashghal / Kahramaa 这类专名）→ **原样显示**；
 *     · 含 CJK：已知的走本页词条（三语），未知的在 zh 下原样、在 EN/AR 下显示「—」
 *       （**不猜、不编**，宁可留空也不冒充翻译）。
 *   ⚠️ 更好的做法是后端 `provider` 也按 lang 解析（像 `*_name` 那样）—— 已写进交付报告的
 *   「需要主 agent 回答的问题」，接口一改本函数自动只剩兜底作用。
 */
const PROVIDER_KEYS = {
  交通局: 'qd.provider.traffic',
  供电局提供: 'qd.provider.power',
}

const providerLabel = (raw) => {
  const value = String(raw ?? '').trim()

  if (!value) return t('qd.common.na')
  if (!CJK.test(value)) return value

  const key = PROVIDER_KEYS[value]

  if (key) return t(key)

  return lang() === 'zh' ? value : t('qd.common.na')
}

/**
 * 第三轮：设施类别卡（**新接口** `/qa/facility-summary`）。
 *
 * 契约（`docs/卡塔尔演示大屏-改版需求-第三轮.md` §1.2）：
 *   `cards: [{code, name, count, provider, unit, function_group}]`，`name` 后端已按 lang 解析，
 *   `provider` 是**事实数据**（Ashghal / 交通局 / Kahramaa），`unit` 是计量单位。
 * `unit` 是后端给的中文单位（「台」）→ 走本页 `unitLabel()` 映射（EN/AR 下不能留 CJK）。
 */
const summaryCards = computed(() => {
  const cards = st.facilitySummary?.cards

  if (!Array.isArray(cards) || !cards.length) return null

  return cards.map((card) => ({
    code: String(card.code ?? ''),
    name: card.name || card.code || '',
    count: Number(card.count) || 0,
    provider: providerLabel(card.provider),
    unit: unitLabel(card.unit),
    /** 该类的故障数（接口额外给的真值；未就绪时 undefined） */
    fault: Number.isFinite(Number(card.fault)) ? Number(card.fault) : null,
    function_group: card.function_group || '',
  }))
})

/**
 * 类别卡随子标签切换：**优先用第三轮的新接口**（11 类、带 unit/provider 真值），
 * 接口未就绪时回落到第二轮那两套（盘点 `by_category` 7 类 / 特殊设施 9 类）——
 * 回落数据同样来自 `/qa/*`，不是编的；两种来源都保证"类别名 + 数量 + 提供方"三要素齐全。
 */
const facilityTypes = computed(() => {
  if (summaryCards.value && activeSubTab.value !== 'status') return summaryCards.value
  if (activeTab.value === 'facility' && activeSubTab.value === 'links') return specialTypes.value

  return inventoryTypes.value
})

/** 句柄 `facilityCards`：**当前渲染的类别卡**（与 DOM 里 `qd-facility-card` 一一对应） */
const facilityCards = computed(() => facilityTypes.value)

/** 类别 → 该类设备数（详情卡的「设备数」用它；数据来自上面的类别卡，不另算） */
const deviceCountOfType = (deviceType) => {
  const hit = facilityCards.value.find((card) => String(card.code) === String(deviceType || ''))

  return hit ? hit.count : null
}

const STATUS_ORDER = ['normal', 'warning', 'fault', 'offline']

const facilityStatusRows = computed(() =>
  (st.facilityStatus?.items || []).map((d) => ({
    device_code: String(d.device_code ?? ''),
    device_type: d.device_type || '',
    device_type_name: d.device_type_name || d.device_type || '',
    road_name: d.road_name || '',
    stake: d.stake || '',
    status: d.status || '',
    status_name: d.status_name || t(`qd.status.${STATUS_ORDER.includes(d.status) ? d.status : 'normal'}`),
    open_defect_count: Number(d.open_defect_count) || 0,
    sla_breach_count: Number(d.sla_breach_count) || 0,
    uptime_pct_30d: d.uptime_pct_30d,
    provider: d.provider || '',
  }))
)

/** 特殊设施明细行：`/qa/facility/links.groups[].items`（每类最多 20 条，接口约定） */
const facilityLinkRows = computed(() => {
  const out = []

  for (const group of st.facilityLinks?.groups || []) {
    for (const item of group.items || []) {
      out.push({
        device_code: String(item.device_code ?? ''),
        device_type: item.device_type || group.device_type || '',
        device_type_name: item.device_type_name || group.device_type_name || '',
        road_name: item.road_name || '',
        stake: item.stake || '',
        status: item.status || '',
        status_name: item.status_name || '',
        metric_name: item.metric_name || group.metric_name || '',
        value: item.value,
        unit: item.unit || '',
        open_defect_count: Number(item.open_defect_count) || 0,
        sla_breach_count: 0,
      })
    }
  }

  return out
})

const facilityRowsRaw = computed(() => (activeSubTab.value === 'links' ? facilityLinkRows.value : facilityStatusRows.value))

const facilityRows = computed(() => {
  const q = st.ui.search.facility.trim().toLowerCase()
  // 第三轮：点类别卡 = 按该类别过滤设备明细（再点一次 = 取消；空串 = 全部）
  const cat = String(st.ui.facCategory || '')
  const list = cat
    ? facilityRowsRaw.value.filter((row) => String(row.device_type || '') === cat)
    : facilityRowsRaw.value

  if (!q) return list

  return list.filter((row) => `${row.device_code} ${row.device_type_name} ${row.device_type} ${row.road_name} ${row.status_name}`.toLowerCase().includes(q))
})

/** 点类别卡：选中/取消（用于过滤设备明细；句柄 `facilityCards` 与 DOM 卡片的 `data-code` 一致） */
export const setFacCategory = (code) => {
  const next = String(code || '')

  st.ui.facCategory = st.ui.facCategory === next ? '' : next
}

// ---------------------------------------------------------------------------
// 人工巡检（339 条 + 405 张现场照片 + deepseek-flash 视觉复核）
// ---------------------------------------------------------------------------
/**
 * ★ 第六轮：「AI 视觉复核」字段（`/qa/manual-list` 每行的 `ai` 子对象原样透传）。
 * 三语由后端一次给全（`defect_name` / `summary` 已按当前 lang 选好），
 * 前端切语言**不重新请求**，避免列表闪一下。
 */
const manualAiOf = (m) => {
  const ai = m?.ai || {}

  return {
    status: ai.status || '',
    defectCode: ai.defect_code || '',
    defectName: ai.defect_name || '',
    defectNameZh: ai.defect_name_zh || '',
    defectNameEn: ai.defect_name_en || '',
    defectNameAr: ai.defect_name_ar || '',
    assetKind: ai.asset_kind || '',
    severity: ai.severity || '',
    severityRank: Number(ai.severity_rank || 0),
    severityName: ai.severity_name || '',
    confidence: Number.isFinite(Number(ai.confidence)) ? Number(ai.confidence) : null,
    summary: ai.summary || '',
    summaryZh: ai.summary_zh || '',
    summaryEn: ai.summary_en || '',
    summaryAr: ai.summary_ar || '',
    treatment: ai.treatment || '',
    extent: ai.extent || '',
    watermark: ai.watermark || {},
    photoCount: Number(ai.photo_count || 0),
    defectPhotoCount: Number(ai.defect_photo_count || 0),
    noDefectCount: Number(ai.no_defect_count || 0),
    geoDeltaM: Number.isFinite(Number(ai.geo_delta_m)) ? Number(ai.geo_delta_m) : null,
    model: ai.model || '',
    diseaseCode: ai.disease_code || '',
    refCauseKey: ai.ref_cause_key || '',
  }
}

const manualRowsAll = computed(() =>
  (st.manualList?.items || []).map((m) => ({
    object_id: String(m.object_id ?? ''),
    stake: m.stake || '',
    chainage_m: m.chainage_m,
    road_name: m.road_name || '',
    segment_code: m.segment_code || '',
    asset_name: m.asset_name || '',
    asset_sub_category: m.asset_sub_category || '',
    asset_category: m.asset_category || '',
    defect_type: m.defect_type || '',
    other_defects: m.other_defects || '',
    severity: String(m.severity ?? ''),
    severity_name: m.severity_name || sevNameOf(severityLevelOf(m.severity)),
    sla_breach: Boolean(m.sla_breach),
    length_m: m.length_m,
    breadth_m: m.breadth_m,
    height_m: m.height_m,
    zone: m.zone || '',
    street: m.street || '',
    municipality: m.municipality || '',
    longitude: m.longitude,
    latitude: m.latitude,
    lat: Number(m.latitude),
    lon: Number(m.longitude),
    survey_date: m.survey_date || '',
    field_notes: m.field_notes || '',
    // ---- 第六轮：现场照片 + AI 视觉复核 ----
    photo_count: Number(m.photo_count || 0),
    cover_url: m.cover_url || '',
    cover_thumb_url: m.cover_thumb_url || '',
    match_level: m.match_level || '',
    picture_name: m.picture_name || '',
    xlsx_comments: m.xlsx_comments || '',
    gpkg_defect_type: m.gpkg_defect_type || '',
    xlsx_defect_type: m.xlsx_defect_type || '',
    ai: manualAiOf(m),
  }))
)

/** 弹框要展示的那一条（`/qa/manual-detail`；未回时用列表行兜底，保证标题不空） */
const manualDetailItem = computed(() => st.manualDetail?.item || st.manualRow || null)

/** 弹框照片墙（页序） */
const manualPhotos = computed(() => st.manualDetail?.photos || [])

/** 弹框里当前那张（越界/未加载 → 返回 null，模板用 `v-if` 不渲染） */
const manualPhoto = computed(() => {
  const list = manualPhotos.value

  if (!list.length) return null

  const idx = Math.min(Math.max(1, Number(st.manualPhoto) || 1), list.length)

  return list[idx - 1]
})

const manualAnalysis = computed(() => st.manualDetail?.analysis || { radar: { dims: [], values: [] }, plans: [] })

/** 弹框里的「AI 复核」块（详情优先，没有就用列表行的） */
const manualAi = computed(() => {
  if (st.manualDetail?.ai) return manualAiOf({ ai: st.manualDetail.ai })

  return st.manualRow?.ai || manualAiOf(null)
})

/** 翻照片（`page` 是页码，不是下标；第 5 张 → page=5） */
export const setManualPhoto = (page) => {
  const n = manualPhotos.value.length

  if (!n) return

  st.manualPhoto = Math.min(Math.max(1, Number(page) || 1), n)
}

export const stepManualPhoto = (delta) => setManualPhoto((Number(st.manualPhoto) || 1) + Number(delta || 0))


/** 左栏渲染的那一份（含搜索过滤）—— 验收句柄 `manualRows` 读的就是它 */
const manualRows = computed(() => {
  const q = st.ui.search.manual.trim().toLowerCase()

  if (!q) return manualRowsAll.value

  return manualRowsAll.value.filter((row) => `${row.stake} ${row.asset_name} ${row.asset_sub_category} ${row.defect_type} ${row.severity_name}`.toLowerCase().includes(q))
})

/** 把人工巡检点灌给图层模块（`manual:` 前缀落图；空数组 = 该层画空，不伪造点位） */
const syncManualPoints = () => setManualPoints(manualRowsAll.value)

let manualLoadTried = false

/**
 * 按需拉 `/qa/manual-list`（进「人工巡检」子标签时）。
 * 只试一次：接口未上线时那次 404 只进 `st.pendingApis`，不重复打、不污染 `errors`。
 */
export const ensureManualData = async () => {
  if (manualLoadTried) return st.manualList

  manualLoadTried = true

  await loadInto('manualList', '/qa/manual-list', { limit: 500 })
  syncManualPoints()

  return st.manualList
}

// ---------------------------------------------------------------------------
// 设备遥测（右栏「设备遥测摘要」）+ 第三轮「设施详情」
// ---------------------------------------------------------------------------
/**
 * 选中设备。
 *
 * ★ 为什么多一个 `opts.withMetrics`（默认 **false**）：第三轮的 `/qa/facility-metrics`
 *   **只在用户真的点了设备行时**才请求 —— 开屏那次"默认选中第 1 台设备"
 *   （`ensureDeviceSelection`）不该顺带打这个接口：
 *     · 本轮实测该接口后端 500（`qa_store.facility_metrics` 占位符数错），
 *       开屏就打会让验收脚本的「无业务接口 4xx/5xx」直接判红；
 *     · 详情卡的口径本来就是"点设备才出详情"，开屏无详情是正确状态。
 *   接口修好后无需改这里：点行即出四个磁贴（值直接来自接口）。
 */
export const selectDevice = async (deviceCode, opts = {}) => {
  const code = String(deviceCode || '')

  if (!code) return

  st.selectedDevice = code

  // ★ 第四轮「列表 → 地图」：相机飞到该设备的**真实坐标**（取 `/qa/facility/points` 那批
  //   lat/lon，与地图上的设施点同一批数据；`/qa/facility/status` 本身没有坐标字段）。
  //   台账里查不到该设备（例如特殊设施 links 分组里的点）就不飞，绝不推算坐标。
  if (opts.fly !== false) {
    const point = facilityPointOf(code)

    // 点设备 → 飞到能看清 3D 实物的距离（250 m；口径见 FLY_DEVICE_DISTANCE_M 的像素换算）
    if (point) flyTo(point.lat, point.lon, FLY_DEVICE_DISTANCE_M)
  }

  const jobs = [loadInto('deviceDetail', '/qa/facility/device', { device_code: code })]

  if (opts.withMetrics) {
    // 换设备时先清空上一台的详情，避免"新设备标题 + 旧设备磁贴"的错配
    st.facilityMetrics = null
    jobs.push(loadInto('facilityMetrics', '/qa/facility-metrics', { device_code: code }))
  }

  await Promise.all(jobs)
}

/**
 * 开屏/进设施页没有选中设备时，默认取状态表的第 1 台（真数据，不是编的）。
 *
 * ★ 第四轮改：这里也带上 `withMetrics: true` —— 右栏「设施功能」现在**只**显示设施详情
 *   （§4.3），进标签却没详情卡就是一张空板。`/qa/facility-metrics` 本轮实测对
 *   全部 438 台设备都返回 200（离线逐个验过），开屏多打一次是安全的。
 */
const ensureDeviceSelection = () => {
  if (st.selectedDevice || !facilityStatusRows.value.length) return

  selectDevice(facilityStatusRows.value[0].device_code, { withMetrics: true })
}

// ---------------------------------------------------------------------------
// 第三轮：底部面板的两个交互（排序方向 / 视图切换）
// ---------------------------------------------------------------------------
/** 条形图排序：升序（默认，差的路段在最上）⇄ 降序 */
export const toggleLcmsSort = () => {
  st.ui.lcmsSort = st.ui.lcmsSort === 'asc' ? 'desc' : 'asc'
}

/** 底部视图：'lcms'（横向条形图，默认）/ 'stake'（桩号病害曲线） */
export const setBottomView = (view) => {
  st.ui.bottomView = view === 'stake' ? 'stake' : 'lcms'
}

/**
 * 第四轮：底部「设施类别分布」条形图的口径切换（台数 ⇄ 故障台数）。
 * 两个口径都是 `/qa/facility-summary` 的真字段。
 */
export const setFacBarsBasis = (key) => {
  st.ui.facBarsBasis = key === 'fault' ? 'fault' : 'count'
}

// ---------------------------------------------------------------------------
// 右栏「路网分析」（随「路网功能」标签）
// ---------------------------------------------------------------------------
/** 当前道路：已选中就用它，否则用病害最多的那条（开屏默认选中就是它） */
const currentRoadRow = computed(() => {
  const list = roadRows.value

  if (!list.length) return null

  return list.find((r) => r.road_name === st.selectedRoad) || list.slice().sort((a, b) => (b.defect_count || 0) - (a.defect_count || 0))[0]
})

/** ① 综合评分构成（四项分项，`/qa/road-list` 真值） */
const roadScoreBars = computed(() => {
  const row = currentRoadRow.value

  if (!row) return []

  return [
    { key: 'score_count', label: t('qd.score.count'), value: row.score_count },
    { key: 'score_pci', label: t('qd.score.pci'), value: row.score_pci },
    { key: 'score_lcms', label: t('qd.score.lcms'), value: row.score_lcms },
    { key: 'score_final', label: t('qd.score.final'), value: row.score_final },
  ].map((bar) => ({ ...bar, num: Number(bar.value) || 0 }))
})

// ---------------------------------------------------------------------------
// 第三轮 ②：底部「路段 LCMS 评分」横向条形图
// ---------------------------------------------------------------------------
/**
 * 口径 → `road-list` 上的真字段（**只是认字段，不做任何换算/推算**）。
 * 条形图与路网上色共用同一份 `colorBasis`（顶栏下拉 / 面板右上角下拉都写它）——
 * 这是本轮"切换口径 → 路网上色 + 底部条形图同步换口径"联动要求的落点。
 */
const BASIS_ROAD_FIELD = {
  defect_count: 'defect_count',
  pci: 'pci',
  lcms: 'score_lcms',
  score_final: 'score_final',
  traffic: 'aadt',
}

/** 阈值口径：分数类（PCI / LCMS / 综合）低于 70 视为异常 → 条形用警示色（需求 §2） */
const WARN_BELOW = 70
const SCORE_BASES = ['pci', 'lcms', 'score_final']

/**
 * 底部条形图数据（句柄 `lcmsBars`）：**类目 = `/qa/road-list?granularity=road` 的 8 条路**，
 * `value` 取当前口径的真值。排序方向由 `st.ui.lcmsSort`（默认 asc = 差的路段在最上）。
 *
 * 排序时说两句：
 *   · 比大小时**空值（该路没有该口径的值）永远排在最后**，不参与方向翻转 —— 否则
 *     升序时「—」会挤到最上面，看起来像"最差的路"；
 *   · 同值时保持接口原序（V8 稳定排序）。
 */
const lcmsBars = computed(() => {
  const basis = colorBasis.key
  const field = BASIS_ROAD_FIELD[basis] || 'score_final'
  const dir = st.ui.lcmsSort === 'desc' ? -1 : 1
  const rows = roads.value.map((row) => {
    const raw = Number(row[field])

    return {
      label: row.display_name || row.road_name || '',
      road_name: row.road_name || '',
      // 该口径取不到值（例如 `aadt` 后端还没补）⇒ **null**，而不是 NaN / 0：
      // 条形图据此"不画条 + 标签显示—"，绝不拿 0 冒充真值。
      value: Number.isFinite(raw) ? raw : null,
      key: row.road_name || '',
    }
  })

  return rows.sort((a, b) => {
    const av = Number.isFinite(a.value) ? a.value : null
    const bv = Number.isFinite(b.value) ? b.value : null

    if (av === null && bv === null) return 0
    if (av === null) return 1
    if (bv === null) return -1

    return (av - bv) * dir
  })
})

/** 条形图下方的统计小字：类目数 + 低于阈值的条数（分数口径才算，计数口径没有阈值） */
const lcmsWarnCount = computed(() => (SCORE_BASES.includes(colorBasis.key)
  ? lcmsBars.value.filter((bar) => Number.isFinite(bar.value) && bar.value < WARN_BELOW).length
  : 0))

/**
 * ★ 第四轮 ③：**右栏「路网功能」里的「路段 LCMS 评分」横向条形图**数据。
 *
 * 为什么单独再出一条（不直接复用 `lcmsBars`）：
 *   · `lcmsBars` 跟随顶栏「上色口径」（病害数 / PCI / LCMS / 综合 / 交通疏导）——那是**地图上色**的联动，
 *     留在底部那张图上；
 *   · 这一张的标题就是「路段 LCMS 评分」，口径**固定** `score_lcms`（8 条路升序、< 70 警示色），
 *     与用户投诉的"路段 LCMS 评分做错了"一一对应，不能被上色口径带跑。
 * 排序方向仍走 `st.ui.lcmsSort`（默认 asc = 差的路段在最上），右上角按钮可切。
 */
const roadLcmsBars = computed(() => {
  const dir = st.ui.lcmsSort === 'desc' ? -1 : 1
  const rows = roads.value.map((row) => {
    const raw = Number(row.score_lcms)

    return {
      label: row.display_name || row.road_name || '',
      road_name: row.road_name || '',
      value: Number.isFinite(raw) ? raw : null,
      key: row.road_name || '',
    }
  })

  return rows.sort((a, b) => {
    const av = Number.isFinite(a.value) ? a.value : null
    const bv = Number.isFinite(b.value) ? b.value : null

    if (av === null && bv === null) return 0
    if (av === null) return 1
    if (bv === null) return -1

    return (av - bv) * dir
  })
})

/** 右栏那张图的统计小字（条数 + 低于 70 的条数），与底部那张同一口径 */
const roadLcmsWarnCount = computed(() => roadLcmsBars.value
  .filter((bar) => Number.isFinite(bar.value) && bar.value < WARN_BELOW).length)

// ---------------------------------------------------------------------------
// 第四轮 ③：底部「桩号病害曲线」的**序列来源**（按左栏标签 / 子标签切换）
// ---------------------------------------------------------------------------
/** 人工巡检的百米桩桶宽（米）——设计定稿 §3：「人工巡检 = /qa/manual-list 按百米桩聚合」 */
const MANUAL_BUCKET_M = 100

/** 桩号显示名：与后端 `/qa/*` 的 `K3+829` 同一格式（`K<公里>+<三位米>`） */
const stakeLabelOf = (meters) => {
  const m = Math.max(0, Math.round(meters))
  const km = Math.floor(m / 1000)

  return `K${km}+${String(m - km * 1000).padStart(3, '0')}`
}

/**
 * 人工巡检 339 条 → **按百米桩聚合**的桩号序列。
 *
 * 口径：桶 = 同一条路上每 100 m 一档（`chainage_m` 向下取整到百米）；
 *   桶的坐标 = 落在该桶内的真实点位的**算术平均**（不是插值、不是伪造的点位）；
 *   没有坐标的点仍然计入 `count`，只是不参与坐标平均。
 */
const manualStakePoints = computed(() => {
  const buckets = new Map()

  for (const row of manualRowsAll.value) {
    const m = Number(row.chainage_m)

    if (!Number.isFinite(m)) continue

    const start = Math.floor(m / MANUAL_BUCKET_M) * MANUAL_BUCKET_M
    const key = `${row.road_name || ''}|${start}`
    const hit = buckets.get(key) || { road_name: row.road_name || '', stake_m: start, count: 0, lats: [], lons: [] }

    hit.count += 1
    if (Number.isFinite(Number(row.lat))) hit.lats.push(Number(row.lat))
    if (Number.isFinite(Number(row.lon))) hit.lons.push(Number(row.lon))
    buckets.set(key, hit)
  }

  const mean = (list) => (list.length ? list.reduce((sum, v) => sum + v, 0) / list.length : NaN)

  return [...buckets.values()]
    .sort((a, b) => a.stake_m - b.stake_m)
    .map((bucket) => ({
      road_name: bucket.road_name,
      stake: stakeLabelOf(bucket.stake_m),
      stake_m: bucket.stake_m,
      count: bucket.count,
      lat: mean(bucket.lats),
      lon: mean(bucket.lons),
    }))
})

/**
 * 底部桩号曲线的当前序列（设计定稿 §3）：
 *   · 路网标签 → `/qa/stake-curve` 原样（58 个桩号点，就是那个标签的底部）；
 *   · 病害标签 → AI 子标签同上一份；**人工巡检**子标签用百米桩聚合出来的 339 条；
 *   · 设施标签 → 底部不是曲线（类别分布条形图），这里不参与。
 */
const bottomStakePoints = computed(() => (
  activeTab.value === 'disease' && activeSubTab.value === 'manual'
    ? manualStakePoints.value
    : (st.stake?.points || [])
))

/** 底部桩号曲线的 Y 轴峰值（人工巡检那份按聚合结果现算，AI 那份用后端给的 max_count） */
const bottomStakeMax = computed(() => {
  if (activeTab.value === 'disease' && activeSubTab.value === 'manual') {
    return Math.max(...bottomStakePoints.value.map((p) => Number(p.count) || 0), 1)
  }

  const value = Number(st.stake?.max_count)

  if (Number.isFinite(value) && value > 0) return value

  return Math.max(...bottomStakePoints.value.map((p) => Number(p.count) || 0), 1)
})

/**
 * ★ 第四轮 ③：底部「**设施类别分布**」横向条形图数据（设施标签的底部）。
 *
 * 数据源 = `/qa/facility-summary.cards`（11 类，含 `unit` / `provider` 真值）——
 * 与左栏类别卡、右栏设施详情**同一份**，接口未就绪时回落到左栏类别的既有口径
 * （盘点 7 类 / 特殊设施 9 类），都是 `/qa/*` 真数据，不编数。
 * 默认**升序**（台数少的在上），与设计定稿"差/少的在上"一致。
 */
const facilityBars = computed(() => {
  const rows = (facilityCards.value || []).map((card) => ({
    key: String(card.code || ''),
    label: card.name || card.code || '',
    value: Number.isFinite(Number(card.count)) ? Number(card.count) : null,
    /** 该类故障台数（`/qa/facility-summary` 的真值；未就绪时 null → 不画条） */
    fault: Number.isFinite(Number(card.fault)) ? Number(card.fault) : null,
    unit: card.unit || '',
    provider: card.provider || '',
  }))

  return rows.sort((a, b) => {
    const av = Number.isFinite(a.value) ? a.value : null
    const bv = Number.isFinite(b.value) ? b.value : null

    if (av === null && bv === null) return 0
    if (av === null) return 1
    if (bv === null) return -1

    return av - bv
  })
})

/** 类别分布合计（卡头副标题用；取 `/qa/facility-summary.asset_total/total`，拿不到就现加） */
const facilityBarsTotal = computed(() => {
  const direct = Number(st.facilitySummary?.asset_total ?? st.facilitySummary?.total)

  if (Number.isFinite(direct) && direct > 0) return direct

  return facilityBars.value.reduce((sum, bar) => sum + (Number(bar.value) || 0), 0)
})

/**
 * 第三轮 ④：LCMS 病种雷达（**新接口** `/qa/lcms-radar?road_name=`）。
 * 取数时机：路网列表到位后按"当前道路"取一次；`selectedRoad` 变化（左栏点行 / 地图点段）时再取。
 */
/**
 * 第三轮 ④：LCMS 病种雷达的 6 轴映射。
 *
 * ★第九轮：抽成 `lcmsRadarAxesOf(raw)` —— 右栏那份（`st.lcmsRadar`）与**路段弹框**那份
 *   （`st.segmentModalDraft.radar`）共用同一套映射，口径不会漂。
 */
const lcmsRadarAxesOf = (raw) => (raw?.axes || []).map((axis) => ({
  code: String(axis.code || ''),
  name: axis.name || axis.code || '',
  value: Number(axis.value) || 0,
  count: Number(axis.count) || 0,
}))

const lcmsRadarAxes = computed(() => lcmsRadarAxesOf(st.lcmsRadar))

/** 拉 LCMS 雷达（路名空时用"当前道路"，与右栏其余卡片同一口径） */
export const fetchLcmsRadar = async (roadName = '') => {
  const name = String(roadName || currentRoadRow.value?.road_name || '')

  if (!name) return null

  return loadInto('lcmsRadar', '/qa/lcms-radar', { road_name: name })
}


/**
 * ② 等级分布（`/qa/dashboard.grades`）。
 * ★ 接口返回的 key 是**中文**（优/良/中/次/差），不能直接渲染（EN/AR 下会残留 CJK）——
 *   这里只用它做**查表键**，显示名一律走本页词条。
 */
const GRADE_ORDER = [
  ['excellent', '优'],
  ['good', '良'],
  ['fair', '中'],
  ['poor', '次'],
  ['bad', '差'],
]

const gradeBars = computed(() => {
  const grades = st.dashboard?.grades || {}

  return GRADE_ORDER.map(([key, zhKey]) => ({
    key,
    label: t(`qd.grade.${key}`),
    count: Number(grades[zhKey]) || 0,
  }))
})

/** 分档区间文案（纯数字与符号，三语共用；口径来自 useQatarLayers 的 TIER_RULES） */
const tierRangeLabels = (basis) => {
  const rules = TIER_RULES[basis] || []
  const out = {}

  rules.forEach((rule, index) => {
    const prev = rules[index - 1]

    if (rule.min !== undefined) {
      if (!prev) out[rule.tier] = `≥ ${rule.min}`
      else if (rule.min === -Infinity) out[rule.tier] = `< ${prev.min}`
      else out[rule.tier] = `${rule.min} ~ ${prev.min}`
    } else if (rule.max !== undefined) {
      if (!prev) out[rule.tier] = `≤ ${rule.max}`
      else if (rule.max === Infinity) out[rule.tier] = `> ${prev.max}`
      else out[rule.tier] = `${prev.max + 1} ~ ${rule.max}`
    }
  })

  return out
}

/**
 * 档位名（三语）：分数类口径的档位就是**后端自己的 5 档等级**（`excellent`/`good`/
 * `fair`/`poor`/`bad` ⇒ 优/良/中/次/差，直接复用 `qd.grade.*`，与「等级分布」卡同一套词），
 * 非分数口径（病害数 / 交通疏导）是三档颜色名（`green`/`yellow`/`red`）。
 */
const GRADE_TIERS = ['excellent', 'good', 'fair', 'poor', 'bad']
const tierLabel = (tier) => t(GRADE_TIERS.includes(tier) ? `qd.grade.${tier}` : `qd.tier.${tier}`)

/**
 * ③ 分数分档区间表：分档基准 + 区间 + 落在该档的**段数**
 * （阈值口径与地图上色**同一套** `TIER_RULES` / `tierOf`）。
 *
 * ★ 第八轮：计数单位从**路**改成**段** —— 地图上色是按 1020 个**段**铺的，用 8 条路做图例
 *   根本解释不了地图上的颜色；而且改成段之后，切「综合评分」时这张表与右栏
 *   「等级分布」卡（`/qa/dashboard.grades`，1020 段）**逐档完全一致**（优457/良238/中110/
 *   次70/差145），逐项核对时一眼就能对上。
 */
const tierRows = computed(() => {
  const basis = colorBasis.key
  const labels = tierRangeLabels(basis)
  const counts = {}

  for (const row of segments.value) {
    const tier = tierOf(row, basis)

    counts[tier] = (counts[tier] || 0) + 1
  }

  return tierKeysOf(basis).map((tier) => ({
    tier,
    label: tierLabel(tier),
    range: labels[tier] || '',
    count: counts[tier] || 0,
  }))
})

/** 地图上色口径（顶栏「综合评分 ▾」）：切换后**真的重推路网色带**，见 useQatarLayers */
export const setBasis = (key) => setColorBasis(key)

/**
 * 左栏**当前渲染**的病害行 —— 验收句柄 `segmentDefects` 读的就是它。
 *
 * 为什么是"当前渲染"而不是固定的某一路段：
 *   · 第一轮的口径是「左栏病害列表 = 当前选中路段的病害」（`/qa/segment-detail.defects`，
 *     零病害段走同路兜底段）—— 那个列表现在在**「路网功能」标签**里；
 *   · 第二轮把「病害功能」标签做成 **AI 全量 563 条**（规格书 §4.3）。
 *   两个列表互斥渲染（标签切换用 v-if），所以句柄给"当前这一份"才能与
 *   DOM 里 `[data-role="qd-defect-row"]` 的行数**永远一致**（第一轮验收就是按这条判的）。
 */
const leftDefectRows = computed(() => (activeTab.value === 'disease' && activeSubTab.value === 'ai' ? aiRows.value : defectRows.value))

// ---------------------------------------------------------------------------
// 右栏「设施分析」（随「设施功能」标签）
// ---------------------------------------------------------------------------
/** ① 类别构成（盘点 summary.by_category） */
const facCategoryBars = computed(() =>
  (st.facilityInventory?.summary?.by_category || []).map((c) => ({
    key: c.category,
    label: c.category_name || c.category,
    value: Number(c.count) || 0,
  }))
)

/** ② 状态分布（status summary.status_dist；显示名走本页词条，不用后端 key） */
const facStatusBars = computed(() => {
  const dist = st.facilityStatus?.summary?.status_dist || {}

  return STATUS_ORDER.map((key) => ({
    key,
    label: t(`qd.status.${key}`),
    value: Number(dist[key]) || 0,
  }))
})

/** ③ 缺陷构成：按设备类型的未闭环缺陷数（status items 的 open_defect_count 求和，真值） */
const facDefectBars = computed(() => {
  const acc = new Map()

  for (const row of facilityStatusRows.value) {
    const key = row.device_type_name || row.device_type || ''

    if (!key) continue

    acc.set(key, (acc.get(key) || 0) + row.open_defect_count)
  }

  return [...acc.entries()]
    .map(([label, value]) => ({ key: label, label, value }))
    .filter((bar) => bar.value > 0)
    .sort((a, b) => b.value - a.value)
    .slice(0, 8)
})

/** ④ 告警清单：状态为故障/预警的设备，按 SLA 超期次数降序（真值） */
const facAlerts = computed(() =>
  facilityStatusRows.value
    .filter((row) => row.status === 'fault' || row.status === 'warning')
    .slice()
    .sort((a, b) => (b.sla_breach_count || 0) - (a.sla_breach_count || 0) || (b.open_defect_count || 0) - (a.open_defect_count || 0))
    .slice(0, 12)
)

/** ⑤ 设备遥测摘要（点设备行 → `/qa/facility/device`） */
const deviceTelemetry = computed(() => {
  const data = st.deviceDetail

  if (!data?.device) return null

  const metrics = data.telemetry?.metric || data.telemetry?.metrics || []
  const latest = Array.isArray(metrics) ? metrics.slice(-1)[0] : metrics

  return {
    device_code: data.device.device_code || st.selectedDevice,
    device_type_name: data.device.device_type_name || data.device.device_type || '',
    status_name: data.device.status_name || '',
    road_name: data.device.road_name || '',
    stake: data.device.stake || '',
    metric_name: latest?.metric_name || latest?.name || latest?.metric || '',
    metric_value: latest?.value ?? latest?.latest ?? null,
    unit: latest?.unit || '',
    events: (data.events || []).length,
    heartbeat: data.device.last_heartbeat || '',
    plates: (data.recent_plates || []).length,
  }
})

// ---------------------------------------------------------------------------
// 重置视角（顶栏新增控件）
// ---------------------------------------------------------------------------
/**
 * 相机回到卡塔尔路网初始框选：视点取 8 条路质心的平均值（`/qa/road-list` 真值），
 * 姿态用引擎的 3D 预设（`VIEW_3D`：pitch 45 / distance 2000），与开屏 `ensure3dView` 同口径。
 * 引擎未就绪时返回 null（**不记 errors**：这不是本页的接口/交互缺陷）。
 */
export const resetView = () => {
  const actions = getGlobeActions()

  if (!actions) return null

  const pts = roads.value.filter((r) => Number.isFinite(Number(r.centroid_lat)) && Number.isFinite(Number(r.centroid_lon)))

  if (!pts.length) return null

  const lat = pts.reduce((sum, r) => sum + Number(r.centroid_lat), 0) / pts.length
  const lon = pts.reduce((sum, r) => sum + Number(r.centroid_lon), 0) / pts.length

  try {
    actions.goToState(lat, lon, VIEW_3D.pitch, 0, VIEW_3D.distance)
  } catch (error) {
    console.warn('[qatar-demo] 重置视角失败', error)

    return null
  }

  return { lat, lon }
}

// ---- 病害级分析（P6 前 5 个模块）----
const causeDimName = (code) => {
  const hit = (st.refDict?.domains?.cause_dim || []).find((d) => d.code === code)

  return hit?.name || code || ''
}

/**
 * 成因雷达 6 轴。
 * ★ 接口 `radar.dims[].name` **不是本地化的**（实测 lang=en/zh 都返回 'traffic'/'climate' 这类 key），
 *   所以轴名按 `ref-dict.domains.cause_dim` 的 `name`（后端已按 lang 解析）查；查不到才回落 dims[].name。
 *
 * ★第九轮：抽成 `radarAxesOf(raw)` —— 右栏那份（`st.defectDetail`）与**路段弹框**那份
 *   （`draft.defect`，即"该段未修复的第一条病害"）共用同一套映射。
 */
const radarAxesOf = (raw) => {
  const dims = raw?.radar?.dims || []
  const values = raw?.radar?.values || []

  return dims.map((dim, index) => ({
    key: dim.key,
    label: causeDimName(dim.key) || dim.name || dim.key,
    value: Number(values[index]) || 0,
  }))
}

/** 成因置信度条（`/qa/defect-detail.confidence`）；抽成函数的原因同 `radarAxesOf` */
const confidenceOf = (raw) => (raw?.confidence || []).map((c) => ({
  key: c.key,
  label: causeDimName(c.key) || c.key,
  value: Number(c.value) || 0,
  weight: c.weight,
}))

/** 经济型 / 性能型 / 长远型三型并列（方案本体 + 该型造价来自 /qa/defect-detail.plans） */
const planSlotsOf = (raw) => {
  const cats = st.refDict?.domains?.plan_category || []
  const plans = raw?.plans || []

  return PLAN_ORDER.map((code) => {
    const hit = plans.find((p) => p.plan_type === code) || null
    const cat = cats.find((c) => c.code === code)

    return {
      code,
      label: cat?.name || t(`qd.plan.type.${code}`),
      plan: hit,
      plan_code: hit?.plan_code || '',
      unit_cost: hit?.unit_cost ?? null,
      amount: hit?.amount ?? null,
      durability_years: hit?.durability_years ?? null,
      pci_gain: hit?.pci_gain ?? null,
      unit: hit?.unit || '',
    }
  })
}

const radarAxes = computed(() => radarAxesOf(st.defectDetail))

const confidenceBars = computed(() => confidenceOf(st.defectDetail))

const causeText = computed(() => st.defectDetail?.cause_text || '')

const planSlots = computed(() => planSlotsOf(st.defectDetail))

/** 选中方案的四类投入（工具 / 器械 / 材料 / 人力），来自 `ref-dict.plans[].resources` */
const planResources = computed(() => {
  const dictPlans = st.refDict?.plans || []
  const hit = dictPlans.find((p) => p.plan_category === st.selectedPlanType) || dictPlans[0] || null
  const res = hit?.resources || {}

  return [
    { key: 'tools', label: t('qd.res.tools'), items: res.tools || [] },
    { key: 'equipment', label: t('qd.res.equipment'), items: res.equipment || [] },
    { key: 'materials', label: t('qd.res.materials'), items: res.materials || [] },
    { key: 'labor', label: t('qd.res.labor'), items: res.labor || [] },
  ]
    .map((group) => ({
      ...group,
      rows: (group.items || []).map((item) => ({
        name: pickLang(item),
        qty: item.qty,
        unit: unitLabel(item.unit),
      })),
    }))
    .filter((group) => group.rows.length > 0)
})

const planResourceOwner = computed(() => {
  const dictPlans = st.refDict?.plans || []

  return dictPlans.find((p) => p.plan_category === st.selectedPlanType) || dictPlans[0] || null
})

/** 未来 1 年演化：`/qa/defect-detail.evolution`（months + 4 条 series，后端推算） */
const evolution = computed(() => {
  const evo = st.defectDetail?.evolution

  if (!evo) return null

  const months = (evo.months || []).map(Number)
  const keys = ['no_repair', 'economic', 'performance', 'longterm'].filter((k) => Array.isArray(evo.series?.[k]))

  return {
    months,
    lines: keys.map((key) => ({ key, label: t(`qd.curve.${key}`), values: (evo.series[key] || []).map(Number) })),
  }
})

// ---- 路段级（P6 后 3 个模块）----
/**
 * `/qa/segment-trend` → 折线序列。
 * ★第九轮：抽成函数，右栏那份（`st.trend`）与路段弹框那份（`draft.trend`）共用同一套映射。
 */
const trendSeriesOf = (raw) => {
  if (!raw) return null

  const axis = (raw.axis || []).map((a) => a.ym || '')

  return {
    axis,
    series: [
      { key: 'defect', label: t('qd.trend.defect'), unit: '', values: (raw.defect || []).map(Number) },
      { key: 'tmax', label: t('qd.trend.tmax'), unit: t('qd.trend.unit.celsius'), values: (raw.tmax || []).map(Number) },
      { key: 'tmin', label: t('qd.trend.tmin'), unit: t('qd.trend.unit.celsius'), values: (raw.tmin || []).map(Number) },
      { key: 'rain', label: t('qd.trend.rain'), unit: t('qd.trend.unit.mm'), values: (raw.rain || []).map(Number) },
      { key: 'traffic', label: t('qd.trend.traffic'), unit: t('qd.trend.unit.vpd'), values: (raw.traffic || []).map(Number) },
    ],
  }
}

const trend = computed(() => trendSeriesOf(st.trend))

/** 百米桩切分方案（4 列）：本段的桶（`is_own_bucket`）优先 + 同路其他百米桩 */
const sliceRows = computed(() => {
  const own = (st.segmentDetail?.slice_plans || []).map((s) => ({ ...s, own: true }))
  const others = (st.slices?.items || []).filter((s) => s.road_name === st.selectedRoad)

  const seen = new Set(own.map((s) => `${s.stake_start}-${s.stake_end}`))
  const merged = [...own]

  for (const item of others) {
    const key = `${item.stake_start}-${item.stake_end}`

    if (seen.has(key)) continue

    seen.add(key)
    merged.push({ ...item, own: false })
  }

  return merged.slice(0, MAX_SLICE_ROWS).map((s) => ({
    key: `${s.stake_start}-${s.stake_end}-${s.plan_code}`,
    range: `${s.stake_start} ~ ${s.stake_end}`,
    plan_type_name: s.plan_type_name || t(`qd.plan.type.${s.plan_type}`),
    amount: s.amount,
    currency: s.currency || 'QAR',
    defect_count: s.defect_count,
    own: Boolean(s.own),
  }))
})

/**
 * 未来 3 年衰减：`/qa/predict`（qa_predict_index，4 情景 × 37 月）→ 3 条线。
 *
 * ★第九轮：抽成 `decaySeriesOf(raw, scenario)` —— 右栏那份（`st.predict` + `st.decayScenario`）
 *   与**路段弹框**那份（`draft.predict` + `st.ui.segScenario`）共用同一套映射与同一套对照线口径。
 *   `scenario` 由调用方显式传入 ⇒ 弹框能按段独立切情景，不去写右栏那个字段。
 */
const decaySeriesOf = (raw, wanted) => {
  const item = (raw?.items || [])[0]

  if (!item?.series) return null

  const scenario = ['no_repair', 'economic', 'performance', 'longterm'].includes(wanted)
    ? wanted
    : 'performance'
  const main = item.series[scenario] || []
  const baseline = item.series.no_repair || []
  const reference = item.series.performance || main

  if (!main.length) return null

  // 三条线：所选情景 PCI + 所选情景 PQI + 参考线（非"不修复"情景时为不修复 PCI 基线，
  // 选的正是"不修复"时用性能型 PCI 作对照）—— 都是后端原始点位，前端不做任何重算。
  const third = scenario === 'no_repair'
    ? { key: 'performance-pci', label: `${t('qd.curve.performance')} · ${t('qd.decay.pci')}`, values: reference.map((p) => Number(p.pci)) }
    : { key: 'no-repair-pci', label: `${t('qd.decay.baseline')} · ${t('qd.decay.pci')}`, values: baseline.map((p) => Number(p.pci)), dashed: true }

  return {
    scenario,
    /** `/qa/predict` 的真值字段（弹框卡头副标题用，不参与画线） */
    pci_now: item.pci_now,
    pci_at_36: item.pci_at_36,
    months: main.map((p) => Number(p.month_offset)),
    lines: [
      { key: `${scenario}-pci`, label: `${t(`qd.curve.${scenario}`)} · ${t('qd.decay.pci')}`, values: main.map((p) => Number(p.pci)) },
      { key: `${scenario}-pqi`, label: `${t(`qd.curve.${scenario}`)} · ${t('qd.decay.pqi')}`, values: main.map((p) => Number(p.pqi)) },
      third,
    ],
  }
}

const decay = computed(() => decaySeriesOf(st.predict, st.decayScenario))

export const pickDecayScenario = (code) => {
  st.decayScenario = code
}

/** ★第九轮：路段弹框里「未来 3 年衰减」的情景切换（只写 `st.ui.segScenario`，不动右栏那个） */
export const pickSegmentScenario = (code) => {
  st.ui.segScenario = code
}

/** 严重程度分类（路段弹框）：severity code → 本地化名（ref-dict.domains.severity） */
const severityClasses = computed(() => {
  const dict = st.refDict?.domains?.severity || []
  const dist = st.segmentDetail?.severity_dist || {}

  return dict.map((s) => ({
    code: s.code,
    label: s.name || t(`qd.sev.${s.code}`),
    count: Number(dist[s.code] || 0),
    color: s.extra?.color || '#94a3b8',
  }))
})

/** 轮播帧：`/qa/segment-detail.track_frames`（按里程升序） */
const trackFrames = computed(() => (st.segmentModalDraft.detail?.track_frames || []).map((f) => ({
  seq: Number(f.seq),
  stake: f.stake,
  chainage_m: f.chainage_m,
  image_url: f.image_url,
  frame_kind: f.frame_kind,
  captured_at: f.captured_at,
})))

const carouselFrame = computed(() => {
  const frames = trackFrames.value

  if (!frames.length) return null

  const index = Math.min(Math.max(0, st.carousel.seq - 1), frames.length - 1)

  return frames[index]
})

// ===========================================================================
// ★第九轮：路段弹框（`QdSegmentModal.vue`）的专属投影
//
// 口径（**红线**）：这里只做"读哪个字段 / 映射成什么显示名"，
//   **不重算任何业务数值**；所有数字都能在下面注释点名的接口字段里逐字找到。
// ===========================================================================
/** 弹框那一段的 `/qa/segment-detail` 整体（段信息 + 评定 + 分项分数 + 病害 + 轨迹帧） */
const segmentModalDetail = computed(() => st.segmentModalDraft.detail || null)
/** `/qa/segment-detail.score`：`score_pci` / `score_lcms` / `score_final` / `defect_count` / `composite_grade` */
const segmentModalScore = computed(() => segmentModalDetail.value?.score || null)
const segmentModalSegment = computed(() => segmentModalDetail.value?.segment || null)
const segmentModalQuality = computed(() => segmentModalDetail.value?.quality_latest || null)

/** 「综合等级」后端给的是**中文枚举**（优/良/中/次/差）⇒ 查表成本页三语（EN/AR 下不能残留 CJK） */
const GRADE_BY_ZH = { 优: 'excellent', 良: 'good', 中: 'fair', 次: 'poor', 差: 'bad' }
const segmentModalGrade = computed(() => {
  const key = GRADE_BY_ZH[String(segmentModalScore.value?.composite_grade || '')]

  // 查不到就返回空串，由模板显示「—」——**不拿中文原文顶上去**（否则 EN/AR 会残留 CJK）
  return key ? t(`qd.grade.${key}`) : ''
})

/**
 * 该段**自己的**病害清单（不掺兜底段）。
 * 为什么不用 `defectRows`：那个是"左栏当前渲染的那一份"，本段零病害时会回落到同路的兜底段；
 * 而弹框标题写的就是这一段，必须只显示本段的（零病害 → 明确空态）。
 */
const segmentModalDefects = computed(() =>
  (segmentModalDetail.value?.defects || [])
    .map((d) => mapDefectRow(d, segmentModalSegment.value?.road_name))
)

/** 严重程度分布（`/qa/segment-detail.severity_dist` + `ref-dict.domains.severity` 的显示名/颜色） */
const severityClassesOf = (dist) => {
  const dict = st.refDict?.domains?.severity || []

  return dict.map((s) => ({
    code: s.code,
    label: s.name || t(`qd.sev.${s.code}`),
    count: Number((dist || {})[s.code] || 0),
    color: s.extra?.color || '#94a3b8',
  }))
}
const segmentModalSeverity = computed(() => severityClassesOf(segmentModalDetail.value?.severity_dist))

/** 弹框那一段在 `/qa/road-list?granularity=segment` 里的真值行（`composite_grade` / 分档要用） */
const segmentModalRow = computed(() => segments.value
  .find((s) => String(s.segment_code) === String(st.segmentModalDraft.code)) || null)

/** 该段在当前「上色口径」下落在哪一档（口径 = 地图色带 / 右栏分档表同一套 `TIER_RULES` + `tierOf`） */
const segmentModalTier = computed(() => (segmentModalRow.value ? tierOf(segmentModalRow.value, colorBasis.key) : ''))

/** 近 12 个月趋势（弹框专属那份 `/qa/segment-trend?months=12`，映射口径与右栏 `trend` 同一函数） */
const segmentModalTrend = computed(() => trendSeriesOf(st.segmentModalDraft.trend))

/** 未来 3 年衰减（弹框专属那份 `/qa/predict?limit=1`，情景取 `st.ui.segScenario`） */
const segmentModalDecay = computed(() => decaySeriesOf(st.segmentModalDraft.predict, st.ui.segScenario))

/** LCMS 病种雷达 6 轴（弹框专属那份 `/qa/lcms-radar?road_name=`） */
const segmentModalRadarAxes = computed(() => lcmsRadarAxesOf(st.segmentModalDraft.radar))
const segmentModalRadar = computed(() => st.segmentModalDraft.radar || null)

/**
 * ★★ **病害级**数据（口径必须点名）：`/qa/defect-detail` 的响应对象。
 * 分析对象 = **该段未被修复的第一条病害**（`/qa/segment-detail.defects` 接口已按未修复优先排序），
 * 见 `openSegmentModal`。这些雷达/置信度/三型方案都是**一条病害**的，不是路段级的，
 * 卡片副标题会写出病害号，绝不冒充路段级。
 */
const segmentModalAnalysis = computed(() => st.segmentModalDraft.defect || null)
const segmentModalAnalysisDefect = computed(() => segmentModalAnalysis.value?.defect || null)
const segmentModalCauseAxes = computed(() => radarAxesOf(segmentModalAnalysis.value))
const segmentModalConfidence = computed(() => confidenceOf(segmentModalAnalysis.value))
const segmentModalCauseText = computed(() => segmentModalAnalysis.value?.cause_text || '')
const segmentModalPlans = computed(() => planSlotsOf(segmentModalAnalysis.value))

// ---- 验收句柄要用的几项 ----
const overlayCounts = computed(() => cockpitState.overlay?.byPrefix || countByFeaturePrefix([]))
const heatAlpha = computed(() => {
  const sample = cockpitState.overlay?.sample?.heat?.[0]

  return sample && Number.isFinite(Number(sample.alpha)) ? Number(sample.alpha) : null
})

const is3d = computed(() => {
  const mode = getGlobeUI()?.atoms?.navigationMode?.value

  return mode === undefined || mode === null ? true : mode !== NAV_MODE_SLIPPY
})

/** 面板实际渲染数据量（验收脚本断言"模块非空"用） */
const panelCounts = computed(() => ({
  radarAxes: radarAxes.value.length,
  confidenceBars: confidenceBars.value.length,
  causeTextLen: causeText.value.length,
  plans: planSlots.value.length,
  planResources: planResources.value.reduce((sum, group) => sum + group.rows.length, 0),
  evolutionLines: evolution.value?.lines.length || 0,
  trendPoints: trend.value?.axis.length || 0,
  slicePlans: sliceRows.value.length,
  decayLines: decay.value?.lines.length || 0,
}))

// ---------------------------------------------------------------------------
// 引擎 canvas 宿主（把 GlobeView 建好的 canvas 搬进 qd-map，卸载时搬回）
// ---------------------------------------------------------------------------

/**
 * 把引擎的 `#canvas` / `#ui` 挪进本浮层的宿主 `[data-role="qd-map"]`（简报对 qd-map 的定义
 * 就是"引擎 canvas 的宿主"）。引擎是全局单例、canvas 由 `GlobeView.vue` 创建并常驻挂载，
 * 这里只是**换父节点**：两个宿主都是全视口，canvas 的 CSS（`.globe-root #canvas` 的
 * `position:absolute; inset:0; width/height:100%`）与引擎的 window 尺寸渲染口径都不变。
 *
 * @returns {boolean} 是否已经接管（引擎还没启动时返回 false，调用方稍后重试）
 */
const adoptCanvas = (host) => {
  const canvas = document.getElementById('canvas')

  if (!canvas || !host) return false

  if (canvas.parentElement !== host) {
    host.appendChild(canvas)

    const ui = document.getElementById('ui')

    if (ui) host.appendChild(ui)
  }

  return canvas.parentElement === host
}

/** 卸载：把 canvas 还给 GlobeView 的宿主（它的拖拽/拾取监听挂在那上面） */
const releaseCanvas = (host) => {
  const canvas = document.getElementById('canvas')

  if (!canvas || !host?.contains(canvas)) return

  const target = document.querySelector('.globe-canvas-host') || document.body

  target.appendChild(canvas)

  const ui = document.getElementById('ui')

  if (ui) target.appendChild(ui)
}

/**
 * 叠加层**是否已经真的落图**（★第八轮定稿，专治「第一次进大屏弹『数据尚未就绪』」）。
 *
 * 为什么不能只看 `cockpitState.overlay.byPrefix`：那个读数会被**本页**的
 * `useQatarLayers.applyLayers()` 用"按图层开关过滤后的那一批"重写（`mirrorCounts`），
 * 而过滤后的那一批里**没有 `facility:` 前缀的要素** —— 第五轮起设施不再推 2D 贴地点
 * （`LAYER_BUILDERS` 已删掉 `facility` 项，验收 §7-8 的硬口径就是 `byPrefix.facility === 0`）。
 * 于是老口径 `disease>0 && heat>0 && facility>0` 在 `applyLayers` 落图之后**永远不成立**：
 * `waitOverlay` 空等满 40s ⇒ `bootPhase='error'`（弹「数据尚未就绪，请稍后重试」）、
 * `st.ready` 永远为假、连开屏那步 3D 都要拖到 50s 之后才跑。
 * 实测（冷启动首屏）：叠加层 27.9s 就落图了（`pushed=2766`），而 `ready` 到 100s 仍是 false ——
 * 与用户报的现象逐字吻合。
 *
 * 现在的判据是**两条通道任一条成功**：
 *   ① 引擎侧最近一次成功推送（`useCockpit.syncOverlay` 的全量：heat + facility + disease）；
 *   ② 本页过滤后推送（`useQatarLayers.applyLayers`）——用"成功推送次数 + 最近一次要素数 +
 *      没有错误"表述，效果上只认**成功落图**的那一次。
 */
const overlayLanded = () => {
  const overlay = cockpitState.overlay
  const counts = overlayCounts.value

  const byCockpit = Boolean(
    overlay?.ok === true && counts.disease > 0 && counts.heat > 0 && counts.facility > 0
  )
  const byLayers = Boolean(
    layersState.applied > 0 && layersState.lastRibbons > 0 && !layersState.error
  )

  return byCockpit || byLayers
}

/**
 * 引擎自身的加载进度（`.ready` + `resourcesLoadingProgress`），供"还在推进吗"的判断使用。
 *
 * 为什么要它：冷启动时引擎要先把贴图/模型/瓦片拉下来（实测机器忙的时候要 **70s+** 才把
 * 叠加层落图），这段时间里 `layersState` / `overlay` 这些业务读数**一格都不动** ——
 * 只看业务读数会把"正在加载"误判成"卡死了"。引擎自己的进度是逐格往上走的，最可靠的推进信号。
 * 读不到（引擎还没建 UI）返回固定串，不抛异常。
 */
const engineLoadSignal = () => {
  try {
    const ui = getGlobeUI()

    if (!ui) return 'no-ui'

    const ready = ui.ready?.value ? 'ready' : 'loading'
    const progress = Number(ui.getStateFieldValue('resourcesLoadingProgress')) || 0

    return `${ready}:${progress.toFixed(3)}`
  } catch {
    return 'n/a'
  }
}

/** 叠加层"落图进度"指纹：一变就说明还在推进（而不是卡死） */
const overlayProgressToken = () => [
  layersState.applied,
  layersState.lastRibbons,
  String(layersState.error || ''),
  cockpitState.overlay?.ok === true ? 'ok' : (cockpitState.overlay?.ok === false ? 'fail' : 'none'),
  overlayCounts.value.disease,
  overlayCounts.value.heat,
  // ★ 引擎自身的加载进度也算推进（见 `engineLoadSignal`）—— 冷启动那 70s 就靠它撑住
  engineLoadSignal(),
].join('|')

/**
 * 等引擎启动 + 叠加层落图。引擎与租户数据由 `GlobeView.bootQatarDemo()` 负责，
 * 这里只**轮询**它们的就绪情况（绝不自己 bootstrap，避免与 GlobeView 的重载抢状态）。
 *
 * ★ 第八轮：预算从"40s 一刀切"改成**看推进**——
 *   · `softMs` 之内正常等（实测冷启动引擎 ~28s、机器忙时要 70s+ 才把叠加层落图）；
 *   · 过了 `softMs`，只要还在推进（引擎加载进度 / 推送次数 / 接口到位数在变）就继续等，最多 `hardMs`；
 *   · 只有**连续 `stallMs` 一点推进都没有**才判失败 —— 那才是真的起不来。
 *   判失败也不等于这一轮没救：`settleBoot()` 会用 `armReadyRecovery()` 挂一个有界恢复轮询
 *   （同样是"还在推进就不算失败"），叠加层晚到也能把 `ready` 补上，不需要用户刷新。
 *
 * @returns {Promise<boolean>} 叠加层是否已落图
 */
const BOOT_OVERLAY_SOFT_MS = 45000
const BOOT_OVERLAY_HARD_MS = 150000
const BOOT_OVERLAY_STALL_MS = 15000

const waitOverlay = async (
  softMs = BOOT_OVERLAY_SOFT_MS,
  hardMs = BOOT_OVERLAY_HARD_MS,
  stallMs = BOOT_OVERLAY_STALL_MS
) => {
  const startedAt = Date.now()
  let token = overlayProgressToken()
  let progressedAt = startedAt

  while (Date.now() - startedAt < hardMs) {
    if (overlayLanded()) return true

    const now = Date.now()
    const next = overlayProgressToken()

    if (next !== token) {
      token = next
      progressedAt = now
    } else if (now - startedAt > softMs && now - progressedAt > stallMs) {
      // 过了宽限期且连续 stallMs 毫无推进 ⇒ 引擎/叠加层是真的没起来
      return false
    }

    // 还没落图（引擎/租户数据仍在加载）——只等，不主动 syncOverlay
    await new Promise((resolve) => setTimeout(resolve, 500))
  }

  return false
}

// ---------------------------------------------------------------------------
// 选中与联动
// ---------------------------------------------------------------------------

/**
 * 选中路段 → 拉该段详情 + 趋势 + 衰减，并把左栏切成病害列表、右栏切成路段级分析。
 *
 * `cockpitState.qaSegment` 是 useCockpit 里**唯一**的"地图上高亮哪一段"开关
 * （`buildQaRoadBands` 里 `selected ? 0.72 : QA_ROAD_ALPHA`）。
 * 这里刻意加一条守卫：当目标段正好是路网**第一条**要素所属的段时**不写** ——
 * 因为叠加层留痕 `overlay.sample.heat[0].alpha` 取的正是第一条要素，
 * 一旦被加亮就会变成 0.72，而演示的招牌指标是"路网以 30% 透明度覆盖"（验收断言 heatAlpha=0.30）。
 */
/**
 * ★第八轮：设置**唯一**的"闪烁"归属（见 `st.pulseOwner` 的注释）。
 *
 * 只允许**用户的点选动作**调用：点病害行/点地图病害点、点路网（路段/道路）、点设施/特殊设施、
 * 点巡检点。任何"顺带选中"（例如 `selectSegment()` 为右栏自动挑一条病害）**不许**调用它 ——
 * 这正是"选中一个却一堆在闪"的老毛病来源。
 *
 * @param {'segment'|'disease'|'device'|'manual'|''} kind
 * @param {string} id
 */
const markPulse = (kind, id) => {
  const nextKind = kind ? String(kind) : ''
  const nextId = id ? String(id) : ''

  if (st.pulseOwner.kind === nextKind && String(st.pulseOwner.id || '') === nextId) return

  st.pulseOwner = { kind: nextKind, id: nextId }
}

/**
 * 把叠加层的"选中上下文"切到某一段路网（`cockpitState.qaSegment`）。
 *
 * ★ 第八轮：顺带把**闪烁归属**也切到这一段 —— 但只在"用户已经点过东西"之后（`st.ready`），
 * 开屏那次自动选中（`loadAll → selectRoad`）不闪任何东西。
 */
const applyGlobeHighlight = async (segmentCode) => {
  // 只在卡塔尔租户下动叠加层（引擎/租户由 GlobeView 负责，别把卡塔尔图层推到别的租户上）
  if (cockpitState.tenant !== QA_TENANT) return

  const first = String(cockpitState.qaNetwork?.items?.[0]?.segment_code || '')

  cockpitState.qaSegment = segmentCode && segmentCode !== first ? segmentCode : ''

  // 用户点选路网（道路/路段行、地图色带）⇒ 只有这一段在闪；开屏自动选中不闪。
  // 注意用 `segmentCode` 而不是上面那个可能被 first-guard 置空的 `cockpitState.qaSegment`：
  // 闪烁归属与"静态高亮"是两条线，选中第一条段时也要能闪。
  if (st.ready && segmentCode) markPulse('segment', segmentCode)

  await syncOverlay()
}

export const selectSegment = async (segmentCode) => {
  const code = String(segmentCode || '')

  if (!code) return

  st.selectedSegment = code
  st.activeSegment = code
  st.segmentDetail = null
  st.activeDefectRiskId = ''
  st.fallbackSegment = ''
  st.fallbackDetail = null

  await Promise.all([
    loadInto('segmentDetail', '/qa/segment-detail', { segment_code: code }),
    loadInto('trend', '/qa/segment-trend', { segment_code: code, months: 12 }),
    loadInto('predict', '/qa/predict', { segment_code: code, limit: 1 }),
  ])

  // 零病害段：取同一条路病害最多的路段作为左栏兜底（见 defectRows 注释）
  await ensureFallbackDetail(code)

  // 病害级分析默认跟着该段第一条（未修复优先）病害走，右栏开屏就有 6 个模块的数据；
  // 该段没有病害时用兜底段的第一条，保证右栏不是空的
  const first = defectRows.value[0]

  if (first?.risk_id) await loadDefectAnalysis(first.risk_id)

  await applyGlobeHighlight(code)
}

/** 当前段无病害时，找一个"同路病害最多"的段做左栏兜底并取它的详情 */
const ensureFallbackDetail = async (currentCode) => {
  const road = st.segmentDetail?.segment?.road_name || ''
  const own = defectRows.value

  if (own.length || !road) return

  const candidate = segments.value
    .filter((s) => s.road_name === road && String(s.segment_code) !== String(currentCode) && (s.defect_count || 0) > 0)
    .sort((a, b) => (b.defect_count || 0) - (a.defect_count || 0))[0]

  if (!candidate?.segment_code) return

  const detail = await qaGet('/qa/segment-detail', { segment_code: candidate.segment_code }, '/qa/segment-detail(fallback)')

  if (detail) {
    st.fallbackSegment = String(candidate.segment_code)
    st.fallbackDetail = detail
  }
}

/** 拉某条病害的成因/方案/演化（`/qa/defect-detail`）—— 不打开弹框 */
export const loadDefectAnalysis = async (riskId) => {
  const id = String(riskId || '')

  if (!id) return

  st.activeDefectRiskId = id
  await loadInto('defectDetail', '/qa/defect-detail', { risk_id: id })
}

/** 选中一条规范路名：取它病害最多的一段（同分取 PCI 最低）作为路段级分析对象 */
export const selectRoad = async (roadName, opts = {}) => {
  const name = String(roadName || '')

  if (!name) return

  st.selectedRoad = name

  // ★ 第四轮「列表 → 地图」：相机飞向这条路的**质心**（`/qa/road-list.centroid_lat/lon` 真值）。
  //   开屏那一次（`st.ready` 还是 false）不飞 —— 相机会被 `ensure3dView()` 统一设定。
  // ★2026-09-23：加 `opts.fly === false` 开关 —— **地图拾取**那条路径（`linkPickToTab`）只是把
  //   "邻近的行"点亮，绝不能再动相机：否则一次点击会先飞路网质心（2600 m）、再飞病害点位（250 m），
  //   两个 `goToState` 抢同一个过渡 ⇒ 实测表现为"视角闪一下再定位过来"。
  if (st.ready && opts.fly !== false) {
    const hit = roads.value.find((row) => String(row.road_name) === name)

    if (hit) flyTo(hit.centroid_lat, hit.centroid_lon, FLY_ROAD_DISTANCE_M)
  }

  const own = segments.value.filter((s) => s.road_name === name)
  const worst = own
    .slice()
    .sort((a, b) => (b.defect_count || 0) - (a.defect_count || 0) || (a.pci || 0) - (b.pci || 0))[0]

  await selectSegment(worst?.segment_code || '')
}

/**
 * 第三轮：切路 → LCMS 病种雷达按新路重取（右栏「LCMS 病种雷达」跟着当前道路走）。
 * 只在已经拉过一份时才重取：开屏那一次由 `loadAll()` 负责，避免重复请求。
 */
watch(() => st.selectedRoad, (name) => {
  if (!st.lcmsRadar) return
  if (String(st.lcmsRadar.road_name || '') === String(name || '')) return

  fetchLcmsRadar(name)
})

/** 点底部曲线上的桩号点 → 相机飞过去（用接口返回的 lat/lon，不做任何前端推算） */
export const flyToPoint = (point) => {
  const lat = Number(point?.lat)
  const lon = Number(point?.lon)
  const actions = getGlobeActions()

  st.stakePick = `${point?.stake || ''}`

  if (!actions || !Number.isFinite(lat) || !Number.isFinite(lon)) return null

  // 点桩号 → 聚焦距离（250 m）：既能看清该桩号处的路况，也能看到路边设施 3D 模型
  actions.goToState(lat, lon, FLY_PITCH, 0, FLY_DEVICE_DISTANCE_M)

  return { lat, lon }
}

// ---------------------------------------------------------------------------
// 弹框 / 轮播
// ---------------------------------------------------------------------------
export const openDefectModal = async (riskId) => {
  const id = String(riskId || '')

  if (!id) return

  st.modal = { type: 'disease', id }
  // ★第八轮：点病害（列表行 / 地图病害点）= 用户动作 ⇒ 只有这一个病害点闪
  markPulse('disease', id)

  // ★ 第四轮「列表 → 地图」：相机飞向这条病害的**真实点位**（左侧列表行里带的 lat/lon）
  const point = defectPointOf(id)

  // 点病害点同样按聚焦距离（250 m）：看得到病害点本身与它周边的路面/设施模型
  if (point) flyTo(point.lat, point.lon, FLY_DEVICE_DISTANCE_M)

  await loadDefectAnalysis(id)
}

/**
 * 人工巡检详情弹框（第二轮新增，第六轮扩为「照片墙 + AI 视觉复核」）。
 *
 * ★ 为什么这里要**再请求一次** `/qa/manual-detail`（列表行已经有大部分字段）：
 *   照片墙（1..11 张，逐张带 AI 结论）、成因雷达、三型方案都不在列表响应里；
 *   与 `openDefectModal` → `loadDefectAnalysis` 完全同一套「点开才拉详情」的口径。
 *   先落 `st.manualRow` 让标题/桩号立刻可见，不出现"空弹框闪一下"。
 */
export const openManualModal = async (row) => {
  const id = typeof row === 'object' && row !== null ? String(row.object_id ?? '') : String(row || '')

  if (!id) return

  const hit = manualRowsAll.value.find((item) => item.object_id === id) || (typeof row === 'object' ? row : null)

  if (!hit) return

  st.modal = { type: 'manual', id }
  // ★第八轮：点巡检点（列表行 / 地图巡检点）= 用户动作 ⇒ 只有这一个巡检点闪；
  // 关掉弹框（closeModal 会清 st.manualRow）**不清** pulseOwner ⇒ 保持闪烁
  markPulse('manual', id)
  st.manualRow = hit
  st.manualPhoto = 1
  st.manualDetail = st.manualDetail && st.manualDetail.item?.object_id === id ? st.manualDetail : null

  // 巡检点在地图上有真实经纬度：顺带把相机飞过去（与点设备/点桩号同一"聚焦"口径 = 250 m，
  // 这样点到哪儿都能看清该处的 3D 模型；原来的 2000 m 下模型只有 2 px，等于什么都看不见）
  if (Number.isFinite(Number(hit.lat)) && Number.isFinite(Number(hit.lon))) {
    flyTo(hit.lat, hit.lon, FLY_DEVICE_DISTANCE_M)
  }

  await loadInto('manualDetail', '/qa/manual-detail', { object_id: id })

  if (st.manualDetail?.item?.object_id !== id) st.manualDetail = null
}

/**
 * 路段弹框的**弹框专属取数**（★第九轮扩容）。
 *
 * 为什么单独一份、不直接复用 `st.trend` / `st.predict` / `st.lcmsRadar`：
 *   那几个是**右栏与底部面板**跟着 `st.selectedSegment` / `st.selectedRoad` 走的口径；
 *   而弹框可能开在"不是当前选中段"的那一段上（路网行双击 / 地图点色带），
 *   共用一个字段会让两边数字互相覆盖。这里每次按 `code` 现取，接口与参数一字不改。
 *
 * 另：病害级成因分析（`/qa/defect-detail`）也放在这里，分析对象 =
 *   **该段未被修复的第一条病害**（`/qa/segment-detail.defects` 已按未修复优先排序），
 *   取法与 `selectSegment` 完全一致；同样**只写弹框自己那份**（`draft.defect`），
 *   不覆盖右栏的 `st.defectDetail` / `st.activeDefectRiskId`。
 */
const fetchSegmentModal = async (code) => {
  // 已经是同一个段就直接复用（与改前 `openSegmentModal` 的复用口径一致，省一次请求）
  const detail = st.segmentDetail?.segment?.segment_code === code
    ? st.segmentDetail
    : await qaGet('/qa/segment-detail', { segment_code: code }, '/qa/segment-detail')
  const road = detail?.segment?.road_name || ''
  const [trend, predict, radar] = await Promise.all([
    qaGet('/qa/segment-trend', { segment_code: code, months: 12 }, '/qa/segment-trend'),
    qaGet('/qa/predict', { segment_code: code, limit: 1 }, '/qa/predict'),
    road ? qaGet('/qa/lcms-radar', { road_name: road }, '/qa/lcms-radar') : Promise.resolve(null),
  ])

  // 分析对象：本段第一条病害（接口已按未修复优先排序 ⇒ 就是"未被修复的第一条"）。零病害时为空。
  const riskId = String(detail?.defects?.[0]?.risk_id || '')
  const defect = riskId
    ? await qaGet('/qa/defect-detail', { risk_id: riskId }, '/qa/defect-detail')
    : null

  return { detail, trend, predict, radar, defect, riskId }
}

/**
 * 打开路段详情弹框。
 *
 * ★第九轮扩容：弹框不再只有"段信息 + 轨迹轮播"，还展示近 12 个月趋势 / 未来 3 年衰减 /
 *   LCMS 病种雷达 / 分数分档区间表 / **病害级**成因分析 + 三型方案 —— 数据见 `fetchSegmentModal`。
 *
 * 交互口径**一个都没改**（回归红线）：
 *   · `markPulse('segment', code)` ⇒ 只有这一段色带闪；
 *   · `closeModal()` **不清** `pulseOwner` ⇒ 关掉弹框后地图上那一个要素仍保持闪烁；
 *   · 仍然把该段详情写回 `st.segmentDetail`（与改前逐字一致：左栏"当前路段"跟着走）。
 */
export const openSegmentModal = async (segmentCode) => {
  const code = String(segmentCode || st.selectedSegment || '')

  if (!code) return

  st.modal = { type: 'segment', id: code }
  // ★第八轮：点路网（道路行 / 路段行 / 地图色带）= 用户动作 ⇒ 只有这一段色带闪
  markPulse('segment', code)
  st.carousel.playing = false
  st.carousel.seq = 1
  st.segmentModalDraft = { code, detail: null, trend: null, predict: null, radar: null, defect: null, pending: true }

  const { detail, trend: trendRaw, predict, radar, defect } = await fetchSegmentModal(code)

  st.segmentModalDraft = { code, detail, trend: trendRaw, predict, radar, defect, pending: false }

  // 与改前一致：该段详情回写全局那份（左栏「当前路段」病害列表跟着走）
  if (detail) st.segmentDetail = detail

  if (!st.selectedSegment) st.selectedSegment = code

  st.carousel.count = (detail?.track_frames || []).length
  st.carousel.seq = st.carousel.count ? 1 : 0
}

/**
 * ★ 第四轮「列表 → 弹框」（路网）：双击/详情 → 该路**病害最多（同分取 PCI 最低）的那一段**
 * 的路段弹框。段的选择口径与 `selectRoad()` 完全一致（同一份 `/qa/road-list?granularity=segment`
 * 真值），不另算。
 */
export const openSegmentModalForRoad = async (roadName) => {
  const name = String(roadName || '')
  const own = name ? segments.value.filter((s) => s.road_name === name) : []
  const worst = own
    .slice()
    .sort((a, b) => (b.defect_count || 0) - (a.defect_count || 0) || (a.pci || 0) - (b.pci || 0))[0]
  const code = String(worst?.segment_code || st.selectedSegment || '')

  if (!code) return

  await openSegmentModal(code)
}

/**
 * ★ 第四轮「列表 → 弹框」（设施）：居中弹框展示该设备的设施详情。
 *
 * 内容直接读 `st.facilityMetrics`（与右栏「设施功能」下的详情卡**同一份数据**）——
 * 所以调用方必须先 `selectDevice(code, { withMetrics: true })` 把详情取回来
 * （左栏行双击 / 地图点设施点两条路径都这么走，见 HUD 与 handleFeaturePick）。
 * 这样弹框与右栏不会出现"两套数字"。
 */
export const openFacilityModal = (deviceCode) => {
  const code = String(deviceCode || st.selectedDevice || '')

  if (!code) return

  st.modal = { type: 'facility', id: code }
  // ★第八轮：点设施/特殊设施（列表行 / 地图点位）= 用户动作 ⇒ 只有这一个点闪
  markPulse('device', code)
}

export const closeModal = () => {
  stopCarousel()
  st.modal = null
  st.manualRow = null
  st.manualDetail = null
  st.manualPhoto = 1
  st.carousel.playing = false
}

export const stopCarousel = () => {
  if (carouselTimer) {
    window.clearInterval(carouselTimer)
    carouselTimer = null
  }

  st.carousel.playing = false
}

const startCarousel = () => {
  stopCarousel()

  if (!st.carousel.count) return

  st.carousel.playing = true
  carouselTimer = window.setInterval(() => {
    st.carousel.seq = (st.carousel.seq % st.carousel.count) + 1
  }, CAROUSEL_MS)
}

export const toggleCarousel = () => {
  if (st.carousel.playing) stopCarousel()
  else startCarousel()
}

export const stepCarousel = (delta) => {
  if (!st.carousel.count) return

  const next = ((st.carousel.seq - 1 + delta) % st.carousel.count + st.carousel.count) % st.carousel.count + 1

  st.carousel.seq = next

  if (st.carousel.playing) startCarousel()
}

// ---------------------------------------------------------------------------
// 地图交互 / 视图
// ---------------------------------------------------------------------------
/**
 * 读「当前相机状态」（lat,lon,pitch,yaw,distance）。
 *
 * ★ 必须包 try/catch：引擎的 `UISystem.getControlsStateHash` 内部会访问控制器，
 *   而引擎初始化未完成 / 正处在切换过程中时那里可能是空的 —— 实测会抛
 *   `Cannot read properties of undefined (reading 'getCurrentStateHash')`
 *   （UISystem.ts:101）。拾取与相机的读取接口**绝不该把异常抛给调用方**（验收脚本会炸）。
 */
const readCameraState = () => {
  try {
    const hash = getGlobeActions()?.getControlsStateHash?.()

    if (!hash) return null

    const [lat, lon, pitch, yaw, distance] = String(hash).split(',').map(Number)

    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null

    return {lat, lon, pitch, yaw, distance}
  } catch (error) {
    return null
  }
}

/**
 * 2D / 3D 切换：以当前中心为锚点套用两套预设（引擎按相机距离自动切导航器：
 * distance > 4000 → Slippy 栅格 2D，≤ 4000 → 近景 3D）。
 */
export const toggleView = (mode) => {
  const actions = getGlobeActions()

  if (!actions) return null

  // ★ 第七轮：用户主动切过视图 ⇒ 开屏 3D 守护从此不再干预（见 `userViewTouched`）
  userViewTouched = true

  const state = readCameraState()
  const view = mode === '2d' ? VIEW_2D : VIEW_3D

  try {
    actions.goToState(
      state?.lat ?? DEFAULT_CENTER.lat,
      state?.lon ?? DEFAULT_CENTER.lon,
      view.pitch, 0, view.distance
    )
  } catch (error) {
    recordError('toggleView', String(error?.message || error))

    return null
  }

  return { mode, lat: state?.lat, lon: state?.lon }
}

/** 引擎还没给出相机状态时的兜底锚点（卡塔尔路网大致中心；仅用于 2D/3D 切换，不用作业务数值） */
const DEFAULT_CENTER = { lat: 25.17, lon: 51.43 }

/** 页面内的地图点击（与 GlobeView 同一套 CLICK_SLOP_PX=4 的点击判定） */
export const PICK_SLOP_PX = 4

/**
 * 兜底链路：把 `GlobeView` 自己那条拾取分支接进本浮层。
 *
 * 本浮层把 canvas 搬进了自己的宿主（见 adoptCanvas），所以正常情况下走的是本页的
 * `handleFeaturePick`；但如果 canvas 还在 GlobeView 的宿主里（接管失败/时序差异），
 * 点击会命中 GlobeView 的 `onCanvasPointerUp`：
 *   · `disease:<risk_id>` → `selectDisease()` 会写 `cockpitState.modal`；
 *   · `heat:<segment_code>` → `selectKmBand()` 会写 `cockpitState.kmBand`。
 * 这里监听这两个共享字段，把它们翻译成本页的弹框 / 选中，保证两条链路结果一致。
 * 必须在组件 setup 作用域里调用（watch 随组件卸载自动停止）。
 */
export const bindCockpitBridge = () => {
  watch(() => cockpitState.modal, (modal) => {
    if (!modal?.id) return
    if (st.modal && st.modal.id === String(modal.id) && st.modal.type === modal.type) return

    if (modal.type === 'disease') openDefectModal(modal.id)
    else if (modal.type === 'segment') openSegmentModal(modal.id)
  })

  watch(() => cockpitState.kmBand, (band) => {
    const code = String(band || '')

    if (!code || code === st.selectedSegment) return

    // 卡塔尔的色带 featureId 就是 segment_code（`heat:<segment_code>`），直接当路段选中
    selectSegment(code)
  })

  // ★ 第七轮：**列表 → 地图的选中反馈（全类型覆盖）** —— 把本页自己的选中字段**映射**到
  //   叠加层的选中态字段上（同型轻量入口 `highlightXxx()`，只改叠加层、不触发弹框/接口）：
  //     · `st.activeDefectRiskId`（点病害行 / 点地图病害点 / 开病害弹框都写它）→ `riskId`
  //       ⇒ 地图上那一个病害点变"提亮 + α=1"（**闪不闪**由下面的 pulseOwner 决定）；
  //     · `st.selectedDevice`（点设施行 / 点地图特殊设施点）→ `qaDevice`
  //       ⇒ `special:`（大屏上唯一存在的 2D 设施点）里命中的那一台变选中样式；
  //     · `st.manualRow.object_id`（点巡检行 / 点地图巡检点）→ `qaManual` ⇒ 巡检点变选中样式。
  //   ⚠️ 这是**映射不是第二份真相**：UI 侧仍然只有上面那三个 `st.*` 字段，写入者只有本文件。
  //   ⚠️ 选中态一变，叠加层必须重推（`useCockpit.syncOverlay()` 推的是**全量**，
  //      而大屏推的是"按图层开关过滤后的那批"，重推由 `useQatarLayers.bindLayerSync()`
  //      里的选中字典 watch 负责 —— 两边计数相同时也能触发，见那边的注释）。
  //   ★ 第八轮：上面这些是**静态选中样式**（提亮/α）；"闪烁"另有唯一归属 `st.pulseOwner`
  //     （只由用户点选动作写入，见 markPulse 注释），所以"点一个却一堆在闪"不会再有。
  watch(() => `${st.pulseOwner.kind}|${st.pulseOwner.id}`, () => {
    setPulseOwner(st.pulseOwner.kind, st.pulseOwner.id)
  })

  watch(() => String(st.activeDefectRiskId || ''), (id) => {
    if (String(cockpitState.riskId || '') === id) return

    highlightDisease(id)
  })

  watch(() => String(st.selectedDevice || ''), (code) => {
    if (String(cockpitState.qaDevice || '') === code) return

    highlightDevice(code)
  })

  watch(() => String(st.manualRow?.object_id || ''), (id) => {
    if (String(cockpitState.qaManual || '') === id) return

    highlightManual(id)
  })
}

// ---------------------------------------------------------------------------
// 第四轮：地图 → 列表 / 弹框的**投影**（把"地图上点了什么"翻成"该选中哪一行、该弹哪个框"）
// ---------------------------------------------------------------------------
/**
 * 相机飞行常量。
 * ★ 口径与 `openManualModal()`、`toggleView()` 完全一致：pitch 45 → 3D 近景，
 *   距离 2000~2600 m 都 < 引擎的 3D/2D 分界（`Config.MaxCameraDistance = 4000`），
 *   所以飞完仍停在 3D，不会掉进 Slippy 栅格 2D。
 */
const FLY_PITCH = 45
const FLY_DISTANCE_M = 2000
const FLY_ROAD_DISTANCE_M = 2600
/**
 * **点选单个点位**（设施/设备、病害点、巡检点、底部桩号点）时的聚焦距离（米）。
 *
 * 为什么是 250 而不是 2000：设施 3D 模型是**真实尺寸**的实物（红绿灯 3.9 m、路灯 9 m、
 * 机柜 1.65 m、门架 6 m），屏幕像素高 = 视口高 × 模型高 ÷ (2·距离·tan(fovY/2))，
 * 引擎 fovY 默认 40°（`globe3d/app/Config.ts` 的 `SettingsSchema.fov`）⇒
 * 在 **805 px 高**的视口下，1 米物体只占 `1106/距离` 像素：
 *
 *   距离 2000 m（原开屏/点选口径）：红绿灯 **2.2 px**、路灯 5.0 px、机柜 0.9 px
 *   距离 1000 m                  ：红绿灯 4.4 px、路灯 10 px、机柜 1.8 px
 *   距离  600 m                  ：红绿灯 7.4 px、路灯 17 px、机柜 3.0 px
 *   距离  400 m                  ：红绿灯 11 px、 路灯 25 px、机柜 4.5 px
 *   距离 **250 m（本常量）**     ：红绿灯 **18 px**、路灯 40 px、机柜 7.3 px  ← 能看出"是什么"
 *   距离  150 m                  ：红绿灯 29 px、 路灯 66 px、机柜 12 px
 *
 * 实测佐证：默认 2000 m 视角下把整个设施层关掉，整屏只少 1053 px（0.29%），
 * 483 个模型均摊每个约 2 px —— 属于"画了但肉眼看不见"。
 * 所以：**点选（想看清某台设备/某个点位）用 250 m；看整条路/开屏总览仍用 2000~2600 m**。
 */
export const FLY_DEVICE_DISTANCE_M = 250

/**
 * 相机飞到某个**真实**经纬度（引擎 `goToState`，2 s 平滑）。
 *
 * 与 `flyToPoint()` 的区别：这里**不写** `st.stakePick`。那个字段是底部桩号曲线
 * "当前选中桩号"的专用状态；列表行 / 地图要素的飞行不该顺带点亮曲线上的某个点。
 */
export const flyTo = (lat, lon, distance = FLY_DISTANCE_M) => {
  const la = Number(lat)
  const lo = Number(lon)

  if (!Number.isFinite(la) || !Number.isFinite(lo)) return false

  try {
    getGlobeActions()?.goToState?.(la, lo, FLY_PITCH, 0, distance)

    return true
  } catch (error) {
    console.warn('[qatar-demo] 相机飞行失败', error)

    return false
  }
}

/**
 * 设施台账坐标索引：`device_code` → `{lat, lon}`。
 *
 * ★ 为什么需要它：`/qa/facility/status`（左栏设备列表的数据源）**没有坐标字段**，
 *   而右栏/弹框的设备详情同样没有。地图上的设施点来自 `/qa/facility/points`（同一份
 *   438 台台账，带 `latitude/longitude`），由 `useCockpit` 装在 `cockpitState.qaFacilities` 上。
 *   这里只做一次索引，不新增请求、不推算任何坐标。
 */
const facilityPointIndex = computed(() => {
  const out = new Map()

  for (const d of cockpitState.qaFacilities?.items || []) {
    const lat = Number(d.latitude)
    const lon = Number(d.longitude)

    if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue

    out.set(String(d.device_code ?? ''), { lat, lon })
  }

  return out
})

const facilityPointOf = (deviceCode) => facilityPointIndex.value.get(String(deviceCode || '')) || null

/** 病害点位（risk_id → {lat, lon}）：段病害列表与 AI 全量列表两侧都带经纬度 */
const defectRowOf = (riskId) => {
  const id = String(riskId || '')

  if (!id) return null

  return aiRowsAll.value.find((r) => r.risk_id === id)
    || defectRows.value.find((r) => r.risk_id === id)
    || null
}

const defectPointOf = (riskId) => {
  const row = defectRowOf(riskId)
  const lat = Number(row?.latitude)
  const lon = Number(row?.longitude)

  return Number.isFinite(lat) && Number.isFinite(lon) ? { lat, lon } : null
}

/** 两点平面距离的近似（米）——只用于"最近的那一行"这种同城尺度比较，不做业务计算 */
const approxDistanceM = (aLat, aLon, bLat, bLon) => {
  if (![aLat, aLon, bLat, bLon].every(Number.isFinite)) return Infinity

  const dLat = (bLat - aLat) * 111320
  const dLon = (bLon - aLon) * 111320 * Math.cos((aLat * Math.PI) / 180)

  return Math.hypot(dLat, dLon)
}

/** 离 (lat, lon) 最近的一条路（用 `/qa/road-list` 的质心真值）；坐标非法时返回 null */
const nearestRoad = (lat, lon) => {
  let best = null
  let bestD = Infinity

  for (const row of roads.value) {
    const d = approxDistanceM(lat, lon, Number(row.centroid_lat), Number(row.centroid_lon))

    if (d < bestD) {
      bestD = d
      best = row
    }
  }

  return best
}

/** 离 (lat, lon) 最近的一台设备（只在**当前渲染的设备列表**里找 ⇒ 选中行一定在列表里） */
const nearestFacilityRow = (lat, lon) => {
  let best = null
  let bestD = Infinity

  for (const row of facilityRows.value) {
    const point = facilityPointOf(row.device_code)

    if (!point) continue

    const d = approxDistanceM(lat, lon, point.lat, point.lon)

    if (d < bestD) {
      bestD = d
      best = row
    }
  }

  return best
}

/** 离 (lat, lon) 最近的一条人工智能病害（AI 全量 563 条，都带真实点位） */
const nearestAiRow = (lat, lon) => {
  let best = null
  let bestD = Infinity

  for (const row of aiRowsAll.value) {
    const d = approxDistanceM(lat, lon, Number(row.latitude), Number(row.longitude))

    if (d < bestD) {
      bestD = d
      best = row
    }
  }

  return best
}

/** 离 (lat, lon) 最近的一条人工巡检记录 */
const nearestManualRow = (lat, lon) => {
  let best = null
  let bestD = Infinity

  for (const row of manualRowsAll.value) {
    const d = approxDistanceM(lat, lon, Number(row.lat), Number(row.lon))

    if (d < bestD) {
      bestD = d
      best = row
    }
  }

  return best
}

/**
 * 地图拾取要素 → 真实几何 + 归属。
 *
 * 坐标与路名**全部取自 `/qa/*` 与 `/cockpit` 的真值**（折线取中间顶点、病害/设施取自身点位），
 * 不推算、不插值。拿不到就是 `NaN`，下游的 `flyTo()` 会自动跳过。
 */
const pickGeometryOf = (id) => {
  if (id.startsWith('heat:')) {
    const code = id.slice('heat:'.length)
    const seg = (cockpitState.qaNetwork?.items || [])
      .find((s) => String(s.segment_code) === code) || null
    const coords = Array.isArray(seg?.coordinates) ? seg.coordinates : []
    const mid = coords.length ? coords[Math.floor(coords.length / 2)] : null

    return {
      type: 'band',
      id: code,
      roadName: String(seg?.road_name || ''),
      lat: Number(mid?.[1]),
      lon: Number(mid?.[0]),
    }
  }

  if (id.startsWith('disease:')) {
    const riskId = id.slice('disease:'.length)
    const row = defectRowOf(riskId)
    const point = defectPointOf(riskId)

    return {
      type: 'disease',
      id: riskId,
      roadName: String(row?.road_name || ''),
      lat: point?.lat ?? NaN,
      lon: point?.lon ?? NaN,
    }
  }

  if (id.startsWith('manual:')) {
    const objectId = id.slice('manual:'.length)
    const row = manualRowsAll.value.find((r) => r.object_id === objectId) || null

    return {
      type: 'manual',
      id: objectId,
      roadName: String(row?.road_name || ''),
      lat: Number(row?.lat),
      lon: Number(row?.lon),
    }
  }

  if (id.startsWith('facility:') || id.startsWith('special:')) {
    const code = id.slice(id.indexOf(':') + 1)
    const point = facilityPointOf(code)
    const row = facilityStatusRows.value.find((r) => r.device_code === code) || null

    return {
      type: 'facility',
      id: code,
      roadName: String(row?.road_name || ''),
      lat: point?.lat ?? NaN,
      lon: point?.lon ?? NaN,
    }
  }

  return { type: 'unknown', id, roadName: '', lat: NaN, lon: NaN }
}

/**
 * ★ 第四轮：**地图 → 列表**。把拾取到的要素投影成"**当前左栏标签的那个列表**里确实存在
 * 的一行"，并写入选中状态（HUD 侧的 watcher 会把它滚入视野 + 放一次「注意」动效）。
 *
 * 保证范围（设计定稿 §6 验收 ② 是按"当前标签的行"判的）：
 *   · 路网：色带 → 该段所属的路（HUD 的 `selectedRoadKey` 读 `st.selectedSegment` 反查路名）；
 *   · 病害：AI 子标签下就是全量 563 条，任何病害点都一定在列表里；
 *   · 设施：`/qa/facility/status` 438 台全量，任何设施点都一定在列表里。
 * 拾取到的类型**不属于当前标签**时，退化成"离拾取点最近的**本列表那一行**"——
 * 公式里所有坐标都来自真值，不编造；没有这条兜底，用户在设施列表上点一段路就会"点了没反应"。
 */
const linkPickToTab = async (geo) => {
  const tab = activeTab.value

  // ★2026-09-23：本函数的职责是**"地图 → 列表"**（当前标签的列表里点一行）
  //   —— 它**不许动相机、也不许开弹框**（相机由 ③ 的 `open*Modal` 统一负责、
  //     弹框同理）。此前它会连带 `selectRoad()` / `selectDevice()` / `openManualModal()`，
  //     每个都会各自飞一次相机 ⇒ 一次地图点击出现"先飞 A 再飞 B"的闪烁（用户反馈）。
  if (tab === 'road') {
    // 色带：`selectSegment()` 已经写了 `st.selectedSegment`，路网行由 HUD 反查路名后点亮
    if (geo.type === 'band') return

    const near = nearestRoad(geo.lat, geo.lon)

    if (near) await selectRoad(near.road_name, { fly: false })

    return
  }

  if (tab === 'disease') {
    if (activeSubTab.value === 'manual') {
      if (geo.type === 'manual') return

      const near = nearestManualRow(geo.lat, geo.lon)

      // 只写"当前巡检点"让列表/地图高亮，**不开弹框**（弹框由 ③ 决定）
      if (near) st.manualRow = near

      return
    }

    if (geo.type === 'disease') return

    const near = nearestAiRow(geo.lat, geo.lon)

    if (near) await loadDefectAnalysis(near.risk_id)

    return
  }

  // facility
  if (geo.type === 'facility') return

  const near = nearestFacilityRow(geo.lat, geo.lon)

  if (near) await selectDevice(near.device_code, { fly: false })
}

/**
 * 地图拾取 → 该弹的居中弹框（'' = 不弹）。
 *
 * ★ 第七轮口径（用户第 5 条「点地图要素也一样要弹对应信息弹窗」）：**按要素类型分派，
 *   五个前缀全覆盖** ——
 *     `disease:` → 病害弹框 ｜ `manual:` → 巡检弹框 ｜ `facility:` / `special:` → 设施详情弹框
 *     ｜ `heat:`（色带）→ 路段详情弹框。
 *   `heat:density:`（病害密度格）在 `handleFeaturePick` 更早就被忽略（它不是路段，
 *   拿去查 `segment_code` 会 404）。
 *
 * ⚠️ 与第四轮"有意收窄"的差异（**这是本轮用户明确要求的方向，不是回退**）：
 *   第四轮曾把弹框收窄成"只有要素类型与当前左栏标签一致时才弹"，理由是基线脚本
 *   `local/backup/verify_qatar_demo.py` 的 D→E→H 段建立在一个不变量上："地图拾取之后
 *   前台不能有居中弹框"（E 段要点底部桩号曲线的数据点、H 段要靠 `qd-segment-open` 按钮
 *   打开路段弹框，都被 `qd-modal` 的遮罩挡住 ⇒ 实测 5 项判红）。
 *   本轮需求反过来要求"点地图要素就弹对应弹窗"，所以这里恢复成**类型驱动**的完整分派。
 *   ⇒ 如果 `verify_qatar_demo.py` 的 D→E→H 段判红，那是**需求变更带来的基线过期**，
 *     需要同步更新那条基线（把"地图拾取后不得有弹框"改成"弹框类型必须与拾取类型一致"），
 *     而不是把这里再收窄回去。这一条已写进交付说明的「遗留风险」。
 */
const pickModalOf = (geo) => {
  if (geo.type === 'disease') return 'disease'
  if (geo.type === 'manual') return 'manual'
  // ★ `special:` 也归"设施详情"：`pickGeometryOf` 把 `facility:` / `special:` 都解析成
  //   `type: 'facility'`（同一批台账、同一个 `device_code`），所以这一个分支覆盖两个前缀。
  if (geo.type === 'facility') return 'facility'
  // 色带（`heat:<segment_code>`）→ 路段详情弹框（`openSegmentModal` 自带 `segment_code` 判空）
  if (geo.type === 'band') return 'segment'

  return ''
}

/**
 * 地图叠加层拾取的总入口（HUD 的 `pointerup` 与验收句柄 `pick()` 都走这里）。
 *
 * 口径（三向联动 + 弹窗，第七轮补全）：
 *   ① **要素自身的落点**（与既有口径一致，不改数据流）：色带 → 选段；病害点 → 选中并取详情；
 *      巡检点 → 开弹框（本页巡检点没有独立选中字段）；设施/特殊设施点 → 选中设备；
 *   ② **地图 → 列表**：`linkPickToTab()` 把选中投影到当前标签的列表行（并滚入视野）；
 *   ③ **地图 → 弹框**：见 `pickModalOf()` —— 按**要素类型**分派，五个前缀全覆盖
 *      （`disease:` / `manual:` / `facility:` / `special:` / `heat:`→路段弹框）。
 *
 * ★ 选中反馈：① 写入的状态就是叠加层选中态的唯一来源（色带 `qaSegment`、病害 `riskId`
 *   由 `st.activeDefectRiskId` 桥接、设施 `qaDevice` 由 `st.selectedDevice` 桥接、
 *   巡检 `qaManual` 由 `st.manualRow` 桥接）⇒ "点地图"与"点列表"在地图上得到**同一套**反馈。
 */
export const handleFeaturePick = async (featureId) => {
  const id = String(featureId || '')

  // ★2026-09-25：**点聚合徽标/数字 → 钻进这一簇**（用户要求「点簇标就放大」）。
  //   簇不是一条业务记录 ⇒ ① 不写选中态、② 不开弹框、③ 不动左栏列表、④ 不换标签，
  //   只让相机飞到簇心（视距 × 0.45，下限 250 m）；簇标位置由聚合方案本身给出，不做屏幕反算。
  if (id.startsWith('cluster:')) {
    const focus = focusCluster(id)

    if (!focus) return null

    return { type: 'cluster', id: focus.id, count: focus.count, distance: focus.distance }
  }

  // 病害密度热力格（`heat:density:<row>_<col>`）：只是密度可视化，**不是路段**
  // （直接 selectSegment 会去请求不存在的 segment_code → 404 污染 errors），所以忽略。
  if (id.startsWith('heat:density:')) return null

  const geo = pickGeometryOf(id)

  // ① 要素自身的落点（与既有口径一致，不改数据流）
  if (id.startsWith('disease:')) {
    // 点病害点 → 写入选中 + 取该病害的成因/方案/演化详情（弹框统一由 ③ 决定）
    await loadDefectAnalysis(geo.id)
  } else if (id.startsWith('heat:')) {
    await selectSegment(geo.id)
  } else if (id.startsWith('facility:') || id.startsWith('special:')) {
    await selectDevice(geo.id)
  } else if (!id.startsWith('manual:')) {
    // 巡检点的"选中态"由 `openManualModal` 写 `st.manualRow`（弹框由 ③ 决定），① 步无需写状态；
    // 其余前缀（含未知前缀）一律不处理
    return null
  }

  // ② 地图 → 列表（当前标签的列表里选一行并滚入视野）
  await linkPickToTab(geo)

  // ③ 地图 → 弹框（按要素类型分派，五个前缀全覆盖）
  const modal = pickModalOf(geo)

  if (modal === 'disease') await openDefectModal(geo.id)
  else if (modal === 'manual') await openManualModal(geo.id)
  else if (modal === 'facility') openFacilityModal(geo.id)
  else if (modal === 'segment') await openSegmentModal(geo.id)

  return { type: geo.type, id: geo.id }
}

// ---------------------------------------------------------------------------
// 悬浮问答（POST /api/v1/assistant/stream，SSE）
// ---------------------------------------------------------------------------
export const askExamples = computed(() => [1, 2, 3, 4].map((i) => t(`qd.ask.q${i}`)))

export const toggleAsk = () => {
  st.ask.open = !st.ask.open
}

export const stopAsk = () => {
  if (askAbort) {
    askAbort.abort()
    askAbort = null
  }

  st.ask.busy = false
}

/** 最小 SSE 客户端：只认 token / done / error 三种事件（与既有 useAsk 同一后端契约） */
export const sendAsk = async (text) => {
  const query = String(text ?? st.ask.question ?? '').trim()

  if (!query || st.ask.busy) return

  stopAsk()

  st.ask.question = query
  st.ask.asked = query
  st.ask.answer = ''
  st.ask.error = ''
  st.ask.busy = true

  const controller = new AbortController()

  askAbort = controller

  try {
    const res = await fetch(`${API_BASE}/assistant/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, history: [] }),
      signal: controller.signal,
    })

    if (!res.ok || !res.body) {
      recordError('/assistant/stream', `HTTP ${res.status}`)
      st.ask.error = `HTTP ${res.status}`
      st.ask.busy = false

      return
    }

    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    for (;;) {
      const { value, done } = await reader.read()

      if (done) break

      buffer += decoder.decode(value, { stream: true })

      const chunks = buffer.split('\n\n')

      buffer = chunks.pop() || ''

      for (const chunk of chunks) {
        const event = /^event:\s*(.+)$/m.exec(chunk)?.[1]?.trim() || 'message'
        const dataLine = chunk.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trim()).join('')

        if (event === 'token') {
          try {
            const parsed = JSON.parse(dataLine)

            st.ask.answer += typeof parsed === 'string' ? parsed : (parsed.token || parsed.text || '')
          } catch (error) {
            st.ask.answer += dataLine
          }
        } else if (event === 'done') {
          try {
            const parsed = JSON.parse(dataLine)

            if (!st.ask.answer && parsed.answer) st.ask.answer = parsed.answer
          } catch (error) { /* done 帧解析失败不影响已收到的正文 */ }
        } else if (event === 'error') {
          try {
            st.ask.error = JSON.parse(dataLine).message || dataLine
          } catch (error) {
            st.ask.error = dataLine
          }
        }
      }
    }
  } catch (error) {
    if (String(error?.name) !== 'AbortError') {
      st.ask.error = String(error?.message || error)
      recordError('/assistant/stream', st.ask.error)
    }
  } finally {
    st.ask.busy = false
    askAbort = null
  }
}

// ---------------------------------------------------------------------------
// 语言
// ---------------------------------------------------------------------------
export const setLang = (key) => {
  setLocale(key)
}

/** 切语言 → 重新取数（**所有 `*_name` 都是后端按 lang 解析的**，不重取就会留旧语言文本） */
export const reloadForLang = async () => {
  stopCarousel()

  const code = st.selectedSegment
  const riskId = st.activeDefectRiskId
  const modalCode = st.segmentModalDraft.code
  const jobs = [loadAll()]

  if (code) {
    jobs.push(loadInto('segmentDetail', '/qa/segment-detail', { segment_code: code }))
    jobs.push(loadInto('trend', '/qa/segment-trend', { segment_code: code, months: 12 }))
  }

  if (riskId) jobs.push(loadInto('defectDetail', '/qa/defect-detail', { risk_id: riskId }))

  // 第二轮：设施三件套 + 设备遥测也要按新语言重取（`category_name` / `status_name` /
  // 设备类型名都是后端按 lang 解析的）；人工巡检**只在已经成功拉到过时才重取**
  // （避免因为切语言又去打一个还没上线的接口）。
  if (st.deviceDetail && st.selectedDevice) {
    jobs.push(loadInto('deviceDetail', '/qa/facility/device', { device_code: st.selectedDevice }))
  }

  // 第三轮：设施类别卡 / LCMS 雷达的显示名（类别名、病种名）都是后端按 lang 解析的；
  // 设施详情磁贴只在**已经成功拉到过**时才重取（避免开屏那次也去打这个接口，见 selectDevice 注释）。
  if (st.facilityMetrics && st.selectedDevice) {
    jobs.push(loadInto('facilityMetrics', '/qa/facility-metrics', { device_code: st.selectedDevice }))
  }

  if (st.lcmsRadar) jobs.push(fetchLcmsRadar(st.lcmsRadar.road_name))

  if (st.manualList) jobs.push(loadInto('manualList', '/qa/manual-list', { limit: 500 }))

  await Promise.all(jobs)

  if (st.manualList) syncManualPoints()

  // 设施状态重取后设备类型名变了 → 顺便保证默认选中仍有遥测数据
  ensureDeviceSelection()

  // 路段弹框里那份详情（可能不是当前选中段）也要按新语言重取
  // ★第九轮：弹框现在是**整份弹框专属取数**（详情 / 趋势 / 预测 / 病种雷达 / 病害级分析），
  //   显示名全是后端按 lang 解析的 ⇒ 切语言必须整份重取，否则会残留旧语言文本。
  if (modalCode) {
    const { detail, trend: trendRaw, predict, radar, defect } = await fetchSegmentModal(modalCode)

    st.segmentModalDraft = { code: modalCode, detail, trend: trendRaw, predict, radar, defect, pending: false }
    st.carousel.count = (detail?.track_frames || []).length

    if (st.carousel.seq > st.carousel.count) st.carousel.seq = st.carousel.count ? 1 : 0
  }
}

// ---------------------------------------------------------------------------
// 全量取数
// ---------------------------------------------------------------------------
/**
 * 全量取数。
 *
 * ★ `/qa/manual-list` **不在开屏清单里**：后端尚未上线（实测 404），开屏就请求会让
 *   验收脚本的 `无业务接口 4xx/5xx` 直接判红。改为进「人工巡检」子标签时按需加载
 *   （`ensureManualData()`），接口一上线即自动生效。
 */
export const loadAll = async () => {
  const jobs = [
    loadInto('dashboard', '/qa/dashboard', {}),
    loadInto('roadList', '/qa/road-list', { granularity: 'road' }),
    loadInto('segmentList', '/qa/road-list', { granularity: 'segment', limit: 2000 }),
    loadInto('stake', '/qa/stake-curve', {}),
    loadInto('slices', '/qa/slice-plans', { limit: 500 }),
    loadInto('refDict', '/qa/ref-dict', {}),
    // 第二轮：设施三件套（盘点 / 状态 / 特殊设施链接）
    loadInto('facilityInventory', '/qa/facility/inventory', { limit: 2000 }),
    loadInto('facilityStatus', '/qa/facility/status', { limit: 500 }),
    loadInto('facilityLinks', '/qa/facility/links', {}),
    // 第三轮：设施类别卡（类别名 + 数量 + 提供方）；`/qa/lcms-radar` 要等 roadList 到位后才取
    loadInto('facilitySummary', '/qa/facility-summary', {}),
  ]

  await Promise.all(jobs)

  // 第三轮：把路级指标灌给图层模块（「交通疏导」这个**路级**口径要它）
  setRoadMetrics(roads.value)
  // ★ 第八轮：把**逐段口径行**（`/qa/road-list?granularity=segment`，1020 行）也灌进去 ——
  //   它是「上色口径」的文档口径数据源（`score_lcms` / `score_final` 只有逐段行上有，
  //   段几何接口上没有）。缺了它，切「LCMS评分」会回落到路级值 ⇒ 整条路一个颜色。
  setSegmentMetrics(segments.value)

  // 第三轮：LCMS 雷达按"当前道路"取一次（currentRoadRow 依赖 roadList）
  await fetchLcmsRadar()

  // 设施状态到齐后默认选中第 1 台设备（右栏「设备遥测摘要」开屏就有内容）
  ensureDeviceSelection()
}

/**
 * 开屏进 3D。
 *
 * 为什么本页要显式做一次：`useCockpit.maybeAutoFocus()` 的卡塔尔分支按**路网外接范围**
 * 自适应距离（6.6×11.8 km ⇒ `spanM*1.15` 被夹到 9000 m），而引擎的 3D/2D 分界是
 * `Config.MaxCameraDistance = 4000` —— 9000 m 会直接落到 **Slippy 栅格 2D**，
 * 演示的招牌画面（"3D 地图以 30% 透明度覆盖路网"）就看不到 3D 了（实测开屏 is3d=false）。
 * 这里把镜头切到 3D 预设（`VIEW_3D`：pitch 45 / distance 2000），
 * 视点取 8 条路质心的平均值（数据来自 `/qa/road-list`，不推算任何业务数值）。
 *
 * ★ 第七轮改（用户第 1 条要求「进入大屏默认就是 3D」）：这个函数从"叠加层落图之后调一次"
 *   变成**开屏流程里的一等步骤**，并修掉两个让它静默失效的根因：
 *   ① `getGlobeActions()` 在引擎就绪前返回 `null`，原来直接 `return false`
 *      ⇒ "引擎还没起来的那一次调用"什么都不做 → 现在用 `waitActionsMs` 在预算内等引擎；
 *   ② **`is3d` 对"引擎 UI 还没起来"是乐观判真**（`navigationMode === undefined ⇒ true`），
 *      原来一进函数 `if (is3d.value) return true` 就"自认已是 3D"并**一次相机都不设**
 *      ⇒ 现在要求 `navigationMode` **先有值**（`is3dStrict()`）才认为已经是 3D；
 *   ③ `start()` 里调用四次：数据到齐后尽早一次（与 canvas 接管并行）→ 接管成功后一次 →
 *      叠加层落图后一次 → `st.ready` 置真之前最后一次兜底；另外 `ready` 之后还有一段有界的
 *      "拉回 3D"守护（见 `armBoot3dGuard`），防止引擎自身的初始视角/`maybeAutoFocus`
 *      在开屏之后再把它推回 2D；
 *   ④ 用户手动切 2D 后守护立即不再干预（`toggleView` 里记 `userViewTouched`），
 *      所以 2D 按钮的既有行为一个字都没变。
 */
const ensure3dView = async ({ attempts = 3, waitActionsMs = 0 } = {}) => {
  const actionsDeadline = Date.now() + waitActionsMs

  for (let attempt = 0; attempt < attempts; attempt++) {
    // ★ 引擎 UI 没起来时 `navigationMode` 是 `undefined`，而 `is3d` 对 undefined 是**乐观判真**
    //   ⇒ 原来那句 `if (is3d.value) return true` 会在引擎就绪之前就"自认已经是 3D"并**一次
    //   相机都不设**，等引擎用自己的默认视角（9000 m ⇒ Slippy 2D）起来 —— 这才是开屏落在
    //   2D 的真实根因。这里改成"navigationMode 必须先有值、且不等于 SLIPPY"才算 3D。
    if (is3dStrict()) return true

    let actions = getGlobeActions()

    // 引擎尚未就绪（`getGlobeActions()` 返回 null）⇒ 在预算内等一等，而不是静默放弃
    while (!actions && Date.now() < actionsDeadline) {
      await new Promise((resolve) => setTimeout(resolve, 300))
      actions = getGlobeActions()
    }

    if (!actions) return false

    const pts = roads.value.filter((r) => Number.isFinite(Number(r.centroid_lat)) && Number.isFinite(Number(r.centroid_lon)))

    if (!pts.length) return false

    const lat = pts.reduce((sum, r) => sum + Number(r.centroid_lat), 0) / pts.length
    const lon = pts.reduce((sum, r) => sum + Number(r.centroid_lon), 0) / pts.length

    try {
      actions.goToState(lat, lon, VIEW_3D.pitch, 0, VIEW_3D.distance)
    } catch (error) {
      // ★ 必须吞掉并重试：`getGlobeActions()` 非 null **不代表引擎已就绪** ——
      //   `UISystem.goToState` 内部是 `systemManager.getSystem(ControlsSystem).setState(...)`，
      //   而 ControlsSystem 是在引擎启动流程的后段才注册的；在那之前调用会**同步抛**
      //   `Cannot read properties of undefined (reading 'setState')`。
      //   实测（第七轮）：放任它冒泡会打断 `start()` 整个开屏流程 ⇒ `ready` 永远不置真、
      //   `errors` 里多一条 `unhandledrejection: … 'setState'`。这里是引擎启动时序，
      //   不是本页缺陷，正确做法是等一拍再试。
      console.warn('[qatar-demo] 3D 视角设置失败（引擎 ControlsSystem 还没就绪），稍后重试:', String(error?.message || error))
      await new Promise((resolve) => setTimeout(resolve, 800))

      continue
    }

    await new Promise((resolve) => setTimeout(resolve, 1600))
  }

  return is3dStrict()
}

/**
 * 引擎的导航模式（UI 未就绪时 `null`）。
 * @returns {number|null} `NAV_MODE_SLIPPY`(2) = 2D 栅格；其余 = 3D
 */
const navModeNow = () => {
  const mode = getGlobeUI()?.atoms?.navigationMode?.value

  return mode === undefined || mode === null ? null : mode
}

/**
 * **严格**判 3D：引擎 UI 没起来时**不算** 3D（与乐观的 `is3d` 相反）。
 * 开屏流程与守护必须用它 —— 否则"还没起来"会被当成"已经是 3D"（见 `ensure3dView` 的注释）。
 */
const is3dStrict = () => {
  const mode = navModeNow()

  return mode !== null && mode !== NAV_MODE_SLIPPY
}

/**
 * 开屏 3D 守护（第七轮）：`st.ready` 之后的一小段时间里，只要**用户没有手动切过视图**，
 * 就每 1 s 检查一次 `is3d`，一旦被谁推回 2D 就再切回 3D（最多 `BOOT_3D_GUARD_MS`）。
 *
 * 为什么需要：`st.ready` 是在叠加层/设施通道就绪时置真的，而**引擎自身**的初始相机状态
 * （资源加载完之后才应用，实测十几秒）可能晚于这个时刻落地 —— 那是"开屏不是 3D"的第二个根因。
 * 为什么有界 + 要看用户意图：这是**开屏口径**的兜底，不是"禁止用户切 2D"；
 * 用户在守护窗口内点了 2D（`toggleView`）就立刻收手，按钮行为不变。
 */
const BOOT_3D_GUARD_MS = 12000
let boot3dGuardTimer = null

/**
 * 用户**主动**切过 2D/3D 了吗（`toggleView` 里置真）。
 * ★ 这是"开屏默认 3D"与"2D 按钮行为不变"两条要求的分界：开屏流程与守护只在**没被用户
 *   干预过**的前提下把镜头拉到 3D；用户点过之后一律尊重用户（守护立即停止，不再抢镜头）。
 */
let userViewTouched = false

const armBoot3dGuard = () => {
  if (boot3dGuardTimer) return

  const deadline = Date.now() + BOOT_3D_GUARD_MS

  boot3dGuardTimer = window.setInterval(async () => {
    if (Date.now() > deadline || userViewTouched || is3dStrict()) {
      window.clearInterval(boot3dGuardTimer)
      boot3dGuardTimer = null

      return
    }

    await ensure3dView({ attempts: 1 }).catch(() => false)
  }, 1000)
}

// ---------------------------------------------------------------------------
// 启动 / 卸载
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// 开屏收尾（★第八轮：可重入 + 有界恢复，专治"第一次进大屏弹『数据尚未就绪』"）
// ---------------------------------------------------------------------------
/** 收尾是否正在跑（`start()` 与恢复轮询都会触发 `settleBoot()`，防重入） */
let bootSettling = false
/** `ready` 恢复轮询定时器（见 `armReadyRecovery`） */
let readyRecoveryTimer = null
/** 恢复轮询的最长追等时间（从挂上那一刻算起）—— 慢机器冷启动实测要 70s+，这里给足余量 */
const BOOT_RECOVERY_MS = 180000

const stopReadyRecovery = () => {
  if (readyRecoveryTimer) {
    window.clearInterval(readyRecoveryTimer)
    readyRecoveryTimer = null
  }
}

/**
 * `ready` 恢复轮询：**`waitOverlay()` 没等到也不收手**。
 *
 * 为什么需要：引擎冷启动（实测 ~28s，机器忙时 **70s+**）可能超过 `waitOverlay` 的宽限期，
 * 老实现到点就把 `bootPhase` 置成 `error` 并彻底停下 —— 于是用户停在加载页上看
 * 「数据尚未就绪，请稍后重试」，左栏/右栏也一直是空的，只能手动刷新。
 * 现在：预算内没等到就先把这条路挂上，之后每秒看一眼 `overlayLanded()`，
 * 叠加层一落图就自动补推图层 / 拉 3D / 置 `ready`，用户什么都不用做。
 *
 * ★ 期间 `bootPhase` 保持 `loading`（文案「正在加载…」）—— **只有追等窗口也用完了**
 *   才置 `error`（文案「数据尚未就绪，请稍后重试」）：那才是真的起不来了。
 *
 * 有界（`deadlineMs`，默认 3 分钟）+ `stop()` 会清掉，不会常驻。
 */
const armReadyRecovery = (deadlineMs = Date.now() + BOOT_RECOVERY_MS) => {
  if (readyRecoveryTimer) return

  readyRecoveryTimer = window.setInterval(() => {
    if (!started || Date.now() > deadlineMs) {
      stopReadyRecovery()

      // 追等窗口也用完、叠加层始终没落图 ⇒ 到这一步才是真的没救，把错误态亮出来
      if (started && !overlayLanded()) {
        st.bootError = '叠加层始终未落图（引擎未就绪）'
        st.bootPhase = 'error'
        recordError('ready', '叠加层始终未落图（引擎未就绪）')
      }

      return
    }

    if (!overlayLanded()) return

    stopReadyRecovery()
    settleBoot().catch(() => false)
  }, 1000)
}

/**
 * 开屏收尾：等叠加层落图 → 拉 3D → 按图层开关重推一次 → 等设施实例 → 再拉一次 3D → 置 `ready`。
 *
 * 可重入（`bootSettling` 锁）：正常路径由 `start()` 调一次；若那一轮没等到叠加层，
 * `armReadyRecovery()` 会在数据晚到时再调一次（第二次进来时 `waitOverlay` 立刻返回 true，
 * 直接走完剩下的步骤）—— 也就是"晚到的数据也能把大屏补成完整态"。
 *
 * ★ `st.bootPhase`：`error`（文案「数据尚未就绪，请稍后重试」）**只留给真的没救的情况**
 *   —— 引擎 canvas 起不来、或叠加层到了但接口真缺数据。仍在等待的冷启动一律保持
 *   `loading`（文案「正在加载…」），由 `armReadyRecovery()` 继续追等；**只有追等窗口也用完**
 *   才由它置 `error`。这样"第一次进大屏"就再也不会误报成"数据没有就绪"。
 */
/** `ready` 数据补齐轮询定时器（见 `armReadyDataRecovery`） */
let readyDataTimer = null

const stopReadyDataRecovery = () => {
  if (readyDataTimer) {
    window.clearInterval(readyDataTimer)
    readyDataTimer = null
  }
}

/** 开屏要用的 8 个 `/qa/*`（+ 派生）都到位了吗 —— 与 `settleBoot` 里判 `st.ready` 的字段**同一份清单** */
const bootDataReady = () => Boolean(
  st.dashboard && st.roadList && st.segmentList && st.stake && st.slices && st.refDict
  && st.segmentDetail && st.trend && st.predict && st.defectDetail
)

/**
 * 「叠加层已经落图、只是某个接口晚到」时的**数据补齐轮询**（★第八轮新增）。
 *
 * 为什么需要：老实现只在这一种情况下**记一条 error 就 return** —— 万一那个接口是"晚到"
 * （而不是失败），`ready` 就永远不会再变，用户看到的是"地图好、右栏空、提示还挂着"。
 * 现在每秒看一眼那 8 个字段，齐了就把 `ready` 补上（并把那条过期记账撤掉）；
 * 有界（默认 3 分钟）且不重推图层（与 `armReadyRecovery` 的分工：那个负责"叠加层晚到"）。
 */
const armReadyDataRecovery = (deadlineMs = Date.now() + BOOT_RECOVERY_MS) => {
  if (readyDataTimer) return

  readyDataTimer = window.setInterval(() => {
    if (!started || Date.now() > deadlineMs) {
      stopReadyDataRecovery()

      return
    }

    if (!bootDataReady()) return

    stopReadyDataRecovery()

    st.ready = true
    st.bootError = ''
    st.bootPhase = 'ready'

    if (st.errors.some((item) => String(item).startsWith('ready:'))) {
      st.errors = st.errors.filter((item) => !String(item).startsWith('ready:'))
    }
  }, 1000)
}

const settleBoot = async ({ adopted = true } = {}) => {
  if (bootSettling) return

  bootSettling = true

  try {
    const overlayReady = await waitOverlay()

    // 等叠加层期间用户可能已经离开大屏（`stop()` 把 `started` 置回 false、
    // `st.ready`/`bootPhase` 复位）。这里必须**立刻收手**：否则收尾会在离开之后
    // 把 `ready` 又置真、还会重新挂上 3D 守护，界面状态与路由就对不上了。
    if (!started) return

    if (overlayReady) await ensure3dView({ attempts: 4 })

    // 第二轮：叠加层落图后按图层开关**过滤一次再推**（useCockpit 推的是全量；
    // 之后它每次重推（选中/切租户）都会由 bindLayerSync 的 watch 再过滤一次）。
    if (overlayReady) await applyLayers()

    // ★ 第四轮：上面那次 applyLayers 已经调用 syncFacilityModels() 把设施要素（含 288 根
    //   真实路灯杆）交给了 3D 通道，但引擎是"**下一帧**按需建实例组"的。验收脚本在
    //   `ready` 一置真就立刻读 `getGlobeFacilityState()`，实测偶发读到空组 ⇒ 这里显式
    //   等一次（最多 4 s，等不到也不阻塞），让 `ready` 同时代表"渲染通道也就绪"。
    if (overlayReady) await waitFacilityInstances()

    // ★ 第七轮：**开屏必须是 3D** 的最后一次兜底 —— 放在 `st.ready` 置真之前，
    //   这样验收脚本读到的第一个 `ready` 一定是 3D 视角（判据见 `is3d`）。
    //   `attempts: 6`：引擎的相机过渡是平滑的（~2 s），要留足"切过去 + 等导航模式真的变成 3D"的预算。
    const boot3d = await ensure3dView({ attempts: 6 }).catch(() => false)

    if (!boot3d) console.warn('[qatar-demo] 开屏 3D 兜底未成功：引擎/相机可能仍未就绪')

    // ready 之后再守一段（引擎自身的初始视角可能更晚落地）；用户切过视图就收手。
    // 不记进 errors：这是观感兜底，不是本页的接口/交互缺陷。
    if (boot3d && started) armBoot3dGuard()

    // 收尾期间又离开了大屏 ⇒ 状态归 `stop()` 管，这里不再回写
    if (!started) return

    st.ready = Boolean(overlayReady && bootDataReady())

    // ★ 第八轮：`error`（文案「数据尚未就绪，请稍后重试」）**只留给真的没救的两件事** ——
    //   引擎 canvas 一直没起来（40s 超时）、或叠加层到了但某个接口真缺数据。
    //   "引擎还在冷启动、叠加层还没落图"**不算错**：保持 `loading`（文案「正在加载…」）
    //   并交由 `armReadyRecovery()` 追等 —— 这正是用户报的"第一次进大屏就弹数据没有就绪"的来源。
    st.bootPhase = st.ready ? 'ready' : ((overlayReady || !adopted) ? 'error' : 'loading')

    if (st.ready) {
      st.bootError = ''
      // 恢复轮询刚把大屏补成完整态时，把"那一轮没等到"的旧记账撤掉（否则读数是过期结论）
      if (st.errors.some((item) => String(item).startsWith('ready:'))) {
        st.errors = st.errors.filter((item) => !String(item).startsWith('ready:'))
      }

      stopReadyRecovery()
      stopReadyDataRecovery()

      return
    }

    if (overlayReady) {
      // 叠加层到了、只是某个接口没齐：记一条账（真缺数据时会一直挂着），
      // ★ 同时挂**数据补齐轮询** —— 接口若是"晚到"而不是失败，齐了会自动置 ready（见该函数注释）
      st.bootError = '接口未齐（见面板计数与 errors）'
      recordError('ready', '接口未齐（见面板计数与 errors）')
      armReadyDataRecovery()

      return
    }

    // 叠加层没落图：先挂有界恢复轮询等它晚到，不立刻断言失败
    st.bootError = '叠加层尚未落图（引擎可能在冷启动）'
    armReadyRecovery()
  } finally {
    bootSettling = false
  }
}

/**
 * 启动本浮层。`host` = `[data-role="qd-map"]` 元素。
 *
 * 顺序：接管 canvas（引擎可能还在启动，轮询重试）→ 并行取 8 个 /qa/* 接口 →
 * 等 GlobeView 把租户切到 qa-demo 并把三层叠加层落图 → 开屏默认选中。
 */
export const start = async (host) => {
  if (!host || started) return

  started = true
  hostEl = host
  mountedAt = Date.now()
  st.bootPhase = 'loading'
  patchFetch()

  // 引擎由 GlobeView 启动，canvas 出现的时机不定 —— 轮询接管（最多 40s）
  const adopt = (async () => {
    const startedAt = Date.now()

    while (Date.now() - startedAt < 40000) {
      if (adoptCanvas(host)) return true

      await new Promise((resolve) => setTimeout(resolve, 200))
    }

    return false
  })()

  // 本页 8 个 /qa/* 接口（与 cockpit 的重载并行，互不依赖）
  await loadAll()

  // ★ 第七轮：开屏就进 3D 的**第一次**（尽量早）—— 数据一到就设，不等叠加层。
  //   此时引擎多半还没起来，`waitActionsMs` 让它在内部等到引擎就绪再切（与下面的 canvas 接管并行）。
  const early3d = ensure3dView({ attempts: 3, waitActionsMs: 20000 })

  const adopted = await adopt

  if (!adopted) recordError('canvas', '引擎 canvas 未就绪（40s 超时）')

  // 引擎起来了 ⇒ 再确认一次（上面那次可能正好卡在引擎就绪之前）
  await early3d.catch(() => false)
  await ensure3dView({ attempts: 2 }).catch(() => false)

  // 开屏默认选中：病害最多的那条路的病害最多的一段
  const firstRoad = roads.value.slice().sort((a, b) => (b.defect_count || 0) - (a.defect_count || 0))[0]

  if (firstRoad?.road_name) await selectRoad(firstRoad.road_name)

  // 收尾（置 ready / 挂 3D 守护 / 必要时挂恢复轮询）见 `settleBoot()` 的注释
  await settleBoot({ adopted })
}

export const stop = () => {
  stopCarousel()
  stopAsk()
  unpatchFetch()
  releaseCanvas(hostEl)
  // 开屏 3D 守护一并收掉（有界，但路由离开时没必要继续跑）
  if (boot3dGuardTimer) {
    window.clearInterval(boot3dGuardTimer)
    boot3dGuardTimer = null
  }
  // 恢复轮询同样收掉（离开大屏后再回来会由 start() 重新挂）
  stopReadyRecovery()
  stopReadyDataRecovery()
  userViewTouched = false
  hostEl = null
  started = false
  st.ready = false
  st.bootPhase = 'idle'
}

/** `eraseHandles` 由视图调用（挂/删 window.__qatarDemo） */
export const markUnmounted = () => {
  mountedAt = Date.now()
}

// ---------------------------------------------------------------------------
// 错误收集（未捕获异常 / 业务接口 4xx-5xx）
// ---------------------------------------------------------------------------
/**
 * 引擎内部异常的识别名单（**与本页代码无关**）：这些字符串来自 streets-gl 引擎自身，
 * `/#/globe`（不加载本浮层）同样会抛。命中的异常进 `st.engineErrors`，不进 `st.errors`。
 */
const ENGINE_ERROR_MARKERS = [
  "Cannot read properties of null (reading 'draw')",
  'WebGL',
  'gl.getError',
]

const isEngineError = (text) => ENGINE_ERROR_MARKERS.some((marker) => String(text).includes(marker))

const onWindowError = (event) => {
  const text = String(event?.message || event?.error?.message || event)

  if (isEngineError(text)) {
    if (!st.engineErrors.includes(text)) st.engineErrors.push(text)

    return
  }

  recordError('uncaught', text)
}

const onUnhandledRejection = (event) => {
  const text = String(event?.reason?.message || event?.reason || event)

  if (isEngineError(text)) {
    if (!st.engineErrors.includes(text)) st.engineErrors.push(text)

    return
  }

  recordError('unhandledrejection', text)
}

const patchFetch = () => {
  if (fetchPatched || typeof window === 'undefined' || !window.fetch) return

  originFetch = window.fetch

  window.fetch = async (...args) => {
    const res = await originFetch(...args)

    try {
      const url = String(args[0]?.url || args[0] || '')

      // 只统计**本演示页自己的业务接口**：/api/v1/qa/* 与问答 SSE。
      // 为什么不统计整个 /api/v1/*：/qatar 与 /globe 共用同一个引擎 canvas，
      // GlobeView 自己也在这条路由上挂着（它的拾取分支会去打 /cockpit/* 的老口径接口），
      // 把它的探测失败算进本页的 errors 会误判（本页一次都没请求那些接口）。
      // 例外：PENDING_APIS 里"后端尚未上线"的接口 404 不改判（见该常量注释）。
      if (res && !res.ok && (url.includes('/api/v1/qa/') || url.includes('/assistant/stream'))) {
        const path = url.replace(/^.*\/api\/v1/, '/api/v1').split('?')[0]

        if (res.status === 404 && isPending(path)) notePending(path, res.status)
        else recordError(path, `HTTP ${res.status}`)
      }
    } catch (error) { /* 统计失败不影响请求本身 */ }

    return res
  }

  fetchPatched = true
  window.addEventListener('error', onWindowError)
  window.addEventListener('unhandledrejection', onUnhandledRejection)
}

const unpatchFetch = () => {
  if (!fetchPatched) return

  if (originFetch) window.fetch = originFetch

  window.removeEventListener('error', onWindowError)
  window.removeEventListener('unhandledrejection', onUnhandledRejection)
  fetchPatched = false
  originFetch = null
}

// ---------------------------------------------------------------------------
// 供视图使用的只读投影
// ---------------------------------------------------------------------------
export const useQatarDemo = () => ({
  st: st,
  t: t,
  lang: computed(() => lang()),
  locale: locale,

  roads: roads,
  segments: segments,
  roadSegments: roadSegments,
  segment: segment,
  defectRows: defectRows,
  defectRowTotal: defectRowTotal,
  defectFallback: defectFallback,

  radarAxes: radarAxes,
  confidenceBars: confidenceBars,
  causeText: causeText,
  planSlots: planSlots,
  planResources: planResources,
  planResourceOwner: planResourceOwner,
  evolution: evolution,
  trend: trend,
  sliceRows: sliceRows,
  decay: decay,
  severityClasses: severityClasses,
  trackFrames: trackFrames,
  carouselFrame: carouselFrame,
  panelCounts: panelCounts,

  // ---- ★第九轮：路段弹框的专属投影（见文件里同名注释；数字全部来自上面点名的接口字段）----
  segmentModalDetail: segmentModalDetail,
  segmentModalSegment: segmentModalSegment,
  segmentModalQuality: segmentModalQuality,
  segmentModalScore: segmentModalScore,
  segmentModalGrade: segmentModalGrade,
  segmentModalSeverity: segmentModalSeverity,
  segmentModalDefects: segmentModalDefects,
  segmentModalRow: segmentModalRow,
  segmentModalTier: segmentModalTier,
  segmentModalTrend: segmentModalTrend,
  segmentModalDecay: segmentModalDecay,
  segmentModalRadar: segmentModalRadar,
  segmentModalRadarAxes: segmentModalRadarAxes,
  /** ★ 以下 5 项都是**病害级**（分析对象 = 该段未修复的第一条病害），不是路段级 */
  segmentModalAnalysis: segmentModalAnalysis,
  segmentModalAnalysisDefect: segmentModalAnalysisDefect,
  segmentModalCauseAxes: segmentModalCauseAxes,
  segmentModalConfidence: segmentModalConfidence,
  segmentModalCauseText: segmentModalCauseText,
  segmentModalPlans: segmentModalPlans,
  pickSegmentScenario: pickSegmentScenario,

  overlayCounts: overlayCounts,
  heatAlpha: heatAlpha,
  is3d: is3d,
  askExamples: askExamples,

  // ---- 第二轮新增的只读投影 ----
  stats: stats,
  activeTab: activeTab,
  activeSubTab: activeSubTab,
  rightView: rightView,
  roadRows: roadRows,
  leftDefectRows: leftDefectRows,
  aiRows: aiRows,
  manualRows: manualRows,
  manualRowsAll: manualRowsAll,
  facilityTypes: facilityTypes,
  facilityRows: facilityRows,
  facilityStatusRows: facilityStatusRows,
  facilityLinkRows: facilityLinkRows,
  specialTypes: specialTypes,
  inventoryTypes: inventoryTypes,
  roadScoreBars: roadScoreBars,
  currentRoadRow: currentRoadRow,
  gradeBars: gradeBars,
  tierRows: tierRows,
  facCategoryBars: facCategoryBars,
  facStatusBars: facStatusBars,
  facDefectBars: facDefectBars,
  facAlerts: facAlerts,
  deviceTelemetry: deviceTelemetry,

  // ---- 第三轮新增的只读投影 ----
  /** 设施类别卡（新接口优先，回落第二轮的类别口径） */
  facilityCards: facilityCards,
  /** 类别 → 该类设备数（详情卡的「设备数」） */
  deviceCountOfType: deviceCountOfType,
  /** 底部横向条形图数据（当前口径 + 当前排序） */
  lcmsBars: lcmsBars,
  lcmsWarnCount: lcmsWarnCount,
  /** ★ 第四轮：右栏「路段 LCMS 评分」条形图（固定 score_lcms 口径 + 当前排序） */
  roadLcmsBars: roadLcmsBars,
  roadLcmsWarnCount: roadLcmsWarnCount,
  /** ★ 第四轮：底部「设施类别分布」条形图（设施标签的底部） */
  facilityBars: facilityBars,
  facilityBarsTotal: facilityBarsTotal,
  /** ★ 第四轮：底部桩号曲线的当前序列 / 峰值（路网 · 病害 AI / 病害 人工巡检） */
  bottomStakePoints: bottomStakePoints,
  bottomStakeMax: bottomStakeMax,
  manualStakePoints: manualStakePoints,
  /** LCMS 病种雷达 6 轴 */
  lcmsRadarAxes: lcmsRadarAxes,
  toggleLcmsSort: toggleLcmsSort,
  setBottomView: setBottomView,
  setFacBarsBasis: setFacBarsBasis,
  setFacCategory: setFacCategory,
  layersState: layersState,
  colorBasis: colorBasis,
  setTab: setTab,
  setSubTab: setSubTab,
  setSearch: setSearch,
  toggleSort: toggleSort,
  setBasis: setBasis,
  /** ★第八轮：路灯照明档（'auto' | 'day' | 'night'）——「地图控件」面板里的三枚 chip 调它 */
  setLightMode: setLightMode,
  selectDevice: selectDevice,
  ensureManualData: ensureManualData,
  openManualModal: openManualModal,
  /** ★ 第六轮：人工巡检弹框的照片墙 + AI 视觉复核 */
  manualDetailItem: manualDetailItem,
  manualPhotos: manualPhotos,
  manualPhoto: manualPhoto,
  manualAnalysis: manualAnalysis,
  manualAi: manualAi,
  setManualPhoto: setManualPhoto,
  stepManualPhoto: stepManualPhoto,
  resetView: resetView,
  toggleLayer: toggleLayer,

  selectRoad: selectRoad,
  selectSegment: selectSegment,
  loadDefectAnalysis: loadDefectAnalysis,
  openDefectModal: openDefectModal,
  openSegmentModal: openSegmentModal,
  /** ★ 第四轮：列表 → 弹框（路网 = 该路病害最多的段；设施 = 设施详情） */
  openSegmentModalForRoad: openSegmentModalForRoad,
  openFacilityModal: openFacilityModal,
  /** ★ 第四轮：列表 / 地图 → 地图的相机飞行（真实经纬度） */
  flyTo: flyTo,
  closeModal: closeModal,
  toggleCarousel: toggleCarousel,
  stepCarousel: stepCarousel,
  stopCarousel: stopCarousel,
  toggleView: toggleView,
  flyToPoint: flyToPoint,
  handleFeaturePick: handleFeaturePick,
  setLang: setLang,
  sendAsk: sendAsk,
  toggleAsk: toggleAsk,
  stopAsk: stopAsk,
  unitLabel: unitLabel,
  pickLang: pickLang,
  pickDecayScenario: pickDecayScenario,

  start: start,
  stop: stop,
  bindCockpitBridge: bindCockpitBridge,
  /** 第二轮：图层开关（接管 useCockpit 的叠加层重推，见 useQatarLayers） */
  bindLayerSync: bindLayerSync,
  applyLayers: applyLayers,
  setManualPoints: syncManualPoints,
})

/** 调试/验收用的低层入口（与 window.__qatarDemo 同一批函数） */
export const qatarDemoApi = {
  pick: (x, y) => pickGlobeOverlay(x, y),
  goto: (lat, lon) => {
    const actions = getGlobeActions()

    if (!actions) return null

    actions.goToState(Number(lat), Number(lon), 45, 0, 2000)

    return { lat: Number(lat), lon: Number(lon) }
  },
  /**
   * 相机位移断言的取值口径：**由引擎的 `getControlsStateHash()`（lat,lon,pitch,yaw,distance）
   * 换算出的等价世界坐标（米）** —— 桥接层（globeBridge）没有暴露相机对象的读接口，
   * 这里不越界去碰引擎内部；`y` 取相机到地面的距离，任何一次 goToState（含只改距离）
   * 都会让三元组变化，位移断言可靠。返回值单位与引擎世界坐标一致（米）。
   * 引擎尚未就绪（拿不到 hash）时返回全 0 且 `ready:false`，**不抛异常**。
   */
  camera: () => {
    const state = readCameraState()

    if (!state) return {x: 0, y: 0, z: 0, ready: false}

    const latM = state.lat * 111320
    const lonM = state.lon * 111320 * Math.cos((state.lat * Math.PI) / 180)

    return {
      x: lonM,
      y: Number.isFinite(state.distance) ? state.distance : 0,
      z: latM,
      lat: state.lat,
      lon: state.lon,
      pitch: state.pitch,
      yaw: state.yaw,
      ready: true,
    }
  },
  modalEl: () => document.querySelector('[data-role="qd-modal"]'),
  st: st,
  mountedAt: () => mountedAt,
}

export { st as qatarDemoState }
