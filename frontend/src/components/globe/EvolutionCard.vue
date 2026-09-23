<script setup>
/**
 * 右列（病害视角）· 演化曲线卡（真实数据，ECharts 多序列折线）。
 *
 * 数据源：GET /api/v1/cockpit/disease/prediction?risk_id=..&months=12
 *   curves[] 三条：不修复(plan_code=none) / 经济型(economic) / 性能型(performance)，
 *   每条 13 个点（month 0~12，含 pci / rqi / pqi）。点数、顺序、取值全部来自后端。
 *
 * 口径：后端返回的是**推算曲线**（decay 衰减模型），不是实测值。
 * ★ 界面按需求**只展示结果数据**，不再在卡片上标注「推算曲线 · model_version」（口径仅保留在注释里）。
 * 交互：切换 PCI / RQI / PQI；点击曲线选中月份 → 图例里显示该月三条曲线的取值。
 *
 * 2026-09-21 迁移：手写 SVG → ECharts（`components/charts/EChart.vue`）。
 *   · y 轴范围仍由 `yRange` 决定（原样：min(0, min-15%pad) ~ max(100, max+15%pad)），三条网格线 = 0/50/100%
 *     → `yAxis.splitLine`（min/mid/max），刻度数字照旧不显示
 *   · 三条 `path` → 3 条 `line` 序列（x 用**数值轴** index，保证 `markLine` 与选中点坐标精确）
 *   · 选中月竖虚线 `.hud-cursor` → `series[0].markLine`（数据坐标 xAxis = 选中月 index）
 *   · 选中月三个圆点 → 追加一条 `scatter` 序列（逐点取各自曲线色）——
 *     注意 `MarkPointComponent` 没在 `src/charts/echarts.js` 注册，所以用已注册的 scatter 实现
 *   · 点击选月仍是「容器按比例换算 index」的**原逻辑**（`onChartClick` 未改），
 *     序列全部 `silent:true`，点击直接落到容器 div 上
 *   · 月份刻度文字行 `.hud-axis` → **保持原样**（卡身 DOM）
 *   数据接入完全不变：仍然只读 `state.prediction.curves`。
 */
import { computed, ref } from 'vue'

import EChart from '../charts/EChart.vue'
import { applyPaletteToOption, chartMotion, useChartPalette } from '../charts/chartPalette'
import HudCard from './HudCard.vue'
import HudState from './HudState.vue'
import { t } from './i18n'
import { useCockpit } from './useCockpit'

const props = defineProps({
  collapsed: { type: Boolean, default: false },
})

const emit = defineEmits(['update:collapsed'])

const { state } = useCockpit()

const palette = useChartPalette()

const collapsedProxy = computed({
  get: () => props.collapsed,
  set: (value) => emit('update:collapsed', value),
})

const METRICS = [
  {key: 'pci', label: 'PCI'},
  {key: 'rqi', label: 'RQI'},
  {key: 'pqi', label: 'PQI'},
]

/**
 * 曲线名的 key（界面文案 → 词条；后端 plan_name 只在未知 plan_code 时兜底）。
 * `tone` = 色板字段名（旧实现写死了 #94a3b8 / #3b82f6 / #1e40af）：
 *   不修复=中性灰蓝 / 经济型=次主色 / 性能型=主色。
 */
const CURVE_STYLE = {
  none: {nameKey: 'curve.none', tone: 'textSecondary'},
  economic: {nameKey: 'curve.economic', tone: 'primary2'},
  performance: {nameKey: 'curve.performance', tone: 'primary'},
}

/**
 * 绘图区留白（占容器宽/高的百分比），等价于旧 SVG 的 viewBox 320×84 + PAD{left:8,right:6,top:8,bottom:14}：
 *   8/320 = 2.5%，6/320 = 1.875%，8/84 = 9.52%，14/84 = 16.67%
 */
const GRID = {left: 2.5, right: 1.875, top: 9.52, bottom: 16.67}
const gridPct = (value) => `${value}%`

const metric = ref('pci')
const monthIndex = ref(0)

const curves = computed(() => state.prediction?.curves || [])
const monthCount = computed(() => (curves.value[0]?.points || []).length)

/** 每条曲线的取值序列（后端已给全，前端不做外推/插值） */
const seriesList = computed(() =>
  curves.value.map((curve) => {
    const style = CURVE_STYLE[curve.plan_code]

    return {
      code: curve.plan_code,
      name: style ? t(style.nameKey) : (curve.plan_name || curve.plan_code),
      fullName: curve.plan_name,
      desc: curve.desc,
      // 颜色一律取自色板（未知 plan_code 也落到色板主色，不写字面量）
      color: style ? palette.value[style.tone] : palette.value.primary,
      values: (curve.points || []).map((point) => Number(point[metric.value])),
      months: (curve.points || []).map((point) => point.month),
    }
  })
)

const yRange = computed(() => {
  const all = seriesList.value.flatMap((item) => item.values).filter((value) => Number.isFinite(value))

  if (!all.length) return {min: 0, max: 100}

  const min = Math.min(...all)
  const max = Math.max(...all)
  const pad = Math.max(2, (max - min) * 0.15)

  return {min: Math.max(0, min - pad), max: Math.min(100, max + pad)}
})

const monthTicks = computed(() => {
  const n = monthCount.value

  if (!n) return []

  return [0, Math.floor((n - 1) / 3), Math.floor(((n - 1) * 2) / 3), n - 1].map((index) => ({
    index,
    label: t('card.evolution.monthShort', { month: index }),
  }))
})

const selectedMonth = computed(() => seriesList.value[0]?.months[monthIndex.value] ?? monthIndex.value)

/** 点击曲线区域 → 选中最近的月份（只看，不改变任何取值） */
const onChartClick = (event) => {
  if (!monthCount.value) return

  const rect = event.currentTarget.getBoundingClientRect()
  const ratio = (event.clientX - rect.left) / Math.max(1, rect.width)
  const index = Math.round(ratio * (monthCount.value - 1))

  monthIndex.value = Math.max(0, Math.min(monthCount.value - 1, index))
}

const valueAt = (item) => {
  const value = item.values[monthIndex.value]

  return Number.isFinite(value) ? value.toFixed(2) : '—'
}

/**
 * KPI 图例（卡身关键数值）：三条方案各占一列，曲线名 11.5px + 取值 26px。
 * 即使还没拿到曲线数据也保留三列（取值显示「—」），
 * 保证卡片结构稳定、关键数值位不塌陷（数据仍全部来自后端，前端只取原值）。
 */
const legendItems = computed(() => {
  const byCode = new Map(seriesList.value.map((item) => [item.code, item]))

  return Object.keys(CURVE_STYLE).map((code) => {
    const style = CURVE_STYLE[code]
    const item = byCode.get(code)

    return {
      code,
      name: item ? item.name : t(style.nameKey),
      desc: item?.desc || '',
      color: palette.value[style.tone],
      value: item ? valueAt(item) : t('common.notAvailable'),
    }
  })
})

const orderOk = computed(() => {
  const pick = (code) => seriesList.value.find((item) => item.code === code)?.values[monthIndex.value]

  const none = pick('none')
  const economic = pick('economic')
  const performance = pick('performance')

  if (![none, economic, performance].every((value) => Number.isFinite(value))) return null

  return performance >= economic && economic >= none
})

/**
 * 图表 option。
 * x 轴用**数值轴**（0 ~ monthCount-1）而不是类目轴：这样竖虚线（markLine）与选中点（scatter）
 * 都能用同一个 index 精确定位，且 index 0 / 末位正好落在绘图区左右边缘（与旧 xAt 一致）。
 */
const option = computed(() => {
  const p = palette.value
  const list = seriesList.value
  const {min, max} = yRange.value
  const span = max - min || 1
  const last = Math.max(1, monthCount.value - 1)
  const index = monthIndex.value

  /** 选中月：三条曲线上各一个圆点（旧实现是三条 <circle r=2.6>） */
  const dots = list
    .map((item) => ({value: item.values[index], color: item.color}))
    .filter((dot) => Number.isFinite(dot.value))
    .map((dot) => ({value: [index, dot.value], itemStyle: {color: dot.color}}))

  return applyPaletteToOption({
    // 动效克制：prefers-reduced-motion:reduce 时 chartMotion() 直接给 animation:false
    ...chartMotion(),
    animationDurationUpdate: 200,
    textStyle: {fontFamily: p.fontFamily},
    grid: {
      left: gridPct(GRID.left),
      right: gridPct(GRID.right),
      top: gridPct(GRID.top),
      bottom: gridPct(GRID.bottom),
      containLabel: false,
    },
    xAxis: {
      type: 'value',
      min: 0,
      max: last,
      axisLine: {show: false},
      axisTick: {show: false},
      axisLabel: {show: false},
      splitLine: {show: false},
    },
    yAxis: {
      type: 'value',
      min,
      max,
      // 旧 gridLines：0 / 50% / 100% 三条线（刻度数字本来就不显示）
      interval: span / 2,
      axisLine: {show: false},
      axisTick: {show: false},
      axisLabel: {show: false},
      splitLine: {show: true, lineStyle: {color: p.splitLine, width: 0.6}},
    },
    series: [
      ...list.map((item, order) => ({
        type: 'line',
        name: item.name,
        z: 2,
        silent: true,
        showSymbol: false,
        symbol: 'none',
        data: item.values.map((value, i) => [i, value]),
        lineStyle: {color: item.color, width: 1.8},
        itemStyle: {color: item.color},
        // 选中月竖虚线（旧 .hud-cursor：--hud-primary 虚线 opacity .6）；只挂在第一条序列上
        ...(order === 0 && monthCount.value ? {
          markLine: {
            silent: true,
            symbol: 'none',
            animation: false,
            label: {show: false},
            lineStyle: {color: p.primary, width: 0.9, type: [3, 3], opacity: 0.6},
            data: [{xAxis: index}],
          },
        } : {}),
      })),
      {
        // 选中月三个点（dataIndex 即曲线下标，便于自检）
        type: 'scatter',
        name: t('card.evolution.chartAria'),
        z: 5,
        silent: true,
        symbol: 'circle',
        symbolSize: 5.2,
        data: dots,
      },
    ],
  }, p)
})
</script>

<template>
  <HudCard
    :title="t('card.evolution.title')"
    :subtitle="t('card.evolution.subtitle')"
    :collapsed="collapsedProxy"
    @update:collapsed="collapsedProxy = $event"
  >
    <div class="hud-toolbar">
      <span class="hud-metrics-switch" role="group" :aria-label="t('card.evolution.metricsAria')">
        <button
          v-for="item in METRICS"
          :key="item.key"
          type="button"
          class="hud-filter-btn"
          :class="{ 'is-active': metric === item.key }"
          @click="metric = item.key"
        >
          {{ item.label }}
        </button>
      </span>
      <span class="hud-scope">{{ t('card.evolution.monthAt', { month: selectedMonth }) }}</span>
    </div>

    <div class="hud-legend is-kpi">
      <span v-for="item in legendItems" :key="item.code" class="hud-legend-item" :title="item.desc">
        <span class="hud-legend-name">
          <i class="hud-dot" :style="{ background: item.color }" aria-hidden="true"></i>{{ item.name }}
        </span>
        <b class="hud-legend-value" :style="{ color: item.color }">{{ item.value }}</b>
      </span>
    </div>

    <div v-if="curves.length" class="hud-chart-group">
      <div class="hud-chart hud-chart-evo is-live" data-role="evolution-chart" @click="onChartClick">
        <EChart :option="option" data-chart="evolution" :aria-label="t('card.evolution.chartAria')" />
      </div>

      <div class="hud-axis">
        <span v-for="tick in monthTicks" :key="tick.index">{{ tick.label }}</span>
      </div>
    </div>

    <HudState
      :loading="state.predictionState.loading"
      :error="state.predictionState.error"
      :empty="!state.predictionState.loading && !state.predictionState.error && curves.length === 0"
      :loading-text="t('card.evolution.loading')"
      :empty-text="t('card.evolution.empty')"
    />
  </HudCard>
</template>
