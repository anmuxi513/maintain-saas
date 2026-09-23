<script setup>
/**
 * 设施详情（第四轮 §4.3）—— **右栏「设施功能」的唯一内容**，同时也是
 * 设施详情**居中弹框**（`QdFacilityModal.vue`）里的同一块内容。
 *
 * 为什么抽成一个组件：设计定稿 §4.3 明确"选了设施，右侧只展示设施详情就可以，其他不需要"，
 * 而 §6 又要求"列表 → 弹窗 / 地图 → 弹窗（设施 → 设施详情弹框）"。两处必须是**同一份数字**，
 * 所以内容只写一遍，右栏与弹框都挂它 —— 不会出现"弹框一套数、右栏另一套数"。
 *
 * 数据：`/qa/facility-metrics?device_code=`（选中设备时按需取；接口 200 才渲染）
 *   · 标题行：`类型名 · 设备码`；
 *   · 资产行：资产唯一标识（接口真值）+ 该类设备数（类别卡真值）；
 *   · **4 个 KPI 磁贴**（亮 / 灭 / 亮灯率 / 故障）：值直接用接口给的值，按接口给的
 *     `tone ∈ warn|danger|ok|muted` 上色（黄 / 红 / 绿 / 灰）；
 *   · **满灭次数统计**：`energy.value` + `energy.unit`（kWh）+ 日期；
 *   · 接口给了 `series` 就画能耗折线，空数组就不画（契约明说）。
 *
 * ⚠️ 两条既定口径（第二/三轮定的，本轮不动）：
 *   ① `null` 必须显示成「—」，**绝不能显示成 0**（`Number(null) === 0` 会造出假数）；
 *   ② 标签**不用** `energy.label`（后端恒返回中文「满灭次数统计」）—— 用本页词条
 *      `qd.fac.energyLabel`，否则 EN/AR 下会命中「零 CJK 残留」验收项。
 */
import { computed } from 'vue'

import EChart from '../charts/EChart.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const detail = computed(() => st.facilityMetrics?.device || null)
const tiles = computed(() => st.facilityMetrics?.metrics || [])
const energy = computed(() => st.facilityMetrics?.energy || null)
/** 能耗序列（接口没给 / 空数组 → 不画折线） */
const kwhSeries = computed(() => (st.facilityMetrics?.series || [])
  .filter((point) => Number.isFinite(Number(point?.kwh))))

const detailTitle = computed(() => {
  const row = detail.value

  if (!row) return ''

  return [row.device_type_name || row.device_type, row.device_code].filter(Boolean).join(' · ')
})

/** 该类设备数（= 左侧类别卡上的数量；取不到显示「—」，不编数） */
const typeCount = computed(() => demo.deviceCountOfType(detail.value?.device_type))

/** 详情是否就绪（右栏与弹框都用它决定渲染还是给空态） */
const hasDetail = computed(() => Boolean(detail.value && tiles.value.length))

const isMissing = (value) => value === null || value === undefined || value === ''
  || !Number.isFinite(Number(value))

/**
 * 单位显示名。
 *
 * ★ 第四轮修（本轮自测抓到的真缺陷）：`/qa/facility-metrics` 的磁贴单位后端**恒返回中文**
 *   （实测 `次/日`，zh / en / ar 三种 lang 一字不变）。原来这里直接用 `tile.unit`，
 *   于是 EN/AR 下磁贴渲染成 `14.0次/日` —— 命中「零 CJK 残留」验收项。
 *   现在统一走 `useQatarDemo.unitLabel()`（中文单位 → 当前语言词条）；
 *   映射不到的中文单位（`unitLabel` 会返回「—」）则**整个单位不显示**，只留数值，
 *   绝不把中文原样漏出去。
 */
const tileUnit = (tile) => {
  const unit = demo.unitLabel(tile?.unit)

  return unit === t('qd.common.na') ? '' : unit
}

/** 磁贴显示值：整数原样、小数保留 1 位；`null → 「—」`（连单位一起省略） */
const tileValue = (tile) => (isMissing(tile?.value)
  ? t('qd.common.na')
  : `${fmtNum(tile.value, 1)}${tileUnit(tile)}`)

const energyValue = computed(() => (isMissing(energy.value?.value)
  ? t('qd.common.na')
  : fmtNum(energy.value.value, 1)))

/** 满灭次数统计的单位（同 `tileUnit` 的口径：`kWh` 无中文，原样显示） */
const energyUnit = computed(() => {
  const unit = demo.unitLabel(energy.value?.unit)

  return unit === t('qd.common.na') ? '' : unit
})

const kwhText = (value) => (isMissing(value) ? t('qd.common.na') : `${fmtNum(value, 1)} kWh`)

const kwhOption = computed(() => {
  const list = kwhSeries.value

  return (palette) => ({
    animation: true,
    animationDuration: 320,
    animationEasing: 'cubicOut',
    grid: { left: 0, right: 0, top: 4, bottom: 12, containLabel: true },
    tooltip: {
      trigger: 'axis',
      confine: true,
      backgroundColor: palette.tooltipBg,
      borderColor: palette.tooltipBorder,
      borderWidth: 1,
      padding: [5, 9],
      textStyle: { color: palette.tooltipText, fontSize: 11, fontFamily: palette.fontFamily },
      extraCssText: 'border-radius:var(--qd-ctl-r,8px);',
      formatter: (params) => {
        const first = Array.isArray(params) ? params[0] : params
        const point = first ? list[first.dataIndex] : null

        return point ? `${point.ts}<br/>${kwhText(point.kwh)}` : ''
      },
    },
    xAxis: {
      type: 'category',
      data: list.map((point) => String(point.ts || '').slice(5)),
      boundaryGap: false,
      axisLine: { show: false },
      axisTick: { show: false },
      // 第六轮「图表极简」：与右栏其余图表同口径 —— 轴标签 10px、刻度只留必要的几格
      axisLabel: { fontSize: 10, color: palette.axisLabel, interval: Math.max(1, Math.ceil(list.length / 4) - 1) },
    },
    yAxis: {
      type: 'value',
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { show: false },
      // 网格线退到"最淡一档 + 虚线"（原来是实线，视觉上比数据本身还抢）
      splitNumber: 2,
      splitLine: { lineStyle: { color: palette.splitLine, width: 1, type: [3, 4] } },
    },
    series: [
      {
        name: t('qd.fac.energyLabel'),
        type: 'line',
        smooth: 0.24,
        symbol: 'none',
        lineStyle: { width: 1.6, color: palette.primary2 },
        areaStyle: { color: palette.areaFrom },
        emphasis: { focus: 'none' },
        data: list.map((point) => Number(point.kwh)),
      },
    ],
  })
})

defineExpose({ hasDetail, detailTitle })
</script>

<template>
  <div v-if="hasDetail" class="qd-fac-detail" data-role="qd-fac-detail-body" :data-device="detail?.device_code || ''">
    <!-- 资产唯一标识 · 设备数（两项都是真值：资产码来自接口，设备数来自类别卡） -->
    <p class="qd-fac-asset">
      <span class="qd-fac-asset-label">{{ t('qd.field.assetCode') }}</span>
      <b class="mono">{{ detail.asset_code || t('qd.common.na') }}</b>
      <span class="qd-fac-asset-sep" aria-hidden="true">·</span>
      <span class="qd-fac-asset-label">{{ t('qd.field.deviceCount') }}</span>
      <b class="mono">{{ typeCount === null ? t('qd.common.na') : typeCount }}</b>
    </p>

    <!-- 4 个 KPI 磁贴：亮 / 灭 / 亮灯率 / 故障（值 == 接口，颜色 == 接口给的 tone） -->
    <div class="qd-metric-grid">
      <div
        v-for="tile in tiles"
        :key="tile.key"
        class="qd-metric-tile"
        data-role="qd-facility-metric"
        :data-key="tile.key"
        :data-tone="tile.tone || 'muted'"
      >
        <b class="mono">{{ tileValue(tile) }}</b>
        <span>{{ t(`qd.metric.${tile.key}`) }}</span>
      </div>
    </div>

    <!-- 满灭次数统计（kWh） -->
    <div class="qd-fac-energy" data-role="qd-facility-energy" :data-date="energy?.date || ''">
      <span class="qd-fac-energy-head">
        <em>{{ t('qd.fac.energyLabel') }}</em>
        <b class="mono">{{ energy?.date || t('qd.common.na') }}</b>
      </span>
      <b class="mono qd-fac-energy-value">
        {{ energyValue }}<i v-if="energyUnit && !isMissing(energy?.value)">{{ energyUnit }}</i>
      </b>
    </div>

    <!-- 能耗序列：接口给了 series 才画（空数组不画） -->
    <EChart
      v-if="kwhSeries.length"
      class="qd-fac-kwh"
      :option="kwhOption"
      height="56px"
      :aria-label="t('qd.fac.energyLabel')"
    />
  </div>

  <p v-else class="qd-empty qd-fac-hint" data-role="qd-fac-detail-hint">{{ t('qd.fac.pickDevice') }}</p>
</template>

<style scoped>
/* 详情块的标题行由外层（右栏卡片头 / 弹框标题）提供，这里只排内容 */
.qd-fac-detail {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
</style>
