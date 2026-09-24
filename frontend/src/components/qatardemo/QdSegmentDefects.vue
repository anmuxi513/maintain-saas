<script setup>
/**
 * 路段弹框 ⑤「该段病害清单」。
 *
 * ============================================================================
 * 数据来源（**只显示本段自己的病害**，不掺兜底段）
 * ============================================================================
 *   · `/qa/segment-detail.defects`（接口已按**未修复优先**排序）→ `demo.segmentModalDefects`
 *       行字段：risk_id / stake / disease_name / severity / severity_name / status / status_name
 *   · `/qa/segment-detail.defect_total` / `unrepaired_count` —— 卡头副标题的两个数
 *   · 严重程度的圆点颜色取 `ref-dict.domains.severity[].extra.color`（与全屏其它地方同一套色）
 *
 * ★ 为什么不用左栏那份 `defectRows`：那是"左栏当前渲染的那一份"，本段零病害时会
 *   回落到**同路病害最多**的兜底段（见 useQatarDemo 的长注释）。弹框标题写的就是这一段，
 *   绝不能把另一段的病害当作本段的显示出来 —— 零病害就给明确的空态。
 *
 * ★ 行点击**沿用既有的 `openDefectModal`**（相机飞点位 + 只有这一个病害点闪 + 拉病害详情），
 *   不另造一套联动口径。
 *
 * ★ 行锚点是 **`qd-seg-defect-row`**（新），**不是** `qd-defect-row` ——
 *   后者是左栏列表的验收锚点，验收脚本按它数行数，弹框里复用会让那条断言直接判红。
 */
import { computed } from 'vue'

import QdCard from './QdCard.vue'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t } = demo

const rows = computed(() => demo.segmentModalDefects.value)
const detail = computed(() => demo.segmentModalDetail.value)

/** 严重程度 code → 颜色（`ref-dict.domains.severity[].extra.color`，与全屏同一套） */
const severityColor = computed(() => Object.fromEntries(
  demo.segmentModalSeverity.value.map((row) => [row.code, row.color])
))

const dotColor = (row) => severityColor.value[String(row.severity || '')] || '#94a3b8'
</script>

<template>
  <QdCard
    class="qd-seg-defects"
    card-role="qd-panel-seg-defects"
    :title="t('qd.seg.defectList.title')"
  >
    <template #sub>
      {{ t('qd.seg.defectList.sub', {
        total: detail?.defect_total ?? rows.length,
        pending: detail?.unrepaired_count ?? 0,
      }) }}
    </template>

    <ul v-if="rows.length" class="qd-seg-defect-rows" data-role="qd-seg-defect-list">
      <li v-for="row in rows" :key="row.risk_id">
        <button
          type="button"
          class="qd-seg-defect-row"
          data-role="qd-seg-defect-row"
          :data-risk-id="row.risk_id"
          :title="`${row.disease_name} · ${row.stake}`"
          @click="demo.openDefectModal(row.risk_id)"
        >
          <i class="qd-sev-dot" :style="{ background: dotColor(row) }" />
          <span class="qd-seg-defect-main">
            <span class="qd-seg-defect-name">{{ row.disease_name || t('qd.common.na') }}</span>
            <span class="qd-seg-defect-meta">
              <span class="mono">{{ row.stake || t('qd.common.na') }}</span>
              · {{ row.severity_name }}
            </span>
          </span>
          <span class="qd-seg-defect-status" :data-status="row.status">{{ row.status_name }}</span>
        </button>
      </li>
    </ul>

    <p v-else-if="demo.st.segmentModalDraft.pending" class="qd-empty">{{ t('qd.common.loading') }}</p>
    <p v-else class="qd-empty" data-role="qd-seg-defect-empty">{{ t('qd.seg.defectList.empty') }}</p>
  </QdCard>
</template>

<style scoped>
.qd-seg-defect-rows {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 0;
  padding: 0;
  list-style: none;
}

/* 行 = 按钮（键盘可 Tab、可回车）—— 与左栏列表行同一套"实心面 + 描边"观感 */
.qd-seg-defect-row {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 3px 6px;
  border: 1px solid transparent;
  border-radius: var(--qd-ctl-r-sm, 6px);
  background: var(--qd-sfc-2);
  color: var(--qd-ink);
  font: inherit;
  text-align: start;
  cursor: pointer;
}

.qd-seg-defect-row:hover {
  border-color: var(--qd-ctl-on-bd);
  background: var(--qd-ctl-on-bg);
}

.qd-seg-defect-row:focus-visible {
  outline: none;
  box-shadow: 0 0 0 2px var(--qd-ctl-ring);
}

.qd-seg-defect-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1 1 auto;
}

.qd-seg-defect-name {
  font-size: 11px;
  line-height: 1.35;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.qd-seg-defect-meta {
  font-size: 9.5px;
  line-height: 1.3;
  color: var(--qd-sub);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* 状态 chip：只区分"待处理 / 已修复"，颜色走语义令牌（深浅两套主题都正常） */
.qd-seg-defect-status {
  flex: 0 0 auto;
  padding: 1px 5px;
  border: 1px solid var(--qd-line);
  border-radius: var(--qd-ctl-r-sm, 6px);
  font-size: 9.5px;
  line-height: 1.4;
  color: var(--qd-sub);
}

.qd-seg-defect-status[data-status='pending'] {
  color: var(--qd-warn);
  border-color: color-mix(in srgb, var(--qd-warn) 34%, transparent);
}

.qd-seg-defect-status[data-status='repaired'],
.qd-seg-defect-status[data-status='verified'] {
  color: var(--qd-ok);
  border-color: color-mix(in srgb, var(--qd-ok) 34%, transparent);
}
</style>
