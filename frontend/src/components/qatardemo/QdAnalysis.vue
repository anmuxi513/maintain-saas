<script setup>
/**
 * 鍙虫爮銆岀梾瀹崇骇鍒嗘瀽銆? 涓ā鍧楋紙P6 鍓?5 椤癸級锛氭垚鍥犻浄杈?/ 缃俊搴︽潯 / 置信度条 / 涓夊瀷鏂规涓庨€犱环 / 1 骞存紨鍖栥€? * 数据全部来自 `/qa/defect-detail`（radar / confidence / cause_text / plans / evolution锛? * 涓?`/qa/ref-dict`锛堟垚鍥犵淮搴︽湰鍦板寲鍚嶃€佹柟妗堝洓绫绘姇鍏ャ€佹柟妗堢被鍨嬪悕锛夆€斺€?鍓嶇鍙仛鏄犲皠涓庣敾鍥俱€? *
 * 寮规閲岀殑銆屽彸渚у垎鏋愩€嶄篃澶嶇敤鏈粍浠讹紙`compact` 鍙奖鍝嶅竷灞€瀵嗗害锛屼笉鏀逛换浣曞彛寰勶級銆? */
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import { bizRtl, bizT } from '../../i18n/business'
import { chartMotion, withAlpha } from '../charts/chartPalette'
import EChart from '../charts/EChart.vue'
import QdCard from './QdCard.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const props = defineProps({
  compact: { type: Boolean, default: false },
})

const demo = useQatarDemo()
const { t, st } = demo

const radar = computed(() => demo.radarAxes.value)

/**
 * ① 成因雷达（ECharts radar 坐标系）。形状 / 刻度还原口径：
 *   · 6 轴、每轴 `max = 1` —— 与旧 SVG 的 `max: 1` 一致（雷达面积偏小是**原样保留**的特征，不是缩放 bug）；
 *   · 4 圈网格（旧版 rings = .25/.5/.75/1 ⇒ ECharts `splitNumber = 4`）；
 *   · 多边形网格 + 折点圆（旧版 r=2.2 ⇒ 直径 4.4）、面积填充 ≈ 旧版 rgba(30,64,175,.22)。
 * 数据仍取 `demo.radarAxes`（dims/values 来自 /qa/defect-detail.radar），前端不改任何数值。
 */
const radarOption = computed(() => {
  const axes = radar.value
  const indicator = axes.map((axis) => ({ name: axis.label, max: 1 }))
  const values = axes.map((axis) => Number(axis.value) || 0)

  return (palette) => ({
    // 动效统一走 chartMotion()：320ms + 尊重 prefers-reduced-motion（全项目同一口径）
    ...chartMotion(),
    tooltip: { trigger: 'item', confine: true },
    radar: {
      indicator,
      shape: 'polygon',
      splitNumber: 4,
      // 旧版是 260×200 viewBox 等比缩放到卡片宽（半径 56 单位 ≈ 容器短边的 30%）
      radius: '64%',
      center: ['50%', '53%'],
      axisNameGap: 4,
      /* 极简：轴名统一 10px、字色取 --qd-sub（palette.axisLabel = --hud-muted）；
         轴线与网格线都退到最淡的一档（palette.splitLine = --hud-border），不留交替底色。 */
      axisName: { fontSize: 10, color: palette.axisLabel },
      axisLine: { lineStyle: { color: palette.splitLine, width: 1 } },
      splitLine: { lineStyle: { color: palette.splitLine, width: 1 } },
      splitArea: { show: false },
    },
    series: [
      {
        type: 'radar',
        symbol: 'circle',
        symbolSize: 4.4,
        lineStyle: { width: 1.4, color: palette.primary },
        itemStyle: { color: palette.primary },
        areaStyle: { color: withAlpha(palette.primary, 0.22) },
        data: [{ value: values, name: t('qd.panel.radar.title') }],
      },
    ],
  })
})

const confidence = computed(() => demo.confidenceBars.value)

/**
 * ② 成因置信度条形图（横向条）。还原口径：
 *   · 条的**长度**用旧版的 `Math.max(2, 值×100)%`（不足 2% 也给一段可见的最小长度）；
 *   · 右侧读数是旧版的 `(值×100).toFixed(1) + '%'` —— 那处**没有** 2% 下限（旧版两处口径本就不同，保持原样）；
 *   · 条身是「亮 → 主色」的横向渐变（旧版 linear-gradient(90deg,#3b82f6,#1e40af)）+ 胶囊圆角；
 *   · 旧版阿拉伯语下这一行会随 `dir=rtl` 镜像（CSS grid 翻转），这里按 bizRtl 用 position/inverse 复现。
 */
const confidenceOption = computed(() => {
  const bars = confidence.value
  const names = bars.map((bar) => bar.label)
  // 绘制值：不足 2% 抬到 2%（只影响条长，不影响读数）
  const drawn = bars.map((bar) => Math.max(0.02, Number(bar.value) || 0))
  const raw = bars.map((bar) => Number(bar.value) || 0)
  const rtl = bizRtl.value
  // 极简：坐标轴字号统一 10px（不再随 compact 变）
  const fontSize = 10

  return (palette) => ({
    // 动效统一走 chartMotion()：320ms + 尊重 prefers-reduced-motion（全项目同一口径）
    ...chartMotion(),
    grid: {
      // 左侧留给类目名（旧版固定 66px 列 + 省略号），右侧留给读数（旧版固定 40px 列）
      left: rtl ? 44 : 70,
      right: rtl ? 70 : 44,
      top: 2,
      bottom: 2,
      containLabel: false,
    },
    xAxis: { type: 'value', min: 0, max: 1, inverse: rtl, show: false },
    yAxis: {
      type: 'category',
      data: names,
      inverse: true, // 第一条在最上面，与旧版列表顺序一致
      position: rtl ? 'right' : 'left',
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel: {
        fontSize,
        margin: 6,
        width: 62,
        overflow: 'truncate', // 旧版 .qd-bar-label 是 nowrap + ellipsis
      },
    },
    series: [
      {
        type: 'bar',
        barWidth: 7, // 旧版进度条高度 7px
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
          fontSize,
          color: palette.text,
          // 读数与旧版逐字一致：(值 × 100) 保留 1 位小数 + '%'
          formatter: (params) => `${(raw[params.dataIndex] * 100).toFixed(1)}%`,
        },
      },
    ],
  })
})

/** 置信度卡的容器高度：按行数算（旧版是 6 行 + 行距自然撑开，此处等价给一个确定高度） */
const confidenceHeight = computed(() =>
  Math.max(48, confidence.value.length * (props.compact ? 17 : 20))
)

const evolution = computed(() => demo.evolution.value)

/**
 * ⑤ 未来 1 年演化（4 条情景线）。还原口径：
 *   · 旧版用 `makeScale(所有线的全部值)` —— **一套整体 min-max 归一化**给 4 条线共用；
 *     ECharts 的等价写法是单个 yAxis 且 `min:'dataMin'` / `max:'dataMax'`，逐点形状完全一致；
 *   · 旧版只有 3/4 分位的竖虚线且没有轴标签；这里补上月标签
 *     （月份本来就在 `evolution.months` 里，词条复用既有的 `qd.evo.month`）；
 *   · 图例在下方、只有情景名（与旧版 .qd-legend 的信息量一致）。
 */
const evolutionOption = computed(() => {
  const evo = evolution.value
  const months = evo?.months || []
  const lines = evo?.lines || []
  const axisLabels = months.map((m) => t('qd.evo.month', { m }))
  const count = months.length
  // 竖虚线位置与旧版 evolutionTicks 同一组
  const tickKeep = new Set(
    count ? [0, Math.floor((count - 1) / 3), Math.floor(((count - 1) * 2) / 3), count - 1] : []
  )

  return (palette) => ({
    // 动效统一走 chartMotion()：320ms + 尊重 prefers-reduced-motion（全项目同一口径）
    ...chartMotion(),
    /* 极简：底部图例整行去掉（用户要求不展示底部图例/说明），那 20px 全部还给图形区；
       底部仍留 18px 给月份类目标签（轴标签是读数必需，不算"底部的说明"）。 */
    grid: { left: 2, right: 8, top: 6, bottom: 18, containLabel: false },
    legend: { show: false },
    tooltip: { trigger: 'axis', confine: true },
    xAxis: {
      type: 'category',
      data: axisLabels,
      boundaryGap: false,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { fontSize: 10, interval: (index) => tickKeep.has(index), hideOverlap: true },
      // 旧版只有竖虚线，没有横网格
      splitLine: {
        show: true,
        interval: (index) => tickKeep.has(index),
        lineStyle: { color: palette.splitLine, type: [3, 4], width: 1 },
      },
    },
    yAxis: {
      type: 'value',
      min: 'dataMin', // ★ 与旧版 makeScale(全年所有值) 等价：一套整体 min-max
      max: 'dataMax',
      show: false,
      splitLine: { show: false },
    },
    series: lines.map((line, index) => ({
      name: line.label,
      type: 'line',
      smooth: false,
      symbol: 'circle',
      symbolSize: 3,
      lineStyle: {
        width: 1.7,
        color: palette.series[index % palette.series.length],
        type: line.dashed ? 'dashed' : 'solid',
      },
      itemStyle: { color: palette.series[index % palette.series.length] },
      data: line.values,
    })),
  })
})

const planSlots = computed(() => demo.planSlots.value)
const resources = computed(() => demo.planResources.value)
const resourceOwner = computed(() => demo.planResourceOwner.value)
const causeText = computed(() => demo.causeText.value)

const pickPlan = (slot) => {
  st.selectedPlanType = slot.code
}

// ---------------------------------------------------------------------------
// 鈽?鍒嗘瀽鐩爣鍙樺寲 鈫?鏂规鍗＄殑銆屾敞鎰忋€嶅姩鏁堬紙2026-09-20锛?//
// 现状：右栏这 5 涓ā鍧椾細闅忛€変腑鐥呭锛坄st.activeDefectRiskId`锛夋垨閫変腑璺锛坄st.activeSegment`锛?// 鏁寸墖鎹㈡暟鎹紝浣嗘崲鐨勬椂鍊欓〉闈㈡槸"静默替换"鈥斺€斿挨鍏?涓夊瀷鏂规"鍗￠噷鐨勯€変腑鎬侊紙is-active），
// 鐩爣涓€鍙樺氨鍙兘钀藉埌鍙︿竴寮犲崱涓婏紝浜虹溂寰堥毦瀵熻銆?// 杩欓噷缁欎竴涓?*涓€娆?0.78s** 鐨勬敞鎰忓姩鏁堬紙鍙棯涓€娆°€佷笉寰幆锛夛紝骞跺湪鍗＄墖涓婅ˉ `data-selected` 閿氱偣锛?// 渚夸簬涓婂眰鑴氭湰鏂█"鍝紶鏂规鍗℃槸褰撳墠閫変腑"銆?// 鍙ｅ緞锛氫笉鍔ㄤ换浣曟暟鎹€佷笉鍋氫换浣曢噸绠楋紝鍙姞瑙嗚鍙嶉銆?// ---------------------------------------------------------------------------
const notice = ref(false)
let noticeTimer = null

const motionReduced = () => {
  try {
    return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch (error) {
    return false
  }
}

watch(
  () => `${st.activeDefectRiskId || ''}|${st.activeSegment || ''}`,
  (value) => {
    if (!value.replace('|', '') || motionReduced()) return

    notice.value = true
    if (noticeTimer) window.clearTimeout(noticeTimer)
    noticeTimer = window.setTimeout(() => {
      notice.value = false
      noticeTimer = null
    }, 820)
  }
)

onBeforeUnmount(() => {
  if (noticeTimer) window.clearTimeout(noticeTimer)
})
</script>

<template>
  <div class="qd-stack" :class="{ 'is-compact': compact }">
    <!-- 鈶?成因雷达 -->
    <QdCard card-role="qd-panel-radar" body="chart" :title="t('qd.panel.radar.title')">
      <template #sub>{{ t('qd.count.axes', { n: radar.length }) }}</template>
      <!-- 图表本体：ECharts；容器高度用 aspect-ratio + max-height 复现旧 SVG 的
           「等比缩放、最高 190px」观感（ECharts 需要容器有确定高度） -->
      <div class="qd-radar-wrap" :class="{ 'is-compact': compact }">
        <EChart
          :option="radarOption"
          :empty="!radar.length"
          :aria-label="t('qd.panel.radar.title')"
          :empty-text="t('qd.common.empty')"
        />
      </div>
    </QdCard>

    <!-- 鈶?缃俊搴︽潯 -->
    <QdCard card-role="qd-panel-confidence" body="chart" :title="t('qd.panel.confidence.title')">
      <template #sub>{{ t('qd.count.items', { n: confidence.length }) }}</template>
      <!-- 图表本体：ECharts 横向条（类目名在左、读数在右端）。
           高度按行数由 confidenceHeight 给出（旧版是 6 行 flex 列表自然撑开）。 -->
      <EChart
        :option="confidenceOption"
        :height="confidenceHeight"
        :empty="!confidence.length"
        :aria-label="t('qd.panel.confidence.title')"
        :empty-text="t('qd.common.empty')"
      />
    </QdCard>

    <!-- 鈶?文字成因 -->
    <QdCard card-role="qd-panel-cause" body="text" :title="t('qd.panel.cause.title')">
      <template #sub>{{ st.defectDetail?.defect?.disease_name || '' }}</template>
      <p v-if="causeText" class="qd-cause-text">{{ causeText }}</p>
      <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
    </QdCard>

    <!-- 鈶?涓夊瀷鏂规 + 造价 + 四类投入 -->
    <QdCard card-role="qd-panel-plans" body="text" :title="t('qd.panel.plans.title')">
      <template #sub>{{ t('qd.panel.plans.sub') }}</template>
      <div class="qd-plan-grid" :class="{ 'is-notice': notice }" data-role="qd-plan-grid">
        <button
          v-for="slot in planSlots"
          :key="slot.code"
          type="button"
          class="qd-plan-card"
          :class="{ 'is-active': st.selectedPlanType === slot.code, 'is-missing': !slot.plan }"
          :data-plan-type="slot.code"
          :data-role="'qd-plan-card'"
          :data-selected="st.selectedPlanType === slot.code ? 'true' : 'false'"
          :aria-pressed="st.selectedPlanType === slot.code ? 'true' : 'false'"
          @click="pickPlan(slot)"
        >
          <span class="qd-plan-name">{{ slot.label }}</span>
          <span v-if="slot.amount !== null" class="qd-plan-amount">{{ fmtNum(slot.amount) }} <em>{{ t('qd.unit.qar') }}</em></span>
          <span v-else class="qd-plan-amount is-missing">{{ t('qd.plan.noAmount') }}</span>
          <span v-if="slot.unit_cost !== null" class="qd-plan-meta">{{ t('qd.plan.unitCost') }} {{ fmtNum(slot.unit_cost) }}{{ slot.unit ? `/${slot.unit}` : '' }}</span>
          <span v-if="slot.durability_years !== null" class="qd-plan-meta">{{ t('qd.plan.durability') }} {{ t('qd.plan.years', { n: fmtNum(slot.durability_years, 1) }) }}</span>
          <span v-if="slot.pci_gain !== null" class="qd-plan-meta">{{ t('qd.plan.pciGain') }} +{{ fmtNum(slot.pci_gain, 1) }}</span>
        </button>
      </div>

      <p class="qd-res-title">
        {{ t('qd.plan.resources') }}
        <span v-if="resourceOwner">{{ demo.pickLang(resourceOwner.name) }}</span>
      </p>
      <div v-if="resources.length" class="qd-res-grid">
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
      <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
    </QdCard>

    <QdCard card-role="qd-panel-evolution" body="chart" :title="t('qd.panel.evolution.title')">
      <template #sub>{{ t('qd.count.lines', { n: evolution?.lines?.length || 0 }) }}</template>
      <!-- 图表本体：ECharts（4 条情景线 + 底部图例）。
           容器高度 = 旧版 svg(108) + 图例行，因为 ECharts 把轴与图例都画进画布，
           容器要承接旧版 svg + 图例两者占的竖直空间。 -->
      <div class="qd-chart-wrap" :class="{ 'is-compact': compact }">
        <EChart
          :option="evolutionOption"
          :empty="!evolution"
          :aria-label="t('qd.panel.evolution.title')"
          :empty-text="t('qd.common.empty')"
        />
      </div>
    </QdCard>
  </div>
</template>

<style scoped>
/* ---------------------------------------------------------------------------
   图表容器尺寸（ECharts 需要容器有确定高度；旧版是 SVG，靠自身 viewBox 撑）
   · .qd-radar-wrap：复现旧 .qd-radar 的 `width:100% / height:auto / max-height:190px`
     —— 等比缩放到卡片宽、最高 190px；弹框（compact）下 120px（旧 .qd-modal .qd-radar）。
   · .qd-chart-wrap：旧版演化卡是 svg(108px) + .qd-axis / .qd-legend 两个兄弟行，
     ECharts 把轴与图例都画进同一张画布，所以容器高度取两者合计（≈138px），卡片总高基本不变；
     弹框下按旧 .qd-modal .qd-chart(62px) + 图例折算为 100px。
   类名沿用既有的 qd-chart-wrap（全局规则仍在，这里只补高度），不动卡片本身。
   --------------------------------------------------------------------------- */
.qd-radar-wrap {
  width: 100%;
  aspect-ratio: 260 / 200;
  max-height: 190px;
}

.qd-radar-wrap.is-compact {
  aspect-ratio: auto;
  height: 120px;
  max-height: 120px;
}

.qd-chart-wrap {
  height: 138px;
}

.qd-chart-wrap.is-compact {
  height: 100px;
}
/* 鍒嗘瀽鐩爣锛堢梾瀹?/ 璺锛夊彉鍖栨椂锛岃"当前选中的那张方案卡"闂竴娆★紙0.78s锛屼笉寰幆锛夈€?   鍙姩 box-shadow：不改卡片尺寸（flex 缃戞牸涓庢棦鏈?.qd-plan-card 瑙勫垯涓€琛屾湭鍔級锛?   缁撴潫鍚庢濂藉洖鍒版棦鏈?.qd-plan-card.is-active 鐨勯潤鎬侀€変腑鎬併€?   无障碍：动画写在 @media (prefers-reduced-motion: no-preference) 鍐?鈥斺€?   瑕佹眰銆屽噺灏戝姩鏁堛€嶆椂鍙墿闈欐€?is-active锛堝彲杈ㄨ瘑搴︿笉渚濊禆鍔ㄧ敾锛夈€
*/
/* 2026-09-22 事故残留修复：上面那句注释描述的 @media 动效整块在截断中丢失，
   而模板里的 `.qd-plan-grid.is-notice` 绑定与 notice/watch 机制都还在 —— 属于"有调用没实现"。
   这里按原意图逐字补回（与 QdSegmentPanels.vue 的 qd-slice-notice 同一套写法与同色）。 */
@media (prefers-reduced-motion: no-preference) {
  /* 第六轮「选中/聚焦统一」：提示环不再写死 rgba(59,130,246,…) 这层半透明蓝，
     改用 `.qd-root` 里的控件令牌 `--qd-ctl-ring`（强调色系、深浅两套主题自动跟随）。
     环的"淡入淡出"用 color-mix 与原色混合算 alpha（与 --qd-ctl-on-bd 同一套写法），
     所以既没有写死色，也保留了 0.78s 的呼吸节奏。 */
  @keyframes qd-plan-notice {
    0% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--qd-ctl-ring) 0%, transparent); }
    28% { box-shadow: 0 0 0 3px var(--qd-ctl-ring); }
    60% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--qd-ctl-ring) 55%, transparent); }
    100% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--qd-ctl-ring) 0%, transparent); }
  }

  .qd-plan-grid.is-notice .qd-plan-card.is-active {
    animation: qd-plan-notice 0.78s ease-out 1;
  }
}
</style>
