<script setup>
/**
 * 左上列 · 路段列表卡（真实数据）。
 *
 * 数据源：GET /api/v1/cockpit/segments?tenant_code=qa-demo
 *   行内 4 个数值全部直接取自后端：length_km / pending_count / pci，
 *   管理单位取 org_name；**没有任何前端重算**。
 *   PCI 为后端推算值（data_source=derived）—— **界面上不再标注口径**，
 *   只展示结果数据（数值 / 名称 / 单位）。
 * 交互：点行 → select(segment_id)，由 GlobeHud 选中该路段（联动病害列表 / 地图 / 右列卡片）
 *       并打开「路段详情」弹框。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'

import HudCard from './HudCard.vue'
import HudState from './HudState.vue'
import { t } from './i18n'
import { useCockpit } from './useCockpit'

const props = defineProps({
  collapsed: { type: Boolean, default: false },
})

const emit = defineEmits(['update:collapsed', 'select'])

const { state, derived } = useCockpit()

const collapsedProxy = computed({
  get: () => props.collapsed,
  set: (value) => emit('update:collapsed', value),
})

// 表头走词条（computed → 切语言即时生效）
const columns = computed(() => [t('table.segmentName'), t('table.org'), t('table.length'), t('table.pending'), t('table.pci')])

const rows = computed(() => derived.segmentRows.value)

/** 卡头关键数值：后端返回的路段条数（前端不重算任何数值） */
const totalText = computed(() => (rows.value.length ? rows.value.length : t('common.notAvailable')))

// ---------------------------------------------------------------------------
// ★ 地图 → 列表 的选中反馈（与 DiseaseListCard 同一套口径）
//
// 监听 `state.segmentId`：地图拾取公里段/病害、列表点行、切租户后的默认路线，
// 写在同一个字段上，因此"来源是地图点击"不需要额外标记。
//   · 行在当前列表里 → 平滑滚入视野 + 一次 0.78s「注意」动效；
//   · 不在列表里（例如选中路段属于另一条路，列表只列当前路）→ 卡头下方提示。
// ---------------------------------------------------------------------------
const tableEl = ref(null)
const attentionId = ref('')
let attentionTimer = null

/** 用户要求「减少动效」时：只保留静态选中态 + 瞬时定位 */
const motionReduced = () => {
  try {
    return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch (error) {
    return false
  }
}

/** 选中行元素：属性选择器直接命中（路段列表本来就短，不做全表遍历） */
const rowElement = (id) => {
  const safe = String(id || '').replace(/["\\]/g, '')

  if (!safe || !tableEl.value) return null

  return tableEl.value.querySelector(`[data-segment-id="${safe}"]`) || null
}

const reveal = (id) => {
  const el = rowElement(id)

  if (!el) return

  // 只滚卡片内部的滚动容器（.hud-card-body），不带动整页
  el.scrollIntoView({ block: 'nearest', behavior: motionReduced() ? 'auto' : 'smooth' })

  if (motionReduced()) return

  attentionId.value = String(id)
  if (attentionTimer) window.clearTimeout(attentionTimer)
  attentionTimer = window.setTimeout(() => {
    attentionId.value = ''
    attentionTimer = null
  }, 820)
}

watch(() => String(state.segmentId || ''), async (id) => {
  if (!id) {
    attentionId.value = ''

    return
  }

  await nextTick()
  reveal(id)
})

onBeforeUnmount(() => {
  if (attentionTimer) window.clearTimeout(attentionTimer)
})

const selectedInRows = computed(() => {
  const id = String(state.segmentId || '')

  if (!id) return false

  return rows.value.some((row) => String(row.id) === id)
})

/** 选中路段的显示标签：路段名（列表原值）+ 桩号区间（路段详情原值，仅当详情就是该路段时） */
const selectedLabel = computed(() => {
  const id = String(state.segmentId || '')

  if (!id) return ''

  const row = rows.value.find((item) => String(item.id) === id) || null
  const detail = state.segmentDetail && String(state.segmentDetail.segment_id) === id ? state.segmentDetail : null
  // 名字与 id 相同时（hneg 的 G55 就是这种情况）不重复拼一遍，避免 "G55 · G55"
  const name = row?.road || detail?.road_name || ''
  const parts = []

  if (name) parts.push(name)
  if (!name || name !== id) parts.push(id)
  if (detail?.stake_start && detail?.stake_end) parts.push(`${detail.stake_start} ~ ${detail.stake_end}`)

  return parts.join(' · ')
})

/** 列表已就绪（加载完、无错、有行）时才谈"在不在列表里"，避免首屏加载期误报 */
const listReady = computed(() =>
  Boolean(state.segmentsState.loaded) && !state.segmentsState.loading
  && !state.segmentsState.error && rows.value.length > 0
)

const showNotInList = computed(() => Boolean(state.segmentId) && listReady.value && !selectedInRows.value)

/**
 * 列表「后到」时补一次定位：默认路线（boot 里直接写在 `state.segmentId` 上）先到、
 * 路段列表在慢路径里后到 —— 那一刻 watcher 不会再触发，这里按行数变化补一次**静默滚动**
 * （只滚入视野，不再放「注意」动效）。
 */
watch(() => rows.value.length, async () => {
  const id = String(state.segmentId || '')

  if (!id || !rows.value.length) return
  if (!rows.value.some((row) => String(row.id) === id)) return

  await nextTick()

  const el = rowElement(id)

  if (el) el.scrollIntoView({ block: 'nearest', behavior: motionReduced() ? 'auto' : 'smooth' })
})
</script>

<template>
  <HudCard
    :title="t('card.segment.title')"
    :subtitle="t('card.segment.subtitle')"
    :key-label="t('metric.segments')"
    :key-value="totalText"
    :collapsed="collapsedProxy"
    @update:collapsed="collapsedProxy = $event"
  >
    <!-- ★ 选中路段不在当前列表内（列表只列当前路）：可见提示，不静默 -->
    <p
      v-if="showNotInList"
      class="hud-sel-hint"
      data-role="segment-not-in-list"
      :data-selected-id="state.segmentId"
      :title="t('select.notInList', { label: selectedLabel })"
    >
      <span class="hud-sel-hint-icon" aria-hidden="true">!</span>
      <span class="hud-sel-hint-text">
        {{ t('select.notInList', { label: selectedLabel }) }}
      </span>
    </p>

    <div ref="tableEl" class="hud-table" role="table" :aria-label="t('card.segment.title')">
      <div class="hud-tr hud-cols-road" role="row">
        <span v-for="column in columns" :key="column" class="hud-th" role="columnheader">
          <span>{{ column }}</span>
        </span>
      </div>

      <button
        v-for="row in rows"
        :key="row.id"
        type="button"
        role="row"
        class="hud-tr hud-row hud-cols-road"
        :class="{
          'is-active': String(row.id) === String(state.segmentId),
          'is-attention': attentionId === String(row.id),
        }"
        :data-segment-id="row.id"
        :data-selected="String(row.id) === String(state.segmentId) ? 'true' : 'false'"
        :aria-current="String(row.id) === String(state.segmentId) ? 'true' : undefined"
        :aria-label="t('card.segment.rowAria', { road: row.road, pending: row.pending, pci: row.pci })"
        :title="t('card.segment.rowTitle', { road: row.road, org: row.org })"
        @click="emit('select', row.id)"
      >
        <span class="hud-cell-text is-strong">{{ row.road }}</span>
        <span class="hud-cell-text">{{ row.org }}</span>
        <span class="hud-cell-num">{{ row.length }}</span>
        <span class="hud-cell-num">{{ row.pending }}</span>
        <span class="hud-cell-num">{{ row.pci }}</span>
      </button>
    </div>

    <HudState
      :loading="state.segmentsState.loading"
      :error="state.segmentsState.error"
      :empty="!state.segmentsState.loading && !state.segmentsState.error && rows.length === 0"
      :loading-text="t('card.segment.loading')"
      :empty-text="t('card.segment.empty')"
    />
  </HudCard>
</template>
