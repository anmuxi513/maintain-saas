<script setup>
/**
 * 右列（病害视角）· 成因分析卡（真实数据）。
 *
 * 数据源：
 *   · 先 GET  /api/v1/cause/result?tenant_code=qa-demo&segment_id=..（已有结果，秒回）
 *   · 没有再 POST /api/v1/cause/analyze（真实 LLM 归因，约 19s；结果落库）
 *   两张图**复用现成组件** CauseRadar.vue / CauseConfidenceBars.vue ——
 *   本项目对它们的改造只有「新增可选 props（尺寸/配色）」，
 *   默认值保持与原版一致，CauseView.vue 的既有用法不受影响。
 *
 * ★ 口径（需求里要求点明，且卡片标题必须显示当前是哪一种）：
 *   · 大屏已选中**单条病害** → 传 risk_id，走**单点口径**：分析单元 = 该条病害 + 其所属桩号区段（上下文），
 *     后端落库 id 形如 `道路|桩号|risk:<risk_id>`；
 *   · 只选中**路段**（未选中病害）→ 仍走**区段口径**：分析单元 = 道路 | 桩号区段。
 *   两种口径共用同一套内核与补充包，卡头的副标题即当前口径文案。
 */
import { computed } from 'vue'

import CauseConfidenceBars from '../CauseConfidenceBars.vue'
import CauseRadar from '../CauseRadar.vue'
import HudCard from './HudCard.vue'
import HudState from './HudState.vue'
import { t } from './i18n'
import { useCockpit } from './useCockpit'

const props = defineProps({
  collapsed: { type: Boolean, default: false },
})

const emit = defineEmits(['update:collapsed'])

const { state } = useCockpit()

const collapsedProxy = computed({
  get: () => props.collapsed,
  set: (value) => emit('update:collapsed', value),
})

const payload = computed(() => state.cause?.data?.payload || null)
const visualization = computed(() => payload.value?.visualization || null)
const radar = computed(() => visualization.value?.radar || null)
const bars = computed(() => visualization.value?.confidence_bars || null)

const topHypotheses = computed(() => (payload.value?.cause_hypotheses || []).slice(0, 3))

const areaText = computed(() => {
  const id = state.cause?.data?.segment_id

  return id || state.segmentId || ''
})

/**
 * 当前口径：优先看本次取数带回来的 riskId（前端发起时就知道），
 * 取已有结果时看后端注入的 payload.analysis_unit.mode（口径以服务端为准）。
 */
const unitMode = computed(() => {
  if (state.cause?.riskId) return 'risk'

  return payload.value?.analysis_unit?.mode === 'risk' ? 'risk' : 'segment'
})

/** 卡头副标题 = 当前口径（标题不变，只换副标题文案，不涉及任何样式改动） */
const unitText = computed(() => t(
  unitMode.value === 'risk' ? 'card.cause.unitRisk' : 'card.cause.unitSegment',
  {area: areaText.value}
))

/**
 * 说明文字已按要求移除：原先卡片底部的「分析单元 = 道路 | 桩号区段 …地区画像…引擎…数据源…」
 * 这段口径说明**不再展示**（只展示结果数据）。取数逻辑与标题**未改动**。
 */

/** 卡头关键数值：首位成因的置信度（后端 payload 原值；未分析时显示「—」，卡头结构保持一致） */
const topConfidence = computed(() => {
  const value = topHypotheses.value[0]?.confidence

  return value === null || value === undefined ? t('common.notAvailable') : value
})

/** 浮层卡片专用的浅色配色（后台页面仍走组件默认色，不受影响） */
const radarColors = {
  stroke: '#a32d2d',
  fill: 'rgba(163, 45, 45, 0.14)',
  gridColor: '#e2e8f0',
  spokeColor: '#eef2f7',
  labelColor: '#475569',
}

const barsPalette = {
  text: '#0f2447',
  muted: '#5b7290',
  border: '#cbd5e1',
  tagBg: 'rgba(30, 64, 175, 0.07)',
  tagText: '#334155',
}

/** 置信度条形图尾部的「已排除 / 无法判断」文案走词条（组件两个新 prop 可选，默认仍是原中文） */
const barsLabels = computed(() => ({
  excluded: t('card.cause.excluded'),
  indeterminate: t('card.cause.indeterminate'),
}))
</script>

<template>
  <HudCard
    :title="t('card.cause.title')"
    :subtitle="unitText"
    :key-label="t('metric.confidence')"
    :key-value="topConfidence"
    :collapsed="collapsedProxy"
    @update:collapsed="collapsedProxy = $event"
  >
    <HudState
      :loading="state.causeState.loading"
      :error="state.causeState.error"
      :empty="false"
      :loading-text="t('card.cause.loading')"
    />

    <p v-if="!state.causeState.loading && !state.causeState.error && !payload" class="hud-state">
      {{ t('card.cause.empty') }}
    </p>

    <template v-if="payload">
      <div class="hud-toolbar">
        <span class="hud-scope" :title="t('card.cause.areaTitle')">{{ areaText }}</span>
        <span class="hud-mini-tag">{{ state.cause?.source === 'analyze' ? t('card.cause.newResult') : t('card.cause.cached') }}</span>
      </div>

      <div v-if="radar?.indicator?.length" class="hud-cause-chart">
        <CauseRadar
          :radar="radar"
          :size="150"
          :label-size="20"
          :show-meta="false"
          :aria-label="t('card.cause.radarAria')"
          v-bind="radarColors"
        />
      </div>

      <div v-if="bars?.series?.length" class="hud-cause-bars">
        <CauseConfidenceBars :bars="bars" compact :show-rule="false" :palette="barsPalette" :labels="barsLabels" />
      </div>

      <ul v-if="topHypotheses.length" class="hud-cause-list">
        <li v-for="item in topHypotheses" :key="item.rank">
          <b>{{ item.rank }}. {{ item.cause }}</b>
          <span class="hud-cause-meta">{{ item.category }} · {{ t('card.cause.confidence', { value: item.confidence }) }}</span>
        </li>
      </ul>
    </template>
  </HudCard>
</template>
