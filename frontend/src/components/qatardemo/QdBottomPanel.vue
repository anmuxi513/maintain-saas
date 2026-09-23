<script setup>
/**
 * 底部面板（`data-role="qd-bottom"` 里的那张卡）—— ★ 第四轮重做：**按左栏标签切换内容**。
 *
 * ============================================================================
 * 设计定稿 §3 的归属表（改之前先读，这是本轮用户投诉的第 3 条）
 * ============================================================================
 *   左栏标签        底部展示                        数据
 *   路网功能        桩号病害曲线                      /qa/stake-curve（58 个桩号点）
 *   病害功能        桩号病害曲线（序列随子标签切换）  AI = 同上；人工巡检 = /qa/manual-list 按百米桩聚合
 *   设施功能        设施类别分布（横向条形图）        /qa/facility-summary（11 类）
 *
 * ★ 与第三轮的两处根本差别：
 *   ① **不再是"LCMS ⇄ 桩号曲线"二选一** ——"路段 LCMS 评分"整体搬到右栏「路网功能」
 *      （见 `QdRoadAnalysis.vue` 第 3 块）。用户原话："路段 LCMS 评分做错了，
 *      它不是和桩号曲线一起展示的，路网就展示桩号"；
 *   ② **三态各自一个容器**（`qd-bottom-stake` / `qd-bottom-facility`），
 *      切换时另一个从 DOM 里移除（不是隐藏）—— 底部高度固定 216px，不随内容变。
 *
 * 面板头一律"标题 + 结果数据"（类目数 / 峰值 / 合计），不写解释句（§2 的口径）。
 */
import { computed } from 'vue'

import QdFacilityBars from './QdFacilityBars.vue'
import QdStakeChart from './QdStakeChart.vue'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const tab = computed(() => demo.activeTab.value)
const sub = computed(() => demo.activeSubTab.value)

/** 底部是不是「设施类别分布」（只有设施标签下才是） */
const isFacility = computed(() => tab.value === 'facility')

const points = computed(() => demo.bottomStakePoints.value)

/** 桩号曲线的序列来源说明（人工巡检子标签下与 AI 那份不是同一套，必须在标题里交代） */
const stakeSub = computed(() => t('qd.bottom.sub', {
  n: points.value.length,
  peak: demo.bottomStakeMax.value,
}))

const manualSub = computed(() => t('qd.bottom.subManual', {
  n: points.value.length,
  peak: demo.bottomStakeMax.value,
}))

const facilitySub = computed(() => t('qd.panel.facDistribution.sub', {
  n: demo.facilityBars.value.length,
  total: demo.facilityBarsTotal.value,
}))

const basis = computed(() => (st.ui.facBarsBasis === 'fault' ? 'fault' : 'count'))
</script>

<template>
  <!-- ① 设施功能：设施类别分布（横向条形图 + 底部数值轴，默认升序） -->
  <div
    v-if="isFacility"
    class="qd-bottom-grid"
    data-role="qd-bottom-facility"
    :data-tab="tab"
  >
    <header class="qd-panel-title is-bottom">
      <span class="qd-panel-title-main">{{ t('qd.panel.facDistribution.title') }}</span>
      <span class="qd-panel-title-sub">{{ facilitySub }}</span>

      <span class="qd-bottom-ctrl">
        <!-- 口径：台数 ⇄ 故障台数（两个都是 /qa/facility-summary 的真字段） -->
        <span
          class="qd-view-switch"
          role="group"
          :aria-label="t('qd.panel.facDistribution.basis')"
          data-role="qd-facility-bars-basis"
          :data-basis="basis"
        >
          <button
            type="button"
            class="qd-view-switch-btn"
            :class="{ 'is-active': basis === 'count' }"
            data-basis="count"
            @click="demo.setFacBarsBasis('count')"
          >{{ t('qd.panel.facDistribution.byCount') }}</button>
          <button
            type="button"
            class="qd-view-switch-btn"
            :class="{ 'is-active': basis === 'fault' }"
            data-basis="fault"
            @click="demo.setFacBarsBasis('fault')"
          >{{ t('qd.panel.facDistribution.byFault') }}</button>
        </span>
      </span>
    </header>

    <QdFacilityBars />
  </div>

  <!-- ② 路网 / 病害：桩号病害曲线（**就是这个标签的底部**；病害标签下序列随子标签切换） -->
  <div
    v-else
    class="qd-bottom-grid"
    data-role="qd-bottom-stake"
    :data-tab="tab"
    :data-sub="sub"
  >
    <header class="qd-panel-title is-bottom">
      <span class="qd-panel-title-main">{{ t('qd.bottom.title') }}</span>
      <span class="qd-panel-title-sub">
        {{ tab === 'disease' && sub === 'manual' ? manualSub : stakeSub }}
      </span>
      <span class="qd-bottom-ctrl" data-role="qd-bottom-source" :data-source="tab === 'disease' && sub === 'manual' ? 'manual' : 'ai'">
        {{ t(`qd.bottom.source.${tab === 'disease' && sub === 'manual' ? 'manual' : 'ai'}`) }}
      </span>
    </header>

    <QdStakeChart :points="points" :max-count="demo.bottomStakeMax.value" />
  </div>
</template>

<style scoped>
/* 卡头这一行是"标题 + 副标题 | 右侧控件"的横向布局（与左栏卡片头同一套字号） */
.qd-panel-title.is-bottom {
  flex-direction: row;
  align-items: center;
  gap: 8px;
  min-height: 24px;
}
.qd-bottom-ctrl {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-inline-start: auto;
  font-size: 10.5px;
  color: var(--qd-sub);
  white-space: nowrap;
}
</style>
