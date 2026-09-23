<script setup>
/**
 * 右列（路段视角）· 切分详情卡（真实数据）。
 *
 * 数据源：GET /api/v1/cockpit/slice?slice_id=..&horizon_months=36
 *   方案明细：plans.economic / plans.performance（含 items 细目：item_no / item_name /
 *   unit_price / qty / amount —— 全部照抄后端，前端只排版不做乘除）；
 *   未来三年衰减：decay.curves.{none,economic,performance}.points（37 点，month 0~36），
 *   ECharts 画 PQI / PCI 两条曲线（可切换）。
 *   口径（仅保留在注释里）：基准 quality_base 是**推算值**（data_source=derived, model_version=pq-v1.0），
 *   衰减曲线为 decay 模型推算（decay.curves 的 model_version）。
 *   ★ 界面按需求**只展示结果数据**，不再标注上述口径（不显示推算值 / model_version / data_source）。
 *
 * 2026-09-21 迁移：手写 SVG → ECharts（`components/charts/EChart.vue`）。
 *   · y 轴范围仍由 `yRange` 决定（原样），三条网格线 = 0/50/100% → `yAxis.splitLine`，刻度数字照旧不显示
 *   · 三条 `path` → 3 条 `line` 序列（x 用数值轴 index，与旧 xAt 的等距映射一致）
 *   · 选中月竖虚线 `.hud-cursor` → `series[0].markLine`（旧图本来就没有选中点圆点，保持一致）
 *   · 年份刻度文字行 `.hud-axis` → **保持原样**（卡身 DOM）
 *   · 明细表 / 字段区 / 指标切换按钮 **完全未动**
 *   数据接入完全不变：仍然只读 `state.sliceDetail.decay.curves`。
 */
import { computed, ref } from 'vue'

import EChart from '../charts/EChart.vue'
import { applyPaletteToOption, chartMotion, useChartPalette } from '../charts/chartPalette'
import HudCard from './HudCard.vue'
import HudState from './HudState.vue'
import { t } from './i18n'
import { diseaseLabel, diseaseNameOf, fmtAmount, levelLabel, useCockpit } from './useCockpit'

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

const detail = computed(() => state.sliceDetail)

const METRICS = [
  {key: 'pqi', label: 'PQI'},
  {key: 'pci', label: 'PCI'},
]

/** `tone` = 色板字段名（旧实现写死 #94a3b8 / #3b82f6 / #1e40af） */
const CURVE_STYLE = {
  none: {nameKey: 'curve.none', tone: 'textSecondary'},
  economic: {nameKey: 'curve.economic', tone: 'primary2'},
  performance: {nameKey: 'curve.performance', tone: 'primary'},
}

/**
 * 绘图区留白（占容器宽/高的百分比），等价于旧 SVG 的 viewBox 320×76 + PAD{left:6,right:6,top:8,bottom:12}：
 *   6/320 = 1.875%，8/76 = 10.53%，12/76 = 15.79%
 */
const GRID = {left: 1.875, right: 1.875, top: 10.53, bottom: 15.79}
const gridPct = (value) => `${value}%`

const metric = ref('pqi')
const monthIndex = ref(0)

const curves = computed(() => {
  const source = detail.value?.decay?.curves || {}

  return Object.keys(CURVE_STYLE)
    .filter((code) => source[code])
    .map((code) => ({
      code,
      name: t(CURVE_STYLE[code].nameKey),
      color: palette.value[CURVE_STYLE[code].tone],
      values: (source[code].points || []).map((point) => Number(point[metric.value])),
      months: (source[code].points || []).map((point) => point.month),
    }))
})

const monthCount = computed(() => curves.value[0]?.values.length || 0)

const yRange = computed(() => {
  const all = curves.value.flatMap((item) => item.values).filter((value) => Number.isFinite(value))

  if (!all.length) return {min: 0, max: 100}

  const min = Math.min(...all)
  const max = Math.max(...all)
  const pad = Math.max(2, (max - min) * 0.15)

  return {min: Math.max(0, min - pad), max: Math.min(100, max + pad)}
})

const yearTicks = computed(() => {
  const n = monthCount.value

  if (!n) return []

  return [0, Math.round((n - 1) / 3), Math.round(((n - 1) * 2) / 3), n - 1].map((index) => ({index, label: t('card.sliceDetail.yearAt', { year: Math.round(index / 12) })}))
})

const selectedMonth = computed(() => curves.value[0]?.months[monthIndex.value] ?? 0)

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
 * 图表 option。
 * x 轴用**数值轴**（0 ~ monthCount-1）：index 0 / 末位正好落在绘图区左右边缘，与旧 xAt 的等距映射一致，
 * 也让选中月的竖虚线能用 index 精确定位。
 */
const option = computed(() => {
  const p = palette.value
  const {min, max} = yRange.value
  const span = max - min || 1
  const last = Math.max(1, monthCount.value - 1)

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
      // 旧 gridLines：[0, 0.5, 1] 三条线
      interval: span / 2,
      axisLine: {show: false},
      axisTick: {show: false},
      axisLabel: {show: false},
      splitLine: {show: true, lineStyle: {color: p.splitLine, width: 0.6}},
    },
    series: curves.value.map((item, order) => ({
      type: 'line',
      name: item.name,
      z: 2,
      silent: true,
      showSymbol: false,
      symbol: 'none',
      data: item.values.map((value, index) => [index, value]),
      lineStyle: {color: item.color, width: 1.6},
      itemStyle: {color: item.color},
      // 选中月竖虚线（旧 .hud-cursor）；只挂在第一条序列上
      ...(order === 0 && monthCount.value ? {
        markLine: {
          silent: true,
          symbol: 'none',
          animation: false,
          label: {show: false},
          lineStyle: {color: p.primary, width: 0.9, type: [3, 3], opacity: 0.6},
          data: [{xAxis: monthIndex.value}],
        },
      } : {}),
    })),
  }, p)
})

const base = computed(() => detail.value?.quality_base || null)

const planRows = computed(() => {
  const plans = detail.value?.plans || {}

  return ['economic', 'performance']
    .filter((key) => plans[key])
    .map((key) => ({key, ...plans[key]}))
})

const dominantName = computed(() => {
  const code = detail.value?.dominant_code

  if (!code) return t('common.notAvailable')

  const hit = (detail.value?.by_disease || []).find((item) => item.disease_code === code)

  return hit ? diseaseNameOf(hit) : (diseaseLabel(code) || code)
})

/** 细目行：单价 × 工程量（数值与单位名都是后端原值，只有货币词随语言） */
const planItemText = (item) => t('card.sliceDetail.itemLine', {
  name: item.item_name,
  price: item.unit_price,
  currency: t('unit.yuan'),
  unit: item.unit,
  qty: item.qty,
})
</script>

<template>
  <HudCard
    :title="t('card.sliceDetail.title')"
    :subtitle="t('card.sliceDetail.subtitle')"
    :collapsed="collapsedProxy"
    @update:collapsed="collapsedProxy = $event"
  >
    <HudState
      :loading="state.sliceState.loading"
      :error="state.sliceState.error"
      :empty="!state.sliceState.loading && !state.sliceState.error && !detail"
      :loading-text="t('card.sliceDetail.loading')"
      :empty-text="t('card.sliceDetail.empty')"
    />

    <template v-if="detail">
      <div class="hud-toolbar">
        <span class="hud-scope">{{ detail.stake_start }} ~ {{ detail.stake_end }}</span>
        <span class="hud-mini-tag">{{ detail.length_m }} m · {{ detail.n_points }}</span>
      </div>

      <div class="hud-fields">
        <div class="hud-field">
          <span class="hud-field-key">{{ t('card.field.dominant') }}</span>
          <span class="hud-field-val">{{ t('card.field.countTimes', { name: dominantName, count: detail.by_disease?.find((d) => d.disease_code === detail.dominant_code)?.count ?? 0 }) }}</span>
        </div>
        <div class="hud-field">
          <span class="hud-field-key">{{ t('card.field.maxLevel') }}</span>
          <span class="hud-field-val">{{ levelLabel(detail.max_level) }}</span>
        </div>
        <div class="hud-field">
          <span class="hud-field-key">{{ t('card.field.basePqi') }}</span>
          <span class="hud-field-val">{{ base?.pqi ?? t('common.notAvailable') }}</span>
        </div>
        <div class="hud-field">
          <span class="hud-field-key">{{ t('card.field.sliceIndex', { index: detail.slice_index + 1, count: detail.slice_count }) }}</span>
          <span class="hud-field-val">{{ detail.org_name }}</span>
        </div>
      </div>

      <div class="hud-table" role="table" :aria-label="t('card.sliceDetail.tableAria')">
        <div class="hud-tr hud-cols-slice" role="row">
          <span class="hud-th" role="columnheader"><span>{{ t('table.plan') }}</span></span>
          <span class="hud-th" role="columnheader"><span>{{ t('table.items') }}</span></span>
          <span class="hud-th" role="columnheader"><span>{{ t('table.amount') }}</span></span>
        </div>
        <button
          v-for="plan in planRows"
          :key="plan.key"
          type="button"
          role="row"
          class="hud-tr hud-row hud-cols-slice"
          :title="plan.desc"
        >
          <span class="hud-cell-text is-strong">{{ plan.plan_name }}</span>
          <span class="hud-cell-text">
            <template v-for="(item, index) in plan.items" :key="item.item_no">
              <template v-if="index">{{ t('card.sliceDetail.itemSep') }}</template>{{ planItemText(item) }}
            </template>
          </span>
          <span class="hud-cell-num">{{ fmtAmount(plan.amount) }}</span>
        </button>
      </div>

      <div class="hud-toolbar">
        <span class="hud-filter" role="group" :aria-label="t('card.evolution.metricsAria')">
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
        <span class="hud-scope">{{ t('card.sliceDetail.monthAt', { month: selectedMonth }) }}</span>
      </div>

      <div class="hud-legend">
        <span v-for="item in curves" :key="item.code" class="hud-legend-item">
          <i class="hud-dot" :style="{ background: item.color }" aria-hidden="true"></i>
          {{ item.name }}
          <b class="hud-legend-value" :style="{ color: item.color }">{{ valueAt(item) }}</b>
        </span>
      </div>

      <div class="hud-chart-group">
        <div class="hud-chart hud-chart-evo is-live" data-role="slice-chart" @click="onChartClick">
          <EChart v-if="monthCount" :option="option" data-chart="slice-detail" :aria-label="t('card.sliceDetail.chartAria')" />
        </div>

        <div class="hud-axis">
          <span v-for="tick in yearTicks" :key="tick.index">{{ tick.label }}</span>
        </div>
      </div>
    </template>
  </HudCard>
</template>
