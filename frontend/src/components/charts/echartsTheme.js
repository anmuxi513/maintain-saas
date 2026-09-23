/**
 * 把 chartPalette 的两套色板注册成 ECharts 主题。
 *
 * 两件事分工（都做了，互为补充）：
 *   ① 注册主题：`echarts.init(el, 'maintain-light' | 'maintain-dark')` —— 决定**首帧**的
 *      默认配色（ECharts 主题只在 init 时生效，运行中换主题必须 dispose 重建，代价大）。
 *   ② 运行中切主题：EChart.vue 监听 <html data-theme>，用新色板**重新 setOption**
 *      （option 是函数 → 用新 palette 重调；是对象 → 注入新色板）。
 *      这样切换是"改 option"而不是"重建实例"，数据、实例、事件都不丢，颜色立刻跟着变。
 *
 * 因此主题里**不放**会影响识别的东西（不放动画、不放 dataset），只放颜色与字体。
 */
import { PALETTES, paletteFor } from './chartPalette'
import { echarts } from './echartsCore'

/** 主题名（写死，勿改：EChart.vue 与迁移方都可能直接引用） */
export const THEME_NAMES = Object.freeze({ light: 'maintain-light', dark: 'maintain-dark' })

/** 坐标轴主题（类目轴 / 数值轴共用一套口径） */
const axisTheme = (p) => ({
  axisLine: { show: true, lineStyle: { color: p.axisLine } },
  axisTick: { show: false, lineStyle: { color: p.axisLine } },
  axisLabel: { color: p.axisLabel, fontSize: 11 },
  splitLine: { show: true, lineStyle: { color: p.splitLine, type: 'solid' } },
  splitArea: { show: false },
  nameTextStyle: { color: p.textSecondary, fontSize: 11 },
})

/** 由色板生成一份完整主题 */
const buildTheme = (p) => ({
  color: [...p.series],
  backgroundColor: 'transparent', // 让卡片底色透出来（图表不自带底板）
  textStyle: { color: p.text, fontFamily: p.fontFamily, fontSize: 12 },

  title: {
    textStyle: { color: p.text, fontSize: 13, fontWeight: 600 },
    subtextStyle: { color: p.textSecondary, fontSize: 11 },
  },
  legend: {
    textStyle: { color: p.textSecondary, fontSize: 11 },
    inactiveColor: p.mode === 'dark' ? '#5b7290' : '#93a6bf', // 未选中图例（--hud-placeholder 同源观感）
  },
  tooltip: {
    backgroundColor: p.tooltipBg,
    borderColor: p.tooltipBorder,
    borderWidth: 1,
    textStyle: { color: p.tooltipText, fontSize: 12, fontFamily: p.fontFamily },
    axisPointer: {
      lineStyle: { color: p.axisLine },
      crossStyle: { color: p.axisLine },
      label: { backgroundColor: p.primary2, color: '#ffffff' },
    },
  },

  categoryAxis: axisTheme(p),
  valueAxis: axisTheme(p),
  logAxis: axisTheme(p),
  timeAxis: axisTheme(p),

  grid: { borderColor: p.grid },

  line: {
    itemStyle: { borderWidth: 2 },
    lineStyle: { width: 2 },
    symbolSize: 5,
    symbol: 'circle',
    smooth: false,
  },
  bar: { itemStyle: { barBorderRadius: [3, 3, 0, 0] } },
  pie: { itemStyle: { borderColor: p.cardBg, borderWidth: 2 } },
  scatter: { itemStyle: { opacity: 0.9 } },
  radar: {
    axisLine: { lineStyle: { color: p.axisLine } },
    splitLine: { lineStyle: { color: p.grid } },
    axisName: { color: p.axisLabel, fontSize: 11 },
    splitArea: { show: false },
  },
  gauge: {
    axisLine: { lineStyle: { color: [[1, p.grid]] } },
    splitLine: { lineStyle: { color: p.axisLine } },
    axisLabel: { color: p.textSecondary, fontSize: 10 },
    title: { color: p.textSecondary, fontSize: 11 },
    detail: { color: p.text },
  },
  dataZoom: {
    borderColor: p.grid,
    textStyle: { color: p.textSecondary },
    handleStyle: { color: p.primary2, borderColor: p.primary2 },
    fillerColor:
      p.mode === 'dark' ? 'rgba(96, 165, 250, 0.18)' : 'rgba(30, 64, 175, 0.10)',
    dataBackground: {
      lineStyle: { color: p.axisLine },
      areaStyle: { color: p.grid },
    },
    selectedDataBackground: {
      lineStyle: { color: p.primary2 },
      areaStyle: { color: p.areaFrom },
    },
  },
  markLine: { lineStyle: { color: p.warn } },
  markArea: { itemStyle: { color: p.areaFrom } },
})

let registered = false

/**
 * 注册两套主题（**幂等**：重复调用直接返回）。
 * 模块加载时会自动执行一次 —— EChart.vue import 到本文件时主题就已就位。
 */
export const registerChartThemes = () => {
  if (registered) return

  echarts.registerTheme(THEME_NAMES.light, buildTheme(PALETTES.light))
  echarts.registerTheme(THEME_NAMES.dark, buildTheme(PALETTES.dark))

  registered = true
}

/**
 * 主题名 → 已注册的 ECharts 主题名。
 * 万一注册没跑（例如有人绕开本模块直接用 echartsCore 建实例），返回 undefined，
 * ECharts 会按内置默认主题初始化，**不会抛错**。
 */
export const themeNameFor = (theme) => (registered ? THEME_NAMES[theme] || THEME_NAMES.light : undefined)

/** 由主题名反推色板（迁移方偶尔需要单独取色，不必再 import chartPalette） */
export const paletteOfThemeName = (name) =>
  name === THEME_NAMES.dark ? paletteFor('dark') : paletteFor('light')

// 模块加载即注册一次
registerChartThemes()

export default { registerChartThemes, themeNameFor, THEME_NAMES }
