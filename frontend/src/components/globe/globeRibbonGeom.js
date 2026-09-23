/**
 * 路网色带（ribbon）几何构造：**真实折线顶点 → 贴地四边形实例参数**。
 *
 * 为什么单独抽出来：公里段色带（hneg）、真实路网色带（卡塔尔）、巡游线三条路径用的是
 * **同一把尺子**（引擎墨卡托米）和**同一套贴地/接缝约定**，散在 useCockpit.js 里三份
 * copy 迟早会漂移（已经漂过一次：真尺子 vs 墨卡托米，实测相邻色带缝隙最大 148 m）。
 *
 * ---------------------------------------------------------------------------
 * ★ 接缝口径（第七轮改，**改动前先读这段**；结论与第一版注释相反，不是回退是修正）
 *
 * 引擎 `OverlayLayer.resolveBandEnds` 会判定每条色带的两端是「接缝」还是「自由端」，
 * 写进 roundStart / roundEnd：
 *   · 接缝端 → **方端硬切**（`overlay.frag` 的 jointCut，**不带抗锯齿**）；
 *   · 自由端 → **圆头**（只有路头/断头/数据缺口才画圆头）。
 *
 * ★ 第七轮实测（真实 `GET /qa/road-segments` 1020 段 / 2739 顶点 / 1719 条弦；
 *   脚本 `local/脚本/research/check_ribbon_seams.mjs` + `diag_road_topology.mjs`）：
 *   · 815 处跨段接点**端点精确重合**：6 位小数精确键 815/815 全部命中、**漏判 0**；
 *     段内 699 处接点由同一个函数保证精确重合。⇒ **改前也不存在 > 0 的几何断口**
 *     （把两片色带还原成引擎口径的四边形后求多边形间距：max = 0.000 m，>0.3 m 的对数 0）。
 *     也就是说"相邻两段端点差一点 ⇒ 各自内缩 1 m ⇒ 2 m 断口"这条推断**被真实数据否定**。
 *   · 真正让路网看起来"一段一段、有间隔"的是**方端硬切本身**：相邻两片的硬边正好对接在
 *     同一条直线上，跨这条线的像素只能拿到两片各一半的覆盖率；预乘 alpha 叠加后
 *     那一行的 alpha = 1-(1-0.475)² ≈ 0.724，而同一条色带内部是 0.95
 *     ⇒ **每个接点上都有一条约 1 px 的"浅色缝"**（815 处，远看就是断续感）。
 *   · 修正动作 = 让接缝处**两侧都跨过接点**：接缝端沿走向**外扩**
 *     `RIBBON_JOINT_OVERLAP_M`（1.2 m，两侧共 2.4 m 重叠）⇒ 跨接点的像素至少被一整片
 *     完全覆盖（覆盖率 1，而不是 0.5+0.5），浅色缝消失。
 *     ⚠️ 与第一版注释"外扩重叠是负优化"的差异（必须写清，否则会被当成把坑踩回来）：
 *       ① 旧坑①"端点间距 > 0.5 m 时引擎判不出接缝 ⇒ 圆头收成尖角出现缺口"：
 *          引擎实际是 **2 m 端点网格 + 3×3 邻域**（`JointCellSize` / `keysOf`），
 *          1.2 m 外扩后两端点仍落在同一/相邻网格里，照样判接缝；**而且即便漏判**，
 *          两片的面本身是重叠的 ⇒ 也不会有断口（外扩让"引擎判定"退化成无害项）。
 *       ② 旧坑②"预乘 alpha 重叠叠出更深的暗线"：外扩量只有 1.2 m ⇒ 12000 m 视距
 *          ≈ 0.12 px、2800 m 近景 ≈ 0.5 px（亚像素）；α=0.95 的两片叠加 0.9975（Δ≈5%），
 *          α=0.35 的 hneg 色带那条加深线宽 1.2 m 同样亚像素。
 *          **用亚像素的加深换掉 1 px 的浅色缝**是本轮明确要的方向。
 *   · 「近邻端点合并」（`buildJointNodes`，容差 `RIBBON_JOINT_MERGE_M` = 3 m）是**防御性**的：
 *     真实数据里 0 个端点需要移动（815 处接点本来就完全重合），它保证的是"数据侧给出的
 *     端点彼此差几厘米~几米"时也能归成同一个接点、并走同一条接缝分支（而不是各判各的）。
 *
 * ★ 转角楔形缺口（实测，仍然是亚像素，不改）：弯道内侧的楔形缺口深度
 *   （= 半宽 × tan(θ/2)）在 G55 的 129 处接点上是 中位 0.15 m / 最大 0.71 m，
 *   卡塔尔 699 处折点上是 中位 0.18 m / 最大 0.96 m（仅 3.4% 超过 0.5 m）
 *   ⇒ 在 12 km 俯视（≈0.10 px/m）与 2800 m 近景（≈0.44 px/m）下都是亚像素。
 *
 * ★ 精确中心（为什么不用"两端经纬度的算术平均"当实例中心）
 *   引擎把实例中心 (lat/lon) 投影到墨卡托米，再沿 yaw 铺 sizeX —— 而 `degrees2meters` 的
 *   纬度方向是 log(tan(...))，**非线性**，所以"经纬度算术平均"投影出来并不是弦的墨卡托中点。
 *   实测 G55 一条 1060 m 的弦，两者差 7.7 mm（视觉上无所谓，但它让"端点精确重合"这句话只能
 *   说到毫米）。这里直接算墨卡托中点、再用**精确逆变换**回到纬度 ⇒ 相邻实例端点由浮点精度保证
 *   重合（离线实测 < 1e-8 m），引擎的接缝判定（2 m 端点网格 + 3×3 邻域）100% 命中，
 *   且判定的就是同一对点。
 * ---------------------------------------------------------------------------
 */

/**
 * 引擎墨卡托世界半径（米）。与 `globe3d/lib/math/MathUtils.degrees2meters` **必须一致**：
 * 那个函数用的是 `z = lon * 20037508.34 / 180`、`x = log(tan((90 + lat) * PI / 360)) * 20037508.34 / PI`。
 */
export const MERCATOR_WORLD = 20037508.34

/** 纬度 → 引擎北向坐标（米） */
export const mercatorNorth = (lat) => Math.log(Math.tan((90 + Number(lat)) * Math.PI / 360)) * MERCATOR_WORLD / Math.PI

/** 经度 → 引擎东向坐标（米） */
export const mercatorEast = (lon) => Number(lon) * MERCATOR_WORLD / 180

/** 引擎北向坐标（米）→ 纬度（`mercatorNorth` 的精确逆变换） */
export const latOfMercatorNorth = (north) =>
  (2 * Math.atan(Math.exp(Number(north) * Math.PI / MERCATOR_WORLD)) - Math.PI / 2) * 180 / Math.PI

/** 经纬度 → 引擎本地米（x = 北向、z = 东向） */
export const mercatorLocal = (lat, lon) => ({x: mercatorNorth(lat), z: mercatorEast(lon)})

/** 两端经纬度 → 引擎本地坐标下的 (北向米, 东向米) 增量 + 长度 + 引擎口径偏航角 */
export const mercatorDelta = (startLat, startLon, endLat, endLon) => {
  const dNorth = mercatorNorth(endLat) - mercatorNorth(startLat)
  const dEast = mercatorEast(endLon) - mercatorEast(startLon)

  return {dNorth, dEast, length: Math.hypot(dNorth, dEast), yaw: Math.atan2(-dEast, dNorth)}
}

/** 端点共用的键（度，默认 6 位小数 ≈ 0.11 m）：判断"这一点是否也被别的折线用到" */
export const endpointKey = (lat, lon, digits = 6) => `${Number(lat).toFixed(digits)}|${Number(lon).toFixed(digits)}`

/** 短于该值的边不铺（退化四边形），与既有 `HEAT_MIN_QUAD_M` 抬的是同一类门槛 */
export const RIBBON_MIN_EDGE_M = 0.05

/**
 * 自由端（路头 / 断头 / 数据缺口）沿走向的**内缩量**（米）：1.0 → **0.3**（第七轮）。
 *
 * ★ 为什么从 1.0 收到 0.3：1 m 是"给圆头端点留余量"拍的数，而实测路网里 357 个自由端
 *   （1020 段 / 2040 个端点，`diag_road_topology.mjs`）大多是**真正的路头**，切掉 1 m
 *   只会让路头比数据短一截（2800 m 近景 ≈ 0.44 px/m ⇒ 0.44 px，看不出来，但断头处的
 *   圆头会整体缩进）。0.3 m 已足够让圆头不与相邻要素压在一起（带宽 6~9 m），
 *   小于引擎 2 m 接缝网格，不会把接缝误判成自由端。
 * 内部接缝端**绝不内缩**（内缩会破坏接缝），改为外扩 `RIBBON_JOINT_OVERLAP_M`（见文件头）。
 */
export const RIBBON_FREE_END_TRIM_M = 0.3

/**
 * 近邻端点合并容差（米）：把彼此距离 ≤ 3 m 的"折线首/末顶点"归成**同一个接点**。
 *
 * 取 3 m 的依据：真实路网的路口节点量级是"同一条路的各个进口道折线"，
 * 数据侧给出的端点要么完全重合（实测 815/815），要么差几厘米（不同来源的数字化）；
 * 3 m 远小于最短弦长（p5 = 6.8 m）与最窄带宽（5.4 m），不会把两条平行的独立道路
 * （快速路双向车道间距通常 ≥ 10 m）并成一个接点。
 */
export const RIBBON_JOINT_MERGE_M = 3

/**
 * 接缝端沿走向的**外扩量**（米）：两侧各 1.2 m ⇒ 共 2.4 m 重叠（见文件头「接缝口径」）。
 *
 * 取 1.2 m 的上下界：
 *   · 下界 = 必须盖住"两侧端点都落在接点上"那条 1 px 缝在**近景**下的宽度
 *     （2800 m 视距 ≈ 0.44 px/m ⇒ 1.2 m ≈ 0.5 px；两侧合计 2.4 m ≈ 1.1 px > 1 px）；
 *   · 上界 = 必须远小于引擎的 2 m 接缝网格与最窄带宽（5.4 m），否则会把端点推出网格、
 *     并让重叠区在色带上显形。1.2 m 两者都满足（≤ 22% 带宽）。
 * ⚠️ 单端外扩还会被"该边长度的 35%"截断（见 `buildRibbonQuads`），
 *   避免在亚米级退化边上把四边形拉成异形。
 */
export const RIBBON_JOINT_OVERLAP_M = 1.2

/**
 * 斜接外扩上限（相对半宽的倍数）。
 * tan(|转角|/2) 在掉头附近会发散，外扩量钳在 `半宽 × 本值`（= 整条带宽）。
 * 约 127° 以上的急弯不再继续拉长，避免色带在折点甩出一条长刺。
 */
export const RIBBON_MITER_LIMIT = 2

/**
 * 近乎直线的接缝仍外扩这么多米。
 * 转角为 0 时斜接长度是 0，两端方端正好对接；留 0.15 m 是为了盖住
 * 端点重建的浮点误差，避免近景下露出一条发丝缝。
 */
export const RIBBON_JOINT_MIN_OVERLAP_M = 0.15

/**
 * 两条色带在共享顶点处、沿各自走向要外扩多少米，外侧边才会交于同一点。
 *
 * `turnRad` 是从第一条走向转到第二条走向的有符号转角（0 = 直线）。
 * 外扩 = max(两条半宽) × tan(|转角|/2)，再钳到 [最小重叠, 半宽 × 斜接上限]。
 * 两条路用较宽的那条算，窄的一侧多伸出去一点，转角外侧不会留楔形缺口。
 */
export const miterExtendM = (widthA, widthB, turnRad) => {
  const half = Math.max(Number(widthA) || 0, Number(widthB) || 0) / 2

  if (!(half > 0)) return RIBBON_JOINT_MIN_OVERLAP_M

  const halfTurn = Math.abs(Number(turnRad) || 0) / 2
  const limited = Math.min(halfTurn, Math.atan(RIBBON_MITER_LIMIT))
  const along = half * Math.tan(limited)

  return Math.max(RIBBON_JOINT_MIN_OVERLAP_M, Math.min(along, half * RIBBON_MITER_LIMIT))
}

/** 两条边在共享顶点处的转角（弧度，带符号） */
const turnRadOf = (a, b) => Math.atan2(a.ux * b.uz - a.uz * b.ux, a.ux * b.ux + a.uz * b.uz)

/**
 * 顶点链 → 贴地四边形实例参数（**不含颜色/业务字段**，调用方按返回的 `index` 合上自己的元数据）。
 *
 * ★ `jointOverlapM`（第七轮新增，默认 `RIBBON_JOINT_OVERLAP_M`）：接缝端沿走向**外扩**这么多米
 *   （两侧合计 2×overlap 的重叠），用来消掉方端硬切在同一条直线上对接时那条 1 px 浅色缝
 *   （机制见文件头）。传 0 = 回到第一版的"接缝端既不内缩也不外扩"。
 *
 * @param {object} o
 * @param {Array<{lat:number, lon:number}>} o.vertices  真实折线顶点（≥ 2 个，WGS84）
 * @param {(edgeIndex:number)=>number} o.widthOf         第 i 条边的带宽（米）；hneg 恒为常数，
 *                                                       卡塔尔按真实 `highway` 等级分层
 * @param {boolean} [o.joinStart]  起点是否与**链外**要素共点（= 接缝：不内缩，并外扩 overlap）
 * @param {boolean} [o.joinEnd]    终点同上
 * @param {number} [o.minEdgeM]    短于此值的边不铺（默认 `RIBBON_MIN_EDGE_M`；巡游线用 6 m）
 * @param {number} [o.freeEndTrimM] 自由端内缩量（默认 `RIBBON_FREE_END_TRIM_M`；巡游线传 0）
 * @param {number} [o.jointOverlapM] 接缝端外扩量（默认 `RIBBON_JOINT_OVERLAP_M`；`miter: true` 时不用它）
 * @param {boolean} [o.miter] 接缝端按转角斜接（外侧边交于一点），并给出 `capStart/capEnd`
 * @param {{ux:number, uz:number}|null} [o.prevDir] 链起点外侧、指向本链的上一段走向
 * @param {number} [o.prevWidth] 上一段带宽（米）
 * @param {{ux:number, uz:number}|null} [o.nextDir] 链终点外侧、离开本链的下一段走向
 * @param {number} [o.nextWidth] 下一段带宽（米）
 * @returns {Array<{index:number, lat:number, lon:number, sizeX:number, sizeZ:number, yaw:number,
 *                  length:number, trimStart:number, trimEnd:number,
 *                  extendStart:number, extendEnd:number,
 *                  capStart:'butt'|'round', capEnd:'butt'|'round',
 *                  turnStart:number|null, turnEnd:number|null}>}
 *          `index` = 该实例对应的边下标（= 顶点 i → i+1）；`trimStart/trimEnd` 为负 =
 *          该端**外扩**了多少米（`extendStart` = max(0, -trimStart) 是它的正值形式）；
 *          `turnStart/turnEnd` 只在有相邻边时给出（用于留痕/验收：转角越大，弯道外侧的
 *          楔形缺口越深）。
 */
export const buildRibbonQuads = ({
  vertices,
  widthOf,
  joinStart = false,
  joinEnd = false,
  minEdgeM = RIBBON_MIN_EDGE_M,
  freeEndTrimM = RIBBON_FREE_END_TRIM_M,
  jointOverlapM = RIBBON_JOINT_OVERLAP_M,
  miter = false,
  prevDir = null,
  prevWidth = 0,
  nextDir = null,
  nextWidth = 0,
} = {}) => {
  const count = Array.isArray(vertices) ? vertices.length : 0

  if (count < 2 || typeof widthOf !== 'function') return []

  const local = vertices.map((v) => {
    const lat = Number(v?.lat)
    const lon = Number(v?.lon)

    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null

    return mercatorLocal(lat, lon)
  })

  // 先把每条边算出来（边 i = 顶点 i → i+1）：方向/长度/朝向都在这套米制里
  const edges = new Array(count - 1).fill(null)

  for (let i = 0; i < count - 1; i++) {
    const a = local[i]
    const b = local[i + 1]

    if (!a || !b) continue

    const dx = b.x - a.x
    const dz = b.z - a.z
    const length = Math.hypot(dx, dz)

    if (!(length > minEdgeM)) continue

    const width = Number(widthOf(i))

    // 带宽非法/为 0 ⇒ 这条边不铺，并且**不算"相邻"**（邻居会按自由端处理，而不是接缝）
    if (!(width > 0)) continue

    edges[i] = {
      length,
      ux: dx / length,
      uz: dz / length,
      width,
      yaw: Math.atan2(-dz, dx),
      // 墨卡托中点：实例中心的基准（见文件头「精确中心」），端点由 center ± sizeX/2 精确还原
      midX: (a.x + b.x) / 2,
      midZ: (a.z + b.z) / 2,
    }
  }

  const out = []
  // 接缝端的外扩量：既不能超过调用方给的值，也不能超过该边长的 35%（退化边保护）
  const overlapOf = (edge) => Math.max(0, Math.min(Number(jointOverlapM) || 0, edge.length * 0.35))

  for (let i = 0; i < edges.length; i++) {
    const edge = edges[i]

    if (!edge) continue

    // 只有**相邻且真的铺出来**的那条边才算"共享这个顶点"（缺口处不接缝，改自由端内缩）
    const hasPrev = i > 0 && edges[i - 1] !== null
    const hasNext = i < edges.length - 1 && edges[i + 1] !== null
    const isJoinStart = hasPrev || joinStart
    const isJoinEnd = hasNext || joinEnd
    const overlap = overlapOf(edge)
    const trimCap = edge.length * 0.25
    const extendOf = (neighbor, turn) => {
      if (!miter) return overlap

      if (neighbor) return miterExtendM(neighbor.width, edge.width, turn)

      return miterExtendM(edge.width, edge.width, 0)
    }
    // ★ 接缝端 = **负 trim**（沿走向外扩）；自由端 = 正 trim（内缩，见文件头）
    //   miter 时外扩量由转角算出，使相邻色带的外侧边交于同一点。
    const incoming = hasPrev
      ? edges[i - 1]
      : (i === 0 && prevDir ? {ux: prevDir.ux, uz: prevDir.uz, width: prevWidth || edge.width} : null)
    const outgoing = hasNext
      ? edges[i + 1]
      : (i === edges.length - 1 && nextDir ? {ux: nextDir.ux, uz: nextDir.uz, width: nextWidth || edge.width} : null)
    const turnStart = incoming ? turnRadOf(incoming, edge) : 0
    const turnEnd = outgoing ? turnRadOf(edge, outgoing) : 0
    // miter：几何端点正好落在折点上，不外扩。斜接由片元沿角平分线切开，避免半透明叠出深色缝。
    const extendStart = !isJoinStart ? 0 : (miter ? 0 : extendOf(incoming, turnStart))
    const extendEnd = !isJoinEnd ? 0 : (miter ? 0 : extendOf(outgoing, turnEnd))
    const trimStart = miter ? 0 : (isJoinStart ? -extendStart : Math.min(freeEndTrimM, trimCap))
    const trimEnd = miter ? 0 : (isJoinEnd ? -extendEnd : Math.min(freeEndTrimM, trimCap))
    const sizeX = edge.length - trimStart - trimEnd

    if (!(sizeX > 0)) continue

    // 覆盖区间沿走向是 [trimStart, length - trimEnd]：中心的偏移量按它算，
    // **接缝端因此仍然精确落在原顶点上**（只有自由端被收进去、只有接缝端被外扩出去，
    //  差值 = 该端的 trim；外扩端 = 两侧各多出 overlap ⇒ 重叠 2×overlap）。
    const offset = (trimStart - trimEnd) / 2
    const centerX = edge.midX + edge.ux * offset
    const centerZ = edge.midZ + edge.uz * offset

    out.push({
      index: i,
      // ★ 精确中心：墨卡托（中心）→ 纬度走精确逆变换、经度按线性反解（墨卡托经度是线性的）
      lat: latOfMercatorNorth(centerX),
      lon: centerZ * 180 / MERCATOR_WORLD,
      sizeX,
      sizeZ: edge.width,
      yaw: edge.yaw,
      length: edge.length,
      trimStart,
      trimEnd,
      // 留痕用：这一端沿走向外扩了多少米（0 = 内缩端 / 不外扩）
      extendStart: Math.max(0, -trimStart),
      extendEnd: Math.max(0, -trimEnd),
      // 路网一律矩形端。半转角交给片元：0 = 垂直切断，非 0 = 沿角平分线与邻段拼接。
      capStart: miter ? 'butt' : (isJoinStart ? 'butt' : 'round'),
      capEnd: miter ? 'butt' : (isJoinEnd ? 'butt' : 'round'),
      miterStart: miter && isJoinStart ? turnStart / 2 : 0,
      miterEnd: miter && isJoinEnd ? turnEnd / 2 : 0,
      turnStart: hasPrev ? turnRadOf(edges[i - 1], edge) : null,
      turnEnd: hasNext ? turnRadOf(edge, edges[i + 1]) : null,
    })
  }

  return out
}

/**
 * 端点共用表：把每条折线的**首/末顶点**计数（内部顶点不算 —— 它们是同一条折线的接点，
 * 不属于"跨折线的路口"）。命中 ≥ 2 次 ⇒ 该端与别的折线共点 ⇒ 走接缝，不内缩。
 */
export const buildEndpointUsage = (polylines, keyOf = (lat, lon) => endpointKey(lat, lon)) => {
  const usage = new Map()

  const bump = (lat, lon) => {
    const lat0 = Number(lat)
    const lon0 = Number(lon)

    if (!Number.isFinite(lat0) || !Number.isFinite(lon0)) return

    const key = keyOf(lat0, lon0)

    usage.set(key, (usage.get(key) || 0) + 1)
  }

  for (const line of polylines || []) {
    if (!Array.isArray(line) || line.length < 2) continue

    bump(line[0].lat, line[0].lon)
    bump(line[line.length - 1].lat, line[line.length - 1].lon)
  }

  return usage
}

/** 该端点是否被 ≥ 2 条折线共用（= 接缝端，不能内缩） */
export const isSharedEndpoint = (usage, lat, lon) => (usage?.get?.(endpointKey(lat, lon)) || 0) > 1

/**
 * ★ 第七轮新增：**近邻端点合并（节点归并）**——把"折线首/末顶点"里彼此距离 ≤ `tolM` 米的
 * 归成**同一个接点**，并据此算"这个接点被几条折线用到"（= 接缝判定口径）。
 *
 * 与既有 `buildEndpointUsage` / `isSharedEndpoint`（**精确键**，6 位小数 ≈ 0.11 m）的关系：
 *   · 那两个函数**一个字节都没改**，默认行为不变（其他地方——如 `trafficLightMock` 的路口
 *     度统计——继续用精确键，本轮不动它）；
 *   · 本函数是"米级容差"的那一份：容差从 0.11 m 放宽到 3 m，并在返回对象上给出
 *     `snap()`（把端点吸附到接点代表坐标）与 `isShared()`（该端点所在接点是否被 ≥2 条折线共用）。
 *
 * 为什么还要 `snap()`：光是"判成接缝、不内缩"只解决了端点**各自的收缩**；
 * 若两条折线的端点本来就差几厘米，各自不外扩时仍会留下那几厘米的缝。把两侧吸附到**同一个
 * 接点坐标**，接缝端才真的是同一个点（再叠 `buildRibbonQuads` 的 1.2 m 外扩 ⇒ 连成一条）。
 *
 * ⚠️ 真实数据实测（1020 段）：815 处接点**本来就完全重合**，`snap()` 一个端点都没有移动
 *    （`stats.moved === 0`）；这个能力是**防御性**的，不改变现有画面。
 *
 * @param {Array<Array<{lat:number, lon:number}>>} polylines 折线集合
 * @param {number} [tolM] 合并容差（米，默认 `RIBBON_JOINT_MERGE_M` = 3）
 * @returns {{
 *   tolM:number,
 *   nodes:Array<{lat:number, lon:number, x:number, z:number, count:number, lines:Set<number>}>,
 *   nodeAt:(lat:number, lon:number)=>({lat:number, lon:number, x:number, z:number, count:number, lines:Set<number>}|null),
 *   snap:(lat:number, lon:number)=>{lat:number, lon:number},
 *   isShared:(lat:number, lon:number)=>boolean,
 *   stats:{endpoints:number, nodes:number, sharedNodes:number, moved:number, movedMaxM:number}
 * }}
 */
export const buildJointNodes = (polylines, tolM = RIBBON_JOINT_MERGE_M) => {
  const tol = Number(tolM) > 0 ? Number(tolM) : RIBBON_JOINT_MERGE_M
  const nodes = []
  /** 网格（格边长 = 容差）→ 接点下标数组：查询只看 3×3 邻域即可覆盖 tol 内的所有接点 */
  const grid = new Map()
  let endpoints = 0
  let moved = 0
  let movedMaxM = 0

  const cellKey = (x, z) => `${Math.floor(x / tol)}|${Math.floor(z / tol)}`
  const findAt = (x, z) => {
    let best = null
    let bestD = tol
    const gx = Math.floor(x / tol)
    const gz = Math.floor(z / tol)

    for (let dx = -1; dx <= 1; dx++) {
      for (let dz = -1; dz <= 1; dz++) {
        const bucket = grid.get(`${gx + dx}|${gz + dz}`)

        if (!bucket) continue

        for (const idx of bucket) {
          const d = Math.hypot(nodes[idx].x - x, nodes[idx].z - z)

          if (d <= bestD) {
            best = nodes[idx]
            bestD = d
          }
        }
      }
    }

    return best
  }

  const currentNode = (lat, lon) => {
    const x = mercatorNorth(lat)
    const z = mercatorEast(lon)

    if (!Number.isFinite(x) || !Number.isFinite(z)) return null

    return findAt(x, z)
  }

  const bump = (lat, lon, lineIndex) => {
    const lat0 = Number(lat)
    const lon0 = Number(lon)

    if (!Number.isFinite(lat0) || !Number.isFinite(lon0)) return

    const x = mercatorNorth(lat0)
    const z = mercatorEast(lon0)
    let node = findAt(x, z)

    if (!node) {
      // 接点代表坐标 = **首个落点**（不做平均）：确定性好、不会因遍历顺序让接点漂移；
      // 实测同簇成员本来就重合，取首点与取质心等值。
      node = { lat: latOfMercatorNorth(x), lon: z * 180 / MERCATOR_WORLD, x, z, count: 0, lines: new Set() }
      nodes.push(node)

      const key = cellKey(x, z)
      const bucket = grid.get(key) || []

      bucket.push(nodes.length - 1)
      grid.set(key, bucket)
    } else {
      const d = Math.hypot(node.x - x, node.z - z)

      if (d > 0) {
        moved += 1
        movedMaxM = Math.max(movedMaxM, d)
      }
    }

    endpoints += 1
    node.count += 1

    if (Number.isInteger(lineIndex)) node.lines.add(lineIndex)
  }

  for (let i = 0; i < (polylines || []).length; i++) {
    const line = polylines[i]

    if (!Array.isArray(line) || line.length < 2) continue

    bump(line[0]?.lat, line[0]?.lon, i)
    bump(line[line.length - 1]?.lat, line[line.length - 1]?.lon, i)
  }

  return {
    tolM: tol,
    nodes,
    nodeAt: currentNode,
    /** 把端点吸附到它所属接点的代表坐标（不属于任何接点、或坐标非法时原样返回） */
    snap: (lat, lon) => {
      const node = currentNode(lat, lon)

      return node ? { lat: node.lat, lon: node.lon } : { lat: Number(lat), lon: Number(lon) }
    },
    /**
     * 该端点所在的接点是否被 ≥ 2 条折线用到（= 接缝端）。口径与 `isSharedEndpoint` 一致：
     * 按**出现次数**计数（同一条折线的首=末的闭合环也会计 2 ⇒ 闭合处不内缩，正好是对的）。
     */
    isShared: (lat, lon) => {
      const node = currentNode(lat, lon)

      return Boolean(node && node.count > 1)
    },
    stats: {
      endpoints,
      nodes: nodes.length,
      sharedNodes: nodes.filter((node) => node.count > 1).length,
      moved,
      movedMaxM,
    },
  }
}

/** `buildJointNodes` 结果的独立查询函数（对偶于 `isSharedEndpoint`，便于只拿到表的地方调用） */
export const isSharedJointNode = (jointNodes, lat, lon) => Boolean(jointNodes?.isShared?.(lat, lon))

const unitEdge = (a, b) => {
  if (!a || !b) return null

  const dx = b.x - a.x
  const dz = b.z - a.z
  const length = Math.hypot(dx, dz)

  if (!(length > RIBBON_MIN_EDGE_M)) return null

  return {ux: dx / length, uz: dz / length}
}

/**
 * 每条折线首尾的「最佳续接」。
 *
 * 路段与路段是分开的折线，链内斜接看不到链外的下一段。这里把落在同一接点
 * （容差与 `buildJointNodes` 相同）上的端点配成一对：转角最小的那条当作续接，
 * 返回它的走向和带宽，供 `buildRibbonQuads({ miter: true, prevDir, nextDir })` 使用。
 *
 * 走向口径与色带一致：`ux` = 北向、`uz` = 东向。
 *   · `start` = 指向本链起点的上一段走向（到达接点）
 *   · `end`   = 离开本链终点的下一段走向
 * 找不到续接（真正的路头，或夹角已经接近掉头）时该端为 null。
 *
 * @param {Array<{vertices: Array<{lat:number, lon:number}>, width:number}>} lines
 * @returns {Array<{start: {ux:number, uz:number, width:number}|null, end: {ux:number, uz:number, width:number}|null}>}
 */
export const ribbonEndContinuations = (lines) => {
  const tol = RIBBON_JOINT_MERGE_M
  const prepared = (lines || []).map((line) => {
    const vertices = Array.isArray(line?.vertices) ? line.vertices : []
    const width = Number(line?.width) > 0 ? Number(line.width) : 0
    const local = vertices.map((v) => mercatorLocal(v?.lat, v?.lon))
    let first = null
    let last = null

    for (let i = 0; i < local.length - 1; i++) {
      const dir = unitEdge(local[i], local[i + 1])

      if (!dir) continue

      if (!first) first = dir

      last = dir
    }

    return {vertices, width, first, last}
  })

  const nodes = []
  const grid = new Map()
  const cellKey = (x, z) => `${Math.floor(x / tol)}|${Math.floor(z / tol)}`
  const findAt = (x, z) => {
    let best = null
    let bestD = tol
    const gx = Math.floor(x / tol)
    const gz = Math.floor(z / tol)

    for (let dx = -1; dx <= 1; dx++) {
      for (let dz = -1; dz <= 1; dz++) {
        const bucket = grid.get(`${gx + dx}|${gz + dz}`)

        if (!bucket) continue

        for (const idx of bucket) {
          const d = Math.hypot(nodes[idx].x - x, nodes[idx].z - z)

          if (d <= bestD) {
            best = nodes[idx]
            bestD = d
          }
        }
      }
    }

    return best
  }
  const addIncident = (lat, lon, incident) => {
    const lat0 = Number(lat)
    const lon0 = Number(lon)

    if (!Number.isFinite(lat0) || !Number.isFinite(lon0)) return

    const x = mercatorNorth(lat0)
    const z = mercatorEast(lon0)
    let node = findAt(x, z)

    if (!node) {
      node = {x, z, incidents: []}
      nodes.push(node)

      const key = cellKey(x, z)
      const bucket = grid.get(key) || []

      bucket.push(nodes.length - 1)
      grid.set(key, bucket)
    }

    node.incidents.push(incident)
  }

  prepared.forEach((line, index) => {
    if (!line.first || !line.last || line.vertices.length < 2) return

    addIncident(line.vertices[0].lat, line.vertices[0].lon, {
      line: index,
      end: 'start',
      ux: line.first.ux,
      uz: line.first.uz,
      width: line.width,
    })
    addIncident(line.vertices[line.vertices.length - 1].lat, line.vertices[line.vertices.length - 1].lon, {
      line: index,
      end: 'end',
      ux: line.last.ux,
      uz: line.last.uz,
      width: line.width,
    })
  })

  const bestNeighbor = (incident, outgoing) => {
    const node = incident && findAt(mercatorNorth(incident.lat), mercatorEast(incident.lon))

    if (!node) return null

    let winner = null
    let bestAbs = Infinity

    for (const other of node.incidents) {
      if (other.line === incident.line && other.end === incident.end) continue

      const self = {ux: incident.ux, uz: incident.uz}
      let prev
      let next

      if (outgoing) {
        next = self
        prev = other.end === 'end'
          ? other
          : {ux: -other.ux, uz: -other.uz}
      } else {
        prev = self
        next = other.end === 'start'
          ? other
          : {ux: -other.ux, uz: -other.uz}
      }

      const turn = Math.abs(turnRadOf(prev, next))

      if (turn < bestAbs) {
        bestAbs = turn
        winner = outgoing
          ? {ux: prev.ux, uz: prev.uz, width: other.width}
          : {ux: next.ux, uz: next.uz, width: other.width}
      }
    }

    // 接近掉头就不当续接：那是两条路对向顶在同一个点，硬斜接会甩出长刺
    if (!winner || bestAbs > Math.PI * 0.85) return null

    return winner
  }

  return prepared.map((line, index) => {
    if (!line.first || !line.last || line.vertices.length < 2) return {start: null, end: null}

    const startLat = line.vertices[0].lat
    const startLon = line.vertices[0].lon
    const endLat = line.vertices[line.vertices.length - 1].lat
    const endLon = line.vertices[line.vertices.length - 1].lon

    return {
      start: bestNeighbor({
        line: index,
        end: 'start',
        lat: startLat,
        lon: startLon,
        ux: line.first.ux,
        uz: line.first.uz,
      }, true),
      end: bestNeighbor({
        line: index,
        end: 'end',
        lat: endLat,
        lon: endLon,
        ux: line.last.ux,
        uz: line.last.uz,
      }, false),
    }
  })
}

/** 端点相距不超过这么多米，才考虑接成同一条路（再远就是另一条路或路口） */
export const RIBBON_BRIDGE_MAX_GAP_M = 12

/** 走向差超过这个角就不当成“错位的同一条路”（路口不曲线合并） */
export const RIBBON_BRIDGE_MAX_TURN = 40 * Math.PI / 180

/** 小于这个距离直接并到同一个点，不再插曲线 */
const RIBBON_FLUSH_M = 0.45

const leaveDir = (ep) => (ep.end === 'end' ? {ux: ep.ux, uz: ep.uz} : {ux: -ep.ux, uz: -ep.uz})

const arriveDir = (ep) => (ep.end === 'start' ? {ux: ep.ux, uz: ep.uz} : {ux: -ep.ux, uz: -ep.uz})

const cubicPoint = (p0, p1, p2, p3, t) => {
  const u = 1 - t

  return {
    x: u * u * u * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t * t * t * p3.x,
    z: u * u * u * p0.z + 3 * u * u * t * p1.z + 3 * u * t * t * p2.z + t * t * t * p3.z,
  }
}

/**
 * 把挨得很近、但没对齐的路段端点接起来。
 *
 *   · 距离 ≤ 0.45 m：两端收到同一个点，交给原来的斜接；
 *   · 0.45–12 m 且走向差 ≤ 40°：在两端之间插一条三次贝塞尔，弯过去，不留断口；
 *   · 更远，或夹角已经是路口：不动。
 *
 * 只连接“彼此都是对方最佳续接”的一对端点，避免一条路同时去接旁边两条。
 *
 * @param {Array<{vertices: Array<{lat:number, lon:number}>, width:number}>} lines
 * @returns {{
 *   vertices: Array<Array<{lat:number, lon:number}>>,
 *   joinStart: boolean[],
 *   joinEnd: boolean[],
 *   bridged: Set<string>,
 *   bridges: Array<{from:number, to:number, quads: Array}>
 * }}
 */
export const linkRoadEnds = (lines) => {
  const source = lines || []
  const vertices = source.map((line) => (line?.vertices || []).map((v) => ({lat: Number(v.lat), lon: Number(v.lon)})))
  const prepared = source.map((line, index) => {
    const local = vertices[index].map((v) => mercatorLocal(v.lat, v.lon))
    let first = null
    let last = null

    for (let i = 0; i < local.length - 1; i++) {
      const dir = unitEdge(local[i], local[i + 1])

      if (!dir) continue

      if (!first) first = dir

      last = dir
    }

    return {width: Number(line?.width) > 0 ? Number(line.width) : 0, first, last, local}
  })

  const ends = []

  prepared.forEach((line, index) => {
    if (!line.first || !line.last || vertices[index].length < 2) return

    const last = vertices[index].length - 1

    ends.push({
      line: index,
      end: 'start',
      lat: vertices[index][0].lat,
      lon: vertices[index][0].lon,
      x: line.local[0].x,
      z: line.local[0].z,
      ux: line.first.ux,
      uz: line.first.uz,
      width: line.width,
    })
    ends.push({
      line: index,
      end: 'end',
      lat: vertices[index][last].lat,
      lon: vertices[index][last].lon,
      x: line.local[last].x,
      z: line.local[last].z,
      ux: line.last.ux,
      uz: line.last.uz,
      width: line.width,
    })
  })

  const best = new Map()

  for (const ep of ends) {
    let winner = null
    let bestScore = Infinity

    for (const other of ends) {
      if (other.line === ep.line) continue

      const dist = Math.hypot(ep.x - other.x, ep.z - other.z)

      if (!(dist <= RIBBON_BRIDGE_MAX_GAP_M)) continue

      const turn = Math.abs(turnRadOf(leaveDir(ep), arriveDir(other)))

      if (turn > RIBBON_BRIDGE_MAX_TURN) continue

      const score = dist + turn * 12

      if (score < bestScore) {
        bestScore = score
        winner = other
      }
    }

    if (winner) best.set(`${ep.line}:${ep.end}`, winner)
  }

  const joinStart = source.map(() => false)
  const joinEnd = source.map(() => false)
  const bridged = new Set()
  const bridges = []
  const seen = new Set()

  for (const ep of ends) {
    const other = best.get(`${ep.line}:${ep.end}`)

    if (!other || best.get(`${other.line}:${other.end}`) !== ep) continue

    const pair = ep.line < other.line || (ep.line === other.line && ep.end < other.end)
      ? `${ep.line}:${ep.end}|${other.line}:${other.end}`
      : `${other.line}:${other.end}|${ep.line}:${ep.end}`

    if (seen.has(pair)) continue

    seen.add(pair)

    const dist = Math.hypot(ep.x - other.x, ep.z - other.z)

    if (dist <= RIBBON_FLUSH_M) {
      const mid = {
        lat: latOfMercatorNorth((ep.x + other.x) / 2),
        lon: ((ep.z + other.z) / 2) * 180 / MERCATOR_WORLD,
      }
      const put = (point) => {
        const at = point.end === 'start' ? 0 : vertices[point.line].length - 1

        vertices[point.line][at] = {lat: mid.lat, lon: mid.lon}
      }

      put(ep)
      put(other)
      joinStart[ep.line] = ep.end === 'start' ? true : joinStart[ep.line]
      joinEnd[ep.line] = ep.end === 'end' ? true : joinEnd[ep.line]
      joinStart[other.line] = other.end === 'start' ? true : joinStart[other.line]
      joinEnd[other.line] = other.end === 'end' ? true : joinEnd[other.line]
      continue
    }

    const from = ep
    const to = other
    const leave = leaveDir(from)
    const arrive = arriveDir(to)
    const handle = Math.min(8, Math.max(dist * 0.5, 1.2))
    const p0 = {x: from.x, z: from.z}
    const p3 = {x: to.x, z: to.z}
    const p1 = {x: p0.x + leave.ux * handle, z: p0.z + leave.uz * handle}
    const p2 = {x: p3.x - arrive.ux * handle, z: p3.z - arrive.uz * handle}
    const steps = Math.min(12, Math.max(4, Math.ceil(dist / 1.6)))
    const samples = []

    for (let i = 0; i <= steps; i++) {
      const point = cubicPoint(p0, p1, p2, p3, i / steps)

      samples.push({lat: latOfMercatorNorth(point.x), lon: point.z * 180 / MERCATOR_WORLD})
    }

    const width = Math.max(from.width, to.width)
    const quads = buildRibbonQuads({
      vertices: samples,
      widthOf: () => width,
      joinStart: true,
      joinEnd: true,
      miter: true,
      prevDir: leave,
      prevWidth: width,
      nextDir: arrive,
      nextWidth: width,
    })

    quads.forEach((quad, index) => {
      quad.t = (index + 0.5) / quads.length
    })

    bridges.push({from: from.line, to: to.line, fromEnd: from.end, toEnd: to.end, quads})
    bridged.add(`${from.line}:${from.end}`)
    bridged.add(`${to.line}:${to.end}`)
    if (from.end === 'start') joinStart[from.line] = true
    else joinEnd[from.line] = true
    if (to.end === 'start') joinStart[to.line] = true
    else joinEnd[to.line] = true
  }

  return {vertices, joinStart, joinEnd, bridged, bridges}
}
