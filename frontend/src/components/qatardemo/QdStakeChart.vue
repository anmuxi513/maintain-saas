<script setup>
/**
 * 底部（`data-role="qd-bottom"`）：桩号病够曲线（ECharts 版；2026-09-21 鐢辨墜鍐?SVG 杩佺Щ锛夈€? *
 * 数据源：`/api/v1/qa/stake-curve`（`points[]` 甯?`stake / stake_m / count / pending / heavy / lat / lon`锛夈€? * **鍙ｅ緞涓€琛屾湭鏀?*锛氫粛璧?`useQatarDemo().st.stake`锛屽彧鎶?鎬庝箞鐢?换成 ECharts銆? *
 * 形状还原（奘齐旧 SVG 鐨勬瘡涓€涓绱狅級锛? *   · 鏌?= 每桩号病害数（旧版的"面积"灏辨槸杩欎簺鏌卞瓙锛屽搴?90% 绫荤洰甯︼級锛? *   路 折线 + 折点 = 鏌遍《杩炵嚎锛堟棫鐗?polyline + r=2.6 鐨勫渾鐐癸級锛? *   路 3 鏉?25/50/75% 姘村钩铏氱嚎缃戞牸锛涘簳閮ㄦ々鍙峰埢搴︼紙鈮? 涓紝鎶界█鍙ｅ緞涓庢棫鐗堜竴鑷达級锛? *   路 閫変腑楂樹寒锛堥€変腑鏌辨洿娣辫壊 + 閫変腑鐐硅浆涓烘彁閱掕壊骞舵斁澶э級锛涚┖鎬?鍔犺浇鎬佷氦缁?EChart 灏佽銆? *
 * 浜や簰锛堥渶姹傜‖鎬э級锛?*点曲线上的点 鈫?鐩告満椋炲悜璇ユ々鍙?*锛屽潗鏍囩洿鎺ョ敤鎺ュ彛杩斿洖鐨?lat/lon锛? * 鍓嶇涓嶅仛浠讳綍鎺ㄧ畻銆傛瘡涓彲鐐规暟鎹偣浠嶅甫 `data-role="qd-stake-point"`锛堣妯℃澘閲岀殑鍛戒腑灞傦級锛? * 历史验收脚本（verify_qatar_demo.py / _qatar_demo_selftest.py锛夋寜璇ラ敋鐐硅鏁颁笌鐐瑰嚮銆? */
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import { chartMotion } from '../charts/chartPalette'
import EChart from '../charts/EChart.vue'
import { fmtNum } from './qdChart'
import { useQatarDemo } from './useQatarDemo'

/**
 * 第三轮：本组件不再自带卡片与卡头（`<footer class="qd-bottom">` 里的卡片与标题
 * 由 `QdBottomPanel.vue` 统一持有 —— 底部现在是"LCMS 横向条形图 ⇄ 桩号曲线"两个视图），
 * 这里只画图 + 命中层。
 *
 * `compact` = **紧凑预览带**（LCMS 视图下常驻的小曲线）：
 *   · 高度由外层给（44px），上下留白按百分比放大，命中点仍落在带内；
 *   · 选中提示条（`.qd-stake-foot`）不渲染 —— 那条小字在 44px 里放不下。
 * ★ 为什么 LCMS 视图下还留着这条带：`data-role="qd-stake-point"` 是**既有验收锚点**
 *   （基线 `verify_qatar_demo.py` E 段按它计数 + 点第 1 个点断言相机位移），
 *   它必须在"可见且可点"的位置，所以桩号曲线不能整块被 v-if 掉。
 */
const props = defineProps({
  compact: { type: Boolean, default: false },
  /**
   * ★ 第四轮：桩号序列（不传 = 用 `/qa/stake-curve` 那份 `st.stake.points`）。
   * 「病害功能 · 人工巡检」子标签下底部要给的是 `/qa/manual-list` **按百米桩聚合**出来的
   * 另一套序列（见 `useQatarDemo.manualStakePoints`），所以这里必须可注入。
   */
  points: { type: Array, default: null },
  /** ★ 第四轮：Y 轴峰值（不传 = `st.stake.max_count`，再不行按序列现算） */
  maxCount: { type: Number, default: null },
})

const demo = useQatarDemo()
const { t, st } = demo

/**
 * 缁樺浘鍖哄湪瀹瑰櫒閲岀殑涓婁笅鐣欑櫧锛?*单一口径**）：`option.grid` 涓庢ā鏉块噷鐨勭偣鍛戒腑灞傞兘鐢ㄨ繖涓や釜鏁般€? * 鐢ㄦ瘮渚嬩笉鐢ㄥ儚绱?鈥斺€?鍗＄墖闅忕獥鍙ｇ缉鏀炬椂涓よ€呭缁堝榻愶紙渚濇嵁瑙?hitMarks 鐨勬敞閲婏級銆? */
const GRID_TOP = computed(() => (props.compact ? 0.2 : 0.06))
const GRID_BOTTOM = computed(() => (props.compact ? 0.24 : 0.18))

const points = computed(() => props.points || st.stake?.points || [])

/** ★ 第四轮：序列可注入 ⇒ 峰值也跟着走"当前序列"（注入峰值 > 后端 max_count > 现算） */
const maxCount = computed(() => {
  const injected = Number(props.maxCount)

  if (Number.isFinite(injected) && injected > 0) return injected

  const value = Number(st.stake?.max_count)

  if (props.points) return Math.max(...points.value.map((p) => Number(p.count) || 0), 1)

  if (Number.isFinite(value) && value > 0) return value

  return Math.max(...points.value.map((p) => Number(p.count) || 0), 1)
})

/** ★ 第四轮：加载态 = 两种序列来源任一在加载（底部两张序列分别来自 stake-curve / manual-list） */
const loading = computed(() => Boolean(st.loading.stake || st.loading.manual))

const labels = computed(() => points.value.map((p) => p.stake || ''))
const values = computed(() => points.value.map((p) => Number(p.count) || 0))

/**
 * 閫変腑鍒ゅ畾锛氭部鐢ㄦ棫鐗堛€屼袱濂楀彛寰勯兘璁ゃ€嶇殑鍐欐硶锛坄閬撹矾|桩号` 与裸 `桩号`），
 * 鍙槸鏀规垚杩斿洖**下标**锛屽ソ璁?ECharts 鐨勭郴鍒楁暟鎹€愰」鐫€鑹层€? */
const isPicked = (point) => Boolean(st.stakePick)
  && (st.stakePick === `${point.road_name}|${point.stake}` || st.stakePick === point.stake)

const pickedIndex = computed(() => points.value.findIndex((p) => isPicked(p)))

/** 选中项提示（下方 `.qd-stake-foot`锛涘瓧娈靛叏閮ㄥ彇鎺ュ彛鍘熷€硷級 */
const pickedBar = computed(() => {
  const point = pickedIndex.value >= 0 ? points.value[pickedIndex.value] : null

  if (!point) return null

  return {
    key: `${point.road_name}|${point.stake}`,
    stake: point.stake,
    road_name: point.road_name,
    count: Number(point.count) || 0,
  }
})

/**
 * x 杞村埢搴︿笅鏍囷細鎶界█鍙ｅ緞涓庢棫鐗?`axisTicks` 瀹屽叏涓€鑷达紙鏈€澶?8 涓€侀灏句竴瀹氬湪鍐呫€佷腑闂村潎鍒嗭級銆? * ECharts 类目轴的 `axisLabel.interval` 鍙互浼犲嚱鏁帮紝鎵€浠ヨ兘绮剧‘澶嶇幇杩欑粍涓嬫爣銆? */
const tickIndices = computed(() => {
  const n = points.value.length

  if (!n) return new Set()

  const count = Math.min(8, n)

  return new Set(
    Array.from({ length: count }, (_, i) => Math.round((i * (n - 1)) / Math.max(1, count - 1)))
  )
})

/**
 * 每个数据点在**缁樺浘鍖?*鍐呯殑鐧惧垎姣斾綅缃紝渚涢€忔槑鍛戒腑灞傛憜鐐广€? *
 * 涓轰粈涔堣兘绠楀噯锛堜笉鏄及绠楋紝鏄?ECharts 绫荤洰杞?/ 鏁板€艰酱鐨勬棦瀹氬竷灞€锛夛細
 *   路 `xAxis` 鏄?`boundaryGap: true` 鐨勭被鐩酱锛屼笖 `grid.left = grid.right = 0`
 *     鈬?绗?i 涓被鐩甫鐨勪腑蹇?= (i + 0.5) / n锛? *   路 `yAxis.min = 0`銆乣max = 宄板€糮 鈬?鍊?v 距顶 = 1 - v / 宄板€笺€? * 鎵€浠ュ懡涓眰涓嶉渶瑕佺煡閬撶敾甯冨儚绱狅紝璺熺潃绐楀彛缂╂斁鑷姩瀵归綈銆? */
const hitMarks = computed(() => {
  const n = Math.max(1, points.value.length)
  const max = maxCount.value

  return points.value.map((point, index) => ({
    key: `${point.road_name}|${point.stake}`,
    stake: point.stake,
    index,
    style: {
      left: `${(((index + 0.5) / n) * 100).toFixed(3)}%`,
      top: `${((1 - Math.min(1, (Number(point.count) || 0) / max)) * 100).toFixed(3)}%`,
    },
  }))
})

const fly = (point) => {
  const hit = demo.flyToPoint(point)

  if (hit) st.stakePick = `${point.road_name}|${point.stake}`
}

/** 鐐圭 index 涓々鍙凤細鍛戒腑灞傜殑 DOM 鐐瑰嚮涓?ECharts 鐨?canvas 点击都收口到这里 */
const flyAt = (index) => {
  const point = Number.isInteger(index) && index >= 0 ? points.value[index] : null

  if (point) fly(point)
}

/** ECharts 点击透传：柱与折点都能点（非 series 鐨勭偣鍑讳笉澶勭悊锛?*/
const onChartClick = (params) => {
  if (!params || params.componentType !== 'series') return

  flyAt(params.dataIndex)
}

// ---------------------------------------------------------------------------
// 鈽?閫変腑鍙嶉淇 + 涓€娆°€屾敞鎰忋€嶅姩鏁堬紙2026-09-20锛?//
// 鍘熸潵鐨勯棶棰橈紙瀹炴祴浠ｇ爜璺緞锛夛細鏈崱鐢?`bar.key`（`道路|桩号`）与 `st.stakePick` 姣斿锛?// 鑰?`useQatarDemo.flyToPoint()` 写入的是**桩号**（`st.stakePick = point.stake`锛夆€斺€?// 于是 `is-active` 姘歌繙涓嶆垚绔嬨€佷笅鏂?宸查鍚?鈥?涔熸案杩滃彇涓嶅埌琛岋紙娓叉煋鎴?"宸查鍚?鈥?鈥?锛夈€?// 这里改成**涓ょ鍙ｅ緞閮借**锛堜笉淇敼琚鏀圭殑 useQatarDemo.js）：
//   路 底图/接口写入的桩号；
//   路 缁勪欢鑷韩鐐归€夊啓鍏ョ殑 `道路|桩号`銆?// 骞惰ˉ涓€娆?0.78s 鐨勩€屾敞鎰忋€嶅姩鏁堬紙鍙窇涓€娆★紝涓嶅惊鐜級锛岃"鐐逛簡鍝釜妗╁彿"鏈夋槑纭弽棣堛€?// ---------------------------------------------------------------------------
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

watch(() => String(st.stakePick || ''), (value) => {
  if (!value || motionReduced()) return

  notice.value = true
  if (noticeTimer) window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => {
    notice.value = false
    noticeTimer = null
  }, 820)
})

/**
 * ECharts option锛?*函数形式**锛夈€? *
 * 涓轰粈涔堢敤鍑芥暟锛氶鑹插繀椤昏窡鐫€ `<html data-theme>` 璧帮紝鑰?EChart 灏佽鍦ㄤ富棰樺垏鎹㈡椂浼氱敤鏂拌壊鏉? * **閲嶆柊璋冪敤涓€娆?*这个函数 鈥斺€?鎵€浠ヨ繖閲屼竴涓鑹插瓧闈㈤噺閮戒笉鍐欙紝鍏ㄩ儴鍙栬嚜娉ㄥ叆鐨?palette銆? * 涓轰粈涔堝闈㈣繕濂椾竴灞?computed：函数形式的 props 寮曠敤涓嶄細鑷繁鍙橈紝鏁版嵁鍒锋柊鏃跺皝瑁呮劅鐭ヤ笉鍒帮紱
 * 鍦?computed 閲岃涓€閬嶆暟鎹紙points / 宄板€?/ 选中下标 / 刻度下标 / notice），
 * 杩斿洖鐨勫嚱鏁拌韩浠藉氨浼氶殢鏁版嵁鍙樺寲锛屽皝瑁呬篃灏辫窡鐫€閲嶇敾銆? */
const option = computed(() => {
  const list = points.value
  const axisLabels = labels.value
  const series = values.value
  const max = maxCount.value
  const picked = pickedIndex.value
  const keep = tickIndices.value
  const flashing = notice.value && picked >= 0

  return (palette) => {
    // 简约版：只取面积色板的两个端点 + 一条描边色（都来自主题令牌，不写死颜色）
    const stroke = palette.areaStroke
    const grad = {
      type: 'linear',
      x: 0,
      y: 0,
      x2: 0,
      y2: 1,
      colorStops: [
        { offset: 0, color: palette.areaFrom },
        { offset: 1, color: palette.areaTo },
      ],
    }
    const pickedDot = picked >= 0 && series[picked] !== undefined
      ? {
          symbol: 'circle',
          symbolSize: 8,
          silent: true,
          label: { show: false },
          itemStyle: {
            color: palette.warn,
            borderColor: palette.bg,
            borderWidth: 1.5,
            opacity: flashing ? 0.35 : 1,
          },
          data: [{ coord: [picked, series[picked]] }],
        }
      : undefined

    return {
      // 动效统一走 chartMotion()：320ms + 尊重 prefers-reduced-motion（全项目同一口径）
      ...chartMotion(),
      grid: {
        left: 0,
        right: 0,
        top: `${GRID_TOP.value * 100}%`,
        bottom: `${GRID_BOTTOM.value * 100}%`,
        containLabel: false,
      },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'none' },
        confine: true,
        backgroundColor: palette.tooltipBg,
        borderColor: palette.tooltipBorder,
        borderWidth: 1,
        padding: [5, 9],
        textStyle: { color: palette.tooltipText, fontSize: 11, fontFamily: palette.fontFamily },
        // 圆角走统一控件令牌（写死的 9px 是全屏第三个圆角口径）；
      // 阴影保留：浮层自身的浮起投影，不是"面"。
      extraCssText: 'border-radius:var(--qd-ctl-r,8px);box-shadow:0 6px 18px rgba(15,36,71,.14);',
        // 只留两行：桩号 + 病害数（其余信息在下方标注条里，不重复）
        formatter: (params) => {
          const first = Array.isArray(params) ? params[0] : params
          const point = first ? list[first.dataIndex] : null

          if (!point) return ''

          return `${point.stake || ''}<br/>${t('qd.slice.defects')} ${Number(point.count) || 0}`
        },
      },
      xAxis: {
        type: 'category',
        data: axisLabels,
        // ★ 命中层依赖：类目带中心 = (i + .5) / n
        boundaryGap: true,
        // 极简：类目轴只留桩号标签（10px / --qd-sub 字色），轴线与刻度线一律不画
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          show: true,
          fontSize: 10,
          margin: 7,
          color: palette.axisLabel,
          interval: (index) => keep.has(index),
        },
      },
      yAxis: {
        type: 'value',
        // ★ 命中层依赖 min = 0 / max = 峰值
        min: 0,
        max,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { show: false },
        // 简约：不留网格线（峰值由标题的"N 点位 · 峰值 M"承载）
        splitLine: { show: false },
      },
      series: [
        {
          name: t('qd.slice.defects'),
          type: 'line',
          z: 2,
          smooth: 0.22,
          symbol: 'none', // 简约：不画满屏折点
          lineStyle: { width: 1.8, color: stroke },
          areaStyle: { color: grad },
          emphasis: { focus: 'none' },
          data: series,
          markPoint: pickedDot,
        },
      ],
    }
  }
})

onBeforeUnmount(() => {
  if (noticeTimer) window.clearTimeout(noticeTimer)
})
</script>

<template>
  <div class="qd-stake-block" :class="{ 'is-compact': compact }">
    <!-- 紧凑带：左上角一枚 9px 小标签说明"这条小曲线是什么"，不占布局、不吃事件
         （pointer-events:none ⇒ 不会挡住第一个可点数据点） -->
    <span v-if="compact" class="qd-stake-band-label">{{ t('qd.bottom.viewStake') }}</span>

    <div class="qd-stake-wrap">
      <!--
        鍥捐〃鏈綋锛欵Charts锛堢被鍚嶆部鐢?qd-stake锛夈€傜埗绾?.qd-stake-wrap 鏄?flex:1銆佹湁纭畾楂樺害锛?        鎵€浠?height="100%" 鎴愮珛锛涚┖鎬?鍔犺浇鎬佺洿鎺ヤ氦缁?EChart 灏佽锛坋l-empty / showLoading），
        鏂囨浠嶇敤鏈〉鏃㈡湁璇嶆潯 qd.common.empty / qd.common.loading銆?        鍔犺浇涓嵆浣挎殏鏃舵病鏈夋暟鎹篃涓嶇畻"绌烘€?锛屽惁鍒欎細鎶?鍔犺浇涓€?鏄剧ず鎴?暂无数据"銆?      -->
      <EChart
        class="qd-stake"
        :option="option"
        :empty="!points.length && !loading"
        :loading="loading"
        :aria-label="t('qd.bottom.title')"
        :empty-text="t('qd.common.empty')"
        :loading-text="t('qd.common.loading')"
        @click="onChartClick"
      />

      <!--
        鍛戒腑灞傦細鎶?姣忎釜鍙偣鏁版嵁鐐?杩樺師鎴?DOM 锚点 `data-role="qd-stake-point"`
        锛堝巻鍙查獙鏀惰剼鏈寜瀹冭鏁般€佺偣鍑伙紱涔熸槸"点曲线上的点 鈫?椋炶"鐨勭簿纭惤鐐癸級銆?        浣嶇疆涓?ECharts 瀹屽叏鍚屽彛寰勶紙瑙?hitMarks 娉ㄩ噴锛夛紝涓婁笅杈圭晫涓?option.grid 共用 GRID_* 甯搁噺銆?        瀹瑰櫒鏈韩 pointer-events:none锛屽彧鏈夋瘡涓皬鍦嗙偣鍚冧簨浠?鈥斺€?ECharts 鐨?tooltip 涓嶅彈褰卞搷銆?        娉細杩欓噷鐢ㄧ墿鐞嗗畾浣嶏紙left/top），RTL 涓嬩笉浼氶暅鍍忥紝涓?ECharts 鐢诲竷鐨勫潗鏍囨柟鍚戜竴鑷淬€?      -->
      <div
        v-if="points.length"
        class="qd-stake-hit"
        :style="{ top: `${GRID_TOP.value * 100}%`, bottom: `${GRID_BOTTOM.value * 100}%` }"
      >
        <button
          v-for="mark in hitMarks"
          :key="mark.key"
          type="button"
          class="qd-stake-point"
          tabindex="-1"
          :style="mark.style"
          data-role="qd-stake-point"
          :data-stake="mark.stake"
          :aria-label="mark.stake"
          @click="flyAt(mark.index)"
        />
      </div>
    </div>

    <!-- 褰撳墠閫変腑鎻愮ず锛氭々鍙?/ 道路 / 鐥呭鏁帮紙鍏ㄩ儴鍙栨帴鍙ｅ師鍊硷紱淇浜?鍙栦笉鍒拌"的比对口径） -->
    <div v-if="pickedBar && !compact" class="qd-stake-foot" data-role="qd-stake-picked" :data-stake="pickedBar.stake">
      <span>
        {{ t('qd.bottom.flew', {
          road: pickedBar.road_name || '',
          stake: pickedBar.stake || '',
          count: fmtNum(pickedBar.count ?? 0),
        }) }}
      </span>
    </div>
  </div>
</template>

<style scoped>
/* 第三轮：根节点不再自带卡片底（卡片在 QdBottomPanel 的 .qd-bottom-grid 上），
   只是一个吃掉剩余高度的 flex 列；紧凑模式则由外层给固定高度（44px 预览带）。 */
.qd-stake-block {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.qd-stake-block.is-compact {
  flex: 0 0 auto;
  height: 44px;
  border-top: 1px dashed var(--qd-line);
  padding-top: 2px;
}
/* 紧凑带的角标：9px 小字、不吃事件（不挡命中点） */
.qd-stake-band-label {
  position: absolute;
  top: 2px;
  inset-inline-start: 0;
  z-index: 1;
  font-size: 9px;
  line-height: 1;
  color: var(--qd-sub);
  pointer-events: none;
}

/* ECharts 鏈綋锛氬悆婊?.qd-stake-wrap 鐨勫墿浣欓珮搴︺€?   鐢?`flex:1` 鑰屼笉鏄櫨鍒嗘瘮楂樺害 鈥斺€?楂樺害鐢?flex 布局直接给出，不依赖"鐧惧垎姣旇兘鍚﹁В鏋?锛?   同时它也让内联的 height:100% 涓?QatarDemoHud 閲屼负鏃?SVG 写的 .qd-stake{height:96px}
   閮戒笉鍐嶅喅瀹氱粯鍥鹃珮搴︼紙鏃х被鍚嶄繚鐣欙紝鏍峰紡涓嶅啀琚緷璧栵級銆?*/
.qd-stake {
  flex: 1;
  min-height: 0;
}

/* 鐐瑰懡涓眰锛氳创鍦ㄧ粯鍥惧尯涔嬩笂锛堜笂涓嬭竟鐣岀敱妯℃澘鐢?GRID_TOP / GRID_BOTTOM 给出，与 option.grid 鍚屾簮锛?   鎵€浠ュ悓涓€浠藉父閲忔敼涓€澶勫嵆鍙級銆傚鍣ㄦ湰韬笉鍚冧簨浠躲€?*/
.qd-stake-hit {
  position: absolute;
  left: 0;
  right: 0;
  pointer-events: none;
}

/* 每个数据点的透明命中区：既是 `data-role="qd-stake-point"` 閿氱偣锛屼篃鏄?点曲线上的点 鈫?椋炶"鐨勮惤鐐广€?   鐢?transparent 鑰屼笉鏄?opacity:0 鈥斺€?鏃㈣鑳借楠屾敹鑴氭湰鍒や负"鍙"锛屼篃涓嶈兘寮曞叆浠讳綍鏂扮殑瑙嗚銆?   物理定位（left/top + 璐?margin 居中），RTL 下不镜像，与 ECharts 鐢诲竷鏂瑰悜涓€鑷淬€?*/
.qd-stake-point {
  position: absolute;
  width: 14px;
  height: 14px;
  margin: -7px 0 0 -7px;
  /* 14x14 的透明命中区：既要能被验收脚本判为『可见』（占位真实、可点），
     又不能引入任何视觉元素 —— 所以只给形状和指针，不给底色。 */
  border-radius: 50%;
  cursor: pointer;
  pointer-events: auto;
  /* 2026-09-22 事故残留修复：命中区用的是原生 <button>，而项目里**没有**任何全局 button 重置
     （styles/base.css 只管 .btn 这个类），少了下面这几条就会露出 UA 默认的
     灰底 + 2px 边框 —— 每个数据点各一个（qa-demo 下 58 个）会直接画在曲线上。 */
  padding: 0;
  border: 0;
  background: transparent;
  appearance: none;
  /* 聚焦环留出偏移，键盘/脚本聚焦时圆点不被盖住 */
  outline-offset: 2px;
}

/*
 * 重建说明（2026-09-21 18:34）
 *   本文件此前被一次错误的编码写入**截断**：截断点落在上面 margin 那行的注释里，
 *   导致 `.qd-stake-point` 这条规则未闭合，且它**之后的全部样式规则整体丢失**。
 *   此处补上了让『点底部曲线数据点 -> 相机飞行』这条交互可用的最小属性；
 *   丢失的其它规则（选中态高亮等）需按原意图重写。
 *   损坏前原文与各次修复前的快照见 local/backup/corrupt-forensics-* 。
 */
</style>
