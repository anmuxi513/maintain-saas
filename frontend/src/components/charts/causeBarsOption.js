/**
 * 成因置信度条形图 · ECharts option 工厂（纯函数；每「一行」一个小图，见组件里的说明）。
 *
 * 原手写版每一行的结构是：`虚线空框（.emptybox）` + `实心条（.fill）` + `条尾「等级 · 分值」（.tail）`。
 * 对应到 ECharts：
 *   · **虚线空框** → bar 系列的 `showBackground: true` + `backgroundStyle{ borderType: 'dashed' }`。
 *     这条是能成立的：`backgroundStyle` 走 `Model.getItemStyle()`，而
 *     `lib/model/mixin/itemStyle.js` 的 ITEM_STYLE_KEY_MAP 会把 `borderType` 映射成 zrender 的
 *     `lineDash`（`['lineDash', 'borderType']`），背景框因此真的是虚线；`borderRadius` 由
 *     `lib/chart/bar/BarView.js` 的 `bgEl.setShape('r', ...)` 落到矩形圆角上。
 *   · **实心条** → 同一条件下的普通 bar 数据项，颜色 = 等级色（后端 `level_colors` 优先）。
 *   · **条尾「等级 · 分值」** → 一条覆盖整条轨道的透明 bar（value = 1），用它的
 *     `label{ position:'insideRight' }` 把文字钉在轨道右端（= 原 `.tail` 的 `right: 6px`）。
 *     单独一条序列是为了让文字**压在实心条之上**（原 `.tail` 有 `z-index: 2` 与底色垫白）。
 *   · **无法判断 / 已排除** → 值为 0（不画条）+ 空框换成"缺数据灰"虚线；已排除另叠一层
 *     `itemStyle.decal` 斜纹（对应原 `.row.excluded .emptybox` 的 repeating-linear-gradient）。
 *
 * 红线：`confidence === null` / `level === '无法判断'` / `excluded` 的行**值一律 0**，
 * 看上去是"空框"而不是"很短的一条"，与手写版逐像素同义；数值口径在后端与组件里都没动。
 */

/** 空框圆角（对应原 `.emptybox { border-radius: 3px }`） */
const RADIUS = 3

/**
 * @param {object} o
 * @param {number} o.value       柱长（0~1；无法判断/已排除 = 0）
 * @param {string} o.barColor    柱色（无法判断/已排除用 transparent）
 * @param {object} o.frame       { color } 空框描边色
 * @param {boolean} o.excluded   已排除：叠斜纹
 * @param {string} o.stripeColor 斜纹颜色
 * @param {object} o.tail        { text, color, background, fontSize }
 * @param {object} o.geometry    { height, barWidth }
 * @param {object} o.motion      { animation, animationDuration, animationEasing }
 */
export const buildConfidenceRowOption = ({
  value,
  barColor,
  frame,
  excluded = false,
  stripeColor,
  tail,
  geometry,
  motion = {},
}) => {
  const barWidth = geometry?.barWidth ?? 14
  const height = geometry?.height ?? 20
  const pad = Math.max((height - barWidth) / 2, 0)

  /** 轨道底衬（虚线空框）：所有行都有，颜色随行状态变化 */
  const background = {
    showBackground: true,
    backgroundStyle: {
      color: 'transparent',
      borderColor: frame.color,
      borderWidth: 1,
      borderType: 'dashed',
      borderRadius: RADIUS,
    },
  }

  const base = {
    type: 'bar',
    silent: true,
    barWidth,
    barCategoryGap: 0,
    // 多条序列叠在同一条轨道上（透明覆盖条压在实心条之上）
    barGap: '-100%',
    animationDuration: motion.animationDuration,
    animationEasing: motion.animationEasing,
    animation: motion.animation,
  }

  const tailLabel = {
    show: true,
    position: 'insideRight',
    distance: 6,
    formatter: () => tail.text,
    color: tail.color,
    fontSize: tail.fontSize,
    backgroundColor: tail.background,
    padding: [1, 3],
    borderRadius: 2,
    // 文字不能被柱子盖住，也不能把柱子撑开
    overflow: 'none',
  }

  const series = []

  if (excluded) {
    // 已排除：整条轨道铺斜纹（不再有实心条），文字挂在这一层
    series.push({
      ...base,
      ...background,
      name: 'excluded-track',
      z: 2,
      data: [1],
      itemStyle: {
        color: 'transparent',
        decal: {
          symbol: 'rect',
          symbolSize: 1,
          color: stripeColor,
          backgroundColor: 'transparent',
          dashArrayX: [1, 0],
          dashArrayY: [2, 5],
          rotation: -Math.PI / 4,
        },
      },
      label: tailLabel,
    })
  } else {
    series.push({
      ...base,
      ...background,
      name: 'confidence',
      z: 2,
      data: [value],
      itemStyle: { color: barColor, borderRadius: RADIUS },
    })

    // 透明覆盖条：只为把条尾文字放到最上层
    series.push({
      ...base,
      name: 'tail',
      z: 5,
      data: [1],
      itemStyle: { color: 'transparent' },
      label: tailLabel,
    })
  }

  return {
    ...motion,
    backgroundColor: 'transparent',
    grid: { left: 0, right: 0, top: pad, bottom: pad, containLabel: false },
    // 轴全部隐藏：视觉上只有"轨道"，与原 .barwrap 一致
    xAxis: { type: 'value', min: 0, max: 1, show: false },
    yAxis: { type: 'category', data: [''], show: false, boundaryGap: true },
    series,
  }
}

export default { buildConfidenceRowOption }
