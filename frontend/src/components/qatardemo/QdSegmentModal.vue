<script setup>
/**
 * 居中弹框（`data-role="qd-modal"`）：**路段详情**。
 *
 * ★第九轮（用户要求「点击选中路段出来的弹窗内容还需要丰富一下，路段 LCMS 评分、成因分析雷达
 *   这些内容都可以加进去，然后把路段有的信息展示可以加的都加进去，然后布局展示得好看一些」）：
 *
 * 版式：**三列卡片网格 + 一条通栏**（左=概况/指标，中=LCMS 评分/趋势/预测，右=病种雷达/成因/方案，
 *   通栏=该段病害清单 + 现场照片）。卡片骨架统一用 `QdCard`，图表统一用 `EChart` 封装
 *   （函数式 option，配色来自 `chartPalette`，主题切换自动换色）；条形/表格/字段/严重度条等
 *   复用**全站既有类名**（`.qd-bars` / `.qd-table` / `.qd-fields` / `.qd-metrics` / `.qd-sev-list`），
 *   不新造一套视觉。
 *
 * 数据口径（**红线**：前端不推算任何业务数值，只做"读字段 + 放位置"）：
 *   · 段信息 / 评定 / 分项分数 / 病害密度 / 主要病害占比 / IRI·RUT / 严重度分布 / 病害清单 / 轨迹帧
 *     —— 全部来自 `/qa/segment-detail`（后端 `qa_store.segment_detail()` 的返回值，
 *     `segment` / `quality_latest` / `score` / `severity_dist` / `defects` / `track_frames`）；
 *   · 近 12 个月趋势 —— `/qa/segment-trend?months=12`（弹框专属那份 `st.segmentModalDraft.trend`）；
 *   · 未来 3 年衰减 —— `/qa/predict?limit=1`（情景 `st.ui.segScenario`，切情景只写这个字段）；
 *   · LCMS 病种雷达 —— `/qa/lcms-radar?road_name=`（路级口径：该路各病种占比 0~1）；
 *   · 路段 LCMS 评分横向条形图 —— `/qa/road-list` 的 8 条路 `score_lcms`（与右栏同一份 `roadLcmsBars`）；
 *   · **成因分析 / 置信度 / 三型方案是「病害级」数据**（`/qa/defect-detail`）：分析对象 = 该段
 *     **未修复的第一条病害**（接口已按未修复优先排序），卡片副标题与标题都会写出这一点，
 *     绝不冒充路段级；该段零病害时给明确空态。
 *
 * 轮播口径（历史硬性要求，未改）：
 *   · **默认不播放**（`st.carousel.playing === false`），点「播放」才自动切帧；Esc 关闭、←/→ 切帧；
 *   · 帧序按钮 `data-role="qd-carousel-frame"` + `data-seq`；点图放大走 `el-image` 预览（可整段翻页）。
 *
 * 交互锚点（既有脚本依赖，**不许改**）：根节点 `data-role="qd-modal"`、右上角 ✕、背景点击关闭、
 *   `data-role="qd-carousel-*"`、`data-role="qd-seg-defect-row"`（新增，供弹窗内病害行联动定位）。
 */
import { computed, onBeforeUnmount, onMounted } from 'vue'

import { chartMotion, withAlpha } from '../charts/chartPalette'
import EChart from '../charts/EChart.vue'
import QdCard from './QdCard.vue'
import QdLcmsChart from './QdLcmsChart.vue'
import { fmtNum, fmtTime } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const detail = computed(() => demo.segmentModalDetail.value)
const segment = computed(() => demo.segmentModalSegment.value)
const quality = computed(() => demo.segmentModalQuality.value)
const score = computed(() => demo.segmentModalScore.value)
const defects = computed(() => demo.segmentModalDefects.value)
const severity = computed(() => demo.segmentModalSeverity.value)
const frames = computed(() => demo.trackFrames.value)
const frame = computed(() => demo.carouselFrame.value)

const pending = computed(() => st.segmentModalDraft.pending)

/** 该路 8 条路的 LCMS 评分横向条形图（口径固定 `score_lcms`，不跟随顶栏「上色口径」） */
const lcmsBars = computed(() => demo.roadLcmsBars.value)

// ---- 关键指标（6 格）：全部取接口真值，取不到 →「—」----
const metrics = computed(() => [
  { key: 'pci', label: 'PCI', value: quality.value?.pci },
  { key: 'pqi', label: 'PQI', value: quality.value?.pqi },
  { key: 'rqi', label: 'RQI', value: quality.value?.rqi },
  { key: 'lcms', label: t('qd.seg.kpi.lcms'), value: score.value?.score_lcms },
  { key: 'final', label: t('qd.seg.kpi.final'), value: score.value?.score_final },
  { key: 'defect', label: t('qd.seg.kpi.defects'), value: score.value?.defect_count, raw: true },
])

/** 概况字段（只列接口真的给了的字段；取不到显示「—」） */
const overviewRows = computed(() => {
  const s = segment.value

  if (!s) return []

  return [
    { key: 'stake', label: t('qd.seg.stakeRange'), value: `${s.stake_start} ~ ${s.stake_end}`, mono: true },
    { key: 'length', label: t('qd.seg.length'), value: s.length_m == null ? '' : `${fmtNum(s.length_m)} ${t('qd.unit.m')}`, mono: true },
    { key: 'width', label: t('qd.seg.width'), value: s.width_m == null ? '' : `${fmtNum(s.width_m)} ${t('qd.unit.m')}`, mono: true },
    { key: 'lanes', label: t('qd.seg.lanes'), value: s.lanes == null ? '' : String(s.lanes), mono: true },
    { key: 'highway', label: t('qd.seg.highway'), value: s.highway || '' },
    { key: 'iri', label: 'IRI', value: s.iri == null ? '' : fmtNum(s.iri), mono: true },
    { key: 'rut', label: 'RUT', value: s.rut == null ? '' : fmtNum(s.rut), mono: true },
    { key: 'survey', label: t('qd.seg.surveyDate'), value: s.survey_date || '', mono: true },
    { key: 'grade', label: t('qd.seg.grade'), value: demo.segmentModalGrade.value || t('qd.common.na') },
    { key: 'org', label: t('qd.seg.org'), value: s.org_name || '' },
    { key: 'density', label: t('qd.seg.density'), value: score.value?.defect_density == null ? '' : fmtNum(score.value.defect_density, 3), mono: true },
    {
      key: 'main',
      label: t('qd.seg.mainDisease'),
      value: s.main_disease_name
        ? `${s.main_disease_name}${s.main_disease_share == null ? '' : ` · ${t('qd.seg.share', { p: `${(Number(s.main_disease_share) * 100).toFixed(1)}%` })}`}`
        : '',
    },
  ].map((row) => ({ ...row, value: row.value === '' ? t('qd.common.na') : row.value }))
})

// ---- 图表 option（一律函数式，拿到当前主题色板）----
const tooltipStyle = (palette) => ({
  backgroundColor: palette.tooltipBg,
  borderColor: palette.tooltipBorder,
  borderWidth: 1,
  padding: [5, 9],
  textStyle: { color: palette.tooltipText, fontSize: 11, fontFamily: palette.fontFamily },
  extraCssText: 'border-radius:var(--qd-ctl-r,8px);',
})

/**
 * 近 12 个月趋势：左轴画**病害数**（面积线），右轴画**降雨**（虚线）。
 * 为什么不全画在一条轴上：五个序列的量纲差两个数量级（条数 / ℃ / mm / vpd），叠一条轴会失真；
 * 但**气温与交通量**仍是真值、仍要能看到 —— 所以放进 tooltip（按月份列出全部序列的原始值）。
 */
const trendOption = computed(() => {
  const raw = demo.segmentModalTrend.value

  return (palette) => {
    const defect = raw?.series?.find((s) => s.key === 'defect') || null
    const rain = raw?.series?.find((s) => s.key === 'rain') || null

    if (!raw?.axis?.length || !defect) {
      return { ...chartMotion(), series: [] }
    }

    return {
      ...chartMotion(),
      grid: { left: 0, right: 0, top: 10, bottom: 0, containLabel: true },
      legend: { show: false },
      tooltip: {
        trigger: 'axis',
        confine: true,
        ...tooltipStyle(palette),
        formatter: (params) => {
          const index = params?.[0]?.dataIndex ?? 0
          const lines = [`<b>${raw.axis[index] || ''}</b>`]

          for (const item of raw.series) {
            const value = item.values?.[index]

            if (value === undefined || value === null || Number.isNaN(value)) continue

            lines.push(`${item.label} ${fmtNum(value)}${item.unit || ''}`)
          }

          return lines.join('<br/>')
        },
      },
      xAxis: {
        type: 'category',
        data: raw.axis,
        boundaryGap: false,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { fontSize: 9.5, color: palette.axisLabel, interval: Math.max(0, Math.floor(raw.axis.length / 6) - 1) },
      },
      yAxis: [
        {
          type: 'value',
          axisLine: { show: false },
          axisTick: { show: false },
          splitNumber: 2,
          axisLabel: { fontSize: 9.5, color: palette.axisLabel },
          splitLine: { lineStyle: { color: palette.splitLine, type: [3, 4], width: 1 } },
        },
        {
          type: 'value',
          axisLine: { show: false },
          axisTick: { show: false },
          splitNumber: 2,
          axisLabel: { fontSize: 9.5, color: palette.axisLabel },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: defect.label,
          type: 'line',
          smooth: true,
          symbolSize: 3,
          lineStyle: { width: 1.6, color: palette.primary },
          itemStyle: { color: palette.primary },
          areaStyle: { color: withAlpha(palette.primary, 0.16) },
          data: defect.values,
        },
        rain && {
          name: rain.label,
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          symbolSize: 0,
          lineStyle: { width: 1.2, type: [4, 3], color: palette.primary2 },
          itemStyle: { color: palette.primary2 },
          data: rain.values,
        },
      ].filter(Boolean),
    }
  }
})

/** 未来 3 年衰减：所选情景 PCI/PQI + 对照线（虚线），情景由 `pickSegmentScenario` 切换 */
const decayOption = computed(() => {
  const raw = demo.segmentModalDecay.value

  return (palette) => {
    if (!raw?.lines?.length) {
      return { ...chartMotion(), series: [] }
    }

    return {
      ...chartMotion(),
      grid: { left: 0, right: 0, top: 8, bottom: 0, containLabel: true },
      legend: { show: false },
      tooltip: { trigger: 'axis', confine: true, ...tooltipStyle(palette) },
      xAxis: {
        type: 'category',
        data: raw.months,
        boundaryGap: false,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { fontSize: 9.5, color: palette.axisLabel, formatter: (v, i) => (i % 6 === 0 ? v : '') },
      },
      yAxis: {
        type: 'value',
        min: 0,
        max: 100,
        axisLine: { show: false },
        axisTick: { show: false },
        splitNumber: 2,
        axisLabel: { fontSize: 9.5, color: palette.axisLabel },
        splitLine: { lineStyle: { color: palette.splitLine, type: [3, 4], width: 1 } },
      },
      series: raw.lines.map((line, index) => ({
        name: line.label,
        type: 'line',
        smooth: true,
        symbolSize: 0,
        lineStyle: {
          width: index === 0 ? 1.7 : 1.2,
          type: line.dashed ? [4, 3] : 'solid',
          color: index === 0 ? palette.primary : (index === 1 ? palette.primary2 : palette.textSecondary),
        },
        itemStyle: { color: index === 0 ? palette.primary : (index === 1 ? palette.primary2 : palette.textSecondary) },
        data: line.values,
      })),
    }
  }
})

/** LCMS 病种雷达（6 轴，值 = 该路各病种占比 0~1，接口原值不归一） */
const lcmsRadarOption = computed(() => {
  const axes = demo.segmentModalRadarAxes.value

  return (palette) => {
    if (axes.length < 3) return { ...chartMotion(), series: [] }

    return {
      ...chartMotion(),
      tooltip: {
        trigger: 'item',
        confine: true,
        ...tooltipStyle(palette),
        formatter: () => axes.map((a) => `${a.name} ${(a.value * 100).toFixed(2)}% · ${a.count}`).join('<br/>'),
      },
      radar: {
        indicator: axes.map((a) => ({ name: a.name, max: 1 })),
        shape: 'polygon',
        splitNumber: 4,
        radius: '62%',
        center: ['50%', '52%'],
        axisName: { fontSize: 9.5, color: palette.axisLabel },
        axisLine: { lineStyle: { color: palette.splitLine, width: 1 } },
        splitLine: { lineStyle: { color: palette.splitLine, width: 1 } },
        splitArea: { show: false },
      },
      series: [
        {
          type: 'radar',
          symbol: 'circle',
          symbolSize: 3.4,
          lineStyle: { width: 1.5, color: palette.primary2 },
          itemStyle: { color: palette.primary2 },
          areaStyle: { color: withAlpha(palette.primary2, 0.2) },
          emphasis: { focus: 'none' },
          data: [{ value: axes.map((a) => a.value), name: demo.segmentModalRadar.value?.road_name || '' }],
        },
      ],
    }
  }
})

/** 成因分析雷达（病害级：`/qa/defect-detail.radar`，值 0~1） */
const causeOption = computed(() => {
  const axes = demo.segmentModalCauseAxes.value

  return (palette) => {
    if (axes.length < 3) return { ...chartMotion(), series: [] }

    return {
      ...chartMotion(),
      tooltip: {
        trigger: 'item',
        confine: true,
        ...tooltipStyle(palette),
        formatter: () => axes.map((a) => `${a.label} ${(a.value * 100).toFixed(0)}%`).join('<br/>'),
      },
      radar: {
        indicator: axes.map((a) => ({ name: a.label, max: 1 })),
        shape: 'polygon',
        splitNumber: 4,
        radius: '62%',
        center: ['50%', '52%'],
        axisName: { fontSize: 9.5, color: palette.axisLabel },
        axisLine: { lineStyle: { color: palette.splitLine, width: 1 } },
        splitLine: { lineStyle: { color: palette.splitLine, width: 1 } },
        splitArea: { show: false },
      },
      series: [
        {
          type: 'radar',
          symbol: 'circle',
          symbolSize: 3.4,
          lineStyle: { width: 1.5, color: palette.primary },
          itemStyle: { color: palette.primary },
          areaStyle: { color: withAlpha(palette.primary, 0.2) },
          emphasis: { focus: 'none' },
          data: [{ value: axes.map((a) => a.value) }],
        },
      ],
    }
  }
})

/** 置信度条（病害级）：宽度按 `value`（0~1） */
const barWidth = (value) => `${Math.max(2, Math.min(100, (Number(value) || 0) * 100)).toFixed(1)}%`

/** 弹框内点病害行 → 打开该病害详情（与左栏同一入口，保持"点选 → 闪烁 + 联动"口径） */
const pickDefect = (row) => demo.openDefectModal(row.risk_id)

/**
 * 未来 3 年衰减的情景 chips（与右栏那份共用同一套情景 code，但**只写弹框自己的** `st.ui.segScenario`，
 * 不动右栏 `st.decayScenario`）。
 */
const SCENARIOS = ['no_repair', 'economic', 'performance', 'longterm']

// ---- 轨迹照片（口径与既有实现一致：整段帧给预览层，点图放大后能翻页）----
const frameKind = (kind) => (kind === 'defect_photo' ? t('qd.frame.defect_photo') : t('qd.frame.other'))
const frameUrls = computed(() => frames.value.map((f) => f.image_url).filter(Boolean))
const frameIndex = computed(() => {
  const idx = frames.value.findIndex((f) => f.image_url && f.image_url === frame.value?.image_url)

  return idx < 0 ? 0 : idx
})
/** 轨迹帧来源：本段 / 同路最近（后端 `track_scope`） */
const trackScope = computed(() => {
  const scope = detail.value?.track_scope

  if (scope === 'segment') return t('qd.seg.photos.scope.segment')
  if (scope === 'nearest_on_road') return t('qd.seg.photos.scope.road')

  return ''
})

const onKey = (event) => {
  if (event.key === 'Escape') {
    // `el-image` 预览层开着时，Esc 先关预览（否则会把弹框一起关掉）
    if (document.querySelector('.el-image-viewer__wrapper')) return

    demo.closeModal()

    return
  }

  if (event.key === 'ArrowLeft') {
    event.preventDefault()
    demo.stepCarousel(-1)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    demo.stepCarousel(1)
  }
}

onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <div class="qd-backdrop" @click.self="demo.closeModal()">
    <div class="qd-modal qd-modal-segment" data-role="qd-modal">
      <header class="qd-modal-head">
        <div>
          <h2>{{ t('qd.modal.segment.title') }}</h2>
          <p class="qd-modal-sub">
            {{ segment?.road_name || t('qd.common.na') }}
            <template v-if="segment"> · {{ segment.stake_start }}~{{ segment.stake_end }}</template>
            <template v-if="segment"> · {{ fmtNum(segment.length_m) }} {{ t('qd.unit.m') }}</template>
            <template v-if="demo.segmentModalGrade.value"> · {{ demo.segmentModalGrade.value }}</template>
          </p>
        </div>
        <button type="button" class="qd-icon-btn" :aria-label="t('qd.modal.close')" @click="demo.closeModal()">✕</button>
      </header>

      <div class="qd-modal-body qd-segm-body">
        <!-- ============ 左列：路段概况 + 关键指标 ============ -->
        <div class="qd-segm-col">
          <QdCard card-role="qd-panel-seg-overview" :title="t('qd.seg.overview')">
            <template #sub>{{ score ? t('qd.seg.defectList.sub', { total: detail?.defect_total ?? 0, pending: detail?.unrepaired_count ?? 0 }) : t('qd.common.na') }}</template>
            <dl v-if="overviewRows.length" class="qd-fields" data-role="qd-seg-overview">
              <div v-for="row in overviewRows" :key="row.key">
                <dt>{{ row.label }}</dt>
                <dd :class="{ mono: row.mono }">{{ row.value }}</dd>
              </div>
            </dl>
            <p v-else class="qd-empty">{{ pending ? t('qd.common.loading') : t('qd.common.empty') }}</p>
          </QdCard>

          <QdCard card-role="qd-panel-seg-kpi" :title="t('qd.seg.metrics')">
            <template #sub>{{ quality?.assess_date || t('qd.common.na') }}</template>
            <ul class="qd-kpi-grid" data-role="qd-seg-kpi">
              <li v-for="item in metrics" :key="item.key" :data-kpi="item.key">
                <em>{{ item.label }}</em>
                <b class="mono">{{ item.value === null || item.value === undefined ? t('qd.common.na') : (item.raw ? item.value : fmtNum(item.value)) }}</b>
              </li>
            </ul>
          </QdCard>

          <QdCard card-role="qd-panel-seg-severity" :title="t('qd.seg.severity')">
            <template #sub>{{ t('qd.seg.defectList.sub', { total: detail?.defect_total ?? 0, pending: detail?.unrepaired_count ?? 0 }) }}</template>
            <ul class="qd-sev-list" data-role="qd-seg-severity">
              <li v-for="row in severity" :key="row.code">
                <i class="qd-sev-dot" :style="{ background: row.color }" />
                <span>{{ row.label }}</span>
                <em>{{ row.count }}</em>
              </li>
            </ul>
          </QdCard>
        </div>

        <!-- ============ 中列：LCMS 评分 / 趋势 / 衰减预测 ============ -->
        <div class="qd-segm-col">
          <!-- ★ 用户点名要的「路段 LCMS 评分」：口径固定 score_lcms（不跟随顶栏上色口径） -->
          <QdCard card-role="qd-panel-seg-lcms" body="chart" head-row :title="t('qd.lcms.title')">
            <template #sub>{{ t('qd.lcms.sub', { n: lcmsBars.length, w: demo.roadLcmsWarnCount.value }) }}</template>
            <QdLcmsChart
              :data="lcmsBars"
              fixed-basis="lcms"
              role="qd-seg-lcms-bar"
              height="150px"
            />
          </QdCard>

          <QdCard card-role="qd-panel-seg-trend" body="chart" :title="t('qd.seg.trend.title')">
            <template #sub>{{ demo.segmentModalTrend.value?.axis?.length || 0 }}</template>
            <EChart
              v-if="demo.segmentModalTrend.value?.axis?.length"
              :option="trendOption"
              height="122px"
              :aria-label="t('qd.seg.trend.title')"
            />
            <p v-else class="qd-empty">{{ pending ? t('qd.common.loading') : t('qd.common.empty') }}</p>
          </QdCard>

          <QdCard card-role="qd-panel-seg-decay" body="chart" :title="t('qd.seg.predict.title')">
            <template #sub>
              {{ demo.segmentModalDecay.value
                ? t('qd.seg.predict.sub', { now: fmtNum(demo.segmentModalDecay.value.pci_now), at36: fmtNum(demo.segmentModalDecay.value.pci_at_36) })
                : t('qd.common.na') }}
            </template>
            <template #head>
              <span class="qd-segm-chips" role="group" data-role="qd-seg-scenario">
                <button
                  v-for="code in SCENARIOS"
                  :key="code"
                  type="button"
                  class="qd-chip"
                  :class="{ 'is-active': st.ui.segScenario === code }"
                  :data-scenario="code"
                  @click="demo.pickSegmentScenario(code)"
                >{{ t(`qd.curve.${code}`) }}</button>
              </span>
            </template>
            <EChart
              v-if="demo.segmentModalDecay.value?.lines?.length"
              :option="decayOption"
              height="118px"
              :aria-label="t('qd.seg.predict.title')"
            />
            <p v-else class="qd-empty">{{ pending ? t('qd.common.loading') : t('qd.common.empty') }}</p>
          </QdCard>
        </div>

        <!-- ============ 右列：病种雷达 / 成因（病害级） / 三型方案 ============ -->
        <div class="qd-segm-col">
          <QdCard card-role="qd-panel-seg-radar" body="chart" :title="t('qd.panel.lcmsRadar.title')">
            <template #sub>{{ t('qd.panel.lcmsRadar.sub', { score: fmtNum(demo.segmentModalRadar.value?.lcms_score), n: demo.segmentModalRadarAxes.value.length }) }}</template>
            <EChart
              v-if="demo.segmentModalRadarAxes.value.length >= 3"
              :option="lcmsRadarOption"
              height="150px"
              :aria-label="t('qd.panel.lcmsRadar.title')"
            />
            <p v-else class="qd-empty">{{ pending ? t('qd.common.loading') : t('qd.common.empty') }}</p>
          </QdCard>

          <!-- ★ 病害级：副标题点明分析对象 -->
          <QdCard card-role="qd-panel-seg-cause" :title="t('qd.seg.cause.title')">
            <template #sub>
              {{ demo.segmentModalAnalysisDefect.value
                ? t('qd.seg.cause.targetFull', {
                  id: demo.segmentModalAnalysisDefect.value.risk_id,
                  disease: demo.segmentModalAnalysisDefect.value.disease_name || t('qd.common.na'),
                  stake: demo.segmentModalAnalysisDefect.value.stake || t('qd.common.na'),
                })
                : t('qd.seg.cause.empty') }}
            </template>
            <div v-if="demo.segmentModalCauseAxes.value.length >= 3" class="qd-segm-cause" data-role="qd-seg-cause">
              <EChart
                :option="causeOption"
                height="126px"
                :aria-label="t('qd.seg.cause.title')"
              />
              <ul v-if="demo.segmentModalConfidence.value.length" class="qd-bars" data-role="qd-seg-confidence">
                <li v-for="bar in demo.segmentModalConfidence.value" :key="bar.key" class="qd-bar-row">
                  <span class="qd-bar-label">{{ bar.label }}</span>
                  <span class="qd-bar-track"><i :style="{ width: barWidth(bar.value) }" /></span>
                  <span class="qd-bar-value">{{ (Number(bar.value) * 100).toFixed(0) }}%</span>
                </li>
              </ul>
              <p v-if="demo.segmentModalCauseText.value" class="qd-segm-cause-text">{{ demo.segmentModalCauseText.value }}</p>
            </div>
            <p v-else class="qd-empty">{{ pending ? t('qd.common.loading') : t('qd.seg.cause.empty') }}</p>
          </QdCard>

          <QdCard card-role="qd-panel-seg-plans" :title="t('qd.seg.plans.title')">
            <template #sub>{{ demo.segmentModalAnalysisDefect.value?.risk_id || t('qd.common.na') }}</template>
            <ul v-if="demo.segmentModalPlans.value.length" class="qd-segm-plans" data-role="qd-seg-plans">
              <li
                v-for="slot in demo.segmentModalPlans.value"
                :key="slot.code"
                :data-plan="slot.code"
                :class="{ 'is-empty': !slot.plan }"
              >
                <h5>{{ slot.label }}</h5>
                <p v-if="slot.plan">
                  <span><em>{{ t('qd.plan.amount') }}</em><b class="mono">{{ slot.amount == null ? t('qd.plan.noAmount') : `${fmtNum(slot.amount)} QAR` }}</b></span>
                  <span><em>{{ t('qd.plan.unitCost') }}</em><b class="mono">{{ slot.unit_cost == null ? t('qd.common.na') : fmtNum(slot.unit_cost) }}</b></span>
                  <span><em>{{ t('qd.plan.durability') }}</em><b class="mono">{{ slot.durability_years == null ? t('qd.common.na') : `${fmtNum(slot.durability_years)} ${t('qd.plan.years')}` }}</b></span>
                  <span><em>{{ t('qd.plan.pciGain') }}</em><b class="mono">{{ slot.pci_gain == null ? t('qd.common.na') : fmtNum(slot.pci_gain) }}</b></span>
                </p>
                <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
              </li>
            </ul>
            <p v-else class="qd-empty">{{ pending ? t('qd.common.loading') : t('qd.common.empty') }}</p>
          </QdCard>
        </div>

        <!-- ============ 通栏：该段病害清单 + 现场照片 ============ -->
        <div class="qd-segm-wide">
          <QdCard card-role="qd-panel-seg-defects" body="table" :title="t('qd.seg.defectList.title')">
            <template #sub>{{ t('qd.seg.defectList.sub', { total: detail?.defect_total ?? 0, pending: detail?.unrepaired_count ?? 0 }) }}</template>
            <table v-if="defects.length" class="qd-table">
              <thead>
                <tr>
                  <th>{{ t('qd.seg.col.type') }}</th>
                  <th>{{ t('qd.seg.col.severity') }}</th>
                  <th>{{ t('qd.seg.col.stake') }}</th>
                  <th>{{ t('qd.seg.col.status') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in defects"
                  :key="row.risk_id"
                  class="qd-segm-defect-row"
                  data-role="qd-seg-defect-row"
                  :data-risk-id="row.risk_id"
                  @click="pickDefect(row)"
                >
                  <td>{{ row.disease_name || t('qd.common.na') }}</td>
                  <td>{{ row.severity_name || t('qd.common.na') }}</td>
                  <td class="mono">{{ row.stake || t('qd.common.na') }}</td>
                  <td>{{ row.status_name || t('qd.common.na') }}</td>
                </tr>
              </tbody>
            </table>
            <p v-else class="qd-empty">{{ pending ? t('qd.common.loading') : t('qd.seg.defectList.empty') }}</p>
          </QdCard>

          <QdCard card-role="qd-panel-seg-photos" :title="t('qd.seg.track')">
            <template #sub>{{ trackScope }}<template v-if="frames.length"> · {{ t('qd.seg.photos.sub', { n: frames.length }) }}</template></template>
            <div class="qd-segm-photos">
              <div class="qd-carousel-stage" data-role="qd-seg-photo-stage">
                <el-image
                  v-if="frame?.image_url"
                  class="qd-carousel-img"
                  :src="frame.image_url"
                  :alt="t('qd.carousel.frame', { i: st.carousel.seq, n: frames.length })"
                  :preview-src-list="frameUrls"
                  :initial-index="frameIndex"
                  :preview-teleported="true"
                  :hide-on-click-modal="true"
                  fit="cover"
                  data-role="qd-carousel-image"
                />
                <p v-else class="qd-empty">{{ t('qd.carousel.empty') }}</p>
              </div>

              <div class="qd-segm-photo-side">
                <p class="qd-carousel-caption">
                  <template v-if="frame">
                    {{ t('qd.carousel.caption', { stake: frame.stake, kind: frameKind(frame.frame_kind), time: fmtTime(frame.captured_at) }) }}
                  </template>
                  <template v-else>{{ t('qd.common.na') }}</template>
                </p>

                <div class="qd-carousel-bar">
                  <button
                    type="button"
                    class="qd-icon-btn"
                    data-role="qd-carousel-prev"
                    :aria-label="t('qd.carousel.prev')"
                    :disabled="!frames.length"
                    @click="demo.stepCarousel(-1)"
                  >‹</button>
                  <button
                    type="button"
                    class="qd-play-btn"
                    data-role="qd-carousel-play"
                    :aria-pressed="st.carousel.playing ? 'true' : 'false'"
                    :disabled="!frames.length"
                    @click="demo.toggleCarousel()"
                  >{{ st.carousel.playing ? t('qd.carousel.pause') : t('qd.carousel.play') }}</button>
                  <button
                    type="button"
                    class="qd-icon-btn"
                    data-role="qd-carousel-next"
                    :aria-label="t('qd.carousel.next')"
                    :disabled="!frames.length"
                    @click="demo.stepCarousel(1)"
                  >›</button>
                  <span v-if="frames.length" class="qd-carousel-state">
                    {{ st.carousel.playing
                      ? t('qd.carousel.playing', { i: st.carousel.seq, n: frames.length })
                      : t('qd.carousel.frame', { i: st.carousel.seq, n: frames.length }) }}
                  </span>
                </div>

                <div class="qd-frames">
                  <button
                    v-for="item in frames"
                    :key="item.seq"
                    type="button"
                    class="qd-frame-chip"
                    :class="{ 'is-active': item.seq === st.carousel.seq }"
                    data-role="qd-carousel-frame"
                    :data-seq="item.seq"
                    @click="st.carousel.seq = item.seq"
                  >{{ item.seq }}</button>
                </div>
              </div>
            </div>
          </QdCard>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* ==========================================================================
   版式（第九轮）：**三列卡片网格 + 一条通栏**。
   · 列宽 0.86 / 1.06 / 1.0：左列是字段（窄）、中列是两张折线（较宽）、右列是雷达/方案；
   · 通栏两卡（病害清单 + 现场照片）各占一半宽度：清单行多、照片要宽，两边都够用；
   · 内容比旧版多一个数量级 ⇒ **这里允许弹框体内滚动**（`.qd-modal-body` 全局是 overflow:hidden，
     旧版"内容放不下就被裁掉"的坑就出在这儿）。滚动条样式沿用全站统一口径（见 QatarDemoHud 的
     `::-webkit-scrollbar` 规则，这里是 `.qd-modal-body` 的滚动条覆盖）。
   ========================================================================== */
/* ⚠️ 选择器权重必须写成 `.qd-modal-body.qd-segm-body`（两个类）：
   全站样式里有 `.qd-modal-segment .qd-modal-body { grid-template-columns: 1.02fr 1fr }`（两列），
   与只写 `.qd-segm-body` 的 scoped 规则**同权重**；同权重时后加载的全局样式会赢，
   我这条三列就会被压回两列（实测：bodyScroll 一直是"两列堆叠"的高度）。加一个类权重高一级。 */
.qd-modal-body.qd-segm-body {
  grid-template-columns: minmax(0, 0.86fr) minmax(0, 1.06fr) minmax(0, 1fr);
  gap: 10px 12px;
  max-height: calc(100vh - 96px);
  overflow-y: auto;
  overscroll-behavior: contain;
}
.qd-segm-col {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.qd-segm-wide {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 10px 12px;
  min-width: 0;
}

/* 概况字段：沿用全局 `.qd-fields` 的 2 列（`dd` 右对齐 + 省略号）；
   这里只把"值可能很长"的两项（管理单位 / 主要病害）撑满整行，避免被截断。 */
.qd-segm-body .qd-fields > div { min-width: 0; }

/* 关键指标 6 格：等宽两列三行，数字用等宽字体 */
.qd-kpi-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.qd-kpi-grid > li {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 5px 7px;
  border: 1px solid var(--qd-ctl-bd);
  border-radius: var(--qd-ctl-r);
  background: var(--qd-sfc-2);
}
.qd-kpi-grid em { font-style: normal; font-size: 9.5px; color: var(--qd-sub); }
.qd-kpi-grid b { font-size: 13px; font-weight: 700; color: var(--qd-ink); }

/* 情景 chips（未来 3 年衰减）：与面板里其它 chip 同一套令牌，卡头右侧一行放得下 */
.qd-segm-chips { display: inline-flex; gap: 3px; }
.qd-segm-chips .qd-chip { padding: 1px 6px; font-size: 10px; line-height: 1.6; }

/* 成因分析：雷达 + 置信度条并排（雷达固定 132px，右侧条自适应） */
.qd-segm-cause {
  display: grid;
  grid-template-columns: minmax(0, 132px) minmax(0, 1fr);
  gap: 6px 8px;
  align-items: start;
}
.qd-segm-cause-text {
  grid-column: 1 / -1;
  margin: 0;
  font-size: 10.5px;
  line-height: 1.5;
  color: var(--qd-sub);
  /* 结论文本可能很长：限 3 行，超出省略，保持卡片高度可控 */
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

/* 三型方案：三张小卡并排 */
.qd-segm-plans {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.qd-segm-plans > li {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 5px 7px;
  border: 1px solid var(--qd-ctl-bd);
  border-radius: var(--qd-ctl-r);
  background: var(--qd-sfc-2);
}
.qd-segm-plans > li.is-empty { opacity: 0.65; }
.qd-segm-plans h5 { margin: 0; font-size: 10.5px; font-weight: 700; color: var(--qd-ink); }
.qd-segm-plans p { display: flex; flex-direction: column; gap: 1px; margin: 0; }
.qd-segm-plans span { display: flex; justify-content: space-between; gap: 6px; font-size: 10px; }
.qd-segm-plans em { font-style: normal; color: var(--qd-sub); }
.qd-segm-plans b { font-weight: 700; color: var(--qd-ink); }

/* 病害清单行：整行可点（与左栏列表同一交互），hover 给一点反馈 */
.qd-segm-defect-row { cursor: pointer; }
.qd-segm-defect-row:hover td { background: var(--qd-ctl-hover-bg); }

/* 现场照片：左图右控制（比旧版上下排更省纵向空间）。
   照片舞台压到 180px（全站默认 240px）：弹窗内容比旧版多一个数量级，底部通栏让出 60px
   就能在 1600×900 下不出现内层滚动；点图放大（`el-image` 预览）仍是全屏大图，不影响看细节。 */
.qd-segm-photos {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 190px);
  gap: 8px;
  align-items: start;
}
.qd-segm-photos .qd-carousel-stage { height: 180px; }
.qd-segm-photo-side { display: flex; flex-direction: column; gap: 6px; min-width: 0; }

/* 窄屏（≤1180）才退回两列：大屏（1290 / 1440 / 1600 / 1920）都保持三列 ——
   否则在 1440 附近会把右列（病种雷达/成因/方案）挤到下面，用户必须先滚动才看得到。
   阈值取 1180 而不是 1440：1290×720 与 1600×900 是演示的两种验收分辨率，两档都必须是三列。 */
@media (max-width: 1180px) {
  .qd-modal-body.qd-segm-body { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
  .qd-segm-wide { grid-template-columns: minmax(0, 1fr); }
}
</style>
