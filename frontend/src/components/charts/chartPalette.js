/**
 * 图表色板（ECharts 封装的地基之一）—— **只与项目设计令牌同源，不新造颜色**。
 *
 * 取值来源（改色请改那三个文件，不要改本文件的字面量）：
 *   · styles/tokens.css                       :root 的 --color-*（浅色基准）
 *   · styles/globe-hud.css                    .globe-hud 作用域的 --hud-*（浅色玻璃风）
 *   · styles/theme.css   :root[data-theme='dark'] 与 :root[data-theme='dark'] .globe-hud
 *                                            （暗色那套：--color-* / --hud-* 的深色值）
 * 每个色值后面都标了它来自哪个令牌，见下方 LIGHT / DARK 的注释。
 *
 * 主题口径与 styles/theme.css 完全一致：
 *   · <html data-theme="dark">    → 暗色
 *   · <html data-theme="light">   → 浅色（用户手动选过的以他为准）
 *   · **属性缺失**                → 跟随系统 prefers-color-scheme
 *     （对应 theme.css 第 65 行的 @media (prefers-color-scheme: dark) :root:not([data-theme='light'])）
 *
 * 导出：
 *   paletteFor(theme)            → 具体的色板对象（**取到的是字符串色值，不是 CSS 变量**）
 *   useChartPalette()            → 响应式 computed，跟随 <html data-theme> 自动变
 *   applyPaletteToOption(option, palette) → 把色板注入普通对象形式的 option
 *   areaGradient(palette) / withAlpha(color, a) → 常用小工具
 *
 * 注意：色板里是**字面量色值**而不是 var(--hud-*) —— ECharts 的 canvas 渲染器读不懂
 * CSS 变量（只有 SVG 渲染器 + CSS 才认），所以必须在 JS 侧把令牌"抄"成具体值。
 * 这里就是那份唯一的抄写处。
 */
import { computed, ref } from 'vue'

/** 主题属性名（与 components/globe/useTheme.js 写的是同一个属性，勿改名） */
export const THEME_ATTR = 'data-theme'

/** 合法主题（只有两套：浅色玻璃风 / 暗色玻璃风） */
export const CHART_THEMES = ['light', 'dark']

/** 与 .globe-hud 同款的字体栈（globe-hud.css 第 63 行 --font-family 的写法） */
const FONT_FAMILY =
  "'Work Sans', system-ui, -apple-system, 'Segoe UI', 'Microsoft YaHei', sans-serif"

/**
 * 读当前生效主题：属性优先，属性缺失时跟随系统（读不到 matchMedia 的环境按浅色）。
 * @param {HTMLElement} [root] 默认 document.documentElement（便于单测传入假节点）
 * @returns {'light'|'dark'}
 */
export const readTheme = (root) => {
  const el = root || (typeof document !== 'undefined' ? document.documentElement : null)
  const attr = el && el.dataset ? el.dataset.theme : undefined

  if (attr === 'dark' || attr === 'light') return attr

  try {
    return window.matchMedia?.('(prefers-color-scheme: dark)')?.matches ? 'dark' : 'light'
  } catch {
    /* 老浏览器 / 非浏览器环境 */
    return 'light'
  }
}

/* ============================================================
   浅色色板 —— 逐项对应 tokens.css / globe-hud.css 的令牌
   ============================================================ */
const LIGHT = Object.freeze({
  mode: 'light',
  /* 承托面 */
  bg: '#ffffff', // tokens.css --color-card
  cardBg: '#ffffff', // tokens.css --color-card
  /* 主色 */
  primary: '#1e40af', // globe-hud.css .globe-hud --hud-primary（= tokens --color-primary）
  primary2: '#3b82f6', // --hud-primary-2（= tokens --color-secondary）
  accent: '#16a34a', // tokens.css --color-accent
  link: '#2563eb', // theme.css :root[data-theme='light'] .globe-hud --hud-link
  /* 多序列折线用的主色序列（≥5 色；全部来自既有令牌） */
  series: Object.freeze([
    '#1e40af', // --color-primary / --hud-primary
    '#3b82f6', // --color-secondary / --hud-primary-2
    '#16a34a', // --color-accent
    '#b45309', // --hud-warn（浅色琥珀）
    '#dc2626', // tokens --color-destructive
    '#2563eb', // --hud-link（浅色）
    '#15803d', // --hud-ok-ink（浅色）
  ]),
  /* 文字 */
  text: '#0f2447', // --hud-text（浅色）
  textSecondary: '#5b7290', // --hud-muted（浅色）
  /* 网格 / 坐标轴 */
  grid: 'rgba(30, 64, 175, 0.14)', // --hud-border（浅色）
  splitLine: 'rgba(30, 64, 175, 0.14)', // 同上（别名，语义更直白）
  axisLine: 'rgba(30, 64, 175, 0.24)', // --hud-border-strong（浅色）
  axisLabel: '#5b7290', // 同 --hud-muted（浅色）
  /* tooltip */
  tooltipBg: '#ffffff', // --hud-bubble（浅色，不透明）
  tooltipBorder: 'rgba(30, 64, 175, 0.14)', // --hud-border（浅色）
  tooltipText: '#0f2447', // --hud-text（浅色）
  /* 面积渐变（起止色） */
  areaFrom: 'rgba(30, 64, 175, 0.22)', // --hud-area-fill（浅色）
  areaTo: 'rgba(30, 64, 175, 0.02)', // 同色降到 0.02（--hud-area-fill 的透明端，非独立令牌）
  areaStroke: 'rgba(30, 64, 175, 0.55)', // --hud-area-stroke（浅色）
  /* 语义色 */
  ok: '#15803d', // --hud-ok-ink（浅色）
  warn: '#b45309', // --hud-warn（浅色）
  danger: '#dc2626', // tokens --color-destructive
  /* 加载遮罩（ECharts showLoading 的 maskColor） */
  mask: 'rgba(255, 255, 255, 0.72)', // --hud-bg-soft（浅色）
  fontFamily: FONT_FAMILY,
})

/* ============================================================
   暗色色板 —— 逐项对应 theme.css 的 :root[data-theme='dark'] 那两节
   ============================================================ */
const DARK = Object.freeze({
  mode: 'dark',
  bg: '#131c2e', // theme.css --color-card（暗色）
  cardBg: '#131c2e', // 同上
  primary: '#3b82f6', // theme.css --color-primary / --hud-primary（暗色）
  primary2: '#60a5fa', // --color-secondary / --hud-primary-2（暗色）
  accent: '#22c55e', // --color-accent（暗色）
  link: '#7cb2ff', // --hud-link（暗色）
  series: Object.freeze([
    '#3b82f6', // --color-primary（暗色）
    '#60a5fa', // --color-secondary（暗色）
    '#22c55e', // --color-accent（暗色）
    '#f0b45e', // --hud-warn（暗色琥珀）
    '#ef4444', // --color-destructive（暗色）
    '#7cb2ff', // --hud-link（暗色）
    '#7ee2a8', // --hud-ok-ink（暗色）
  ]),
  text: '#e6edf9', // --color-foreground / --hud-text（暗色）
  textSecondary: '#9fb0c9', // --color-muted-foreground / --hud-muted（暗色）
  grid: 'rgba(148, 178, 220, 0.18)', // --hud-border（暗色）
  splitLine: 'rgba(148, 178, 220, 0.18)', // 同上
  axisLine: 'rgba(148, 178, 220, 0.32)', // --hud-border-strong（暗色）
  axisLabel: '#9fb0c9', // 同 --hud-muted（暗色）
  tooltipBg: '#1b2537', // --hud-bubble（暗色，不透明）
  tooltipBorder: 'rgba(148, 178, 220, 0.18)', // --hud-border（暗色）
  tooltipText: '#e6edf9', // --hud-text（暗色）
  areaFrom: 'rgba(96, 165, 250, 0.22)', // --hud-area-fill（暗色）
  areaTo: 'rgba(96, 165, 250, 0.02)', // 同上（--hud-area-fill 的透明端）
  areaStroke: 'rgba(96, 165, 250, 0.55)', // --hud-area-stroke（暗色）
  ok: '#7ee2a8', // --hud-ok-ink（暗色）
  warn: '#f0b45e', // --hud-warn（暗色）
  danger: '#ef4444', // --color-destructive（暗色）
  mask: 'rgba(14, 22, 38, 0.78)', // --hud-bg（暗色）
  fontFamily: FONT_FAMILY,
})

/** 两张色板（浅色为缺省：非法主题名一律回落浅色，绝不抛错） */
export const PALETTES = Object.freeze({ light: LIGHT, dark: DARK })

/**
 * 取色板：paletteFor('dark' | 'light')；传空/非法值 = 浅色。
 * 返回值是**冻结的常量对象**，请勿改写（要改色请改 LIGHT / DARK）。
 */
export const paletteFor = (theme) => (theme === 'dark' ? DARK : LIGHT)

/* ============================================================
   响应式取色板（供**非 EChart** 的调用方使用，例如仍需手写 SVG 的图表）
   ------------------------------------------------------------
   EChart.vue **不用**这个 hook：它按契约自己持有 MutationObserver 来触发
   `setOption`（并在卸载时断开）。两处各监听同一个属性，互不干扰、也不重复
   —— 同一个组件里只会用到其中一条路。
   ============================================================ */
const themeRef = ref(readTheme())
let themeWatcher = null

const ensureThemeWatch = () => {
  if (themeWatcher) return
  if (typeof document === 'undefined' || typeof MutationObserver === 'undefined') return

  themeWatcher = new MutationObserver(() => {
    themeRef.value = readTheme()
  })
  themeWatcher.observe(document.documentElement, {
    attributes: true,
    attributeFilter: [THEME_ATTR],
  })
}

/** 当前图表主题（响应式只读 ref；'light' | 'dark'） */
export const chartTheme = themeRef

/** 响应式色板：浅 ↔ 深切换时自动更新（首次调用时挂上唯一的属性监听） */
export const useChartPalette = () => {
  ensureThemeWatch()

  return computed(() => paletteFor(themeRef.value))
}

/* ============================================================
   小工具
   ============================================================ */

/**
 * 面积渐变（自上而下）：起止色取自色板的 areaFrom / areaTo。
 * 用法：series[i].areaStyle.color = areaGradient(palette)
 */
export const areaGradient = (palette, { horizontal = false } = {}) => ({
  type: 'linear',
  global: false, // 相对图形自身包围盒（ECharts 默认值，写出来避免歧义）
  x: 0,
  y: 0,
  x2: horizontal ? 1 : 0,
  y2: horizontal ? 0 : 1,
  colorStops: [
    { offset: 0, color: palette.areaFrom },
    { offset: 1, color: palette.areaTo },
  ],
})

/**
 * 给 #rrggbb / #rgb 加透明度（radar 面积、柱状底衬这类都需要"同色调的淡色"）。
 * 非 hex（rgba()/颜色关键字）原样返回 —— 不猜、不抛错。
 */
export const withAlpha = (color, alpha) => {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(color || '').trim())

  if (!m) return color

  const hex = m[1].length === 3 ? m[1].replace(/./g, (c) => c + c) : m[1]
  const num = parseInt(hex, 16)
  const r = (num >> 16) & 255
  const g = (num >> 8) & 255
  const b = num & 255
  const a = Math.min(Math.max(Number(alpha) || 0, 0), 1)

  return `rgba(${r}, ${g}, ${b}, ${a})`
}

/* ============================================================
   把色板注入"普通对象形式"的 option
   ------------------------------------------------------------
   规则（重要，三路迁移照此理解）：
   1. **调用方显式写过的值永远优先** —— 这里只补空缺（用 ...展开把调用方的值放在后面）。
      所以对象形式的 option 也能跟随主题换色，但只有那些"没写死颜色"的部分会变；
      想让整张图完全跟随主题，请用函数形式 `(palette) => ({...})` 自己决定每一处颜色。
   2. 不改动传入对象（逐层浅拷贝），Vue 的 props 与常量化 option 都不会被污染。
   3. series.data 等数据**按引用共享**、不做深拷贝（图表只读）。
   ============================================================ */
const isPlainObject = (v) => !!v && typeof v === 'object' && !Array.isArray(v)

/** 坐标轴：轴线色 / 轴标签色 / 分隔线色（xAxis/yAxis 允许单对象或数组两种写法） */
const withAxisPalette = (axis, palette) => {
  if (Array.isArray(axis)) return axis.map((item) => withAxisPalette(item, palette))
  if (!isPlainObject(axis)) return axis

  const next = { ...axis }

  next.axisLine = { ...(next.axisLine || {}) }
  next.axisLine.lineStyle = { color: palette.axisLine, ...(next.axisLine.lineStyle || {}) }

  next.axisLabel = { color: palette.axisLabel, ...(next.axisLabel || {}) }

  next.splitLine = { ...(next.splitLine || {}) }
  next.splitLine.lineStyle = { color: palette.splitLine, ...(next.splitLine.lineStyle || {}) }

  return next
}

/** 直角坐标系之外的雷达图（成因雷达迁移会用到）：网格 / 轴 / 维名 / 交替底色 */
const withRadarPalette = (radar, palette) => {
  if (!isPlainObject(radar)) return radar

  const next = { ...radar }

  next.axisLine = { ...(next.axisLine || {}) }
  next.axisLine.lineStyle = { color: palette.axisLine, ...(next.axisLine.lineStyle || {}) }

  next.splitLine = { ...(next.splitLine || {}) }
  next.splitLine.lineStyle = { color: palette.grid, ...(next.splitLine.lineStyle || {}) }

  next.axisName = { color: palette.axisLabel, ...(next.axisName || {}) }

  next.splitArea = { ...(next.splitArea || {}) }
  next.splitArea.areaStyle = {
    // 交替底色：极淡的主题色 → 透明（与 .hud-zebra 的思路一致，但不占用令牌）
    color: [withAlpha(palette.primary, palette.mode === 'dark' ? 0.06 : 0.035), 'transparent'],
    ...(next.splitArea.areaStyle || {}),
  }

  return next
}

/** series：给"已经有面积填充"的序列补渐变（没写 areaStyle 的不动） */
const withSeriesPalette = (series, palette) => {
  if (Array.isArray(series)) return series.map((s) => withSeriesPalette(s, palette))
  if (!isPlainObject(series)) return series

  const next = { ...series }

  if (isPlainObject(next.areaStyle) && next.areaStyle.color === undefined) {
    next.areaStyle = { color: areaGradient(palette), ...next.areaStyle }
  }

  return next
}

/**
 * 把色板注入 option（返回**新对象**，入参不变）。
 * @param {object} option 普通对象形式的 option（函数形式请自行调用后再传入）
 * @param {object} palette paletteFor(theme) 的结果
 */
export const applyPaletteToOption = (option, palette) => {
  if (!isPlainObject(option)) return option

  const p = palette || paletteFor(readTheme())
  const out = { ...option }

  // 系列默认取色表：调用方没写 color 时用色板（多序列折线靠它自动分色）
  if (!out.color) out.color = p.series

  // 全局字体与字色
  out.textStyle = { fontFamily: p.fontFamily, color: p.text, ...(out.textStyle || {}) }

  // 标题 / 图例
  if (isPlainObject(out.title)) {
    out.title = { textStyle: { color: p.text, ...(out.title.textStyle || {}) }, ...out.title }
  }
  if (isPlainObject(out.legend)) {
    out.legend = {
      textStyle: { color: p.textSecondary, ...(out.legend.textStyle || {}) },
      ...out.legend,
    }
  }

  // tooltip（false / undefined 表示不要 tooltip，保持原样）
  if (isPlainObject(out.tooltip)) {
    out.tooltip = {
      backgroundColor: p.tooltipBg,
      borderColor: p.tooltipBorder,
      ...out.tooltip,
      // textStyle 单独合并：调用方只改了字号时，字色仍然跟随主题
      textStyle: { color: p.tooltipText, ...(out.tooltip.textStyle || {}) },
    }
  }

  // 坐标轴（数组或单个对象两种写法都支持）
  if (out.xAxis !== undefined) out.xAxis = withAxisPalette(out.xAxis, p)
  if (out.yAxis !== undefined) out.yAxis = withAxisPalette(out.yAxis, p)
  if (out.radar !== undefined) out.radar = withRadarPalette(out.radar, p)
  if (out.series !== undefined) out.series = withSeriesPalette(out.series, p)

  return out
}

/**
 * ★ 图表动效口径（集中一处，供 option 组装器展开）：
 *   chartMotion() → { animation, animationDuration, animationEasing }
 * 调用方用法（见 components/charts/causeRadarOption.js / causeBarsOption.js）：
 *   buildXxxOption({ ..., motion: chartMotion() })，组装器内部 `...motion` 展开进 option。
 *
 * 为什么要有它：项目口径是"图表动效克制、且尊重 prefers-reduced-motion"
 * （见 styles/globe-hud.css 与 GlobeView.vue 的既有用法）；把这三个字段收在一处，
 * 避免每个图表各写一套时长。
 *
 * 注意：本函数是**同步**的，读的是当前 `matchMedia` 结果 —— 调用方用 computed 包一层时，
 * 主题/偏好变化会随重新计算而更新（与色板同一口径）。
 */
export const prefersReducedMotion = () => {
  try {
    return typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches === true
  } catch {
    return false
  }
}

export const chartMotion = () => (prefersReducedMotion()
  ? { animation: false, animationDuration: 0, animationEasing: 'linear' }
  : { animation: true, animationDuration: 320, animationEasing: 'cubicOut' })

export default { paletteFor, useChartPalette, applyPaletteToOption, readTheme }
