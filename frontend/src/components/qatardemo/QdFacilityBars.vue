<script setup>
/**
 * 底部面板 ·「**设施类别分布**」横向条形图（第四轮新增，设计定稿 §3）。
 *
 * 归属：左栏切到「设施功能」时，底部长这个（而不是桩号曲线、也不是 LCMS 评分）。
 * 版式与底部/右栏其余横向条形图**同一套**：面板头 + 右上角口径下拉 + 横向条 +
 * **底部数值轴**，默认**升序**（台数少的在上）。
 *
 * 数据：`/qa/facility-summary.cards` 的 11 类（`count` 台数 / `fault` 故障台数两个真字段），
 * 与左栏类别卡、右栏设施详情同一份 —— 前端只决定"读哪个字段 / 怎么排"，不重算任何业务值。
 */
import { computed } from 'vue'

import EChart from '../charts/EChart.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const basis = computed(() => (st.ui.facBarsBasis === 'fault' ? 'fault' : 'count'))
const isFault = computed(() => basis.value === 'fault')

/**
 * 当前口径的条数据：仍按 `count` 的升序位置排（保持"类别的顺序不变，只换数值"，
 * 这样切换口径时不会整屏跳序 —— 与参考图 ① 底部那张的观感一致）。
 */
const bars = computed(() => demo.facilityBars.value.map((bar) => ({
  ...bar,
  value: isFault.value ? bar.fault : bar.value,
})))

const hasValue = (bar) => bar.value !== null && bar.value !== undefined
  && bar.value !== '' && Number.isFinite(Number(bar.value))

const max = computed(() => Math.max(...bars.value.map((bar) => (hasValue(bar) ? Number(bar.value) : 0)), 1))

const valueText = (bar) => (hasValue(bar)
  ? `${fmtNum(bar.value)}${bar.unit || ''}`
  : t('qd.common.na'))

const option = computed(() => {
  const list = bars.value
  const top = Math.max(max.value, 1)

  return (palette) => ({
    animation: true,
    animationDuration: 320,
    animationEasing: 'cubicOut',
    // 极简：不留图例；网格只留"类目名 + 底部数值轴"需要的边距，图形区尽量占满面板
    legend: { show: false },
    grid: { left: 2, right: 10, top: 4, bottom: 4, containLabel: true },
    tooltip: {
      trigger: 'item',
      confine: true,
      backgroundColor: palette.tooltipBg,
      borderColor: palette.tooltipBorder,
      borderWidth: 1,
      padding: [5, 9],
      textStyle: { color: palette.tooltipText, fontSize: 11, fontFamily: palette.fontFamily },
      // 圆角走统一控件令牌（写死的 9px 是第五轮遗留的"第三个圆角"）；
      // 阴影保留：它是浮层自身的浮起投影，比控件令牌 --qd-ctl-shadow 更厚一层，不是"面"。
      extraCssText: 'border-radius:var(--qd-ctl-r,8px);box-shadow:0 6px 18px rgba(15,36,71,.14);',
      formatter: (params) => {
        const bar = list[params.dataIndex]

        if (!bar) return ''

        return `${bar.label}<br/>${valueText(bar)}`
      },
    },
    xAxis: {
      type: 'value',
      min: 0,
      max: top,
      // 极简：数值刻度只留 0 / 中值 / 上限三格
      splitNumber: 2,
      // ★ 底部数值轴（设计定稿 §3 的通用交互）：轴线与刻度线一律不画，网格线退成极淡虚线
      axisLine: { show: false },
      axisTick: { show: false },
      // ★ 第六轮：刻度文字关掉之后，**虚线网格也一并关掉** ——
      //   11 个类目挤在 190px 面板里时，背景那两条虚线是纯噪音（没有刻度文字做参照）；
      //   读数值靠柱右端标签 + tooltip，图形区因此干净一档。
      axisLabel: { show: false },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'category',
      // inverse：第 0 项在最上 ⇒ 默认升序 = 台数最少的类别在最上
      inverse: true,
      data: list.map((bar) => bar.label),
      axisLine: { show: false },
      axisTick: { show: false },
      // 类目名收窄到 92px（原 118px），字号 9.5 —— 给图形区腾出宽度，长名走省略号（tooltip 里给全名）
      axisLabel: { fontSize: 9.5, color: palette.text, margin: 8, width: 92, overflow: 'truncate' },
    },
    series: [
      {
        name: t('qd.panel.facDistribution.title'),
        type: 'bar',
        // ★ 第六轮：柱子更细 + 类目间距更大 —— 11 类挤在同一面板里时，
        //   `barMaxWidth: 11` 加默认 20% 间距会连成一片；8px + 38% 间距让每行分得开。
        barMaxWidth: 8,
        barCategoryGap: '38%',
        itemStyle: {
          borderRadius: [0, 3, 3, 0],
          // 故障口径用警示色（"哪一类坏得多"一眼跳出来），台数口径用主色
          color: (params) => (hasValue(list[params.dataIndex])
            ? (isFault.value ? palette.warn : palette.primary)
            : palette.grid),
        },
        label: {
          show: true,
          position: 'right',
          // 第六轮：字号 9.5 → 9、加 6px 间距 —— 11 行同时亮标签时，
          // 标签贴着柱尾会与下一行的类目名挤在一起，拉开一点更透气
          fontSize: 9,
          distance: 6,
          color: palette.textSecondary,
          fontFamily: palette.fontFamily,
          formatter: (params) => valueText(list[params.dataIndex]),
        },
        emphasis: { focus: 'none' },
        data: list.map((bar) => (hasValue(bar) ? Number(bar.value) : 0)),
      },
    ],
  })
})
</script>

<template>
  <div
    class="qd-fac-bars"
    data-role="qd-facility-bars"
    :data-count="bars.length"
    :data-basis="basis"
  >
    <EChart
      class="qd-fac-bars-chart"
      :option="option"
      :empty="!bars.length"
      :loading="Boolean(st.loading.facilityStatus)"
      :aria-label="t('qd.panel.facDistribution.title')"
      :empty-text="t('qd.common.empty')"
      :loading-text="t('qd.common.loading')"
    />
  </div>
</template>

<style scoped>
/* 吃掉面板剩余高度，EChart 的 height="100%" 才有确定高度（与 QdLcmsChart 同一口径） */
.qd-fac-bars {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.qd-fac-bars-chart {
  flex: 1;
  min-height: 0;
}
</style>
