<script setup>
/**
 * 底部中间 · 病害曲线（按桩号）卡（真实数据，ECharts 柱+折线）。
 *
 * 数据源：GET /api/v1/cockpit/stake-curve?segment_id=（可选）
 *   points[]：{stake, stake_m, count, pending, heavy, lat, lon, by_disease, segment_id}
 *   · 未选中路段 → 全租户 30 个桩号点；选中路段 → 只取该路段的 5 个点。
 * 交互（需求硬性）：**点击曲线上的点 → 地图飞行**，
 *   直接使用该点返回的 lat/lon 调 getGlobeActions().goToState(lat, lon, 45, 0, 2000)。
 *   飞行后由 /stake-curve 的 lat/lon 定位，不需要任何前端推算坐标。
 *
 * 2026-09-21 迁移：手写 SVG → ECharts（`components/charts/EChart.vue`）。
 *   形状还原对应关系（旧 SVG → 新 option）：
 *     · 每个桩号点一个等宽槽位的梯形面积（柱高 ∝ 病害数）→ `series[0]` type:'bar' + barCategoryGap:'0%'
 *       （旧实现有 `Math.max(2, …)` 的最小可见高度 → `barMinHeight: 2`）
 *     · 连接各点顶部的折线 `path.hud-area-line`            → `series[1]` type:'line'
 *     · 每个点上的小圆点 `.hud-area-dot`                   → `series[1]` 的 symbol（逐点 symbolSize）
 *     · 25% / 50% / 75% 三条参考线 `.hud-grid line`        → `series[1].markLine`（数据坐标，不含最大值处那条）
 *     · 底部基线 `.hud-baseline`                           → `xAxis.axisLine`
 *     · 桩号刻度文字行 `.hud-axis`                          → **保持原样**（由卡身 DOM 渲染，未移进 canvas）
 *   数据接入完全不变：仍然只读 `state.stakeCurve.points / max_count`，
 *   前端不重算任何口径（只有画图几何从 SVG path 换成了 ECharts 的坐标轴）。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import EChart from '../charts/EChart.vue'
import { applyPaletteToOption, chartMotion, prefersReducedMotion, useChartPalette, withAlpha } from '../charts/chartPalette'
import HudCard from './HudCard.vue'
import { t } from './i18n'
import { flyTo, useCockpit } from './useCockpit'

const props = defineProps({
  collapsed: { type: Boolean, default: false },
})

const emit = defineEmits(['update:collapsed'])

const { state } = useCockpit()

const collapsedProxy = computed({
  get: () => props.collapsed,
  set: (value) => emit('update:collapsed', value),
})

/**
 * 绘图区留白（占容器宽/高的百分比）。
 * 与旧 SVG 的 viewBox 640×62 + PAD{left:6,right:6,top:6,bottom:4} 等价：
 *   6/640 = 0.94%，6/62 = 9.68%，4/62 = 6.45%
 * 抽成常量：刻度行 `.hud-axis` 与柱体槽位都能对回旧图的同一套几何。
 */
const GRID = {left: 0.94, right: 0.94, top: 9.68, bottom: 6.45}
const gridPct = (value) => `${value}%`

/**
 * 本卡 series 恒为 2 条（bar + line），合并更新不会留下幽灵序列，
 * 所以走 `notMerge:false`：点选高亮 / 公里段「注意」提示可以平滑过渡，不必整图重绘。
 */
const SET_OPTION_OPTS = {notMerge: false, lazyUpdate: false}

const palette = useChartPalette()

const points = computed(() => state.stakeCurve?.points || [])

const maxCount = computed(() => {
  const value = state.stakeCurve?.max_count

  if (Number.isFinite(Number(value)) && Number(value) > 0) return Number(value)

  const local = Math.max(...points.value.map((item) => Number(item.count) || 0), 1)

  return local
})

/** 每个桩号点一条记录：只保留「判定 / 命中 / 联动」需要的字段（画图几何交给 ECharts） */
const bars = computed(() =>
  points.value.map((item, index) => ({
    ...item,
    riskKey: `${item.segment_id}|${item.stake}`,
    index,
    count: Number(item.count) || 0,
  }))
)

const selected = ref('')

// ---------------------------------------------------------------------------
// ★ 地图 → 桩号曲线 的选中联动（2026-09-20 新增）
//
// 点地图上的公里段色带（`heat:<band>`）→ selectKmBand → `state.kmBand`。
// 本卡通栏只做一件事：把曲线上**落在该公里段范围内**的点标出来 + 给一次"注意"动效。
// 口径：band 字符串由后端给定（形如 `G55_(K1975-K1976)`），桩号点的 `stake_m` 是后端给的
// **绝对里程**（实测 K1975 → stake_m 1975000），两者同一把尺子，所以直接比较即可 ——
// 前端不推算任何坐标/里程，只做"落在区间内"的判定。
// 解析不出范围（例如选了非公里段语义的 band）或区间内一个点都没有时：
// **不猜、不造数据**，改为在图表上方给出可见提示（绝不静默无反馈）。
// ---------------------------------------------------------------------------
const BAND_RE = /K(\d+)\s*-\s*K(\d+)/

const bandRange = computed(() => {
  const hit = BAND_RE.exec(String(state.kmBand || ''))

  if (!hit) return null

  const a = Number(hit[1])
  const b = Number(hit[2])

  if (!Number.isFinite(a) || !Number.isFinite(b)) return null

  return a <= b ? {start: a * 1000, end: b * 1000} : {start: b * 1000, end: a * 1000}
})

/** 该桩号点是否落在当前选中的公里段内（stake_m 与 band 的公里口径同源） */
const inBand = (bar) => {
  const range = bandRange.value
  const meters = Number(bar?.stake_m)

  if (!range || !Number.isFinite(meters)) return false

  return meters >= range.start && meters <= range.end
}

const bandBars = computed(() => (bandRange.value ? bars.value.filter((bar) => inBand(bar)) : []))

/** 选中了公里段、但曲线上没有该段的点 → 提示（只有拿到范围时才提示，避免误报） */
const bandMiss = computed(() => Boolean(state.kmBand) && bandRange.value !== null
  && bars.value.length > 0 && bandBars.value.length === 0)

const bandNotice = ref(false)
let bandNoticeTimer = null

/** 尊重系统「减少动态效果」偏好：直接用色板模块里已导出的公共实现（原先这里自己抄了一份） */
const motionReduced = prefersReducedMotion

watch(() => String(state.kmBand || ''), (id) => {
  if (!id || bandBars.value.length === 0 || motionReduced()) return

  bandNotice.value = true
  if (bandNoticeTimer) window.clearTimeout(bandNoticeTimer)
  bandNoticeTimer = window.setTimeout(() => {
    bandNotice.value = false
    bandNoticeTimer = null
  }, 820)
})

onBeforeUnmount(() => {
  if (bandNoticeTimer) window.clearTimeout(bandNoticeTimer)
})

/** 点击某个桩号点 → 用该点返回的 lat/lon 让相机飞过去 */
const fly = (bar) => {
  selected.value = `${bar.segment_id}|${bar.stake}`
  flyTo(Number(bar.lat), Number(bar.lon), {pitch: 45, distance: 2000})
}

const axisTicks = computed(() => {
  const total = points.value.length

  if (!total) return []

  const count = Math.min(6, total)

  return Array.from({length: count}, (_, i) => {
    const index = Math.round((i * (total - 1)) / Math.max(1, count - 1))

    return {key: `${index}-${points.value[index]?.stake}`, label: points.value[index]?.stake || ''}
  })
})

/** 每条 bar 的唯一键（桩号可能跨路段重名，所以带上 segment_id）——在 bars 里一起算好了 */

/**
 * ECharts 命中某个桩号点 → 飞过去。
 * 等价于旧 SVG 里 `path.hud-area` / `circle.hud-area-dot` 上的 `@click="fly(bar)"`：
 * 由 ECharts 自己做命中测试（只有真的点到柱体/圆点才触发），不需要前端算几何。
 */
const onPointClick = (params) => {
  if (params?.componentType !== 'series') return

  const bar = bars.value[params.dataIndex]

  if (bar) fly(bar)
}

/**
 * 图表 option（跟随主题/数据/选中态自动重建）。
 * 颜色全部来自色板 `p`：本组件里没有任何颜色字面量。
 */
const option = computed(() => {
  const p = palette.value
  const list = bars.value
  const max = maxCount.value > 0 ? maxCount.value : 1
  const mode = p.mode

  /** 柱体样式：公里段高亮 > 点选高亮 > 默认（与旧 CSS 的 is-band / is-active 优先级一致） */
  const barStyle = (bar) => {
    if (inBand(bar)) {
      // 旧：inline fill: var(--hud-primary) + .is-band{fill-opacity:.42}；
      //     .is-attention 的 0.78s 呼吸改为「一次 820ms 的加深」——canvas 里没有 CSS keyframes
      const boosted = bandNotice.value

      return {
        color: withAlpha(p.primary, boosted ? 0.68 : 0.42),
        borderColor: p.primary,
        borderWidth: boosted ? 1.7 : 1.1,
      }
    }

    if (selected.value === bar.riskKey) {
      // 旧：.hud-area.is-active（--hud-area-active + --hud-warn 描边）
      return {
        color: withAlpha(p.warn, mode === 'dark' ? 0.3 : 0.35),
        borderColor: p.warn,
        borderWidth: 0.8,
      }
    }

    // 旧：.hud-area（--hud-area-fill 填充 + --hud-area-stroke 描边）
    return {color: p.areaFrom, borderColor: p.areaStroke, borderWidth: 0.5}
  }

  /** 圆点样式：公里段 → --hud-primary-2（r3.2）；点选 → --hud-warn（r3.4）；默认 --hud-primary（r2.4） */
  const dotStyle = (bar) => {
    if (inBand(bar)) return {color: p.primary2, size: 6.4}
    if (selected.value === bar.riskKey) return {color: p.warn, size: 6.8}

    return {color: p.primary, size: 4.8}
  }

  return applyPaletteToOption({
    // 动效克制：prefers-reduced-motion:reduce 时 chartMotion() 直接给 animation:false
    ...chartMotion(),
    animationDurationUpdate: 180,
    textStyle: {fontFamily: p.fontFamily},
    grid: {
      left: gridPct(GRID.left),
      right: gridPct(GRID.right),
      top: gridPct(GRID.top),
      bottom: gridPct(GRID.bottom),
      containLabel: false,
    },
    xAxis: {
      // 桩号只作锚点：刻度文字仍由卡身的 `.hud-axis` 渲染（与迁移前完全一致）
      type: 'category',
      data: list.map((bar) => bar.stake),
      boundaryGap: true,
      axisLine: {show: true, lineStyle: {color: p.axisLine, width: 0.8}},
      axisTick: {show: false},
      axisLabel: {show: false},
      splitLine: {show: false},
    },
    yAxis: {
      // 旧图没有刻度数字，只有 25/50/75% 三条参考线 → 这里关掉全部自带分隔线，改用 markLine
      type: 'value',
      min: 0,
      max,
      axisLine: {show: false},
      axisTick: {show: false},
      axisLabel: {show: false},
      splitLine: {show: false},
    },
    series: [
      {
        type: 'bar',
        name: t('metric.peak'),
        // 等宽槽位、相邻柱体相接（旧 SVG 的梯形面积）
        barCategoryGap: '0%',
        // 旧实现：count>0 时最小可见高度 2（viewBox 单位）→ ECharts 的 barMinHeight
        barMinHeight: 2,
        cursor: 'pointer',
        z: 1,
        data: list.map((bar) => {
          // count=0：旧实现高度为 0（面积看不见，只在基线上留一个圆点）；
          // 而 ECharts 的 barMinHeight 会给 0 值也画出 2px 短柱 —— 所以把 0 值柱透明掉，
          // 基线圆点由 series[1] 的 symbol 照常画（与旧实现一致，且仍可点击飞行）。
          const visible = bar.count > 0 ? 1 : 0

          return {
            value: bar.count,
            itemStyle: {...barStyle(bar), opacity: visible},
            emphasis: {itemStyle: {opacity: visible}},
          }
        }),
        emphasis: {itemStyle: {color: p.areaStroke, borderColor: p.primary, borderWidth: 0.8}},
      },
      {
        type: 'line',
        name: t('card.stake.title'),
        z: 3,
        cursor: 'pointer',
        showSymbol: true,
        symbol: 'circle',
        data: list.map((bar) => {
          const dot = dotStyle(bar)

          return {value: bar.count, symbolSize: dot.size, itemStyle: {color: dot.color}}
        }),
        lineStyle: {color: p.primary, width: 1.2, opacity: 0.75},
        itemStyle: {color: p.primary},
        emphasis: {scale: false},
        // 旧 `.hud-grid line`：25% / 50% / 75% 三条参考线（最大值处本来就没有线）
        markLine: {
          silent: true,
          symbol: 'none',
          animation: false,
          label: {show: false},
          lineStyle: {color: p.splitLine, width: 0.6, type: 'solid'},
          data: [{yAxis: max * 0.25}, {yAxis: max * 0.5}, {yAxis: max * 0.75}],
        },
      },
    ],
  }, p)
})
</script>

<template>
  <HudCard
    :title="t('card.stake.title')"
    :subtitle="t('card.stake.subtitle')"
    :key-label="t('metric.peak')"
    :key-value="bars.length ? maxCount : t('common.notAvailable')"
    :collapsed="collapsedProxy"
    @update:collapsed="collapsedProxy = $event"
  >
    <!-- ★ 地图上选中的公里段在曲线范围内没有点位：可见提示（不静默） -->
    <p v-if="bandMiss" class="hud-sel-hint" data-role="stake-not-in-band" :data-selected-band="state.kmBand">
      <span class="hud-sel-hint-icon" aria-hidden="true">!</span>
      <span class="hud-sel-hint-text">{{ t('select.bandNoPoint', { band: state.kmBand }) }}</span>
    </p>

    <div class="hud-chart hud-chart-area" data-role="stake-chart-svg">
      <!-- 图表宿主：`data-role` 从旧 <svg> 原样搬到外层 div（历史自检脚本仍能定位到这块） -->
      <EChart
        v-if="bars.length"
        :option="option"
        :set-option-opts="SET_OPTION_OPTS"
        data-chart="stake-curve"
        :aria-label="t('card.stake.chartAria')"
        @click="onPointClick"
      />

      <span v-if="!bars.length" class="hud-chart-hint">
        {{ state.stakeState.loading ? t('card.stake.loading') : state.stakeState.error ? t('card.stake.error', { error: state.stakeState.error }) : t('card.stake.empty') }}
      </span>
    </div>

    <div class="hud-axis">
      <span v-for="tick in axisTicks" :key="tick.key">{{ tick.label }}</span>
    </div>
  </HudCard>
</template>
