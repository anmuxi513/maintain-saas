<script setup>
/**
 * 鍙虫爮銆岃矾娈电骇鍒嗘瀽銆? 涓ā鍧楋紙P6 绗?6 椤癸級锛? *   鈶?历史病够 × 温度 / 降雨 / 浜ら€氶噺锛坄/qa/segment-trend`锛?2 涓湀锛? *   鈶?百米桩切分方案（4 列：桩号区间 / 方案类型 / 金额 / 病害数，`/qa/segment-detail.slice_plans`
 *      + `/qa/slice-plans` 同路其他百米桩）
 *   鈶?鍏绘姢鍚庢湭鏉?3 骞?PCI/PQI 衰减（`/qa/predict`锛? 情景 × 37 月，qa_predict_index锛? *
 * 鈽?为什么用 `/qa/predict` 鑰屼笉鏄?`/qa/segment-detail`锛氬疄娴?segment-detail 的响应里
 *   **没有**琛板噺瀛楁锛坘ey 鍙湁 segment / quality_latest / score / severity_dist /
 *   defect_total / unrepaired_count / defects / track_frames / slice_plans），
 *   需求「养护后未来三年 PQI/PCI 衰减趋势」的数据源是 `qa_predict_index`锛? *   对应接口 `/api/v1/qa/predict`锛? 情景 × 37 鏈堬紝杩斿洖鐐硅嚜甯?pci/rqi/pqi锛夈€? */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'

import { chartMotion } from '../charts/chartPalette'
import EChart from '../charts/EChart.vue'
import QdCard from './QdCard.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const trend = computed(() => demo.trend.value)

/**
 * ① 历史病害 × 气候 / 交通（5 序列，ECharts 版；2026-09-21 由手写 SVG 迁移）。
 *
 * ★ 关键口径：旧版对**每条序列各自**做 min-max 归一化（`makeOwnScale(line.values, …)`）——
 *   5 条线量纲差三个数量级（病害 0–19、气温 ~14–42、降雨 0–29.5、交通量 0–8447），
 *   共用一根 y 轴会把其余 4 条压成直线。ECharts 的等价写法是**每条序列一根 yAxis**，
 *   各自 `min:'dataMin'` / `max:'dataMax'`，5 根轴都 `show:false` 且 offset 默认重合 ⇒ 同一个绘图区、
 *   逐点形状与旧版一致。
 * 其余还原：旧版 3 条竖虚线（第 0 / 中间 / 末位月）→ `xAxis.splitLine.interval` 传函数。
 *   ★ 极简轮：旧版图例「名 + 最新值 + 单位」**已按用户要求整块去掉**（不展示底部图例/说明），
 *   序列身份改由 axis tooltip 承担（悬停即出全部序列名与值），图形区因此变高。
 * 数据仍取 `demo.trend`（`/qa/segment-trend`），前端不做任何重算。
 */
const trendOption = computed(() => {
  const data = trend.value
  const axis = data?.axis || []
  const lines = data?.series || []
  const count = axis.length
  // 与旧版 trendTicks 同一组竖虚线位置
  const tickKeep = new Set(count ? [0, Math.floor((count - 1) / 2), count - 1] : [])

  return (palette) => ({
    ...chartMotion(),
    /* 极简：底部图例（名 + 最新值 + 单位）整块去掉（用户要求不展示底部图例/说明），
       那 34px 全部还给图形区；序列身份改由 axis tooltip 承担（悬停即出全部序列名与值）。
       底部仍留 18px 给月份类目标签。 */
    grid: { left: 2, right: 8, top: 6, bottom: 18, containLabel: false },
    legend: { show: false },
    tooltip: { trigger: 'axis', confine: true },
    xAxis: {
      type: 'category',
      data: axis,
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
    // ★ 一条序列一根 yAxis：逐序列归一化（等价旧版 makeOwnScale）
    yAxis: lines.map(() => ({
      type: 'value',
      min: 'dataMin',
      max: 'dataMax',
      show: false,
      splitLine: { show: false },
    })),
    series: lines.map((line, index) => ({
      name: line.label,
      type: 'line',
      yAxisIndex: index, // 绑到自己的那根轴
      smooth: false,
      symbol: 'circle',
      symbolSize: 3,
      lineStyle: { width: 1.7, color: palette.series[index % palette.series.length] },
      itemStyle: { color: palette.series[index % palette.series.length] },
      data: line.values,
    })),
  })
})

const sliceRows = computed(() => demo.sliceRows.value)

const decay = computed(() => demo.decay.value)

/**
 * ③ 养护后未来 3 年 PCI/PQI 衰减（3 条线，ECharts 版）。
 *
 * ★ 关键口径：旧版把**三条线的全部值**喂给同一个 `makeOwnScale`（共用一套 min-max），
 *   不是逐线归一化 —— ECharts 的等价写法是**单根 yAxis** + `min:'dataMin'` / `max:'dataMax'`。
 * 其余还原：旧版只在第 0 / 12 / 24 / 36 月画竖虚线并给「0 / 1 年 / 2 年 / 3 年」标签
 *   （标签按**下标**取值与文案，与旧版 decayTicks 同一口径；文案复用既有词条 `qd.decay.year`）；
 *   第三条对照线的虚线走数据里既有的 `line.dashed`（旧版 `.qd-chart-line.is-dashed`）。
 * 数据仍取 `demo.decay`（`/qa/predict`），前端不做任何重算。
 */
const decayOption = computed(() => {
  const data = decay.value
  const months = data?.months || []
  const lines = data?.lines || []
  const count = months.length
  // 与旧版 decayTicks 同一组下标
  const tickKeep = new Set([0, 12, 24, 36].filter((m) => m < count))

  return (palette) => ({
    ...chartMotion(),
    /* 极简：底部图例整块去掉（用户要求），那 22px 还给图形区；
       序列身份由 axis tooltip 承担，底部只留 18px 给 0 / 1 年 / 2 年 / 3 年标签。 */
    grid: { left: 2, right: 8, top: 6, bottom: 18, containLabel: false },
    legend: { show: false },
    tooltip: { trigger: 'axis', confine: true },
    xAxis: {
      type: 'category',
      data: months,
      boundaryGap: false,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        fontSize: 10,
        interval: (index) => tickKeep.has(index),
        hideOverlap: true,
        // 旧版：下标 0 → "0"；12/24/36 → "{n} 年"（同一套算出法）
        formatter: (value, index) => (index === 0 ? '0' : t('qd.decay.year', { y: Math.round(index / 12) })),
      },
      splitLine: {
        show: true,
        interval: (index) => tickKeep.has(index),
        lineStyle: { color: palette.splitLine, type: [3, 4], width: 1 },
      },
    },
    yAxis: {
      type: 'value',
      min: 'dataMin', // ★ 与旧版 makeScale/makeOwnScale(三条线的全部值) 等价：共用一套 min-max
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
        type: line.dashed ? 'dashed' : 'solid', // 旧版 .qd-chart-line.is-dashed
      },
      itemStyle: { color: palette.series[index % palette.series.length] },
      data: line.values,
    })),
  })
})

const SCENARIOS = ['no_repair', 'economic', 'performance', 'longterm']

const pickScenario = (code) => {
  demo.pickDecayScenario(code)
}

// ---------------------------------------------------------------------------
// 鈽?璺 鈫?百米桩切分表 鐨勯€変腑鑱斿姩锛?026-09-20锛?//
// 触发口径：`st.activeSegment` / `st.selectedSegment` 鈥斺€?宸︽爮鐐硅矾娈佃銆?*以及地图上点色带**
// （useQatarDemo 监听 cockpitState.kmBand 鈫?selectSegment锛夐兘浼氬啓杩欎袱涓瓧娈碉紝
// 鎵€浠ュ湴鍥句晶鐨勯€変腑鍚屾牱浼氳蛋鍒拌繖閲岋紝涓嶉渶瑕侀澶栨爣璁版潵婧愩€?// 鍙嶉锛?//   鈶?鏈〃閲屽睘浜庤璺鐨勮锛坄row.own`锛?褰撳墠娈?鏍囩锛夆啋 平滑滚入视野 + 涓€娆?0.78s銆屾敞鎰忋€嶅姩鏁堬紱
//   鈶?表头常驻"褰撳墠娈?+ 桩号行数"鎻愮ず锛堟湰琛ㄦ病鏈夎娈电殑璁板綍鏃讹紝璇绘暟鏄?0锛屼竴鐪煎彲瑙侊級銆?// ---------------------------------------------------------------------------
const slicesTableEl = ref(null)
const notice = ref(false)
let noticeTimer = null

/** 鏈〃閲屽睘浜庡綋鍓嶈矾娈电殑妗╁彿琛屾潯鏁帮紙`row.own`锛屾潵鑷悗绔?segment-detail 鐨?slice_plans锛?*/
const ownRowCount = computed(() => sliceRows.value.filter((row) => row.own).length)

const motionReduced = () => {
  try {
    return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch (error) {
    return false
  }
}

const revealOwnRow = () => {
  const el = slicesTableEl.value?.querySelector('[data-own="true"]')

  if (!el) return

  // block:'nearest'锛氬凡鍙鏃朵笉鍔紱闇€瑕佹粴鍔ㄦ椂鍙粴鏈€杩戠殑婊氬姩瀹瑰櫒锛堝彸鏍?.qd-right锛?
  el.scrollIntoView({ block: 'nearest', behavior: motionReduced() ? 'auto' : 'smooth' })

  if (motionReduced()) return

  notice.value = true
  if (noticeTimer) window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => {
    notice.value = false
    noticeTimer = null
  }, 820)
}

watch(
  () => `${st.selectedSegment || ''}|${st.activeSegment || ''}`,
  async (value) => {
    if (!value.replace('|', '')) return

    await nextTick()
    revealOwnRow()
  }
)

onBeforeUnmount(() => {
  if (noticeTimer) window.clearTimeout(noticeTimer)
})
</script>

<template>
  <div class="qd-stack">
    <!-- 鈶?历史病够 × 姘斿€?/ 浜ら€?-->
    <QdCard card-role="qd-panel-trend" body="chart" :title="t('qd.panel.trend.title')">
      <template #sub>{{ t('qd.count.months', { n: trend?.axis.length || 0 }) }}</template>
      <!-- 图表本体：ECharts。5 条线各自一根 yAxis（逐序列归一化），轴与图例都画在画布内，
           所以容器高度取旧版 svg(.qd-chart 固定 96px) + .qd-axis + .qd-legend 三者占的竖向空间。
           空态/加载态交给 EChart 封装（el-empty / showLoading），文案仍用既有词条。
           ★ 2026-09-22 修正（ECharts 迁移遗留）：`empty` 原来只判 `!trend`，
             于是"取数中（loading=true）但还没有数据"这一瞬间 `empty=false`，
             EChart 会拿 `trendOption` 的**退化形态**去初始化实例 —— 那时
             `lines = []` ⇒ `yAxis: []`（空数组），ECharts 的
             `CartesianAxisView.render → cartesianAxisHelper.layout` 会在
             `axis.getAxesOnZeroOf()` 上抛 `axis.getAxesOnZeroOf is not a function`
             （未捕获异常，被验收项「无未捕获 JS 异常」直接判红；实测把该卡
             display:none 后异常消失，已定位）。
             口径改成"没有数据就不初始化图表"（与 EChart 封装的空态契约一致），
             加载中就借空态的文案说"加载中…"（EChart 的 showLoading 需要先有实例）。 -->
      <div class="qd-chart-wrap">
        <EChart
          :option="trendOption"
          :height="148"
          :empty="!(trend?.axis?.length) || !(trend?.series?.length)"
          :loading="false"
          :aria-label="t('qd.panel.trend.title')"
          :empty-text="st.loading.trend ? t('qd.common.loading') : t('qd.common.empty')"
          :loading-text="t('qd.common.loading')"
        />
      </div>
    </QdCard>

    <!-- 鈶?百米桩切分方案（4 列） -->
    <QdCard card-role="qd-panel-slices" body="table" :title="t('qd.panel.slices.title')">
      <template #sub>{{ t('qd.count.lines', { n: sliceRows.length }) }}</template>
      <template #head>
        <!-- 褰撳墠閫変腑璺锛堝乏鏍忕偣琛?/ 地图点色带都会写 st.activeSegment）：
             常驻显示"褰撳墠娈?+ 鏈〃鍐呰娈电殑妗╁彿琛屾暟"锛屾病鏈夊搴旇鏃惰鏁版槸 0 -->
        <span v-if="st.selectedSegment" class="qd-sel-chip" data-role="qd-panel-slices-current" :data-segment="st.selectedSegment">
          <span class="qd-sel-chip-key">{{ t('qd.slice.own') }}</span>
          <b>{{ st.selectedSegment }}</b>
          <em>{{ t('qd.common.total', { n: ownRowCount }) }}</em>
        </span>
      </template>
      <table v-if="sliceRows.length" ref="slicesTableEl" class="qd-table" data-role="qd-slice-table">
        <thead>
          <tr>
            <th>{{ t('qd.slice.range') }}</th>
            <th>{{ t('qd.slice.planType') }}</th>
            <th class="qd-num">{{ t('qd.slice.amount') }}</th>
            <th class="qd-num">{{ t('qd.slice.defects') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in sliceRows"
            :key="row.key"
            :class="{ 'is-own': row.own, 'is-notice': notice && row.own }"
            data-role="qd-slice-row"
            :data-own="row.own ? 'true' : 'false'"
            :data-stake-range="row.range"
          >
            <td>
              {{ row.range }}
              <span v-if="row.own" class="qd-tag">{{ t('qd.slice.own') }}</span>
            </td>
            <td>{{ row.plan_type_name }}</td>
            <td class="qd-num">{{ fmtNum(row.amount) }} <em>{{ row.currency }}</em></td>
            <td class="qd-num">{{ row.defect_count }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else class="qd-empty">{{ t('qd.common.empty') }}</p>
    </QdCard>

    <QdCard card-role="qd-panel-decay" body="chart" :title="t('qd.panel.decay.title')">
      <template #sub>{{ t('qd.count.months', { n: decay?.months.length || 0 }) }}</template>
      <div class="qd-seg">
        <button
          v-for="code in SCENARIOS"
          :key="code"
          type="button"
          class="qd-seg-btn"
          :class="{ 'is-active': st.decayScenario === code }"
          @click="pickScenario(code)"
        >{{ t(`qd.curve.${code}`) }}</button>
      </div>
      <!-- 图表本体：ECharts。3 条线共用一根 yAxis（= 旧版对三条线的全部值做同一套 min-max）；
           容器高度取旧版 svg(96px) + .qd-axis + .qd-legend 的合计。空态/加载态交给 EChart 封装。 -->
      <div class="qd-chart-wrap">
        <EChart
          :option="decayOption"
          :height="130"
          :empty="!decay && !st.loading.predict"
          :loading="Boolean(st.loading.predict)"
          :aria-label="t('qd.panel.decay.title')"
          :empty-text="t('qd.common.empty')"
          :loading-text="t('qd.common.loading')"
        />
      </div>
    </QdCard>
  </div>
</template>

<style scoped>
/* 銆屽綋鍓嶆銆嶆彁绀鸿兌鍥婏細鍙柊澧炵被鍚嶏紝鍑犱綍/配色走既有的 --qd-* 涓婚鍙橀噺锛堟繁娴呬富棰橀兘鎴愮珛锛夈€?   放在卡头右侧，不改变卡头内既有元素的排布（h3 / sub 鐨勬棦鏈夎鍒欎竴琛屾湭鍔級銆?*/
.qd-sel-chip {
  margin-inline-start: auto;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  padding: 1px 7px;
  border-radius: 999px;
  /* 第六轮「选中态统一」：这枚「当前段」徽标原来是一整块饱和强调色实心（--qd-accent + 白字），
     是全屏唯一一处"填色式"选中态；现在与顶栏筛选、分段控件同一套口径 ——
     低饱和强调色底 + 强调色描边 + 强调色文字，深色主题下也不会露出高饱和蓝块。
     （圆角保留 999px：它是数据徽标、不是控件，胶囊是它自己的语言。） */
  border: 1px solid var(--qd-ctl-on-bd);
  background: var(--qd-ctl-on-bg);
  color: var(--qd-accent);
  font-size: 9.5px;
  line-height: 1.6;
  white-space: nowrap;
}

.qd-sel-chip-key {
  opacity: 0.82;
}

.qd-sel-chip b {
  font-weight: 600;
  max-width: 18ch;
  overflow: hidden;
  text-overflow: ellipsis;
}

.qd-sel-chip em {
  font-style: normal;
  opacity: 0.82;
  font-variant-numeric: tabular-nums;
}

/* 銆屽垰琚€変腑銆嶇殑涓€娆℃€ф敞鎰忓姩鏁堬紙0.78s锛屽彧璺戜竴娆★級锛氬彧鍔?box-shadow锛屼笉鏀硅楂樺垪瀹斤紝
   缁撴潫鍚庢濂藉洖鍒版棦鏈?.qd-table tr.is-own 鐨勯潤鎬侀€変腑搴曪紙绫诲悕 820ms 鍚庢憳鎺夛紝鏃犺烦鍙橈級銆?*/
@media (prefers-reduced-motion: no-preference) {
  /* 第六轮「选中/聚焦统一」：左侧强调条保留 --qd-accent（选中语汇），
     而原本写死的 rgba(59,130,246,…) 半透明蓝环改成控件令牌 `--qd-ctl-ring`
     （与 QdAnalysis 的 qd-plan-notice 同一套写法：alpha 用 color-mix 与原色混合算出来）。
     深色主题下不再出现"亮蓝描边 + 深底"的突兀组合。 */
  @keyframes qd-slice-notice {
    0% { box-shadow: inset 3px 0 0 var(--qd-accent, #1e40af), inset 0 0 0 0 color-mix(in srgb, var(--qd-ctl-ring) 0%, transparent); }
    25% { box-shadow: inset 3px 0 0 var(--qd-accent, #1e40af), inset 0 0 0 2px var(--qd-ctl-ring); }
    55% { box-shadow: inset 3px 0 0 var(--qd-accent, #1e40af), inset 0 0 0 0 color-mix(in srgb, var(--qd-ctl-ring) 59%, transparent); }
    80% { box-shadow: inset 3px 0 0 var(--qd-accent, #1e40af), inset 0 0 0 2px var(--qd-ctl-ring); }
    100% { box-shadow: inset 3px 0 0 var(--qd-accent, #1e40af), inset 0 0 0 0 color-mix(in srgb, var(--qd-ctl-ring) 0%, transparent); }
  }

  tr.is-own.is-notice {
    animation: qd-slice-notice 0.78s ease-out 1;
  }
}

/* 銆屽綋鍓嶆銆嶈鍦ㄩ潤鎬佹€佷笅涔熸湁鏄庣‘鐨勫乏渚у己璋冩潯锛堜笌涓婇潰鐨勫姩鏁堝悓鑹诧紝鍔ㄦ晥璺戝畬灏辨槸瀹冿級
*/
/* 静态基线（2026-09-22 修复事故残留时补回）：上面那句注释讲的就是它 ——
   选中的「当前段」行在**没有动效**时也要有左侧强调条。
   取值与 qd-slice-notice 关键帧的 0% / 100% 完全一致（同为 `inset 3px 0 0 var(--qd-accent, …)`），
   所以动效跑完正好落回静态态、不会"跳"；颜色走 --qd-* 令牌，兜底值与同文件其它规则同源。 */
tr.is-own {
  box-shadow: inset 3px 0 0 var(--qd-accent, #1e40af);
}

/* RTL（阿拉伯语）：强调条镜像到右侧，与 .qd-table 在 dir=rtl 下的排布一致 */
[dir='rtl'] tr.is-own {
  box-shadow: inset -3px 0 0 var(--qd-accent, #1e40af);
}
</style>
