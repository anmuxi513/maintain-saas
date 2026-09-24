<script setup>
/**
 * 路段弹框 ⑧「分数分档区间表」。
 *
 * ============================================================================
 * 数据来源与**阈值口径**（不许自己写阈值）
 * ============================================================================
 *   · 档位 / 区间文案 / 落在该档的段数 → `demo.tierRows` —— 右栏那张表**同一份**派生数据，
 *     它的阈值来自 `useQatarLayers` 的 `TIER_RULES` + `tierOf`（与地图色带上色**同一套**），
 *     所以切顶栏「上色口径」时，这张表、地图颜色、右栏那张表会一起变。
 *   · 本段落在哪一档 → `demo.segmentModalTier`（`tierOf(该段在 /qa/road-list?granularity=segment
 *     里的真值行, 当前口径)`），用它给对应行加 `data-own="true"` 与「本段」标记。
 *
 * ★ 档位色块 `.qd-seg-tier-chip` 的 8 个色值与 `QdRoadAnalysis.vue` 的 `.qd-tier-chip`
 *   **逐字相同**：那一份是 scoped 样式（跨组件取不到，本任务又不允许改它的对外结构），
 *   所以这里按同一套色值复刻了一份，颜色口径不会漂。
 */
import { computed } from 'vue'

import QdCard from './QdCard.vue'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t } = demo

const rows = computed(() => demo.tierRows.value)
const basis = computed(() => demo.colorBasis.key)
const own = computed(() => demo.segmentModalTier.value)
</script>

<template>
  <QdCard
    class="qd-seg-tiers"
    card-role="qd-panel-seg-tiers"
    body="table"
    :title="t('qd.panel.tiers.title')"
  >
    <template #sub>{{ t('qd.tier.basis', { basis: t(`qd.color.${basis}`) }) }}</template>

    <table v-if="rows.length" class="qd-table qd-seg-tier-table" data-role="qd-seg-tier-table">
      <thead>
        <tr>
          <th>{{ t('qd.tier.level') }}</th>
          <th>{{ t('qd.tier.range') }}</th>
          <th class="qd-num">{{ t('qd.tier.segments') }}</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in rows"
          :key="row.tier"
          :data-tier="row.tier"
          :data-own="row.tier === own ? 'true' : 'false'"
        >
          <td>
            <i class="qd-seg-tier-chip" :data-tier="row.tier" />
            {{ row.label }}
            <em v-if="row.tier === own" class="qd-seg-tier-own">{{ t('qd.seg.tier.own') }}</em>
          </td>
          <td class="mono">{{ row.range }}</td>
          <td class="qd-num">{{ row.count }}</td>
        </tr>
      </tbody>
    </table>

    <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
  </QdCard>
</template>

<style scoped>
/* 档位色块：与地图路网色带 / 右栏那张表同一套色（同 QdRoadAnalysis.vue 的 .qd-tier-chip） */
.qd-seg-tier-chip {
  display: inline-block;
  width: 9px;
  height: 9px;
  margin-inline-end: 4px;
  border-radius: 2px;
  background: #94a3b8;
}
.qd-seg-tier-chip[data-tier='excellent'] { background: #17993f; }
.qd-seg-tier-chip[data-tier='good'] { background: #45c75c; }
.qd-seg-tier-chip[data-tier='fair'] { background: #f5c111; }
.qd-seg-tier-chip[data-tier='poor'] { background: #f57714; }
.qd-seg-tier-chip[data-tier='bad'] { background: #e33029; }
.qd-seg-tier-chip[data-tier='green'] { background: #22c55e; }
.qd-seg-tier-chip[data-tier='yellow'] { background: #f59f00; }
.qd-seg-tier-chip[data-tier='red'] { background: #f03e3e; }

/* 本段所在档位：整行淡强调底色 + 「本段」小标记（只加视觉反馈，不改任何数值） */
.qd-seg-tier-table tr[data-own='true'] {
  background: var(--qd-ctl-on-bg);
}

.qd-seg-tier-own {
  margin-inline-start: 4px;
  padding: 0 4px;
  border: 1px solid var(--qd-ctl-on-bd);
  border-radius: var(--qd-ctl-r-sm, 6px);
  font-style: normal;
  font-size: 9px;
  color: var(--qd-accent);
}
</style>
