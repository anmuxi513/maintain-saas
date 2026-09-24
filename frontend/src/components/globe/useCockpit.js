/**
 * /globe 「卡塔尔养护决策大屏」业务数据中枢（浮层 ↔ 后端 ↔ 地图叠加层）。
 *
 * 为什么单独抽一个模块级单例：
 *   浮层有 11 张卡 + 2 个弹框 + 地图叠加层，它们共享同一份「当前选中」状态
 *   （选中路段 / 选中病害 / 选中切片）。把请求与选中状态收在一处，卡片只做展示，
 *   避免每个卡片各自 fetch 造成同一接口被重复请求（预测接口 payload 很大）。
 *
 * 三条硬性约束：
 *   1. 所有数值**一律来自后端**，前端不重算、不猜、不补 0；算不出来的就显示空态/错误态。
 *   2. 推算值必须带出处：`model_version` + `data_source`（derived / mock）在界面上标注。
 *   3. 地图叠加层（病害点 marker + 路段热力色带）用**同一份选中状态**驱动，
 *      切换选中目标时增量 setGlobeOverlay，销毁时 clearGlobeOverlay。
 *
 * 后端契约（实测，见 local/backup/_probe_cockpit_out.json）：
 *   GET /api/v1/cockpit/<path>?tenant_code=qa-demo
 */
import { computed, reactive } from 'vue'

import { API_BASE } from '../../apiBase'
import { locale, t } from './i18n'
import {
  clearGlobeOverlay,
  getGlobeActions,
  getGlobeOverlayState,
  getGlobeUI,
  pickGlobeOverlay,
  setGlobeOverlay,
} from '../../globe3d/bridge/globeBridge'
// 注：精确键那一版 `buildEndpointUsage` / `isSharedEndpoint` 第七轮起**本文件不再使用**
// （改走米级容差的 `buildJointNodes`），它们在模块里原样保留给别处（如 trafficLightMock）。
import {
  buildRibbonQuads,
  linkRoadEnds,
  mercatorDelta,
  ribbonEndContinuations,
} from './globeRibbonGeom'

/** 默认租户：湖南（后端 cockpit_store 里的 hneg）；实际生效值见 state.tenant */
export const TENANT_CODE = 'hneg'

/** 默认路线：湖南 G55（有公里级**实测**评定 pavement_quality + 2,930 个病害点的样板路） */
export const DEFAULT_ROAD_NAME = 'G55'

/** 租户选择记忆的 localStorage key（刷新 / 重新进大屏都保持用户上次的选择） */
const TENANT_STORAGE_KEY = 'maintain.globe.tenant'

// ---------------------------------------------------------------------------
// 病害落图分页参数（★ 只影响"前端取多少"，**不改后端接口默认值**，保持接口兼容）
//
// 背景：GET /api/v1/cockpit/diseases 的默认 limit=2000，qa-demo 有 3000 点、hneg 有 8 万多点，
// 只发一次请求 → 地图上只落 2000 个点（"地图只显示 2000"就是这个原因）。
// 做法：endpoint 本身支持 limit/offset（服务端 "未修复优先 + risk_time 倒序" 稳定分页），
// 因此前端**并行分批把全部分页拿完**再一次性落图，而不是去调大后端默认值。
// ---------------------------------------------------------------------------
/** 单页条数：与后端默认 limit 保持一致（分页粒度，不是上限） */
const DISEASE_PAGE_LIMIT = 2000
/** 并发上限：dev 后端是单进程 uvicorn，再高的并发只会互相排队（实测 4 路最稳） */
const DISEASE_FETCH_CONCURRENCY = 4
/** 单页失败重试次数（退避 300ms / 900ms，失败不静默：统计进 loadDiseasesStats.failed） */
const DISEASE_FETCH_RETRY = 2
/** 安全阀：超过则截断并标记 truncated（hneg 8 万点远未达到；防止异常数据把浏览器打死） */
const DISEASE_MAX_POINTS = 200000

/**
 * 取生效租户。优先级：URL 参数 `?tenant=` > localStorage > 默认租户。
 *
 * ★ 第七轮口径变更：大屏只剩一个干净地址 `/#/screen`，**常规入口不再带 `?tenant=`** ——
 * 租户由后台的租户切换器写 localStorage（`switchTenant()`），大屏进来按当前租户取数。
 * 这里保留 URL 参数**只作为最高优先级的临时覆盖**（老链接 `/globe?tenant=xxx` 仍可用、
 * 联调时可临时指定租户），不是常规入口路径。
 */
const readUrlTenant = () => {
  try {
    // hash 路由：查询串在 hash 里（#/globe?tenant=xxx），同时兼容普通 query
    const hashQuery = window.location.hash.includes('?')
      ? window.location.hash.slice(window.location.hash.indexOf('?') + 1)
      : ''
    const params = new URLSearchParams(hashQuery || window.location.search)

    const raw = params.get('tenant')

    if (raw && /^[\w.-]+$/.test(raw)) return raw
  } catch {
    /* SSR / 异常环境 */
  }

  return ''
}

/** 取用户记住的租户（非法值一律回落到默认租户） */
const readStoredTenant = () => {
  const fromUrl = readUrlTenant()

  if (fromUrl) return fromUrl

  try {
    const raw = localStorage.getItem(TENANT_STORAGE_KEY)

    if (raw && /^[\w.-]+$/.test(raw)) return raw
  } catch {
    /* 隐私模式 / 存储不可用 */
  }

  return TENANT_CODE
}

/** 记住租户选择 */
const writeStoredTenant = (code) => {
  try {
    localStorage.setItem(TENANT_STORAGE_KEY, code)
  } catch {
    /* 忽略存储失败 */
  }
}

/** 最近一次 loadDiseases 的分批留痕写在 `state.diseaseFetch` 上（自检/验收直接读它） */

/** 病害图片等静态资源由前端 public 提供（后端返回的是 /cockpit-mock/xxx.jpg 这种站内绝对路径） */
export const assetUrl = (url) => {
  if (!url) return ''
  if (/^https?:/i.test(url)) return url
  const base = import.meta.env.BASE_URL || '/'
  if (base === '/' || !url.startsWith('/')) return url
  return base.replace(/\/$/, '') + url
}

// ---------------------------------------------------------------------------
// 严重程度（后端 risk_level：1 轻 / 2 中 / 3 重）
//   ★ 2026-09-20 改口径：病害点从「3D 盒子」改成「贴地小方点」——
//     `size` = 方点的边长（米），`sizeY` 恒为 0（无厚度、不挤出）。
//     `height` 字段保留只为兼容旧引用（现在不再用于渲染）。
//   ★ 视觉优化（企业级观感）：**面积缩到 1/4 ~ 1/6**（6/8/10 → 3/3.6/4.2 m），
//     配色从荧光原色改成低饱和的企业色阶（柔和绿 / 琥珀 / 砖红），
//     等级由「颜色 + 不透明度」承担（0.82 / 0.88 / 0.95），尺寸只作辅助：
//       · 默认视距（AUTO_FOCUS_DISTANCE_M = 2800 m）+ 引擎默认 FOV 40°，
//         按 900 px 视口高估算：3 m ≈ 1.4 px、4.2 m ≈ 1.9 px —— 已经是"能看见的小点"的下限，
//         再小就退化成亚像素点、三级也就分不出来了（旧值 6/8/10 m 约 2.8/3.7/4.6 px，是"色块"）。
//         拾取阈值是 20 px（见 globeBridge pickGlobeOverlay），所以变小不影响点击命中。
//       · 不走"每个点加一圈描边"：hneg 8 万点，描边会让要素数翻倍（CPU 每帧排序 + 打包
//         成本同步翻倍）。选中态改用**同一个实例自身**的亮度/透明度表达（见 lighten）。
//   颜色只影响「地图落图」的观感，不改变任何数值口径。
//   label 走 i18n 词条（level.1/2/3），所以 levelLabel 在模板里调用时会跟随语言切换。
// ---------------------------------------------------------------------------
/**
 * 病害点样式：**严重度只用颜色表达**（第七轮口径变更，用户明确要求）。
 *
 * ★ 变更（改前 → 改后）：
 *   · 尺寸：轻/中/重 = 3 / 3.6 / 4.2 m → **三档统一 4.5 m**（`size` 三行同值）；
 *   · 不透明度：轻/中/重 = 0.82 / 0.88 / 0.95 → **统一 `DISEASE_IDLE_ALPHA` = 0.78**（未选中），
 *     选中态统一 1（见 `buildDiseasePoints`）。
 *   为什么统一：原口径把"严重度"同时编码进**尺寸+颜色+透明度**三个通道，用户在第七轮明确
 *   要求「不管什么病害程度，做成圆形呼吸效果、大小一致、颜色不一致即可」⇒ 只保留颜色通道
 *   （配色沿用既有轻/中/重三色，不新造颜色），尺寸与透明度不再携带严重度语义。
 * 为什么未选中的 alpha 取 0.78（比原来的 0.82/0.88/0.95 略低）：目的是让"选中那一个
 *   （α=1 + 提亮 + 唯一的那一个脉冲光环）"在满屏点里一眼分得出。
 *   ★ 第八轮修正：第七轮曾把 qatardemo 那条路径的 **563 个点全部**标成
 *   `emphasis: 'pulse'`（全量呼吸），用户明确否掉了（「不是一堆闪烁」）—— 现在是
 *   **全场景唯一的"闪烁归属"**：只有 `pulseKind/pulseId` 命中的那一个点带 pulse。
 */
const LEVEL_STYLE = {
  1: {key: 'level.1', label: '轻', color: [0.24, 0.72, 0.45], size: 4.5, alpha: 0.78, height: 0},
  2: {key: 'level.2', label: '中', color: [0.95, 0.66, 0.20], size: 4.5, alpha: 0.78, height: 0},
  3: {key: 'level.3', label: '重', color: [0.86, 0.25, 0.20], size: 4.5, alpha: 0.78, height: 0},
}

/**
 * 颜色提亮（保持色相、只抬明度）：**选中态**专用的强调手段。
 *
 * 为什么不用"放大选中要素"表达选中：`size` 是等级的语义（轻/中/重），
 * 放大选中点会让"选中"和"重度"两个信息互相污染；亮度只表达"当前聚焦"，两者不打架。
 * 它只改写**该要素自身**的 color/alpha，不新增任何要素 —— 几万个病害点的场景里开销为零。
 */
const lighten = (rgb, amount) => rgb.map((channel) => channel + (1 - channel) * amount)

/** 选中病害点的提亮幅度（配合 alpha = 1 形成"点亮"观感） */
const DISEASE_SELECT_LIGHTEN = 0.55

/**
 * 未选中病害点的不透明度（三档统一）：见 `LEVEL_STYLE` 的口径说明。
 * 选中态恒为 1（`DISEASE_SELECT_ALPHA`），两者之差就是"选中/未选中"的唯一区分通道。
 */
const DISEASE_IDLE_ALPHA = 0.78
/** 选中病害点的不透明度（与 `HEAT_SELECT_ALPHA` / `QA_ROAD_SELECT_ALPHA` 同为"满"） */
const DISEASE_SELECT_ALPHA = 1

/**
 * 病害点方点尺寸白名单（验收脚本按它断言「尺寸 ∈ 白名单」）。
 * ★ 第七轮：`[3, 3.6, 4.2]` → `[4.5]`（三档统一，严重度只体现在颜色上）。
 */
export const DISEASE_POINT_SIZES = [4.5]

/**
 * ★ featureId 命名空间（叠加层里三类要素**共用同一批平面实例**，靠前缀区分语义）：
 *   `disease:<risk_id>` 病害点（贴地小方点）
 *   `heat:<band>`       公里段路网色带
 *   `tour-line:<road>`  巡游线
 *   `tour-cursor:<id>`  巡游游标
 * 拾取（`pickGlobeOverlay`）与自检计数都按前缀判断，不再依赖"在哪个 group 里"。
 */
export const FEATURE_PREFIX = {
  disease: 'disease:',
  heat: 'heat:',
  tourLine: 'tour-line:',
  tourCursor: 'tour-cursor:',
}

/** 按 featureId 前缀统计要素个数（自检与既有回归脚本共用同一套口径） */
export const countByFeaturePrefix = (features) => {
  // ★2026-09-24：新增 `lamp`（路灯亮灯光晕，`lamp:<device_code>`）—— 大屏在"晚上"会推这批要素，
  //   不单列就会被算进 `other`，读数上看着像"有一批不明要素"。
  // ★2026-09-25：新增 `cluster`（病害点/巡检点的聚合徽标 + 数字位，`cluster:<id>`）—— 同一个理由：
  //   大屏缩远时会推几十上百个簇标，不单列同样会被算进 `other`（`other` 只应在异常时非 0）。
  const out = {disease: 0, heat: 0, tourLine: 0, tourCursor: 0, facility: 0, lamp: 0, cluster: 0, other: 0}

  for (const item of features || []) {
    const id = String(item?.featureId ?? '')

    if (id.startsWith(FEATURE_PREFIX.disease)) out.disease += 1
    else if (id.startsWith('facility:')) out.facility += 1
    else if (id.startsWith('lamp:')) out.lamp += 1
    else if (id.startsWith('cluster:')) out.cluster += 1
    else if (id.startsWith(FEATURE_PREFIX.heat)) out.heat += 1
    else if (id.startsWith(FEATURE_PREFIX.tourLine)) out.tourLine += 1
    else if (id.startsWith(FEATURE_PREFIX.tourCursor)) out.tourCursor += 1
    else out.other += 1
  }

  return out
}

/**
 * 统计推给引擎的要素里 **shape / emphasis** 的分布（跨路契约自检用，不参与渲染、不改任何口径）。
 *
 *   · `dot`  = 显式声明圆点的实例（设施点 / 巡游游标）
 *   · `band` = 显式声明圆角带的实例（公里段色带 / 卡塔尔路网 / 巡游线）
 *   · `sprite` = ★2026-09-23 新增：图片标记实例（病害点位，见 `DISEASE_MARKER_PX`）
 *   · `none` = 没标形状的实例（引擎会按 `sizeX === sizeZ` 自己推断；正常应为 **0**，
 *              一旦不为 0 就说明有新图层忘了标语义）
 *   · `pulse`= 带脉冲强调的实例（**只应该是当前选中的那条路段/那个病害**；空选中时必须回到 0）
 */
const summarizeContract = (features) => {
  const out = {dot: 0, band: 0, sprite: 0, ring: 0, lamp: 0, none: 0, pulse: 0}

  for (const item of features || []) {
    if (item?.shape === 'dot') out.dot += 1
    else if (item?.shape === 'band') out.band += 1
    else if (item?.shape === 'sprite') out.sprite += 1
    else if (item?.shape === 'ring') out.ring += 1
    // ★2026-09-24：路灯亮灯光晕（`shape: 'lamp'`）自成一档 —— 与
    //   `qatardemo/useQatarLayers.js` 的同名函数保持**逐键一致**（那个文件也有这一行）。
    else if (item?.shape === 'lamp') out.lamp += 1
    else out.none += 1

    if (item?.emphasis === 'pulse') out.pulse += 1
  }

  return out
}

export const levelLabel = (level) => t((LEVEL_STYLE[Number(level)] || LEVEL_STYLE[1]).key)

export const statusLabel = (status) => t(status === 'pending' ? 'status.pending' : 'status.repaired')

/** 金额显示格式化（**只做千分位与单位后缀，不做任何重算**；空值一律显示"待取价"） */
export const fmtAmount = (value) => {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return t('card.plan.pendingPrice')

  return `${Number(value).toLocaleString('zh-CN', {maximumFractionDigits: 2})} ${t('unit.yuan')}`
}

/** 桩号标签：米 → K0+200（仅用于把后端给的米制桩号显示成工程口径） */
export const stakeLabel = (meters) => {
  if (!Number.isFinite(Number(meters))) return '—'

  const value = Math.round(Number(meters))

  return `K${Math.floor(value / 1000)}+${String(value % 1000).padStart(3, '0')}`
}

/** 由后端给的 slice_m + stake_start_m 推出第 index 片的桩号区间（与 /slice 返回口径一致） */
export const sliceStakeRange = (startM, sliceM, index) => {
  if (!Number.isFinite(Number(startM)) || !Number.isFinite(Number(sliceM))) return null

  const from = Number(startM) + Number(sliceM) * index

  return `${stakeLabel(from)} ~ ${stakeLabel(from + Number(sliceM))}`
}


// ---------------------------------------------------------------------------
// 配色（★ 2026-09-20 改口径）
//
// 改造前：路网色带颜色 = 把「病害密度 × 严重度」归一化后的 heat(0~1) 做 绿→黄→红 线性插值。
// 现在：**路网层按实测 PCI 分档上色**（三档离散色，见下文 `PCI_TIER_COLOR`），
//       病害点层按严重等级上色（轻=柔和绿 / 中=琥珀 / 重=砖红，见 `LEVEL_STYLE`）。
//       因此原来的 `HEAT_STOPS`/`heatColor` 插值函数已删除 —— 分档色的好处是
//       "颜色 ↔ 档位"一一对应，可以从色带颜色反查出 PCI 档位（验收项 3 就查这条）。
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// ★ 路网色带的几何换算（墨卡托米 ↔ 经纬度）已抽到 `./globeRibbonGeom`：
//   · 为什么不能用「111320 m/度 × cos(纬度)」这把真尺子：引擎的本地坐标系是
//     `MathUtils.degrees2meters`（墨卡托米），南北/东西都按 1/cos(φ)**放大**（G55 在 26~29°，
//     放大约 12~15%）。用真尺子算出来的 sizeX 会比实例两端在屏幕上的实际间距短十多个百分点，
//     于是相邻色带的端点对不上（实测最大缝隙 148 m）。角度（yaw）不受影响（墨卡托保角）。
//   · 该模块同时负责"贴地四边形怎么铺"（精确中心 / 自由端内缩），见文件头。
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// 状态
// ---------------------------------------------------------------------------
const emptyList = () => ({loading: false, error: '', loaded: false})

const state = reactive({
  tenant: readStoredTenant(),

  /** 右列当前视角：disease（成因/造价/演化）| segment（趋势/切分/切分详情） */
  viewMode: 'disease',
  /** 居中弹框：null | {type:'disease'|'segment', id} —— 列表点行与地图拾取都写这里 */
  modal: null,

  overview: null,
  overviewState: emptyList(),

  segments: [],
  segmentsState: emptyList(),

  /** 当前选中路段（空字符串 = 未选中，取全租户） */
  segmentId: '',
  /** 病害列表筛选：all | pending */
  diseaseStatus: 'all',

  diseases: [],
  diseasesTotal: 0,
  diseasesState: emptyList(),
  /** 最近一次「全量分页落图」的分批统计（自检/验收直接读） */
  diseaseFetch: null,

  /** 当前选中病害 risk_id（空 = 未选中） */
  riskId: '',
  diseaseDetail: null,
  diseaseDetailState: emptyList(),

  segmentDetail: null,
  segmentDetailState: emptyList(),

  trend: null,
  trendState: emptyList(),

  plans: {economic: null, performance: null},
  plansState: emptyList(),

  /** 百米桩切分列表里被选中的那一片 */
  sliceId: '',
  /** 切分方案卡当前展示的方案类型 */
  sliceClass: 'economic',
  sliceDetail: null,
  sliceState: emptyList(),

  prediction: null,
  predictionState: emptyList(),

  /** 底部曲线：跟随选中路段 */
  stakeCurve: null,
  stakeState: emptyList(),
  /** 全租户桩号点位（只用于算热力色带的覆盖范围，不直接展示） */
  stakeAll: null,

  // ---------------------------------------------------------------------------
  // 2D 路网层：公里段（实测 PCI）—— 地图色带与「点段弹框」共用这一份数据
  // ---------------------------------------------------------------------------
  kmBands: null,
  // 卡塔尔租户专用：真实路网（qa_road_segment）+ 设施点（qa_facility_device）
  qaNetwork: null,
  qaFacilities: null,
  qaSegment: '',
  /**
   * 选中态**渲染镜像**（第七轮新增，给"列表 ↔ 地图"联动用）：
   *   · `qaDevice`  = 当前选中的设施/特殊设施 `device_code`（UI 侧唯一真相仍是
   *     `useQatarDemo.st.selectedDevice`，这里只是它推给叠加层的投影）；
   *   · `qaManual`  = 当前打开的巡检点 `object_id`（UI 侧真相是 `st.manualRow`）。
   * 只被 `highlightDevice()` / `highlightManual()` 写入、只被 `buildQaFacilityPoints()` /
   * `useQatarLayers.specialPoints|manualPointsFeatures()` 读来做"选中样式"，不参与任何业务判断
   * ⇒ **不是第二份真相**（与既有的 `highlightDisease` → `state.riskId` 完全同一套做法）。
   */
  qaDevice: '',
  qaManual: '',
  /**
   * ★第八轮：**"闪烁"归属**（全场景唯一一个）。
   *
   * 业务要求：**选哪个就闪哪个** ——
   *   · 点一个病害 → 只有那个病害点闪；
   *   · 点一段路网 → 只有那段路网色带闪；
   *   · 关掉弹框仍要保持闪（所以"闪"跟的是**选中**，不是"弹框开着"）。
   *
   * 为什么单开一对字段而不是复用 `riskId` / `qaSegment` / `qaDevice` / `qaManual`：
   *   那四个字段会被**间接写入**（例如 `selectSegment()` 会顺带为右栏自动选一条病害、
   *   点路网时也会写 `qaDevice` 相关镜像），于是"选一段路"会同时点亮色带 + 病害 + 设施，
   *   用户看到的就是"一堆在闪"。这里把"闪"独立成一个**只由用户点选动作写入**的归属：
   *   叠加层各 builder 只给 `(pulseKind, pulseId)` 命中的那**一个**要素打 `emphasis: 'pulse'`。
   *
   * 取值：`pulseKind ∈ {'', 'segment', 'disease', 'device', 'manual'}`，`pulseId` 是对应的
   * `segment_code` / `risk_id` / `device_code` / `object_id`（空串 = 谁都不闪）。
   * 写入者只有两类：① 大屏 UI 的选点动作（`useQatarDemo` 的 open*Modal / markPulse）；
   * ② 主屏自己的 `selectDisease` / `openModal` / `selectKmBand`。都是**用户动作**。
   */
  pulseKind: '',
  pulseId: '',
  qaNetworkState: {loading: false, loaded: false, error: ''},
  /** 卡塔尔路况评估（`/qa/road-condition`）：指标卡的数据源（avg_pci / grade_dist） */
  qaRoadCondition: null,
  qaRoadConditionState: emptyList(),
  kmBandsState: emptyList(),
  /** 当前选中的公里段（`G55_(K1975-K1976)`；空 = 未选中） */
  kmBand: '',
  kmBandDetail: null,
  kmBandDetailState: emptyList(),

  heat: null,
  heatState: emptyList(),

  cause: null,
  causeState: emptyList(),

  /** 地图叠加层落地情况（给自检用） */
  overlay: {ok: null, markers: 0, ribbons: 0, skipped: ''},

  /**
   * 沿桩号轨迹巡游状态（弹框轮播 + 地图游标/巡游线共用这一份）：
   * `frames` = 按**里程升序**排好的帧；`active` = 当前第几帧。
   */
  tour: {segmentId: '', frames: [], active: 0},

  /**
   * 租户下拉数据（**只含有数据的租户**，见 loadTenants）：
   * [{code, name, total, id}]，`total` = 该租户病害点总数（探测所得）
   */
  tenants: [],
  tenantsState: emptyList(),
  /** 是否正在切租户（整屏重载期间，界面显示"切换中"） */
  tenantSwitching: false,

  /** 数据字段三语词典（来自 /cockpit/i18n，一次取回三语；切语言只换查表结果） */
  i18n: {codes: {}, names: {}, levels: {}, labels: {}, meta: null},
  i18nState: emptyList(),

  /** 每一次真实 fetch 的留痕（验收要求逐条打印 url + status + 关键字段） */
  requestLog: [],
})

// ---------------------------------------------------------------------------
// 请求封装
// ---------------------------------------------------------------------------
const requestSeq = {value: 0}

const summarize = (path, data) => {
  if (!data || typeof data !== 'object') return String(data).slice(0, 80)

  if (path === '/overview') {
    return `disease_total=${data.disease_total} pending=${data.pending_total} segments=${data.segment_count} avg_pci=${data.avg_pci} avg_pqi=${data.avg_pqi} model=${data.model_version} src=${data.data_source}`
  }
  if (path === '/segments') return `count=${data.count} first=${(data.segments || []).map((s) => `${s.road_name}/pci=${s.pci}`).slice(0, 6).join(', ')}`
  if (path === '/diseases') return `total=${data.total} returned=${data.returned} first=${(data.points || [])[0]?.risk_id || '-'}`
  if (path === '/disease') return `risk_id=${data.disease?.risk_id} level=${data.disease?.risk_level} status=${data.disease?.status} image=${data.disease?.image_url}`
  if (path === '/segment') return `segment=${data.segment_id} stakes=${data.stake_start}~${data.stake_end} pci=${data.pci} pqi=${data.pqi} images=${(data.images || []).length} model=${data.model_version}`
  if (path === '/segment/trend') return `days=${data.days} series=${(data.series || []).length} totals=${JSON.stringify(data.totals)}`
  if (path === '/segment/plans') return `class=${data.plan_class} slices=${data.slice_count} amount_total=${JSON.stringify(data.amount_total)}`
  if (path === '/slice') return `slice=${data.slice_id} stake=${data.stake_start}~${data.stake_end} n_points=${data.n_points} decay_curves=${Object.keys(data.decay?.curves || {}).length}`
  if (path === '/disease/prediction') {
    const curves = data.curves || []

    return `curves=${curves.length} pts=${curves.map((c) => (c.points || []).length).join('/')} model=${data.model_version} baseline=${data.baseline_scope}`
  }
  if (path === '/stake-curve') return `segment=${data.segment_id || '(全租户)'} points=${(data.points || []).length} max=${data.max_count}`
  if (path === '/heat') return `count=${data.count} heat=${(data.segments || []).map((s) => s.heat).join(',')}`

  return JSON.stringify(data).slice(0, 120)
}

const apiGet = async (path, params = {}) => {
  const query = new URLSearchParams({tenant_code: state.tenant, ...params}).toString()
  const url = `${API_BASE}/cockpit${path}?${query}`
  const seq = ++requestSeq.value
  const startedAt = performance.now()
  const entry = {seq, method: 'GET', url, status: null, ms: null, summary: '', error: ''}

  state.requestLog.push(entry)

  try {
    const response = await fetch(url)

    entry.status = response.status
    entry.ms = Math.round(performance.now() - startedAt)

    if (!response.ok) {
      entry.error = `HTTP ${response.status}`

      throw new Error(`HTTP ${response.status}（${path}）`)
    }

    const data = await response.json()

    entry.summary = summarize(path, data)
    // 只留最近 200 条，避免长时间运行后无限增长
    if (state.requestLog.length > 200) state.requestLog.splice(0, state.requestLog.length - 200)

    return data
  } catch (error) {
    entry.error = entry.error || String(error?.message || error)
    entry.ms = entry.ms ?? Math.round(performance.now() - startedAt)

    throw error
  }
}

/** 统一的「跑一次异步加载并维护 loading/error 态」包装 */
const runLoad = async (stateKey, loader) => {
  const bucket = state[stateKey]

  if (!bucket) return null

  bucket.loading = true
  bucket.error = ''

  try {
    const data = await loader()

    bucket.loaded = true

    return data
  } catch (error) {
    bucket.error = String(error?.message || error)

    return null
  } finally {
    bucket.loading = false
  }
}

// ---------------------------------------------------------------------------
// 分批取数的小工具（只用于「病害落图」的全量分页）
// ---------------------------------------------------------------------------
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

/**
 * 带重试的单页请求：失败按 300ms / 900ms 退避重试，最终失败则抛出（由调用方记进统计，不静默）。
 * @returns {Promise<object>}
 */
const apiGetRetry = async (path, params, stats) => {
  let lastError = null

  for (let attempt = 0; attempt <= DISEASE_FETCH_RETRY; attempt++) {
    stats.requests += 1

    try {
      return await apiGet(path, params)
    } catch (error) {
      lastError = error
      if (attempt < DISEASE_FETCH_RETRY) {
        stats.retries += 1
        await sleep(300 * 3 ** attempt)
      }
    }
  }

  stats.failed += 1
  stats.errors.push(`${path} offset=${params.offset ?? 0}: ${String(lastError?.message || lastError)}`)

  throw lastError
}

/** 有并发上限的 map（保持输出顺序 = 输入顺序） */
const mapLimit = async (items, limit, worker) => {
  const results = new Array(items.length)
  let cursor = 0

  const runners = new Array(Math.min(limit, items.length)).fill(0).map(async () => {
    for (;;) {
      const index = cursor++

      if (index >= items.length) return

      results[index] = await worker(items[index], index)
    }
  })

  await Promise.all(runners)

  return results
}

/**
 * 去重口径（★ 踩过的坑，别随手改）
 *
 * 这里**不做无条件的按 risk_id 去重**。原因：源数据本身就可能有重复 risk_id
 * （hneg 实测有），无条件去重会让"地图上的点数 < 后端 total"，看起来像"没落全"。
 *
 * 正确做法（按"分页是否真的重叠"判断）：
 *   · 各页点数之和 ≤ `total`  → 分页之间没有重叠（每页都是不同的行）→ **原样保留全部**，
 *     risk_id 重复只能来自源数据，照样落图（`duplicateIds` 只作提示）；
 *   · 各页点数之和 > `total`  → 服务端排序在两次请求之间抖动、确有行被重复取到 →
 *     此时才按 risk_id 去重（去重后应当正好等于 total）。
 */
const mergePages = (pages, total) => {
  const raw = []

  for (const page of pages) {
    for (const point of page?.points || []) raw.push(point)
  }

  const seen = new Set()
  let duplicateIds = 0

  for (const point of raw) {
    const key = String(point.risk_id)

    if (seen.has(key)) duplicateIds += 1
    else seen.add(key)
  }

  if (raw.length <= total) {
    return {points: raw, duplicateIds, droppedOverlap: 0, overlapped: false}
  }

  const kept = []
  const taken = new Set()

  for (const point of raw) {
    const key = String(point.risk_id)

    if (taken.has(key)) continue

    taken.add(key)
    kept.push(point)
  }

  return {points: kept, duplicateIds, droppedOverlap: raw.length - kept.length, overlapped: true}
}

// ---------------------------------------------------------------------------
// 地图叠加层（★ 2026-09-20 重做：3D 底图 + **2D 路网层** + **2D 病害点层**）
//
// 改造前：病害点走「盒子组」（3D 立体小盒子，60/80/100 m 见方、高 60/100/140 m），
//         路网走「沿 stake-curve 节点铺的归一化热力色带」（26 m 宽、颜色由 heat 0~1 插值）。
// 改造后：**两层都走平面组（ribbonGroup）**，`sizeY: 0` —— 即彻底没有 3D 盒子：
//   · 病害点层：贴地小方点，边长 3/3.6/4.2 m = 轻/中/重，颜色 柔和绿/琥珀/砖红，
//               alpha 0.82/0.88/0.95（选中点提亮 + alpha 1，不放大）；
//   · 路网层  ：公里段贴地色带，宽 6 m，按**实测 PCI** 分档上色（≥95 绿 / 85~95 黄 / <85 红），
//               alpha 0.35（选中段 0.92 + 提亮）。
//
// 为什么两层共用 ribbonGroup：引擎叠加层只有两种几何（盒子组 / 平面组），
// 平面组本来就是"贴地四边形 + 逐实例偏航角"，正合这两层的需要；
// 语义区分改由 **featureId 命名空间**（`disease:` / `heat:` / `tour-line:` / `tour-cursor:`）承担，
// 拾取与自检计数都按前缀判断（不再依赖"在哪个 group 里"）。
//
// ★ 2026-09-22 跨路契约（引擎 `OverlayFeatureParams` 已落地，业务侧按语义喂）：
//   · `shape: 'dot' | 'band'` —— 病害点/设施点/巡游游标 = `dot`，路网色带（公里段 / 卡塔尔真几何）
//     与巡游线 = `band`。引擎缺省会按 `sizeX === sizeZ` 推断，这里**显式**标，防止将来改几何
//     时静默变成另一种形状（`state.overlay.contract.none` 必须恒为 0）。
//   · `emphasis: 'pulse'` —— ★第八轮：**只标"当前该闪的那一个"**（唯一归属
//     `state.pulseKind/pulseId`，只由用户的点选动作写入，见该字段的注释）；
//     `emphasis` 是可选字段，其余要素**完全不写**（引擎判 `=== 'pulse'`）。
//     静态选中样式（提亮 + α）与它解耦：关掉弹框后仍保持闪烁，且"点一个不会一堆在闪"。
//     hneg 有 8 万个病害点，批量打脉冲会让 GPU 每帧多算 8 万个光环，绝对不做。
//     点选切换时（换病害/换路段/换设施，或 `resetCockpit`）叠加层整批重推，
//     `state.overlay.contract.pulse` 必须 ≤ 1（常态 0）。
// ---------------------------------------------------------------------------

/**
 * 病害点贴地方点：抬升 6 → **0.4 m**（第七轮，用户口径「病害点也是悬空的，要贴地」）。
 *
 * 为什么原来 6 m：靠抬升做"层序"（色带 4 < 病害点 6 < 游标 8）并躲开地形共面。
 *   代价是倾斜视角下的视差 —— 抬升 h 的要素朝镜头方向偏 h/tan(pitch)（默认 pitch 45°），
 *   6 m ⇒ 偏 6 m；在 2800 m 近景（≈0.44 px/m）上就是 2.6 px 的横向错位，
 *   用户看到的就是"点浮在路面上方"。
 * 为什么 0.4 m 够：点本来就是 `sizeY = 0` 的贴地圆盘（引擎 `shape: 'dot'`），
 *   0.4 m 的抬升只为不与地形共面（`groundY` 是地形插值高度，抖动量级为分米），
 *   视差在近景下 ≈ 0.18 px（亚像素）；**不要改成 0**（会与地形/路面共面闪烁）。
 * 拾取读的是同一个 `lift` 字段（globeBridge.pickGlobeOverlay），所以点击位置跟着一起对齐。
 */
const DISEASE_POINT_LIFT_M = 0.4

/**
 * 病害点层：G55 的全部病害点 → **贴地小方点**（不再是 3D 盒子）。
 *
 * 为什么走 `ribbons`（平面组）而不是 `markers`（盒子组）：
 *   盒子组在 shader 里没有逐实例旋转、且有厚度（sizeY>0）——需求明确要"贴地、无厚度"，
 *   而平面组本身就是躺在 y=0 上的四边形，`sizeY` 直接被引擎丢掉（`packGroup` 里写死 1），
 *   天然满足"无 3D 盒子"。
 *
 * 选中态（`state.riskId`，由地图点击 / 列表点行经 `selectDisease` 写入）：
 *   只改**这一个实例**的颜色（提亮）与透明度（提到 1）—— 不放大、不加外圈、不新增要素，
 *   因此 8 万个点时也不增加任何渲染/打包开销。
 *
 * ★ 渲染语义（跨路契约，2026-09-22 引擎侧落地 / 第八轮口径收敛）：
 *   · `shape: 'dot'` —— 显式声明"圆点"（引擎缺省按 `sizeX === sizeZ` 推断，这里显式传，
 *     免得以后有人把点改成非方形几何就静默变成"色带"）；
 *   · `emphasis: 'pulse'` —— ★第八轮：**只给"当前该闪的那一个"**（`pulseKind/pulseId` 的
 *     唯一归属，只由用户点选动作写入）。未选中的点**完全不传**这个字段（引擎判 `=== 'pulse'`，
 *     省略 = 静止）。8 万个点里最多 1 个是 pulse。
 *   · 选中样式（静态）：`selected`（`state.riskId`）或 `blinking` 命中即
 *     原色 `lighten(…, DISEASE_SELECT_LIGHTEN)` + `alpha = 1`；其余 = 原色 + `alpha = 0.78`。
 *     ⚠️ 静态高亮与"闪不闪"**解耦**：关掉弹框（`closeModal`）后 `riskId` 可能被清，
 *     但 `pulseId` 不清 ⇒ 仍然保持闪烁（用户要求"关闭弹窗保持闪烁"）。
 */
const buildDiseasePoints = () => {
  // 选中 id 只取一次：下面的 map 在 hneg 是 8 万次循环，别在循环里重复 String()
  const selectedId = String(state.riskId ?? '')
  // ★第八轮：**闪烁归属**只可能是"病害"这一类里的一个 id（见 state.pulseKind 注释）
  const pulseId = state.pulseKind === 'disease' ? String(state.pulseId ?? '') : ''

  return state.diseases.map((item) => {
    const style = LEVEL_STYLE[Number(item.risk_level)] || LEVEL_STYLE[1]
    const selected = selectedId !== '' && String(item.risk_id) === selectedId
    const blinking = pulseId !== '' && String(item.risk_id) === pulseId

    const feature = {
      lat: item.lat,
      lon: item.lon,
      // ★2026-09-23：病害点改成**图片标记**（sprite）⇒ 尺寸是**屏显像素**（不是米）。
      //   与卡塔尔那条路径（useQatarLayers.diseasePoints）同一口径：图集 3 格 = 轻/中/重。
      sizeX: DISEASE_MARKER_PX,
      sizeY: DISEASE_MARKER_PX,
      sizeZ: DISEASE_MARKER_PX,
      yaw: 0,
      // 颜色来自图片 ⇒ 固定白色，只保留 alpha 通道（选中态由引擎光圈/亮度表达）
      color: [1, 1, 1],
      alpha: 1,
      lift: DISEASE_POINT_LIFT_M,
      featureId: `${FEATURE_PREFIX.disease}${item.risk_id}`,
      shape: 'sprite',
      sprite: DISEASE_MARKER_CELL[Number(item.risk_level)] ?? 0,
    }

    // ★第八轮：**只有"当前该闪的那一个"打脉冲** —— `emphasis` 是可选字段，
    // 其余点（含被间接选中的）一律不写 = 静止，绝不会出现"一堆在闪"。
    if (blinking) {
      feature.emphasis = 'pulse'

      // ★2026-09-23：同一坐标补一个**贴地圆形脉冲**（`shape: 'ring'`；拾取端跳过 `pulse:` 前缀）
      out.push({
        lat: item.lat,
        lon: item.lon,
        sizeX: DISEASE_PULSE_M,
        sizeY: 0,
        sizeZ: DISEASE_PULSE_M,
        yaw: 0,
        color: style.color,
        alpha: 0.85,
        lift: DISEASE_POINT_LIFT_M,
        featureId: `pulse:${item.risk_id}`,
        shape: 'ring',
        drawLayer: 1,
      })
    }

    return feature
  })
}

/**
 * ★2026-09-23：选中病害脚下的**贴地圆形脉冲**直径（米）——与卡塔尔那条路径同一口径。
 */
const DISEASE_PULSE_M = 18

/**
 * ★2026-09-23：病害点图片标记的屏显边长（px）与"严重度 → 图集格号"映射。
 * 与 `useQatarLayers.js` 里同名常量口径一致（两条路径都用同一张图集：
 * `frontend/public/markers/disease_markers.png`）。38 → **64**：用户反馈太小、涟漪看不见。
 */
const DISEASE_MARKER_PX = 64
const DISEASE_MARKER_CELL = {1: 0, 2: 1, 3: 2}

/**
 * 路网色带宽度（米）：10 → 6（需求 8~12 m 的原值按"企业级更细"下调）。
 *
 * 为什么取 6 而不是更细：色带是真实尺度（不是屏幕像素），
 *   · 3D 近景（默认 2800 m、FOV 40°）：6 m ≈ 2.7 px，读起来是"贴着路面的一条细带"；
 *   · 2D 栅格俯瞰（12000 m 视距）：6 m ≈ 0.6 px，已经接近栅格化极限 —— 再往下调，
 *     2D 模式下会断成虚线，所以停在 6（取值区间 3~6 的上沿）。
 * 宽度变窄就更容易糊不住路面（更"克制"），但**透明度维持需求给定的 0.35 不变**。
 */
export const HEAT_BAND_WIDTH_M = 6
/** 色带不透明度（需求 0.35，保持不变） */
export const HEAT_BAND_ALPHA = 0.35
/** 选中公里段的强调：不透明度 0.35 → 0.92（半透明色带 → 实心高亮）+ 颜色提亮 */
const HEAT_SELECT_ALPHA = 0.92
/** 相邻桩号节点太近时（<该值）直接跳过，避免产生退化四边形（巡游线还在用） */
const HEAT_MIN_QUAD_M = 6
/**
 * 路网色带的贴地抬升（米）：层次 = 色带 4 < 病害点/巡游线 6 < 巡游游标 8。
 * 卡塔尔路网层用同一个值 ⇒ **只定义在 `./qaRoadBandStyle.js`**（`QA_ROAD_BAND_LIFT_M`），
 * 本文件以 `ROAD_BAND_LIFT_M` 别名 import；同理"选中提亮幅度"（`HEAT_SELECT_LIGHTEN`）
 * 也来自那里（`QA_ROAD_SELECT_LIGHTEN`）。两条路径共用一个值，才能保证同屏层序/提亮一致。
 */

/**
 * hneg 公里段色带的**宽度分层**结论：**不分层，统一 6 m**。
 *
 * 依据（2026-09-22 对 dev 后端实测字段清单）：
 *   `/cockpit/km-bands` 的 `bands[]` 只给
 *   `band, road_name, k_start, k_end, stake, pci, rqi, pqi, tier, records, center_lat, center_lon,
 *    point_count, centroid_interpolated, start_lat, start_lon, end_lat, end_lon, mid_lat, mid_lon,
 *    contiguous_prev, contiguous_next, length_m, yaw`
 *   —— **没有道路等级/车道数/路面宽度字段**。而 G55 是**同一条路**（132 个段全部 road_name=G55），
 *   横断面本来就一致，"按等级分层"在这里没有数据依据 ⇒ 不造字段、不按 PCI 猜（PCI 是路况，
 *   不是等级，用它调宽窄会把"路况"混进"等级"通道，属于口径污染）。
 *   卡塔尔租户不同：它的 GeoPackage 真带了 `highway`（等级）与 `is_branch`（支线），
 *   所以那条路径**做**宽度分层（见 `QA_CLASS_WIDTH_M`）。
 */

/**
 * 实测 PCI 分档配色（与后端 `cockpit_store.pci_tier` 同一套阈值）。
 * 三个分档是**离散色**而不是插值色：需求是"按实测 PCI 分档上色"，
 * 色带颜色必须能从 PCI 反推回分档（验收项 3 就是按这条反查）。
 *
 * ★ 视觉优化：色相不变（绿 / 黄-琥珀 / 红），只**降低饱和度并略压明度** ——
 *   原来的 [0.98,0.82,0.16] / [0.92,0.16,0.10] 是荧光原色，压在路面上发"塑料感"；
 *   新值在企业大屏（深色调、低对比底图）上更像"染色"而不是"贴纸"。
 *   三档的色相间隔仍然很大（绿 ≈147° / 琥珀 ≈40° / 红 ≈6°），色带→档位的反查不受影响；
 *   未选中档统一 0.35 透明，选中档统一 0.92 + 提亮，不与"档位"混用同一通道。
 */
export const PCI_TIER_COLOR = {
  green: [0.20, 0.68, 0.42],
  yellow: [0.91, 0.68, 0.22],
  red: [0.84, 0.26, 0.20],
  unknown: [0.58, 0.62, 0.66],
}

/** 由 PCI 值推分档（前端只做"读数 → 取色"，阈值与后端一致，不重算任何业务值） */
export const pciTierOf = (pci) => {
  const value = Number(pci)

  if (!Number.isFinite(value)) return 'unknown'
  if (value >= 95) return 'green'
  if (value >= 85) return 'yellow'

  return 'red'
}

/**
 * 路网层：G55 的**公里段**按实测 PCI 分档铺贴地色带。
 *
 * 数据来源与口径（全部来自后端 `/cockpit/km-bands`，前端不重算）：
 *   · `bands[]` = `pavement_quality` **最新评定月**内、按 (K_lo, K_hi) **方向去重**后的公里段
 *     （hneg G55：261 行 → 132 段，assess_date=2026-06-01，data_source=measured）；
 *   · 每段的位置不是"桩号点位的包围盒"，而是后端按**该公里内病害点质心**推出的中心线
 *     （`start_*` 进点 / `end_*` 出点）；相邻段共享端点 ⇒ 色带**首尾相接**、走向一致；
 *   · 颜色 = PCI 分档（≥95 绿 / 85~95 黄 / <85 红），alpha 0.35；
 *   · `sizeZ` = 6 m（原需求 8~12 m，视觉优化后取更细的 6 m），`sizeY` = 0（贴地、无挤出）；
 *   · 未选中段 α = 0.35，**选中段 α = 0.92 + 颜色提亮**（从"半透明色带"变"实心高亮"）。
 *
 * ★ 贴合路网的构造（2026-09-22 建立，第七轮按新接缝口径收敛）：
 *   1. 先按后端给的 `contiguous_prev/next` 把 132 段切成若干条**连续链**（G55 实测 129 处相邻、
 *      3 处缺口：K2035→K2205 等），链内相邻段共享端点；
 *   2. 每条链交给 `buildRibbonQuads` 逐段铺四边形：**中心取墨卡托中点 → 精确逆变换回纬度**
 *      ⇒ 相邻实例的端点由浮点精度精确重合（离线实测 < 1e-8 m），引擎的接缝判定（2 m 网格
 *      + 3×3 邻域）100% 命中；接缝端两侧再各**外扩 1.2 m** ⇒ 跨接点像素被完整覆盖，
 *      消掉"方端硬切在最中间对接"留下的那条约 1 px 浅色缝（机制见 `globeRibbonGeom` 文件头）；
 *   3. 链的自由端（路头 / 数据缺口）沿走向**内缩 0.3 m**（1.0 → 0.3：只影响真正的路头，
 *      圆头不压到相邻要素即可）；
 *   4. 折线采样密度**不由前端决定**：后端给的就是"1 km 一个弦"（实测弦长 712~1440 m），
 *      而 1 km 内没有可用的中心线数据（详见报告）⇒ 前端只补齐接缝，不去"弯"这条线。
 */
const buildHeatBand = () => {
  const bands = state.kmBands?.bands || []

  if (!bands.length) return []

  // ① 端点可用性 + 连续链切分（保持后端返回顺序，缺口处断链）
  const chains = []

  for (const band of bands) {
    const startLat = Number(band.start_lat)
    const startLon = Number(band.start_lon)
    const endLat = Number(band.end_lat)
    const endLon = Number(band.end_lon)

    // 端点不全的段不铺（与改造前一致），它同时也是链的断点
    if (![startLat, startLon, endLat, endLon].every(Number.isFinite)) {
      continue
    }

    const last = chains[chains.length - 1]
    const prev = last?.bands[last.bands.length - 1]
    // 后端标记为相邻（`false` 才算不相邻；字段缺失时退回"端点是否精确重合"）且端点确实重合
    const joined = Boolean(prev)
      && prev.contiguous_next !== false
      && band.contiguous_prev !== false
      && Math.abs(prev.end_lat - startLat) < 1e-6
      && Math.abs(prev.end_lon - startLon) < 1e-6

    if (joined) {
      last.bands.push(band)
      last.vertices.push({lat: endLat, lon: endLon})
    } else {
      chains.push({bands: [band], vertices: [{lat: startLat, lon: startLon}, {lat: endLat, lon: endLon}]})
    }
  }

  // ② 逐链铺四边形（接缝端**两侧各外扩 1.2 m** 消掉硬切缝隙，自由端内缩 0.3 m
  //    —— 口径与实测见 globeRibbonGeom 文件头「接缝口径」）
  const out = []

  for (const chain of chains) {
    const quads = buildRibbonQuads({vertices: chain.vertices, widthOf: () => HEAT_BAND_WIDTH_M})

    for (const quad of quads) {
      const band = chain.bands[quad.index]
      const tier = band.tier || pciTierOf(band.pci)
      const baseColor = PCI_TIER_COLOR[tier] || PCI_TIER_COLOR.unknown
      // 选中段（点色带 / 列表点行 → state.kmBand）：实心高亮 + 提亮，与未选中的 0.35 半透明一眼分开
      const selected = band.band === state.kmBand
      const feature = {
        lat: quad.lat,
        lon: quad.lon,
        sizeX: quad.sizeX,
        sizeY: 0,
        sizeZ: quad.sizeZ,
        // 引擎约定（OverlayLayer.yaw）：yaw = atan2(-dz, dx)，(dx, dz) = (北向, 东向)
        yaw: quad.yaw,
        color: selected ? lighten(baseColor, HEAT_SELECT_LIGHTEN) : baseColor,
        alpha: selected ? HEAT_SELECT_ALPHA : HEAT_BAND_ALPHA,
        lift: ROAD_BAND_LIFT_M,
        featureId: `${FEATURE_PREFIX.heat}${band.band}`,
        // 路网色带：显式声明胶囊/圆角带（圆润形状与脉冲都在引擎 overlay.frag 里做）
        shape: 'band',
        // 业务字段随实例带上：拾取命中后直接用它开弹框，不必再回查一遍列表
        band: band.band,
        pci: band.pci,
        tier,
      }

      // ★第八轮：闪烁只给"该闪的那一段"（`pulseKind === 'segment'` 且 band 对上）；
      // 静态高亮（提亮 + α）仍按 `state.kmBand` 走 —— 选中上下文与"闪不闪"解耦。
      if (state.pulseKind === 'segment' && String(state.pulseId ?? '') === String(band.band)) {
        feature.emphasis = 'pulse'
      }

      out.push(feature)
    }
  }

  return out
}

/** 叠加层是否已经把真实数据推上去过（用于「只自动定位一次」） */
let overlayPushedOnce = false
let autoFocused = false
let overlayPushSeq = 0

// ---------------------------------------------------------------------------
// 叠加层推送的**重试**机制（★ 2026-09-20 新增）
//
// 背景：首屏改成"快路径先落图"以后，业务数据（公里段 + 病害点）约 3 秒就备好了，
// 而引擎的 OverlayPass 是在引擎资源加载完（十几秒）之后才注册到 OverlayRegistry 的。
// `setGlobeOverlay` 在 pass 还没注册时返回 false（"引擎尚未启动"），
// 改造前因为串行等待 50s 的 overview/heat，引擎早就绪了，所以从来没暴露过这个问题。
// 现在必须有重试：失败后每 500ms 试一次，最多 120 次（60s），成功后自动停。
// ---------------------------------------------------------------------------
const OVERLAY_RETRY_MS = 500
const OVERLAY_RETRY_MAX = 120
let overlayRetryTimer = null
let overlayRetryCount = 0

export const overlayRetryState = () => ({pending: overlayRetryTimer !== null, attempts: overlayRetryCount})

const clearOverlayRetry = () => {
  if (overlayRetryTimer) {
    clearTimeout(overlayRetryTimer)
    overlayRetryTimer = null
  }
}

const scheduleOverlayRetry = () => {
  if (overlayRetryTimer || overlayRetryCount >= OVERLAY_RETRY_MAX) return

  overlayRetryTimer = setTimeout(() => {
    overlayRetryTimer = null
    overlayRetryCount += 1
    syncOverlay()
  }, OVERLAY_RETRY_MS)
}

/**
 * 把当前选中状态对应的 **2D 路网层 + 2D 病害点层 + 巡游线/游标** 推给引擎（增量更新，不重建几何）。
 *
 * ★ 三层共用引擎的**平面实例通道**（`ribbons`）：`markers` 恒为空数组 ——
 *   这就从结构上保证了"引擎侧不存在任何 3D 盒子"（验收项 1）。
 * 计数同时按 **featureId 前缀**分别留痕（`state.overlay.byPrefix`），
 * 既有回归脚本的断言口径已同步改成按前缀计数，而不是放宽阈值。
 */
// ---------------------------------------------------------------------------
// 卡塔尔租户（qa-demo）专用图层
//
// 为什么单独一条路径：湖南 hneg 的路网层用 `/cockpit/km-bands`（公里级评定），
// 而卡塔尔的路网来自 Ashghal 的 GeoPackage（1,020 段真实 LINESTRING，122 km），
// 数据结构完全不同 —— 硬套 km-bands 会把卡塔尔的路网画错。因此这里走
// `/api/v1/qa/road-segments` 拿真几何，**逐折线段**铺贴地矩形，几何是精确的。
// ---------------------------------------------------------------------------

/** 卡塔尔租户码 */
export const QATAR_TENANT = 'qa-demo'

export const isQatarTenant = () => (state.tenant || '') === QATAR_TENANT

/** 走 `/api/v1/qa/*` 的取数（apiGet 会强制拼 `/cockpit`，卡塔尔接口不在其下） */
const qaApiGet = async (path, params = {}) => {
  const query = new URLSearchParams({tenant_code: state.tenant, ...params}).toString()
  const url = `${API_BASE}${path}?${query}`

  try {
    const res = await fetch(url, {headers: {Accept: 'application/json'}})

    if (!res.ok) throw new Error(`HTTP ${res.status}`)

    return await res.json()
  } catch (error) {
    state.qaNetworkState.error = `${path}: ${String(error?.message || error)}`

    return null
  }
}

/** 加载卡塔尔路网 + 设施点（两个接口并行） */
export const loadQaNetwork = async (options = {}) => {
  if (!isQatarTenant()) return false

  state.qaNetworkState.loading = true
  state.qaNetworkState.error = ''

  const [net, dev] = await Promise.all([
    qaApiGet('/qa/road-segments', {road_name: options.roadName || ''}),
    qaApiGet('/qa/facility/points'),
  ])

  state.qaNetwork = net || null
  state.qaFacilities = dev || null
  state.qaNetworkState.loading = false
  state.qaNetworkState.loaded = Boolean(net)

  if (options.syncOverlay !== false) await syncOverlay()

  return Boolean(net)
}

/**
 * 卡塔尔路况评估汇总（`/api/v1/qa/road-condition` 的 summary）。
 *
 * ★ 为什么卡塔尔要单独取这一份：
 *   `/cockpit/overview` 的 `avg_pci` 依赖**公里段（km-bands）**口径，而该机制对 `qa-demo`
 *   **故意不生效**（卡塔尔是相对桩号，套公里段会把 0.2 km 算成 201 km）——于是
 *   `avg_pci` 恒为 `null`，指标卡会是空的。卡塔尔自己的路况评估（1020 段）在
 *   `/qa/road-condition`：`summary.grade_dist`（优/良/中/次/差）+ `avg_pci` + `avg_composite`。
 *   **只取后端给的值，前端不重算任何口径。**
 */
export const loadQaRoadCondition = () =>
  runLoad('qaRoadConditionState', async () => {
    const data = await qaApiGet('/qa/road-condition', {})

    if (data) state.qaRoadCondition = data

    return data
  })

/** 设施状态 → 颜色（与设施状态监控卡一致） */
const FACILITY_STATUS_COLOR = {
  normal: [0.20, 0.78, 0.45],
  warning: [1.00, 0.72, 0.10],
  fault: [0.92, 0.20, 0.16],
  offline: [0.55, 0.58, 0.62],
}

/** 设施点方点尺寸（米）：7 → 5（与病害点 4.5 m 的尺度拉近，设备点仍略大以区分图层） */
const FACILITY_SIZE_M = 5

/**
 * 设施/特殊设施点与巡检点的贴地抬升（米）：**统一 0.4**（第七轮）。
 *
 * 改前设施点 8 m（`lift: 8` 硬编码在 `buildQaFacilityPoints` 里）、巡检点 10 m、特殊设施 12 m
 * —— 都是"靠抬升分层"的旧口径，代价是倾斜视角下 h/tan(pitch) 的视差（8~12 m 抬升 ⇒
 * 2800 m 近景下 3.5~5.3 px 的横向错位 = 用户说的"悬空"）。现在**所有叠加层要素统一 0.4 m**，
 * 图层可辨性改由颜色/尺寸/形状承担（见 `qaRoadBandStyle.QA_ROAD_BAND_LIFT_M` 的口径说明）。
 * 0.4 而不是 0：只为不与地形共面闪烁（`sizeY = 0` 的贴地圆盘，地面高度是插值来的）。
 */
const OVERLAY_POINT_LIFT_M = 0.4

/**
 * 卡塔尔路网层的**宽度分层**（米）：按后端真几何里的 `highway`（Ashghal GeoPackage 的道路等级）
 * 分层，支线（`is_branch === true`）再降一档。
 *
 * 依据与取舍（2026-09-22 实测 `GET /qa/road-segments` 全量 1020 段）：
 *   · `highway` 分布 = unclassified 660 / tertiary 331 / tertiary_link 12 / primary_link 9 /
 *     residential 3 / motorway_link 2 / primary 2 / trunk_link 1 —— **真实等级字段**，
 *     不是前端编的；`is_branch` 也是真实字段（604 段为支线）。
 *   · 区间取 **6~9 m**：下限贴着既有 6 m 的理由（2D 栅格俯瞰 12000 m 视距下 6 m ≈ 0.6 px，
 *     已经接近栅格化极限，再细会断成虚线），上限给主干/立交放射道 9 m。
 *     加权平均 ≈ 6.6 m（改造前统一 6 m，+10%），所以"面状覆盖"的整体观感不变，
 *     变的是**等级层次**：unclassified（65% 的段）6 m、tertiary 7 m、主干/放射 9 m，
 *     支线再 ×0.9（6 → 5.4 m）—— 3D 近景（2800 m，0.44 px/m）下 6 vs 9 m 是 2.6 vs 4 px，
 *     层次一眼可见；远视下最细的支线仍有 0.55 px。
 *   · `width_m`（实测 1020 段全在 3.09~3.70 m，均值 3.43）**只作业务字段带下去，不参与显示宽度**：
 *     它是单车道级的量测值、档间差异 < 20%，既分不出等级，又比 2D 栅格下限还细；
 *     要用它反推带宽需要车道数语义，而后端没有这个字段（不猜）。
 */
// ★ 这张等级宽度表的**唯一定义**在 `./qaRoadBandStyle.js`（`QA_CLASS_WIDTH_M` /
//   `QA_ROAD_WIDTH_UNKNOWN_M` / `QA_BRANCH_WIDTH_SCALE` / `qaRoadWidthM`），
//   本文件改为 import（见文件下方 import 块）。以前这里有同名私有副本，现已消除。

/**
 * 卡塔尔路网层：把每段的折线**逐对相邻顶点**铺一个贴地矩形
 * ⇒ 弯道也是精确的（不是用首尾连线近似），且 `sizeY = 0` 贴地无厚度。
 * 颜色按实测 PCI 分档（≥95 绿 / 85~95 黄 / <85 红），宽度按真实道路等级分层（见上）。
 *
 * ★ 贴合与接缝（2026-09-22 建立 / 第七轮改口径）：
 *   · 顶点与次序**完全来自后端 LINESTRING**（1020 段 / 1719 条弦，弦长中位 ≈ 40 m，
 *     最长 1738 m）；前端不插值、不抽稀、不平滑 —— 折线本身的采样密度就是 Ashghal 数据源的密度；
 *   · 端点接点表（第七轮改 `buildEndpointUsage` 精确键 → **`buildJointNodes` 近邻合并，
 *     容差 `RIBBON_JOINT_MERGE_M` = 3 m**）：实测 2040 个端点归成 1172 个接点、其中
 *     **815 个接点被 ≥ 2 段共用** ⇒ 这些端是**接缝**（把两侧端点 `snap()` 到同一个接点坐标，
 *     并沿走向外扩 `RIBBON_JOINT_OVERLAP_M` = 1.2 m 重叠过缝），其余是**自由端**
 *     （路头/断头，沿走向内缩 `RIBBON_FREE_END_TRIM_M` = 0.3 m，让圆头不压到路口）；
 *   · 为什么容差从 0.11 m 放宽到 3 m：0.11 m 是"两条折线端点必须逐位相同"才认接缝，
 *     一旦数据侧给的两个端点差几厘米就各自按自由端处理（各内缩一次 ⇒ 缝）；
 *     米级容差 + 吸附让"差一点点"也落成同一个接点（**实测这 1020 段本来就完全重合，
 *     0 个端点需要移动 ⇒ 对现有画面零影响，纯防御**）；
 *   · 弦长统计：只有 2 条弦超过 300 m（1738 m / 522 m），几何与实测路长一致
 *     （折线长 / `length_m` 的比值在 1020 段上是常数 1.106 = 1/cos(25.3°)，即墨卡托米 vs 地面米，
 *      说明几何**没有**被粗化）。
 */
const buildQaRoadBands = () => {
  const items = state.qaNetwork?.items || []

  if (!items.length) return []

  const out = []
  const records = []

  for (const seg of items) {
    const coords = Array.isArray(seg.coordinates) ? seg.coordinates : []

    if (coords.length < 2) continue

    const vertices = coords.map(([lon, lat]) => ({lat: Number(lat), lon: Number(lon)}))

    // 任一端点非有限值就整段不铺（与改造前一致）
    if (!vertices.every((v) => Number.isFinite(v.lat) && Number.isFinite(v.lon))) continue

    const tier = pciTierOf(seg.pci)
    // 卡塔尔用更饱和的按档配色（`QA_BAND_TIER_COLOR`）；G55 那条路径仍用 `PCI_TIER_COLOR`
    const baseColor = QA_BAND_TIER_COLOR[tier] || QA_BAND_TIER_COLOR.unknown
    const selected = state.qaSegment === seg.segment_code
    const width = qaRoadWidthM(seg)

    records.push({
      seg, vertices, width, tier, baseColor, selected, joinStart: false, joinEnd: false,
    })
  }

  const linked = linkRoadEnds(records.map((row) => ({vertices: row.vertices, width: row.width})))

  records.forEach((row, index) => {
    row.vertices = linked.vertices[index]
    row.joinStart = linked.joinStart[index]
    row.joinEnd = linked.joinEnd[index]
  })

  const continuations = ribbonEndContinuations(records.map((row) => ({
    vertices: row.vertices,
    width: row.width,
  })))

  for (let index = 0; index < records.length; index++) {
    const row = records[index]
    const link = continuations[index]
    const {seg, tier, baseColor, selected} = row
    const quads = buildRibbonQuads({
      vertices: row.vertices,
      widthOf: () => row.width,
      joinStart: row.joinStart,
      joinEnd: row.joinEnd,
      miter: true,
      prevDir: linked.bridged.has(`${index}:start`) ? null : link.start,
      prevWidth: link.start?.width,
      nextDir: linked.bridged.has(`${index}:end`) ? null : link.end,
      nextWidth: link.end?.width,
    })

    for (const quad of quads) {
      const feature = {
        lat: quad.lat,
        lon: quad.lon,
        sizeX: quad.sizeX,
        sizeY: 0,
        sizeZ: quad.sizeZ,
        yaw: quad.yaw,
        color: selected ? lighten(baseColor, HEAT_SELECT_LIGHTEN) : baseColor,
        alpha: selected ? QA_ROAD_SELECT_ALPHA : QA_ROAD_ALPHA,
        lift: ROAD_BAND_LIFT_M,
        featureId: `${FEATURE_PREFIX.heat}${seg.segment_code}`,
        shape: 'band',
        capStart: quad.capStart,
        capEnd: quad.capEnd,
        miterStart: quad.miterStart,
        miterEnd: quad.miterEnd,
        segment_code: seg.segment_code,
        road_name: seg.road_name,
        pci: seg.pci,
        tier,
        // 真实等级/宽度字段随实例带下去（带宽分层依据 + 排障用，不参与渲染）
        highway: seg.highway,
        width_m: seg.width_m,
        is_branch: Boolean(seg.is_branch),
      }

      // ★第八轮：**只有"该闪的那一段"打脉冲**（`pulseKind === 'segment'` 且 id 对上）。
      // 静态高亮（提亮 + α=1）仍按 `state.qaSegment` 走 —— 它是"当前上下文"，不是闪烁。
      if (state.pulseKind === 'segment' && String(state.pulseId ?? '') === String(seg.segment_code)) {
        feature.emphasis = 'pulse'
      }

      out.push(feature)
    }
  }

  for (const bridge of linked.bridges) {
    const from = records[bridge.from]
    const to = records[bridge.to]

    for (const quad of bridge.quads) {
      const row = quad.t < 0.5 ? from : to
      const {seg, tier, baseColor, selected} = row

      out.push({
        lat: quad.lat,
        lon: quad.lon,
        sizeX: quad.sizeX,
        sizeY: 0,
        sizeZ: quad.sizeZ,
        yaw: quad.yaw,
        color: selected ? lighten(baseColor, HEAT_SELECT_LIGHTEN) : baseColor,
        alpha: selected ? QA_ROAD_SELECT_ALPHA : QA_ROAD_ALPHA,
        lift: ROAD_BAND_LIFT_M,
        featureId: `${FEATURE_PREFIX.heat}${seg.segment_code}`,
        shape: 'band',
        capStart: quad.capStart,
        capEnd: quad.capEnd,
        miterStart: quad.miterStart,
        miterEnd: quad.miterEnd,
        segment_code: seg.segment_code,
        road_name: seg.road_name,
        pci: seg.pci,
        tier,
        highway: seg.highway,
        width_m: seg.width_m,
        is_branch: Boolean(seg.is_branch),
      })
    }
  }

  return out
}

/**
 * 卡塔尔设施点层：贴地圆点，按状态上色。
 *
 * ★ 选中口径（第七轮补全联动）：`state.qaDevice`（由 `highlightDevice()` 写入）命中的那一台
 *   走**统一选中样式**＝ 原色提亮（`QA_ROAD_SELECT_LIGHTEN`）+ `alpha = 1` + `emphasis: 'pulse'`；
 *   其余点保持原色 + α 0.9 且**不带** `emphasis`（引擎判 `=== 'pulse'`，省略即静止）。
 *   `state.qaDevice` 是**渲染镜像**（唯一写入者是 `useQatarDemo` 对 `st.selectedDevice` 的桥接），
 *   不是第二份"选中真相"——UI 侧仍然只有 `st.selectedDevice` 一个字段。
 */
const buildQaFacilityPoints = () => {
  const items = state.qaFacilities?.items || []
  const out = []
  const selectedDevice = String(state.qaDevice || '')

  for (const d of items) {
    const lat = Number(d.latitude)
    const lon = Number(d.longitude)

    if (![lat, lon].every(Number.isFinite)) continue

    const selected = selectedDevice !== '' && String(d.device_code) === selectedDevice
    // ★第八轮：闪烁只属于"当前该闪的那一台设备"，与被间接选中的设备无关
    const blinking = state.pulseKind === 'device' && String(state.pulseId ?? '') === String(d.device_code)
    const baseColor = FACILITY_STATUS_COLOR[d.status] || FACILITY_STATUS_COLOR.offline
    const feature = {
      lat,
      lon,
      sizeX: FACILITY_SIZE_M,
      sizeY: 0,
      sizeZ: FACILITY_SIZE_M,
      color: (selected || blinking) ? lighten(baseColor, HEAT_SELECT_LIGHTEN) : baseColor,
      alpha: (selected || blinking) ? 1 : 0.9,
      lift: OVERLAY_POINT_LIFT_M,
      featureId: `facility:${d.device_code}`,
      // 设施点也是圆点（同病害点口径）；`emphasis` 只给"当前该闪"的那一台
      shape: 'dot',
      // ★绘制层级 2 = "其余要素最上层"（路网色带 0 → 病害点 1 → 设施/巡检/巡游 2）
      drawLayer: 2,
      device_code: d.device_code,
      device_type: d.device_type,
      status: d.status,
    }

    if (blinking) feature.emphasis = 'pulse'

    out.push(feature)
  }

  return out
}

/**
 * 卡塔尔路网层宽度（米）：10 → 6 → **按等级分层 6~9 m**（见 `QA_CLASS_WIDTH_M`）。
 *
 * 为什么不再是一个常数：卡塔尔的真几何里带了 `highway`（道路等级）与 `is_branch`（支线），
 * 所以"主干宽一点、支路细一点"有数据可依；两条路径的**整体视觉尺度**仍然一致
 * （卡塔尔加权平均 ≈ 6.6 m，hneg 统一 6 m），不会出现"同一块屏上两套路网胖瘦不一"。
 * 未提供等级字段的老数据会回落到 `QA_ROAD_WIDTH_UNKNOWN_M` = 6 m（= 改造前口径）。
 */
import {
  QA_BAND_TIER_COLOR,
  // ★ 单一来源（2026-09-22 收敛）：宽度分层、路网透明度、选中提亮、色带抬升
  //   **只在 `./qaRoadBandStyle.js` 定义一次** —— hneg 线状色带与卡塔尔面覆盖两条路径共用。
  //   此前本文件里有一份同名私有副本（QA_CLASS_WIDTH_M / QA_ROAD_ALPHA / …），
  //   两份一旦漂移就会出现"同一块屏上两套路网胖瘦不一"，现已改成 import。
  QA_CLASS_WIDTH_M,
  QA_ROAD_WIDTH_UNKNOWN_M,
  QA_BRANCH_WIDTH_SCALE,
  qaRoadWidthM,
  QA_ROAD_ALPHA,
  QA_ROAD_SELECT_ALPHA,
  // 下面两个以 hneg 的旧名字 import：语义与共用值完全一致（提亮幅度 / 贴地抬升 = 0.4 m）
  QA_ROAD_SELECT_LIGHTEN as HEAT_SELECT_LIGHTEN,
  QA_ROAD_BAND_LIFT_M as ROAD_BAND_LIFT_M,
} from './qaRoadBandStyle'
// ★ 口径（★2026-09-24 更正这条历史注释，别照着旧文字改代码）：
//   **路网常态不透明度 = 30%**（`QA_ROAD_ALPHA = 0.3`，唯一定义在 `./qaRoadBandStyle.js`），
//   选中段 = 1.0 + `QA_ROAD_SELECT_LIGHTEN` 提亮。
//   ⚠️ 这条注释原本写着「2026-09-21 用户明确要求 0.30 → 0.95」——**那句话是过时/错误的记录**：
//      2026-09-24 用户明确「路网透明度是 30%…这个透明度不要随便修改」，而已有验收脚本里
//      断言的也正是 `alpha === 0.30`。我当时照着这段旧注释把常量改成了 0.95，被用户纠正。
//      ⇒ 以 `qaRoadBandStyle.QA_ROAD_ALPHA = 0.3` 为唯一口径，**不要再加深**。
//   卡塔尔按档配色（`QA_BAND_TIER_COLOR`）与这条透明度是两件事：档位色可调，α 不可调。
//   这两条**只影响卡塔尔租户**（`buildQaRoadBands` 这条路径）；hneg / blcd 走
//   `buildHeatBand`，仍是线状色带 + α 0.35 + `PCI_TIER_COLOR`，一行未动。

export const syncOverlay = async () => {
  // 引擎的盒子组（markers）不再承载任何业务要素：病害点已是贴地方点
  const markers = []
  const diseaseFeatures = buildDiseasePoints()
  // 卡塔尔租户走真实路网（逐折线段贴合几何）；其余租户走公里级评定带
  const heatFeatures = isQatarTenant() ? buildQaRoadBands() : buildHeatBand()
  const facilityFeatures = isQatarTenant() ? buildQaFacilityPoints() : []
  const tourFeatures = [...buildTourLine(), ...buildTourCursor()]
  const ribbons = [...heatFeatures, ...facilityFeatures, ...diseaseFeatures, ...tourFeatures]
  const seq = ++overlayPushSeq

  let ok = false
  let failed = ''

  try {
    ok = await setGlobeOverlay({markers, ribbons})
  } catch (error) {
    failed = String(error?.message || error)
    ok = false
  }

  // 期间又发生了新的同步请求 → 以最后一次为准，不回写过期统计
  if (seq !== overlayPushSeq) return ok

  state.overlay = {
    ok,
    markers: ok ? markers.length : 0,
    ribbons: ok ? ribbons.length : 0,
    byPrefix: countByFeaturePrefix(ok ? ribbons : []),
    // ★ 跨路契约（shape / emphasis）落地情况：`dot` 圆点 / `band` 圆角带 / `none` 未标形状；
    //   `pulse` = 这次推给引擎的**脉冲强调实例数**（业务侧只标"当前选中"，正常是 0~几个）。
    //   外部脚本读这一项就能验证"选中态语义有没有真的推下去""取消选中后有没有残留脉冲"。
    contract: summarizeContract(ok ? ribbons : []),
    skipped: ok ? '' : (failed || '引擎尚未启动'),
    retries: overlayRetryCount,
    // 验收用样本：**真实推给引擎的那批要素**（每层前 3 条），连同 `alpha` / `sizeY` /
    // `featureId` 原始字段一起留痕，好让外部脚本直接断言叠加层参数（如热力面覆盖 α=0.30），
    // 而不是靠页面自报。不参与任何渲染或业务判断。
    sample: {
      heat: heatFeatures.slice(0, 3),
      disease: diseaseFeatures.slice(0, 3),
      facility: facilityFeatures.slice(0, 3),
    },
  }

  if (ok) {
    clearOverlayRetry()
    overlayRetryCount = 0
    overlayPushedOnce = true
    maybeAutoFocus()
  } else {
    scheduleOverlayRetry()
  }

  return ok
}

/**
 * 叠加层数据落图后，把相机一次性定位到**当前路线有数据的那一段**（只有第一次、
 * 且用户没在 URL 里指定视角时）。
 *
 * ★ 2026-09-20 改口径（两处都是实测踩出来的）：
 *   ① **默认仍是 3D 近景**（pitch 50°），不再弹到 2D 栅格俯视。引擎在 distance > 4000 时
 *      会自动切 Slippy（栅格俯视），而 G55 从 K1975（lat 28.60）到 K2277（lat 26.33）
 *      跨约 250 km，任何"装下整条路"的高度都会落进 2D —— 这里取 3D 近景高度即可。
 *   ② **不能拿"病害点 bbox 中心"当视点**：G55 的病害点/实测公里段在里程上是**分段连续**的
 *      （实测 K2035→K2205 有 170 km 整段没有数据），bbox 中心（lat 27.46）正好落在缺口里，
 *      镜头会对着一片空白（实测：叠加要素全部投影到屏幕上方 sy≈−965，一个都点不到）。
 *      改为取**最长的一段连续公里段 run 的中段**，保证视点周围一定有数据。
 */
const maybeAutoFocus = () => {
  if (autoFocused || !overlayPushedOnce) return

  // URL 上显式给了 lat/lon 说明用户要自己定视角，此时不抢镜头
  const search = window.location.search || ''

  if (/[?&]lat=/.test(search) || /[?&]lon=/.test(search)) {
    autoFocused = true

    return
  }

  const actions = getGlobeActions()

  if (!actions) return

  // 卡塔尔：镜头对准真实路网的重心，距离按路网外接范围自适应
  // （卡塔尔路网只有 ~6.6 × 11.8 km，用湖南那套 AUTO_FOCUS_DISTANCE_M 会太远看不清）
  if (isQatarTenant()) {
    const pts = (state.qaNetwork?.items || [])
      .map((s) => [Number(s.centroid_lat), Number(s.centroid_lon)])
      .filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b))

    if (!pts.length) return

    const lats = pts.map((p) => p[0])
    const lons = pts.map((p) => p[1])
    const lat0 = Math.min(...lats)
    const lat1 = Math.max(...lats)
    const lon0 = Math.min(...lons)
    const lon1 = Math.max(...lons)
    const spanM = mercatorDelta(lat0, lon0, lat1, lon1).length

    autoFocused = true
    actions.goToState((lat0 + lat1) / 2, (lon0 + lon1) / 2, 50, 0,
                      Math.max(1500, Math.min(9000, spanM * 1.15)))

    return
  }

  const view = densestBandCenter()

  if (!view) return

  autoFocused = true
  actions.goToState(view.lat, view.lon, 50, 0, AUTO_FOCUS_DISTANCE_M)
}

/** 3D 近景高度（米）：< 引擎 4000m 的 2D 阈值，看得清贴地色带与方点 */
const AUTO_FOCUS_DISTANCE_M = 2800

/**
 * 视点：**最长连续公里段 run 的中段**质心。
 * 拿不到公里段（例如没有实测评定的租户）时退回病害点中位数，保证镜头下有数据。
 */
const densestBandCenter = () => {
  const bands = (state.kmBands?.bands || [])
    .filter((b) => Number.isFinite(b.center_lat) && Number.isFinite(b.center_lon))
    .slice()
    .sort((a, b) => a.k_start - b.k_start)

  if (bands.length) {
    const runs = []

    for (const band of bands) {
      const last = runs[runs.length - 1]

      if (last && band.k_start - last[last.length - 1].k_start === 1) last.push(band)
      else runs.push([band])
    }

    runs.sort((a, b) => b.length - a.length)

    const run = runs[0]
    const mid = run[Math.floor(run.length / 2)]

    return {lat: mid.center_lat, lon: mid.center_lon, runLength: run.length}
  }

  const points = state.diseases.filter((item) => Number.isFinite(item.lat) && Number.isFinite(item.lon))

  if (!points.length) return null

  return {lat: points[Math.floor(points.length / 2)].lat,
          lon: points[Math.floor(points.length / 2)].lon, runLength: 0}
}

/** 飞向某个经纬度（底部桩号曲线点选 → 地图飞行，用接口返回的 lat/lon） */
export const flyTo = (lat, lon, options = {}) => {
  const actions = getGlobeActions()

  if (!actions) return false

  actions.goToState(lat, lon, options.pitch ?? 45, options.yaw ?? 0, options.distance ?? 2000)

  return true
}

// ---------------------------------------------------------------------------
// 数据字段多语言（2026-09-20 新增）
//
// 口径：
//   · 词典的**唯一权威**在后端（`app/services/i18n_dict.py`，经 `GET /api/v1/cockpit/i18n` 下发），
//     前端只做"查表渲染"，不自己维护任何译名；
//   · 为什么不在每次请求上带 `lang` 让后端直接返回译名：切语言要**即时生效**，
//     而大屏的病害点是全量分页拉回来的（hneg 41 页 / 100 多秒），重新拉一遍不可接受。
//     所以这里一次性把三语词典取回来，切语言只换查表结果——零请求、零等待。
//     （后端 `?lang=` 仍然可用且被接口级用例覆盖，是给其它 API 消费者的。）
//   · 查不到的**原样返回**（绝不臆造、绝不返回空串），与后端 `translate_name` 的兜底一致；
//     例如 hneg 里那批没解析出名字的雪花 ID 病名，三语下都还是那串数字 —— 便于排障。
// ---------------------------------------------------------------------------
export const loadI18n = () =>
  runLoad('i18nState', async () => {
    const data = await apiGet('/i18n')

    state.i18n = {
      codes: data.codes || {},
      names: data.names || {},
      levels: data.levels || {},
      labels: data.lang_labels || {},
      meta: data.meta || null,
    }

    return data
  })

const currentLang = () => (['zh', 'en', 'ar'].includes(locale.value) ? locale.value : 'zh')

/** 病害码 → 当前语言的名字（查不到返回空串，交给上层兜底） */
export const diseaseLabel = (code) => {
  const entry = state.i18n.codes[String(code ?? '')]

  return entry ? (entry[currentLang()] || entry.zh || '') : ''
}

/**
 * 显示用病害名：**优先按 disease_code 查表**（码比字面量稳），
 * 没有再按中文字面查 `names`，两边都没有就原样返回后端给的名字。
 * 入参可以是点位对象，也可以是纯字符串（历史字面量）。
 */
export const diseaseNameOf = (item) => {
  const raw = typeof item === 'string' ? item : String(item?.disease_name ?? '')

  if (item && typeof item !== 'string') {
    const byCode = item.disease_code ? diseaseLabel(item.disease_code) : ''

    if (byCode) return byCode
  }

  const entry = state.i18n.names[raw]

  return entry ? (entry[currentLang()] || entry.zh || raw) : raw
}

/** 严重等级三语（后端 levels：轻/中/重 ↔ Light/Medium/Severe ↔ خفيف/متوسط/شديد） */
export const levelNameOf = (level) => {
  const entry = state.i18n.levels[String(level ?? '')]

  return entry ? (entry[currentLang()] || entry.zh || '') : ''
}

// ---------------------------------------------------------------------------
// 沿桩号轨迹巡游（2026-09-20 新增）
//
// 用户要的形态：不是"把路段照片堆成一排"，而是**沿道路按里程走一遍** ——
// 翻一张图 → 地图飞到该病害点并高亮；同时地图上画出这条巡游线，能看出"走到哪了"。
//
// 排序口径：**按桩号（里程）升序**，不是按时间。
//   `stake_m` 一律取后端 `/cockpit/stake-curve` 节点里的权威里程（`pavement_quality.stake_mileage`
//   算出来的），前端**不再自己解析桩号字符串** —— 免得出现第二套桩号口径。
//   节点里查不到的桩号（例如该桩号当天没有病害）退化为"排到末尾"，并在返回值里标记出来。
// ---------------------------------------------------------------------------

/**
 * 轨迹线宽度（米）：9 → 4.5。
 * 巡游线的 lift 是 6、比路网色带（lift 4）**高**，也就是画在色带之上 ——
 * 原来 9 m 比色带（现 6 m）还宽，等于把评定色带刷掉了。改细到 4.5 m，
 * 语义回到它本来的定位：一条"走向参考线"，不抢评定结果。
 */
const TOUR_LINE_WIDTH_M = 4.5
/** 巡游线颜色（低饱和青）：刻意避开 PCI 三档的绿/琥珀/红，一眼能看出这不是评定结果 */
const TOUR_LINE_COLOR = [0.22, 0.72, 0.82]
/** 巡游线不透明度：变细后略提一点，保证在路面/色带上仍看得见（0.55 → 0.60） */
const TOUR_LINE_ALPHA = 0.60
/**
 * 当前帧游标尺寸（米）：150 → 80。
 * 巡游是 2D 俯视（pitch 89.99、distance 2600）—— 150 m 在屏幕上约 74 px，
 * 是病害点（≈1~2 px）的 50 倍上下，"游标"看起来像一整块色斑；80 m ≈ 40 px，
 * 仍然是镜头中心最醒目的标记（翻帧会飞到该点，位置本来就靠镜头中心找，不靠尺寸）。
 */
const TOUR_CURSOR_M = 80
/** 游标颜色：荧光黄 → 琥珀白（做成中性的"聚光灯"，不作为第四个彩色标记抢评定色阶的注意力） */
const TOUR_CURSOR_COLOR = [0.98, 0.86, 0.42]
/** 游标不透明度（单要素，无性能顾虑） */
const TOUR_CURSOR_ALPHA = 0.85

/** 桩号 → 里程 的权威查表（来自 stake-curve 节点） */
const stakeMileageIndex = () => {
  const index = new Map()

  for (const node of state.stakeAll?.points || []) {
    if (!Number.isFinite(node.stake_m)) continue

    index.set(`${node.segment_id}|${node.stake}`, node.stake_m)
  }

  return index
}

/**
 * 生成"沿桩号巡游"的帧序列（按里程升序）。
 * 数据源 = 路段详情接口给的 images[]（含 lat/lon/stake/时间/病害名/等级/图片）。
 */
export const buildTourFrames = (segmentId = state.segmentId) => {
  const images = state.segmentDetail?.images || []

  if (!segmentId || images.length === 0) return []

  const index = stakeMileageIndex()
  const rows = images.map((item, sourceIndex) => {
    const key = `${segmentId}|${item.stake}`
    // 后端已经给了权威 stake_m（/cockpit/segment 的 images[] 自 2026-09-20 起带它）；
    // 老数据没有时再退回桩号节点表查一次。两者都不在 → 排到末尾并标记。
    const stakeM = Number.isFinite(item.stake_m)
      ? item.stake_m
      : (index.has(key) ? index.get(key) : null)

    return {...item, sourceIndex, stake_m: stakeM}
  })

  rows.sort((a, b) => {
    if (a.stake_m === null && b.stake_m === null) return a.sourceIndex - b.sourceIndex
    if (a.stake_m === null) return 1
    if (b.stake_m === null) return -1

    return a.stake_m - b.stake_m
  })

  return rows.map((row, i) => ({...row, tourIndex: i + 1, tourTotal: rows.length}))
}

/** 当前巡游帧（地图高亮 + 弹框轮播共用这一份状态） */
export const tourFrame = () =>
  state.tour.frames[state.tour.active] || null

/**
 * 切到巡游的第 index 帧：更新状态 → 地图飞行到该点 → 重推叠加层（游标跟着走）。
 * 地图飞行用 2D 俯视（pitch 89.99）：巡游是"沿路看"，俯视才看得清走到哪。
 */
export const setTourFrame = (index, options = {}) => {
  const total = state.tour.frames.length

  if (total === 0) return null

  const next = ((Number(index) || 0) % total + total) % total
  const frame = state.tour.frames[next]

  state.tour.active = next

  if (frame && Number.isFinite(frame.latitude) && Number.isFinite(frame.longitude) && options.fly !== false) {
    flyTo(frame.latitude, frame.longitude, {
      pitch: options.pitch ?? 89.99,
      distance: options.distance ?? 2600,
    })
  }

  syncOverlay()

  return frame
}

/** 开始一次巡游（打开路段详情时调用）：按里程排序、回到第一帧 */
export const startTour = (segmentId = state.segmentId) => {
  state.tour = {segmentId, frames: buildTourFrames(segmentId), active: 0}

  const first = state.tour.frames[0]

  if (first && Number.isFinite(first.latitude) && Number.isFinite(first.longitude)) {
    flyTo(first.latitude, first.longitude, {pitch: 89.99, distance: 2600})
  }

  syncOverlay()

  return state.tour.frames
}

/** 结束巡游（关闭弹框 / 取消选中） */
export const stopTour = () => {
  const had = state.tour.frames.length > 0

  state.tour = {segmentId: '', frames: [], active: 0}

  if (had) syncOverlay()

  return had
}

/**
 * 巡游线：该路段按里程排序的相邻节点连成的细带（贴地、青色半透明）。
 *
 * ★ 2026-09-22：改走 `buildRibbonQuads`（与两条路网色带同一套几何口径）：
 *   · 节点太近（< `HEAT_MIN_QUAD_M` = 6 m）的那一段照旧不铺（`minEdgeM`），
 *     因此"断口两侧"的实例会被识别成**自由端**（不外扩、不内缩相接），不会被拉伸跨过缺口；
 *   · 端口节点与路网色带同样用墨卡托精确中心 ⇒ 巡游线各段的端点与前一段精确重合，
 *     引擎判为接缝 → 方端硬切（不出现圆头缺口），整条线看起来是连续的一条走向参考线。
 */
const buildTourLine = () => {
  const segmentId = state.tour.segmentId

  if (!segmentId) return []

  const nodes = (state.stakeAll?.points || [])
    .filter((node) => node.segment_id === segmentId
      && Number.isFinite(node.lat) && Number.isFinite(node.lon))
    .sort((a, b) => (Number(a.stake_m) || 0) - (Number(b.stake_m) || 0))

  if (nodes.length < 2) return []

  const quads = buildRibbonQuads({
    vertices: nodes.map((node) => ({lat: node.lat, lon: node.lon})),
    widthOf: () => TOUR_LINE_WIDTH_M,
    minEdgeM: HEAT_MIN_QUAD_M,
    // 巡游线是"陪衬图层"：端点不做内缩（它的两端本来就落在真实桩号上，且不参与拾取）
    freeEndTrimM: 0,
  })

  return quads.map((quad) => ({
    lat: quad.lat,
    lon: quad.lon,
    sizeX: quad.sizeX,
    sizeY: 0,
    sizeZ: quad.sizeZ,
    yaw: quad.yaw,
    color: TOUR_LINE_COLOR,
    alpha: TOUR_LINE_ALPHA,
    // 贴地：6 → 0.4（第七轮，与色带/病害点同一贴地口径）
    lift: OVERLAY_POINT_LIFT_M,
    featureId: `tour-line:${segmentId}`,
    shape: 'band',
    // ★绘制层级 2：巡游线是"覆盖在路网上面的高亮线"，必须画在路网色带之上
    drawLayer: 2,
  }))
}

/** 巡游游标：当前帧所在位置的一个亮色方框（跟着轮播走） */
const buildTourCursor = () => {
  const frame = tourFrame()

  if (!frame || !Number.isFinite(frame.latitude) || !Number.isFinite(frame.longitude)) return []

  return [{
    lat: frame.latitude,
    lon: frame.longitude,
    sizeX: TOUR_CURSOR_M,
    sizeY: 0,
    sizeZ: TOUR_CURSOR_M,
    yaw: 0,
    color: TOUR_CURSOR_COLOR,
    alpha: TOUR_CURSOR_ALPHA,
    // 贴地：8 → 0.4（第七轮）
    lift: OVERLAY_POINT_LIFT_M,
    featureId: `tour-cursor:${frame.risk_id}`,
    // 游标是"当前位置"的圆点（圆点形状由引擎 SDF 画）；它不是"选中态"，所以不打脉冲
    shape: 'dot',
    // ★绘制层级 2：游标是最上层的前台元素
    drawLayer: 2,
  }]
}

// ---------------------------------------------------------------------------
// 加载动作
// ---------------------------------------------------------------------------
/** 当前生效的路线名（未选中时回落到默认路线 G55）——所有"按路"的接口都用它 */
const activeRoadName = () => state.segmentId || DEFAULT_ROAD_NAME

/**
 * 顶部总览（★ 收敛到当前路线）。
 * 后端 `road_name` 非空时只算这一条路：hneg 全租户 8 万点点位要 ~50s，
 * 单条路（G55 2,930 点）只要 1~2s —— 这是大屏首屏能秒开的关键。
 */
export const loadOverview = () =>
  runLoad('overviewState', async () => {
    const data = await apiGet('/overview', {road_name: activeRoadName()})

    state.overview = data

    return data
  })

/** 路段列表（只列当前路线，点行可切换选中路段） */
export const loadSegments = () =>
  runLoad('segmentsState', async () => {
    const data = await apiGet('/segments', {road_name: activeRoadName()})

    state.segments = data.segments || []

    return data
  })

/**
 * 2D 路网层数据：**公里段 + 实测 PCI/PQI/RQI**（后端 `/cockpit/km-bands`）。
 *
 * 后端口径（前端不重算任何业务值）：
 *   · `pavement_quality` **最新评定月**内、按 (K_lo, K_hi) **方向去重**后的公里段
 *     （hneg G55：2026-06-01 / 261 行 → 132 段；`data_source='measured'`）；
 *   · 每段位置由**段内病害点质心**推出（段内无点按相邻段里程插值），
 *     并给出中心线进点/出点（字段 `start_lat`/`start_lon` 与 `end_lat`/`end_lon`）
 *     —— 相邻段共享端点，色带首尾相接。
 */
export const loadKmBands = (roadName = '', options = {}) =>
  runLoad('kmBandsState', async () => {
    const data = await apiGet('/km-bands', {road_name: roadName || activeRoadName()})

    state.kmBands = data

    if (options.syncOverlay !== false) await syncOverlay()

    return data
  })

/** 单公里段详情：实测 PCI/PQI/RQI（逐条上下行）+ 段内病害构成 + 段内病害点列表 */
export const loadKmBandDetail = (band) =>
  runLoad('kmBandDetailState', async () => {
    const data = await apiGet('/km-band', {road_name: activeRoadName(), band})

    state.kmBandDetail = data

    return data
  })

/**
 * 点**公里段色带** → 打开"段弹框"：选中该段（色带加亮）+ 拉该段的实测指标与病害构成。
 * 不动 `segmentId`（路还是那条路），只换 `kmBand`。
 */
export const selectKmBand = async (band, options = {}) => {
  if (!band) return null

  state.kmBand = band
  state.kmBandDetail = null
  state.modal = {type: 'band', id: band}
  state.viewMode = 'segment'
  // ★第八轮：点路网（公里段）= 用户动作 ⇒ 闪烁归属切到这一段（其它图层立即停止闪烁）
  state.pulseKind = 'segment'
  state.pulseId = String(band)

  await loadKmBandDetail(band)

  if (options.syncOverlay !== false) await syncOverlay()

  return state.kmBandDetail
}

/** 关闭段弹框（保留路线选中） */
export const closeKmBand = async () => {
  state.kmBand = ''
  state.kmBandDetail = null

  if (state.modal?.type === 'band') state.modal = null

  await syncOverlay()
}

/**
 * 病害落图数据（★ 全量：地图上要落**全部**符合筛选条件的病害点，不再只落前 2000 个）。
 *
 * 做法（**不改后端默认 limit，保持接口兼容**）：
 *   1. 先按 limit=2000 / offset=0 取第 1 页 → 从返回的 `total` 知道一共有多少；
 *   2. 其余分页按 offset=2000/4000/… 用**并发上限 4** 的池一次拿完（每页失败退避重试 2 次）；
 *   3. 按 offset 顺序拼回 → `state.diseases`（去重口径见上面 mergePages 的说明）；
 *   4. 统计写进 `state.diseaseFetch`（验收脚本直接打印：分段请求数 / 总点数 / 耗时）。
 *
 * 计数口径：
 *   · `total`     = 后端 `total`（符合条件的总数）
 *   · `points`    = 前端实际拿到并交给地图落图的点数（正常 == total）
 *   · `markers`   = 真正推进引擎的 marker 数（`syncOverlay` 之后读 `state.overlay.markers`）
 *   · `duplicateIds` = 源数据里本身就重复的 risk_id 个数（只提示，不丢点）
 */
export const loadDiseases = () =>
  runLoad('diseasesState', async () => {
    const base = {status: state.diseaseStatus, limit: DISEASE_PAGE_LIMIT}

    if (state.segmentId) base.segment_id = state.segmentId

    const startedAt = performance.now()
    const stats = {
      startedAt,
      ms: 0,
      batches: 0,
      requests: 0,
      retries: 0,
      failed: 0,
      total: 0,
      points: 0,
      duplicateIds: 0,
      droppedOverlap: 0,
      overlapped: false,
      maxPoints: DISEASE_MAX_POINTS,
      truncated: false,
      concurrency: DISEASE_FETCH_CONCURRENCY,
      pageLimit: DISEASE_PAGE_LIMIT,
      offsets: [],
      errors: [],
      segmentId: state.segmentId || '',
      status: state.diseaseStatus,
    }

    const first = await apiGetRetry('/diseases', {...base, offset: 0}, stats)
    const total = Number(first.total) || 0
    const target = Math.min(total, DISEASE_MAX_POINTS)

    stats.total = total
    stats.truncated = total > target
    stats.offsets = [0]

    // 其余分页
    const offsets = []

    for (let offset = DISEASE_PAGE_LIMIT; offset < target; offset += DISEASE_PAGE_LIMIT) offsets.push(offset)

    // 单页失败不能让整屏落图失败：失败的页记进 errors，能拿多少落多少（并在卡片上如实显示）
    const fetchPages = (list) =>
      mapLimit(list, DISEASE_FETCH_CONCURRENCY, async (offset) => {
        try {
          return await apiGetRetry('/diseases', {...base, offset}, stats)
        } catch {
          return null
        }
      })

    const rest = await fetchPages(offsets)
    let pages = [first, ...rest]

    stats.batches = offsets.length + 1
    stats.offsets = [0, ...offsets]

    // 有页失败了（返回 null）→ 只把那几页补一次，别整轮重来
    if (pages.some((page) => page === null)) {
      const missing = stats.offsets.filter((_, index) => pages[index] === null)

      const repaired = await fetchPages(missing)

      let cursor = 0

      pages = pages.map((page) => (page === null ? repaired[cursor++] : page))
      stats.repairedOffsets = missing
    }

    const {points, duplicateIds, droppedOverlap, overlapped} = mergePages(pages, total)

    stats.duplicateIds = duplicateIds
    stats.droppedOverlap = droppedOverlap
    stats.overlapped = overlapped
    stats.points = points.length
    stats.ms = Math.round(performance.now() - startedAt)

    state.diseases = points
    state.diseasesTotal = total
    state.diseaseFetch = stats

    return {...first, total, returned: points.length, points, pages: stats.batches}
  })

export const loadDiseaseDetail = (riskId) =>
  runLoad('diseaseDetailState', async () => {
    const data = await apiGet('/disease', {risk_id: riskId})

    state.diseaseDetail = data

    return data
  })

export const loadSegmentDetail = (segmentId) =>
  runLoad('segmentDetailState', async () => {
    const data = await apiGet('/segment', {segment_id: segmentId})

    state.segmentDetail = data

    return data
  })

export const loadTrend = (segmentId) =>
  runLoad('trendState', async () => {
    const data = await apiGet('/segment/trend', {segment_id: segmentId, days: 365})

    state.trend = data

    return data
  })

export const loadPlans = (segmentId) =>
  runLoad('plansState', async () => {
    const [economic, performance] = await Promise.all([
      apiGet('/segment/plans', {segment_id: segmentId, plan_class: 'economic'}),
      apiGet('/segment/plans', {segment_id: segmentId, plan_class: 'performance'}),
    ])

    state.plans = {economic, performance}

    return state.plans
  })

export const loadSlice = (sliceId) =>
  runLoad('sliceState', async () => {
    if (!sliceId) {
      state.sliceDetail = null

      return null
    }

    const data = await apiGet('/slice', {slice_id: sliceId, horizon_months: 36})

    state.sliceDetail = data

    return data
  })

export const loadPrediction = (riskId) =>
  runLoad('predictionState', async () => {
    if (!riskId) {
      state.prediction = null

      return null
    }

    // payload 很大（每条曲线内嵌整份 assumptions），只在切换选中病害时请求
    const data = await apiGet('/disease/prediction', {risk_id: riskId, months: 12})

    state.prediction = data

    return data
  })

export const loadStakeCurve = () =>
  runLoad('stakeState', async () => {
    const params = {segment_id: activeRoadName()}
    const data = await apiGet('/stake-curve', params)

    state.stakeCurve = data

    return data
  })

/**
 * 桩号节点表（巡游排序的兜底查表 + 历史"覆盖范围"用途）。
 * ★ hneg 全租户 8 万点要 10~50s —— 现在按**当前路线**取（G55 110 个节点，0.5s 内），
 *   地图色带也已经改成公里段实测 PCI，不再依赖全租户节点。
 */
const loadStakeAll = async () => {
  try {
    state.stakeAll = await apiGet('/stake-curve', {segment_id: activeRoadName()})
  } catch (error) {
    state.stakeAll = null
  }
}

export const loadHeat = () =>
  runLoad('heatState', async () => {
    const data = await apiGet('/heat', {road_name: activeRoadName()})

    state.heat = data

    return data
  })

/**
 * 成因分析：先取**已有结果**（秒回），没有再调 /cause/analyze（真实 LLM，约 19s）。
 *
 * 口径（第 2 条起支持两种）：
 *   · 传了 `riskId` → **单点口径**：分析单元 = 该条病害 + 其所属桩号区段（作为上下文），
 *     后端落库 id 形如 `道路|桩号|risk:<risk_id>`，与区段级结果互不覆盖；
 *   · 只选中路段（没有 riskId）→ 仍按**区段口径**（分析单元 = 道路 | 桩号区段）。
 */
/** 上一次成功分析的分析单元 key（含 riskId，两种口径互不串用），用于避免重复调 LLM */
let lastCauseKey = ''

export const loadCause = (segmentId, riskId = '') =>
  runLoad('causeState', async () => {
    if (!segmentId && !riskId) {
      state.cause = null

      return null
    }

    const unitKey = riskId ? `${segmentId || '-'}|risk:${riskId}` : segmentId

    if (unitKey === lastCauseKey && state.cause) {
      return state.cause
    }

    lastCauseKey = unitKey

    // 取已有结果：单点口径用 risk_id 让后端按唯一口径拼 id（前端不重复实现 id 形式）
    const cachedQuery = riskId ? {segment_id: segmentId || '', risk_id: riskId} : {segment_id: segmentId}
    const cached = await apiGet('/cause/result', cachedQuery).catch(() => null)

    if (cached) {
      state.cause = {source: 'result', data: cached, riskId}

      return state.cause
    }

    const url = `${API_BASE}/cause/analyze`
    const entry = {seq: ++requestSeq.value, method: 'POST', url, status: null, ms: null, summary: '', error: ''}
    const startedAt = performance.now()

    state.requestLog.push(entry)

    const response = await fetch(url, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      // risk_id 非空 → 后端走"单条病害（含所属区段上下文）"口径；空则仍是区段口径
      body: JSON.stringify({
        tenant_code: state.tenant,
        segment_id: segmentId || '',
        risk_id: riskId || '',
        provider: 'deepseek',
        save: true,
      }),
    })

    entry.status = response.status
    entry.ms = Math.round(performance.now() - startedAt)

    if (!response.ok) {
      entry.error = `HTTP ${response.status}`

      throw new Error(`HTTP ${response.status}（/cause/analyze）`)
    }

    const payload = await response.json()

    entry.summary = `${riskId ? 'risk=' + riskId : 'segment='}${payload.segment_id} hyps=${(payload.payload?.cause_hypotheses || []).length} radar=${(payload.payload?.visualization?.radar?.indicator || []).length} bars=${(payload.payload?.visualization?.confidence_bars?.series || []).length}`
    state.cause = {source: 'analyze', data: {segment_id: payload.segment_id, payload: payload.payload}, riskId}

    return state.cause
  })

// ---------------------------------------------------------------------------
// 选中
// ---------------------------------------------------------------------------
export const selectSegment = async (segmentId, options = {}) => {
  state.viewMode = 'segment'
  state.modal = {type: 'segment', id: segmentId}
  state.segmentId = segmentId
  state.kmBand = ''
  state.kmBandDetail = null
  state.riskId = ''
  state.diseaseDetail = null
  state.prediction = null
  state.cause = null
  state.sliceId = ''
  state.sliceDetail = null

  // ★ 先只等「落图 + 路段详情」三件事：详情一到就能起巡游、开弹框、落叠加层。
  //   其余卡片数据（趋势 / 百米桩方案 196KB / 总览 / 热力）在后台补齐 ——
  //   改造前把它们全塞进同一个 Promise.all，弹框要等 196KB 的方案接口才出得来
  //   （实测 G55 上要 4s+，脚本与用户都会以为"没反应"）。
  await Promise.all([loadDiseases(), loadSegmentDetail(segmentId), loadStakeCurve(),
                     loadKmBands(segmentId, {syncOverlay: false})])

  // 沿桩号轨迹巡游：详情拿到 images[] 后按里程排好序（弹框轮播与地图游标共用）
  startTour(segmentId)

  await syncOverlay()

  // 慢路径：卡片数据后台补齐（失败不抛，卡片自己显示错误态）
  Promise.allSettled([loadTrend(segmentId), loadPlans(segmentId), loadOverview(), loadHeat()])

  if (options.fly !== false) {
    const detail = state.segmentDetail

    // 选中路段后把镜头拉到该路段附近。★ 保持 3D 近景（见 maybeAutoFocus）：只在
    // 巡游帧为空（没有照片序列）时才做兜底定位，且用 3D 倾角而不是 89.99 的俯视。
    if (state.tour.frames.length === 0 && detail?.centroid) {
      flyTo(detail.centroid.lat, detail.centroid.lon, {pitch: 50, distance: 2800})
    }
  }
}

export const selectDisease = async (riskId, options = {}) => {
  const item = state.diseases.find((disease) => disease.risk_id === riskId)

  state.viewMode = 'disease'
  state.modal = {type: 'disease', id: riskId}
  state.riskId = riskId
  state.diseaseDetail = null
  state.prediction = null
  state.cause = null
  // ★第八轮：点病害 = 用户动作 ⇒ 闪烁归属切到这一条病害（路网/设施的点立即停止闪烁）
  state.pulseKind = riskId ? 'disease' : ''
  state.pulseId = riskId ? String(riskId) : ''

  const tasks = [loadDiseaseDetail(riskId), loadPrediction(riskId)]

  // 成因分析口径 = **该条病害**（含其所属「道路|桩号」区段作为上下文）；
  // 桩号拿不到时退回区段口径（loadCause 只传 segmentId，不带 riskId）
  const causeSegmentId = item ? `${item.segment_id}|${item.stake}` : ''

  if (riskId) {
    tasks.push(loadCause(causeSegmentId, riskId))
  } else if (causeSegmentId) {
    tasks.push(loadCause(causeSegmentId))
  }

  await Promise.all(tasks)

  if (options.syncOverlay !== false) await syncOverlay()
}

/**
 * ★ 只改"地图上哪个病害点是选中态"的轻量入口（2026-09-22 新增，给**卡塔尔**路径用）。
 *
 * 背景：`state.riskId` 是叠加层表达"选中病害"的**唯一**开关（`buildDiseasePoints` 给它打
 * `emphasis: 'pulse'` + alpha 1 + 提亮）；而卡塔尔演示自己维护了 `activeDefectRiskId`
 * （见 `components/qatardemo/useQatarDemo.js`），并没有写回 `state.riskId` —— 于是卡塔尔路径下
 * **病害点的选中脉冲不会亮**。这里给 UI 一个只动叠加层、不触发弹框/接口的补丁入口：
 *   UI 点病害行时调 `highlightDisease(riskId)`，取消时调 `highlightDisease('')`。
 * 湖南路径不要用它（那里有 `selectDisease`，会连带拉详情/预测/成因）。
 */
export const highlightDisease = async (riskId) => {
  state.riskId = riskId ? String(riskId) : ''

  await syncOverlay()

  return state.riskId
}

/**
 * ★ 第七轮：**只改"地图上哪个设施/特殊设施点是选中态"**的轻量入口（与 `highlightDisease` 同型）。
 *
 * 为什么需要：`st.selectedDevice`（`useQatarDemo`）是设施选中的唯一真相，但它在另一个模块的
 * 私有 store 里，叠加层的构建函数（本文件 + `useQatarLayers`）读不到。这里只做一件事：
 * 把那个值**投影**成 `state.qaDevice`，让叠加层能给命中的那一个点打上统一选中样式
 * （提亮 + α=1 + `emphasis: 'pulse'`）。写入者是 `useQatarDemo` 对 `st.selectedDevice` 的桥接，
 * 没有第二个写入者 ⇒ 不会出现两份"选中"。
 *
 * ⚠️ 3D 设施模型通道（`setGlobeFacilities`）**没有逐实例强调能力**（引擎侧模型要素只有
 *   模型名/朝向/缩放/抬升，没有 `emphasis`/颜色通道），所以设施"选中反馈"在 3D 模型上
 *   表现为**相机飞过去**（既有 `selectDevice` 已经做了），叠加层侧由 `special:` / `facility:`
 *   圆点承担。这是本轮不动引擎的前提下的口径，已在交付说明里单列。
 */
export const highlightDevice = async (deviceCode) => {
  state.qaDevice = deviceCode ? String(deviceCode) : ''

  await syncOverlay()

  return state.qaDevice
}

/** ★ 第七轮：**只改"地图上哪个巡检点是选中态"**的轻量入口（巡检点的 UI 真相是 `st.manualRow`） */
export const highlightManual = async (objectId) => {
  state.qaManual = objectId ? String(objectId) : ''

  await syncOverlay()

  return state.qaManual
}

/**
 * ★第八轮：设置**唯一**的"闪烁"归属（见 `state.pulseKind` 的注释）。
 *
 * 只被**用户的点选动作**调用（点病害行/点地图病害点、点路网、点设施、点巡检点）。
 * 传空 id 或不传 = 清空（谁都不闪）。
 *
 * @param {'segment'|'disease'|'device'|'manual'|''} kind
 * @param {string} id
 */
export const setPulseOwner = async (kind, id) => {
  const nextKind = kind ? String(kind) : ''
  const nextId = id ? String(id) : ''

  if (state.pulseKind === nextKind && state.pulseId === nextId) {
    return {kind: nextKind, id: nextId}
  }

  state.pulseKind = nextKind
  state.pulseId = nextId

  await syncOverlay()

  return {kind: nextKind, id: nextId}
}

/** 某个要素是不是当前"该闪"的那一个（各 builder 统一用这个判据，避免各处各写一套） */
export const isPulseOwner = (kind, id) =>
  state.pulseKind === kind && String(state.pulseId) === String(id ?? '')

/** 打开 / 关闭弹框（弹框状态放在 store 里，地图拾取与列表点行共用一套） */
export const openModal = (type, id) => {
  state.modal = {type, id}

  // ★第八轮：开弹框 = 用户点选动作 ⇒ 顺手把"闪烁归属"切到这个要素上。
  // 关弹框（closeModal）**不清**它 —— 业务要求"关掉弹窗保持闪烁"。
  if (type === 'segment' || type === 'band') {
    state.pulseKind = 'segment'
    state.pulseId = String(id ?? '')
  } else if (type === 'disease') {
    state.pulseKind = 'disease'
    state.pulseId = String(id ?? '')
  } else if (type === 'facility') {
    state.pulseKind = 'device'
    state.pulseId = String(id ?? '')
  } else if (type === 'manual') {
    state.pulseKind = 'manual'
    state.pulseId = String(id ?? '')
  }

  // 打开路段详情就直接进入巡游态（帧序列已经由 selectSegment 备好）
  if (type === 'segment' && state.tour.segmentId !== id) startTour(id)
}

export const closeModal = () => {
  state.modal = null
  // 关掉路段弹框就结束巡游：地图上的巡游线与游标一并撤掉（否则会一直留在图上）
  if (state.tour.frames.length) stopTour()

  // 关掉公里段弹框：撤掉该段的加亮（数据层继续留着）
  if (state.kmBand) {
    state.kmBand = ''
    state.kmBandDetail = null
    syncOverlay()
  }
}

/** 取消选中（点地图空白时）：**保留当前路线**，只清掉病害/公里段选中 */
export const clearSelection = async () => {
  state.riskId = ''
  state.diseaseDetail = null
  state.prediction = null
  state.cause = null
  state.sliceId = ''
  state.sliceDetail = null
  state.modal = null
  // 公里段的选中也一起清（点空白色带加亮要跟着退）
  state.kmBand = ''
  state.kmBandDetail = null
  // 不再把 segmentId 清空：大屏现在是"选定一条路看两层数据"，
  // 点空白等于"取消选中要素"，不等于"退出这条路线"（否则地图会立刻退回全租户落图）。
  state.tour = {...state.tour, frames: [], active: 0}

  await syncOverlay()
}

/** 彻底拆除（切租户 / 离开大屏时）：叠加层必须清空 */
export const resetCockpit = async () => {
  clearOverlayRetry()
  overlayRetryCount = 0
  state.overlay = {
    ok: null, markers: 0, ribbons: 0, byPrefix: countByFeaturePrefix([]), skipped: '',
    contract: summarizeContract([]),
    sample: {heat: [], disease: [], facility: []},
  }
  // 巡游状态也要一起清，否则切租户后还留着上一个租户的帧序列
  state.tour = {segmentId: '', frames: [], active: 0}
  state.kmBands = null
  state.kmBand = ''
  state.kmBandDetail = null
  overlayPushedOnce = false
  autoFocused = false
  await clearGlobeOverlay()
}

export const selectSlice = (sliceId) => {
  state.sliceId = sliceId

  return loadSlice(sliceId)
}

// ---------------------------------------------------------------------------
// 首屏
//
// ★ 2026-09-20 改成「快路径先落图、慢路径后台补齐」：
//   改造前是串行 `overview → heat → stakeAll → diseases → overlay`，
//   而 hneg 是 8 万点租户，`/overview` 与 `/heat` 在**全租户**口径下各要 ~50s
//   （`load_points` 要把 8 万个点逐个规范化），于是叠加层要 100 秒以后才落图。
//   现在：
//     快路径（~3s）= i18n + 公里段（实测 PCI）+ 当前路线病害点 + 桩号曲线 → **立刻落图**；
//     慢路径      = 顶部总览 / 路段列表 / 路段级热力 / 全租户桩号点位，后台补齐，不挡地图。
// ---------------------------------------------------------------------------
export const bootstrapCockpit = async () => {
  // 卡塔尔租户：走真实路网（qa_road_segment），默认路线取**病害最多**的那条路；
  // 其余租户用 G55（有公里级实测评定 + 2,930 个病害点）。
  // 卡塔尔没有 G55，若沿用会整屏空数据。
  if (isQatarTenant()) {
    await Promise.all([loadI18n(), loadQaNetwork({syncOverlay: false})])

    // ★ 千万不要把 `state.segmentId` 设成卡塔尔路名。
    //   原因：cockpit 的**路段 id 是它自己的分段口径**（形如 `Al Kassarat`，带空格），
    //   而真实路名是 `AL_Kassarat`（下划线）。设进去会让
    //   `/cockpit/diseases?segment_id=AL_Kassarat` 与 `/cockpit/overview?road_name=AL_Kassarat`
    //   按一个不存在的路段过滤 —— 实测后果是**地图上 0 个病害点、指标卡全是 0**。
    //   卡塔尔大屏展示的是整个路网，因此这里保持 segmentId 为空（不过滤），
    //   路线信息放在 `state.qaSegment` 供卡塔尔专用逻辑用。
    state.qaSegment = pickQatarRoad()
    // 桩号曲线对卡塔尔必须**本地从病害点聚合**：
    //   `/cockpit/stake-curve` 要 `segment_id`，而卡塔尔不能用 cockpit 的路段 id（见上），
    //   且 `activeRoadName()` 会回落到 G55 → 曲线恒为空（实测「暂无桩号曲线数据」）。
    //   需求文档第 11 行要求"底部按桩号分布的病害曲线面积图，点击曲线点联动 GIS"，
    //   所以这里按「道路 + 百米桩」聚合 563 个真实病害点，点上带的 lat/lon 直接供点击飞行用。
    await loadDiseases()
    buildQatarStakeCurve()
    await syncOverlay()
    // 指标卡走 `/qa/road-condition`（`/cockpit/overview` 对 qa-demo 的 avg_pci 恒为 null）
    Promise.allSettled([loadQaRoadCondition(), loadOverview(), loadSegments(), loadHeat()])

    return
  }

  // 默认路线：G55（有公里级实测评定 + 2,930 个病害点）
  if (!state.segmentId) state.segmentId = DEFAULT_ROAD_NAME

  await Promise.all([loadI18n(), loadKmBands()])
  await Promise.all([loadDiseases(), loadStakeCurve(), loadStakeAll()])
  await syncOverlay()

  // 慢路径：卡片数据后台补齐（失败不抛，卡片自己显示错误态）
  Promise.allSettled([loadOverview(), loadSegments(), loadHeat()])

  // 该租户没有默认路线（G55）时回落到它的第一条路 —— 否则会整屏空数据
  ensureRoadAvailable()
}

/** 卡塔尔默认路线：病害最多的那条路（由真实数据决定，不写死） */
const pickQatarRoad = () => {
  const roads = state.qaNetwork?.roads || []

  if (!roads.length) return ''

  return roads.slice().sort((a, b) => (b.defect_count || 0) - (a.defect_count || 0))[0]?.road_name || ''
}

/**
 * 卡塔尔桩号曲线：按「道路 + 百米桩」聚合真实病害点，产出与
 * `/cockpit/stake-curve` **同形状**的 `{points, max_count}`，交给既有的
 * `StakeChartCard.vue` 直接渲染（含点击某点 → `flyTo(lat, lon)` 联动地图）。
 *
 * 为什么本地聚合而不用接口：见 `bootstrapCockpit` 卡塔尔分支的注释 ——
 * `/cockpit/stake-curve` 依赖 cockpit 自己的路段 id，卡塔尔没有对应口径。
 * 分组键带 `segment_id`（阿拉伯语路名）：8 条路各自独立桩号，只按桩号聚合会串路。
 */
const QA_STAKE_BUCKET_M = 100

const buildQatarStakeCurve = () => {
  const pts = state.diseases || []
  const KJ = /K(\d+)\+(\d+)/

  if (!pts.length) {
    state.stakeCurve = null

    return
  }

  const buckets = new Map()

  for (const d of pts) {
    const m = KJ.exec(String(d.stake || ''))

    if (!m) continue

    const chain = Number(m[1]) * 1000 + Number(m[2])
    const k = Math.floor(chain / QA_STAKE_BUCKET_M)
    const road = String(d.segment_id || '')
    const key = `${road}|${k}`
    const b = buckets.get(key) || {
      segment_id: road,
      stake: `K${k}`,                 // 百米桩标签（横轴刻度直接用）
      stake_m: k * QA_STAKE_BUCKET_M,
      count: 0, pending: 0, heavy: 0,
      lat: 0, lon: 0, n: 0, by_disease: {},
    }

    b.count += 1
    if (d.status !== 'repaired' && d.status !== 'verified') b.pending += 1
    if (Number(d.risk_level) >= 3) b.heavy += 1
    if (Number.isFinite(Number(d.lat)) && Number.isFinite(Number(d.lon))) {
      b.lat += Number(d.lat)
      b.lon += Number(d.lon)
      b.n += 1
    }
    b.by_disease[d.disease_code] = (b.by_disease[d.disease_code] || 0) + 1
    buckets.set(key, b)
  }

  const points = [...buckets.values()]
    .filter((b) => b.n > 0)
    .map((b) => ({...b, lat: b.lat / b.n, lon: b.lon / b.n}))
    .sort((a, b) => (a.segment_id < b.segment_id ? -1 : a.segment_id > b.segment_id ? 1 : a.stake_m - b.stake_m))

  state.stakeCurve = {
    tenant_code: state.tenant,
    segment_id: '',
    points,
    max_count: Math.max(...points.map((p) => p.count), 1),
    total_points: points.length,
    source: 'qa_road_segment+diseases（本地按百米桩聚合）',
  }
  state.stakeAll = state.stakeCurve

  return state.stakeCurve
}

/**
 * 默认路线兜底：只有**当前路线确实没数据**时才去取该租户的路线清单并切过去。
 *
 * 为什么要"确实没数据才查"：hneg 的**全租户**路线清单要扫 8 万点（约 50s），
 * 而 G55 单路只要 1~2s。若每次都查，hneg 首屏会白等 50s；
 * 而 qa-demo 这类没有 G55 的租户（单路查询返回 0 点）才会走到这里，代价很小。
 */
const ensureRoadAvailable = async () => {
  const hasData = (state.diseases?.length || 0) > 0 || (state.kmBands?.count || 0) > 0

  if (hasData) return

  try {
    const list = await apiGet('/segments', {})
    const first = (list.segments || [])[0]

    if (first?.segment_id) {
      state.segmentId = first.segment_id
      await Promise.all([loadKmBands(first.segment_id, {syncOverlay: false}),
                         loadDiseases(), loadStakeCurve(), loadStakeAll()])
      await syncOverlay()
      await Promise.allSettled([loadOverview(), loadHeat()])
    }
  } catch (error) {
    /* 兜底失败不改主流程，卡片自己显示空/错误态 */
  }
}

// ---------------------------------------------------------------------------
// 租户切换（大屏顶栏下拉）
//
// 选项来源：GET /api/v1/auth/tenants（全部租户）
// ★ 但**只列出有数据的租户**——对每个租户用**最轻的** `/cockpit/diseases?limit=1`
//   探一次（返回体只有 1 个点，但带 `total`），`total > 0` 才进下拉。
//   为什么不用 /cockpit/overview 探测：hneg 的 overview 要 30s（全量算 PCI/PQI），
//   而 diseases?limit=1 只要 3s —— 探测必须挑最轻的接口，否则进大屏要先等半分钟。
// ---------------------------------------------------------------------------
/** 租户探测并发上限（30 个租户串行要 16s，6 路并发约 4s） */
const TENANT_PROBE_CONCURRENCY = 6

/** 直接打后端（不带 /cockpit 前缀，用于 /auth/tenants） */
const apiGetRaw = async (path) => {
  const url = `${API_BASE}${path}`
  const seq = ++requestSeq.value
  const startedAt = performance.now()
  const entry = {seq, method: 'GET', url, status: null, ms: null, summary: '', error: ''}

  state.requestLog.push(entry)

  try {
    const response = await fetch(url)

    entry.status = response.status
    entry.ms = Math.round(performance.now() - startedAt)

    if (!response.ok) throw new Error(`HTTP ${response.status}（${path}）`)

    const data = await response.json()

    entry.summary = `tenants=${Array.isArray(data) ? data.length : '?'}`

    return data
  } catch (error) {
    entry.error = entry.error || String(error?.message || error)

    throw error
  }
}

/** 探测单个租户的病害点总数（用最轻的接口）；失败返回 null（不静默成功，记进 errors） */
const probeTenantTotal = async (code) => {
  try {
    const data = await apiGet('/diseases', {tenant_code: code, limit: 1})

    return Number(data.total) || 0
  } catch {
    return null
  }
}

/** 加载租户选项（只含有数据的租户），并把当前租户校准到合法值 */
export const loadTenants = () =>
  runLoad('tenantsState', async () => {
    const list = await apiGetRaw('/auth/tenants')
    const codes = (Array.isArray(list) ? list : []).map((item) => String(item.code))
    const totals = await mapLimit(codes, TENANT_PROBE_CONCURRENCY, (code) => probeTenantTotal(code))

    const rows = []
    let probes = 0

    codes.forEach((code, index) => {
      const total = totals[index]

      if (total === null) return

      probes += 1
      if (total <= 0) return

      const meta = list[index] || {}

      rows.push({code, name: meta.name || '', id: meta.id ?? null, total})
    })

    // 有数据的租户按点数倒序（点多的排前面；当前租户永远置顶由界面处理）
    rows.sort((a, b) => b.total - a.total)
    state.tenants = rows
    state.tenantsState.loaded = true

    // 当前租户如果不在"有数据"名单里（换了库 / 数据被清），回落到默认租户
    const current = rows.find((item) => item.code === state.tenant)

    if (!current) {
      const fallback = rows.find((item) => item.code === TENANT_CODE) || rows[0]

      if (fallback && fallback.code !== state.tenant) {
        state.tenant = fallback.code
        writeStoredTenant(fallback.code)
      }
    }

    return {count: rows.length, probed: probes, tenants: rows, all: codes}
  })

/** 清空「租户相关」的全部选中与派生数据（切租户前必须做，否则会串数据） */
const resetTenantScopedState = () => {
  state.viewMode = 'disease'
  state.modal = null

  state.riskId = ''
  state.diseaseDetail = null
  state.diseaseDetailState = emptyList()

  state.segmentId = ''
  state.segmentDetail = null
  state.segmentDetailState = emptyList()

  state.sliceId = ''
  state.sliceDetail = null
  state.sliceState = emptyList()

  state.prediction = null
  state.predictionState = emptyList()

  state.trend = null
  state.trendState = emptyList()

  state.plans = {economic: null, performance: null}
  state.plansState = emptyList()

  // 成因分析缓存（模块级 lastCauseKey）必须一起清 —— 否则新租户会命中旧租户的
  // "已有结果"（/cause/result 会按新 tenant_code 查，但前端缓存短路会直接返回旧数据）
  state.cause = null
  state.causeState = emptyList()
  lastCauseKey = ''

  // 租户级数据先清空，界面立刻进空/加载态，避免旧租户数字挂在屏上造成误读
  state.overview = null
  state.segments = []
  state.diseases = []
  state.diseasesTotal = 0
  state.diseaseFetch = null
  state.heat = null
  state.stakeCurve = null
  state.stakeAll = null

  // 2D 路网层（公里段实测 PCI）也是租户相关数据
  state.kmBands = null
  state.kmBandsState = emptyList()
  state.kmBand = ''
  state.kmBandDetail = null
  state.kmBandDetailState = emptyList()
}

/**
 * 切换租户：整屏数据重载。
 *
 * 顺序（重要）：
 *   1. 改 state.tenant（后续所有 apiGet 自动带新 tenant_code）+ 写 localStorage；
 *   2. 清空选中（病害/路段/切片/弹框）与成因分析缓存；
 *   3. resetCockpit()：清空地图叠加层并把 autoFocused 复位 → 重载后相机重新定位到新租户路网；
 *   4. bootstrapCockpit()：overview / segments / heat / stake-curve / diseases(全量分页) / syncOverlay。
 *
 * @param {string} code 租户 code
 */
export const switchTenant = async (code) => {
  const next = String(code || '')

  if (!next || next === state.tenant) return false

  state.tenantSwitching = true
  state.tenant = next
  writeStoredTenant(next)
  resetTenantScopedState()

  try {
    await resetCockpit()
    await bootstrapCockpit()
  } finally {
    state.tenantSwitching = false
  }

  return true
}

// ---- 派生数据（只做展示映射，不改变数值口径）----
const derived = {
  overviewLine: computed(() => {
    const item = state.overview

    if (!item) return null

    return [
      {key: 'metric.diseaseTotal', label: '病害总数', value: item.disease_total},
      {key: 'metric.pending', label: '未修复', value: item.pending_total},
      {key: 'metric.segments', label: '路段', value: item.segment_count},
      {key: 'metric.lengthKm', label: '总长 km', value: item.length_km},
      {key: 'metric.avgPci', label: '平均 PCI', value: item.avg_pci},
      {key: 'metric.avgPqi', label: '平均 PQI', value: item.avg_pqi},
    ]
  }),

  /**
   * 卡塔尔租户（qa-demo）的指标卡数据源 —— `/api/v1/qa/road-condition` 的 summary。
   *
   * 为什么不能沿用上面的 overviewLine：`/cockpit/overview` 的 `avg_pci` 走**公里段**口径，
   * 而该机制对 qa-demo 故意不生效（相对桩号），返回 `null` → 指标卡空。
   * 这里用卡塔尔自己的路况评估汇总（`grade_dist` / `avg_pci` / `avg_composite`），
   * 数值全部是**后端原值**，前端只做展示映射（等级名走词条，不硬编码中文）。
   */
  qaOverviewLine: computed(() => {
    const data = state.qaRoadCondition

    if (!data || !data.summary) return null

    const s = data.summary
    const dist = s.grade_dist || {}
    const grades = [
      {key: 'metric.grade.excellent', zh: '优'},
      {key: 'metric.grade.good', zh: '良'},
      {key: 'metric.grade.fair', zh: '中'},
      {key: 'metric.grade.poor', zh: '次'},
      {key: 'metric.grade.veryPoor', zh: '差'},
    ]

    return [
      {key: 'metric.segments', label: '路段', value: data.total},
      {key: 'metric.qaDefectTotal', label: '病害', value: s.defect_total},
      {key: 'metric.qaAvgPci', label: 'PCI', value: s.avg_pci},
      {key: 'metric.qaAvgComposite', label: '综合分', value: s.avg_composite},
      // 等级分布（后端 grade_dist 的键恒为中文，展示名走词条）
      ...grades.map((g) => ({key: g.key, label: g.zh, value: dist[g.zh]})),
    ]
  }),

  segmentRows: computed(() =>
    state.segments.map((item) => ({
      id: item.segment_id,
      road: item.road_name,
      org: item.org_name,
      length: `${item.length_km} km`,
      pending: item.pending_count,
      pci: item.pci,
      pqi: item.pqi,
      rqi: item.rqi,
      level: item.by_level,
      modelVersion: item.model_version,
      dataSource: item.data_source,
    }))
  ),

  /** 演化曲线的三组序列（不修复 / 经济型 / 性能型），点数与顺序一律来自后端 */
  evolutionCurves: computed(() => {
    const curves = state.prediction?.curves || []

    return curves.map((curve) => ({
      code: curve.plan_code,
      name: curve.plan_name,
      planClass: curve.plan_class,
      desc: curve.desc,
      points: curve.points || [],
      initial: curve.initial,
    }))
  }),
}

export const useCockpit = () => ({
  state,
  derived,
  // 加载
  bootstrapCockpit,
  loadOverview,
  loadSegments,
  loadKmBands,
  loadKmBandDetail,
  loadDiseases,
  loadDiseaseDetail,
  loadSegmentDetail,
  loadTrend,
  loadPlans,
  loadSlice,
  loadPrediction,
  loadStakeCurve,
  loadHeat,
  loadCause,
  // 租户
  loadTenants,
  switchTenant,
  // 选中
  selectSegment,
  selectDisease,
  selectKmBand,
  closeKmBand,
  clearSelection,
  // 只改叠加层选中态（卡塔尔路径的病害点脉冲入口，见 highlightDisease 注释）
  highlightDisease,
  // 第七轮：设施/特殊设施点、巡检点的叠加层选中态入口（同型轻量入口）
  highlightDevice,
  highlightManual,
  selectSlice,
  resetCockpit,
  openModal,
  closeModal,
  // 地图
  syncOverlay,
  flyTo,
  // 卡塔尔路况评估汇总（指标卡数据源）
  loadQaRoadCondition,
  // 数据字段多语言
  loadI18n,
  diseaseLabel,
  diseaseNameOf,
  levelNameOf,
  // 沿桩号轨迹巡游
  startTour,
  stopTour,
  setTourFrame,
  buildTourFrames,
  tourFrame,
})

export { state as cockpitState, derived as cockpitDerived }

// ---------------------------------------------------------------------------
// dev 专用自检句柄（生产构建里 import.meta.env.DEV === false，整段会被摇掉）。
//
// 为什么需要它：Vite 开发服务器对「被改动过」的模块会在 import 说明符上追加 `?t=时间戳`，
// 于是页面里 `import('/src/.../useCockpit.js')` 拿到的是**另一个模块实例**，
// 自动化脚本会读到一份空状态（踩过：接口留痕为空、segmentId 读成 ''）。
// 这里把「页面真正在用的那一个实例」挂到 window 上，验收脚本直接读它即可。
// ---------------------------------------------------------------------------
if (import.meta.env.DEV && typeof window !== 'undefined') {
  window.__cockpit = {
    state,
    derived,
    api: {
      bootstrapCockpit,
      selectSegment,
      selectDisease,
      selectKmBand,
      closeKmBand,
      clearSelection,
      highlightDisease,
      highlightDevice,
      highlightManual,
      selectSlice,
      syncOverlay,
      overlayRetryState,
      flyTo,
      loadDiseases,
      loadKmBands,
      loadKmBandDetail,
      loadStakeCurve,
      // 租户切换（验收脚本用同一份实例，避免读到另一个模块实例的空状态）
      loadTenants,
      switchTenant,
      loadDiseasesStats: () => state.diseaseFetch,
    },
    bridge: {
      setGlobeOverlay,
      clearGlobeOverlay,
      getGlobeOverlayState,
      getGlobeActions,
      getGlobeUI,
      pickGlobeOverlay,
    },
    // 叠加层要素的 featureId 命名空间与按前缀计数（验收脚本与既有回归脚本共用同一套口径）
    featurePrefix: FEATURE_PREFIX,
    countByFeaturePrefix,
  }
}
