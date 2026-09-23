<script setup>
/**
 * 右列（病害视角）· 养护方案造价卡（真实数据）。
 *
 * 数据源：GET /api/v1/cockpit/segment/plans?segment_id=..&plan_class=economic|performance
 *   两行金额**直接取后端 `amount_total.economic` / `amount_total.performance`**，
 *   前端不做任何求和 / 折算 / 单位换算（金额口径由 price.py 细目单价 × 工程量算出）。
 *   未选路段时显示空态，不显示任何示例金额。
 */
import { computed } from 'vue'

import HudCard from './HudCard.vue'
import HudState from './HudState.vue'
import { t } from './i18n'
import { fmtAmount, useCockpit } from './useCockpit'

const props = defineProps({
  collapsed: { type: Boolean, default: false },
})

const emit = defineEmits(['update:collapsed'])

const { state } = useCockpit()

const collapsedProxy = computed({
  get: () => props.collapsed,
  set: (value) => emit('update:collapsed', value),
})

/** 方案名 / 副标题 / 说明都走词条；数值一律取后端 amount_total */
const plans = computed(() => [
  { key: 'economic', name: t('card.plan.economic'), sub: 'Economic' },
  { key: 'performance', name: t('card.plan.performance'), sub: 'Performance' },
])

const amountOf = (key) => {
  const payload = state.plans[key]

  return payload?.amount_total ? payload.amount_total[key] : null
}
</script>

<template>
  <HudCard
    :title="t('card.plan.title')"
    :subtitle="t('card.plan.subtitle')"
    :collapsed="collapsedProxy"
    @update:collapsed="collapsedProxy = $event"
  >
    <div v-for="plan in plans" :key="plan.key" class="hud-plan-row">
      <span class="hud-plan-name">{{ plan.name }}</span>
      <span class="hud-plan-amount" :class="{ 'is-pending': amountOf(plan.key) === null }">
        {{ amountOf(plan.key) === null ? t('card.plan.pendingPrice') : fmtAmount(amountOf(plan.key)) }}
      </span>
    </div>

    <HudState
      :loading="state.plansState.loading"
      :error="state.plansState.error"
      :empty="!state.plansState.loading && !state.plansState.error && !state.plans.economic && !state.plans.performance"
      :loading-text="t('card.plan.loading')"
      :empty-text="t('card.plan.empty')"
    />
  </HudCard>
</template>
