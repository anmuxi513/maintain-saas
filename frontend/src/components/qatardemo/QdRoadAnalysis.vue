<script setup>
/**
 * 右栏「路网分析」（第二轮新增）—— 随左栏「路网功能」标签显示。
 *
 * 三个模块（规格书 §5 路网功能）：
 *   ① 综合评分构成：病害数 / PCI / LCMS / 综合 四项分项（`/qa/road-list` 真值，当前道路优先）
 *   ② 等级分布：优 / 良 / 中 / 次 / 差（`/qa/dashboard.grades` 1020 段）
 *   ③ 分数分档区间表：分档基准 + 区间 + 落在该档的**路数**
 *      —— 阈值口径与地图色带上色**同一套**（`useQatarLayers.TIER_RULES` / `tierOf`），
 *         所以切顶栏「上色口径」下拉时，这张表与地图颜色是一起变的。
 *   ④ **LCMS 病种雷达（第三轮新增）**：`/qa/lcms-radar?road_name=` 的 6 轴病种占比
 *      （车辙 / 纵向裂缝 / 剥落 / 沉陷 / 横向裂缝 / 龟裂，取占比最高的 6 个），
 *      数值 = 该路在 `qa_lcms_disease_count` 的占比（0~1）；组件沿用 `EChart`，
 *      颜色一律来自 `chartPalette`（函数形式 option，主题切换自动换色）。
 *
 * 说明文案口径（规格书 §2）：页面只出现**字段名 / 数值 / 单位 / 枚举名**，
 * 不写"这张表讲什么/数据来自哪"的解释句 —— 卡片副标题一律只放结果数据。
 */
import { computed } from 'vue'

import { chartMotion, withAlpha } from '../charts/chartPalette'
import EChart from '../charts/EChart.vue'
import QdCard from './QdCard.vue'
import QdLcmsChart from './QdLcmsChart.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t } = demo

const scoreBars = computed(() => demo.roadScoreBars.value)
const gradeBars = computed(() => demo.gradeBars.value)
const tiers = computed(() => demo.tierRows.value)
const road = computed(() => demo.currentRoadRow.value)
const basis = computed(() => demo.colorBasis.key)

// ---- ③ 路段 LCMS 评分（第四轮从底部搬到右栏）----
/** 8 条路的 `score_lcms`（升序 = 最差在最上；右上角按钮可切降序） */
const roadLcmsBars = computed(() => demo.roadLcmsBars.value)
const order = computed(() => demo.st.ui.lcmsSort)
const roadLcmsSub = computed(() => t('qd.lcms.sub', {
  n: roadLcmsBars.value.length,
  w: demo.roadLcmsWarnCount.value,
}))

/** 分项最大值：分项都是 0~100 的分数（接口口径），用 100 作刻度，条形长度可横向比较 */
const scoreMax = 100
const gradeMax = computed(() => Math.max(...gradeBars.value.map((g) => g.count), 1))
const gradeTotal = computed(() => gradeBars.value.reduce((sum, g) => sum + g.count, 0))

const scoreWidth = (value) => `${Math.max(2, Math.min(100, Number(value) || 0)).toFixed(1)}%`
const gradeWidth = (value) => `${Math.max(2, ((Number(value) || 0) / gradeMax.value) * 100).toFixed(1)}%`

// ---- ④ LCMS 病种雷达（第三轮）----
const radarAxes = computed(() => demo.lcmsRadarAxes.value)
const radarRaw = computed(() => demo.st.lcmsRadar || null)
const radarSub = computed(() => t('qd.panel.lcmsRadar.sub', {
  score: fmtNum(radarRaw.value?.lcms_score),
  n: radarAxes.value.length,
}))

/**
 * 雷达 option：轴值就是接口给的占比（0~1），**不做任何归一化/放大**
 * （放大到 max=1 的半径上等比例画，所以面积大小可直接横向比较）。
 */
const radarOption = computed(() => {
  const list = radarAxes.value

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
        .map((axis) => `${axis.name} ${(axis.value * 100).toFixed(2)}%`)
        .join('<br/>'),
    },
    radar: {
      indicator: list.map((axis) => ({ name: axis.name, max: 1 })),
      radius: '66%',
      center: ['50%', '53%'],
      /* 极简：不留图例；轴线/网格线都退到最淡一档（palette.splitLine = --hud-border），
         交替底色去掉（图表背景保持透明，卡片自己已有底），轴名统一 10px / --qd-sub 字色。 */
      axisLine: { lineStyle: { color: palette.splitLine, width: 1 } },
      splitLine: { lineStyle: { color: palette.splitLine, width: 1 } },
      splitArea: { show: false },
      axisName: { color: palette.axisLabel, fontSize: 10 },
    },
    series: [
      {
        name: t('qd.panel.lcmsRadar.title'),
        type: 'radar',
        symbolSize: 3,
        lineStyle: { width: 1.6, color: palette.primary2 },
        itemStyle: { color: palette.primary2 },
        areaStyle: { color: withAlpha(palette.primary2, 0.22) },
        emphasis: { focus: 'none' },
        data: [{ value: list.map((axis) => axis.value), name: radarRaw.value?.road_name || '' }],
      },
    ],
  })
})
</script>

<template>
  <div class="qd-stack">
    <!-- ① 综合评分构成 -->
    <QdCard card-role="qd-panel-score" body="chart" :title="t('qd.panel.score.title')">
      <template #sub>
        {{ road?.display_name || t('qd.common.na') }}
        <template v-if="road"> · {{ fmtNum(road.score_final) }}</template>
      </template>
      <ul v-if="scoreBars.length" class="qd-bars">
        <li v-for="bar in scoreBars" :key="bar.key" class="qd-bar-row">
          <span class="qd-bar-label">{{ bar.label }}</span>
          <span class="qd-bar-track"><i :style="{ width: scoreWidth(bar.num) }" /></span>
          <span class="qd-bar-value">{{ fmtNum(bar.num) }}</span>
        </li>
      </ul>
      <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
    </QdCard>

    <QdCard card-role="qd-panel-grades" body="chart" :title="t('qd.panel.grades.title')">
      <template #sub>{{ t('qd.road.segmentCount', { n: gradeTotal }) }}</template>
      <ul v-if="gradeBars.length" class="qd-bars">
        <li v-for="bar in gradeBars" :key="bar.key" class="qd-bar-row">
          <span class="qd-bar-label">{{ bar.label }}</span>
          <span class="qd-bar-track"><i :style="{ width: gradeWidth(bar.count) }" /></span>
          <span class="qd-bar-value">{{ bar.count }}</span>
        </li>
      </ul>
      <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
    </QdCard>

    <!-- ③ ★ 路段 LCMS 评分（**第四轮从底部搬到这里**，设计定稿 §4.1 第 3 项）
         横向条形图：8 条路 `score_lcms` 升序、底部数值轴、< 70 警示色。
         右上角保留升/降序切换（`qd-lcms-sort`，默认 asc = 最差的路段在最上）。
         ⚠️ 口径**固定** `score_lcms`：不跟随顶栏「上色口径」，否则就不是"路段 LCMS 评分"了。 -->
    <QdCard card-role="qd-panel-road-lcms" body="chart" head-row :title="t('qd.lcms.title')">
      <template #sub>{{ roadLcmsSub }}</template>
      <template #head>
        <button
          type="button"
          class="qd-sort-btn"
          data-role="qd-lcms-sort"
          :data-order="order"
          :title="`${t('qd.lcms.sortTitle')} · ${order === 'asc' ? t('qd.lcms.sortAsc') : t('qd.lcms.sortDesc')}`"
          @click="demo.toggleLcmsSort()"
        >
          <!-- ★ 第六轮：按钮上只留「箭头 + 短文案（升序/降序）」——
               原来放的是「升序（差在前）」，7 个字把这个 380px 宽的卡头挤到换行
               （标题 8 字 + 副标题 13 字 + 按钮 7 字）。长文案改挂到 title（tooltip）。 -->
          <i aria-hidden="true">{{ order === 'asc' ? '↑' : '↓' }}</i>{{ order === 'asc' ? t('qd.lcms.sortAscShort') : t('qd.lcms.sortDescShort') }}
        </button>
      </template>
      <QdLcmsChart
        :data="roadLcmsBars"
        fixed-basis="lcms"
        height="168px"
      />
    </QdCard>

    <!-- ④ 分数分档区间表
         ★第八轮：计数单位改成**段数**（地图上色是按 1020 个段铺的；用"路数"做图例解释不了
         地图上的颜色，而且改成段之后切「综合评分」与右栏「等级分布」卡逐档完全一致）。 -->
    <QdCard card-role="qd-panel-tiers" body="table" :title="t('qd.panel.tiers.title')">
      <template #sub>{{ t('qd.tier.basis', { basis: t(`qd.color.${basis}`) }) }}</template>
      <table v-if="tiers.length" class="qd-table">
        <thead>
          <tr>
            <th>{{ t('qd.tier.level') }}</th>
            <th>{{ t('qd.tier.range') }}</th>
            <th class="qd-num">{{ t('qd.tier.segments') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in tiers" :key="row.tier">
            <td>
              <i class="qd-tier-chip" :data-tier="row.tier" />
              {{ row.label }}
            </td>
            <td class="mono">{{ row.range }}</td>
            <td class="qd-num">{{ row.count }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
    </QdCard>

    <!-- ④ LCMS 病种雷达（第三轮）：6 轴 = 该路 LCMS 主要病种占比（0~1）
         —— 仍是**路网侧**的内容（该路的 LCMS 病种构成），不是病害级分析。 -->
    <QdCard card-role="qd-panel-lcms-radar" body="chart" :title="t('qd.panel.lcmsRadar.title')">
      <template #sub>{{ radarSub }}</template>
      <div
        class="qd-lcms-radar"
        data-role="qd-lcms-radar"
        :data-axes="radarAxes.length"
        :data-road="radarRaw?.road_name || ''"
        :data-score="radarRaw?.lcms_score ?? ''"
      >
        <!-- ★ 轴数 < 3 时**不初始化 ECharts**：ECharts 的 radarLayout 在
             `indicator` 为空数组时会走到 `points[idx].push(...)`，而 `points[idx]`
             根本没被填过 ⇒ 直接抛 `Cannot read properties of undefined (reading 'push')`
             （实测：开屏取数那一瞬间 `loading=true` + `axes=[]` 就会命中，
             会被验收脚本的「无未捕获 JS 异常」判红）。所以要等接口给了轴再挂图表。 -->
        <EChart
          v-if="radarAxes.length >= 3"
          class="qd-lcms-radar-chart"
          :option="radarOption"
          height="164px"
          :loading="Boolean(demo.st.loading.lcmsRadar)"
          :aria-label="t('qd.panel.lcmsRadar.title')"
          :empty-text="t('qd.common.empty')"
          :loading-text="t('qd.common.loading')"
        />
        <p v-else class="qd-empty">
          {{ demo.st.loading.lcmsRadar ? t('qd.common.loading') : t('qd.common.empty') }}
        </p>
      </div>
    </QdCard>
  </div>
</template>

<style scoped>
/* ★ 第五轮：卡头（`.qd-card-head`）现在由 QdCard.vue 渲染，**不再是本组件模板里的元素**
   ⇒ scoped 选择器打不到它（scoped 只给子组件根节点带父作用域 id）。所以
   「卡头一行排 + 给右上角折叠箭头让位」这两条已迁到 QatarDemoHud.vue 的全局块
   （`.qd-card-head.is-row`），本文件不再重复声明。 */

/* 档位色块：与地图路网色带、路网行徽标同一套色。
   ★第八轮：分数类口径的档位是后端 5 档等级（优/良/中/次/差，JTG 5210），
   所以这里多了 5 个 grade 键；非分数口径（病害数 / 交通疏导）仍是三档颜色名。 */
.qd-tier-chip {
  display: inline-block;
  width: 9px;
  height: 9px;
  margin-inline-end: 4px;
  border-radius: 2px;
  background: #94a3b8;
}
.qd-tier-chip[data-tier='excellent'] { background: #17993f; }
.qd-tier-chip[data-tier='good'] { background: #45c75c; }
.qd-tier-chip[data-tier='fair'] { background: #f5c111; }
.qd-tier-chip[data-tier='poor'] { background: #f57714; }
.qd-tier-chip[data-tier='bad'] { background: #e33029; }
.qd-tier-chip[data-tier='green'] { background: #22c55e; }
.qd-tier-chip[data-tier='yellow'] { background: #f59f00; }
.qd-tier-chip[data-tier='red'] { background: #f03e3e; }
</style>
