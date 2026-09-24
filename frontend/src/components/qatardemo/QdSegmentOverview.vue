<script setup>
/**
 * 路段弹框 ①「路段概况」—— 顶部**整幅**信息带（段基本信息 + 关键分数 + 严重程度分布）。
 *
 * ============================================================================
 * 数据来源（字段逐一点名；**前端不重算任何业务数值**，投影见 useQatarDemo.js 的
 *            「★第九轮：路段弹框专属投影」块）
 * ============================================================================
 *   · `/qa/segment-detail.segment`
 *       segment_code / stake_start / stake_end / length_m / width_m / lanes / highway /
 *       org_name / survey_date / main_disease_name / main_disease_share
 *   · `/qa/segment-detail.quality_latest`   —— assess_date / pci / pqi / rqi
 *   · `/qa/segment-detail.score`            —— score_lcms / score_final / defect_count /
 *                                              defect_density / composite_grade
 *   · `/qa/segment-detail.severity_dist`    —— 轻/中/重的条数（显示名与颜色取
 *                                              `ref-dict.domains.severity`）
 *   · `/qa/segment-detail.unrepaired_count` —— KPI 磁贴的第二行「未修复 n」
 *
 * ★ 唯一一处"换算"是**显示**：`main_disease_share` 接口给的是 0~1 的比率，
 *   这里只乘以 100 加百分号显示，**没有改动任何数值**。
 * ★ 「综合等级」接口给的是中文枚举（优/良/中/次/差），本组件用 `demo.segmentModalGrade`
 *   （在 useQatarDemo 里查表成本页三语词条）—— EN/AR 下不能残留 CJK。
 */
import { computed } from 'vue'

import QdCard from './QdCard.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t } = demo

const segment = computed(() => demo.segmentModalSegment.value)
const quality = computed(() => demo.segmentModalQuality.value)
const score = computed(() => demo.segmentModalScore.value)
const detail = computed(() => demo.segmentModalDetail.value)
const grade = computed(() => demo.segmentModalGrade.value)
const severity = computed(() => demo.segmentModalSeverity.value)

/** 主要病害占比（接口 0~1 比率 → 百分比显示） */
const shareText = computed(() => {
  const raw = Number(segment.value?.main_disease_share)

  return Number.isFinite(raw) ? t('qd.seg.share', { p: `${(raw * 100).toFixed(1)}%` }) : ''
})

/** 有值才显示单位（`fmtNum` 对缺值给「—」，此时不拼单位） */
const withUnit = (value, unit) => {
  const num = Number(value)

  return Number.isFinite(num) ? `${fmtNum(num)} ${unit}` : t('qd.common.na')
}
</script>

<template>
  <QdCard
    class="qd-seg-overview"
    card-role="qd-panel-seg-overview"
    head-row
    body="text"
    :title="t('qd.seg.overview')"
  >
    <template #sub>
      {{ segment?.road_name || t('qd.common.na') }}
      <template v-if="detail?.segment"> · {{ segment.stake_start }}~{{ segment.stake_end }}</template>
    </template>

    <div class="qd-ov-body">
      <!-- 左：段基本信息（3 列 × 4 行 = 12 项） -->
      <dl class="qd-ov-attrs" data-role="qd-seg-attrs">
        <div>
          <dt>{{ t('qd.field.segment') }}</dt>
          <dd class="mono">{{ segment?.segment_code || t('qd.common.na') }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.stakeRange') }}</dt>
          <dd class="mono">{{ segment ? `${segment.stake_start} ~ ${segment.stake_end}` : t('qd.common.na') }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.length') }}</dt>
          <dd>{{ segment ? withUnit(segment.length_m, t('qd.unit.m')) : t('qd.common.na') }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.width') }}</dt>
          <dd>{{ segment ? withUnit(segment.width_m, t('qd.unit.m')) : t('qd.common.na') }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.lanes') }}</dt>
          <dd>{{ fmtNum(segment?.lanes) }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.highway') }}</dt>
          <dd>{{ segment?.highway || t('qd.common.na') }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.org') }}</dt>
          <dd :title="segment?.org_name || ''">{{ segment?.org_name || t('qd.common.na') }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.surveyDate') }}</dt>
          <dd class="mono">{{ segment?.survey_date || t('qd.common.na') }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.assessDate') }}</dt>
          <dd class="mono">{{ quality?.assess_date || t('qd.common.na') }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.grade') }}</dt>
          <dd class="qd-ov-grade" data-role="qd-seg-grade">{{ grade || t('qd.common.na') }}</dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.mainDisease') }}</dt>
          <dd>
            {{ segment?.main_disease_name || t('qd.common.na') }}
            <span v-if="shareText" class="qd-ov-share">{{ shareText }}</span>
          </dd>
        </div>
        <div>
          <dt>{{ t('qd.seg.density') }}</dt>
          <dd>{{ fmtNum(score?.defect_density) }}</dd>
        </div>
      </dl>

      <!-- 右：关键分数磁贴（6 项）+ 严重程度分布 -->
      <div class="qd-ov-side">
        <ul class="qd-ov-kpis" data-role="qd-seg-kpis">
          <li>
            <em>PCI</em>
            <b>{{ fmtNum(quality?.pci) }}</b>
          </li>
          <li>
            <em>PQI</em>
            <b>{{ fmtNum(quality?.pqi) }}</b>
          </li>
          <li>
            <em>RQI</em>
            <b>{{ fmtNum(quality?.rqi) }}</b>
          </li>
          <li>
            <em>{{ t('qd.seg.kpi.lcms') }}</em>
            <b>{{ fmtNum(score?.score_lcms) }}</b>
          </li>
          <li>
            <em>{{ t('qd.seg.kpi.final') }}</em>
            <b>{{ fmtNum(score?.score_final) }}</b>
          </li>
          <li>
            <em>{{ t('qd.seg.kpi.defects') }}</em>
            <b>{{ fmtNum(score?.defect_count) }}</b>
            <i v-if="Number.isFinite(Number(detail?.unrepaired_count))">{{ t('qd.seg.pending', { n: fmtNum(detail.unrepaired_count) }) }}</i>
          </li>
        </ul>

        <ul class="qd-ov-sev" data-role="qd-seg-severity">
          <li v-for="row in severity" :key="row.code">
            <i class="qd-sev-dot" :style="{ background: row.color }" />
            <span>{{ row.label }}</span>
            <em>{{ row.count }}</em>
          </li>
        </ul>
      </div>
    </div>
  </QdCard>
</template>

<style scoped>
.qd-ov-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 4px 14px;
  align-items: center;
}

/* 基本信息：3 列 × 4 行（管理单位在这种宽度下不会被截断） */
.qd-ov-attrs {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px 12px;
  margin: 0;
  min-width: 0;
}

.qd-ov-attrs > div {
  display: flex;
  align-items: baseline;
  gap: 5px;
  min-width: 0;
}

.qd-ov-attrs dt {
  flex: 0 0 auto;
  font-size: 10px;
  line-height: 1.4;
  color: var(--qd-sub);
}

.qd-ov-attrs dd {
  margin: 0;
  min-width: 0;
  font-size: 11px;
  line-height: 1.4;
  color: var(--qd-ink);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* 综合等级：接口的中文枚举已查表成本页三语词条，这里只把它做成"读数"的样子 */
.qd-ov-grade {
  font-weight: 700;
}

.qd-ov-share {
  margin-inline-start: 4px;
  font-size: 9.5px;
  color: var(--qd-sub);
}

.qd-ov-side {
  display: flex;
  align-items: center;
  gap: 10px;
}

.qd-ov-kpis {
  display: flex;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

/* 磁贴：与全屏其它"KPI 磁贴"同一套观感（实心面 + 描边 + 统一圆角令牌） */
.qd-ov-kpis li {
  min-width: 58px;
  padding: 3px 7px 4px;
  border: 1px solid var(--qd-line);
  border-radius: var(--qd-ctl-r, 8px);
  background: var(--qd-sfc-2);
  text-align: center;
}

.qd-ov-kpis em {
  display: block;
  font-style: normal;
  font-size: 9.5px;
  line-height: 1.25;
  color: var(--qd-sub);
}

.qd-ov-kpis b {
  display: block;
  font-size: 14px;
  line-height: 1.15;
  font-weight: 700;
  color: var(--qd-ink);
}

.qd-ov-kpis i {
  display: block;
  font-style: normal;
  font-size: 9px;
  line-height: 1.2;
  color: var(--qd-sub);
}

.qd-ov-sev {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.qd-ov-sev li {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 10.5px;
  line-height: 1.3;
  color: var(--qd-ink);
}

.qd-ov-sev em {
  font-style: normal;
  font-weight: 700;
}
</style>
