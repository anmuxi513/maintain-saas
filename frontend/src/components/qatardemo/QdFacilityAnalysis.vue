<script setup>
/**
 * 右栏「设施分析」—— ★ 第四轮重做：**只显示设施详情**（设计定稿 §4.3）。
 *
 * 用户原话："左侧选择了设施，右侧就展示设施详情就可以了，其他的不需要展示"。
 *
 * 因此第二/三轮这里那五张通用分析卡（① 类别构成 ② 状态分布 ③ 缺陷构成 ④ 告警清单
 * ⑤ 设备遥测摘要）**全部从设施标签下退出** —— 注意是 **`v-if` 掉、不在 DOM 里**，
 * 不是 CSS 隐藏（验收 ④ 按"通用分析卡不在 DOM"判）。
 *
 * 留下来的是：
 *   · ⓪ **设施详情**（`/qa/facility-metrics`）：标题 `类型名 · 设备码` + 资产行 +
 *     4 个 KPI 磁贴（亮 / 灭 / 亮灯率 / 故障，`null → 「—」`）+ 满灭次数统计 + 能耗折线。
 *     内容整体在 `QdFacilityDetail.vue` 里 —— 与「设施详情居中弹框」是同一份实现，
 *     不会出现两套数字。
 *
 * 另外：本轮底部面板在设施标签下是「设施类别分布」（见 `QdBottomPanel.vue`），
 * 所以"这类设备各多少台"这件事由底部承担，右栏不必再重复一遍。
 *
 * ★ 第五轮（§6）：这张卡也换成统一的 `QdCard` 骨架 —— 于是"每张小卡都能折叠"
 *   （含设施详情的这一张），折叠状态用 `data-collapsed` / `aria-expanded` 暴露给验收。
 */
import QdCard from './QdCard.vue'
import QdFacilityDetail from './QdFacilityDetail.vue'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo
</script>

<template>
  <div class="qd-stack">
    <!-- ⓪ 设施详情（点左栏设备行 / 点地图设施点 → /qa/facility-metrics） -->
    <QdCard card-role="qd-panel-fac-detail" body="text" :title="t('qd.panel.facDetail.title')">
      <template #sub>{{ st.selectedDevice || t('qd.fac.noDevice') }}</template>

      <QdFacilityDetail />
    </QdCard>
  </div>
</template>
