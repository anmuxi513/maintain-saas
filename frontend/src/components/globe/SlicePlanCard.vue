<script setup>
/**
 * 右列（路段视角）· 百米桩切分方案卡（真实数据）。
 *
 * 数据源：GET /api/v1/cockpit/segment/plans?segment_id=..&plan_class=economic
 *   后端 slices[] **只有三个字段**：slice_id / plan_name / amount（需求明确：列表只显示这三样）。
 *   桩号区间按后端自己的口径推导：/segment 给的 stake_start_m + 本接口给的 slice_m × 序号
 *   （已用 /slice 交叉核对：slice#0000 → K0+200 ~ K0+300，与本页推法一致）。
 *   金额一律直接用后端 amount，前端不重算；`amount = 0`（n_points = 0）的片灰显并标注「无病害」。
 * 交互：点行 → 选中该片，交给「切分详情」卡（同一份选中状态）。
 */
import { computed } from 'vue'

import HudCard from './HudCard.vue'
import HudState from './HudState.vue'
import { t } from './i18n'
import { fmtAmount, sliceStakeRange, useCockpit } from './useCockpit'

const props = defineProps({
  collapsed: { type: Boolean, default: false },
})

const emit = defineEmits(['update:collapsed', 'select'])

const { state, selectSlice } = useCockpit()

const collapsedProxy = computed({
  get: () => props.collapsed,
  set: (value) => emit('update:collapsed', value),
})

const columns = computed(() => [t('table.stakeRange'), t('table.planName'), t('table.amount')])

const planClass = computed(() => (state.sliceClass === 'performance' ? 'performance' : 'economic'))

const payload = computed(() => state.plans[planClass.value] || null)

const rows = computed(() => {
  const data = payload.value

  if (!data) return []

  const startM = state.segmentDetail?.stake_start_m ?? data.stake_start_m ?? null
  const sliceM = data.slice_m

  return (data.slices || []).map((item, index) => ({
    ...item,
    index,
    range: sliceStakeRange(startM, sliceM, index) || t('card.slice.fallbackRange', { index: index + 1 }),
    empty: !item.amount,
  }))
})

const emptyCount = computed(() => rows.value.filter((row) => row.empty).length)

const pick = async (row) => {
  await selectSlice(row.slice_id)
  emit('select', row.slice_id)
}
</script>

<template>
  <HudCard
    :title="t('card.slice.title')"
    :subtitle="t('card.slice.subtitle')"
    :collapsed="collapsedProxy"
    @update:collapsed="collapsedProxy = $event"
  >
    <div class="hud-toolbar">
      <span class="hud-filter" role="group" :aria-label="t('card.slice.planTypeAria')">
        <button
          type="button"
          class="hud-filter-btn"
          :class="{ 'is-active': planClass === 'economic' }"
          @click="state.sliceClass = 'economic'"
        >
          {{ t('card.slice.planEconomic') }}
        </button>
        <button
          type="button"
          class="hud-filter-btn"
          :class="{ 'is-active': planClass === 'performance' }"
          @click="state.sliceClass = 'performance'"
        >
          {{ t('card.slice.planPerformance') }}
        </button>
      </span>
      <span class="hud-scope">{{ rows.length ? t('card.slice.summary', { count: rows.length, slice: payload?.slice_m }) : t('common.notAvailable') }}</span>
    </div>

    <div class="hud-table" role="table" :aria-label="t('card.slice.listAria')">
      <div class="hud-tr hud-cols-slice" role="row">
        <span v-for="column in columns" :key="column" class="hud-th" role="columnheader">
          <span>{{ column }}</span>
        </span>
      </div>

      <button
        v-for="row in rows"
        :key="row.slice_id"
        type="button"
        role="row"
        class="hud-tr hud-row hud-cols-slice"
        :class="{ 'is-active': row.slice_id === state.sliceId, 'is-empty': row.empty }"
        :aria-label="`${row.range} ${row.plan_name} ${row.amount}`"
        :title="row.empty ? t('card.slice.rowTitleEmpty', { range: row.range }) : t('card.slice.rowTitle', { range: row.range })"
        @click="pick(row)"
      >
        <span class="hud-cell-num">{{ row.range }}</span>
        <span class="hud-cell-text">{{ row.plan_name }}<i v-if="row.empty" class="hud-inline-tag">{{ t('card.slice.noDisease') }}</i></span>
        <span class="hud-cell-num" :class="{ 'is-zero': row.empty }">{{ fmtAmount(row.amount) }}</span>
      </button>
    </div>

    <HudState
      :loading="state.plansState.loading"
      :error="state.plansState.error"
      :empty="!state.plansState.loading && !state.plansState.error && rows.length === 0"
      :loading-text="t('card.slice.loading')"
      :empty-text="t('card.slice.empty')"
    />
  </HudCard>
</template>
