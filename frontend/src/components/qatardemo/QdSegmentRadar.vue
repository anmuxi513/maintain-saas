<script setup>
/**
 * 路段弹框 ③「LCMS 病种雷达」。
 *
 * ============================================================================
 * 数据来源
 * ============================================================================
 *   · `/qa/lcms-radar?road_name=`  → `demo.segmentModalRadarAxes`（该路 6 个病种占比 0~1）
 *     与 `demo.segmentModalRadar`（`road_name` / `axes_total` / `lcms_score` /
 *     `lcms_weighted` / `lcms_density` 原样用于卡头副标题）。
 *   · **注意口径**：这是**该段所属道路**的 LCMS 病种构成（接口按 `road_name` 取数），
 *     不是"这一段自己"的病种占比 —— `lcms-radar` 只提供到路级。
 *
 * ============================================================================
 * 图形口径（与右栏「LCMS 病种雷达」**同一套**，只是尺寸更小）
 * ============================================================================
 *   · 轴值直接就是接口给的占比（0~1），`indicator.max = 1`，**不做任何归一化/放大**，
 *     所以面积大小可以直接横向比较；
 *   · 网格线/轴线退到最淡一档（`palette.splitLine`），不留交替底色，图例不要；
 *   · ★ `axes < 3` 时**不初始化 ECharts**：ECharts 的 radarLayout 在 `indicator` 为空
 *     数组时会走到 `points[idx].push(...)`，`points[idx]` 没被填过 ⇒ 直接抛
 *     `Cannot read properties of undefined (reading 'push')`（右栏那张卡踩过这个坑，
 *     这里沿用同一道保护）。
 */
import { computed } from 'vue'

import { chartMotion, withAlpha } from '../charts/chartPalette'
import EChart from '../charts/EChart.vue'
import QdCard from './QdCard.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t } = demo

const axes = computed(() => demo.segmentModalRadarAxes.value)
const raw = computed(() => demo.segmentModalRadar.value)

const option = computed(() => {
  const list = axes.value

  return (palette) => ({
    ...chartMotion(),
    tooltip: {
      trigger: 'item',
      confine: true,
      backgroundColor: palette.tooltipBg,
      borderColor: palette.tooltipBorder,
      borderWidth: 1,
      padding: [5, 9],
      textStyle: { color: palette.tooltipText, fontSize: 11, fontFamily: palette.fontFamily },
      extraCssText: 'border-radius:var(--qd-ctl-r,8px);',
      formatter: () => list
        .map((axis) => `${axis.name} ${(axis.value * 100).toFixed(2)}%`)
        .join('<br/>'),
    },
    radar: {
      indicator: list.map((axis) => ({ name: axis.name, max: 1 })),
      radius: '64%',
      center: ['50%', '54%'],
      axisLine: { lineStyle: { color: palette.splitLine, width: 1 } },
      splitLine: { lineStyle: { color: palette.splitLine, width: 1 } },
      splitArea: { show: false },
      axisName: { color: palette.axisLabel, fontSize: 10 },
    },
    series: [
      {
        name: t('qd.panel.lcmsRadar.title'),
        type: 'radar',
        symbolSize: 3,
        lineStyle: { width: 1.6, color: palette.primary2 },
        itemStyle: { color: palette.primary2 },
        areaStyle: { color: withAlpha(palette.primary2, 0.22) },
        emphasis: { focus: 'none' },
        data: [{ value: list.map((axis) => axis.value), name: raw.value?.road_name || '' }],
      },
    ],
  })
})
</script>

<template>
  <QdCard
    class="qd-seg-radar"
    card-role="qd-panel-seg-lcms-radar"
    body="chart"
    :title="t('qd.panel.lcmsRadar.title')"
  >
    <template #sub>
      {{ raw?.road_name || t('qd.common.na') }} · LCMS {{ fmtNum(raw?.lcms_score) }} · {{ t('qd.count.axes', { n: axes.length }) }}
    </template>

    <div
      class="qd-seg-chart"
      data-role="qd-seg-lcms-radar"
      :data-axes="axes.length"
      :data-road="raw?.road_name || ''"
      :data-score="raw?.lcms_score ?? ''"
    >
      <EChart
        v-if="axes.length >= 3"
        :option="option"
        height="100%"
        :loading="Boolean(demo.st.segmentModalDraft.pending)"
        :aria-label="t('qd.panel.lcmsRadar.title')"
        :empty-text="t('qd.common.empty')"
        :loading-text="t('qd.common.loading')"
      />
      <p v-else class="qd-empty">
        {{ demo.st.segmentModalDraft.pending ? t('qd.common.loading') : t('qd.common.empty') }}
      </p>
    </div>
  </QdCard>
</template>
