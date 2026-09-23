/**
 * 成因雷达图 · ECharts option 工厂（纯函数：不碰 DOM、不建实例，可被 Node/SSR 静态验证）。
 *
 * ── 为什么不用 `series.type='radar'` 画数据面 ─────────────────────────────
 * 业务红线（v3 §5.3.1：「缺数据的维度必须留缺口，不得补 0」）在 ECharts 的 radar 系列上
 * **表达不出来**，这不是配置问题，是它的实现决定的：
 *
 *   `node_modules/echarts/lib/chart/radar/radarLayout.js`
 *     · 缺失值 → `getValueMissingPoint(coordSys)` = **[cx, cy]（圆心）**，即缺数据维度被画成"缩到圆心"；
 *     · 结尾 `points[idx].push(firstPoint.slice())` → **无条件闭合**多边形（源码注释自带 TODO：
 *       "Is it appropriate to connect to the next data when some data is missing?"）。
 *   radar 系列也**没有** `connectNulls`（`lib/chart/radar/*` 里搜不到该选项）。
 *   结果：给 null 会被读成"贴着圆心的一个点"，还会有一条边横穿图心——比补 0 更糟，
 *   因为它同时伪造了"数据存在但值很小"的观感。
 *
 * ── 本方案 ───────────────────────────────────────────────────────────────
 * 「雷达的轴 / 网格 / 维名」交给 ECharts 的 radar 组件（`shape: 'polygon'` 的多边形网格、
 * 轴名支持 rich 富文本，正好还原原来的「维名 + 数值 / 维名 —」两色标签）；
 * 「数据面」由一个 `series.type='custom'`（`coordinateSystem: 'none'`）**按连续非空段**绘制：
 *   · 段长 ≥3 → 画 polygon（闭合，与原 SVG 的 `<polygon>` 一致）
 *   · 段长 < 3 → 画 polyline（不闭合，与原 SVG 的 `<polyline>` 一致）
 * 缺口处**什么都不画**：没有点、没有线、没有面 —— 因此不存在"被读成 0"的可能。
 *
 * 几何与 ECharts radar 的对齐方式（照抄 `lib/coord/radar/Radar.js` 的 resize/coordToPoint）：
 *   cx = parsePercent(center[0], width)      cy = parsePercent(center[1], height)
 *   r  = parsePercent(radius, min(width, height) / 2)
 *   angle_i = startAngle + i·2π/n（弧度，startAngle=90°）
 *   point_i = [cx + r·cos(angle_i), cy − r·sin(angle_i)]      ← 注意 y 是**减**（屏幕 y 向下）
 *   指标 max=1 / min=0 时 dataToCoord(v) = v · r。
 * 常数（与原手写 SVG 的 viewBox 340 一一对应）：
 *   中心 (170, 176) → ['50%', '51.8%']；半径 116 → 116 / (340/2) = 68%
 *
 * 轴序：ECharts 雷达的轴是**逆时针**排布（`angle_i` 随 i 增大），原手写 SVG 是顺时针
 * （`-90° + i·360/n`）。这里把「第 0 轴保持不动、其余逆序」做一次镜像，画出来与原图逐轴同方位。
 */

/** 原手写 SVG 的基准尺寸（viewBox 340）—— 所有像素换算都以它为基准 */
export const RADAR_BASE = 340
/** 雷达中心（对应原 SVG 的 (170, 176)） */
export const RADAR_CENTER = ['50%', '51.8%']
/** 雷达半径百分比（对应原 SVG 的 116 = 340/2 的 68%） */
export const RADAR_RADIUS_PCT = 68
/** 起始角（度）：12 点方向 */
export const RADAR_START_ANGLE = 90
/**
 * 网格圈数。
 * 原手写 SVG 用 4 圈（RINGS = [0.25, 0.5, 0.75, 1]），但 ECharts 在「min=0 / max=1 + splitNumber=4」
 * 时算出的刻度间隔是 0.25，会被 `lib/coord/axisAlignTicks.js` 判为"非整数刻度"并在**开发模式**下
 * 每个轴打一条 console 警告（`The ticks may be not readable when set min: 0, max: 1 and alignTicks: true`）。
 * 验收要求控制台干净，故取 ECharts 雷达的默认 5 圈（间隔 0.2，同样等分 0–1）。要换回 4 圈改这里即可。
 */
export const RADAR_SPLIT_NUMBER = 5

const isVoidValue = (v) => v === null || v === undefined

/**
 * 把后端 radar 数据整理成"ECharts 轴序"的模型（含缺口分段）。
 *
 * @param {object} radar 后端 `visualization.radar`（数据接入与改造前**完全一致**）
 * @returns {{axes: object[], values: (number|null)[], missing: boolean[], runs: number[][], labels: string[], n: number}}
 *   axes    与 ECharts radar.indicator 同序
 *   values  与 axes 同序（null = 缺数据，**原样保留，绝不补 0**）
 *   runs    连续非空段的索引数组（缺口处自然断开）
 *   labels  各轴维名（供容器 data-* 语义锚点使用，画布外的 DOM 也需要这份名字）
 */
export const buildRadarModel = (radar) => {
  const axesRaw = Array.isArray(radar?.indicator) ? radar.indicator : []
  const valuesRaw = Array.isArray(radar?.series?.[0]?.value) ? radar.series[0].value : []

  // ① 旋转：把「第一个缺数据维度」转到索引 0 ——
  //    这样非空段不会跨数组首尾（否则一段连续数据会被数组边界切成两段）。
  const k = valuesRaw.findIndex(isVoidValue)
  const rotate = (arr) => (k > 0 ? [...arr.slice(k), ...arr.slice(0, k)] : [...arr])
  const axesRotated = rotate(axesRaw)
  const valuesRotated = rotate(valuesRaw)

  // ② 镜像：ECharts 轴序是逆时针，原图是顺时针（见文件头说明）
  const mirror = (arr) => (arr.length > 1 ? [arr[0], ...arr.slice(1).reverse()] : [...arr])
  const axes = mirror(axesRotated)
  const values = mirror(valuesRotated)

  const missing = values.map(isVoidValue)

  // ③ 连续非空段（缺口即断开；不做任何补值）
  const runs = []
  let cur = []

  values.forEach((v, i) => {
    if (isVoidValue(v)) {
      if (cur.length) runs.push(cur)
      cur = []
      return
    }

    cur.push(i)
  })

  if (cur.length) runs.push(cur)

  return {
    axes,
    values,
    missing,
    runs,
    labels: axes.map((a) => a?.name ?? ''),
    n: Math.max(axes.length, 1),
  }
}

/** 百分比 / 数值 → 像素（与 ECharts `numberUtil.parsePercent` 同规则） */
const parsePercent = (value, total) => {
  if (typeof value === 'string' && value.trim().endsWith('%')) {
    return (parseFloat(value) / 100) * total
  }

  return Number(value) || 0
}

/** 维名进 rich 文本前把 token 分隔符抹掉（维名里出现 {}| 会把富文本拆坏） */
const escapeRich = (value) => String(value ?? '').replace(/[{}|]/g, ' ')

/**
 * 轴标签（rich 富文本）：
 *   有数据 → `{n|维名} {v|0.42}`（维名用普通字色，数值用数据色加粗 —— 与原 `<tspan class="axis-value">` 一致）
 *   缺数据 → `{m|维名 —}`（整体用"缺数据灰" —— 与原 `.missing` / `<tspan class="axis-missing">—` 一致）
 */
export const radarAxisLabel = (model, index) => {
  const name = escapeRich(model.axes[index]?.name ?? '')

  if (model.missing[index]) return `{m|${name} —}`

  return `{n|${name}} {v|${Number(model.values[index]).toFixed(2)}}`
}

/**
 * 生成成因雷达的 ECharts option。
 *
 * @param {object}   o
 * @param {object}   o.model     buildRadarModel(radar) 的结果
 * @param {object}   o.radar     后端 radar 原始数据（只用于 null_dims / 口径文案，图本身不用）
 * @param {object}   o.colors    { stroke, fill, grid, spoke, label, missing }
 * @param {object}   o.palette   chartPalette 的色板（字体等）
 * @param {number}   o.fontSize  维名等效字号（px）
 * @param {number}   o.nameGap   维名外移距离（px）
 * @param {number}   o.dotRadius 数据点半径（px）
 * @param {object}   o.motion    { animation, animationDuration, animationEasing }
 */
export const buildCauseRadarOption = ({
  model,
  colors,
  palette,
  fontSize = 11,
  nameGap = 28,
  dotRadius = 3,
  motion = {},
}) => {
  const geometry = {
    center: RADAR_CENTER,
    radius: `${RADAR_RADIUS_PCT}%`,
    startAngle: RADAR_START_ANGLE,
  }

  /** 数据面：一个自定义系列，按段绘制（renderItem 里拿容器像素尺寸自己算坐标） */
  const dataSeries = {
    type: 'custom',
    // 'none' = 不挂任何坐标系：坐标全部按像素自算（ECharts 不给 radar 坐标系挂 custom 系列，
    // `lib/chart/custom/CustomView.js` 的 prepareCustoms 只有 cartesian2d/polar/geo/singleAxis/calendar）
    coordinateSystem: 'none',
    name: 'radar-data',
    silent: true,
    z: 3,
    // 逐段手绘的形状不做补间动画：缺口语义要一眼看清，不要"生长中"的中间态
    animation: false,
    data: [0],
    renderItem: (params, api) => {
      const width = api.getWidth()
      const height = api.getHeight()
      const cx = parsePercent(geometry.center[0], width)
      const cy = parsePercent(geometry.center[1], height)
      const r = parsePercent(geometry.radius, Math.min(width, height) / 2)
      const n = model.n

      const pointAt = (i, value) => {
        const angle = (RADAR_START_ANGLE * Math.PI) / 180 + (i * Math.PI * 2) / n
        const radius = isVoidValue(value) ? 0 : r * value

        return [cx + radius * Math.cos(angle), cy - radius * Math.sin(angle)]
      }

      const children = []

      model.runs.forEach((run) => {
        const points = run.map((i) => pointAt(i, model.values[i]))

        if (run.length >= 3) {
          // 连续 ≥3 个点：闭合多边形（有面有边）
          children.push({
            type: 'polygon',
            shape: { points },
            style: { fill: colors.fill, stroke: colors.stroke, lineWidth: 2, lineJoin: 'round' },
          })
          return
        }

        // 只有 1~2 个点：只画线，不闭合（闭合会凭空多出一条边）
        children.push({
          type: 'polyline',
          shape: { points },
          style: { fill: 'none', stroke: colors.stroke, lineWidth: 2 },
        })
      })

      model.runs.forEach((run) => {
        run.forEach((i) => {
          const [x, y] = pointAt(i, model.values[i])

          children.push({
            type: 'circle',
            shape: { cx: x, cy: y, r: dotRadius },
            style: { fill: colors.stroke },
          })
        })
      })

      return { type: 'group', children }
    },
  }

  return {
    ...motion,
    backgroundColor: 'transparent',
    textStyle: { fontFamily: palette?.fontFamily },
    radar: {
      center: geometry.center,
      radius: geometry.radius,
      startAngle: geometry.startAngle,
      shape: 'polygon', // 多边形网格（原图就是多边形圈，不是圆）
      splitNumber: RADAR_SPLIT_NUMBER,
      // 注意：indicator 里**只放维名字符串**（已带 rich 标记），不放数值 ——
      // 数值只出现在标签文本与数据面里，绝不进入 ECharts 的数值通道。
      indicator: model.axes.map((axis, i) => ({
        name: radarAxisLabel(model, i),
        max: 1,
        min: 0,
        // 供 tooltip / 事件识别用（ECharts 允许额外的自定义字段）
        meta: { dim: axis?.name ?? '', value: isVoidValue(model.values[i]) ? null : model.values[i] },
      })),
      axisName: {
        show: true,
        // 兜底色：rich 里没写颜色的部分用它
        color: colors.label,
        fontSize,
        rich: {
          n: { color: colors.label, fontSize },
          v: { color: colors.stroke, fontSize, fontWeight: 600 },
          m: { color: colors.missing, fontSize },
        },
      },
      axisNameGap: nameGap,
      splitLine: { show: true, lineStyle: { color: colors.grid, width: 1 } },
      axisLine: { show: true, lineStyle: { color: colors.spoke, width: 1 } },
      splitArea: { show: false },
      axisTick: { show: false },
      axisLabel: { show: false }, // 径向刻度数字原图就没有
    },
    series: [dataSeries],
  }
}

export default { buildRadarModel, buildCauseRadarOption, radarAxisLabel }
