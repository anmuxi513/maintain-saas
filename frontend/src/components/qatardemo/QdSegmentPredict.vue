<script setup>
/**
 * 路段弹框 ⑥-b「未来 3 年衰减预测」。
 *
 * ============================================================================
 * 数据来源
 * ============================================================================
 *   · `/qa/predict?segment_code=&limit=1` → `demo.segmentModalDecay`
 *       `items[0].series.{no_repair|economic|performance|longterm}` 各 37 个月的
 *       `pci` / `pqi` 点位；`pci_now` / `pci_at_36` 原样用于卡头副标题。
 *   · 情景切换写 `st.ui.segScenario`（弹框自己的那份），**不动**右栏的 `st.decayScenario`。
 *
 * ============================================================================
 * 图形口径（与右栏「养护后未来 3 年衰减」**逐字一致**，不改任何数值）
 * ============================================================================
 *   · 三条线：所选情景 PCI + 所选情景 PQI + 对照线（非"不修复"情景时是**不修复 PCI 基线**，
 *     选"不修复"时反过来用性能型 PCI 作对照）—— 与 `decaySeriesOf` 完全同一套；
 *   · **单根 yAxis** + `min:'dataMin'` / `max:'dataMax'`（共用一套 min-max，等价旧版
 *     把三条线的全部值喂给同一个 makeOwnScale）；
 *   · 只在第 0 / 12 / 24 / 36 月画竖虚线，下标 0 显示 "0"，其余用「{n} 年」词条。
 */
import { computed } from 'vue'

import { chartMotion } from '../charts/chartPalette'
import EChart from '../charts/EChart.vue'
import QdCard from './QdCard.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t } = demo

/** 四个情景（`/qa/predict.scenarios` 的固定枚举；label 走既有 `qd.curve.*` 词条） */
const SCENARIOS = ['no_repair', 'economic', 'performance', 'longterm']

const data = computed(() => demo.segmentModalDecay.value)
const scenario = computed(() => demo.st.ui.segScenario)

const option = computed(() => {
  const months = data.value?.months || []
  const lines = data.value?.lines || []
  const count = months.length
  const tickKeep = new Set([0, 12, 24, 36].filter((m) => m < count))

  return (palette) => ({
    ...chartMotion(),
    grid: { left: 2, right: 8, top: 6, bottom: 16, containLabel: false },
    legend: { show: false },
    tooltip: { trigger: 'axis', confine: true },
    xAxis: {
      type: 'category',
      data: months,
      boundaryGap: false,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        fontSize: 9.5,
        interval: (index) => tickKeep.has(index),
        hideOverlap: true,
        formatter: (value, index) => (index === 0 ? '0' : t('qd.decay.year', { y: Math.round(index / 12) })),
      },
      splitLine: {
        show: true,
        interval: (index) => tickKeep.has(index),
        lineStyle: { color: palette.splitLine, type: [3, 4], width: 1 },
      },
    },
    yAxis: {
      type: 'value',
      min: 'dataMin',
      max: 'dataMax',
      show: false,
      splitLine: { show: false },
    },
    series: lines.map((line, index) => ({
      name: line.label,
      type: 'line',
      smooth: false,
      symbol: 'circle',
      symbolSize: 3,
      lineStyle: {
        width: 1.6,
        color: palette.series[index % palette.series.length],
        type: line.dashed ? 'dashed' : 'solid',
      },
      itemStyle: { color: palette.series[index % palette.series.length] },
      data: line.values,
    })),
  })
})
</script>

<template>
  <QdCard
    class="qd-seg-predict"
    card-role="qd-panel-seg-predict"
    body="chart"
    head-row
    :title="t('qd.seg.predict.title')"
  >
    <template #sub>
      <template v-if="data">
        {{ t('qd.seg.predict.sub', { now: fmtNum(data.pci_now), at36: fmtNum(data.pci_at_36) }) }}
      </template>
      <template v-else>{{ t('qd.common.na') }}</template>
    </template>

    <!-- 情景切换：口径与右栏「未来 3 年衰减」的四个情景完全一致（词条复用 qd.curve.*） -->
    <template #head>
      <div class="qd-seg-scenarios" data-role="qd-seg-scenarios">
        <button
          v-for="code in SCENARIOS"
          :key="code"
          type="button"
          class="qd-seg-chip"
          data-role="qd-seg-scenario"
          :data-scenario="code"
          :data-active="scenario === code ? 'true' : 'false'"
          :aria-pressed="scenario === code ? 'true' : 'false'"
          :title="t(`qd.curve.${code}`)"
          @click="demo.pickSegmentScenario(code)"
        >{{ t(`qd.curve.${code}`) }}</button>
      </div>
    </template>

    <div class="qd-seg-chart" data-role="qd-seg-predict">
      <EChart
        :option="option"
        height="100%"
        :empty="!(data?.months?.length) || Boolean(demo.st.segmentModalDraft.pending)"
        :aria-label="t('qd.seg.predict.title')"
        :empty-text="demo.st.segmentModalDraft.pending ? t('qd.common.loading') : t('qd.common.empty')"
      />
    </div>
  </QdCard>
</template>

<style scoped>
.qd-seg-scenarios {
  display: flex;
  gap: 3px;
}

/* 分段 chip：与全屏控件同一套令牌（实心面 + 描边 + 统一圆角；选中 = 低饱和强调色底） */
.qd-seg-chip {
  padding: 1px 6px;
  border: 1px solid var(--qd-ctl-bd);
  border-radius: var(--qd-ctl-r-sm, 6px);
  background: var(--qd-ctl-bg);
  color: var(--qd-ctl-fg);
  font: inherit;
  font-size: 9.5px;
  line-height: 1.5;
  cursor: pointer;
}

.qd-seg-chip:hover {
  color: var(--qd-ctl-fg-hover);
  background: var(--qd-ctl-hover-bg);
}

.qd-seg-chip[data-active='true'] {
  color: var(--qd-accent);
  background: var(--qd-ctl-on-bg);
  border-color: var(--qd-ctl-on-bd);
}

.qd-seg-chip:focus-visible {
  outline: none;
  box-shadow: 0 0 0 2px var(--qd-ctl-ring);
}
</style>
