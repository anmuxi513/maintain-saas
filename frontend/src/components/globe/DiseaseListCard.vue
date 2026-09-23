<script setup>
/**
 * 左上列 · 病害列表卡（真实数据）。
 *
 * 数据源：GET /api/v1/cockpit/diseases
 *   · 未选中路段 → 全租户（total=3000，默认 limit=2000）
 *   · 选中路段   → 只取该路段（segment_id=...）
 *   · 状态筛选   → status=all（后端「未修复优先」排序）| status=pending
 * 行内字段：segment_id（路段）/ stake（桩号）/ disease_name（病害名）/ status（状态）/ risk_level（严重程度）
 * 交互：点行 → select(risk_id) → 打开病害详情弹框 + 演化曲线/成因分析联动。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'

import HudCard from './HudCard.vue'
import HudState from './HudState.vue'
import { t } from './i18n'
import { diseaseNameOf, levelLabel, statusLabel, useCockpit } from './useCockpit'

const props = defineProps({
  collapsed: { type: Boolean, default: false },
})

const emit = defineEmits(['update:collapsed', 'select'])

const { state, loadDiseases, syncOverlay } = useCockpit()

const collapsedProxy = computed({
  get: () => props.collapsed,
  set: (value) => emit('update:collapsed', value),
})

/**
 * 列表最多渲染多少行。
 *
 * ★ 为什么需要它（2026-09-18 全量落图配套）：落图现在取**全部**病害点
 * （qa-demo 3000、hneg 8 万+），但**列表不做全量 DOM**——8 万行 = 8 万个 button、
 * 近百万个节点，浏览器会直接卡死。所以：
 *   · `state.diseases`（数据层）= 全量，地图叠加层落的 marker 数 = 全量；
 *   · 这里的 `rows`（展示层）= 前 2000 行 —— **与改造前渲染的行数完全一致**，
 *     卡片尺寸 / 样式 / DOM 规模一行不变（硬指标"6 张卡样式与覆盖占比"不受影响）。
 * 卡头关键数值显示的是后端 `total`（全量），所以"共 N 条"依旧是真实总数。
 */
const ROW_LIMIT = 2000

const columns = computed(() => [t('table.segment'), t('table.stake'), t('table.diseaseName'), t('table.status'), t('table.severity')])

/** 展示行（截断，见上方 ROW_LIMIT 说明）；数据层仍是全量 state.diseases */
const rows = computed(() => (state.diseases.length > ROW_LIMIT ? state.diseases.slice(0, ROW_LIMIT) : state.diseases))

/** 范围文字：未选路段 = 全租户（界面文案），选中 = 路段 id（数据，原样显示） */
const scopeText = computed(() => (state.segmentId ? state.segmentId : t('scope.allTenant')))

/** 卡头关键数值：后端 /cockpit/diseases 的 total 原值（前端不重算） */
const totalText = computed(() => (state.diseasesTotal ? state.diseasesTotal : t('common.notAvailable')))

const setStatus = async (status) => {
  if (state.diseaseStatus === status) return

  state.diseaseStatus = status
  await loadDiseases()
  // 病害点落图用的就是这份列表，筛选变化要同步到地图
  await syncOverlay()
}

// ---------------------------------------------------------------------------
// ★ 地图 → 列表 的选中反馈（2026-09-20 新增）
//
// 触发口径：**只监听选中状态本身**（`state.riskId`），不区分来源 ——
//   地图拾取（GlobeView 的 `disease:<id>` → selectDisease）、列表点行、
//   公里段弹框里的病害点下钻，三条路径都写同一个 `state.riskId`。
//   因此"来源是地图点击"不需要额外标记，链路天然一致（且不会漏掉后两条）。
// 两种反馈：
//   ① 该行在**当前渲染的列表**里 → 平滑滚入视野（只滚卡片内部滚动容器）
//      + 一次 0.78s 的「注意」动效，之后稳定为常态选中态；
//   ② 不在当前列表里（hneg 有 8 万病害点，列表只渲染前 ROW_LIMIT 条）→
//      在卡头下方给出可见提示（绝不静默无反馈）。
// ---------------------------------------------------------------------------
const tableEl = ref(null)

/** 刚被选中、正在跑「注意」动效的那一行（0.78s 后清空，不做持续闪烁） */
const attentionId = ref('')
let attentionTimer = null

/** 用户要求「减少动效」时：只保留静态选中态 + 瞬时定位（不做平滑滚动与呼吸动效） */
const motionReduced = () => {
  try {
    return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch (error) {
    return false
  }
}

/** 选中行元素：用属性选择器直接命中（列表最多 2000 行，不做全表遍历） */
const rowElement = (id) => {
  const safe = String(id || '').replace(/["\\]/g, '')

  if (!safe || !tableEl.value) return null

  return tableEl.value.querySelector(`[data-risk-id="${safe}"]`) || null
}

const reveal = (id) => {
  const el = rowElement(id)

  if (!el) return

  // block:'nearest'：已可见时不动；需要滚动时只滚最近的滚动容器
  // （.hud-card-body），不会带动整页/浮层
  el.scrollIntoView({ block: 'nearest', behavior: motionReduced() ? 'auto' : 'smooth' })

  if (motionReduced()) return

  attentionId.value = String(id)
  if (attentionTimer) window.clearTimeout(attentionTimer)
  attentionTimer = window.setTimeout(() => {
    attentionId.value = ''
    attentionTimer = null
  }, 820)
}

watch(() => String(state.riskId || ''), async (id) => {
  if (!id) {
    attentionId.value = ''

    return
  }

  // 选中态是同步写的，但行可能还没渲染（例如列表刚加载完）—— 等一帧再定位
  await nextTick()
  reveal(id)
})

onBeforeUnmount(() => {
  if (attentionTimer) window.clearTimeout(attentionTimer)
})

/** 选中病害是否在**当前渲染的行**里（state.diseases 是全量，rows 只是前 ROW_LIMIT 条） */
const selectedInRows = computed(() => {
  const id = String(state.riskId || '')

  if (!id) return false

  return rows.value.some((row) => String(row.risk_id) === id)
})

/**
 * 选中病害的显示标签：**全部取后端已有字段**（id / 桩号 / 病名 / 等级）。
 * 优先用列表数据（同一次请求拿到的行），列表里没有（被状态筛选过滤掉等）时退回详情。
 */
const selectedLabel = computed(() => {
  const id = String(state.riskId || '')

  if (!id) return ''

  const row = state.diseases.find((item) => String(item.risk_id) === id) || null
  const source = row || state.diseaseDetail?.disease || null
  const parts = [id]

  if (source?.stake) parts.push(String(source.stake))
  const name = source ? (diseaseNameOf(source) || source.disease_name || '') : ''

  if (name) parts.push(name)
  if (source?.risk_level) parts.push(levelLabel(source.risk_level))

  return parts.join(' · ')
})

/** 列表已就绪（加载完、无错、有行）时才谈"在不在列表里"，避免首屏加载期误报 */
const listReady = computed(() =>
  Boolean(state.diseasesState.loaded) && !state.diseasesState.loading
  && !state.diseasesState.error && rows.value.length > 0
)

const showNotInList = computed(() => Boolean(state.riskId) && listReady.value && !selectedInRows.value)

/**
 * 列表「后到」时补一次定位：地图拾取可能发生在列表还在加载时（或筛选手工重建列表之后），
 * 那一刻 `riskId` 早就写好了、watcher 不会再触发 —— 这里按行数变化补一次**静默滚动**
 * （只滚入视野，不再放「注意」动效，避免同一行反复闪）。
 */
watch(() => rows.value.length, async () => {
  const id = String(state.riskId || '')

  if (!id || !rows.value.length) return
  if (!rows.value.some((row) => String(row.risk_id) === id)) return

  await nextTick()

  const el = rowElement(id)

  if (el) el.scrollIntoView({ block: 'nearest', behavior: motionReduced() ? 'auto' : 'smooth' })
})
</script>

<template>
  <HudCard
    :title="t('card.disease.title')"
    :subtitle="t('card.disease.subtitle')"
    :key-label="t('metric.diseaseTotal')"
    :key-value="totalText"
    :collapsed="collapsedProxy"
    @update:collapsed="collapsedProxy = $event"
  >
    <div class="hud-toolbar">
      <span class="hud-scope" :title="t('scope.currentAria', { scope: scopeText })">{{ scopeText }}</span>
      <span class="hud-filter" role="group" :aria-label="t('filter.aria')">
        <button
          type="button"
          class="hud-filter-btn"
          :class="{ 'is-active': state.diseaseStatus === 'all' }"
          :title="t('filter.allTitle')"
          @click="setStatus('all')"
        >
          {{ t('filter.all') }}
        </button>
        <button
          type="button"
          class="hud-filter-btn"
          :class="{ 'is-active': state.diseaseStatus === 'pending' }"
          :title="t('filter.pendingTitle')"
          @click="setStatus('pending')"
        >
          {{ t('filter.pending') }}
        </button>
      </span>
    </div>

    <!-- ★ 选中项不在当前列表内（hneg 8 万点，列表只渲染前 ROW_LIMIT 条）：
         紧贴卡头下沿给一条可见提示，避免"点了地图病害，列表毫无反应" -->
    <p
      v-if="showNotInList"
      class="hud-sel-hint"
      data-role="disease-not-in-list"
      :data-selected-id="state.riskId"
      :title="t('select.notInList', { label: selectedLabel })"
    >
      <span class="hud-sel-hint-icon" aria-hidden="true">!</span>
      <span class="hud-sel-hint-text">
        {{ t('select.notInList', { label: selectedLabel }) }}
      </span>
    </p>

    <div ref="tableEl" class="hud-table" role="table" :aria-label="t('table.listAria')">
      <div class="hud-tr hud-cols-disease" role="row">
        <span v-for="column in columns" :key="column" class="hud-th" role="columnheader">
          <span>{{ column }}</span>
        </span>
      </div>

      <button
        v-for="row in rows"
        :key="row.risk_id"
        type="button"
        role="row"
        class="hud-tr hud-row hud-cols-disease"
        :class="{
          'is-active': String(row.risk_id) === String(state.riskId),
          'is-attention': attentionId === String(row.risk_id),
        }"
        :data-risk-id="row.risk_id"
        :data-selected="String(row.risk_id) === String(state.riskId) ? 'true' : 'false'"
        :aria-current="String(row.risk_id) === String(state.riskId) ? 'true' : undefined"
        :aria-label="t('card.disease.rowAria', { segment: row.segment_id, stake: row.stake, name: diseaseNameOf(row), status: statusLabel(row.status), level: row.risk_level })"
        :title="t('card.disease.rowTitle', { id: row.risk_id })"
        @click="emit('select', row.risk_id)"
      >
        <span class="hud-cell-text">{{ row.segment_id }}</span>
        <span class="hud-cell-num">{{ row.stake }}</span>
        <span class="hud-cell-text is-strong" data-role="disease-name">{{ diseaseNameOf(row) }}</span>
        <span class="hud-cell-text" :class="row.status === 'pending' ? 'is-warn' : 'is-ok'">{{ statusLabel(row.status) }}</span>
        <span class="hud-cell-text"><i class="hud-level" :class="`hud-level-${row.risk_level}`"></i>{{ levelLabel(row.risk_level) }}</span>
      </button>
    </div>

    <HudState
      :loading="state.diseasesState.loading"
      :error="state.diseasesState.error"
      :empty="!state.diseasesState.loading && !state.diseasesState.error && rows.length === 0"
      :loading-text="t('card.disease.loading')"
      :empty-text="t('card.disease.empty')"
    />
  </HudCard>
</template>
