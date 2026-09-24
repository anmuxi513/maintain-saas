<script setup>
/**
 * 路段弹框 ⑥-a「近 12 个月趋势」。
 *
 * ============================================================================
 * 数据来源
 * ============================================================================
 *   · `/qa/segment-trend?segment_code=&months=12` → `demo.segmentModalTrend`
 *       序列：`axis[].ym`（月份）、`defect`（历史病害数）、`tmax` / `tmin`（气温 ℃）、
 *             `rain`（降雨 mm）、`traffic`（交通量 辆/日）
 *   · 弹框专属那一份（`st.segmentModalDraft.trend`）由 `openSegmentModal` 现取，
 *     与右栏的 `st.trend` 分开存 —— 但**映射是同一个函数**（`trendSeriesOf`），口径不会漂。
 *
 * ============================================================================
 * 图形口径（与右栏「历史病害 × 气候 / 交通」**逐字一致**，不改任何数值）
 * ============================================================================
 *   5 条序列量纲完全不同（个数 / ℃ / mm / 辆/日）⇒ 沿用项目既有口径：
 *   **一条序列一根 yAxis**，每根轴 `min:'dataMin'` / `max:'dataMax'`（等价旧版 makeOwnScale
 *   的"逐序列归一化"，只影响画线高度，读数由 tooltip 给出）。
 *   其余：不留图例（序列身份由 axis tooltip 承担）、只画 3 条竖虚线（首 / 中 / 末月）。
 */
import { computed } from 'vue'

import { chartMotion } from '../charts/chartPalette'
import EChart from '../charts/EChart.vue'
import QdCard from './QdCard.vue'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t } = demo

const data = computed(() => demo.segmentModalTrend.value)

const option = computed(() => {
  const axis = data.value?.axis || []
  const lines = data.value?.series || []
  const count = axis.length
  const tickKeep = new Set(count ? [0, Math.floor((count - 1) / 2), count - 1] : [])

  return (palette) => ({
    ...chartMotion(),
    grid: { left: 2, right: 8, top: 6, bottom: 16, containLabel: false },
    legend: { show: false },
    tooltip: { trigger: 'axis', confine: true },
    xAxis: {
      type: 'category',
      data: axis,
      boundaryGap: false,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { fontSize: 9.5, interval: (index) => tickKeep.has(index), hideOverlap: true },
      splitLine: {
        show: true,
        interval: (index) => tickKeep.has(index),
        lineStyle: { color: palette.splitLine, type: [3, 4], width: 1 },
      },
    },
    yAxis: lines.map(() => ({
      type: 'value',
      min: 'dataMin',
      max: 'dataMax',
      show: false,
      splitLine: { show: false },
    })),
    series: lines.map((line, index) => ({
      name: line.label,
      type: 'line',
      yAxisIndex: index,
      smooth: false,
      symbol: 'circle',
      symbolSize: 3,
      lineStyle: { width: 1.6, color: palette.series[index % palette.series.length] },
      itemStyle: { color: palette.series[index % palette.series.length] },
      data: line.values,
    })),
  })
})
</script>

<template>
  <QdCard
    class="qd-seg-trend"
    card-role="qd-panel-seg-trend"
    body="chart"
    :title="t('qd.seg.trend.title')"
  >
    <template #sub>{{ t('qd.count.months', { n: data?.axis?.length || 0 }) }}</template>

    <div class="qd-seg-chart" data-role="qd-seg-trend" :data-points="data?.axis?.length || 0">
      <EChart
        :option="option"
        height="100%"
        :empty="!(data?.axis?.length) || !(data?.series?.length) || Boolean(demo.st.segmentModalDraft.pending)"
        :aria-label="t('qd.seg.trend.title')"
        :empty-text="demo.st.segmentModalDraft.pending ? t('qd.common.loading') : t('qd.common.empty')"
      />
    </div>
  </QdCard>
</template>
