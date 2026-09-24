/**
 * 卡塔尔演示大屏 · **地图图层开关**（第二轮新增）。
 *
 * ============================================================================
 * ★ 为什么是这个形态（改之前先读，否则容易把主 agent 那条线踩坏）
 * ============================================================================
 * 图层数据本来全由 `components/globe/useCockpit.js` 的 `syncOverlay()` 构建并整体推给引擎
 * （`setGlobeOverlay({markers:[], ribbons:[...]})` 是**替换语义**）。`useCockpit.js` 由主
 * agent 维护、**本任务禁止修改**，而需求要求「图层开关必须真的改变地图，而不是只改按钮状态」。
 *
 * 采用的改法（规格书 §3.3 给的第二种）：
 *   在本侧**按开关过滤后重推叠加层** ——
 *     ① 从 `cockpitState` 里读**同一批真实数据**（`diseases` / `qaNetwork` / `qaFacilities`，
 *        与 `useCockpit` 完全同源，不新增任何请求、不编造任何点位）；
 *     ② 用**与 `useCockpit` 逐字一致的几何/配色口径**重建要素（贴地 sizeY=0、带宽按真实等级分层、
 *        病害点 3/3.6/4.2 m、设施点 5 m…；几何走 `globeRibbonGeom`，路网的**宽度分层 / 透明度 /
 *        抬升 / 提亮 / 按档配色**全部走 `qaRoadBandStyle` —— 即"显示口径只有一个来源"，
 *        见下面的「第三轮」段）；
 *     ③ 只推**开关打开**的那几层，仍是替换语义 ⇒ 关掉的层真的从地图上消失。
 *
 * 守卫（三处，都是实测踩出来的）：
 *   · `lastRibbons` 记账：`useCockpit.syncOverlay()`（选中/切租户时会自己跑）会把**全量**
 *     重新推上去，于是图层开关会"被重置"。这里 watch `cockpitState.overlay.ribbons`，
 *     发现计数不是自己写的那个值时**再过滤一次**；是自己写的就跳过（否则无限自激）。
 *   · `applying` 重入锁：每次重推都会回写计数，没有锁会自激成死循环。
 *   · 引擎未就绪（`setGlobeOverlay` 返回 false）时按 500 ms 重试，与 `useCockpit` 的
 *     `OVERLAY_RETRY_MS` 取同一节奏。
 *
 * ★ 第三轮（2026-09-22）：同步到主屏刚落地的**新几何契约**（本段是改动重点）
 *   大屏 `/screen` 的路网/病害点已由另一路改造成：
 *     · 每个要素显式带 `shape: 'dot' | 'band'`（不传时引擎按 `sizeX === sizeZ` 推断，
 *       `overlay.contract.none` 必须恒为 0）；
 *     · 选中要素带 `emphasis: 'pulse'` → 引擎侧画脉冲光环动效（第八轮起：**全场景只有
 *       一个**"闪烁归属"带 pulse，选哪个闪哪个；第七轮那套病害点全量呼吸已按用户要求取消）；
 *     · 几何走 `components/globe/globeRibbonGeom.js`（墨卡托精确中点 + 逆变换 + 近邻接点合并
 *       （3 m）+ 接缝端两侧外扩 1.2 m 消缝 + 自由端内缩 0.3 m）—— 端点**精确重合**，
 *       引擎的接缝判定（`OverlayLayer.resolveBandEnds`，2 m 端点网格 + 3×3 邻域）才 100% 命中
 *       （离线实测：真实 1020 段共 815 处共用接点，漏判 0），接缝端方端硬切 + 两侧重叠过缝，
 *       既不缺口也不留"一段一段"的浅色缝；
 *     · 带宽按真实 `highway` + `is_branch` 分层（6~9 m）；
 *   本文件原来**又抄了一份**几何/配色常量（宽度统一 6 m、选中 α 0.88、没有 shape/emphasis），
 *   于是大屏看不到圆角带、看不到选中脉冲、也拿不到宽度分层与精确接缝。现在改为：
 *     · 几何 → `import { buildJointNodes, buildRibbonQuads, mercatorNorth, mercatorEast,
 *       RIBBON_JOINT_MERGE_M, RIBBON_JOINT_OVERLAP_M } from '../globe/globeRibbonGeom'`
 *       （**直接复用**，不再自己算段中点；顺带把本地那份墨卡托换算删掉，热力格也改用同一个实现）；
 *     · 宽度/透明度/抬升/提亮/按档配色 → `import { qaRoadWidthM, QA_BAND_TIER_COLOR, QA_ROAD_ALPHA,
 *       QA_ROAD_SELECT_ALPHA, QA_ROAD_SELECT_LIGHTEN, QA_ROAD_BAND_LIFT_M } from
 *       '../globe/qaRoadBandStyle'`（主屏与卡塔尔演示**共用一份**分层表与配色，
 *       不在 qatardemo 里再写数值；该模块也已被 `useCockpit.js` import）；
 *     · 路网色带 `shape: 'band'`、当前该闪的那一段 `emphasis: 'pulse'`；病害点/设施点/
 *       巡检点/特殊设施 `shape: 'dot'`。
 *   ⚠️ 口径一律以共享模块为准（本文件不写数值）：路网常态 α **0.30（30%，定稿口径，用户
 *      2026-09-24 明确「不要随便修改」）**、选中 α → 1；宽度 6 m → 按 `highway`/`is_branch`
 *      分层 6~9 m（2026-09-24 起又收敛为**全路网统一 10 m**，见 `QA_ROAD_UNIFORM_WIDTH_M`）。
 *      改共享模块即同时改两条路径，不会再各走各的。
 *
 * 与 `useCockpit` 保持一致、但仍是本文件内**只读复制**的私有符号（useCockpit 没有导出）：
 *   · `lighten`（选中态提亮，色带 0.35 / 病害点 0.55 / 设施与巡检点 0.45）；
 *   · `LEVEL_STYLE`（病害点轻/中/重 = **尺寸三档统一 4.5 m**、未选中 α 统一 0.78、
 *     严重度只差颜色 —— 第七轮口径，与主屏逐项同步）；
 *   · `FACILITY_STATUS_COLOR`（设施点按状态上色，α 0.9，5 m 圆点）；
 *   · `summarizeContract`（`shape` / `emphasis` 分布，写给 `overlay.contract`，见 `mirrorCounts`）。
 *
 * ⚠️ 「病害热力」这一层的数据现实：库里**没有**病害密度栅格数据集，`useCockpit` 里
 *    `heat:` 前缀的要素其实是**路网面覆盖**（那个归「路网」开关管）。所以本层按
 *    "热力 = 病害密度" 的常规口径**由 563 个真实病害点做栅格聚合成密度格**
 *    （格 = 约 134×148 m，位置取栅格中心、**不是伪造的点位**；计数全是真的）。
 *    密度格 featureId 形如 `heat:density:<row>_<col>`，与 `heat:<segment_code>` 不冲突；
 *    `handleFeaturePick` 会**忽略**这类 featureId，不会去请求不存在的路段。
 *    该层**默认关闭**（否则 563 点的密度格会整片压住路网色带，招牌画面"路网面覆盖"会被糊掉）；
 *    点一下开关即可看到它出现。
 */
import { onScopeDispose, reactive, watch } from 'vue'
// ★第八轮：路灯"白天不亮 / 晚上亮灯"要判"现在是白天还是晚上"。
// ★第九轮（用户：「亮灯逻辑根据当地地图的引擎来」）：**首选口径改成读引擎发布的字段**
//   `sunHeight`（= `MapTimeSystem.sunDirection.y`，见 `computeIsNight` 的段注释）。
//   这里的 `suncalc` 因此只剩**兜底**用途（引擎没起来 / 旧引擎包没有该字段时，用与
//   `MapTimeSystem` 同一套算法同一个库自算一遍），正常路径不再走它 —— 但**不能删**：
//   删了就没兜底，字段一读不到演示就整片不亮灯。见 `computeIsNight()` ② 段。
import SunCalc from 'suncalc'

import {
  clearGlobeFacilities,
  getGlobeActions,
  getGlobeFacilityState,
  getGlobeUI,
  NAV_MODE_SLIPPY,
  setGlobeFacilities,
  setGlobeOverlay,
} from '../../globe3d/bridge/globeBridge'
import {
  FEATURE_PREFIX,
  cockpitState,
  countByFeaturePrefix,
} from '../globe/useCockpit'
// ★ 共享几何（与主屏同一条管线：墨卡托精确中点 + 逆变换、自由端内缩、近邻接点合并判接缝）
//   注：精确键那一版 `buildEndpointUsage` / `isSharedEndpoint` 本轮**不再被本文件使用**
//   （第七轮改用米级容差的 `buildJointNodes`），但它们在模块里**原样保留**给别处用
//   （如 `trafficLightMock` 的路口度统计），默认行为未变。
import {
  buildRibbonQuads,
  latOfMercatorNorth,
  linkRoadEnds,
  MERCATOR_WORLD,
  mercatorEast,
  mercatorNorth,
  ribbonEndContinuations,
  RIBBON_JOINT_OVERLAP_M,
} from '../globe/globeRibbonGeom'
// ★ 共享显示口径（宽度分层 / 透明度 / 抬升 / 选中提亮 / 按档配色）——主屏与卡塔尔演示同一份，不再各写一套
import {
  QA_BAND_TIER_COLOR,
  QA_ROAD_ALPHA,
  QA_ROAD_BAND_LIFT_M,
  QA_ROAD_SELECT_ALPHA,
  QA_ROAD_SELECT_LIGHTEN,
  qaRoadWidthM,
} from '../globe/qaRoadBandStyle'
// ★ 设施符号注册表（**唯一真值源**）：台账 `device_type` → 表达方式 + 默认参数（高度/朝向/规格）
//   与"所属路段折线局部切线 → rotation"的推算。本文件只负责"什么时候推、推给谁"。
import {
  FACILITY_SYMBOLS,
  buildFacilityModelFeatures,
  buildRoadHeadingIndex,
  resolveSymbol,
} from './facilitySymbols'
// ★ 路口红绿灯（mock 点位 + **真实路网几何**）：只拼进 3D 通道，不参与台账符号注册表。
//   算法与校验都在它自己的模块里（`trafficLightMock.js` 文件头有实测口径），本文件只负责
//   "什么时候推、和台账要素拼在一起推"。它的 `rotation` 是**灯面朝向**口径
//   （引擎实例 yaw，灯面朝来车），与台账那套"模型 +X 沿路"的 bearing 口径**不同**，
//   所以直接原样透传、绝不再换算一次。
import { TRAFFIC_LIGHT_MODEL, buildTrafficLightFeatures } from './trafficLightMock'

/** 六个图层开关的 key（与验收锚点 `data-layer` 逐字一致） */
export const LAYER_KEYS = ['heat', 'disease', 'manual', 'facility', 'special', 'road']

/** 特殊设施 9 类的 `device_type`（`qa_ref_dict(domain='special_type').extra.en_raw`，与 `/qa/facility/points.device_type` 同值） */
export const SPECIAL_DEVICE_TYPES = [
  'StreetLight Pole',
  'Streetlight Feeder Pillar',
  'Induction Loop',
  'Magnetometer Detection System',
  'Microwave Vehicle Detection System',
  'Overhead Vehicle Detection System',
  'CCTV Camera',
  'Pan Tilt Zoom CCTV Camera',
  'License Plate Reader',
]
// 说明：ref-dict 里 `cctv` 的 en_raw 是 'CCTV'，而 `/qa/facility/points` 里实际是 'CCTV Camera'
// （`/qa/facility/status.summary.by_type` 实测同样是 'CCTV Camera'）。按"以接口返回为准"，
// 这里用点位接口的真实取值 'CCTV Camera'，否则那 48 个摄像机会漏掉。
// 另：`StreetLight FeederPillar`（点位置）与 ref-dict 的 'Streetlight Feeder Pillar' 大小写不同，
// 为稳妥，匹配时**去掉空格与大小写差异**再比（见 normType）。

// ---------------------------------------------------------------------------
// 状态
// ---------------------------------------------------------------------------
export const layersState = reactive({
  heat: false,        // 病害密度热力（默认关：见文件头说明）
  disease: true,      // 563 个 AI 病害点
  manual: true,       // 人工巡检点（339，接口未就绪时为空）
  facility: true,     // 438 个设施点
  special: true,      // 9 类特殊设施（取设施点里 device_type ∈ 9 类的子集）
  road: true,         // 路网面覆盖（heat: 前缀的逐折线段色带）
  applied: 0,         // 成功重推次数（自检用）
  lastRibbons: 0,
  counts: { heat: 0, disease: 0, manual: 0, facility: 0, special: 0, road: 0 },
  /**
   * 第三轮：最近一次推送的路网色带**档位直方图**（按段计数）+ 当时的档位基准。
   * 用途：`window.__qatarDemo.roadTiers` 读它 —— "切上色口径 → 路网真的换色"这条
   * 验收点可以直接断言（色带颜色是档位的纯函数，见 qatarRoadBands）。
   */
  tiers: { green: 0, yellow: 0, red: 0, unknown: 0 },
  tierBasis: '',
  error: '',
})

/** 人工巡检点（由 useQatarDemo 灌入；接口未就绪时为空数组） */
let manualPoints = []
export const setManualPoints = (list) => {
  manualPoints = Array.isArray(list) ? list : []
  scheduleApply()
}

/**
 * 路网上色口径（第三轮扩到 **5 个**，顺序 = 参考图 ③ 的下拉：病害数 / PCI / LCMS评分 / 综合评分 / 交通疏导），
 * 由顶栏「上色口径」下拉与底部「路段 LCMS 评分」面板右上角下拉**同一份状态**驱动（两处联动，本轮验收点）。
 */
export const BASIS_KEYS = ['defect_count', 'pci', 'lcms', 'score_final', 'traffic']

export const colorBasis = reactive({ key: 'score_final' })
export const setColorBasis = (key) => {
  colorBasis.key = BASIS_KEYS.includes(key) ? key : 'score_final'
  scheduleApply()
}

// ---------------------------------------------------------------------------
// ★第八轮：路灯"白天不亮 / 晚上亮灯"（用户要求）
// ★第九轮：亮灯逻辑改为**跟引擎自己的光照状态**（用户原话：「他的亮灯逻辑根据当地地图的
//   引擎来，暗色就亮、浅色不亮」）
// ---------------------------------------------------------------------------
/**
 * 照明口径（三档）：`auto` = 跟着**引擎发布的光照状态**走；`day` / `night` = 手动锁死。
 *
 * ★第九轮改法：不再由本侧"复算一遍太阳"（老实现按 `mapTimeMode` 猜预设 + 用 suncalc 算高度角），
 *   而是**只读引擎发布的字段** `sunHeight`（= `MapTimeSystem.sunDirection.y`，见
 *   `globe3d/app/ui/UISystemState.ts`）：
 *     · `sunHeight >= 0` ⇒ 引擎那一帧走的是"月光"分支（`lightIntensity = 0`）⇒ **夜色** ⇒ 亮灯；
 *     · `sunHeight < 0`  ⇒ 引擎在渲染白天（`lightIntensity = 10`）⇒ **不亮**。
 *   这样"场景是白天、满街灯却亮着"在原理上不可能出现 —— 两个判断读的是**同一个变量**。
 *
 * `day` / `night` 是给演示用的手动档（语义不变）：投影/评审现场不必等到天黑也能看到亮灯效果。
 */
export const LIGHT_MODES = ['auto', 'day', 'night']
export const lightingState = reactive({ mode: 'auto', isNight: false, evaluatedAt: 0 })

/**
 * 演示区域中心（度）—— **只给下面的兜底路径用**。卡塔尔那 8 条路整个范围约 6.6 × 11.8 km，
 * 在这个尺度上太阳高度角的差异 < 0.02°，取范围中心即可（不引入任何业务数值）。
 */
const QA_SUN_LAT = 25.29
const QA_SUN_LON = 51.44

/**
 * 现在是不是"晚上"。
 *
 * ① **首选：读引擎发布的字段**（`ui.atoms.sunHeight.value`，取不到再退回 `getStateFieldValue`）
 *    —— 引擎说夜色就亮、说白天就不亮，与画面里"地图暗不暗"同源（用户要求的"根据引擎来"）。
 *
 * ② **兜底（为什么还留着 suncalc）**：字段读不到的场景是真实存在的 ——
 *    引擎还没启动（`getGlobeUI()` 为 null）、跑的是**没带这个字段的旧引擎包**（发布字段是本轮新加的），
 *    或热更新期间 UI 状态还没建好。这种情况下"完全不出灯"会让演示直接哑火，
 *    所以退回**与 `MapTimeSystem` 同一套算法同一个库**（suncalc + 同一个判定方向）自算一遍：
 *      · `mapTimeMode > 0`（静态预设）⇒ 只有预设 3（`mode === 4`，太阳方向 y = +1）是夜里，
 *        与 `StaticPresets` 的 4 条一一对应；
 *      · `mapTimeMode === 0`（Dynamic）⇒ 太阳高度角 ≤ 0 视为夜里。
 *    本侧最后一次直接依赖 `suncalc` 的地方就是这一处 —— **只为兜底**，正常路径不参与。
 *    兜底还取不到就按**白天**处理（不出灯光，最保守）。
 *
 * @returns {boolean} 是否按"晚上"处理（= 要不要推路灯光晕）
 */
const computeIsNight = () => {
  if (lightingState.mode === 'day') return false
  if (lightingState.mode === 'night') return true

  const ui = getGlobeUI()

  if (!ui) return false

  // ---- ① 引擎发布的光照状态（首选口径：≥0 = 引擎在渲染夜色）----
  let sunHeight = null

  try {
    sunHeight = ui.atoms?.sunHeight?.value

    if (!Number.isFinite(sunHeight)) sunHeight = ui.getStateFieldValue('sunHeight')
  } catch {
    sunHeight = null
  }

  if (Number.isFinite(sunHeight)) return sunHeight >= 0

  // ---- ② 兜底：引擎字段读不到 ⇒ 用与引擎同一套算法（suncalc）自算一遍 ----
  let mode = 0
  let time = Date.now()

  try {
    mode = Number(ui.getStateFieldValue('mapTimeMode')) || 0
    time = Number(ui.getStateFieldValue('mapTime')) || Date.now()
  } catch {
    return false
  }

  if (mode > 0) return mode === 4

  const altitude = SunCalc.getPosition(new Date(time), QA_SUN_LAT, QA_SUN_LON).altitude

  return !(altitude > 0)
}

/**
 * 刷新"现在是不是晚上"，变了就重推一次叠加层（灯光要素随之出现/消失）。
 *
 * 为什么需要定时刷新：地图时间是**按真实时间走的**（`UISystem.update` 里
 * `mapTime += delta * 1000 * multiplier`），页面一直开着就会从天亮走到天黑，
 * 灯光必须自己跟着换，而不是等用户点一下。
 */
export const refreshLighting = () => {
  const next = computeIsNight()

  lightingState.evaluatedAt = Date.now()

  if (next !== lightingState.isNight) {
    lightingState.isNight = next
    scheduleApply()

    return true
  }

  if (lightingState.mode !== 'auto') lightingState.isNight = next

  return false
}

/** 手动切照明档（'auto' | 'day' | 'night'）→ 立即刷新并重推 */
export const setLightMode = (mode) => {
  lightingState.mode = LIGHT_MODES.includes(mode) ? mode : 'auto'
  lightingState.isNight = computeIsNight()
  scheduleApply()

  return lightingState.mode
}

/**
 * 照明自检周期（毫秒）：见 `bindLayerSync` 里的定时器注释。
 *
 * ★第九轮：60 s → **2 s**。理由：口径改成"读引擎发布的 `sunHeight`"之后，**引擎那边一变
 *   本侧就必须跟着变**（拖地图时间滑杆 / 切静态预设 / 真实时间过日落），60 s 的延迟会让
 *   "地图已经黑了、灯还亮着 40 秒"变成肉眼可见的不一致（实测：把引擎切到夜景预设后，
 *   60 s 档下前端 `isNight` 要等下一轮才翻，探针当场判红）。2 s 的成本 = 每轮读一个 number
 *   （兜底路径才多一次 SunCalc 调用，微秒级），且**只有状态真的变了**才重推叠加层。
 */
const LIGHT_POLL_MS = 2000
let lightPollTimer = null
/** ★2026-09-25：聚合档位自检定时器（见 `bindLayerSync` 里的注释） */
let clusterPollTimer = null
/** 大屏还在不在（`stop()`/作用域销毁后不再空转） */
let startedForLighting = true

/** 停掉照明自检定时器（作用域销毁时调） */
const stopLightPoll = () => {
  startedForLighting = false

  if (lightPollTimer) {
    window.clearInterval(lightPollTimer)
    lightPollTimer = null
  }

  if (clusterPollTimer) {
    window.clearInterval(clusterPollTimer)
    clusterPollTimer = null
  }
}

/**
 * 路名 → 路级指标行（`/qa/road-list` 的 `score_lcms` / `aadt` / `score_final`…）。
 *
 * ★ 为什么需要这一层：`cockpitState.qaNetwork`（`/qa/road-segments`）的**段**要素只有
 *   `pci` / `defect_count` / `composite_score`，**没有** LCMS 评分与 AADT —— 而
 *   「LCMS评分」「交通疏导」这两个口径本来就是**路级**指标。段上取不到值时，按
 *   `road_name` 回落到该路的路级真值（不推算、不编数），一条路同色 —— 这正是
 *   "路网按该口径上色"应有的样子（LCMS 评分本身就是按路给出的）。
 *   注入方式与 `setManualPoints` 同款：useQatarDemo → 本模块（单向依赖，本模块不认识 useQatarDemo）。
 */
let roadMetrics = []
export const setRoadMetrics = (list) => {
  roadMetrics = Array.isArray(list) ? list : []
  scheduleApply()
}

/** 取路级行（按路名精确匹配；拿不到返回 null） */
const roadMetricOf = (roadName) => roadMetrics.find((row) => String(row?.road_name || '') === String(roadName || '')) || null

// ---------------------------------------------------------------------------
// 引擎坐标换算：**已抽到 `../globe/globeRibbonGeom`**（`mercatorNorth` / `mercatorEast` /
// `mercatorDelta` / `mercatorLocal` / `latOfMercatorNorth`），本文件按名 import。
// 原来这里有一份"只读复制"，与主屏那份同样存在漂移风险（真尺子 vs 墨卡托米实测缝隙最大 148 m），
// 现在只剩一个实现；`mercatorDelta` 随 qatarRoadBands 改用 `buildRibbonQuads` 后已无人使用。
// ---------------------------------------------------------------------------
const lighten = (rgb, amount) => rgb.map((channel) => channel + (1 - channel) * amount)

// ---------------------------------------------------------------------------
// 配色（与 useCockpit 同值）
// ---------------------------------------------------------------------------
/**
 * 病害点轻/中/重（`useCockpit.LEVEL_STYLE` 同步复制）—— **严重度只用颜色表达**。
 *
 * ★ 第七轮口径变更（改前 → 改后，与主屏 `useCockpit.LEVEL_STYLE` 逐项同步）：
 *   · `size`：3 / 3.6 / 4.2 m → **三档统一 4.5 m**；
 *   · `alpha`：0.82 / 0.88 / 0.95 → **统一 `DISEASE_IDLE_ALPHA` = 0.78**（未选中；选中恒为 1）。
 *   依据 = 用户第七轮原话「不管什么病害程度，做成圆形呼吸效果、大小一致、颜色不一致即可」
 *   ⇒ 尺寸与不透明度两个通道不再携带严重度语义，三档只差颜色（沿用既有的绿/琥珀/红，不新造颜色）。
 */
const LEVEL_STYLE = {
  1: { color: [0.24, 0.72, 0.45], size: 4.5, alpha: 0.78 },
  2: { color: [0.95, 0.66, 0.20], size: 4.5, alpha: 0.78 },
  3: { color: [0.86, 0.25, 0.20], size: 4.5, alpha: 0.78 },
}

/**
 * 病害点的贴地抬升（米）：6 → **0.4**（第七轮，用户口径「病害点也是悬空的，要贴地」）。
 * 与主屏 `useCockpit.DISEASE_POINT_LIFT_M` 同值；理由（视差 h/tan(pitch)、0.4 已够躲开共面、
 * 不可取 0）见那边的注释。这里保留一份同值常量是因为它是**只读同步复制**，不是第二份口径。
 */
const DISEASE_POINT_LIFT_M = 0.4
const DISEASE_SELECT_LIGHTEN = 0.55
/** 未选中病害点的不透明度（三档统一）；选中态恒为 1（见 diseasePoints） */
const DISEASE_IDLE_ALPHA = 0.78

/**
 * ★2026-09-23：病害点图片标记的**屏显边长（px）**（整张图，含地面涟漪；图中圆环直径 ≈ 0.72 × 这个值）。
 * 调大小改这一个数即可（引擎侧 sprite 是屏幕恒定尺寸，缩放到任何层级都这么大）。
 * 38 → **64**：用户反馈 38 px 时图钉太小、"地面涟漪基本看不见"，64 px 下圆环约 46 px、涟漪也读得出来。
 */
const DISEASE_MARKER_PX = 64
/**
 * ★2026-09-25：**选中 / 正在闪**的那一个标记放大到这个屏显边长（px）。
 *
 * 用户要求「选中的那个点大一点」—— 与"脚下那道贴地脉冲"配合：脉冲说明"是哪个点位"，
 * 放大说明"就是这一颗"。64 → 88（整张图，图中圆环直径 ≈ 0.72 × 88 ≈ 63 px）。
 * 病害图钉与人工巡检图钉**同一口径**（两处都用这一个常量）。
 */
const MARKER_SELECT_PX = 88
/** 严重度 → 图集格号（0 = 轻 / 1 = 中 / 2 = 重，见 build_disease_markers.py 的生成顺序） */
const DISEASE_MARKER_CELL = {1: 0, 2: 1, 3: 2}
/**
 * ★2026-09-23：选中病害脚下的**贴地圆形脉冲**直径（米）。
 * 18 m 在默认 2000 m 视距≈13 px、点开后的 250 m 近景≈107 px —— 既看得见，又不会盖住图钉。
 */
const DISEASE_PULSE_M = 18
/** 严重度 → 脉冲环颜色（与图集三格同色系：轻=青绿 / 中=橙 / 重=红） */
const levelColorOf = (level) => (LEVEL_STYLE[level] || LEVEL_STYLE[1]).color

/** 设施点按状态上色（`useCockpit.FACILITY_STATUS_COLOR` 同步复制）
 *  ★ 第五轮：设施 2D 贴地点已下线（只保留 3D 模型），这两个常量暂无人引用 ——
 *    保留是因为它们与主屏 `useCockpit` 是**同步复制**关系（那份还在用），
 *    且"设施只保留 3D"是**本轮口径**而非永久契约（见 `facilityPoints()` 的注释）。 */
const FACILITY_STATUS_COLOR = {
  normal: [0.20, 0.78, 0.45],
  warning: [1.00, 0.72, 0.10],
  fault: [0.92, 0.20, 0.16],
  offline: [0.55, 0.58, 0.62],
}
const FACILITY_SIZE_M = 5

/**
 * 路网面覆盖的显示口径（宽度分层 / 常态 α / 选中 α / 提亮 / 抬升 / 按档配色）——
 * ★ **不在本文件里写数值**：统一从 `../globe/qaRoadBandStyle` import（主屏与卡塔尔演示共用一份，
 * 连 `useCockpit.js` 也从那里 import）。当前值：常态 α 0.95、选中 α 1、提亮 0.35、抬升 4 m、
 * 宽度按 `highway`+`is_branch` 分层 6~9 m、配色 `QA_BAND_TIER_COLOR`。
 * 原来这里抄了一份（宽 6 m、选中 α 0.88、用低饱和的 `PCI_TIER_COLOR`），已经和主屏漂移：
 * 删掉本地常量表、"数值只有一个来源"是本轮"不再各写一份"的关键证据。
 */

/**
 * 人工巡检点（第二轮新增前缀 `manual:`）：按严重度三色，与病害点同一套色相。
 *
 * ★ 第七轮：抬升 10 → **0.4 m**（贴地；不再用抬升分层，见 `OVERLAY_POINT_LIFT_M` 的口径），
 *   并补上**选中反馈**：命中 `cockpitState.qaManual`（= UI 侧 `st.manualRow.object_id` 的镜像）
 *   的那一个点走统一选中样式（提亮 + α=1）。
 * ★ 第八轮：**闪烁**改由唯一归属 `cockpitState.pulseKind/pulseId` 决定（点巡检点才闪那一个，
 *   且关掉弹框后仍保持闪 —— `closeModal()` 会清 `st.manualRow`，但不清 `pulseId`）。
 * ★2026-09-25：**改成图片图钉**（用户给的青/橙/红扁平图钉）。
 *   老实现是"5 m 贴地圆点 + 按严重度上色"，缩到 2000 m 视距只有 1~2 px ⇒ 与病害图钉
 *   一样看不见；改成**屏幕恒定像素的 billboard**（`shape: 'sprite-manual'`，码 7/8/9 →
 *   图集 3/4/5 格）之后，任何缩放级别都与病害图钉同量级。
 *   `color` 从此只当 alpha 用（颜色来自图片），`MANUAL_SIZE_M`（米）随之废弃 ——
 *   尺寸语义换成 `MANUAL_MARKER_PX`（**设备像素**，与病害图钉同一口径）。
 */
const MANUAL_MARKER_PX = 64
/** 严重度 → 图集格号（0/1/2 = 青/橙/红；引擎里码 = 7 + 格号） */
const MANUAL_MARKER_CELL = { light: 0, medium: 1, severe: 2 }
const MANUAL_LIFT_M = 0.4
/** 选中/闪烁时的贴地脉冲直径（米）——与病害点同一口径（`DISEASE_PULSE_M`） */
const MANUAL_PULSE_M = 18
const SEVERITY_COLOR = {
  light: [0.24, 0.72, 0.45],
  medium: [0.95, 0.66, 0.20],
  severe: [0.86, 0.25, 0.20],
}

/**
 * 特殊设施点：比普通设施点更大、用紫色区分（同一批点同时被 facility 层覆盖时看得清）。
 * ★ 第七轮：抬升 12 → **0.4 m**（贴地）+ 选中反馈（`cockpitState.qaDevice`，见 `specialPoints`）。
 */
const SPECIAL_SIZE_M = 9
const SPECIAL_LIFT_M = 0.4
const SPECIAL_COLOR = [0.45, 0.30, 0.85]
/** 特殊设施/巡检点选中时的提亮幅度（与路网色带的 `QA_ROAD_SELECT_LIGHTEN` 同量级） */
const POINT_SELECT_LIGHTEN = 0.45

/** 病害密度热力格：格子边长（度）与配色（蓝 → 琥珀 → 红，按格内计数对数归一） */
const HEAT_CELL_DEG = 0.0012
const HEAT_RAMP = [
  [0.24, 0.52, 0.90],
  [0.20, 0.78, 0.70],
  [0.98, 0.72, 0.20],
  [0.90, 0.35, 0.16],
]

// ---------------------------------------------------------------------------
// 要素构建（与 useCockpit 口径一致）
// ---------------------------------------------------------------------------

/**
 * 卡塔尔路网色带：真实折线 → 贴地四边形实例（**与主屏 `useCockpit.buildQaRoadBands` 同一套口径**）。
 *
 * 与改造前的三处差别（都是本轮"同步新几何契约"要修的）：
 *   ① **不再自己算段中点**：原来用"两端经纬度算术平均"当实例中心，而引擎的纬度方向是
 *      `log(tan(...))`（非线性），算术平均投影出来并不是弦的墨卡托中点。离线实测（真实
 *      1020 段 / 1719 条弦）：旧口径相邻端点残差 **中位 2.6e-7 m、最大 5.8 mm**；新口径
 *      （墨卡托中点 + 精确逆变换）**最大 7e-9 m**。旧值虽然仍落在引擎端点网格的容差内
 *      （`OverlayLayer.resolveBandEnds` 是 2 m 网格 + 3×3 邻域，不是 0.5 m），
 *      但"端点精确重合"这句话只能说到毫米；现在它与主屏由**同一个函数**保证，
 *      不会再有"两条路径各算一遍、迟早漂移"的问题。
 *   ② **接缝/自由端靠近邻接点表判**（第七轮：`buildJointNodes`，容差 3 m，只看每段首/末顶点）：
 *      被 ≥ 2 段共用的接点 = 真实路口 ⇒ 两侧端点**吸附到同一个接点坐标**、并沿走向各**外扩
 *      `RIBBON_JOINT_OVERLAP_M` = 1.2 m（重叠过缝，消掉方端硬切留下的 ~1 px 浅色缝）；
 *      路头/断头 = 自由端 ⇒ 内缩 `RIBBON_FREE_END_TRIM_M` = 0.3 m（1.0 → 0.3），圆头不压到路口。
 *   ③ **宽度按真字段分层**（`qaRoadWidthM(seg)` → `highway` + `is_branch`），
 *      不再一律 6 m；`shape: 'band'`；`emphasis: 'pulse'`（第八轮）只给**当前该闪的那一段**
 *      （唯一归属 `cockpitState.pulseKind/pulseId`），不再等同于"选中上下文"。
 *
 * 颜色口径（本文件的既有职责）：按顶栏下拉的 `colorBasis` 分档，**五个口径统一走 `tierOf`**
 * （阈值 = `TIER_RULES`：分数类 优/良/中/次/差 五档 JTG 5210，非分数类三档；取值优先读
 * `/qa/road-list?granularity=segment` 的**逐段**真值，只有路级 AADT 才回落到路级行）。
 */
const qatarRoadBands = () => {
  const items = cockpitState.qaNetwork?.items || []

  if (!items.length) return []

  // ① 端点接点表（第七轮：精确键 0.11 m → **近邻合并 3 m**）：只统计每条折线的**首/末**顶点
  //    （= 跨段的真实路口节点；中间顶点是同一条折线自己的接点，不由这张表管，
  //    `buildRibbonQuads` 里按相邻边处理）。实测这 1020 段里 0 个端点需要吸附移动
  //    （815 处接点本来就完全重合）⇒ 对现有画面零影响，是防御性的米级容差。
  const out = []
  const records = []
  const basis = colorBasis.key
  // 第三轮：本次推送的**档位直方图**（按段计数）。颜色 = 档位的纯函数
  // （`QA_BAND_TIER_COLOR[tier]`），所以这份直方图就是"路网上色"的可断言投影 ——
  // 切口径后它必然变，验收脚本不必去猜画布像素。写回 `layersState.tiers`（只读观测值）。
  const tierCount = { green: 0, yellow: 0, red: 0, unknown: 0 }

  for (const seg of items) {
    const coords = Array.isArray(seg.coordinates) ? seg.coordinates : []

    if (coords.length < 2) continue

    const vertices = coords.map(([lon, lat]) => ({lat: Number(lat), lon: Number(lon)}))

    // 任一端点非有限值就整段不铺（与主屏一致，避免半条链铺出孤立方端）
    if (!vertices.every((v) => Number.isFinite(v.lat) && Number.isFinite(v.lon))) continue

    // ★第八轮：`pci` 不再走主屏的 `pciTierOf`（≥95/≥85 那套是本侧自造断点，与"等级分布"卡
    //   的 优≥90 对不上）—— 五个口径统一由 `tierOf` 按 `TIER_RULES` 裁决。
    const tier = tierOf(seg, basis)

    tierCount[tier] = (tierCount[tier] || 0) + 1
    // 演示大屏用**更饱和的按档配色**（`QA_BAND_TIER_COLOR`，与主屏 G55 那份刻意分开）
    const baseColor = QA_BAND_TIER_COLOR[tier] || QA_BAND_TIER_COLOR.unknown
    const selected = cockpitState.qaSegment === seg.segment_code
    const width = qaRoadWidthM(seg)

    records.push({
      seg,
      vertices,
      width,
      tier,
      baseColor,
      selected,
      joinStart: false,
      joinEnd: false,
    })
  }

  // 挨得很近的端点：几乎重合的并到一点，错开的用曲线接上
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

    const {seg, tier, baseColor, selected} = row

    for (const quad of quads) {
      const feature = {
        lat: quad.lat,
        lon: quad.lon,
        sizeX: quad.sizeX,
        sizeY: 0,
        sizeZ: quad.sizeZ,
        yaw: quad.yaw,
        color: selected ? lighten(baseColor, QA_ROAD_SELECT_LIGHTEN) : baseColor,
        alpha: selected ? QA_ROAD_SELECT_ALPHA : QA_ROAD_ALPHA,
        lift: QA_ROAD_BAND_LIFT_M,
        featureId: `${FEATURE_PREFIX.heat}${seg.segment_code}`,
        shape: 'band',
        capStart: quad.capStart,
        capEnd: quad.capEnd,
        miterStart: quad.miterStart,
        miterEnd: quad.miterEnd,
        extendStart: quad.extendStart,
        extendEnd: quad.extendEnd,
        segment_code: seg.segment_code,
        road_name: seg.road_name,
        pci: seg.pci,
        tier,
        highway: seg.highway,
        width_m: seg.width_m,
        is_branch: Boolean(seg.is_branch),
      }

      // ★第八轮：**只有"该闪的那一段"打脉冲**（`pulseKind === 'segment'` 且 id 对上）。
      // 静态高亮（提亮 + α=1）仍按 `selected`（`cockpitState.qaSegment`），它是"上下文"不是闪烁；
      // 于是"选中路网 → 只有这一段在闪"，不会再连带动病害点/设施点一起闪。
      if (cockpitState.pulseKind === 'segment' && String(cockpitState.pulseId ?? '') === String(seg.segment_code)) {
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
        color: selected ? lighten(baseColor, QA_ROAD_SELECT_LIGHTEN) : baseColor,
        alpha: selected ? QA_ROAD_SELECT_ALPHA : QA_ROAD_ALPHA,
        lift: QA_ROAD_BAND_LIFT_M,
        featureId: `${FEATURE_PREFIX.heat}${seg.segment_code}`,
        shape: 'band',
        capStart: quad.capStart,
        capEnd: quad.capEnd,
        miterStart: quad.miterStart,
        miterEnd: quad.miterEnd,
        extendStart: quad.extendStart,
        extendEnd: quad.extendEnd,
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

  // 直方图写回状态（只有真的铺出过色带才写：`items` 为空时上面已经 return []）
  layersState.tiers = tierCount
  layersState.tierBasis = basis

  return out
}

/**
 * 病害点：★2026-09-23 起改成**图片标记**（`shape: 'sprite'`）——
 * 用户给的三张图（环 + 水滴 + 地面涟漪，中间嵌三角警示图标）按严重度取：
 *   轻 = 图集第 0 格（青）· 中 = 第 1 格（橙）· 重 = 第 2 格（红）。
 * 图集资源：`frontend/public/markers/disease_markers.png`（3 格横排，生成脚本
 * `local/脚本/research/build_disease_markers.py`）；引擎侧实现在 overlay.vert/frag 的 sprite 分支：
 *   · **相机朝向的 billboard**（永远正对镜头，像地图 App 的 POI 图钉）；
 *   · **屏幕恒定像素尺寸** ⇒ 缩放到任何层级大小都一样，不会缩成针尖；
 *   · 锚点 = 病害点位本身（图片下边缘贴在该点上，水滴尖与涟漪就落在真实位置附近）。
 *
 * ★ 尺寸语义变了（重要）：sprite 的 `sizeX` / `sizeY` 是**屏显像素**（不是米）——
 *   `DISEASE_MARKER_PX` 是整张图的边长，图里的圆环直径约是它的 0.72 倍。
 *
 * ★ 选中 / 闪烁口径（第八轮定的，保持）：
 *   · 只有 `pulseKind === 'disease'` 命中的那**一个**带 `emphasis: 'pulse'`；
 *   · sprite 的颜色来自图片本身 ⇒ `color` 固定白色、只当 alpha 用（选中不再靠"提亮颜色"，
 *     而是引擎里沿圆环画的光环 + 亮度提升，见 overlay.frag 的 sprite 分支）。
 */
const diseasePoints = () => {
  const selectedId = String(cockpitState.riskId ?? '')
  const pulseId = cockpitState.pulseKind === 'disease' ? String(cockpitState.pulseId ?? '') : ''
  const out = []

  for (const item of cockpitState.diseases || []) {
    const lat = Number(item.lat)
    const lon = Number(item.lon)

    if (![lat, lon].every(Number.isFinite)) continue

    // ★2026-09-25：已被聚合簇吸收的点**不再单独画图钉**（簇里只留一个圆徽标 + 数字），
    //   否则徽标底下还压着几十颗图钉，聚合等于没做。被选中/正在闪的那一个永远不被吸收
    //   （见 `pinnedKeys()`），用户点了谁就一定看得见谁。
    if (activeClusterPlan?.memberIndex.has(`disease:${item.risk_id}`)) continue

    const level = Number(item.risk_level) || 1
    const selected = selectedId !== '' && String(item.risk_id) === selectedId
    const blinking = pulseId !== '' && String(item.risk_id) === pulseId
    // ★2026-09-25：选中/正在闪的那一个**放大**（用户要求「选中的那个点大一点」）
    const markerPx = (selected || blinking) ? MARKER_SELECT_PX : DISEASE_MARKER_PX

    const feature = {
      lat,
      lon,
      sizeX: markerPx,
      sizeY: markerPx,
      sizeZ: markerPx,
      yaw: 0,
      // 颜色来自图片：这里给白色，只保留 alpha 通道（选中态由引擎的光环/亮度表达）
      color: [1, 1, 1],
      alpha: 1,
      lift: DISEASE_POINT_LIFT_M,
      featureId: `${FEATURE_PREFIX.disease}${item.risk_id}`,
      shape: 'sprite',
      sprite: DISEASE_MARKER_CELL[level] ?? 0,
    }

    // ★第八轮：只有"当前该闪的那一个"打脉冲（未选中/被间接选中的点一律不写 = 静止）
    if (blinking) {
      feature.emphasis = 'pulse'

      // ★2026-09-23（用户要求"在病害坐标下面做一个贴合地面的圆形脉冲"）：
      //   同一个坐标再补一个**贴地圆形脉冲**（`shape: 'ring'`，引擎里画 3 圈同心扩张环）。
      //   · 它是**纯装饰**：featureId 前缀 `pulse:`，拾取端（globeBridge）显式跳过，
      //     不会抢走"点图钉"的命中；
      //   · 直径 `DISEASE_PULSE_M`（米，贴地）、颜色取该病害的严重度色、α 0.85；
      //   · 与图钉同属"病害点"图层 ⇒ 跟着图层开关一起开关、跟选中态一起重推。
      out.push({
        lat,
        lon,
        sizeX: DISEASE_PULSE_M,
        sizeY: 0,
        sizeZ: DISEASE_PULSE_M,
        yaw: 0,
        color: levelColorOf(level),
        alpha: 0.85,
        lift: DISEASE_POINT_LIFT_M,
        featureId: `pulse:${item.risk_id}`,
        shape: 'ring',
        drawLayer: 1,
      })
    }

    out.push(feature)
  }

  return out
}

/**
 * 设施点（2D 贴地符号）—— ★ 第五轮起**不再进叠加层**（设计定稿 §5：设施只保留 3D 模型）。
 *
 * 为什么把函数留着而不是删掉：
 *   · 它对应的口径（状态色 `FACILITY_STATUS_COLOR` / 5 m 圆点 / `facility:` 前缀）
 *     仍是本模块对外契约的一部分（`countByFeaturePrefix` 的键、`handleFeaturePick`
 *     的前缀分支都还在），删掉会让"为什么 byPrefix 里还有 facility 这个键"更难解释；
 *   · 留一个**说明位置的空实现**比留一个没人调用的等价实现更清楚：这里直接返回 `[]`，
 *     万一将来有人误把它塞回 `LAYER_BUILDERS`，叠加层也不会又冒出 438 个贴地点。
 * 需要恢复 2D 设施点时：把 `LAYER_BUILDERS` 里的 `facility` 项加回来，
 * 并把函数体换成"遍历 `cockpitState.qaFacilities.items` 生成 `facility:` 圆点"。
 */
const facilityPoints = () => []

/** 去掉空格与大小写差异再比（`StreetLight FeederPillar` ↔ `Streetlight Feeder Pillar`） */
const normType = (value) => String(value || '').toLowerCase().replace(/[\s_-]+/g, '')

const SPECIAL_TYPE_SET = new Set(SPECIAL_DEVICE_TYPES.map(normType))

const specialPoints = () => {
  const out = []
  const selectedDevice = String(cockpitState.qaDevice || '')

  for (const d of cockpitState.qaFacilities?.items || []) {
    if (!SPECIAL_TYPE_SET.has(normType(d.device_type))) continue

    const lat = Number(d.latitude)
    const lon = Number(d.longitude)

    if (![lat, lon].every(Number.isFinite)) continue

    const selected = selectedDevice !== '' && String(d.device_code) === selectedDevice
    // ★第八轮：闪烁只属于"当前该闪的那一台"
    const blinking = cockpitState.pulseKind === 'device'
      && String(cockpitState.pulseId ?? '') === String(d.device_code)
    const feature = {
      lat,
      lon,
      sizeX: SPECIAL_SIZE_M,
      sizeY: 0,
      sizeZ: SPECIAL_SIZE_M,
      yaw: 0,
      color: (selected || blinking) ? lighten(SPECIAL_COLOR, POINT_SELECT_LIGHTEN) : SPECIAL_COLOR,
      alpha: (selected || blinking) ? 1 : 0.95,
      lift: SPECIAL_LIFT_M,
      featureId: `special:${d.device_code}`,
      // 圆点（与本文件其它点位图层一致；`featureId` 前缀 `special:` 保持不变，拾取口径不动）
      shape: 'dot',
      // ★绘制层级 2 = "其余要素最上层"：路网色带（0）→ 病害点（1）→ 特殊设施/巡检点（2）
      drawLayer: 2,
      device_code: d.device_code,
      device_type: d.device_type,
    }

    // 选中反馈：只给命中的那一台（`emphasis` 是可选字段，未选中不写 = 静止）
    if (blinking) feature.emphasis = 'pulse'

    out.push(feature)
  }

  return out
}

const manualSeverityKey = (row) => {
  const raw = String(row?.severity ?? row?.severity_code ?? '').toLowerCase()

  if (SEVERITY_COLOR[raw]) return raw
  if (raw === '1' || raw === 'slight') return 'light'
  if (raw === '2' || raw === 'moderate') return 'medium'
  if (raw === '3') return 'severe'

  return 'medium'
}

const manualPointsFeatures = () => {
  const out = []
  const selectedManual = String(cockpitState.qaManual || '')

  for (const row of manualPoints) {
    const lat = Number(row.lat)
    const lon = Number(row.lon)

    if (![lat, lon].every(Number.isFinite)) continue

    // ★2026-09-25：与病害点同一条聚合口径 —— 被簇吸收的点不再单独画图钉
    //   （被选中/正在闪的那一个永远不被吸收，见 `pinnedKeys()`）
    if (activeClusterPlan?.memberIndex.has(`manual:${row.object_id}`)) continue

    const selected = selectedManual !== '' && String(row.object_id) === selectedManual
    // ★第八轮：闪烁只属于"当前该闪的那一个巡检点"（关掉巡检弹框后仍保持闪：
    // `pulseId` 不会被 `closeModal()` 清掉，只有下一次点选才会换归属）
    const blinking = cockpitState.pulseKind === 'manual'
      && String(cockpitState.pulseId ?? '') === String(row.object_id)
    const severity = manualSeverityKey(row)
    // ★2026-09-25：选中/闪烁放大（与病害点同一个常量）
    const markerPx = (selected || blinking) ? MARKER_SELECT_PX : MANUAL_MARKER_PX
    const feature = {
      lat,
      lon,
      sizeX: markerPx,
      sizeY: markerPx,
      sizeZ: markerPx,
      yaw: 0,
      // 颜色来自图片（青/橙/红三格）：这里给白色，只当 alpha 用
      color: [1, 1, 1],
      alpha: (selected || blinking) ? 1 : 0.95,
      lift: MANUAL_LIFT_M,
      featureId: `manual:${row.object_id}`,
      // 图片图钉（billboard，屏幕恒定像素）—— 落图集 3/4/5 格（引擎码 7/8/9）
      shape: 'sprite-manual',
      sprite: MANUAL_MARKER_CELL[severity] ?? 1,
      // ★绘制层级 2 = "其余要素最上层"（同上：色带 0 / 病害点 1 / 其余 2）
      drawLayer: 2,
      object_id: row.object_id,
    }

    // 选中反馈：只给当前该闪的那一个巡检点
    if (blinking) feature.emphasis = 'pulse'

    // ★2026-09-25：闪烁的那一个在**脚下**补一道贴地圆形脉冲（与病害点同款、只有一道动画）——
    //   图钉本身是屏幕恒定像素，缩远了"放大"并不明显；贴地脉冲才是"就是这一颗"的稳定提示。
    if (blinking) {
      out.push({
        lat,
        lon,
        sizeX: MANUAL_PULSE_M,
        sizeY: 0,
        sizeZ: MANUAL_PULSE_M,
        yaw: 0,
        color: SEVERITY_COLOR[severity],
        alpha: 0.85,
        lift: MANUAL_LIFT_M,
        featureId: `pulse:manual:${row.object_id}`,
        shape: 'ring',
        drawLayer: 2,
      })
    }

    out.push(feature)
  }

  return out
}

/**
 * 分档阈值（★第八轮：按**后端自己的口径**逐项核对后重写）。
 *
 * 分数类（综合评分 / PCI / LCMS评分）用**同一套 JTG 5210 五档**：
 *   优 ≥90 / 良 ≥80 / 中 ≥70 / 次 ≥60 / 差 <60
 * 依据 `docs/卡塔尔大屏-数据字典与口径说明.md` §3.2「等级：优≥90 / 良≥80 / 中≥70 /
 * 次≥60 / 差<60（JTG 5210 档）」，而且**后端逐段给的就是这套等级**：实测
 * `composite_grade` 的逐段计数与「`score_final` 按这组断点分档」的计数**逐档完全相等**
 * （优 457 / 良 238 / 中 110 / 次 70 / 差 145，1020 段）。
 * 于是切「综合评分」时，地图色带 = 右栏「等级分布」卡 = 分档区间表，三处同一套口径，
 * 逐项核对时能一一对上。
 *
 * ⚠️ 改之前是什么（必须记住，免得又漂回去）：`score_final` 用 85/75、`pci` 用 95/85 ——
 *   都是本侧自造断点。同一块屏上「等级分布」说 优≥90，地图却按 85 分绿/黄、按 95 分 PCI，
 *   用户逐项核对时就是"显示的不对"。
 *
 * 非分数口径**没有官方分档**，改按**真实数据分布**取断点（下面是 1020 段的实测）：
 *   · 病害数（逐段 `defect_count`）：0 条 915 段 / 1~3 条 60 段 / ≥4 条 45 段
 *     ⇒ 绿 0 条 / 黄 1~3 条 / 红 ≥4 条。旧口径 `≤5 / ≤50` 在真实数据上**永远出不了红档**
 *     （逐段最大只有 29 条）⇒ 病害最多的 AL_Kassarat（整路 479 条）反而几乎全绿。
 *   · 交通疏导（AADT 只有**路级**字段）：3066/3083/3088/3308/3484 与 8222/8401/8476
 *     之间是空档，断点取 4000 / 8000（沿用本侧既有取值；需求没给官方分档）。
 */
const TIER_RULES = {
  /* —— 分数类：后端 5 档等级（JTG 5210） —— */
  score_final: [
    { tier: 'excellent', min: 90 },
    { tier: 'good', min: 80 },
    { tier: 'fair', min: 70 },
    { tier: 'poor', min: 60 },
    { tier: 'bad', min: -Infinity },
  ],
  pci: [
    { tier: 'excellent', min: 90 },
    { tier: 'good', min: 80 },
    { tier: 'fair', min: 70 },
    { tier: 'poor', min: 60 },
    { tier: 'bad', min: -Infinity },
  ],
  lcms: [
    { tier: 'excellent', min: 90 },
    { tier: 'good', min: 80 },
    { tier: 'fair', min: 70 },
    { tier: 'poor', min: 60 },
    { tier: 'bad', min: -Infinity },
  ],
  /* —— 非分数类：三档（断点见上方注释里的实测） —— */
  defect_count: [
    { tier: 'green', max: 0 },
    { tier: 'yellow', max: 3 },
    { tier: 'red', max: Infinity },
  ],
  traffic: [
    { tier: 'green', max: 4000 },
    { tier: 'yellow', max: 8000 },
    { tier: 'red', max: Infinity },
  ],
}

/**
 * 口径 → 取值字段（**先取"该段自己的口径行"，再取几何接口上的同义字段，最后才是路级真值**）。
 *
 * ★ 第八轮的关键修正：上色依据是 **`/qa/road-list?granularity=segment`**（1020 行，
 *   `docs/大屏地图内容清单.md` §2.1 的「上色依据」写的就是这个接口、这几个字段），
 *   而旧实现只读 `/qa/road-segments`（几何源）——
 *     · `score_lcms` / `score_final` **只有 road-list 逐段行上有**，段要素上没有；
 *     · 旧实现因此让 `lcms` 回落到**路级** `score_lcms` ⇒ 整条路一个颜色，
 *       实测切「LCMS评分」时 121 段 AL_Kassarat 全是同一档、144 段 Al_Wakalat 也全是同一档
 *       （地图上一块一块的纯色块），而真实的逐段 `score_lcms` 其实横跨五档
 *       （优 397 / 良 205 / 中 105 / 次 69 / 差 244）。
 *   `traffic`（AADT）是**路级指标**，逐段行里确实没有 ⇒ 只有它名正言顺地回落到路级。
 */
const BASIS_FIELD = {
  defect_count: 'defect_count',
  pci: 'pci',
  lcms: 'score_lcms',
  score_final: 'score_final',
  traffic: 'aadt',
}

/** 段上"同义字段"：`score_final` 在 `/qa/road-segments` 上叫 `composite_score`（实测两者逐段等价） */
const SEGMENT_ALIAS = { score_final: ['composite_score'] }

/**
 * 逐段口径行（`/qa/road-list?granularity=segment`）：`segment_code → 行`。
 * 由 `useQatarDemo.loadAll()` 灌入（单向依赖：本模块不认识 useQatarDemo）。
 */
let segmentMetrics = []
let segmentMetricIndex = new Map()

export const setSegmentMetrics = (list) => {
  const rows = Array.isArray(list) ? list : []

  segmentMetrics = rows
  segmentMetricIndex = new Map(rows.map((row) => [String(row?.segment_code || ''), row]))
  scheduleApply()
}

/** 段口径行（按 `segment_code` 精确匹配；拿不到返回 null） */
const segmentMetricOf = (code) => segmentMetricIndex.get(String(code || '')) || null

/** 宽松取数：`null` / `undefined` / 空串 / 非数 → NaN（**绝不让 `Number(null)=0` 冒充真值**） */
const numOf = (value) => {
  if (value === null || value === undefined || value === '') return NaN

  const n = Number(value)

  return Number.isFinite(n) ? n : NaN
}

const basisValueOf = (row, basis) => {
  if (!row) return NaN

  const field = BASIS_FIELD[basis]

  if (!field) return NaN

  // ① 这个段自己的口径行（文档口径的"上色依据"，逐段真值优先）
  const fromSeg = numOf(segmentMetricOf(row.segment_code)?.[field])

  if (Number.isFinite(fromSeg)) return fromSeg

  // ② 几何接口上的同名字段 / 同义字段
  for (const value of [numOf(row[field]), ...(SEGMENT_ALIAS[basis] || []).map((name) => numOf(row[name]))]) {
    if (Number.isFinite(value)) return value
  }

  // ③ 路级真值（只有 AADT 这种路级指标会走到这里）
  const road = roadMetricOf(row.road_name)

  return road ? numOf(road[field]) : NaN
}

/** 路网要素 → 档位（导出给右栏「分数分档区间表」用同一套阈值，避免两处口径漂移） */
export const tierOf = (row, basis = colorBasis.key) => {
  const value = basisValueOf(row, basis)

  if (!Number.isFinite(value)) return 'unknown'

  for (const rule of TIER_RULES[basis] || []) {
    if (rule.min !== undefined && value >= rule.min) return rule.tier
    if (rule.max !== undefined && value <= rule.max) return rule.tier
  }

  return 'unknown'
}

/** 某个口径的档位顺序（分档区间表 / 图例按它渲染，**顺序 = 从好到差**） */
export const tierKeysOf = (basis) => (TIER_RULES[basis] || []).map((rule) => rule.tier)

export { TIER_RULES, BASIS_FIELD }

/**
 * 病害密度热力格：把 563 个**真实**病害点按约 134×148 m 的经纬栅格聚合，
 * 每格一个贴地矩形，颜色/透明度按格内计数（对数归一）—— 计数与格子位置都由真实点决定，
 * 不新增任何虚构坐标。
 */
const heatCells = () => {
  const buckets = new Map()

  for (const item of cockpitState.diseases || []) {
    const lat = Number(item.lat)
    const lon = Number(item.lon)

    if (![lat, lon].every(Number.isFinite)) continue

    const row = Math.floor(lat / HEAT_CELL_DEG)
    const col = Math.floor(lon / HEAT_CELL_DEG)
    const key = `${row}_${col}`

    buckets.set(key, (buckets.get(key) || 0) + 1)
  }

  if (!buckets.size) return []

  const counts = [...buckets.values()]
  const max = Math.max(...counts)
  const min = Math.min(...counts)
  // 对数归一到 [0,1]：少量点与大量点都分得开（线性归一在长尾数据上会把大部分格子压成同一色）
  const norm = (n) => {
    if (max <= 1 || min === max) return 1

    return (Math.log(n) - Math.log(min)) / (Math.log(max) - Math.log(min))
  }

  // 格子的引擎尺寸（墨卡托米）—— 取同一纬度的实际增量，保证相邻格严丝合缝
  const sampleLat = 25.17
  const dNorth = mercatorNorth(sampleLat + HEAT_CELL_DEG) - mercatorNorth(sampleLat)
  const dEast = mercatorEast(HEAT_CELL_DEG) - mercatorEast(0)
  const out = []

  for (const [key, count] of buckets) {
    const [row, col] = key.split('_').map(Number)
    const ratio = Math.max(0, Math.min(1, norm(count)))
    const rampIndex = Math.min(HEAT_RAMP.length - 1, Math.floor(ratio * HEAT_RAMP.length))
    const color = lighten(HEAT_RAMP[rampIndex], ratio * 0.2)

    out.push({
      lat: (row + 0.5) * HEAT_CELL_DEG,
      lon: (col + 0.5) * HEAT_CELL_DEG,
      sizeX: dNorth,
      sizeY: 0,
      sizeZ: dEast,
      yaw: 0,
      color,
      alpha: 0.16 + 0.26 * ratio,
      // 贴地：2 → 0.4（第七轮，与其它叠加层要素统一；密度格也是"地图内容"）
      lift: 0.4,
      featureId: `heat:density:${key}`,
      density: count,
      // ★ 密度格是**矩形**实例（`sizeX` ≈ 147.7 m 南北 ≠ `sizeZ` ≈ 133.6 m 东西），显式标 'band'：
      //   引擎只有 dot（椭圆 SDF）/ band（矩形 + 可圆角端）两种图元，矩形只能走 band。
      //   显式标与"不传时引擎按 `sizeX !== sizeZ` 自动推断成 band"**渲染结果完全相同**
      //   （引擎侧：`shape ?? (sizeX === sizeZ ? 'dot' : 'band')`），但不标会让
      //   `overlay.contract.none` 不为 0（= 有图层忘了标语义，验收会红）。
      //   显式标之后唯一的差别是"形状语义被写进要素"，图元/形状码/接缝判定一字不变：
      //   相邻格的公共边落在引擎 2 m 端点网格内 ⇒ 判为接缝 ⇒ 方端硬切 ⇒ 格子仍严丝合缝；
      //   只有整片密度格最外圈的端是自由端（会走圆头，远端角部按椭圆弧收进 ≈ 10% 格面积）。
      shape: 'band',
    })
  }

  return out
}

// ---------------------------------------------------------------------------
// 过滤 + 重推
// ---------------------------------------------------------------------------
/**
 * 叠加层（`markers`/`ribbons`）里**真的会推**的图层。
 *
 * ★ 第五轮（设计定稿 §5）：**设施不再推 2D 贴地点**。
 *   改之前地图上同时有"3D 模型实例"（`setGlobeFacilities`）与"2D 贴地点"
 *   （这里 `facility:` 前缀的方点，438 个）—— 同一批设施被画了两遍，
 *   3D 模型反而被一层贴地圆点盖着。用户第 5 条要求"设施只保留 3D"，所以：
 *     · 本表**删掉 `facility` 项** ⇒ `overlay.byPrefix.facility === 0`（验收 §7-8 的硬口径）；
 *     · 但 `layersState.facility` 这个开关**不是废开关** —— 它继续控制 **3D 模型层**
 *       （见 `facilityModelBlockReason()` / `syncFacilityModels()`：facility 层开 = 全量 438
 *       台账进 3D 通道）；
 *     · `special`（9 类特殊设施）原本**保留贴地点**：上轮"点地图设施 → 选中设备"这条
 *       双向联动就是靠它落地的（`handleFeaturePick` 对 `facility:` / `special:` 同口径），
 *       去掉 facility 贴地点后，特殊设施点仍是地图上可点的设施入口。
 *   ★ 第八轮②（2026-09-23 用户要求「这个紫圆在 3D 的时候不需要展示」）：
 *     **3D 下不再显示这 433 个紫点**（同一台设备已经有真实 3D 模型站在那里，紫点是重复表达）。
 *     实现见 `specialLayer()`：不是"不推"，而是**推同样的要素、把 α 置 0** —— 于是
 *       ① 画面上完全看不到（预乘 alpha 下 α=0 是恒等元，脉冲光环也乘 α，不会漏出光圈）；
 *       ② 拾取能力**不丢**（`globeBridge.pickGlobeOverlay` 只看几何与屏幕距离、不看 alpha）
 *          ⇒ 3D 下点那台设施的模型，照样命中并打开设施弹框；
 *       ③ 切到 2D 时 `bindLayerSync` 的 `is3dNow` watch 会重推一次，紫点自动回来
 *          （2D 不画 3D 模型，光靠点才看得见/点得到设施）。
 */
/**
 * 「特殊设施」叠加层：**2D 画紫点，3D 不画**（见上方 LAYER_BUILDERS 注释里的第八轮②口径）。
 *
 * 3D 下把 α 置 0（而不是不推）的理由见注释三条：看不到、但**仍可点**、切 2D 自动回来。
 * 同时去掉 `emphasis`：α=0 的脉冲光环本来也乘 α 看不见，显式去掉可以让
 * `contract().pulse` 与"画面上真的在闪的东西"永远一致（3D 下设施不闪，就不会出现在读数里）。
 */
const specialLayer = () => {
  const list = cockpitState.tenant === 'qa-demo' ? specialPoints() : []

  if (!is3dNow()) return list

  return list.map((feature) => ({...feature, alpha: 0, emphasis: undefined}))
}

const LAYER_BUILDERS = {
  road: () => (cockpitState.tenant === 'qa-demo' ? qatarRoadBands() : []),
  special: specialLayer,
  disease: diseasePoints,
  manual: manualPointsFeatures,
  heat: heatCells,
}

// ---------------------------------------------------------------------------
// ★2026-09-25：**病害点 / 人工巡检点的聚合**（用户：「没有看到聚合效果」）
// ---------------------------------------------------------------------------
/**
 * 聚合口径（一句话）：**同一屏幕格里的 ≥2 个点合成一个圆徽标 + 数字**，点徽标即钻进这一簇。
 *
 * ① **格边长按视距换算，不按经纬度固定**：格边长（米）= `CLUSTER_CELL_PX × metersPerPixel`，
 *    而 `metersPerPixel` 由引擎按 **同一套口径**给出（`UIActions.getOverlayMetrics`，
 *    与 `overlay.vert` 的 `2·uTanHalfFovY/uViewportSize.y` 逐字对应）⇒ "屏幕格 78 px"
 *    在任何缩放级别都成立：缩远了整片糊成一簇，拉近了自动散成一颗颗（不需要任何手调阈值）。
 * ② **只读引擎、不改引擎热路径**：`getOverlayMetrics()` 是**按需 getter**（业务侧 250 ms 轮询一次），
 *    引擎每帧不做任何额外写入；只有"格边长档位"真的跳档（1/6 个八度，≈12%）才重推一次叠加层。
 * ③ **落点 = 成员平均位置**（不是格中心）：徽标要压在点云上，用格中心会在格偏侧时"飘出去"。
 * ④ 被**选中 / 正在闪**的那一个点**永不吸收**（`pinnedKeys()`）—— 点谁就一定看得见谁，
 *    哪怕它正处在一大团簇里（这也是"点病害点 → 图钉 + 贴地脉冲"这套选中反馈的前提）。
 * ⑤ 簇标 = **已有的病害图钉当 icon + 右上角一个小数字角标**（★2026-09-25 用户口径：
 *    「就用我已经有的病害 icon 当聚合样式，在这个的右上角显示数字」+「数字的样式也贴合
 *    病害点的 icon 样式」）：
 *      · icon 直接复用图集里的病害（格 0/1/2）或巡检图钉（格 3/4/5）—— 取簇内**最严重**
 *        的那一族的图钉（AI 病害等级 1/2/3 与巡检 轻/中/重 统一成 1/2/3 再比大小；
 *        同级时偏向 AI 病害）⇒ 簇里最要紧的事一眼看得出来，且 icon 不新增图集格位；
 *      · 角标 = 圆底 + 逐位数字。圆底是**图钉同色的实心圆盘**（★2026-09-25 用户口径：
 *        「拿 icon 相同的颜色作为数字的背景」—— 圆盘填色 = 该档病害图钉外圈实测颜色，
 *        青/橙/红三款，`shape: 'cluster-badge'` + `sprite: 0|1|2` → 码 40/41/42 →
 *        图集格 17/18/19）；数字是图集里的白色字形（`shape: 'cluster-digit'`，码 13+d →
 *        图集 7+d 格），靠 `color` 上墨色（浅底深墨 / 深底白墨，见 clusterDigitInkOf）；
 *        两者都是**中心锚定**的 billboard，靠**设备像素偏移** `offsetX/offsetY`
 *        摆到 icon 的右上角。
 */
/** 目标"屏幕格"边长（设备像素）：一个格里的点会被合成一簇 */
const CLUSTER_CELL_PX = 78
/** ≥2 个点才合成簇（单点照旧画自己的图钉） */
const CLUSTER_MIN_POINTS = 2
/** 档位量化步长（八度）：1/6 ≈ 12% ⇒ 连续缩放时最多每 12% 重算一次 */
const CLUSTER_BAND_STEP = 1 / 6
/** 格边长档位的轮询周期（毫秒）：见上面 ② */
const CLUSTER_POLL_MS = 250

/**
 * ★2026-09-25 改版（用户：「聚合的样式太丑，而且显示不全」→「就用我已经有的病害 icon
 * 当聚合样式，在这个的右上角显示数字」）：
 * **一个已有的病害/巡检图钉（icon）+ 右上角一个小数字角标**。
 *
 *   · icon = 复用图集里的既有图钉：簇内**最严重**那一族的图钉 ——
 *     AI 病害（格 0/1/2 = 轻/中/重）或人工巡检（格 3/4/5 = 青/橙/红）。
 *     两族的严重度先统一成 1/2/3 再比大小（巡检 light/medium/severe → 1/2/3），
 *     同级时偏向 AI 病害。**不新增图集格位、不新增形状码**：icon 就是一条普通的
 *     `'sprite'` / `'sprite-manual'` 要素（底边贴锚点向上长 ⇒ 簇心就是图钉尖）。
 *   · 数字角标 = 圆底（图集第 6 格，形状码 12）+ 逐位数字（形状码 13+d），
 *     都是**中心锚定**的 billboard，靠 `offsetX/offsetY`（设备像素）摆到 icon 的右上角。
 *   · 圆底直径随位数增长（1 位 26 / 2 位 32 / 3 位 38 / 4 位 44 px），数字字高按
 *     "能排进圆底"反解，所以 3 位数的簇标也不会被裁掉（旧版就是这里出了问题：
 *     数字横向排开、总宽超出圆）。
 */
/** 数字角标圆底的直径（设备像素）：按位数递增 + 角标内左右留白 */
const CLUSTER_BADGE_BASE_PX = 26
const CLUSTER_BADGE_STEP_PX = 6
const CLUSTER_BADGE_PAD_PX = 8
/** 相邻数字的间距与字高上下限（设备像素） */
const CLUSTER_DIGIT_TRACKING_PX = 1.5
const CLUSTER_DIGIT_MIN_PX = 10
const CLUSTER_DIGIT_MAX_PX = 17
/**
 * 角标相对**图钉锚点**的位置（像素）：横坐标 = `icon 宽 × 0.5 − 圆底直径 × 0.15`，
 * 纵坐标 = `icon 高 × 0.97 − 圆底直径 × 0.5`（角标顶边与 icon 顶边齐平）。
 * 取值口径：图钉的可见圆盘在图集里是"中心 (73,56)、半径 42"（144 格）⇒ 在 64 px 的
 * 面片里圆心在锚点上方 **39 px**、半径 **18.7 px** —— 所以角标摆在这里正好咬住圆盘右上角。
 * 横向内缩比例取 **0.15**（而不是 0.28）：3 位数的圆底有 38 px 宽，内缩太多会把
 * icon 中间的图形盖掉（`preview_cluster_mark.py` 把 2/9/17/42/88/284/902 都渲染出来比过）。
 */
const CLUSTER_BADGE_TOP_RATIO = 0.97
const CLUSTER_BADGE_INSET_RATIO = 0.15
/**
 * 图集读数（`local/脚本/research/measure_cluster_cells.py` + `measure_pin_disc.py` 实测，144 px 格）：
 *   · 角标圆底直径 / 格边长 = **117/144 = 0.8125**（★2026-09-25 起圆底取自病害图钉的头部，
 *     与旧的深蓝圆底 126/144 不同）⇒ "想要直径 D 的圆"要给它 `D/0.8125` 的面片；
 *   · 数字字形高 / 格边长 = 0.4875、宽 / 格边长 = 下面这张按 0..9 的实测表。
 * 用实测值而不是"估一个"，是为了让"角标 + 数字"在任何点数下都排得匀（不叠、不裁）。
 */
const CLUSTER_BADGE_CIRCLE_RATIO = 0.8125
const CLUSTER_DIGIT_HEIGHT_RATIO = 0.4875
const CLUSTER_DIGIT_WIDTH_RATIO = [0.3472, 0.2083, 0.3194, 0.3125, 0.3681, 0.3056, 0.3403, 0.3333, 0.3472, 0.3403]
/** 簇标抬升（米）：与病害点同一口径（贴地，只避免与路面共面） */
const CLUSTER_LIFT_M = 0.4
/**
 * 颜色口径（★2026-09-25：图集里这些图**自带颜色**，`color` 在片元里是**相乘**的）：
 *   · 图钉 icon / 角标圆底：传白色 ⇒ 相乘是恒等变换，图片原样显示；
 *   · 数字：图集里是**白色**字形，靠 `color` 上墨色 —— 圆底颜色取自图钉（青/橙/红），
 *     实测对比度：深墨在青上 8.6:1、在橙上 5.1:1；白墨在红上 4.9:1 ⇒
 *     浅底用深墨、深底用白墨，任何底色上都读得清。
 */
const CLUSTER_COLOR = [1, 1, 1]
const CLUSTER_DIGIT_INK_DARK = [0.03, 0.11, 0.13]
const CLUSTER_DIGIT_INK_LIGHT = [1, 1, 1]
/** 严重度序号 1/2/3（青/橙/红圆底）→ 数字墨色 */
const clusterDigitInkOf = (rank) => (Number(rank) >= 3 ? CLUSTER_DIGIT_INK_LIGHT : CLUSTER_DIGIT_INK_DARK)

/** 当前这次装配用的聚合方案（由 `buildVisibleFeatures` 在装配前设好，装配后不再变） */
let activeClusterPlan = null
/** 最近一次**成功推送**的格边长档位（轮询用它判"要不要重推"，推完才更新） */
let lastPushedClusterBand = null
/** 缓存（只在"档位 / 数据 / 选中态"三者都没变时复用，避免每次重推都重算 900 个点） */
let clusterPlanCache = null

/** 读引擎的"设备像素 → 米"换算（引擎未就绪 / 旧包没有这个 getter ⇒ null，退化为不聚合） */
const readOverlayMetrics = () => {
  try {
    const metrics = getGlobeActions()?.getOverlayMetrics?.()
    const distance = Number(metrics?.distance)
    const metersPerPixel = Number(metrics?.metersPerPixel)

    if (!Number.isFinite(distance) || !Number.isFinite(metersPerPixel) || !(metersPerPixel > 0)) return null

    return { distance, metersPerPixel }
  } catch (error) {
    return null
  }
}

/** 当前格边长（米）与档位号；引擎读不到时返回 null（= 不聚合，照旧画每一颗） */
const clusterCellOf = (metrics) => {
  if (!metrics) return null

  const cellM = CLUSTER_CELL_PX * metrics.metersPerPixel

  if (!(cellM > 0)) return null

  return { cellM, band: Math.round(Math.log2(cellM) / CLUSTER_BAND_STEP) }
}

/**
 * 病害等级（`risk_level` 1/2/3）→ 统一的严重度序号 1/2/3（越界一律夹住）。
 * 与 `DISEASE_MARKER_CELL` 是同一个"档"—— 序号 1/2/3 对应图集格 0/1/2（轻/中/重）。
 */
const aiRiskRankOf = (riskLevel) => Math.min(3, Math.max(1, Math.round(Number(riskLevel) || 1)))

/** 巡检严重度（`manualSeverityKey` 的键）→ 与病害等级同一个 1/2/3 口径 */
const manualSeverityRankOf = (row) => ({ light: 1, medium: 2, severe: 3 }[manualSeverityKey(row)] || 2)

/**
 * 参与聚合的点 = **当前打开的图层里**的病害点 + 人工巡检点。
 * 只取打开的层：关掉「病害点」层时，簇的计数里也不该出现病害点（否则徽标数字与画面不符）。
 *
 * 每个点额外带 `family`（'ai' / 'manual'）与统一到 1/2/3 的 `rank`：
 * 簇的 icon 取簇内**最严重那一族**的图钉（两族同级时偏向 AI 病害）。
 */
const clusterCandidates = () => {
  const out = []

  if (layersState.disease) {
    for (const item of cockpitState.diseases || []) {
      const lat = Number(item.lat)
      const lon = Number(item.lon)

      if (![lat, lon].every(Number.isFinite)) continue

      out.push({
        key: `disease:${item.risk_id}`,
        lat,
        lon,
        family: 'ai',
        rank: aiRiskRankOf(item.risk_level),
      })
    }
  }

  if (layersState.manual) {
    for (const row of manualPoints) {
      const lat = Number(row.lat)
      const lon = Number(row.lon)

      if (![lat, lon].every(Number.isFinite)) continue

      out.push({
        key: `manual:${row.object_id}`,
        lat,
        lon,
        family: 'manual',
        rank: manualSeverityRankOf(row),
      })
    }
  }

  return out
}

/** 永不吸收的点（选中 / 正在闪的那一个；病害与巡检各一个） */
const pinnedKeys = () => {
  const keys = new Set()
  const pulseId = String(cockpitState.pulseId ?? '')
  const pulseKind = String(cockpitState.pulseKind ?? '')
  const riskId = String(cockpitState.riskId ?? '')
  const manualId = String(cockpitState.qaManual ?? '')

  if (riskId) keys.add(`disease:${riskId}`)
  if (manualId) keys.add(`manual:${manualId}`)
  if (pulseKind === 'disease' && pulseId) keys.add(`disease:${pulseId}`)
  if (pulseKind === 'manual' && pulseId) keys.add(`manual:${pulseId}`)

  return keys
}

/**
 * 装配聚合方案：`{cellM, band, memberIndex, clusters, clusterById, stats}`。
 *
 * 缓存命中条件（三者全等才复用）：格边长档位、参与点的指纹、被固定点的指纹。
 * 于是"平移相机"不会重算、"缩放跨档"才重算、"点选/取消选中"也会重算（被固定的点变了）。
 */
const buildClusterPlan = () => {
  const metrics = readOverlayMetrics()
  const cell = clusterCellOf(metrics)

  // 引擎还没起来 / 拿不到换算：返回"空方案"（不是 null）—— 下游一律按"没有簇"处理
  if (!cell) {
    clusterPlanCache = null

    return { cellM: 0, band: null, memberIndex: new Map(), clusters: [], clusterById: new Map(), stats: { cellM: 0, clusterCount: 0, hidden: 0, singles: 0 } }
  }

  const items = clusterCandidates()
  const pinned = pinnedKeys()
  let keyHash = 0

  for (const item of items) {
    for (let i = 0; i < item.key.length; i++) keyHash = (keyHash * 31 + item.key.charCodeAt(i)) | 0
  }

  const pinnedHash = [...pinned].sort().join('|')

  if (clusterPlanCache && clusterPlanCache.band === cell.band
    && clusterPlanCache.keyHash === keyHash && clusterPlanCache.pinnedHash === pinnedHash) {
    return clusterPlanCache.plan
  }

  // ① 按格分桶（格边长 = 米；南/东 都用墨卡托米，与引擎的实例坐标同一套）
  const buckets = new Map()

  for (const item of items) {
    if (pinned.has(item.key)) continue

    const gx = Math.floor(mercatorNorth(item.lat) / cell.cellM)
    const gz = Math.floor(mercatorEast(item.lon) / cell.cellM)
    const bucketKey = `${gx}_${gz}`
    const list = buckets.get(bucketKey)

    if (list) list.push(item)
    else buckets.set(bucketKey, [item])
  }

  // ② ≥CLUSTER_MIN_POINTS 的桶 → 一簇；不足的照旧单画
  const memberIndex = new Map()
  const clusters = []
  const clusterById = new Map()
  let hidden = 0
  let singles = 0

  for (const list of buckets.values()) {
    if (list.length < CLUSTER_MIN_POINTS) {
      singles += list.length

      continue
    }

    let north = 0
    let east = 0
    let aiRank = 0
    let manualRank = 0
    let aiCount = 0

    for (const item of list) {
      north += mercatorNorth(item.lat)
      east += mercatorEast(item.lon)

      if (item.family === 'ai') {
        aiRank = Math.max(aiRank, item.rank || 0)
        aiCount += 1
      } else {
        manualRank = Math.max(manualRank, item.rank || 0)
      }
    }

    north /= list.length
    east /= list.length

    // ★2026-09-25：簇的 icon 用**哪一族图钉**、用哪一档色号 ——
    //   两族各自取簇内最高严重度，谁高用谁；同级时偏向 AI 病害（用户说的"病害 icon"）。
    //   色号 = 图集格号 0/1/2，引擎侧由 `sprite: 0|1|2` 决定（病害格 0/1/2、巡检格 3/4/5）。
    const useAi = aiRank >= manualRank
    const iconRank = Math.min(3, Math.max(1, useAi ? aiRank : manualRank))

    const id = String(clusters.length)
    const record = {
      id,
      count: list.length,
      lat: latOfMercatorNorth(north),
      lon: east * 180 / MERCATOR_WORLD,
      iconFamily: useAi ? 'ai' : 'manual',
      iconRank,
      counts: { ai: aiCount, manual: list.length - aiCount },
    }

    clusters.push(record)
    clusterById.set(id, record)
    hidden += list.length

    for (const item of list) memberIndex.set(item.key, id)
  }

  const plan = {
    cellM: cell.cellM,
    band: cell.band,
    memberIndex,
    clusters,
    clusterById,
    stats: { cellM: cell.cellM, clusterCount: clusters.length, hidden, singles },
  }

  clusterPlanCache = { band: cell.band, keyHash, pinnedHash, plan }
  clusterStats.cellM = cell.cellM
  clusterStats.clusterCount = clusters.length
  clusterStats.hidden = hidden
  clusterStats.singles = singles

  return plan
}

/** 聚合读数（DEV 自检 / `window.__qatarLayers.clusters` 用；不是业务数值） */
const clusterStats = reactive({ cellM: 0, clusterCount: 0, hidden: 0, singles: 0, drawn: 0 })

/**
 * 簇标的排布：给定簇内点数与 icon 的屏显边长，算出**图钉右上的数字角标**怎么摆。
 *
 * 反解顺序（这是"显示不全"的根治点）：
 *   ① 圆底直径按位数递增：1 位 26 / 2 位 32 / 3 位 38 / 4 位 44 px；
 *   ② 可用宽度 = 直径 − 左右留白 − 数字间距合计；
 *   ③ 数字字高 = 可用宽度 ÷（Σ 各数字的字形宽高比 ÷ 0.4875）—— 于是"数字总宽恰好排进圆底"，
 *      再夹到 [10, 17] px（太小读不清、太大压过圆底）；
 *   ④ 逐位中心 x 按**实测字宽**累加得到（"1" 比 "8" 窄，不会排出空档）。
 *
 * @param {number} count 簇内点数
 * @param {number} iconPx icon 的屏显边长（设备像素；病害与巡检图钉同尺寸，但按族取值更稳）
 * @returns {{digits: number[], badgeD: number, quadPx: number, centres: number[],
 *            badgeCx: number, badgeCy: number}}
 */
const layoutClusterBadge = (count, iconPx) => {
  const safe = Math.max(0, Math.round(Number(count) || 0))
  const digits = String(safe).split('').map((ch) => Number(ch)).filter((d) => Number.isInteger(d))
  const list = digits.length ? digits : [0]
  const n = list.length
  const ratios = list.map((d) => CLUSTER_DIGIT_WIDTH_RATIO[d] ?? CLUSTER_DIGIT_WIDTH_RATIO[0])
  const sumRatio = ratios.reduce((sum, r) => sum + r, 0) || CLUSTER_DIGIT_WIDTH_RATIO[0]
  const badgeD = CLUSTER_BADGE_BASE_PX + CLUSTER_BADGE_STEP_PX * (n - 1)
  const avail = Math.max(6, badgeD - CLUSTER_BADGE_PAD_PX - CLUSTER_DIGIT_TRACKING_PX * (n - 1))
  // 字宽 = 字形宽高比 × 字高 ÷ 0.4875 ⇒ Σ字宽 = 字高 × (Σ比值 ÷ 0.4875) ≤ avail
  const digitPx = Math.min(
    CLUSTER_DIGIT_MAX_PX,
    Math.max(CLUSTER_DIGIT_MIN_PX, avail * CLUSTER_DIGIT_HEIGHT_RATIO / sumRatio)
  )
  const quadPx = digitPx / CLUSTER_DIGIT_HEIGHT_RATIO
  const widths = ratios.map((r) => r * quadPx)
  const total = widths.reduce((sum, w) => sum + w, 0) + CLUSTER_DIGIT_TRACKING_PX * (n - 1)
  const centres = []
  let cursor = -total / 2

  for (const w of widths) {
    centres.push(cursor + w / 2)
    cursor += w + CLUSTER_DIGIT_TRACKING_PX
  }

  return {
    digits: list,
    badgeD,
    quadPx,
    centres,
    // 角标圆心相对"图钉锚点"的偏移（见常量区的取值口径）
    badgeCx: iconPx * 0.5 - badgeD * CLUSTER_BADGE_INSET_RATIO,
    badgeCy: iconPx * CLUSTER_BADGE_TOP_RATIO - badgeD * 0.5,
  }
}

/**
 * 簇 → 叠加层要素：**一个已有的图钉 icon + 右上角一个数字角标**（★2026-09-25 改版）。
 *   · icon：直接复用图集里的病害图钉（`sprite` 格 0/1/2）或巡检图钉（`sprite-manual` 格 3/4/5），
 *     由 `record.iconFamily` / `record.iconRank` 决定 —— **与单点用的是同一批图片**，
 *     **底边贴锚点**的 billboard，簇心 = 图钉尖；
 *   · `cluster-badge`（码 12 → 图集第 6 格）：数字角标的圆底，**中心锚定** + 像素偏移；
 *   · `cluster-digit`（码 13+d → 图集 7+d 格）：数字本身，同样中心锚定 + 偏移（居中于圆底）；
 *   · 三者共用 **同一个 `featureId`（`cluster:<id>`）** ⇒ 点 icon、点角标、点数字都命中同一簇
 *     （拾取端 `globeBridge` 把 `cluster:` 作为最高优先级，见其 `priorityOf`）；
 *   · drawLayer：icon **2** / 圆底 **3** / 数字 **4** ⇒ 数字永远在最上（同组内按层级从小到大画）。
 */
const clusterFeatures = (plan) => {
  const out = []

  for (const record of plan.clusters) {
    const isManual = record.iconFamily === 'manual'
    const iconPx = isManual ? MANUAL_MARKER_PX : DISEASE_MARKER_PX
    // 病害与巡检两族都用 0/1/2 当"格内序号"（引擎里 7+序号 才落到巡检那三格）
    const iconCell = Math.min(2, Math.max(0, (record.iconRank || 1) - 1))
    const layout = layoutClusterBadge(record.count, iconPx)
    const featureId = `cluster:${record.id}`
    const base = {
      lat: record.lat,
      lon: record.lon,
      sizeZ: 0,
      yaw: 0,
      color: CLUSTER_COLOR,
      alpha: 1,
      lift: CLUSTER_LIFT_M,
      featureId,
    }

    // ① icon：复用既有病害/巡检图钉（簇心 = 图钉尖，与单点图钉同一套落点口径）
    out.push({
      ...base,
      sizeX: iconPx,
      sizeY: iconPx,
      shape: isManual ? 'sprite-manual' : 'sprite',
      sprite: iconCell,
      drawLayer: 2,
    })

    // ② 数字角标圆底（摆到 icon 右上角）：圆盘填色 = 该档图钉的颜色（码 40+序号 → 图集 17+序号）
    out.push({
      ...base,
      sizeX: layout.badgeD / CLUSTER_BADGE_CIRCLE_RATIO,
      sizeY: layout.badgeD / CLUSTER_BADGE_CIRCLE_RATIO,
      shape: 'cluster-badge',
      sprite: iconCell,
      offsetX: layout.badgeCx,
      offsetY: layout.badgeCy,
      drawLayer: 3,
    })

    // ③ 逐位数字（居中排在圆底里；墨色随圆底深浅切换，见 clusterDigitInkOf）
    for (let i = 0; i < layout.digits.length; i++) {
      out.push({
        ...base,
        sizeX: layout.quadPx,
        sizeY: layout.quadPx,
        shape: 'cluster-digit',
        color: clusterDigitInkOf(record.iconRank),
        sprite: layout.digits[i],
        offsetX: layout.badgeCx + layout.centres[i],
        offsetY: layout.badgeCy,
        drawLayer: 4,
      })
    }
  }

  clusterStats.drawn = out.length

  return out
}

/**
 * 点一个聚合簇 → **钻进这一簇**（当前视距 × 0.45，下限 250 m）。
 * 簇心位置来自聚合方案本身（不是屏幕坐标反算），所以落点永远在簇心上。
 *
 * @returns {{id: string, lat: number, lon: number, count: number, distance: number}|null}
 */
export const focusCluster = (clusterId) => {
  const id = String(clusterId ?? '').replace(/^cluster:/, '')
  const plan = activeClusterPlan || buildClusterPlan()
  const record = plan?.clusterById?.get(id)

  if (!record) return null

  const actions = getGlobeActions()
  const metrics = readOverlayMetrics()
  const distance = Math.max(250, Math.round((metrics?.distance || 2000) * 0.45))

  if (!actions?.goToState) return null

  try {
    actions.goToState(record.lat, record.lon, 55, 0, distance)
  } catch (error) {
    layersState.error = String(error?.message || error)

    return null
  }

  return { id, lat: record.lat, lon: record.lon, count: record.count, distance }
}

/** 聚合读数（DEV 自检用；`drawn` = 徽标 + 数字的实例数） */
export const clusterState = () => ({ ...clusterStats, band: lastPushedClusterBand })

/** 叠加层的推送顺序（拾取优先级与 useCockpit 的历史顺序保持一致：越靠后越"上面"） */
const OVERLAY_ORDER = ['road', 'special', 'disease', 'manual', 'heat']

/** 按开关拼出**只含已打开图层**的要素数组（顺序与 useCockpit 一致，便于拾取优先级不变） */
export const buildVisibleFeatures = () => {
  const out = []
  const counts = { heat: 0, disease: 0, manual: 0, facility: 0, special: 0, road: 0, lamp: 0, cluster: 0 }

  // ★2026-09-25：**先定聚合方案，再装配图层** —— 病害点/巡检点的循环里要按它跳过"被簇吸收的点"
  //   （方案只在这里连算一次，两个图层共用同一份，不会各算一套）。
  activeClusterPlan = buildClusterPlan()

  for (const key of OVERLAY_ORDER) {
    if (!layersState[key]) continue

    const list = LAYER_BUILDERS[key]()
    const before = out.length

    out.push(...list)
    counts[key] = out.length - before
  }

  // ★ 第五轮：`counts.facility` 恒为 0（设施点位层已从叠加层移除，只保留 3D 模型）。
  //   这里显式留一行，是为了让"读数为什么是 0"在代码里看得见，而不是靠推断。
  counts.facility = 0

  // ★2026-09-25：**聚合簇的徽标 + 数字**（压在病害点/巡检点之上；点它即钻进这一簇）。
  //   放在图层循环之后 = 拾取优先级上"簇"排在所有单点之后（与 `pickGlobeOverlay` 里
  //   `cluster:` 最高优先级那条口径一致）。
  const clusters = clusterFeatures(activeClusterPlan)

  if (clusters.length) out.push(...clusters)

  counts.cluster = clusters.length

  // ★第八轮：**路灯亮灯光晕**（白天为空数组 ⇒ 白天不亮；坏灯不在此列）——
  //   它挂在"设施 3D 通道"的开关口径上（不是独立的图层开关），所以放在循环之外。
  const lamps = lampGlowFeatures()

  if (lamps.length) out.push(...lamps)

  counts.lamp = lamps.length

  return { features: out, counts }
}

let applying = false
let lastRibbons = -1
let retryTimer = null
/** 最近一次**真正推给引擎**的那批要素（DEV 自检/验收读数用，见文件末尾的 `window.__qatarLayers`） */
let lastPushedFeatures = []

/**
 * 最近一次推送里**带 `emphasis: 'pulse'` 的 featureId**（去重；`pulseIds()` 读它）。
 *
 * ★ 第八轮口径：**只可能有一个**（全场景唯一的"闪烁归属"，见 `cockpitState.pulseKind/pulseId`）。
 *   第七轮那种"563 个病害点全量呼吸"已经取消（用户原话：「不是一堆闪烁」），所以
 *   "带 pulse 的要素" = "正在闪的那一个"，本函数可以直接由推送反查，无需再对照选中字段。
 */
let lastSelectionIds = []

/** 推送里带 pulse 的 featureId（= 当前正在闪的那一个；未选中 ⇒ 空数组） */
const selectionIdsIn = (features) => {
  const ids = new Set()

  for (const feature of features || []) {
    if (feature?.emphasis === 'pulse') ids.add(String(feature?.featureId ?? ''))
  }

  return [...ids]
}

/**
 * `shape` / `emphasis` 分布（与 `useCockpit.summarizeContract` 同一口径）——`dot` 圆点 /
 * `band` 圆角带 / `none` 未标形状（必须为 0）；`pulse` = 带 `emphasis: 'pulse'` 的实例数。
 *
 * ★ 第八轮口径：`pulse` 常态是 **0 或 1** —— 全场景唯一的"闪烁归属"（`pulseKind/pulseId`）：
 *   点病害 ⇒ 1（那一个病害点）、点路网 ⇒ 1（那一段色带）、点设施/巡检 ⇒ 1。第七轮那种
 *   "563 个病害点全量呼吸"已经取消（用户原话：「不是一堆闪烁」），所以这里不再有底噪，
 *   `contract().pulse` 与 `pulseIds()` 是同一个数。
 *
 * 为什么本文件也要算：本侧做的是**按开关过滤后的替换式重推**，`ribbons` / `byPrefix` 都会被
 * `mirrorCounts` 改写成"真正推上去的那批"，若 `contract` 不跟着改，它就会停在
 * `useCockpit` 上一次**全量**推的统计上（关掉的图层仍被计数），读数与地图不一致。
 * `useCockpit` 里那个同名函数是私有的（不能 import），所以这里是同口径的小实现。
 */
const summarizeContract = (features) => {
  const out = {dot: 0, band: 0, sprite: 0, ring: 0, lamp: 0, cluster: 0, none: 0, pulse: 0}

  for (const item of features || []) {
    if (item?.shape === 'dot') out.dot += 1
    else if (item?.shape === 'band') out.band += 1
    // ★2026-09-25：人工巡检图钉与病害图钉同属"图片标记"一格（两者都是 sprite，
    //   只是落图集不同段格）；聚合徽标/数字自成一格（`cluster`）—— 既有五种口径一个都没动。
    else if (item?.shape === 'sprite' || item?.shape === 'sprite-manual') out.sprite += 1
    else if (item?.shape === 'ring') out.ring += 1
    // ★第八轮：路灯亮灯光晕（`shape: 'lamp'`）自成一档 —— 既有五种口径一个都没动，
    //   它只在这个读数里多出一格（白天恒为 0，因为白天根本不推这类要素）。
    else if (item?.shape === 'lamp') out.lamp += 1
    else if (item?.shape === 'cluster-badge' || item?.shape === 'cluster-digit') out.cluster += 1
    else out.none += 1

    if (item?.emphasis === 'pulse') out.pulse += 1
  }

  return out
}

const mirrorCounts = (features) => {
  const base = cockpitState.overlay

  if (!base) return

  // ★ 只改"描述这批要素"的读数字段，**不动 sample** —— 验收按 `overlay.sample.heat[0]` 的
  //   `alpha` / `sizeY` / `featureId` 断言"路网是 α 一致的面覆盖"，那份样本由 useCockpit
  //   推的那批要素留痕，必须保持原样（本侧的过滤推送不许改写它）。
  //   `contract` 则必须跟着改：它描述"现在推给引擎的这批要素"，不改就会停在 useCockpit
  //   上一次**全量**推的统计上（被关掉的图层仍被计数），读数与地图不一致。
  cockpitState.overlay = {
    ...base,
    ribbons: features.length,
    byPrefix: countByFeaturePrefix(features),
    contract: summarizeContract(features),
  }
}

const scheduleApply = () => {
  if (retryTimer) return

  retryTimer = window.setTimeout(() => {
    retryTimer = null
    applyLayers()
  }, 60)
}

export const applyLayers = async () => {
  if (applying) return layersState.error ? false : true

  applying = true

  try {
    const { features, counts } = buildVisibleFeatures()
    let ok = false

    try {
      ok = await setGlobeOverlay({ markers: [], ribbons: features })
    } catch (error) {
      layersState.error = String(error?.message || error)
      ok = false
    }

    if (!ok) {
      // 引擎还没起来（与 useCockpit 同一套重试口径：500ms 一次，最多 60s）
      layersState.error = '引擎尚未启动'
      scheduleApply()

      return false
    }

    layersState.error = ''
    layersState.applied += 1
    layersState.counts = counts
    layersState.lastRibbons = features.length
    lastRibbons = features.length
    lastPushedFeatures = features
    lastSelectionIds = selectionIdsIn(features)
    // ★2026-09-25：记下这一批用的是哪个"格边长档位" —— 缩放轮询靠它判断要不要重推
    lastPushedClusterBand = activeClusterPlan?.band ?? null
    mirrorCounts(features)

    // ★ 设施 3D 模型通道：与叠加层在**同一次重推**里同步 ——
    //   图层开关（facility/special）、2D↔3D 切换、台账到位都汇到这一处裁决，
    //   不会出现"2D 贴地符号关了、3D 模型还站着"这种半截状态。
    try {
      await syncFacilityModels()
    } catch (error) {
      facilityModelState.error = String(error?.message || error)
    }

    return true
  } finally {
    applying = false
  }
}

export const toggleLayer = (key) => {
  if (!LAYER_KEYS.includes(key)) return layersState[key]

  layersState[key] = !layersState[key]
  applyLayers()

  return layersState[key]
}

export const setLayer = (key, value) => {
  if (!LAYER_KEYS.includes(key)) return

  layersState[key] = Boolean(value)
  applyLayers()
}

/**
 * 接管 `useCockpit` 的叠加层重推：它一推全量，本侧就**再过滤一次**。
 * 必须在组件 setup 作用域里调用（watch 随组件卸载停止）。
 *
 * ★ 第四轮追加的三条 watch（都是"该重推了"的信号，不引入任何新数据流）：
 *   · 3D ↔ 2D：设施模型只在 3D 显示（通道被 GBuffer 裁掉），所以要跟着重推/清空；
 *   · `cockpitState.qaFacilities`：台账到位（首次取数可能晚于叠加层首推）；
 *   · 作用域销毁：离开大屏时把设施要素**清一次**，别留给 `/#/globe` 的 GLB 占位通道。
 */
export const bindLayerSync = () => {
  watch(() => cockpitState.overlay?.ribbons, (n) => {
    if (applying || !n) return
    // 计数与自己写的一致 ⇒ 那就是自己刚写的（或全开时与 useCockpit 全量等价），不必重推
    if (n === lastRibbons) return

    applyLayers()
  })

  /**
   * ★ 第七轮：**选中态一变就重推**（列表 ↔ 地图联动的地基）。
   *
   * 为什么不能只靠上面那条"按条数判断"的 watch："选中某个路段/病害/设施"**不改变要素条数**
   * （色带还是那么多条、点还是那么多颗），所以 `overlay.ribbons` 与 `lastRibbons` 相等、
   * 上面那条 watch 会直接 return —— 选中态就推不到引擎上（大屏上表现为"点了没反应"）。
   * 这里直接盯**选中字段**（一个业务字段都不新增）：
   *   `qaSegment`（路段/道路）/ `riskId`（病害点）/ `qaDevice`（设施、特殊设施）/ `qaManual`（巡检点）
   *   —— 静态选中样式（提亮 + α）用它们；
   *   `pulseKind` + `pulseId`（★第八轮新增的**唯一闪烁归属**，只由用户点选动作写入）
   *   —— 决定"哪一个在闪"。两者都变了都要重推。
   */
  watch(
    () => [
      cockpitState.qaSegment,
      cockpitState.riskId,
      cockpitState.qaDevice,
      cockpitState.qaManual,
      cockpitState.pulseKind,
      cockpitState.pulseId,
    ].map((v) => String(v || '')).join('|'),
    () => applyLayers()
  )

  // 2D ↔ 3D（`navigationMode` 是引擎 UI 里的 vue atom，经 `getGlobeUI()` 可响应）
  watch(is3dNow, () => {
    applyLayers()
  })

  // 台账（`/qa/facility/points`）到位：晚一拍也能补上模型
  watch(() => cockpitState.qaFacilities, () => {
    applyLayers()
  })

  /**
   * ★第八轮：**路灯照明**自检（用户要求「白天不亮灯、晚上亮灯」）。
   * ★第九轮：口径改为"跟引擎发布的光照状态"（`sunHeight`），自检周期从 60 s 收紧到
   *   `LIGHT_POLL_MS`（2 s，理由见该常量的注释）。
   *
   * 为什么仍是定时器而不是 `watch`：地图时间**按真实时间走**（`UISystem.update` 里
   * `mapTime += delta * 1000 * multiplier`），"太阳落山"那一刻没有任何响应式字段会变化；
   * 而且 `getGlobeUI()` 在引擎启动前是 null，`watch(读引擎 atom)` 那种写法首帧注册不到依赖
   * 就永远不再触发（本项目踩过同类坑）。定时器对"字段有没有、引擎起没起"都无所谓。
   * 每轮成本：读一个 number（读不到才退回 SunCalc），**只有状态真的变了**才重推叠加层。
   */
  refreshLighting()
  lightPollTimer = window.setInterval(() => {
    if (!startedForLighting) return

    refreshLighting()
  }, LIGHT_POLL_MS)

  /**
   * ★2026-09-25：**聚合档位自检**（缩放跨档时自动重推叠加层）。
   *
   * 为什么需要它：聚合的"格边长（米）"是**视距的函数**（`CLUSTER_CELL_PX × metersPerPixel`）。
   * 用户滚轮缩放时，没有任何业务字段会变化 —— 不主动查一下，簇就永远停在上一档
   * （表现为"缩远了还是一片散点、或者拉近了还挂着大徽标"）。
   *
   * 为什么用定时器而不是 `watch`：引擎那边的 `getOverlayMetrics()` 是**按需 getter**
   * （不动引擎热路径，见 `UIActions.getOverlayMetrics` 的注释），没有响应式依赖可 watch；
   * 而且 `getGlobeActions()` 在引擎起来前是 null，`watch` 首帧注册不到依赖就再不触发。
   * 每轮成本：一次 getter + 一次 `Math.log2`，**只有跨档才重推**（档位按 1/6 个八度量化）。
   */
  clusterPollTimer = window.setInterval(() => {
    if (!startedForLighting) return

    const cell = clusterCellOf(readOverlayMetrics())

    if (!cell) return
    if (lastPushedClusterBand === null || cell.band === lastPushedClusterBand) return

    applyLayers()
  }, CLUSTER_POLL_MS)

  onScopeDispose(releaseFacilityModels, true)
  onScopeDispose(stopLightPoll, true)

  // 本侧在挂载时先自己跑一次：路由来回切时（叠加层未必会重推）模型也能立刻恢复
  scheduleApply()
}

// ---------------------------------------------------------------------------
// 设施 3D 模型（卡塔尔台账 438 台 → **程序化原型**）
//
// ★ 第四轮改口径（本段是改动重点，改之前先读）
//   改造前：本文件里有一张私有小表 `DEVICE_MODEL`（`device_type` → 引擎 GLB 占位名
//     `utilityPole` / `transmissionTower` / `adColumn`），且**只**由顶栏「设施模型」按钮手推。
//   现在（需求：把设施台账接到 3D 模型通道上）：
//     · 映射表**整体搬进 `./facilitySymbols.js`** —— 那是"唯一真值源"，高度/朝向/规格的
//       默认值（缺值回退）全部集中在那一处；本文件不再写任何"哪个类型用什么模型"的判断；
//     · 推不推**由卡塔尔图层开关 + 当前 2D/3D 决定**（`facility` 或 `special` 开 && 3D ⇒ push；
//       否则 ⇒ clear），顶栏按钮降级为"手动总闸"（默认开，见 `facilityModelState.manual`）；
//     · 朝向来自**所属路段折线的局部切线**（接口无 heading 字段），
//       `rotation = atan2(-dz, dx) + yawOffsetDeg`，口径见 bridge 契约 / facilitySymbols 文件头；
//     · 朝向索引与要素结果都**按对象引用缓存**（`useCockpit` 每次取数都换新对象）⇒
//       图层来回切换、2D↔3D 来回切**不会重算几何、更不会每帧算**。
//
//   ★ 第五轮追加：**路口红绿灯**（`./trafficLightMock.js`）拼进同一条通道 ——
//     台账里没有"信号灯"这类设备（`/qa/facility/points` 438 台里 0 台），灯是
//     **mock 点位 + 真实路网几何**推出来的示例点位（真路口 = 被 ≥3 段共用的端点）。
//     它由 `facilityModelFeatures()` 在台账要素之后拼进同一个数组，因此：
//       · 与台账 `mode`（facility / special 图层并集）**无关**，只要这一层在推就一起推；
//       · `pushed` / `features` = **通道要素总数，含灯**（另给 `ledgerPushed` / `trafficLights`
//         两个分项，HUD 既有读数名一个都没改）；
//       · 关图层 / 切 2D 走同一次 `clearGlobeFacilities()` ⇒ **不会残留灯杆**；
//       · 缓存身份含 `qaNetwork` ⇒ 路网换了，灯必然重算（灯的位置与朝向全来自路网折线）。
//     ⚠️ 灯的 `rotation` 是**灯面朝向**口径（引擎实例 yaw、灯面朝来车），与台账那套
//        "模型 +X 沿路"的 bearing 口径**不同** ⇒ 原样透传，**绝不再换算一次**。
//
//   ★ 引擎侧现状（**已落地，别再当"没落地"读** —— 2026-09-22 起 `FacilityInstances`
//     同时接受两类模型键）：
//       ① 引擎资源库已登记的 GLB 名（`FacilityModelNames`）：… + `trafficLight` + `streetLight`；
//       ② 程序化原型名（`FacilityArchetypeNames`，8 个）：lampPole / lampDualPole / cctvPole /
//          ptzPole / gantry / platePole / cabinet / dmsSign（几何程序化生成、不依赖外部资产）。
//     本侧传出去的模型名与这两份白名单**逐字一致**（离线核对过 8 个原型名 + trafficLight +
//     streetLight）。所以 `getGlobeFacilityState().groups` 应当**逐组都有实例数**；
//     真出现某组为空，先查引擎侧是否改了名，**不要先改本侧**。
//   ★ 因此 `available`（HUD 的置灰判定）**只**表示**引擎通道本身调用失败**（动态 import 抛错），
//     **不**表示"某个模型名解析不出来"。
//   ★ 状态色：模型通道没有逐实例颜色，所以**模型上不染状态色**（不碰材质/shader，那属引擎侧）；
//     状态色继续由 `facility:` / `special:` 贴地符号承担；模型这批的 warning/fault/offline
//     **数量**写进 DEV 读数（`facilityModelState.modelStatus`），供后续模型染色阶段对齐。
// ---------------------------------------------------------------------------

/** 当前是不是 3D（引擎 `navigationMode`：`2 = Slippy` 栅格俯视 = 2D）。
 *  口径与 `useQatarDemo.is3d` 一致；`getGlobeUI()` 读的是 vueUIRegistry 的 ref ⇒ 可响应。 */
export const is3dNow = () => {
  const mode = getGlobeUI()?.atoms?.navigationMode?.value

  return mode === undefined || mode === null ? true : mode !== NAV_MODE_SLIPPY
}

// ---- 一次性预计算 + 引用缓存（绝不每帧算）--------------------------------
/** 朝向索引缓存：`useCockpit.loadQaNetwork` 每次取数都会换一个新的 `qaNetwork` 对象 */
let headingIndexCache = { network: null, index: null }
/** 要素结果缓存：按"设施数组引用 + 路网引用 + 索引引用 + 图层并集口径"失效 */
let featureResultCache = { facilities: null, network: null, index: null, mode: null, result: null }

const headingIndexOf = (network) => {
  if (headingIndexCache.network !== network) {
    headingIndexCache = { network, index: buildRoadHeadingIndex(network?.items || []) }
    // 路网换了 ⇒ 朝向全变（红绿灯的位置/朝向也全部来自路网）⇒ 要素结果必须整体失效
    featureResultCache = { facilities: null, network: null, index: null, mode: null, result: null }
  }

  return headingIndexCache.index
}

/**
 * ★第八轮（用户：「设施的大小统一加大一倍」）：**进 3D 通道的设施模型统一 ×2**。
 *
 * 为什么放在这一处（`facilityModelFeatures()` 的出口）：台账 438 台 + 路口红绿灯**全部**
 * 从这一个数组出去，改一行就"统一"生效，不会出现"台账那批放大了、灯那批没放大"的半截状态；
 * `facilitySymbols.FACILITY_SYMBOLS[].scale` 仍保持原义（它是"原型按真实米构造 ⇒ 恒为 1"
 * 的**标定值**，不是显示尺寸），所以以后要再调大小，**只动这一个常量**。
 *
 * 原型脚底烘焙在 y=0（`lift=0`）：放大后模型是"原地长高长宽"，底座仍贴地，
 * 引擎那侧 `height - feetOffset * scale + lift` 也是同一口径（见 `FacilityInstances.ts`）。
 */
export const FACILITY_MODEL_SCALE = 2

// ---------------------------------------------------------------------------
// ★第八轮：路灯"白天不亮 / 晚上亮灯"——光晕要素（叠加层通道）
// ---------------------------------------------------------------------------
/** 路灯原型（`facilitySymbols` 的 `archetype`）：单臂 / 双臂 —— 只有这两类是"路灯" */
const LAMP_ARCHETYPES = new Set(['streetLight', 'lampDualPole'])
/**
 * **坏灯（不亮）**的状态取值。台账 `status` 实测四值：`normal` / `warning` / `fault` / `offline`
 * （见 `/qa/facility/status.summary.status_dist`）。这里把 `fault`（故障）与 `offline`（离线/失联）
 * 视为"坏了 ⇒ 不亮"；`warning` 是**降级但仍在工作**（亮度/时长异常），照常亮 —— 口径写清，
 * 免得以后有人问"warning 的灯到底亮不亮"。
 */
const LAMP_DEAD_STATUS = new Set(['fault', 'offline'])
/** 光晕的屏显边长（px；`shape: 'lamp'` 是屏幕恒定尺寸的 billboard，缩放到哪一级都一样大） */
const LAMP_GLOW_PX = 46
/** 灯光颜色（暖黄）与亮度：亮度再乘状态无关的常数，只由"是不是晚上"决定画不画 */
const LAMP_GLOW_COLOR = [1.0, 0.85, 0.52]
const LAMP_GLOW_ALPHA = 0.92

// ---------------------------------------------------------------------------
// ★第九轮：灯头落点（用户：「设施的这个光亮位置还需要调整一下」）
// ---------------------------------------------------------------------------
/**
 * **灯头（灯罩）在模型局部坐标里的落点**（单位：模型局部米，×`feature.scale` 后才是世界米）。
 *
 * ★ 实测来源：`local/脚本/research/measure_lamp_head.py`（读 `/models/streetLight/streetLight.glb`
 *   的 POSITION 顶点，不凭感觉写数）：
 *   · 模型整体 bbox = x[-1.1222, 1.1222] × y[0, 8.0000] × z[-0.2876, 0.2876]（脚底 y=0，
 *     与 `facilitySymbols` 里 `nominalHeightM: 8` 的注释一致）；
 *   · **模型原点不在杆轴上**：杆根（y ≤ 2 m 的 30 个顶点）质心在 (x=+0.8763, z=-0.0049)
 *     ⇒ 原点离杆轴 0.8763 m。所以"把光晕挂在设备点位正上方"本身就不是杆顶。
 *   · 取顶部顶点（y > 0.8×8 = 6.4 m，139 个），按 x 的**最大间隙**（-0.4894 → 0.0483，
 *     0.538 m）切一刀：外侧那段（62 个顶点）就是灯罩体块
 *       bbox x[-1.1222, -0.4894]  y[7.4294, 8.0000]  z[-0.2876, 0.2876]
 *       尺寸 0.633 × 0.571 × 0.575（近正方体的盒状灯具，z 向比横臂的 0.368 更宽 ⇒ 是灯罩）
 *     ⇒ 包围盒中心 = (dx, dy, dz) = (-0.8058, 7.7147, 0.0000)。
 *   · 即：灯头在**横臂末端**，比杆轴往 -X 方向悬挑 1.68 m（最外沿 2.00 m），
 *     且比"杆顶"低（灯罩上沿 y=8.0，下沿 7.43 —— 而杆顶弯头也在 7.55~7.79）。
 *
 * ★ 为什么用"包围盒中心"而不是"离杆轴最远的那个顶点"：光晕是 46 px 的柔光面片，
 *   要罩住**整块灯罩**；取最外沿顶点会让光斑挂在灯罩外侧的空中。
 *
 * ★ 未实测的原型（`lampDualPole`，双臂）：台账实测 **0 命中**，且引擎侧它是**程序化原型**
 *   （`FacilityArchetypes.buildLampDualPole`，不是本 GLB），没有顶点可量 ⇒ **不照搬单臂的偏移**，
 *   退回旧口径（杆轴 + 名义高度 12 × 0.93 = 11.16 m 局部）。`measured` 字段把这件事写在数据上。
 */
const LAMP_HEAD_LOCAL = {
  streetLight: { dx: -0.8058, dy: 7.7147, dz: 0.0000, measured: true },
  lampDualPole: { dx: 0, dy: 12 * 0.93, dz: 0, measured: false },
}

/** 某个路灯原型的灯头局部偏移（表里没有就按"杆轴 + 名义高度 ×0.93"，与旧口径一致） */
const lampHeadLocalOf = (model, symbol) => LAMP_HEAD_LOCAL[model] ||
  { dx: 0, dy: (Number(symbol?.nominalHeightM) || 8) * 0.93, dz: 0, measured: false }

/** 灯头离地高度（米；光晕的 `lift`）= 灯头局部 y × 设施统一缩放 */
const lampHeadHeightM = (symbol, model) => Math.max(
  1,
  lampHeadLocalOf(model || symbol?.archetype, symbol).dy * FACILITY_MODEL_SCALE
)

/**
 * 灯头落点 → 经纬度：把**模型局部**偏移按实例朝向转到引擎的 (北, 东) 米，再换算回经纬度。
 *
 * ① 旋转口径 = **引擎实例着色器**（`resources/shaders/instanceGeneric.vert`）对模型顶点
 *    做的那件事，逐字照抄：
 *      `transformedPosition.xz = rotate2d(instanceRotation) * position.xz`
 *    ⚠️ **GLSL 的 mat2 是列主序**：`mat2(c, -s, s, c)` 的两个列是 (c,−s) 与 (s,c)，
 *      展开成**行**是 `[c s; −s c]` ⇒ 真正生效的是
 *        `north' = cos·x + sin·z`、`east' = −sin·x + cos·z`
 *      （引擎世界 x = 北、z = 东，见 `globeRibbonGeom.mercatorLocal` 与
 *      `FacilityInstances` 的 `MathUtils.degrees2meters`）。
 *      ★2026-09-25 修正：这里原先写的是"教科书式"的 `north' = cos·x − sin·z`（= 上面那个
 *      矩阵的**转置**）—— 恰好是把旋转**反向**用了一遍。对沿路对称的东西看不出来，
 *      但路灯的横臂只朝一侧（局部 −X）⇒ 光晕被甩到杆子的**另一侧**：
 *      用户看到的就是「光亮定位不对，我要在建模的灯的那个位置亮」。
 *    为什么照抄着色器而不是"按契约角反推"：契约角是 `atan2(-dz, dx)`（见 `resolveFacilityHeading`），
 *    它把"东"分量取了负号 —— 对**沿路对称**的色带（两端互换无所谓）看不出差别，
 *    但对**不对称的模型**（路灯的横臂只朝一侧）就会把光晕甩到马路对面。跟着渲染走才是稳的。
 * ② 米→度**必须复用共享几何**：引擎的水平坐标是**墨卡托米**（该纬度上比真米长 1/cos(25.3°) ≈ 1.107），
 *    而模型顶点正是直接被加在这个坐标系上的（`FacilityInstances`：`+= instancePosition`）
 *    ⇒ 偏移也必须在同一坐标系里加，否则纬度一变光晕就与模型分开。
 *
 * @returns {{lat: number, lon: number}} 灯头所在经纬度
 */
const lampHeadLatLon = (lat, lon, rotation, model, symbol, scale) => {
  const head = lampHeadLocalOf(model, symbol)
  const s = Number.isFinite(scale) ? scale : FACILITY_MODEL_SCALE
  const ox = head.dx * s
  const oz = head.dz * s
  const cos = Math.cos(Number(rotation) || 0)
  const sin = Math.sin(Number(rotation) || 0)
  const north = mercatorNorth(lat) + (cos * ox + sin * oz)
  const east = mercatorEast(lon) + (-sin * ox + cos * oz)

  return { lat: latOfMercatorNorth(north), lon: east * 180 / MERCATOR_WORLD }
}

/**
 * 路灯亮灯光晕要素（`featureId: lamp:<device_code>`）。
 *
 * 口径（用户要求「白天不亮灯、晚上亮灯、坏的路灯不亮」）：
 *   · **白天直接不推**（`lightingState.isNight === false`）⇒ 地图上一个光晕都不会画；
 *   · 晚上给每根**在 3D 通道范围内的**路灯推一个光晕，位置 = **灯头**（不是杆位！）、
 *     高度 = 灯头高度（`lift`，米）⇒ 光晕正好罩在灯罩上，见 `LAMP_HEAD_LOCAL` 的实测注释；
 *   · **坏灯不推**（`fault` / `offline`）⇒ 夜里它就是黑的；
 *   · 与 3D 设施模型**同一个开关口径**（`facilityModelBlockReason()`：图层关/切 2D/关总闸都不推）
 *     —— 不然会出现"模型没了、光晕还挂在天上"。
 *
 * ★ 要素来源 = `facilityModelFeatures(scope)`（**与模型同源**）：它已经按同一份台账、同一个朝向推算
 *   （`resolveFacilityHeading`）、同一个缩放出口（`× FACILITY_MODEL_SCALE`）算好了每根杆的
 *   `lat/lon/rotation/model/scale`，`featureId = facility-model:<device_code>`。
 *   光晕直接在这些要素上做偏移 ⇒ 光晕与模型**不可能各算一套**（这正是"光晕浮在弯头旁边"的根因：
 *   老实现自己拿台账点位 + 固定高度重算了一遍，既没管朝向也没管原点不在杆轴上）。
 *   `status`（坏灯判定）仍回台账查 —— 那条口径不许改（`fault`/`offline` 不亮、`warning` 照常亮）。
 *
 * 为什么用 `shape: 'lamp'`（程序化 billboard）而不是贴地圆点：贴地要素的尺寸是**米**，
 * 在 2000 m 视距下 46 m 才能有 46 px、而 4 m 的灯头圆点只有 1~2 px（看不见）；
 * billboard 是屏幕恒定像素，任何缩放级别都看得见，且面片以锚点为中心 ⇒ 就贴在灯头上。
 */
const lampGlowFeatures = () => {
  if (!lightingState.isNight) return []
  if (facilityModelBlockReason()) return []

  // 图层并集口径与 `syncFacilityModels()` **逐字一致**（facility 层 = 全量；只开 special = 9 类）
  const scope = layersState.facility ? 'all' : 'special'
  /** `device_code → 台账行`：坏灯判定（`status`）与符号回退都用它 —— 台账是这两件事的唯一来源 */
  const ledgerByCode = new Map()

  for (const row of cockpitState.qaFacilities?.items || []) {
    ledgerByCode.set(String(row?.device_code ?? ''), row)
  }

  const out = []

  for (const feature of facilityModelFeatures(scope).features) {
    const model = String(feature?.model || '')

    if (!LAMP_ARCHETYPES.has(model)) continue

    const code = String(feature?.featureId || '').replace('facility-model:', '')
    const row = ledgerByCode.get(code)

    if (LAMP_DEAD_STATUS.has(String(row?.status ?? ''))) continue

    const lat = Number(feature?.lat)
    const lon = Number(feature?.lon)

    if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue

    // 只在"表里没有这个原型的实测偏移"时才会用到 symbol（拿名义高度退回旧口径）
    const symbol = LAMP_HEAD_LOCAL[model] ? null : resolveSymbol(row?.device_type)
    const head = lampHeadLocalOf(model, symbol)
    // 同源缩放：直接吃 `facilityModelFeatures` 出口那个 `scale`（= 标定值 × FACILITY_MODEL_SCALE）
    const scale = Number.isFinite(feature?.scale) ? feature.scale : FACILITY_MODEL_SCALE
    // 灯头落点（无水平偏移时就是杆位，例如未实测的原型）
    const point = (head.dx || head.dz)
      ? lampHeadLatLon(lat, lon, feature?.rotation, model, symbol, scale)
      : { lat, lon }
    // 模型自己的抬升（路灯 `lift: 0`）要跟着走，否则光晕与模型差一个固定高度
    const baseLift = Number.isFinite(feature?.lift) ? feature.lift : 0

    out.push({
      lat: point.lat,
      lon: point.lon,
      sizeX: LAMP_GLOW_PX,
      sizeY: LAMP_GLOW_PX,
      sizeZ: LAMP_GLOW_PX,
      yaw: 0,
      color: LAMP_GLOW_COLOR,
      alpha: LAMP_GLOW_ALPHA,
      lift: head.dy * scale + baseLift,
      shape: 'lamp',
      // 灯光压在路网（0）与病害点（1）之上 —— "其余要素最上层"口径
      drawLayer: 2,
      featureId: `lamp:${code}`,
    })
  }

  return out
}

/**
 * 台账 → 契约要素 + 统计（**带缓存**），并拼上**路口红绿灯**。
 *
 * `mode` = 当前**图层并集**该表达的那一批台账：
 *   · `'all'`     `facility` 层开着 ⇒ 438 台全量（`facility` 层本来就是全量设施点）；
 *   · `'special'` 只开了 `special` 层 ⇒ 只取 9 类特殊设施（与 overlay 的 `special:` 前缀同口径）。
 * 两个图层都关时不会走到这里（`syncFacilityModels` 先按 `layer-off` 清空）。
 *
 * ★ 红绿灯与台账 `mode` **无关**（它不来自 `/qa/facility/points`，是路网几何推出来的示例点位）：
 *   只要这一层在推，就一并推进 3D 通道 —— 所以它挂在 `scope` 之外，两个口径都含它。
 * ★ 缓存身份包含 `qaNetwork`（以及由它算出的 `index`）：**路网换了，灯必须重算** ——
 *   灯的位置与朝向全部来自 `qaNetwork.items` 的折线，路网一变就是另一套路口。
 *
 * @returns {{features: Array<object>, stats: object}} 缓存命中时返回**同一个对象**（可拿它做"内容未变"判断）
 */
export const facilityModelFeatures = (mode = 'all') => {
  const facilities = cockpitState.qaFacilities
  const network = cockpitState.qaNetwork
  const index = headingIndexOf(network)

  if (featureResultCache.facilities === facilities &&
      featureResultCache.network === network &&
      featureResultCache.index === index &&
      featureResultCache.mode === mode) {
    return featureResultCache.result
  }

  const ledger = buildFacilityModelFeatures({
    facilities: facilities?.items || [],
    headingIndex: index,
    typeFilter: mode === 'special' ? SPECIAL_TYPE_SET : null,
  })
  // 红绿灯：入参就是同一份真实路网 `items`（不新增请求、不编造坐标）
  const lights = buildTrafficLightFeatures(network?.items || [])
  const byArchetype = { ...ledger.stats.byArchetype }

  if (lights.features.length) byArchetype[TRAFFIC_LIGHT_MODEL] = lights.features.length

  const result = {
    // 台账要素在前、灯在后（顺序无关渲染，只影响调试时看数组的观感）；
    // ★ 统一 ×`FACILITY_MODEL_SCALE`（用户要求"设施的大小统一加大一倍"）——见该常量注释
    features: [...ledger.features, ...lights.features].map((feature) => ({
      ...feature,
      scale: (Number.isFinite(feature.scale) ? feature.scale : 1) * FACILITY_MODEL_SCALE,
    })),
    stats: {
      ...ledger.stats,
      /** 台账那部分的要素数（= 原 `pushed` 的含义，单列出来便于对账） */
      ledgerPushed: ledger.stats.pushed,
      /** 本次拼进去的红绿灯数（台账之外的独立计数） */
      trafficLights: lights.features.length,
      /** `trafficLightMock` 的原始统计（路口数 / 合并数 / 每路口盏数 …，**原样透传**） */
      trafficLightStats: lights.stats,
      byArchetype,
      /** ★ 通道要素总数 = 台账要素 + 红绿灯（`pushed` 的既有语义：通道里要素总数） */
      pushed: ledger.stats.pushed + lights.features.length,
    },
  }

  featureResultCache = { facilities, network, index, mode, result }

  return result
}

// ---- 状态 -----------------------------------------------------------------
/**
 * 设施 3D 模型通道状态。
 * ★ 前 6 个字段是既有字段（`QatarDemoHud.vue` 的 `facilityModel` 读数在用）——**名字一个都没改**，
 *   语义只做了一处澄清：`available` 只表示"引擎通道本身调用失败"，不表示"某个模型名解析不出来"。
 */
export const facilityModelState = reactive({
  available: true,     // false = 引擎通道调用失败（动态 import 抛错）
  on: false,           // 当前是否真的推给了 3D 通道
  features: 0,         // = pushed（兼容既有读数：通道里的模型要素数，含红绿灯）
  models: [],          // 引擎**实际建立实例组**的模型键（GLB 名 + 原型名，见 getGlobeFacilityState().models）
  instances: 0,        // 引擎本帧实际绘制的实例数
  error: '',

  // ---- 第四轮追加（追加字段，不影响上面 6 个）----
  /** 手动总闸（顶栏「设施模型」按钮）：与图层开关是**与**关系，默认开 ⇒ 开屏即按图层自动推 */
  manual: true,
  /** 本次推给 3D 通道的要素数（★ = 通道里要素总数，**含红绿灯**） */
  pushed: 0,
  /** 其中**台账**那一部分的要素数（不含灯；全量口径下 = 398） */
  ledgerPushed: 0,
  /** ★ 其中**路口红绿灯**的数量（台账之外的独立计数；不推时为 0） */
  trafficLights: 0,
  /** `trafficLightMock` 的原始统计（路口数 / 合并进口道 / 每路口盏数 / 共用度分布 …） */
  trafficLightStats: {},
  /** 本次的图层并集口径：'all'（facility 层开）/ 'special'（只开 special 层）/ 'off'（都关） */
  scope: 'all',
  /** 本次纳入映射的台账行数 */
  total: 0,
  /** 台账总行数（`/qa/facility/points` 全量，恒 438） */
  ledgerTotal: 0,
  /** 按原型分组的计数（lampPole / cctvPole / …） */
  byArchetype: {},
  /** ground 类计数（保持贴地符号，不建模） */
  ground: 0,
  /** 跳过原因：未登记类型 / 坐标非法 */
  skipped: { unregistered: 0, invalidCoord: 0 },
  /** 未登记类型 → 台数（"有哪些类型没进注册表"一眼可见） */
  skippedTypes: {},
  /** 朝向来源：stake（链程候选集内几何定段）/ road（退化到该路全部边）/ none（不按路推算） */
  heading: { stake: 0, road: 0, none: 0 },
  /** 几何最近距离（米）：用来证明"设施点确实贴着该路" */
  headingDistanceM: { median: null, max: null },
  /** 全台账状态分布 */
  status: { normal: 0, warning: 0, fault: 0, offline: 0 },
  /** ★ 进 3D 通道那批的状态分布（后续模型染状态色要对齐的就是它） */
  modelStatus: { normal: 0, warning: 0, fault: 0, offline: 0 },
  /**
   * 本次没推的原因：
   *   `''` 初始 / `'pushed'` 已推 / `'manual-off'` 手动总闸关 / `'layer-off'` facility+special 都关 /
   *   `'tenant-off'` 当前不是 qa-demo / `'2d'` 当前是 2D 俯视 / `'no-features'` 没有可建模设施 /
   *   `'released'` 已离开大屏（作用域销毁时清空）
   */
  reason: '',
  /** `setGlobeFacilities` 的返回值（false = 引擎还没启动；通道会先把数据存下，首帧起效） */
  engineReady: false,
})

const facilityModelReport = (stats) => {
  facilityModelState.total = stats.total
  facilityModelState.ledgerTotal = stats.ledgerTotal
  facilityModelState.pushed = stats.pushed
  facilityModelState.features = stats.pushed
  facilityModelState.ledgerPushed = stats.ledgerPushed
  facilityModelState.trafficLights = stats.trafficLights
  // 浅拷贝 + 两层嵌套也拷一层：`trafficLightMock` 的 stats 里有 perJunction / junctionDegree
  facilityModelState.trafficLightStats = {
    ...stats.trafficLightStats,
    perJunction: { ...(stats.trafficLightStats?.perJunction || {}) },
    junctionDegree: { ...(stats.trafficLightStats?.junctionDegree || {}) },
  }
  facilityModelState.byArchetype = stats.byArchetype
  facilityModelState.ground = stats.ground
  facilityModelState.skipped = stats.skipped
  facilityModelState.skippedTypes = stats.skippedTypes
  facilityModelState.heading = stats.heading
  facilityModelState.headingDistanceM = stats.headingDistanceM
  facilityModelState.status = stats.status
  facilityModelState.modelStatus = stats.modelStatus
}

/** 读引擎侧的模型/实例读数（延迟自查；**不再**因为 models 为空而清空/置灰） */
let engineProbeTimer = null

const refreshFacilityEngineState = async () => {
  try {
    const info = await getGlobeFacilityState()

    facilityModelState.models = info?.models || []
    facilityModelState.instances = info?.instances || 0
  } catch (error) {
    facilityModelState.available = false
    facilityModelState.error = String(error?.message || error)
  }
}

const scheduleEngineProbe = () => {
  if (engineProbeTimer) window.clearTimeout(engineProbeTimer)

  // 引擎是"每帧按需建实例组"的：4 s 后自查一次即可，既够资源加载完，也不刷 console
  engineProbeTimer = window.setTimeout(() => {
    engineProbeTimer = null
    refreshFacilityEngineState()
  }, 4000)
}

/**
 * 通道里现在**没有**本层要素了：把"当前推了多少"这一组计数统一归零。
 *
 * 与"台账映射统计"（`byArchetype` / `ground` / `skipped` / `heading` / `status` /
 * `modelStatus` / `trafficLightStats`）**刻意分开**：那一组故意**不清零** ——
 * 它们回答"台账里各类各多少台、路口有多少个"，与"现在推没推"是两件事。
 * 本函数清的是"当前在 3D 通道里的量"：`pushed` / `features` / `ledgerPushed` /
 * `trafficLights` / `instances` / `models`。
 */
const clearFacilityPushCounters = () => {
  facilityModelState.on = false
  facilityModelState.pushed = 0
  facilityModelState.features = 0
  facilityModelState.ledgerPushed = 0
  facilityModelState.trafficLights = 0
  facilityModelState.instances = 0
  facilityModelState.models = []
}

// ---- 推 / 清（由 applyLayers 统一调用）------------------------------------
/** 最近一次推送的要素结果对象（`null` = 当前没推过，不需要 clear） */
let lastFacilityPush = { result: null, ok: false }

/**
 * 该不该往 3D 通道推？返回 '' = 推；否则返回**不推的原因**（写进 DEV 读数）。
 * 顺序即优先级（先看手动总闸，再看租户/图层，最后看 2D/3D）。
 */
const facilityModelBlockReason = () => {
  if (!facilityModelState.manual) return 'manual-off'
  if (cockpitState.tenant !== 'qa-demo') return 'tenant-off'
  if (!layersState.facility && !layersState.special) return 'layer-off'
  if (!is3dNow()) return '2d'

  return ''
}

/**
 * 同步设施 3D 模型通道（替换语义；由 `applyLayers` 在**同一次重推**里调用）。
 *
 * 为什么挂在 `applyLayers` 里：图层开关的既有重推机制就在那儿（`toggleLayer`/`setLayer` →
 *   `applyLayers`），而"设施图层开/关"必须同时改变 2D 贴地符号**和** 3D 模型 ——
 *   两件事写在同一个函数里，就不会出现"符号没了模型还在"的半截状态。
 */
export const syncFacilityModels = async () => {
  // 图层并集口径：`facility` 层 = 全量 438；只开 `special` 层 = 9 类特殊设施；都关 = 'off'
  const scope = layersState.facility ? 'all' : 'special'

  facilityModelState.scope = (layersState.facility || layersState.special) ? scope : 'off'

  const blockReason = facilityModelBlockReason()

  if (blockReason) {
    facilityModelState.reason = blockReason
    // 归零"当前在 3D 通道里的量"（含红绿灯）—— 关图层/切 2D 不许残留灯杆
    clearFacilityPushCounters()

    if (lastFacilityPush.result !== null) {
      lastFacilityPush = { result: null, ok: false }

      try {
        await clearGlobeFacilities()
      } catch (error) {
        facilityModelState.error = String(error?.message || error)
      }
    }

    return false
  }

  // 图层并集口径：`facility` 层 = 全量；只开 `special` 层 = 9 类特殊设施
  const { features, stats } = facilityModelFeatures(scope)

  // 读数先写：即使 0 台要推，DEV 也能看到"各类各多少台、跳过了什么"
  facilityModelReport(stats)
  facilityModelState.reason = features.length ? 'pushed' : 'no-features'

  if (!features.length) {
    clearFacilityPushCounters()

    if (lastFacilityPush.result !== null) {
      lastFacilityPush = { result: null, ok: false }

      try {
        await clearGlobeFacilities()
      } catch (error) {
        facilityModelState.error = String(error?.message || error)
      }
    }

    return false
  }

  // 内容没变（同一批要素、同一份统计）⇒ 不重推：省掉一次 398 实例的重建，也避免闪一下。
  // 引擎没启动时 `ok=false` ⇒ 下一次 applyLayers 会自然重试（数据其实已被通道存下，不会被丢）。
  if (lastFacilityPush.result === featureResultCache.result && lastFacilityPush.ok) {
    facilityModelState.on = true

    return true
  }

  try {
    facilityModelState.engineReady = await setGlobeFacilities(features)
    facilityModelState.error = ''
  } catch (error) {
    // 只有"引擎通道本身"调用失败才置灰（原型名解析不出**不算**失败，见段注释）
    facilityModelState.available = false
    facilityModelState.error = String(error?.message || error)
    lastFacilityPush = { result: null, ok: false }

    return false
  }

  lastFacilityPush = { result: featureResultCache.result, ok: facilityModelState.engineReady }
  facilityModelState.on = true
  facilityModelState.available = true
  facilityModelState.instances = 0
  facilityModelState.models = []
  scheduleEngineProbe()

  return true
}

/**
 * 台账要素 + 路口红绿灯（**只出 model 类**；ground 类走贴地符号，不在这里） */
export const buildFacilityModels = () => facilityModelFeatures().features

/**
 * ★ 第四轮：「设施 3D 通道**真的建好实例组**」的等待（给 `useQatarDemo.start()` 在置
 * `ready` 之前调）。
 *
 * 为什么需要它：引擎的实例组是"**下一帧按需构建**"的 —— `setGlobeFacilities()` 只是把
 * 要素数组交给通道，`getGlobeFacilityState().models/instances` 要等引擎渲染一帧之后才有值。
 * 而验收脚本（`local/backup/verify_qatar_demo_r4.py` 第 ⑦ 组）在 `__qatarDemo.ready`
 * 一置真就**立刻**读 `getGlobeFacilityState()`：实测同一份代码连跑三次，第三次读到
 * `models=[] / instances=0`（那一次数据其实已经推上去了，`pushed=514`，只是组还没建），
 * 于是「路灯实例数 ≥ 288」偶发判红。
 *
 * 口径：100 ms 一次轮询、最多等 4 s；**等不到也不阻塞**（返回 0，`ready` 照常置真）——
 * 它只是把 `ready` 从"数据推完了"加强成"渲染通道也建好组了"，不引入新的失败路径。
 *
 * @returns {Promise<number>} 首次读到的实例数（超时/异常 = 0）
 */
export const waitFacilityInstances = async (timeoutMs = 4000) => {
  const startedAt = Date.now()

  while (Date.now() - startedAt < timeoutMs) {
    try {
      const info = await getGlobeFacilityState()
      const count = Number(info?.instances)

      if (Number.isFinite(count) && count > 0) {
        facilityModelState.instances = count
        facilityModelState.models = info?.models || []

        return count
      }
    } catch (error) {
      return 0
    }

    await new Promise((resolve) => setTimeout(resolve, 100))
  }

  return 0
}

/**
 * 顶栏「设施模型」按钮 = **手动总闸**（与图层开关是"与"关系，默认开）。
 * @returns 切换后的有效状态（`on`）
 */
export const toggleFacilityModels = async () => {
  facilityModelState.manual = !facilityModelState.manual
  await applyLayers()

  // 上一次重推还占着 `applying` 锁时上面那次会直接返回 ⇒ 排一拍补推，保证按钮立刻生效
  if (facilityModelState.manual && !facilityModelState.on) scheduleApply()

  return facilityModelState.on
}

/**
 * 离开大屏时清一次（`bindLayerSync` 在作用域销毁时调）。
 * 目的只有一个：**别让卡塔尔的设施要素留在通道里**，与 `/#/globe` 那套 GLB 占位
 * （`components/globe/useFacilities.js`）互相覆盖 —— 两个页面各自 push，切换时清一次。
 */
const releaseFacilityModels = () => {
  if (lastFacilityPush.result === null) return

  lastFacilityPush = { result: null, ok: false }
  clearFacilityPushCounters()
  facilityModelState.reason = 'released'

  clearGlobeFacilities().catch(() => {})
}

// ---------------------------------------------------------------------------
// dev 专用自检句柄（与 `useCockpit` 的 `window.__cockpit` 同一套做法）
//
// 为什么需要它：本模块做的是**按开关过滤后的替换式重推**，`cockpitState.overlay` 里那批
// `sample` 是 `useCockpit` 全量推的留痕，不能拿来断言"大屏上现在到底推了什么"。
// 这里把**真正推给引擎的那一批要素**挂出来，验收脚本可以直接读：
//   · `sizeZ` 是否出现多档宽度（分层生效）；
//   · `shape` 分布（`none` 必须为 0）/ `emphasis === 'pulse'` 的 featureId（当前该闪的那一个，
//     第八轮起常态 0~1 个：点病害就那一个病害、点路网就那一段色带）；
//   · 相邻实例在共享顶点处的**端点残差**（接缝端必须精确重合，见 globeRibbonGeom 文件头）。
// 只读、不参与渲染、不改任何口径；`import.meta.env.DEV === false` 时整段被摇掉，不进生产构建。
// ---------------------------------------------------------------------------
if (import.meta.env.DEV && typeof window !== 'undefined') {
  const roadBandsOf = (features = lastPushedFeatures) => (features || []).filter((item) =>
    item?.shape === 'band' && item?.segment_code && String(item.featureId || '').startsWith(FEATURE_PREFIX.heat))

  // 引擎侧还原：中心 (lat/lon) → 墨卡托米，再沿 yaw 铺 ±sizeX/2 ⇒ 与 OverlayLayer / overlay.vert 同口径
  const endsOf = (feature) => {
    const x = mercatorNorth(feature.lat)
    const z = mercatorEast(feature.lon)
    const half = Number(feature.sizeX) / 2
    const dirX = Math.cos(feature.yaw)
    const dirZ = -Math.sin(feature.yaw)

    return [{x: x - dirX * half, z: z - dirZ * half}, {x: x + dirX * half, z: z + dirZ * half}]
  }

  window.__qatarLayers = {
    /** 真正推给引擎的那批要素（只读引用） */
    get features() {
      return lastPushedFeatures
    },
    contract: () => summarizeContract(lastPushedFeatures),
    /**
     * ★第八轮：**当前正在闪（带 `emphasis: 'pulse'`）的 featureId 列表**（去重）。
     * 全场景唯一的"闪烁归属" ⇒ 正常就是 **0 个或 1 个**：
     *   · 点病害 ⇒ `['disease:<risk_id>']`；点路网 ⇒ `['heat:<segment_code>']`；
     *   · 点设施/特殊设施 ⇒ `['special:<code>']`（大屏上 2D 设施点层已下线，只有 special 有）；
     *   · 点巡检点 ⇒ `['manual:<object_id>']`；
     *   · 关掉弹框**不清**它（业务要求"关闭弹窗保持闪烁"）。
     * `contract().pulse` 与它是同一个口径（第七轮的"563 个呼吸点"已取消）。
     */
    pulseIds: () => [...lastSelectionIds],
    /** 当前闪烁归属（`cockpitState.pulseKind/pulseId` 的只读投影） */
    pulseOwner: () => ({kind: cockpitState.pulseKind || '', id: cockpitState.pulseId || ''}),
    /**
     * 路网色带的宽度分层读数：`sizeZ`（米）→ 实例数，附 `highway` 档位分布。
     * 多档 = 分层生效；只有一档 = 回落口径（等级字段缺失或分层没接上）。
     */
    roadWidths: () => {
      const bands = roadBandsOf()
      const byWidth = {}
      const byHighway = {}
      const byTier = {}

      for (const f of bands) {
        const w = Number(f.sizeZ).toFixed(2)

        byWidth[w] = (byWidth[w] || 0) + 1
        byHighway[String(f.highway || '(缺失)')] = (byHighway[String(f.highway || '(缺失)')] || 0) + 1
        byTier[String(f.tier || '')] = (byTier[String(f.tier || '')] || 0) + 1
      }

      return {instances: bands.length, byWidth, byHighway, byTier}
    },
    /**
     * 接缝断口读数（米）：同一条段内**相邻**的两条边在共享顶点处的可见关系。
     *
     * ★ 第七轮口径变更（必须看清，否则会误判成"接缝变差了"）：
     *   接缝端现在两侧各**外扩** `RIBBON_JOINT_OVERLAP_M`（1.2 m）⇒ 相邻两实例的端点距离
     *   已经**不再是 0，而是 2×overlap ≈ 2.4 m**（它们沿走向重叠，不是断开）。
     *   所以这里同时给三项：
     *     · `maxM` / `medianM` —— 相邻实例端点的原始距离（含外扩，量级 ≈ 2.4 m，正常）；
     *     · `overlapM`        —— 一个接缝端的设计外扩量（`RIBBON_JOINT_OVERLAP_M`）；
     *     · `visibleGapM` / `separated` —— **可见断口** = `max(0, 端点距离 - 2×overlap)`，
     *       `separated` 统计 `visibleGap > 0.5 m` 的对数（这才是"有没有缝"的判据，正常应为 0）。
     *   离线全量口径（真实 1020 段）见 `local/脚本/research/check_ribbon_seams.mjs`：
     *   改前可见断口 max 0.000 m / 跨缝像素 α 0.7244；改后可见断口 max 0.000 m / α 0.9975。
     */
    jointResidual: () => {
      const groups = new Map()

      for (const f of roadBandsOf()) {
        const list = groups.get(f.segment_code) || []

        list.push(f)
        groups.set(f.segment_code, list)
      }

      const residuals = []
      const visibleGaps = []
      let separated = 0

      for (const list of groups.values()) {
        for (let i = 0; i + 1 < list.length; i++) {
          const tail = endsOf(list[i])[1]
          const head = endsOf(list[i + 1])[0]
          const gap = Math.hypot(tail.x - head.x, tail.z - head.z)
          const designed = (Number(list[i].extendEnd) || 0) + (Number(list[i + 1].extendStart) || 0)
          const visible = Math.max(0, gap - designed)

          residuals.push(gap)
          visibleGaps.push(visible)

          if (visible > 0.5) separated += 1
        }
      }

      residuals.sort((a, b) => a - b)
      visibleGaps.sort((a, b) => a - b)

      return {
        pairs: residuals.length,
        separated,
        maxM: residuals.length ? residuals[residuals.length - 1] : 0,
        medianM: residuals.length ? residuals[Math.floor(residuals.length / 2)] : 0,
        overlapM: RIBBON_JOINT_OVERLAP_M,
        visibleGapMaxM: visibleGaps.length ? visibleGaps[visibleGaps.length - 1] : 0,
      }
    },
    /**
     * ★ 第四轮追加：**设施 3D 模型通道**读数（**追加字段，既有字段名一个都没动**）。
     *
     * 为什么需要它：模型通道与叠加层是两条独立通路，`overlay.byPrefix.facility`（438）说的是
     * "2D 贴地符号推了多少"，**不能**用来断言"3D 通道收到了多少"。这里给的就是后者的真值。
     *
     * 字段：
     *   `pushed`        **当前在 3D 通道里的要素数**（图层关 / 切 2D / 手动关 ⇒ 0），
     *                   ★ = 台账要素 + 红绿灯（`ledgerPushed` + `trafficLights`）——
     *                   "开关设施图层，3D 通道的要素数变化"直接断言它
     *   `ledgerPushed` / `trafficLights` 其中台账部分 / 路口红绿灯部分（灯是台账外的独立计数）
     *   `trafficLightStats` `trafficLightMock` 的原始统计（路口数 / 合并进口道 / 每路口盏数 /
     *                   共用度分布 …，**原样透传，不在本侧重算**）
     *   `scope`         `/ total / ledgerTotal` 本次图层并集口径（'all' | 'special' | 'off'）/
     *                   纳入映射的台账行数 / 台账全量行数（438）
     *   `byArchetype`   按原型分组的计数（lampPole / cctvPole / … / **trafficLight**）
     *                   —— `Σ byArchetype === pushed`
     *   `ground`        ground 类计数（保持贴地符号、**不建模**）
     *   `skipped`       跳过原因统计：`unregistered`（未登记类型）+ `invalidCoord`（坐标非法）
     *   `skippedTypes`  未登记类型 → 台数（"哪些类型被跳过"一眼可见）
     *   `heading`       朝向来源分布：stake / road / none（none = 不按路推算，用默认值）
     *   `headingDistanceM` 设施点到最近路段边的距离（米）：median / max
     *   `status`        全台账状态分布；`modelStatus` **进 3D 通道那批**的状态分布
     *                   （★ 模型上目前不染状态色，这里是给后续染色阶段对齐用的数量）
     *   `on` / `manual` / `reason` 当前是否在推 / 手动总闸 / 不推的原因
     *   `engineReady` / `engineModels` / `engineInstances` 引擎侧读数：
     *                   ★ 引擎侧白名单已落地（`streetLight` / `trafficLight` GLB + 8 个程序化原型）
     *                   ⇒ `engineModels` 应含这些名字、`engineInstances` 应等于 `pushed`；
     *                   真正权威的逐组读数见 `getGlobeFacilityState().groups` / `.archetypes`。
     *
     * ⚠️ **两组读数的口径是分开的**：
     *   · "当前在 3D 通道里的量"（`pushed` / `ledgerPushed` / `trafficLights` / `instances` /
     *     `models`）—— 图层关 / 切 2D ⇒ **归零**；
     *   · "台账/路口的映射统计"（`byArchetype` / `ground` / `skipped` / `heading` / `status` /
     *     `modelStatus` / `trafficLightStats`）—— **不清零**，回答的是"各类各多少台"。
     */
    get facilityModels() {
      return {
        on: facilityModelState.on,
        manual: facilityModelState.manual,
        reason: facilityModelState.reason,
        threeD: is3dNow(),
        layerOn: Boolean(layersState.facility || layersState.special),
        scope: facilityModelState.scope,
        ledgerTotal: facilityModelState.ledgerTotal,
        total: facilityModelState.total,
        pushed: facilityModelState.pushed,
        ledgerPushed: facilityModelState.ledgerPushed,
        trafficLights: facilityModelState.trafficLights,
        trafficLightStats: {
          ...facilityModelState.trafficLightStats,
          perJunction: { ...(facilityModelState.trafficLightStats?.perJunction || {}) },
          junctionDegree: { ...(facilityModelState.trafficLightStats?.junctionDegree || {}) },
        },
        byArchetype: { ...facilityModelState.byArchetype },
        ground: facilityModelState.ground,
        skipped: { ...facilityModelState.skipped },
        skippedTypes: { ...facilityModelState.skippedTypes },
        heading: { ...facilityModelState.heading },
        headingDistanceM: { ...facilityModelState.headingDistanceM },
        status: { ...facilityModelState.status },
        modelStatus: { ...facilityModelState.modelStatus },
        engineReady: facilityModelState.engineReady,
        engineModels: [...facilityModelState.models],
        engineInstances: facilityModelState.instances,
        error: facilityModelState.error,
      }
    },
    /** 符号注册表本体（`./facilitySymbols.js`，唯一真值源）——验收第 1 项直接读它 */
    symbolTable: () => FACILITY_SYMBOLS.map((symbol) => ({
      key: symbol.key,
      types: [...symbol.types],
      kind: symbol.kind,
      archetype: symbol.archetype,
      scale: symbol.scale,
      lift: symbol.lift,
      yawOffsetDeg: symbol.yawOffsetDeg,
      headingFromRoad: symbol.headingFromRoad,
      nominalHeightM: symbol.nominalHeightM,
    })),
    /**
     * ★第八轮：**设施模型统一缩放**（用户要求"设施的大小统一加大一倍"）。
     * 这个倍数是**唯一口径**：`symbolTable().scale` 仍是原型标定值 1，实际进通道的是
     * `1 × facilityScale`（见 `facilityModelFeatures()` 出口的 map）。
     */
    facilityScale: () => FACILITY_MODEL_SCALE,
    /**
     * ★第八轮：**实际进 3D 通道的逐原型缩放**读数（`原型 → 缩放 → 台数`）。
     * 用来断言"统一加大一倍"真的落到要素上了 —— `symbolTable().scale` 是原型标定值（恒 1），
     * 这里读的是 `facilityModelFeatures()` 出口那份（= 标定值 × `FACILITY_MODEL_SCALE`）。
     */
    facilityScales: () => {
      const out = {}

      for (const feature of facilityModelFeatures('all').features) {
        const key = String(feature?.model || '(未知)')
        const scale = String(Number(feature?.scale))

        out[key] = out[key] || {}
        out[key][scale] = (out[key][scale] || 0) + 1
      }

      return out
    },
    /**
     * ★第八轮：**路灯照明**读数（"白天不亮 / 晚上亮灯 / 坏灯不亮"的验收入口）。
     *
     *   · `mode`      'auto'（跟**引擎发布的光照状态**）/ 'day' / 'night'（手动演示档）
     *   · `isNight`   当前是否按"晚上"处理（决定推不推光晕）
     *   · `lamps`     台账里**路灯原型**的台数（单臂 + 双臂）
     *   · `working`   其中**没坏**的台数（`status` 不是 fault/offline）
     *   · `broken`    坏灯台数（`fault` / `offline`）—— 这些**永远不亮**
     *   · `lit`       本次真的推出光晕的台数（白天恒为 0；坏灯恒不计数）
     *   · `lumens`    `lit / working`（"该亮的都亮了"的比率）
     *   · `headHeightM` 灯头离地高度（米）—— 光晕的 `lift`（★第九轮起 = **实测灯头** y × 缩放）
     *   · `headLocal` 实测灯头局部坐标 `{dx, dy, dz}`（模型局部米）+ `measured` 标记
     *   · `headOffsetM` 灯头相对杆位的水平偏移（世界米）= |dx| × `FACILITY_MODEL_SCALE`
     *   · `pushed`    叠加层里 `lamp:` 前缀的要素数（= 本次推送的灯光数）
     *   · `evaluatedAt` 最近一次判定时间（毫秒）
     */
    lighting: () => {
      const items = cockpitState.qaFacilities?.items || []
      let lamps = 0
      let broken = 0
      let headHeightM = null
      let headModel = null

      for (const row of items) {
        const symbol = resolveSymbol(row?.device_type)

        if (!symbol || !LAMP_ARCHETYPES.has(symbol.archetype)) continue

        lamps += 1

        if (headHeightM === null) {
          headHeightM = lampHeadHeightM(symbol, symbol.archetype)
          headModel = symbol.archetype
        }

        if (LAMP_DEAD_STATUS.has(String(row?.status ?? ''))) broken += 1
      }

      const working = lamps - broken
      const pushed = (lastPushedFeatures || [])
        .filter((f) => String(f?.featureId || '').startsWith('lamp:')).length
      const head = headModel ? lampHeadLocalOf(headModel, null) : null

      return {
        mode: lightingState.mode,
        isNight: lightingState.isNight,
        lamps,
        working,
        broken,
        lit: lightingState.isNight ? working : 0,
        /** 亮灯率（该亮的都亮了 = 1；白天恒为 0 因为一盏都不亮） */
        lumens: working ? (lightingState.isNight ? 1 : 0) : 0,
        headHeightM,
        headLocal: head ? { dx: head.dx, dy: head.dy, dz: head.dz, measured: head.measured } : null,
        headOffsetM: head ? Math.abs(head.dx) * FACILITY_MODEL_SCALE : 0,
        /** 本次真的推进引擎的灯光要素数（`lamp:` 前缀） */
        pushed,
        glowPx: LAMP_GLOW_PX,
        deadStatus: [...LAMP_DEAD_STATUS],
        evaluatedAt: lightingState.evaluatedAt,
      }
    },
    /**
     * ★2026-09-25：**病害点/巡检点聚合**读数（用户要求「看到聚合效果」）。
     *
     *   · `cellM`        当前档位的格边长（米）= `CLUSTER_CELL_PX × metersPerPixel`
     *   · `band`        格边长档位号（1/6 个八度量化；跨档才重推）
     *   · `clusterCount` 当前簇数（≥2 个点的方格）
     *   · `hidden`      被簇吸收的点数（这些点**不再单独画图钉**）
     *   · `singles`     仍是单点的点数（照旧画自己的图钉）
     *   · `drawn`       簇占用的实例数（= 徽标数 + 数字位数）
     *   · `cellPx`      目标屏幕格边长（设备像素，固定值）
     */
    clusters: () => ({ ...clusterState(), cellPx: CLUSTER_CELL_PX, minPoints: CLUSTER_MIN_POINTS }),
    /** 簇清单（调试用：id / 成员数 / 簇心经纬度） */
    clusterList: () => (activeClusterPlan?.clusters || []).map((c) => ({ ...c })),
    /** 钻进某个簇（= 点徽标那件事；返回飞行参数或 null） */
    focusCluster: (id) => focusCluster(id),
  }
}
