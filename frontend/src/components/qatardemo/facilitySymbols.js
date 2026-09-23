/**
 * 卡塔尔演示大屏 · **设施符号注册表**（★ 唯一真值源）。
 *
 * ============================================================================
 * 这个文件解决什么
 * ============================================================================
 * `/api/v1/qa/facility/points`（438 台，2026-09 实测）只给**台账字段**：
 *   `device_code / device_type(英文枚举) / device_type_name / function_group / road_name /
 *    stake / longitude / latitude / status / status_name / open_defect_count / provider /
 *    municipality / asset_code / data_source`
 * —— **没有**高度、朝向、设备名、规格；`manufacturer / model / install_date / segment_code`
 *    在库里但接口未暴露。
 *
 * 但 3D 通道（`globeBridge.setGlobeFacilities`）要的是
 *   `{ lat, lon, model, scale?, rotation?, lift?, featureId? }`
 * 其中 `model` 取**程序化原型名**（引擎侧另一路在 `FacilityInstances` 里实现：
 * `lampPole / lampDualPole / cctvPole / ptzPole / gantry / platePole / cabinet / dmsSign`）。
 *
 * ⇒ 本文件就是「台账 device_type → 表达方式 + 默认参数」的**唯一映射表**：
 *   高度 / 朝向 / 规格的**所有缺值回退都只写在这一处**。后端补字段（高度、朝向、单双臂…）后，
 *   改这一个文件即可生效，不必去动 `useQatarLayers.js` 或任何渲染代码。
 *
 * ----------------------------------------------------------------------------
 * 跨路契约（与引擎侧逐字一致，**不要改**）
 * ----------------------------------------------------------------------------
 * 元素形状：`{ lat, lon, model, scale?, rotation?, lift?, featureId? }`
 * 原型本地坐标：**Y 向上、+X 朝北、+Z 朝东、脚底在 y=0、单位米**
 * `rotation` = 绕 Y 轴弧度，口径与 overlay 的 `yaw` 一致 ⇒ `atan2(-dz, dx)`
 * （`dx` = 北向增量、`dz` = 东向增量；与 `globeRibbonGeom.mercatorDelta().yaw` 同一个式子）。
 *
 * ----------------------------------------------------------------------------
 * 本文件的三段职责
 * ----------------------------------------------------------------------------
 *   ① `FACILITY_SYMBOLS` 注册表 + `resolveSymbol()`：台账类型 → 符号条目（含全部默认值）；
 *   ② `buildRoadHeadingIndex()` / `resolveFacilityHeading()`：**朝向推算**（见文件下半段）；
 *   ③ `buildFacilityModelFeatures()`：台账 438 台 → 契约要素数组 + 统计（DEV 读数用）。
 *
 * 只读依赖：`../globe/globeRibbonGeom`（引擎墨卡托米换算，与主屏/大屏**同一把尺子**）。
 * 不 import 任何 vue / 引擎侧模块 —— 本模块是纯函数 + 常量表，可离线单测。
 */
import { mercatorLocal } from '../globe/globeRibbonGeom'

// ---------------------------------------------------------------------------
// 原型名（与引擎侧跨路契约逐字一致）
// ---------------------------------------------------------------------------
/**
 * 引擎侧正在落地的**程序化原型**清单。本侧只传名字，不负责几何。
 * ⚠️ 引擎侧 `FacilityInstances.FacilityModelNames` 当前仍是 15 个 GLB 占位名
 *    （towerCrane / utilityPole / adColumn …），原型通道**尚未落地**：
 *    落地前 `getGlobeFacilityState().models` 会是 `[]`、`instances` 为 0
 *    （要素已灌进通道、只是解析不出几何）—— 这是预期，不是本文件的错。
 */
export const FACILITY_ARCHETYPES = [
  'lampPole',
  'lampDualPole',
  'cctvPole',
  'ptzPole',
  'gantry',
  'platePole',
  'cabinet',
  'dmsSign',
  // ★ GLB 模型（不是程序化原型）：路灯。见 resources.json 的 streetLight / streetLightDiffuse /
  //   streetLightNormal，以及 InstanceTextureIdList.streetLight = 17。
  //   ⚠️ 它必须列在这里：`isModelSymbol()` 用本数组做白名单，漏了会被当成贴地符号、**不建模**。
  'streetLight',
  // ★2026-09-23：设施台账 11 类设备各一个真实 GLB 模型（用户提供）。
  //   资源：`/models/<name>/`，槽位：InstanceTextureIdList 18~27，
  //   烘焙脚本：`local/脚本/research/ingest_facility_models.py`。
  //   ⚠️ 同样必须列在本白名单里，否则 `isModelSymbol()` 返回 false ⇒ 这些设备不会建模。
  'cctvCamera',
  'plateReaderSign',
  'magnetometer',
  'microwaveDetector',
  'overheadDetector',
  'ptzSpotlight',
  'inductionLoop',
  'feederPillar',
  'pointDetector',
  'dmsBillboard',
]

/** `usage` 说明：`model` = 走 3D 模型通道；`ground` = 保持贴地符号，不建模 */
export const SYMBOL_KINDS = ['model', 'ground']

// ----------------------------------------------------------------------------
// 台账类型归一化
// ----------------------------------------------------------------------------
/**
 * 去掉空格 / 下划线 / 连字符再小写。
 *
 * 为什么要归一化：同一个东西在库里有两套写法 —— 点位置返回
 * `StreetLight FeederPillar`（Feeder 与 Pillar 之间**没有空格**），
 * 而 `qa_ref_dict(domain='special_type')` 里是 `Streetlight Feeder Pillar`；
 * `CCTV Camera` 在 ref-dict 里又写作 `CCTV`。按归一化匹配，两种写法都能命中，
 * 不会再出现"换个大小写就漏掉几十台设备"。
 */
export const normDeviceType = (value) => String(value ?? '').trim().toLowerCase().replace(/[\s_-]+/g, '')

// ----------------------------------------------------------------------------
// ★ 注册表本体
// ----------------------------------------------------------------------------
/**
 * 每条的字段口径：
 *   · `kind`             `'model'`（进 3D 通道）/ `'ground'`（保持贴地符号，不建模）
 *   · `archetype`        模型类的原型名（ground 类为 `null`）
 *   · `scale`            传给引擎的缩放倍数；**原型按真实米构造 ⇒ 恒为 1**
 *                        （要"杆高 9 m"就靠原型名义高度，不在本侧缩放 —— 见 `nominalHeightM`）
 *   · `lift`             离地抬升（米）。契约规定原型脚底在 y=0，落地件一律 0
 *   · `yawOffsetDeg`     绕 Y 的**标定常数**（度）：`rotation = 路线切线角 + yawOffsetDeg`
 *                        （`headingFromRoad:false` 时 = 只有这个常数）
 *   · `headingFromRoad`  true = 朝向**由所属路段折线的局部切线推算**（接口无朝向字段）；
 *                        false = 安装形态与路向无关（如落地箱体），只用 `yawOffsetDeg`
 *   · `nominalHeightM`   原型名义高度（米）——**仅作记录/校准用**：它是引擎侧原型的构造尺寸，
 *                        接口没有高度字段 ⇒ 只能取"类型默认值"。若原型名义高度与此不符，
 *                        改这里一处 + `scale` 即可，无需改其它文件。
 *   · `note`             默认值来源与判断依据（写清白，别让人猜）
 */
export const FACILITY_SYMBOLS = [
  // ---------------- model 类（7 类，实测合计 398 台） ----------------
  {
    key: 'streetlight-pole',
    types: ['StreetLight Pole', 'Streetlight Pole', 'Street Light Pole', 'Street Lamp Pole'],
    kind: 'model',
    archetype: 'streetLight',
    scale: 1,        // ★2026-09-23：新 GLB 已按**目标高 8 m** 烘焙（脚底 y=0），scale 保持 1
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: true,
    nominalHeightM: 8,  // = /models/streetLight/streetLight.glb 的烘焙高度
    note:
      '路灯杆。**★2026-09-23 换模型**：`/models/streetLight/streetLight.glb`（Streetlight by Kay Lousberg，烘焙到 8 m 高、单图元、贴图 512²）。' +
      '朝 向由所属路段折线切线推算（路灯杆的横向是相对路向定义的）；yawOffsetDeg=0 = "原型 +X 与路线切线同向"。',
  },
  {
    key: 'streetlight-dual-pole',
    types: ['Streetlight Dual Pole', 'StreetLight Dual Pole', 'Dual Arm Street Light Pole', 'Streetlight Double Pole'],
    kind: 'model',
    archetype: 'lampDualPole',
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: true,
    nominalHeightM: 12,
    note:
      '双臂路灯杆。★ 台账 438 台里**实测 0 命中**（接口没有区分单/双臂的字段，288 台路灯杆全部落在上面' +
      '那条 `lampPole`）。此条为**前向条目**：后端补上 `device_type`（或单双臂字段）后自动生效，不用改代码。',
  },
  {
    key: 'feeder-pillar',
    types: [
      'StreetLight FeederPillar',
      'Streetlight Feeder Pillar',
      'Streetlight FeederPillar',
      'Street Light Feeder Pillar',
      'Feeder Pillar',
      'FeederPillar',
    ],
    kind: 'model',
    archetype: 'feederPillar',   // ★2026-09-23：Power Box by J-Toastie（烘焙 1.5 m 高、单图元、纯色图集）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: false,
    nominalHeightM: 1.5,
    note:
      '供电馈电柱 / 配电箱（路灯供电）。**★2026-09-23 换模型**：`/models/feederPillar/feederPillar.glb`（Power Box by J-Toastie，烘焙 1.5 m 高）。' +
      '★ `headingFromRoad: false` —— 箱体的朝向由接线口/箱门决定、与路向无关，接口又没有该字段 ⇒ 统一取 0（不按路推算，避免"看似有依据的错朝向"）。' +
      '注意台账实测写法是 `StreetLight FeederPillar`（Feeder 与 Pillar 之间无空格），本表按归一化匹配，两种写法都命中。',
  },
  {
    key: 'cctv-pole',
    types: ['CCTV Camera', 'CCTV'],
    kind: 'model',
    archetype: 'cctvCamera',     // ★2026-09-23：Security Camera by J-Toastie（烘焙 1.8 m 高）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: true,
    nominalHeightM: 1.8,
    note:
      '监控摄像机（固定枪机）。**★2026-09-23 换模型**：`/models/cctvCamera/cctvCamera.glb`（Security Camera by J-Toastie，烘焙 1.8 m 高；模型本身较宽 ⇒ 尺寸 2.7×1.8×0.85 m）。' +
      '朝向随路 ⇒ 镜头沿路线切线看（`headingFromRoad: true`）。',
  },
  {
    key: 'ptz-pole',
    types: ['Pan Tilt Zoom CCTV Camera', 'PTZ CCTV Camera'],
    kind: 'model',
    archetype: 'ptzSpotlight',   // ★2026-09-23：Motorised Spotlight by iPoly3D（烘焙 4.0 m 高 = 立杆+云台）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: true,
    nominalHeightM: 4,
    note:
      '云台摄像机（PTZ）。**★2026-09-23 换模型**：`/models/ptzSpotlight/ptzSpotlight.glb`（Motorised Spotlight by iPoly3D，烘焙 4.0 m 高：立杆 + 可转动云台）。朝向随路。',
  },
  {
    key: 'plate-pole',
    types: ['License Plate Reader', 'License Plate Recognition', 'ANPR Camera'],
    kind: 'model',
    archetype: 'plateReaderSign',  // ★2026-09-23：Bus stop sign by dook（烘焙 3.0 m 高）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: true,
    nominalHeightM: 3,
    note:
      '车牌识别（卡口相机/识别牌）。**★2026-09-23 换模型**：`/models/plateReaderSign/plateReaderSign.glb`（Bus stop sign by dook，烘焙 3.0 m 高：细杆 + 牌面）。' +
      '朝向**必须**随路（要顺着车流方向拍车牌），是本表里对朝向最敏感的一类。',
  },
  {
    key: 'overhead-gantry',
    types: ['Overhead Vehicle Detection System', 'Overhead Detection System'],
    kind: 'model',
    archetype: 'overheadDetector',  // ★2026-09-23：Rover by Quaternius（烘焙 1.6 m 高）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,                // ★不再横跨：新模型是**落地设备**，朝向随路即可
    headingFromRoad: true,
    nominalHeightM: 1.6,
    note:
      '顶部车辆检测。**★2026-09-23 换模型**：`/models/overheadDetector/overheadDetector.glb`（Rover by Quaternius，烘焙 1.6 m 高、尺寸 1.5×1.6×1.7 m）。' +
      '★ 与旧口径的差别：旧原型是**门架**（`yawOffsetDeg: 90` 横跨车行道），新模型是落地设备 ⇒ `yawOffsetDeg` 回到 0（沿路向摆放）。',
  },
  {
    key: 'dms-sign',
    types: ['Dynamic Message Sign', 'Variable Message Sign', 'DMS'],
    kind: 'model',
    archetype: 'dmsBillboard',      // ★2026-09-23：Billboard by Poly by Google（烘焙 6.0 m 高）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: true,
    nominalHeightM: 6,
    note:
      '动态信息标志（DMS 情报板）。**★2026-09-23 换模型**：`/models/dmsBillboard/dmsBillboard.glb`（Billboard by Poly by Google，烘焙 6.0 m 高、尺寸 3.9×6.0×5.5 m）。朝向随路（板面朝来车方向）。',
  },

  // ---------------- ★2026-09-23：原先的 4 类"贴地不建模"设备，用户也给了模型 ⇒ 全部迁到 model 类 --------
  {
    key: 'induction-loop',
    types: ['Induction Loop', 'Inductive Loop', 'Loop Detector'],
    kind: 'model',
    archetype: 'inductionLoop',     // Speaker by Kenney（烘焙 0.9 m 高，落柱形）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: false,
    nominalHeightM: 0.9,
    note:
      '感应线圈（检测器）。**★2026-09-23 从 ground 迁到 model**：`/models/inductionLoop/inductionLoop.glb`（Speaker by Kenney，烘焙 0.9 m 高）。' +
      '朝向与路向无关（埋设/落柱不体现车流方向）⇒ 取默认 0。',
  },
  {
    key: 'magnetometer',
    types: ['Magnetometer Detection System', 'Magnetometer'],
    kind: 'model',
    archetype: 'magnetometer',      // Magnet by Poly by Google（按最长边烘焙 0.6 m ⇒ 平躺在路面上的扁件）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: false,
    nominalHeightM: 0.04,           // 实物很扁：0.6 m × 0.6 m × 0.04 m（模型是平躺的磁铁）
    note:
      '磁力车流检测（埋设式）。**★2026-09-23 从 ground 迁到 model**：`/models/magnetometer/magnetometer.glb`（Magnet by Poly by Google；模型本身是平躺的磁铁 ⇒ 按**最长边**烘焙到 0.6 m，成品 0.48×0.04×0.6 m，正好贴在路面上）。',
  },
  {
    key: 'microwave-detector',
    types: ['Microwave Vehicle Detection System', 'Microwave Detector'],
    kind: 'model',
    archetype: 'microwaveDetector',  // Kitchen Microwave by Kenney（烘焙 1.6 m 高）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: false,
    nominalHeightM: 1.6,
    note:
      '微波车辆检测。**★2026-09-23 从 ground 迁到 model**：`/models/microwaveDetector/microwaveDetector.glb`（Kitchen Microwave by Kenney，烘焙 1.6 m 高、尺寸 2.6×1.6×2.0 m）。朝向取默认 0。',
  },
  {
    key: 'point-traffic-detection',
    types: ['Point Traffic Detection', 'Point Detector'],
    kind: 'model',
    archetype: 'pointDetector',      // Traffic Light by Quaternius（烘焙 4.6 m 高）
    scale: 1,
    lift: 0,
    yawOffsetDeg: 0,
    headingFromRoad: true,
    nominalHeightM: 4.6,
    note:
      '点式交通检测。**★2026-09-23 从 ground 迁到 model**：`/models/pointDetector/pointDetector.glb`（Traffic Light by Quaternius，烘焙 4.6 m 高）。' +
      '朝向随路（横臂对着车流方向）。',
  },
]

/** 归一化类型 → 符号条目（`FACILITY_SYMBOLS` 的索引视图，模块级建一次） */
const SYMBOL_BY_TYPE = new Map()

for (const symbol of FACILITY_SYMBOLS) {
  for (const type of symbol.types) {
    SYMBOL_BY_TYPE.set(normDeviceType(type), symbol)
  }
}

/**
 * 台账 `device_type` → 符号条目。
 * @returns 命中的条目；未登记的类型返回 `null`（调用方按"跳过"处理，**不兜底乱建模型**）
 */
export const resolveSymbol = (deviceType) => SYMBOL_BY_TYPE.get(normDeviceType(deviceType)) || null

/** 该条目是否走 3D 模型通道 */
export const isModelSymbol = (symbol) => symbol?.kind === 'model' && FACILITY_ARCHETYPES.includes(symbol.archetype)

/** 该条目是否保持贴地符号 */
export const isGroundSymbol = (symbol) => symbol?.kind === 'ground'

// ----------------------------------------------------------------------------
// ★ 朝向推算（接口无 heading ⇒ 用所属路段折线的**局部切线**）
// ----------------------------------------------------------------------------
/**
 * 为什么这样做、为什么不用 `stake` 直接定位段：
 *
 * 台账给的是 `road_name` + `stake`（如 `AL_Kassarat` / `K0+694`），路网侧（`/qa/road-segments`，
 * 1020 段）给 `road_name` + `stake_start/stake_end` + `road_start_m/road_end_m` + `coordinates`
 * （真实 LINESTRING，1020 段 / 1719 条弦）。看似可以直接用链程区间命中段，**实测不行**：
 *   · 用 `[stake_start, stake_end]`（≡ `[road_start_m, road_end_m]`，两套字段实测最大差 0.5 m）
 *     包含 stake 去过滤 —— 只有 **210/438** 台命中**唯一**一段，**228/438** 台同时落在 2~13 段里。
 *   · 根因（离线实测）：**链程字段不是线性参照**。1020 段里有 **174 组**段共享同一个
 *     `stake_start`，而这组段的几何起点最远相隔 **1993 m**（`Street200|K3+720` 一组 38 段，
 *     起点跨度 1993 m；`AL_Kassarat|K0+694` 一组几何是两条相距约 29 m 的平行链）。
 *     用几何反算的链程与台账 stake 相比，中位差 **31 m**、只有 **31%** 落在 ±20 m 内
 *     ⇒ `stake` 只能当"大致位置"，不能当线性参照去切段。
 *   · 而**几何**是可靠的：把每台设施点投影到同路所有段的边上，最近距离
 *     **中位 6.6 m / 最大 16.8 m**（438 台全部 ≤ 16.8 m）—— 设施点确实就贴在路侧。
 *
 * ⇒ 采用的口径（两级，实测两级结果**逐台一致**）：
 *   ① **链程预筛**：`road_name` 定位路 + `stake` 落在某段 `[stake_start, stake_end]` 内 ⇒ 候选段；
 *   ② **几何定段**：在候选段的边上取"点到线段距离最小"的那条边，用它的方向作局部切线；
 *      候选为空时退化到"该路全部边"；该路在路网里都没有几何时 → 退化到 `yawOffsetDeg` 默认值。
 *   ③ `rotation = atan2(-dEast, dNorth) + yawOffsetDeg`（契约口径，见文件头）。
 *   ⚠️ 保留 ① 只是**并列条件**、不改变结果：离线实测"有预筛"与"纯几何最近边"
 *      **398/398 台朝向完全相同**（最大角差 0.00°）—— 所以真正定段的是 ②，① 只用来给
 *      `matchedBy` 留痕（也能在链程字段被后端修好后立刻发挥筛选作用）。
 *
 * 方向语义：后端 LINESTRING 的顶点次序 = 链程递增（实测 `stake_start ≈ road_start_m`、
 *   `stake_end ≈ road_end_m` 在 1020 段上最大偏差 0.5 m）⇒ 切线方向就是"沿链程增大"的方向。
 *   注意：**这是链程方向，不是左右幅/行车方向**（接口没有车道字段，不猜）。
 *
 * 性能：索引**一次性预计算**（`buildRoadHeadingIndex`，实测 11 ms / 1713 条边），
 *   调用方按"路网对象引用"缓存；每台设施的推算只做 O(该路的边数) 点线距，且整批结果也会被
 *   调用方按"设施数组引用"缓存 —— **绝不每帧算**。
 */

/** 短于该值的边不进索引（退化边，切线方向不可信） */
const MIN_HEADING_EDGE_M = 0.5

/** `K0+118` / `0+118` → 米；解析不出来返回 `null` */
export const parseStakeM = (raw) => {
  const m = /^\s*[Kk]?\s*(\d+)\s*\+\s*(\d+(?:\.\d+)?)\s*$/.exec(String(raw ?? ''))

  if (!m) return null

  return Number(m[1]) * 1000 + Number(m[2])
}

/**
 * 路网 → 朝向索引（**一次性预计算**）。
 *
 * @param {Array<object>} segments `/qa/road-segments.items`（或 `cockpitState.qaNetwork.items`）
 * @returns {{byRoad: Map<string, Array<object>>, edgeCount: number, roadCount: number}}
 *          每条边 `{ax, az, bx, bz, ux, uz, length, segment_code, stakeStart, stakeEnd, roadStartM, roadEndM}`
 *          （`ax/az` 是**引擎墨卡托米**：x = 北向、z = 东向）
 */
export const buildRoadHeadingIndex = (segments) => {
  const byRoad = new Map()
  let edgeCount = 0

  for (const seg of Array.isArray(segments) ? segments : []) {
    const coords = Array.isArray(seg?.coordinates) ? seg.coordinates : []
    const road = String(seg?.road_name ?? '')

    if (coords.length < 2) continue

    const verts = []

    for (const pair of coords) {
      if (!Array.isArray(pair) || pair.length < 2) continue

      const lon = Number(pair[0])
      const lat = Number(pair[1])

      if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue

      verts.push(mercatorLocal(lat, lon))
    }

    if (verts.length < 2) continue

    const edges = byRoad.get(road) || []
    // 链程区间只从 `stake_start/stake_end` 取（实测与 `road_start_m/road_end_m` 最大差 0.5 m，
    // 且 stake 是台账同一套写法，避免两套字段各写一遍解析）
    const meta = {
      segment_code: seg?.segment_code,
      stakeStart: parseStakeM(seg?.stake_start),
      stakeEnd: parseStakeM(seg?.stake_end),
    }

    for (let i = 0; i + 1 < verts.length; i++) {
      const a = verts[i]
      const b = verts[i + 1]
      const dx = b.x - a.x
      const dz = b.z - a.z
      const length = Math.hypot(dx, dz)

      if (!(length > MIN_HEADING_EDGE_M)) continue

      edges.push({
        ax: a.x,
        az: a.z,
        bx: b.x,
        bz: b.z,
        ux: dx / length,
        uz: dz / length,
        length,
        segment_code: meta.segment_code,
        stakeStart: meta.stakeStart,
        stakeEnd: meta.stakeEnd,
      })

      edgeCount += 1
    }

    if (edges.length) byRoad.set(road, edges)
  }

  return { byRoad, edgeCount, roadCount: byRoad.size }
}

/** 点到线段的距离（米）与该点在边上的归一化位置 t∈[0,1] */
const pointToEdge = (px, pz, edge) => {
  const along = (px - edge.ax) * edge.ux + (pz - edge.az) * edge.uz
  const t = Math.max(0, Math.min(1, along / edge.length))
  const cx = edge.ax + edge.ux * edge.length * t
  const cz = edge.az + edge.uz * edge.length * t

  return { distance: Math.hypot(px - cx, pz - cz), t }
}

const DEG = 180 / Math.PI

/**
 * 把角度规整到 `(-π, π]`。
 * 等价角（差 2π），但契约里的 `rotation` 始终给规范区间：验收脚本可以直接比较数值、
 * 日志里也不会出现 `3.58 rad`（= -2.70 rad）这种"看着越界"的值。
 */
const wrapYaw = (rad) => {
  if (!Number.isFinite(rad)) return rad

  const twoPi = Math.PI * 2
  let y = rad % twoPi

  if (y > Math.PI) y -= twoPi
  else if (y <= -Math.PI) y += twoPi

  return y
}

/**
 * 单台设施的朝向（**纯函数**，不碰任何全局状态）。
 *
 * @param {object} facility 台账行（要 `road_name` / `stake` / `longitude` / `latitude`）
 * @param {{byRoad: Map}} index `buildRoadHeadingIndex` 的结果
 * @param {{yawOffsetDeg: number, headingFromRoad: boolean}} symbol 符号条目
 * @returns {{yaw: number, fromRoad: boolean, matchedBy: string, distanceM: number|null,
 *            segmentCode: string|null, stakeM: number|null}}
 *          `matchedBy`：`stake` = 落在链程候选集里并几何定到边（实测 394/398）；
 *                       `road` = 链程候选为空、退化到该路全部边（实测 0）；
 *                       `none` = **不按路推算**（`headingFromRoad:false` 的落地箱体，或该路没有几何）
 *                                ⇒ 只用 `yawOffsetDeg` 默认值（实测 4 = 全部 `cabinet`）
 */
export const resolveFacilityHeading = (facility, index, symbol) => {
  const offsetRad = (Number(symbol?.yawOffsetDeg) || 0) / DEG
  const stakeM = parseStakeM(facility?.stake)
  const lon = Number(facility?.longitude)
  const lat = Number(facility?.latitude)
  const base = {
    yaw: wrapYaw(offsetRad),
    fromRoad: false,
    matchedBy: 'none',
    distanceM: null,
    segmentCode: null,
    stakeM,
  }

  // 朝向与路向无关的类型（如落地箱体）：不查几何，直接用默认常数
  if (!symbol?.headingFromRoad) return base
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return base

  const edges = index?.byRoad?.get(String(facility?.road_name ?? ''))

  if (!edges || !edges.length) return base

  const point = mercatorLocal(lat, lon)

  // ① 链程预筛（`stake` 落在该段的 `[stake_start, stake_end]` 内）
  const candidates = stakeM === null
    ? []
    : edges.filter((edge) =>
      Number.isFinite(edge.stakeStart) && Number.isFinite(edge.stakeEnd) &&
      stakeM >= edge.stakeStart && stakeM <= edge.stakeEnd)

  // ② 几何定段：候选里取最近边；候选为空 ⇒ 该路全部边里取最近边
  const pool = candidates.length ? candidates : edges
  let best = null
  let bestEdge = null

  for (const edge of pool) {
    const hit = pointToEdge(point.x, point.z, edge)

    if (!best || hit.distance < best.distance) {
      best = hit
      bestEdge = edge
    }
  }

  if (!bestEdge) return base

  // ③ 契约口径：rotation = atan2(-dEast, dNorth)（= atan2(-dz, dx)），再按 yawOffsetDeg 标定
  return {
    yaw: wrapYaw(Math.atan2(-bestEdge.uz, bestEdge.ux) + offsetRad),
    fromRoad: true,
    matchedBy: candidates.length ? 'stake' : 'road',
    distanceM: best.distance,
    segmentCode: bestEdge.segment_code ?? null,
    stakeM,
  }
}

// ----------------------------------------------------------------------------
// 台账 → 契约要素
// ----------------------------------------------------------------------------
/** 数组取中位数（不改动入参） */
const medianOf = (values) => {
  if (!values.length) return null

  const sorted = values.slice().sort((a, b) => a - b)

  return sorted[Math.floor(sorted.length / 2)]
}

const bump = (map, key) => {
  const name = String(key ?? '')

  map[name] = (map[name] || 0) + 1
}

/**
 * 台账 438 台 → 3D 通道要素数组（**只出 model 类**；ground 类继续走贴地符号）。
 *
 * @param {object} o
 * @param {Array<object>} o.facilities `/qa/facility/points.items`（或 `cockpitState.qaFacilities.items`）
 * @param {{byRoad: Map}} o.headingIndex `buildRoadHeadingIndex` 的结果（可缓存复用）
 * @param {Set<string>|null} [o.typeFilter] 归一化 `device_type` 白名单（`null` = 不限）。
 *        用途：卡塔尔**图层并集** —— `facility` 层 = 438 台全量；只开 `special` 层时 =
 *        9 类特殊设施（`SPECIAL_DEVICE_TYPES`）。两个图层都开（默认）= 全量。
 * @returns {{features: Array<object>, stats: object}}
 *          `features` 每项严格是契约形状 `{lat, lon, model, scale, rotation, lift, featureId}`
 *          （`rotation`/`lift` 恒给出数值，不外泄 `undefined`）
 */
export const buildFacilityModelFeatures = ({ facilities, headingIndex, typeFilter = null } = {}) => {
  const items = Array.isArray(facilities) ? facilities : []
  // 图层并集筛选：先筛出台账里"本次真的该被表达"的那一批，再逐台映射
  const scoped = typeFilter ? items.filter((row) => typeFilter.has(normDeviceType(row?.device_type))) : items
  const features = []
  const dists = []
  const byArchetype = {}
  const skippedTypes = {}
  const heading = { stake: 0, road: 0, none: 0 }
  const statusAll = { normal: 0, warning: 0, fault: 0, offline: 0 }
  const statusModel = { normal: 0, warning: 0, fault: 0, offline: 0 }
  let ground = 0
  let unregistered = 0
  let invalidCoord = 0

  for (const row of scoped) {
    const status = String(row?.status ?? '')
    const symbol = resolveSymbol(row?.device_type)

    if (status in statusAll) statusAll[status] += 1

    if (!symbol) {
      // 未登记类型：**不猜**，跳过并记数（DEV 读数里能看到是哪些类型、各多少台）
      unregistered += 1
      bump(skippedTypes, row?.device_type || '(空 device_type)')
      continue
    }

    if (isGroundSymbol(symbol)) {
      ground += 1
      continue
    }

    const lat = Number(row?.latitude)
    const lon = Number(row?.longitude)

    if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
      invalidCoord += 1
      continue
    }

    const headingInfo = resolveFacilityHeading(row, headingIndex, symbol)

    heading[headingInfo.matchedBy] += 1

    if (Number.isFinite(headingInfo.distanceM)) dists.push(headingInfo.distanceM)
    if (status in statusModel) statusModel[status] += 1

    bump(byArchetype, symbol.archetype)

    features.push({
      lat,
      lon,
      model: symbol.archetype,
      scale: Number.isFinite(symbol.scale) ? symbol.scale : 1,
      rotation: headingInfo.yaw,
      lift: Number.isFinite(symbol.lift) ? symbol.lift : 0,
      featureId: `facility-model:${row?.device_code}`,
    })
  }

  return {
    features,
    stats: {
      /** 台账总行数（`/qa/facility/points` 返回的全部，恒为 438） */
      ledgerTotal: items.length,
      /** 本次**纳入映射**的台账行数（= 当前开启图层的并集：两个都开 = 438） */
      total: scoped.length,
      /** 进 3D 通道的要素数（model 类 + 坐标有效） */
      pushed: features.length,
      /** 按原型分组的计数 */
      byArchetype,
      /** ground 类（保持贴地符号，不建模） */
      ground,
      /** 跳过统计 */
      skipped: { unregistered, invalidCoord },
      /** 跳过的具体类型 → 台数（未登记类型才会出现在这里） */
      skippedTypes,
      /** 朝向来源：stake（链程预筛+几何定段）/ road（退化到该路全部边）/ none（用默认值） */
      heading,
      /** 几何最近距离（米）：中位 / 最大 —— 用来证明"设施点确实贴着该路" */
      headingDistanceM: { median: medianOf(dists), max: dists.length ? Math.max(...dists) : null },
      /** 全台账状态分布（含 ground 类） */
      status: statusAll,
      /** ★ 进 3D 通道那批的状态分布 —— 后续"模型染状态色"要用它对齐 2D 贴地符号 */
      modelStatus: statusModel,
    },
  }
}
