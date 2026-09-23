<script setup>
/**
 * 右列（路段视角）· 路段历史趋势卡（真实数据，ECharts 多序列折线）。
 *
 * 数据源：GET /api/v1/cockpit/segment/trend?segment_id=..&days=365
 *   series[] 按日：{date, disease_count, temp, rain, traffic}
 * 四组序列**共用同一条时间轴**（同一个 index 即同一天，绝不各自重排）；
 * 因为量纲差异极大（病害数 0~N、温度 ~5~50℃、降雨 0~mm、交通量 ~3 万），
 * 这里做的是**逐序列 0~1 归一化**（只影响画线高度，原始数值在图例里照原样给出）。
 * 注意：traffic 前 248 天为 null（无分时段车流记录），null 一律**断开不连线**，不补 0。
 *
 * 2026-09-21 迁移：手写 SVG → ECharts（`components/charts/EChart.vue`）。
 *   · 逐序列归一化（0~1）+ y 轴范围/labels 全部**照旧**，未改成多 Y 轴 —— 曲线形状与迁移前一致
 *   · `path`（每段连续值一条）→ `series[].connectNulls:false`：null 处断开，语义不变
 *   · 孤立单点（前后都是 null，折线画不出来）→ 逐点 `symbol:'circle'`，与原实现的小圆点一致
 *   · 三条网格线（0 / 0.5 / 1）→ `yAxis.splitLine`（min/mid/max），x 轴不画轴线
 *   · 日期刻度文字行 `.hud-axis` → **保持原样**（卡身 DOM，未移进 canvas）
 *   数据接入完全不变：仍然只读 `state.trend.series`。
 */
import { computed } from 'vue'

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

/**
 * 四组序列：名称与单位是界面文案（走词条），数值一律后端原值。
 * `tone` 是色板字段名（不允许写死颜色）：病害=主色 / 气温=警示 / 降雨=次主色 / 交通量=强调色。
 */
const SERIES = [
  {key: 'disease_count', nameKey: 'series.disease', unitKey: 'unit.perDay', tone: 'primary'},
  {key: 'temp', nameKey: 'series.temp', unitKey: 'unit.celsius', tone: 'warn'},
  {key: 'rain', nameKey: 'series.rain', unitKey: 'unit.mm', tone: 'primary2'},
  {key: 'traffic', nameKey: 'series.traffic', unitKey: 'unit.vehPerDay', tone: 'accent'},
]

/**
 * 绘图区留白（占容器宽/高的百分比），等价于旧 SVG 的 viewBox 320×84 + PAD{left:6,right:6,top:8,bottom:14}：
 *   6/320 = 1.875%，8/84 = 9.52%，14/84 = 16.67%
 */
const GRID = {left: 1.875, right: 1.875, top: 9.52, bottom: 16.67}
const gridPct = (value) => `${value}%`

const points = computed(() => state.trend?.series || [])

/** 逐序列归一化：null 保持 null（画线时断开），不补 0 */
const normalized = computed(() =>
  SERIES.map((item) => {
    const raw = points.value.map((row) => {
      const value = row[item.key]

      return value === null || value === undefined ? null : Number(value)
    })
    const finite = raw.filter((value) => Number.isFinite(value))
    const min = finite.length ? Math.min(...finite) : 0
    const max = finite.length ? Math.max(...finite) : 1
    const span = max - min || 1

    // 「最新记录值」= 最后一个非 null 的取值（末尾几天可能没有温度/降雨记录，不能因此显示成"无数据"）
    let latest = null
    let latestDate = ''

    for (let index = raw.length - 1; index >= 0; index--) {
      if (Number.isFinite(raw[index])) {
        latest = raw[index]
        latestDate = points.value[index]?.date || ''

        break
      }
    }

    return {
      ...item,
      name: t(item.nameKey),
      unit: t(item.unitKey),
      // 颜色一律取自色板（旧实现写死了 4 个 hex）
      color: palette.value[item.tone],
      raw,
      min,
      max,
      latest,
      latestDate,
      missing: raw.filter((value) => !Number.isFinite(value)).length,
      values: raw.map((value) => (Number.isFinite(value) ? (value - min) / span : null)),
      peak: finite.length ? Math.max(...finite) : null,
    }
  })
)

/**
 * 孤立单点 = 前后都不是有效值（旧 SVG 的 `segmentsOf` 里长度为 1 的连续段）。
 * `connectNulls:false` 的折线画不出这种点，所以逐点补一个小圆点 —— 与旧实现一致。
 */
const isIsolated = (raw, index) => {
  if (!Number.isFinite(raw[index])) return false

  const before = index === 0 ? null : raw[index - 1]
  const after = index === raw.length - 1 ? null : raw[index + 1]

  return !Number.isFinite(before) && !Number.isFinite(after)
}

const dayTicks = computed(() => {
  const n = points.value.length

  if (!n) return []

  return [0, Math.floor((n - 1) / 3), Math.floor(((n - 1) * 2) / 3), n - 1].map((index) => ({
    index,
    label: points.value[index]?.date || '',
  }))
})

const showValue = (item) => {
  if (item.latest === null || item.latest === undefined) return t('card.trend.noRecord')

  return `${item.latest}${item.unit}`
}

/** 图例 tooltip：只给「序列名 = 当前记录值」（原先的区间/缺记录元信息已按要求去掉） */
const legendTitle = (item) => `${item.name} ${showValue(item)}`

/** 图表 option：4 条归一化折线共用同一条时间轴（数据、归一化口径都没变） */
const option = computed(() => {
  const p = palette.value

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
      type: 'category',
      data: points.value.map((row) => row.date || ''),
      boundaryGap: false,
      // 旧图没有 x 轴线：底部那条线来自 y 轴最小值处的分隔线
      axisLine: {show: false},
      axisTick: {show: false},
      axisLabel: {show: false},
      splitLine: {show: false},
    },
    yAxis: {
      // 归一化后的 0~1；三条线落在 0 / 0.5 / 1（旧 `.hud-grid line` 的 [0,0.5,1]）
      type: 'value',
      min: 0,
      max: 1,
      interval: 0.5,
      axisLine: {show: false},
      axisTick: {show: false},
      axisLabel: {show: false},
      splitLine: {show: true, lineStyle: {color: p.splitLine, width: 0.6}},
    },
    series: normalized.value.map((item) => ({
      type: 'line',
      name: item.name,
      silent: true,
      z: 2,
      symbol: 'none',
      showSymbol: true,
      symbolSize: 4,
      // null 断开、不补 0；单点段补一个小圆点（见 isIsolated）
      connectNulls: false,
      data: item.values.map((value, index) => ({
        value,
        symbol: isIsolated(item.raw, index) ? 'circle' : 'none',
      })),
      lineStyle: {color: item.color, width: 1.4, opacity: 1},
      itemStyle: {color: item.color},
    })),
  }, p)
})
</script>

<template>
  <HudCard
    :title="t('card.trend.title')"
    :subtitle="t('card.trend.subtitle')"
    :collapsed="collapsedProxy"
    @update:collapsed="collapsedProxy = $event"
  >
    <div class="hud-toolbar">
      <span class="hud-scope">{{ state.segmentId || t('card.trend.noSegment') }}</span>
      <span class="hud-mini-tag">{{ points.length ? t('card.trend.days', { days: points.length }) : t('common.notAvailable') }}</span>
    </div>

    <div class="hud-legend">
      <span v-for="item in normalized" :key="item.key" class="hud-legend-item" :title="legendTitle(item)">
        <i class="hud-dot" :style="{ background: item.color }" aria-hidden="true"></i>
        {{ item.name }}
        <b class="hud-legend-value" :style="{ color: item.color }">{{ showValue(item) }}</b>
      </span>
    </div>

    <div class="hud-chart-group">
      <div class="hud-chart hud-chart-evo" data-role="trend-chart">
        <EChart
          v-if="points.length"
          :option="option"
          data-chart="segment-trend"
          :aria-label="t('card.trend.chartAria')"
        />
      </div>

      <div class="hud-axis">
        <span v-for="tick in dayTicks" :key="tick.index">{{ tick.label }}</span>
      </div>
    </div>

    <HudState
      :loading="state.trendState.loading"
      :error="state.trendState.error"
      :empty="!state.trendState.loading && !state.trendState.error && points.length === 0"
      :loading-text="t('card.trend.loading')"
      :empty-text="t('card.trend.empty')"
    />
  </HudCard>
</template>
