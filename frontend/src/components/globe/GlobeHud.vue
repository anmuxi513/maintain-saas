<script setup>
/**
 * /globe 悬浮浮层根组件（真实数据 + 真实问答 + 真多语言）。
 *
 * 设计约束（与用户硬性要求一致）：
 *  1. 不新建路由：本组件只挂在大屏 GlobeView 内部，页面上仍然只有 /globe 一条大屏路由。
 *  2. 地图是主体：根节点 position:absolute; inset:0; pointer-events:none，
 *     只有卡片 / 圆钮 / 弹框重新打开 pointer-events —— 卡片之间的空隙全部穿透到地图。
 *  3. 浮层在这里「集中管理」：卡片折叠态、弹框开合、语言（中/EN/ع + RTL）、问答开合、
 *     以及当前是「病害视角」还是「路段视角」。
 *
 * 多语言：词条在 ./i18n.js（自建轻量方案，零新依赖）。
 *   · locale 是模块级 ref，切语言 → 所有调用 t() 的卡片一起重渲染（跨卡片生效），
 *     并写入 localStorage（刷新后保持）。
 *   · locale=ar 时给浮层根元素与 documentElement 同时加 dir="rtl"（离开大屏时还原 ltr）。
 *   · 只翻译界面文案；路名 / 病害名 / 管理单位等**数据保持后端原值**。
 *
 * 数据侧：选中状态 / 弹框 / 视角全部放在 useCockpit 单例里，
 * 问答状态放在 useAsk 单例里，这样地图上的点击拾取（GlobeView 的 canvas 监听）
 * 与列表点行走的是**同一份状态**（问答也会自动带上这份选中上下文）。
 * 样式来自 ../../styles/globe-hud.css（全部 hud- 前缀，变量收在 .globe-hud 作用域内）。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch, watchEffect } from 'vue'

import SegmentListCard from './SegmentListCard.vue'
import DiseaseListCard from './DiseaseListCard.vue'
import CauseCard from './CauseCard.vue'
import PlanCostCard from './PlanCostCard.vue'
import EvolutionCard from './EvolutionCard.vue'
import SegmentTrendCard from './SegmentTrendCard.vue'
import SlicePlanCard from './SlicePlanCard.vue'
import SliceDetailCard from './SliceDetailCard.vue'
import StakeChartCard from './StakeChartCard.vue'
import AskWidget from './AskWidget.vue'
import DetailModals from './DetailModals.vue'
import ThemeToggle from './ThemeToggle.vue'

import { dir, locale, locales, setLocale, t } from './i18n'
import { useAsk } from './useAsk'
import { initTheme } from './useTheme'
import {
  bootstrapCockpit, clearSelection, diseaseNameOf, isQatarTenant, levelLabel, loadTenants,
  selectDisease, selectSegment, switchTenant, useCockpit,
} from './useCockpit'

import '../../styles/globe-hud.css'

const { state, derived, closeModal } = useCockpit()
const { currentContext, displayContext } = useAsk()

// ---- 首屏：一次性拉齐租户级数据（含全量病害落图），并据此把病害/热力落到地图上 ----
// 租户下拉的选项（只列"有数据"的租户）单独加载：它要探 30 个租户，
// 不能挡住首屏地图（先按 localStorage 记住的租户把屏铺出来，选项到了再填下拉）。
onMounted(() => {
  bootstrapCockpit()
  loadTenants()
  // 主题（暗/浅）：把 <html data-theme> 与 localStorage 记录就位（幂等，见 ./useTheme.js）
  initTheme()
})

const previousHtmlDir = typeof document !== 'undefined' ? document.documentElement.dir : ''

/**
 * RTL：阿语时把方向加到**浮层根**与 documentElement 上。
 * 只动 dir 属性，不动任何布局数值 —— 卡片位置、地图画布、指针事件都不受影响；
 * 离开大屏（组件卸载）时还原，避免影响其它后台页面。
 */
watchEffect(() => {
  if (typeof document === 'undefined') return

  document.documentElement.dir = dir.value
  document.documentElement.lang = locale.value
})

onBeforeUnmount(() => {
  if (typeof document === 'undefined') return

  document.documentElement.dir = previousHtmlDir || 'ltr'
  document.documentElement.lang = 'zh-CN'
})

// ---- 集中管理的折叠态（v-model:collapsed 下发到每张卡）----
const collapsed = reactive({
  segment: false,
  disease: false,
  cause: false,
  plan: false,
  evolution: false,
  trend: false,
  slice: false,
  sliceDetail: false,
  stake: false,
})

// ---- 语言切换（真切换：词条 + RTL，locale 存 localStorage）----
const pickLang = (item) => setLocale(item.key)

// ---- 租户切换（下拉；选项=有数据的租户，来自 /api/v1/auth/tenants + 逐个最轻探测）----
const tenantOptions = computed(() => state.tenants)

const tenantOptionLabel = (item) => `${item.code} · ${item.total}`

const tenantTitle = computed(() => {
  const hit = tenantOptions.value.find((item) => item.code === state.tenant)

  if (!hit) return state.tenantsState.loading ? t('tenant.loading') : state.tenant

  return `${t('tenant.optionTitle', {name: hit.name, code: hit.code, total: hit.total})}`
})

const onTenantChange = async (event) => {
  const code = event.target.value

  if (!code || code === state.tenant) return

  await switchTenant(code)
}

// ---- 问答开合 ----
const askOpen = ref(false)

/**
 * 指标卡数据源（第二行）：
 *   · 卡塔尔租户（qa-demo）→ `/qa/road-condition` 的 summary（grade_dist / avg_pci / avg_composite）。
 *     原因：`/cockpit/overview` 的公里段口径对该租户故意不生效，`avg_pci` 恒为 null，
 *     沿用 overviewLine 会让指标卡是空的。
 *   · 其余租户 → 仍是 `/cockpit/overview`（口径不变）。
 */
const overviewLine = computed(() => {
  const line = isQatarTenant() ? derived.qaOverviewLine.value : derived.overviewLine.value

  return line || []
})

/** 指标卡的空/加载/错误态（与上面数据源一一对应） */
const metricsState = computed(() => (isQatarTenant() ? state.qaRoadConditionState : state.overviewState))

/** 问答面板顶部显示的「当前上下文」（当前语言 + 后端原值数据） */
const askContextText = computed(() => displayContext(currentContext()))

const openSegment = (segmentId) => selectSegment(segmentId)
const openDisease = (riskId) => selectDisease(riskId)

// ---------------------------------------------------------------------------
// ★ 常驻「当前选中」指示条（2026-09-20 新增）
//
// 用户要求：大屏上要能一眼看到"现在选中的是哪条路段、哪个病害"。
// 数据口径：**只取 cockpitState 及其派生数据里的既有字段**，前端不造任何新数据：
//   · 路段 = state.segmentId（选中 id）+ derived.segmentRows 里的路段名（接口原值）
//           + state.segmentDetail 的桩号区间（仅当详情就是当前选中路段时）；
//   · 公里段 = state.kmBand（后端给的 band 字符串）+ state.kmBandDetail 的 k_start/k_end
//           （同样要求详情与当前 band 一致，避免显示错段）；
//   · 病害 = state.riskId + 列表行 / 详情里的桩号·病名·等级（diseaseNameOf 走三语查表）。
// 指示条同时是"清除选中"的入口（调 clearSelection：列表高亮与地图加亮一起退）。
// ---------------------------------------------------------------------------

/** 当前选中路段：名称与桩号区间 */
const selectedSegmentInfo = computed(() => {
  const id = String(state.segmentId || '')

  if (!id) return null

  const row = derived.segmentRows.value.find((item) => String(item.id) === id) || null
  const detail = state.segmentDetail && String(state.segmentDetail.segment_id) === id ? state.segmentDetail : null
  const range = detail?.stake_start && detail?.stake_end
    ? `${detail.stake_start} ~ ${detail.stake_end}`
    : ''

  return { id, name: row?.road || detail?.road_name || '', range }
})

/** 当前选中公里段（点地图色带选中）：band 字符串 + 桩号区间 */
const selectedBandInfo = computed(() => {
  const id = String(state.kmBand || '')

  if (!id) return null

  // 详情与当前 band 不一致时不展示详情字段（宁可只显示 band，也不显示错段的桩号）
  const detail = state.kmBandDetail && String(state.kmBandDetail.band || '') === id ? state.kmBandDetail : null

  return {
    id,
    range: detail ? `K${detail.k_start} ~ K${detail.k_end}` : '',
  }
})

/** 当前选中病害：id + 桩号 + 病名 + 等级 */
const selectedDiseaseInfo = computed(() => {
  const id = String(state.riskId || '')

  if (!id) return null

  const row = state.diseases.find((item) => String(item.risk_id) === id) || null
  const source = row || state.diseaseDetail?.disease || null

  return {
    id,
    stake: source?.stake ? String(source.stake) : '',
    name: source ? (diseaseNameOf(source) || source.disease_name || '') : '',
    level: Number(source?.risk_level) || 0,
  }
})

const hasSelection = computed(() =>
  Boolean(selectedSegmentInfo.value || selectedBandInfo.value || selectedDiseaseInfo.value)
)

/** 供脚本断言用的"选中了哪几类要素"（segment / kmBand / disease 的组合） */
const selectedKind = computed(() => [
  selectedSegmentInfo.value ? 'segment' : '',
  selectedBandInfo.value ? 'kmBand' : '',
  selectedDiseaseInfo.value ? 'disease' : '',
].filter(Boolean).join('+'))

/** 每次选中变化给指示条一次轻提示（0.6s 一次，不循环） */
const chipNotice = ref(false)
let chipNoticeTimer = null

watch(
  () => [String(state.segmentId || ''), String(state.kmBand || ''), String(state.riskId || '')].join('|'),
  () => {
    chipNotice.value = true
    if (chipNoticeTimer) window.clearTimeout(chipNoticeTimer)
    chipNoticeTimer = window.setTimeout(() => {
      chipNotice.value = false
      chipNoticeTimer = null
    }, 640)
  }
)

onBeforeUnmount(() => {
  if (chipNoticeTimer) window.clearTimeout(chipNoticeTimer)
})

const onClearSelection = () => clearSelection()

defineExpose({ state, collapsed, askOpen, locale, dir, tenantOptions })
</script>

<template>
  <div class="globe-hud" :dir="dir" :data-locale="locale" :aria-label="t('root.aria')">
    <!-- ============ 左上：标题卡（标题 + 租户下拉 + 中/EN/ع 语言切换 + 总览数字）============ -->
    <section class="hud-card hud-titlecard" :class="{ 'is-qa': isQatarTenant() }" :aria-label="t('root.aria')">
      <div class="hud-titlecard-row">
        <span class="hud-titlecard-title" data-role="hud-title">{{ t('root.title') }}</span>

        <!-- 租户下拉：选项只列「有数据」的租户（GET /api/v1/auth/tenants + 逐个最轻探测）；
             切换 → 整屏重载（overview/segments/diseases/heat/stake-curve/叠加层）+ 清空选中与成因缓存 -->
        <span class="hud-tenant" data-role="tenant-switch" :title="tenantTitle">
          <select
            class="hud-tenant-select"
            data-role="tenant-select"
            :class="{ 'is-busy': state.tenantSwitching }"
            :value="state.tenant"
            :disabled="state.tenantSwitching || tenantOptions.length === 0"
            :aria-label="t('tenant.aria')"
            @change="onTenantChange"
          >
            <option v-if="!tenantOptions.length" :value="state.tenant">{{ t('tenant.loading') }}</option>
            <option v-for="item in tenantOptions" :key="item.code" :value="item.code">
              {{ tenantOptionLabel(item) }}
            </option>
          </select>
        </span>

        <span class="hud-lang" role="group" :aria-label="t('lang.aria')" data-role="lang-switch">
          <button
            v-for="item in locales"
            :key="item.key"
            type="button"
            class="hud-lang-btn"
            :class="{ 'is-active': locale === item.key }"
            :title="t('lang.switchTo', { name: t(`lang.name.${item.key}`) })"
            :data-locale="item.key"
            @click="pickLang(item)"
          >
            {{ item.label }}
          </button>
        </span>

        <!-- 主题切换（暗 / 浅）：图标与提示语都由按钮自带（不占 i18n 词条），
             状态在 ./useTheme.js（localStorage 记忆 + 首次跟随系统）；
             按钮样式走 --hud-* 变量，所以它自己也跟着主题一起变（见 styles/theme.css） -->
        <ThemeToggle />
      </div>

      <div class="hud-titlecard-row">
        <!-- 总览数字 ← 普通租户取 GET /cockpit/overview；卡塔尔（qa-demo）取 GET /qa/road-condition
             的 summary（grade_dist / avg_pci / avg_composite，见 overviewLine 的注释）。
             数值一律后端原值，前端只取整/不重算。 -->
        <span
          v-if="overviewLine.length"
          class="hud-metrics-inline"
          :class="{ 'is-qa': isQatarTenant() }"
          data-role="hud-metrics"
        >
          <span v-for="item in overviewLine" :key="item.key" class="hud-metrics-inline-item" :data-metric="item.key">
            <span class="hud-metrics-inline-label">{{ t(item.key, { label: item.label }) }}</span>
            <b class="hud-metrics-inline-value">{{ item.value }}</b>
          </span>
        </span>
        <span v-else class="hud-metrics-inline is-empty" data-role="hud-metrics">
          {{ metricsState.loading ? t('overview.loading') : metricsState.error ? t('overview.error', { error: metricsState.error }) : t('overview.empty') }}
        </span>
      </div>
    </section>

    <!-- ============ 顶部带（右上）：视角切换（病害 / 路段）============
         与右列同宽同右边界，视觉上与右侧卡片列对齐成一条竖线；
         不占用左列高度，左右两列因此都能「等分占满」全高。 -->
    <div class="hud-viewband">
      <div class="hud-viewswitch" role="group" :aria-label="t('view.aria')">
        <button
          type="button"
          class="hud-viewswitch-btn"
          :class="{ 'is-active': state.viewMode === 'disease' }"
          :title="t('view.diseaseTitle')"
          @click="state.viewMode = 'disease'"
        >
          {{ t('view.disease') }}
        </button>
        <button
          type="button"
          class="hud-viewswitch-btn"
          :class="{ 'is-active': state.viewMode === 'segment' }"
          :title="t('view.segmentTitle')"
          @click="state.viewMode = 'segment'"
        >
          {{ t('view.segment') }}
        </button>
      </div>
    </div>

    <!-- ============ 顶部「当前选中」指示条（常驻）============
         位置在视角切换条下沿与两列上缘之间的空带上（见 globe-hud.css 的 .hud-selbar）：
         不压左右两列卡片、不压右上角工具条。
         内容全部来自 cockpitState 及其派生数据的既有字段（路段名/桩号区间/band/病害名等级），
         「清除」调 clearSelection()：列表高亮与地图加亮同步退掉。 -->
    <div
      class="hud-selbar"
      :class="{ 'is-empty': !hasSelection, 'is-notice': chipNotice }"
      data-role="selection-chip"
      role="status"
      aria-live="polite"
      :data-selected-kind="selectedKind"
      :aria-label="t('select.chipAria')"
    >
      <span class="hud-selbar-label">{{ t('select.title') }}</span>

      <span v-if="!hasSelection" class="hud-selbar-empty" data-role="selection-empty">
        {{ t('select.none') }}
      </span>

      <template v-else>
        <span v-if="selectedSegmentInfo" class="hud-selbar-part" data-role="selection-segment">
          <span class="hud-selbar-key">{{ t('select.segment') }}</span>
          <b class="hud-selbar-val" :title="selectedSegmentInfo.id">{{ selectedSegmentInfo.name || selectedSegmentInfo.id }}</b>
          <span v-if="selectedSegmentInfo.range" class="hud-selbar-aux">{{ selectedSegmentInfo.range }}</span>
        </span>

        <span v-if="selectedBandInfo" class="hud-selbar-part" data-role="selection-kmband">
          <span class="hud-selbar-key">{{ t('select.kmBand') }}</span>
          <b class="hud-selbar-val" :title="selectedBandInfo.id">{{ selectedBandInfo.id }}</b>
          <span v-if="selectedBandInfo.range" class="hud-selbar-aux">{{ selectedBandInfo.range }}</span>
        </span>

        <span v-if="selectedDiseaseInfo" class="hud-selbar-part is-disease" data-role="selection-disease">
          <span class="hud-selbar-key">{{ t('select.disease') }}</span>
          <i v-if="selectedDiseaseInfo.level" class="hud-level" :class="`hud-level-${selectedDiseaseInfo.level}`"></i>
          <b class="hud-selbar-val" :title="selectedDiseaseInfo.id">{{ selectedDiseaseInfo.name || selectedDiseaseInfo.id }}</b>
          <span v-if="selectedDiseaseInfo.stake" class="hud-selbar-aux">{{ selectedDiseaseInfo.stake }}</span>
          <span class="hud-selbar-aux is-id" :title="selectedDiseaseInfo.id">{{ selectedDiseaseInfo.id }}</span>
        </span>

        <button
          type="button"
          class="hud-selbar-clear"
          data-role="selection-clear"
          :title="t('select.clearTitle')"
          :aria-label="t('select.clearTitle')"
          @click="onClearSelection"
        >
          {{ t('select.clear') }}
        </button>
      </template>
    </div>

    <!-- ============ 左列：路段列表 / 病害列表（2 张等分占满）============ -->
    <div class="hud-col hud-col-left" :style="{ '--hud-cell-count': 2, '--hud-cell-extra': '0px' }">
      <div class="hud-cell">
        <SegmentListCard v-model:collapsed="collapsed.segment" @select="openSegment" />
      </div>

      <div class="hud-cell">
        <DiseaseListCard v-model:collapsed="collapsed.disease" @select="openDisease" />
      </div>
    </div>

    <!-- ============ 右列：随视角整列切换 ============ -->
    <div
      class="hud-col hud-col-right"
      :style="{ '--hud-cell-count': 3, '--hud-cell-extra': '0px' }"
    >
      <template v-if="state.viewMode === 'segment'">
        <div class="hud-cell">
          <SegmentTrendCard v-model:collapsed="collapsed.trend" />
        </div>

        <div class="hud-cell">
          <SlicePlanCard v-model:collapsed="collapsed.slice" />
        </div>

        <div class="hud-cell">
          <SliceDetailCard v-model:collapsed="collapsed.sliceDetail" />
        </div>
      </template>

      <template v-else>
        <div class="hud-cell">
          <CauseCard v-model:collapsed="collapsed.cause" />
        </div>

        <div class="hud-cell">
          <PlanCostCard v-model:collapsed="collapsed.plan" />
        </div>

        <div class="hud-cell">
          <EvolutionCard v-model:collapsed="collapsed.evolution" />
        </div>
      </template>
    </div>

    <!-- ============ 底部中间：按桩号病害曲线 ============ -->
    <div class="hud-bottom">
      <StakeChartCard v-model:collapsed="collapsed.stake" />
    </div>

    <!-- ============ 右下：智能问答（真实 /api/v1/ask/stream 流式问答）============ -->
    <AskWidget v-model:open="askOpen" :context-text="askContextText" />

    <!-- ============ 居中弹框：病害详情 / 路段详情 / 公里段详情 ============ -->
    <!-- 公里段弹框里的「段内病害点列表」点行 → 下钻到病害详情弹框（走同一份选中状态） -->
    <DetailModals :modal="state.modal" @close="closeModal" @drill="openDisease" />
  </div>
</template>

<style scoped>
/* 卡塔尔租户（qa-demo）指标卡：9 项（路段 / 病害 / 平均 PCI / 综合分 + 优·良·中·次·差 五档等级）。
   标题卡默认宽度 clamp(300px, 27vw, 470px) 且 overflow:hidden，9 项放不下会被裁切——
   这里只对卡塔尔这一路（.is-qa）加宽并压缩字号/间距，普通租户（hneg 的 6 项）视觉完全不变。 */
.hud-titlecard.is-qa {
  width: clamp(340px, 34vw, 560px);
}
.hud-metrics-inline.is-qa {
  gap: 7px;
  font-size: 10.5px;
}
.hud-metrics-inline.is-qa .hud-metrics-inline-item {
  gap: 2px;
}
</style>
