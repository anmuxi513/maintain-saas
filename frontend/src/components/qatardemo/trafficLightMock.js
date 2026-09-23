/**
 * 卡塔尔大屏 —— 路口红绿灯（mock 经纬度，真实路网几何）。
 *
 * ============================ 这是什么、为什么这么做 ============================
 * 数据侧（`/qa/facility/points`，438 台台账）里**没有信号灯**这一类设备，
 * 但大屏需要一个"路口有信号灯"的可信观感。所以这一层是 **mock 点位 + 真实路网几何**：
 *   · **位置不是随手编的**：从 `/qa/road-segments` 的真实折线里算出**真路口**
 *     （被 ≥3 条段共用的端点）与**每条进口道的走向**，灯杆落在进口道右侧路缘外，
 *     悬臂横跨路面 —— 与其说是"mock 坐标"，不如说是"用真实几何推导出来的示例点位"。
 *   · **朝向不是随手转的**：引擎实例通道的 yaw 口径（见 globe3d 的 instanceGeneric.vert：
 *     `transformedPosition.xz = rotate2d(rotation) * transformedPosition.xz`，且引擎局部
 *     +x=北向、+z=东向）推导出的公式就是下面 `yawOfApproach()`；灯面正对来车方向。
 *
 * ============================ 模型自身的姿态（入库时实测） ============================
 * `frontend/public/models/traffic_light/traffic_light.glb`（Kay Lousberg，CC0）经
 * `local/脚本/research/glb_ingest.py` 加工后：3.9 m 高、脚底 y=0、立杆在模型原点、
 * **悬臂沿局部 -X 伸出 3.07 m**、**灯面法线沿局部 +Z**、悬臂末端竖排三灯。
 * 于是"灯面朝 f、悬臂横跨路面"这两条要求唯一确定了 yaw 与杆位偏移方向：
 *   · 灯面（局部 +Z）→ 世界 f ⇒ yaw = atan2(f.north, f.east)
 *   · 悬臂（局部 -X）→ 世界 (-f.east, f.north)：即杆要摆在来车方向右侧路缘，
 *     悬臂朝路口中央伸过去 ⇒ 杆位偏移方向 = (north = f.east, east = -f.north)
 * 其中 f = 进口道从路口指向段内的单位向量（= 背对来车的方向 = 灯面应朝的方向）。
 *
 * 实测校验（`HALF_ROAD_OFFSET` = 路宽/2 + 0.8 m）：杆位离路口 3.8 m、灯头（悬臂上
 * 2.67 m 处）落在路口另一侧 1.1 m —— 正好在近侧车道上方，不压对向车道。
 */

import {
  buildEndpointUsage,
  endpointKey,
  latOfMercatorNorth,
  MERCATOR_WORLD,
  mercatorEast,
  mercatorNorth,
} from '../globe/globeRibbonGeom.js'
import { qaRoadWidthM } from '../globe/qaRoadBandStyle.js'

/** 引擎设施通道里登记的模型名（见 globe3d/app/facilities/FacilityInstances.ts） */
export const TRAFFIC_LIGHT_MODEL = 'trafficLight'

/** 杆位离路缘的余量（米）：路缘外再退这么多，避免灯杆压在色带上 */
export const TRAFFIC_LIGHT_POLE_CLEARANCE_M = 0.8

/**
 * 只有"被 ≥3 条段共用"的端点才算**真路口**。
 * 实测卡塔尔路网：端点 1172 个，共用度分布 {2: 765, 3: 47, 4: 3} ——
 * 共用度 2 的是**同一条路分段处的接点**（不是路口），在那里摆灯是错的，必须排除。
 */
export const TRAFFIC_LIGHT_MIN_JUNCTION_DEGREE = 3

/**
 * 同一路口里，两个进口道方向夹角小于该阈值就视为**同一个进口道**（只留一盏灯）。
 * 实测确实存在：一个路口上两条段沿同一方向续接（如 139248_1 与 111917_1 的 o 都是
 * (+0.83,+0.56)），不去重就会在同一点叠两根杆。
 */
export const TRAFFIC_LIGHT_APPROACH_MERGE_DEG = 30

/** 单次最多摆多少盏（防御性上限，避免路网换数据后突然刷出几百根杆） */
export const TRAFFIC_LIGHT_MAX_SIGNALS = 400

/** 进口道取点时至少离路口多远（米）：太近的点算不出可靠方向 */
const MIN_EDGE_M = 0.5

const cosDeg = (deg) => Math.cos((deg * Math.PI) / 180)

/**
 * 进口道 yaw（弧度，引擎实例口径）。
 * @param {number} oNorth 从路口指向段内的单位向量北向分量
 * @param {number} oEast  同上的东向分量
 */
export const yawOfApproach = (oNorth, oEast) => Math.atan2(oNorth, oEast)

/** 杆位相对路口的偏移方向（引擎北/东口径的单位向量）：来车方向右侧 */
export const poleOffsetOfApproach = (oNorth, oEast) => ({north: oEast, east: -oNorth})

/**
 * 从一条段里取"紧邻路口、且离路口 ≥ MIN_EDGE_M"的那个顶点，得到进口道方向。
 * @returns {{north: number, east: number}|null}
 */
const approachDirection = (coords, junctionLat, junctionLon, junctionIsFirst) => {
  const north0 = mercatorNorth(junctionLat)
  const east0 = mercatorEast(junctionLon)
  const order = junctionIsFirst
    ? [...coords.keys()]
    : [...coords.keys()].reverse()

  for (const i of order) {
    const [lon, lat] = coords[i]
    const dn = mercatorNorth(Number(lat)) - north0
    const de = mercatorEast(Number(lon)) - east0
    const len = Math.hypot(dn, de)

    if (len < MIN_EDGE_M) continue

    return {north: dn / len, east: de / len}
  }

  return null
}

/**
 * 真实路网 → 红绿灯要素（供 `setGlobeFacilities` 使用）。
 *
 * @param {Array<object>} segments `/qa/road-segments` 的 `items`（`coordinates` 是 [lon, lat] 序列）
 * @param {object} [options]
 * @param {number} [options.minDegree] 判定真路口的最小共用度（默认 3）
 * @param {number} [options.maxSignals] 上限（默认 400）
 * @param {number} [options.scale] 模型缩放（默认 1 = 3.9 m 高）
 * @returns {{features: Array<object>, stats: object}}
 */
export const buildTrafficLightFeatures = (segments, options = {}) => {
  const minDegree = Number.isFinite(options.minDegree) ? options.minDegree : TRAFFIC_LIGHT_MIN_JUNCTION_DEGREE
  const maxSignals = Number.isFinite(options.maxSignals) ? options.maxSignals : TRAFFIC_LIGHT_MAX_SIGNALS
  const scale = Number.isFinite(options.scale) ? options.scale : 1
  const mergeCos = cosDeg(TRAFFIC_LIGHT_APPROACH_MERGE_DEG)

  const stats = {
    segments: 0,
    endpoints: 0,
    junctions: 0,          // 共用度 ≥ minDegree 的真路口
    signals: 0,            // 实际产出的灯
    mergedApproaches: 0,   // 因方向重合被合并掉的进口道
    shortEdge: 0,          // 取不到进口道方向（段太短/坐标非法）
    invalidCoord: 0,
    perJunction: {},       // 每个路口摆了几盏（按盏数计数）
    junctionDegree: {},    // 真路口的共用度分布
    capped: false,
  }

  const list = Array.isArray(segments) ? segments : []

  if (!list.length) return {features: [], stats}

  /** 端点键 → { lat, lon, incident: Array<{coords, isFirst}> } */
  const nodes = new Map()
  const polylines = []

  for (const seg of list) {
    const coords = Array.isArray(seg?.coordinates) ? seg.coordinates : []

    if (coords.length < 2) continue

    const ok = coords.every((p) => Array.isArray(p) && Number.isFinite(Number(p[0])) && Number.isFinite(Number(p[1])))

    if (!ok) {
      stats.invalidCoord += 1
      continue
    }

    stats.segments += 1
    polylines.push(coords.map(([lon, lat]) => ({lat: Number(lat), lon: Number(lon)})))

    const first = coords[0]
    const last = coords[coords.length - 1]

    for (const [point, isFirst] of [[first, true], [last, false]]) {
      const lat = Number(point[1])
      const lon = Number(point[0])
      const k = endpointKey(lat, lon)

      if (!nodes.has(k)) nodes.set(k, {lat, lon, incident: []})

      nodes.get(k).incident.push({coords, seg, isFirst})
    }
  }

  // 与主屏/卡塔尔的色带口径**同一个**端点共用表（只统计首/末顶点）
  const usage = buildEndpointUsage(polylines)

  stats.endpoints = nodes.size

  const features = []
  const halfCache = new Map()

  for (const node of nodes.values()) {
    const degree = usage?.get?.(endpointKey(node.lat, node.lon)) || node.incident.length

    if (degree < minDegree) continue

    stats.junctions += 1
    stats.junctionDegree[degree] = (stats.junctionDegree[degree] || 0) + 1

    /** @type {Array<{north: number, east: number}>} 本路口已采纳的进口道方向 */
    const accepted = []
    let placedHere = 0

    for (const {coords, seg, isFirst} of node.incident) {
      if (features.length >= maxSignals) {
        stats.capped = true
        break
      }

      const dir = approachDirection(coords, node.lat, node.lon, isFirst)

      if (!dir) {
        stats.shortEdge += 1
        continue
      }

      // 与已采纳方向重合 ⇒ 同一个进口道，跳过（否则同一位置叠两根杆）
      if (accepted.some((a) => a.north * dir.north + a.east * dir.east >= mergeCos)) {
        stats.mergedApproaches += 1
        continue
      }

      accepted.push(dir)

      const widthKey = String(seg?.highway || '') + '|' + (seg?.is_branch ? '1' : '0')

      if (!halfCache.has(widthKey)) {
        halfCache.set(widthKey, qaRoadWidthM(seg) / 2 + TRAFFIC_LIGHT_POLE_CLEARANCE_M)
      }

      const half = halfCache.get(widthKey)
      const off = poleOffsetOfApproach(dir.north, dir.east)
      const poleNorth = mercatorNorth(node.lat) + off.north * half
      const poleEast = mercatorEast(node.lon) + off.east * half

      features.push({
        lat: latOfMercatorNorth(poleNorth),
        lon: (poleEast * 180) / MERCATOR_WORLD,
        model: TRAFFIC_LIGHT_MODEL,
        rotation: yawOfApproach(dir.north, dir.east),
        scale,
        featureId: `traffic-light:${seg?.segment_code || '?'}@${node.lat.toFixed(6)},${node.lon.toFixed(6)}`,
      })

      placedHere += 1
    }

    if (placedHere) {
      stats.perJunction[placedHere] = (stats.perJunction[placedHere] || 0) + 1
      stats.signals += placedHere
    }

    if (stats.capped) break
  }

  return {features, stats}
}

/**
 * 便捷包装：只取要素数组（多数调用点只要这个）。
 * @param {Array<object>} segments
 * @param {object} [options]
 */
export const trafficLightFeatures = (segments, options) => buildTrafficLightFeatures(segments, options).features
