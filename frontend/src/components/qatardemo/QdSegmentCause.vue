<script setup>
/**
 * 路段弹框 ④「成因分析（病害级）」—— 成因雷达 + 置信度 + 三型方案对比，三张卡并排。
 *
 * ============================================================================
 * ★★ 口径点名（**改之前一定要读这一段，别把病害级数据说成路段级**）
 * ============================================================================
 * 这三张卡的数据**全部是"一条病害"的**，来自 `/qa/defect-detail`：
 *   · 成因雷达       → `radar.dims[].key` + `radar.values[]`（6 轴，值域 0~1）
 *   · 成因置信度     → `confidence[].key/value/weight`（`(value×100).toFixed(1)%` 显示）
 *   · 三型方案对比   → `plans[].{plan_type,unit_cost,amount,durability_years,pci_gain,unit}`
 *                      方案类型名取 `ref-dict.domains.plan_category[].name`；
 *                      四类投入（工具/器械/材料/人力）来自 `ref-dict.plans[].resources`
 *   · 文字成因       → `cause_text`（本卡片组不展示，右栏「文字成因分析」已有）
 *
 * **分析对象 = 该段未被修复的第一条病害**：
 *   取 `st.segmentModalDraft.defect`，它在 `openSegmentModal` / `fetchSegmentModal` 里
 *   按 `/qa/segment-detail.defects`（接口已按**未修复优先**排序）的第一条 `risk_id`
 *   现取 —— 与 `selectSegment` 给右栏选分析对象的口径**完全一致**。
 *   这条口径在 UI 上必须可见：本组件顶部的组标题写「分析对象 = 病害 {id} · {病名} · {桩号}」，
 *   三张卡的副标题也各自带「分析对象 = 病害 {id}」。
 *
 * ============================================================================
 * 与 `QdAnalysis.vue`（右栏那 5 张卡）的关系
 * ============================================================================
 * 图形口径与它**逐字一致**（雷达：6 轴 + `max=1` + polygon + 4 圈 + 面积填充 0.22；
 * 置信度：`xAxis.max = 1`、条长 = `max(0.02, 值)`、右侧读数 `(值×100).toFixed(1)%`），
 * 只是尺寸更小、并把数据源从**全局** `st.defectDetail` 换成**弹框自己那份**。
 *
 * 为什么不直接 `<QdAnalysis compact />`（那样才是零重复）：
 *   ① 它的 5 张卡在弹框的栅格里塞不下（底部那一行只有 ~200px 高，
 *      而它的雷达 120 + 置信度 102 + 文字 + 方案 + 演化 ≈ 520px）；
 *   ② 它读的是全局 `st.defectDetail` —— 而弹框要展示的是"**这一段的**第一条病害"，
 *      复用全局那份就会把右栏当前看的病害冒充成弹框的分析对象（口径直接错）。
 *   所以这里只复用 `QdCard` / `EChart` / `chartPalette` 与**同一套数据派生**
 *   （`demo.segmentModalCauseAxes` 等，映射函数与右栏共用），图表 option 按小尺寸重写。
 */
import { computed } from 'vue'

import { bizRtl } from '../../i18n/business'
import { chartMotion, withAlpha } from '../charts/chartPalette'
import EChart from '../charts/EChart.vue'
import QdCard from './QdCard.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

/** 分析对象（**一条病害**，不是路段）；零病害段为 null */
const target = computed(() => demo.segmentModalAnalysisDefect.value)
const pending = computed(() => demo.st.segmentModalDraft.pending)

/** 组标题里的完整口径：「分析对象 = 病害 9269120828668576 · Mesh cracking · K0+561」 */
const targetText = computed(() => {
  if (!target.value) return ''

  return t('qd.seg.cause.targetFull', {
    id: target.value.risk_id,
    disease: target.value.disease_name || t('qd.common.na'),
    stake: target.value.stake || t('qd.common.na'),
  })
})

/** 三张卡副标题里的短口径：「分析对象 = 病害 9269120828668576」 */
const targetShort = computed(() => (target.value
  ? t('qd.seg.cause.target', { id: target.value.risk_id })
  : ''))

const axes = computed(() => demo.segmentModalCauseAxes.value)
const confidence = computed(() => demo.segmentModalConfidence.value)
const plans = computed(() => demo.segmentModalPlans.value)
const resources = computed(() => demo.planResources.value)

/** 有没有任何一条数据被选中（四条都空 ⇒ 明确空态，不留空画布） */
const hasTarget = computed(() => Boolean(target.value) || axes.value.length > 0
  || confidence.value.length > 0 || plans.value.some((slot) => slot.plan))

// ---- ① 成因雷达（口径同 QdAnalysis：6 轴 max=1、polygon、4 圈、面积 0.22）----
const radarOption = computed(() => {
  const list = axes.value

  return (palette) => ({
    ...chartMotion(),
    tooltip: {
      trigger: 'item',
      confine: true,
      backgroundColor: palette.tooltipBg,
      borderColor: palette.tooltipBorder,
      borderWidth: 1,
      padding: [5, 9],
      textStyle: { color: palette.tooltipText, fontSize: 11, fontFamily: palette.fontFamily },
      extraCssText: 'border-radius:var(--qd-ctl-r,8px);',
      formatter: () => list
        .map((axis) => `${axis.label} ${(axis.value * 100).toFixed(1)}%`)
        .join('<br/>'),
    },
    radar: {
      indicator: list.map((axis) => ({ name: axis.label, max: 1 })),
      shape: 'polygon',
      splitNumber: 4,
      radius: '62%',
      center: ['50%', '54%'],
      axisNameGap: 4,
      axisName: { fontSize: 9.5, color: palette.axisLabel },
      axisLine: { lineStyle: { color: palette.splitLine, width: 1 } },
      splitLine: { lineStyle: { color: palette.splitLine, width: 1 } },
      splitArea: { show: false },
    },
    series: [
      {
        type: 'radar',
        symbol: 'circle',
        symbolSize: 4,
        lineStyle: { width: 1.4, color: palette.primary },
        itemStyle: { color: palette.primary },
        areaStyle: { color: withAlpha(palette.primary, 0.22) },
        data: [{ value: list.map((axis) => axis.value), name: t('qd.panel.radar.title') }],
      },
    ],
  })
})

// ---- ② 成因置信度（口径同 QdAnalysis：xAxis 0~1、条长 ≥2%、读数 (v×100).toFixed(1)%）----
const confidenceOption = computed(() => {
  const bars = confidence.value
  const names = bars.map((bar) => bar.label)
  const drawn = bars.map((bar) => Math.max(0.02, Number(bar.value) || 0))
  const raw = bars.map((bar) => Number(bar.value) || 0)
  const rtl = bizRtl.value

  return (palette) => ({
    ...chartMotion(),
    grid: { left: rtl ? 40 : 62, right: rtl ? 62 : 40, top: 2, bottom: 2, containLabel: false },
    xAxis: { type: 'value', min: 0, max: 1, inverse: rtl, show: false },
    yAxis: {
      type: 'category',
      data: names,
      inverse: true,
      position: rtl ? 'right' : 'left',
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel: { fontSize: 9.5, margin: 6, width: 56, overflow: 'truncate' },
    },
    series: [
      {
        type: 'bar',
        barWidth: 6,
        data: drawn.map((value) => ({
          value,
          itemStyle: {
            borderRadius: 4,
            color: {
              type: 'linear',
              x: 0,
              y: 0,
              x2: 1,
              y2: 0,
              colorStops: rtl
                ? [{ offset: 0, color: palette.primary }, { offset: 1, color: palette.primary2 }]
                : [{ offset: 0, color: palette.primary2 }, { offset: 1, color: palette.primary }],
            },
          },
        })),
        label: {
          show: true,
          position: rtl ? 'left' : 'right',
          fontSize: 9.5,
          color: palette.text,
          formatter: (params) => `${(raw[params.dataIndex] * 100).toFixed(1)}%`,
        },
      },
    ],
  })
})

/**
 * 选中的方案类型：这是**界面态**（哪一枚方案卡高亮 / 投入清单按哪一型展开），
 * 与右栏「三型方案」共用同一个 `st.selectedPlanType`（同一个选择，两处显示一致）。
 */
const pickPlan = (slot) => {
  st.selectedPlanType = slot.code
}
</script>

<template>
  <div class="qd-seg-cause" data-role="qd-seg-cause">
    <!-- ★ 组标题：把"这是病害级数据、分析对象是谁"写在最显眼的地方 -->
    <p class="qd-seg-cause-head">
      <b>{{ t('qd.seg.cause.title') }}</b>
      <span v-if="targetText" class="qd-seg-cause-target" data-role="qd-seg-cause-target">{{ targetText }}</span>
      <span v-else-if="pending" class="qd-seg-cause-target">{{ t('qd.common.loading') }}</span>
    </p>

    <div class="qd-seg-cause-grid">
      <!-- ① 成因雷达 -->
      <QdCard
        card-role="qd-panel-seg-cause-radar"
        body="chart"
        head-row
        :title="t('qd.panel.radar.title')"
      >
        <template #sub>{{ targetShort || t('qd.count.axes', { n: axes.length }) }}</template>
        <div class="qd-seg-chart" data-role="qd-seg-cause-radar" :data-axes="axes.length">
          <EChart
            v-if="axes.length >= 3"
            :option="radarOption"
            height="100%"
            :aria-label="t('qd.panel.radar.title')"
            :empty-text="t('qd.common.empty')"
          />
          <p v-else class="qd-empty">
            {{ pending ? t('qd.common.loading') : t('qd.seg.cause.empty') }}
          </p>
        </div>
      </QdCard>

      <!-- ② 成因置信度 -->
      <QdCard
        card-role="qd-panel-seg-cause-confidence"
        body="chart"
        head-row
        :title="t('qd.panel.confidence.title')"
      >
        <template #sub>{{ targetShort || t('qd.count.items', { n: confidence.length }) }}</template>
        <div class="qd-seg-chart" data-role="qd-seg-cause-confidence" :data-items="confidence.length">
          <EChart
            :option="confidenceOption"
            height="100%"
            :empty="!confidence.length && !pending"
            :aria-label="t('qd.panel.confidence.title')"
            :empty-text="t('qd.seg.cause.empty')"
          />
          <p v-if="pending && !confidence.length" class="qd-empty">{{ t('qd.common.loading') }}</p>
        </div>
      </QdCard>

      <!-- ③ 三型方案对比（金额/单价/耐久/PCI 增益全部是接口真值，前端不算） -->
      <QdCard
        card-role="qd-panel-seg-cause-plans"
        body="text"
        head-row
        :title="t('qd.seg.plans.title')"
      >
        <template #sub>{{ targetShort || t('qd.plan.noAmount') }}</template>

        <template v-if="hasTarget">
          <div class="qd-plan-grid qd-seg-plan-grid" data-role="qd-seg-plan-grid">
            <button
              v-for="slot in plans"
              :key="slot.code"
              type="button"
              class="qd-plan-card"
              :class="{ 'is-active': st.selectedPlanType === slot.code, 'is-missing': !slot.plan }"
              :data-plan-type="slot.code"
              data-role="qd-plan-card"
              :data-selected="st.selectedPlanType === slot.code ? 'true' : 'false'"
              :aria-pressed="st.selectedPlanType === slot.code ? 'true' : 'false'"
              @click="pickPlan(slot)"
            >
              <span class="qd-plan-name">{{ slot.label }}</span>
              <span v-if="slot.amount !== null" class="qd-plan-amount">{{ fmtNum(slot.amount) }} <em>{{ t('qd.unit.qar') }}</em></span>
              <span v-else class="qd-plan-amount is-missing">{{ t('qd.plan.noAmount') }}</span>
              <span class="qd-seg-plan-meta">
                <span v-if="slot.unit_cost !== null">{{ t('qd.plan.unitCost') }} {{ fmtNum(slot.unit_cost) }}{{ slot.unit ? `/${slot.unit}` : '' }}</span>
                <span v-if="slot.durability_years !== null">{{ t('qd.plan.durability') }} {{ t('qd.plan.years', { n: fmtNum(slot.durability_years, 1) }) }}</span>
                <span v-if="slot.pci_gain !== null">{{ t('qd.plan.pciGain') }} +{{ fmtNum(slot.pci_gain, 1) }}</span>
              </span>
            </button>
          </div>

          <!-- 四类投入：来自 `ref-dict.plans[].resources`（所选方案类型那一条） -->
          <p v-if="resources.length" class="qd-res-title">{{ t('qd.plan.resources') }}</p>
          <div v-if="resources.length" class="qd-res-grid qd-seg-res-grid" data-role="qd-seg-plan-resources">
            <div v-for="group in resources" :key="group.key" class="qd-res-group">
              <span class="qd-res-head">{{ group.label }}</span>
              <ul>
                <li v-for="row in group.rows" :key="`${group.key}-${row.name}`">
                  <span class="qd-res-name">{{ row.name }}</span>
                  <span class="qd-res-qty">{{ fmtNum(row.qty) }}<em v-if="row.unit"> {{ row.unit }}</em></span>
                </li>
              </ul>
            </div>
          </div>
        </template>

        <p v-else class="qd-empty">
          {{ pending ? t('qd.common.loading') : t('qd.seg.cause.empty') }}
        </p>
      </QdCard>
    </div>
  </div>
</template>

<style scoped>
.qd-seg-cause {
  display: flex;
  flex-direction: column;
  min-height: 0;
  gap: 4px;
}

/* 组标题：把「病害级」与「分析对象 = 病害 N 号」写在卡片组的正上方（口径必须可见） */
.qd-seg-cause-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 0;
  font-size: 11px;
  color: var(--qd-sub);
}

.qd-seg-cause-head b {
  font-family: var(--font-heading);
  font-size: 12px;
  color: var(--qd-ink);
}

.qd-seg-cause-target {
  font-size: 10.5px;
  color: var(--qd-sub);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* 三张卡并排，各自吃掉组内的剩余高度 */
.qd-seg-cause-grid {
  flex: 1 1 auto;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

/* 方案卡：三条竖向排列（卡片窄，三列并排会把金额挤断行） */
.qd-seg-plan-grid {
  flex-direction: column;
  gap: 4px;
}

.qd-seg-plan-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 8px;
  font-size: 9.5px;
  color: var(--qd-sub);
}

/* 投入清单：4 组尽量一行放下（窄的时候自动换行——auto-fit，不写死列数） */
.qd-seg-res-grid {
  grid-template-columns: repeat(auto-fit, minmax(54px, 1fr));
}
</style>
