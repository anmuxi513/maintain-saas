/**
 * ECharts 按需注册（**全项目只在这里注册一次**）。
 *
 * 为什么这样写：
 *   `import * as echarts from 'echarts'` 会把**全部图表 + 全部组件 + 全部渲染器**
 *   都打进产物（gzip 后约 380KB+）。这里走 `echarts/core`，只 use 我们真正用到的模块，
 *   树摇得干净；代价是"没注册的图表类型会静默不渲染 / 控制台报错"，
 *   所以新增图表类型时**必须先在这里补一行**（已注册清单见 ECHARTS_MODULES）。
 *
 * 调用方（业务卡片）**不需要 import echarts**：直接给 <EChart :option="..."> 传 option 即可。
 */

import * as echarts from 'echarts/core'

/* 图表类型 */
import {
  BarChart,
  CustomChart,
  GaugeChart,
  LineChart,
  PieChart,
  RadarChart,
  ScatterChart,
} from 'echarts/charts'

/* 组件（标题 / 图例 / 提示框 / 直角坐标系 / 雷达坐标系 / 标线标区 / 缩放 / 原语图形） */
import {
  DataZoomComponent,
  GraphicComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  RadarComponent,
  TitleComponent,
  TooltipComponent,
} from 'echarts/components'

/* 渲染器：只用 Canvas（不需要 SVG 渲染器与它的 CSS 主题体系） */
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([
  // —— 图表 ——
  LineChart, // 折线（主屏按桩号病害曲线 / 路段趋势）
  BarChart, // 柱状（里程段对比、置信度条形）
  RadarChart, // 雷达（病害成因）
  GaugeChart, // 仪表盘（PCI/PQI 综合分）
  PieChart, // 饼图（病害等级构成）
  ScatterChart, // 散点（PCI–PQI 分布这类）
  CustomChart, // 自定义系列（成因雷达：`radar` 系列表达不了"缺维度留缺口"，迁移方用
  // `type:'custom'` + `coordinateSystem:'none'` 自绘数据面，见 charts/causeRadarOption.js）
  // —— 组件 ——
  GridComponent, // 直角坐标系底板（xAxis/yAxis 必需）
  RadarComponent, // **雷达坐标系**（option.radar 的轮 / 网格 / 维名必需；与 RadarChart 是两件事）
  TooltipComponent, // 悬浮提示
  LegendComponent, // 图例
  TitleComponent, // 标题 / 副标题
  MarkLineComponent, // 标线（阈值线、均值线）
  MarkAreaComponent, // 标区（阈值区间、选中区间底色）
  DataZoomComponent, // 区域缩放（内含 inside + slider 两种）
  GraphicComponent, // 图形元素（文字标注、自定义图形）
  // —— 渲染器 ——
  CanvasRenderer, // 只用 canvas；svg 渲染器与 CanvasRenderer 同时 use 会白付一份体积
])

/** 已注册模块清单（自检 / 交付说明用；改注册表时请同步这里） */
export const ECHARTS_MODULES = Object.freeze({
  charts: ['line', 'bar', 'radar', 'gauge', 'pie', 'scatter', 'custom'],
  components: [
    'grid',
    'radar',
    'tooltip',
    'legend',
    'title',
    'markLine',
    'markArea',
    'dataZoom',
    'graphic',
  ],
  renderers: ['canvas'],
  /** 刻意**没有**注册的（用到再补，别提前付体积）：dataset / transform / toolbox / visualMap /
   *  aria / brush / timeline / geo / map / graph / treemap / heatmap / boxplot / candlestick /
   *  effectScatter / pictorialBar / funnel / sankey / sunburst / themeRiver / tree / lines /
   *  polar / parallel / singleAxis / calendar / svg 渲染器；
   *  另外 echarts/features 的 LabelLayout / UniversalTransition 也没有注册
   *  （要用 `labelLayout` / `universalTransition` 时才需要） */
  notRegistered: Object.freeze([
    'dataset',
    'transform',
    'toolbox',
    'visualMap',
    'aria',
    'brush',
    'timeline',
    'geo',
    'map',
    'graph',
    'treemap',
    'heatmap',
    'boxplot',
    'candlestick',
    'effectScatter',
    'pictorialBar',
    'funnel',
    'sankey',
    'sunburst',
    'themeRiver',
    'tree',
    'lines',
    'polar',
    'parallel',
    'singleAxis',
    'calendar',
    'svg',
  ]),
})

export { echarts }

export default echarts
