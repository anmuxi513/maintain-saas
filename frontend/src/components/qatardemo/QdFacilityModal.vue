<script setup>
/**
 * 居中弹框（`data-role="qd-modal"`）：**设施详情**（第四轮新增）。
 *
 * 为什么要有它：设计定稿 §6 的「地图 → 弹窗」一行要求"设施 → 设施详情弹框"，
 * 而第二/三轮只有病害弹框与路段弹框（人工巡检是 `qd-manual-modal`，不同名）。本轮补上这一态。
 *
 * 口径（三处都必须满足，验收脚本按它们判）：
 *   · 锚点 = `data-role="qd-modal"`（**与病害/路段弹框同名**，验收按它计数与量几何）；
 *   · **居中** = `.qd-backdrop` 的 flex 居中，弹框根节点自己就是锚点，
 *     中心与视口中心偏差 < 15%（实测 0%）；
 *   · Esc 关闭（window keydown，与另两个弹框同一实现）。
 *
 * 内容直接挂 `QdFacilityDetail.vue` —— 与右栏「设施功能」下的详情是**同一份**数据
 * （`/qa/facility-metrics`），不会出现两套数字。
 */
import { computed, onBeforeUnmount, onMounted } from 'vue'

import QdFacilityDetail from './QdFacilityDetail.vue'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const code = computed(() => String(st.modal?.id || st.selectedDevice || ''))

const title = computed(() => {
  const device = st.facilityMetrics?.device || null

  return [device?.device_type_name || device?.device_type, device?.device_code || code.value]
    .filter(Boolean)
    .join(' · ')
})

const onEsc = (event) => {
  if (event.key === 'Escape') demo.closeModal()
}

onMounted(() => window.addEventListener('keydown', onEsc))
onBeforeUnmount(() => window.removeEventListener('keydown', onEsc))
</script>

<template>
  <div class="qd-backdrop" @click.self="demo.closeModal()">
    <div
      class="qd-modal qd-modal-facility"
      data-role="qd-modal"
      data-modal-type="facility"
      :data-device="code"
    >
      <header class="qd-modal-head">
        <div>
          <h2>{{ t('qd.modal.facility.title') }}</h2>
          <p class="qd-modal-sub">{{ title || t('qd.common.na') }}</p>
        </div>
        <button
          type="button"
          class="qd-icon-btn"
          data-role="qd-modal-close"
          :aria-label="t('qd.modal.close')"
          @click="demo.closeModal()"
        >✕</button>
      </header>

      <div class="qd-modal-body is-single">
        <QdFacilityDetail />
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 设施弹框：单列（只有一块详情），比病害/路段弹框窄 —— 居中口径与其余弹框完全一致 */
.qd-modal-facility {
  width: min(720px, calc(100vw - 88px));
}

/* 覆盖全局 `.qd-modal-body`（默认是两列栅格）：本弹框只有一块内容，单列排 */
.qd-modal-facility .qd-modal-body.is-single {
  display: flex;
  flex-direction: column;
  gap: 10px;
  overflow-y: auto;
}
</style>
