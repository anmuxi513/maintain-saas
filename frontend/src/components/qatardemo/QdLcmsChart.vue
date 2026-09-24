<script setup>
/**
 * 「路段」横向条形图（LCMS 评分 / 当前上色口径）—— ECharts 版。
 *
 * ★ 第四轮改归属（设计定稿 §3 / §4.1，改之前先读）：
 *   第三轮这张图在**底部面板**，并且与"桩号曲线"做成二选一 —— 用户投诉的正是这一点
 *   （"路段 LCMS 评分做错了，它不是和桩号曲线一起展示的，路网就展示桩号"）。
 *   本轮：
 *     · 底部面板**只放桩号病害曲线**（路网 / 病害标签）或设施类别分布（设施标签），
 *       见 `QdBottomPanel.vue`；
 *     · 这张横向条形图搬到**右栏「路网功能」**，标题就是「路段 LCMS 评分」，
 *       口径**固定** `score_lcms`（8 条路升序、< 70 警示色）——对应 §4.1 第 3 项。
 *
 * 版式（对齐参考图 ①②下沿）：类目轴在左、条长 = 当前口径的值、条尾显示数值、
 * **底部一条数值轴**；分数口径 0~100，计数口径（病害数 / AADT）按数据峰值取上限
 * （否则 0~100 会把 AADT 5 千多全压出画布）；低于 70（仅分数口径）用警示色。
 *
 * 说明：数据一律来自接口（含"哪些路没有该口径的值"），前端只做"读数 → 取色 / 排序"，
 * 不重算任何业务值。值为空（接口未给该字段）时条形不画、标签显示「—」。
 */
import { computed } from 'vue'

import EChart from '../charts/EChart.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

const props = defineProps({
  /**
   * 条形数据 `[{label, value}]`（顺序即渲染顺序）。
   * 不传 = 用底部那套 `demo.lcmsBars`（随顶栏「上色口径」+ `st.ui.lcmsSort` 变化）。
   */
  data: { type: Array, default: null },
  /** 固定口径（'lcms' = `/qa/road-list.score_lcms`）；不传 = 跟随 `colorBasis` */
  fixedBasis: { type: String, default: '' },
  /** 验收锚点：底部那张与右栏那张要能分别定位（默认沿用第三轮的 `qd-lcms-bar`） */
  role: { type: String, default: 'qd-lcms-bar' },
  /**
   * EChart 的高度。默认 `'100%'`（父级是固定高度的 flex 容器，例如底部面板）；
   * 右栏卡片里父级没有确定高度，必须显式给（如 `'168px'`），否则 ECharts 会画出 0×0。
   */
  height: { type: [String, Number], default: '100%' },
})

const demo = useQatarDemo()
const { t } = demo

const bars = computed(() => props.data || demo.lcmsBars.value)
const basis = computed(() => props.fixedBasis || demo.colorBasis.key)

/**
 * 是否**吃满父级剩余高度**（只有 `height="100%"` 那种"父级有确定高度"的用法才是）。
 *
 * ★ 第八轮修（用户报「路段 LCMS 评分这里面的数据没有出来」）：
 *   改之前 `.qd-lcms-bar` / `.qd-lcms-chart` **无条件**写着 `flex: 1; min-height: 0`。
 *   那条规则是给**底部面板**（父级有确定高度）写的，可右栏这张卡是把图表塞进
 *   `QdCard body="chart"` 里、并显式传了 `height="168px"` —— 卡片体不是 flex 容器、
 *   高度由内容决定 ⇒ 在 `.qd-lcms-bar`（`display:flex; flex-direction:column`）这一层里，
 *   子项的 `flex: 1 1 0%` 会**盖掉**内联的 `height:168px`（flex-basis 0% 且没有可分配空间
 *   ⇒ 主轴尺寸算成 **0**）。实测：`.echart-host` 的 `style.height` 确实是 `168px`，
 *   而 `getBoundingClientRect().height === 0`、`data-chart-ready="0"`、卡里连 `<canvas>` 都没有
 *   —— 卡片标题与副标题正常、下面一片空白，正是用户看到的样子。
 *   ⇒ 现在只有 `is-fill`（height='100%'）才吃剩余高度；显式像素高度那条路 `flex: 0 0 auto`，
 *     谁也别想把它压成 0。
 */
const fill = computed(() => props.height === '100%')

/** 分数类口径：轴固定 0~100，且「< 70 用警示色」这条阈值只对它们有意义 */
const SCORE_BASES = ['pci', 'lcms', 'score_final']
const WARN_BELOW = 70
const isScore = computed(() => SCORE_BASES.includes(basis.value))

const hasValue = (bar) => bar.value !== null && bar.value !== undefined
  && bar.value !== '' && Number.isFinite(Number(bar.value))

/** 数值显示：没有值（该口径后端还没给）→「—」，**不显示 0** */
const valueText = (bar) => (hasValue(bar) ? fmtNum(bar.value) : t('qd.common.na'))

const option = computed(() => {
  const list = bars.value
  const score = isScore.value

  return (palette) => {
    const values = list.map((bar) => (hasValue(bar) ? Number(bar.value) : 0))
    const max = score ? 100 : Math.max(...values, 1)

    return {
      animation: true,
      animationDuration: 320,
      animationEasing: 'cubicOut',
      // 极简：不留图例；网格只留"类目名 + 底部数值轴"需要的边距，图形区尽量占满卡片
      legend: { show: false },
      grid: { left: 2, right: 10, top: 4, bottom: 4, containLabel: true },
      tooltip: {
        trigger: 'item',
        confine: true,
        backgroundColor: palette.tooltipBg,
        borderColor: palette.tooltipBorder,
        borderWidth: 1,
        padding: [5, 9],
        textStyle: { color: palette.tooltipText, fontSize: 11, fontFamily: palette.fontFamily },
        // 圆角走统一控件令牌（写死的 9px 是全屏第三个圆角口径）；
      // 阴影保留：浮层自身的浮起投影，不是"面"。
      extraCssText: 'border-radius:var(--qd-ctl-r,8px);box-shadow:0 6px 18px rgba(15,36,71,.14);',
        formatter: (params) => {
          const bar = list[params.dataIndex]

          if (!bar) return ''

          return `${bar.label}<br/>${valueText(bar)}`
        },
      },
      xAxis: {
        type: 'value',
        min: 0,
        max,
        // 极简：数值刻度只留 0 / 中值 / 上限三格
        splitNumber: 2,
        // 底部数值轴：轴线与刻度线一律不画，网格线退成极淡虚线
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { fontSize: 10, color: palette.axisLabel, margin: 6 },
        splitLine: { lineStyle: { color: palette.splitLine, type: [3, 4], width: 1 } },
      },
      yAxis: {
        type: 'category',
        // ★ inverse: 类目轴默认"第 0 项在最下"，升序时最差的那条会沉到底部；
        //   翻转后第 0 项在最上 ⇒ 默认升序 = 差的路段在最上（需求 §2 的口径）。
        inverse: true,
        data: list.map((bar) => bar.label),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { fontSize: 10, color: palette.text, margin: 6, width: 96, overflow: 'truncate' },
      },
      series: [
        {
          name: t('qd.lcms.title'),
          type: 'bar',
          barMaxWidth: 11,
          itemStyle: {
            borderRadius: [0, 3, 3, 0],
            color: (params) => {
              const bar = list[params.dataIndex]

              if (!hasValue(bar)) return palette.grid
              // 分数口径且低于阈值 → 警示色（琥珀）；其余走主色
              return score && Number(bar.value) < WARN_BELOW ? palette.warn : palette.primary
            },
          },
          label: {
            show: true,
            position: 'right',
            fontSize: 9.5,
            color: palette.textSecondary,
            fontFamily: palette.fontFamily,
            formatter: (params) => valueText(list[params.dataIndex]),
          },
          emphasis: { focus: 'none' },
          data: values,
        },
      ],
    }
  }
})
</script>

<template>
  <div
    class="qd-lcms-bar"
    :class="{ 'is-fill': fill }"
    :data-role="role"
    :data-basis="basis"
    :data-count="bars.length"
    :data-axis-max="isScore ? 100 : 'auto'"
  >
    <EChart
      class="qd-lcms-chart"
      :option="option"
      :height="height"
      :empty="!bars.length && !demo.st.loading.roads"
      :loading="Boolean(demo.st.loading.roads)"
      :aria-label="t('qd.lcms.title')"
      :empty-text="t('qd.common.empty')"
      :loading-text="t('qd.common.loading')"
    />
  </div>
</template>

<style scoped>
/* 容器：宽度撑满父级、自身**不参与父级 flex 伸缩**（高度交给下面的两条规则）。
   ★ 这里原来是无条件 `flex: 1; min-height: 0`，会把右栏那张卡里显式传的 168px 压成 0
   （原因见 script 里 `fill` 的注释）。 */
.qd-lcms-bar {
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}

/* 只有 height='100%'（底部面板那种"父级有确定高度"的用法）才吃掉剩余高度 */
.qd-lcms-bar.is-fill { flex: 1; }

/* 显式像素高度：`flex: 0 0 auto` ⇒ 内联 height 说了算，永不被压成 0 */
.qd-lcms-chart {
  flex: 0 0 auto;
  min-height: 0;
}

/* 吃满高度的用法：图表跟着容器伸缩（EChart 的 height="100%" 才有确定高度） */
.qd-lcms-bar.is-fill .qd-lcms-chart {
  flex: 1 1 0%;
}
</style>
