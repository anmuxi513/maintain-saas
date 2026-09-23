/**
 * 离线自检 `globeRibbonGeom.js` 的几何保证（**不进打包产物**：没有任何模块 import 它）。
 *
 * 用法（在 frontend/ 下）：`node src/components/globe/_ribbonGeomSelfCheck.mjs`
 *
 * 验三件事（都是"数据侧能保证、浏览器里也能复核"的硬指标）：
 *   ① 接缝端还原误差：实例 (lat/lon + sizeX/yaw) → 引擎坐标的两端 == 真实顶点（应 < 1e-6 m）；
 *   ② 自由端内缩量：应恰为 RIBBON_FREE_END_TRIM_M（1 m），且内缩只发生在自由端；
 *   ③ 转角留痕：弯道外侧楔形缺口深度 = 半宽 × tan(θ/2)。
 */
import {
  buildRibbonQuads, mercatorLocal, mercatorNorth, mercatorEast, mercatorDelta,
  endpointKey, buildEndpointUsage, isSharedEndpoint, RIBBON_FREE_END_TRIM_M,
} from './globeRibbonGeom.js'

// 引擎侧还原：ResolvedFeature(x,z) + sizeX/yaw → 两端的本地米坐标
const endsOf = (quad) => {
  const x = mercatorNorth(quad.lat)
  const z = mercatorEast(quad.lon)
  const half = quad.sizeX / 2
  const dirX = Math.cos(quad.yaw)
  const dirZ = -Math.sin(quad.yaw)

  return [{x: x - dirX * half, z: z - dirZ * half}, {x: x + dirX * half, z: z + dirZ * half}]
}

const dist = (a, b) => Math.hypot(a.x - b.x, a.z - b.z)

// ── 1) 真实弦（G55 K2027 段的两个端点）─────────────────────────────────────────
const A = {lat: 28.1982472, lon: 111.6602896}
const B = {lat: 28.1910311, lon: 111.655422}
const quads = buildRibbonQuads({vertices: [A, B], widthOf: () => 6})

console.log('quads =', quads.length, '| sizeX =', quads[0].sizeX.toFixed(3), 'm | sizeZ =', quads[0].sizeZ, '| yaw =', quads[0].yaw.toFixed(6))
const [e0, e1] = endsOf(quads[0])
const pa = mercatorLocal(A.lat, A.lon)
const pb = mercatorLocal(B.lat, B.lon)
console.log(`① 两端都是自由端（孤立单段）→ 各内缩 1 m：起 ${dist(e0, pa).toFixed(3)} m 终 ${dist(e1, pb).toFixed(3)} m （应 = 1.000）`)

// 两端都是接缝（与链外要素共点）时，端点必须精确落在顶点上
const joinQuads = buildRibbonQuads({vertices: [A, B], widthOf: () => 6, joinStart: true, joinEnd: true})
const [j0, j1] = endsOf(joinQuads[0])
const dj0 = dist(j0, pa)
const dj1 = dist(j1, pb)
console.log(`② 两端都是接缝 → 端点还原误差 起 ${dj0.toExponential(3)} m 终 ${dj1.toExponential(3)} m → ${dj0 < 1e-6 && dj1 < 1e-6 ? 'OK < 1e-6 m' : 'FAIL'}`)

// 旧口径（经纬度算术平均当中心）作对照
const oldLat = (A.lat + B.lat) / 2
const oldLon = (A.lon + B.lon) / 2
const delta = mercatorDelta(A.lat, A.lon, B.lat, B.lon)
const oldEnds = endsOf({lat: oldLat, lon: oldLon, sizeX: delta.length, yaw: delta.yaw})
console.log(`   对照·旧口径（算术平均当中心）端点误差: 起 ${dist(oldEnds[0], pa).toExponential(3)} m 终 ${dist(oldEnds[1], pb).toExponential(3)} m  （弦长 ${delta.length.toFixed(0)} m）`)


// ── 2) 自由端内缩后，接缝端仍必须精确落在顶点上 ────────────────────────────────
const tri = buildRibbonQuads({
  vertices: [{lat: 28.60, lon: 111.69}, {lat: 28.595, lon: 111.695}, {lat: 28.59, lon: 111.70}],
  widthOf: () => 6,
})
const mid = mercatorLocal(28.595, 111.695)
const firstJoinEnd = endsOf(tri[0])[1]
const secondJoinStart = endsOf(tri[1])[0]
const gap = Math.max(dist(firstJoinEnd, mid), dist(secondJoinStart, mid))
console.log(`内部接缝：相邻实例端点距真实顶点 起端 ${dist(firstJoinEnd, mid).toExponential(3)} m / 终端 ${dist(secondJoinStart, mid).toExponential(3)} m → ${gap < 1e-6 ? 'OK < 1e-6 m（引擎 0.5 m 接缝判定必中）' : 'FAIL'}`)
console.log(`自由端内缩：首段 trimStart=${tri[0].trimStart} trimEnd=${tri[0].trimEnd}；末段 trimStart=${tri[1].trimStart} trimEnd=${tri[1].trimEnd}（默认常量 ${RIBBON_FREE_END_TRIM_M}）`)
const freeEnd = endsOf(tri[0])[0]
const startVertex = mercatorLocal(28.60, 111.69)
console.log(`自由端退让实测 = ${dist(freeEnd, startVertex).toFixed(3)} m（应为 1.000）`)

// ── 3) 转角留痕（弯道缺口深度 = 半宽·tan(θ/2)）───────────────────────────────
const turn = tri[0].turnEnd
console.log(`接缝转角 = ${(turn * 180 / Math.PI).toFixed(3)}°，半宽 3 m 下楔形缺口深度 = ${(3 * Math.tan(Math.abs(turn) / 2)).toFixed(3)} m`)

// ── 4) 端点共用表 ───────────────────────────────────────────────────────────
const usage = buildEndpointUsage([
  [{lat: 1, lon: 1}, {lat: 2, lon: 2}],
  [{lat: 2, lon: 2}, {lat: 3, lon: 3}],
])
console.log(`共用表: (2,2) shared=${isSharedEndpoint(usage, 2, 2)}  (1,1) shared=${isSharedEndpoint(usage, 1, 1)}  key=${endpointKey(2, 2)}`)
