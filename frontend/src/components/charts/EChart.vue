<template>
  <div
    ref="hostEl"
    class="echart-host"
    data-role="echart"
    :data-chart-ready="ready ? '1' : '0'"
    :data-series="seriesCount"
    :data-dark="isDark ? '1' : '0'"
    :data-empty="empty ? '1' : '0'"
    :data-loading="loading ? '1' : '0'"
    :style="{ height: hostHeight }"
  >
    <!-- 空态：Element Plus 的 el-empty（本项目 Element Plus 的首个落地场景） -->
    <el-config-provider v-if="empty" :locale="epLocale">
      <el-empty class="echart-empty" :image-size="64" :description="emptyDescription" />
    </el-config-provider>

    <!-- 图表挂载点：canvas 渲染器，ECharts 往这里塞 <canvas> -->
    <div
      v-else
      ref="canvasEl"
      class="echart-canvas"
      role="img"
      :aria-label="ariaLabel || undefined"
    />
  </div>
</template>

<script setup>
/**
 * EChart —— 全项目统一的 ECharts 封装（**调用方不需要 import echarts**）。
 *
 * ────────────────────────────────────────────────────────────
 * props
 *   option     {Object|Function} 必填。两种写法：
 *              · 函数 `(palette, theme) => option对象`（**推荐**）：拿到当前主题的具体
 *                色值自己拼；主题切换时封装会**重新调用一次**，所以配色一定跟着变。
 *              · 普通对象 `{ xAxis: ..., series: [...] }`：封装把色板"注入"到没写颜色的
 *                地方（坐标轴 / 网格线 / tooltip / 图例字色 / 面积渐变…）。
 *                **你显式写过的颜色优先** —— 想让整张图完全跟随主题就用函数形式。
 *   height     {String|Number} 默认 '100%'（数字按 px 处理）。容器必须有确定高度。
 *   empty      {Boolean} 默认 false。true = 显示 el-empty 空态且**不初始化图表**
 *              （此时 option / loading 都不生效）；false→true 会 dispose 实例，
 *              true→false 会重新初始化并重设 option。
 *   loading    {Boolean} 默认 false。用 ECharts 自带 showLoading 覆盖层（理由见文末）。
 *   ariaLabel  {String}  可选。写到容器上（role="img" + aria-label）。
 *   emptyText  {String}  可选。空态文案，默认取 i18n 的 common.empty（"暂无数据"）。
 *   loadingText{String}  可选。加载文案，默认取 i18n 的 common.loading。
 *   autoResize {Boolean} 默认 true。是否跟随容器尺寸自适应（一般别关）。
 *   setOptionOpts {Object} 默认 `{ notMerge: true, lazyUpdate: false }`。
 *
 * expose
 *   getInstance() → ECharts 实例；未初始化（empty / 尺寸为 0 / 已卸载）时返回 null。
 *                   拿到后可以自己绑事件：`c.getInstance()?.on('click', handler)`。
 *   resize()      → 手动触发一次尺寸校正（一般不用，ResizeObserver 已经管了）。
 *   chart()       → getInstance() 的别名（老写法兼容）。
 *
 * emits
 *   ready(chart)  首帧画完（用于"图真的出来了"的验收断言）
 *   click(params) ECharts 的 click 事件透传
 *
 * DOM
 *   根元素固定是 `<div class="echart-host" data-role="echart">`，内部是 ECharts 的 div
 *   （canvas 渲染器）。空态时内部换成 el-empty。
 *   另外挂了几个验收用属性：`data-chart-ready="0|1"`、`data-series="<序列条数>"`、
 *   `data-dark="0|1"`、`data-empty="0|1"`、`data-loading="0|1"`（脚本/CDP 直接断言状态，
 *   不必去猜 canvas 像素）。
 *
 * ────────────────────────────────────────────────────────────
 * 行为契约（三路迁移可以依赖）：
 *   1. **尺寸自适应**：ResizeObserver 盯**容器自身**（不是 window.resize）——
 *      卡片折叠/展开、拖拽改宽、父级 flex 重排都能跟上；容器尺寸为 0 时**不初始化、
 *      不 resize**，等它重新有尺寸再补（所以可以先渲染、后展开）。
 *   2. **主题自适应**：MutationObserver 盯 `<html data-theme>`，变化时用**新色板重新
 *      setOption**（强制 notMerge）—— 实例、数据、事件都不丢，颜色立刻跟着变。
 *   3. **卸载清理**：dispose() + 断开 ResizeObserver / MutationObserver + 取消挂起的 rAF。
 *   4. **不往 window 上挂任何东西**：全部是实例级监听，多张图互不影响。
 *   5. **setOption 默认整体替换**（notMerge: true）：本项目图表经常"从 4 条序列变 3 条"，
 *      合并更新会留下幽灵序列。数据本身在 option 里，整体替换不会丢数据。
 *
 * 为什么 loading 用 ECharts 自带 showLoading 而不是 el-skeleton：
 *   showLoading 是画在**图表区域之上**的覆盖层——坐标系、画布尺寸、容器高度都不变，
 *   加载完成只是揭开遮罩，没有"骨架屏换真图"的布局跳动；它也天然覆盖"已有数据、正在
 *   刷新下一帧"这种最常见场景。el-skeleton 适合"整块区域首次加载"的卡片级骨架，
 *   那属于卡片的事，不属于图表封装的事。空态用 el-empty 则更贴切（插画 + 文案 + 可传文案）。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import { t } from '../globe/i18n'
import { THEME_ATTR, applyPaletteToOption, paletteFor, readTheme } from './chartPalette'
import { echarts } from './echartsCore'
import { themeNameFor } from './echartsTheme'
import { epLocale } from './themeBridge'

const props = defineProps({
  option: { type: [Object, Function], required: true },
  height: { type: [String, Number], default: '100%' },
  empty: { type: Boolean, default: false },
  loading: { type: Boolean, default: false },
  ariaLabel: { type: String, default: '' },
  emptyText: { type: String, default: '' },
  loadingText: { type: String, default: '' },
  autoResize: { type: Boolean, default: true },
  setOptionOpts: {
    type: Object,
    default: () => ({ notMerge: true, lazyUpdate: false }),
  },
})

const emit = defineEmits(['ready', 'click'])

const hostEl = ref(null)
const canvasEl = ref(null)
const ready = ref(false)
/** 序列条数：验收脚本据此断言"数据真的进去了" */
const seriesCount = ref(0)

/** 当前主题（'light' | 'dark'），由 <html data-theme> 驱动 */
const theme = ref(readTheme())
/** 当前色板（具体色值） */
const palette = computed(() => paletteFor(theme.value))
const isDark = computed(() => theme.value === 'dark')

const hostHeight = computed(() =>
  typeof props.height === 'number' ? `${props.height}px` : props.height,
)
const emptyDescription = computed(() => props.emptyText || t('common.empty'))
const loadingLabel = computed(() => props.loadingText || t('common.loading'))

/* ------------------------------------------------------------
   ECharts 实例 —— **故意用普通变量**：实例不能被 Vue 变成响应式代理，
   否则 ECharts 内部大量的循环引用会被依赖收集，既慢又容易出怪问题。
   ------------------------------------------------------------ */
let chart = null

/** 计算最终 option：函数形式先按 (palette, theme) 取值，再统一做色板兜底注入 */
const resolveOption = () => {
  const p = palette.value
  const raw = typeof props.option === 'function' ? props.option(p, theme.value) : props.option

  if (!raw || typeof raw !== 'object') {
    if (import.meta.env?.DEV) {
      console.warn('[EChart] option 为空或不是对象，本次忽略：', raw)
    }

    return null
  }

  return applyPaletteToOption(raw, p)
}

/** 加载态覆盖层（ECharts 自带 showLoading） */
const applyLoading = () => {
  if (!chart) return

  if (!props.loading) {
    chart.hideLoading()
    return
  }

  const p = palette.value

  chart.showLoading('default', {
    text: loadingLabel.value,
    color: p.primary2, // 转圈颜色
    textColor: p.textSecondary,
    maskColor: p.mask, // 蒙层（浅色白 / 深色深蓝，跟着主题走）
    fontSize: 12,
    showSpinner: true,
    spinnerRadius: 9,
    lineWidth: 2,
    zlevel: 10,
  })
}

/**
 * 写 option。
 * @param {boolean} forceFull true = 强制 notMerge（主题切换必须用：免得留下旧主题的残余样式）
 */
const applyOption = ({ forceFull = false } = {}) => {
  if (props.empty) return

  if (!chart) {
    initChart()
    return
  }

  const opt = resolveOption()

  if (!opt) return

  try {
    chart.setOption(opt, forceFull ? { ...props.setOptionOpts, notMerge: true } : props.setOptionOpts)
  } catch (error) {
    // 一张图配错了不该把整页拖垮：记日志、保持现状
    console.error('[EChart] setOption 失败', error)
    return
  }

  seriesCount.value = Array.isArray(opt.series) ? opt.series.length : opt.series ? 1 : 0
  applyLoading()

  if (!ready.value) {
    ready.value = true
    emit('ready', chart)
  }
}

const disposeChart = () => {
  if (!chart) return

  chart.dispose()
  chart = null
  ready.value = false
}

/**
 * 初始化实例。
 * 尺寸为 0（卡片折叠 / display:none / 高度还没算出来）时**不初始化**：ECharts 会报
 * "Can't get dom width or height" 并画出 0×0 画布；交给 ResizeObserver 首次回调补。
 */
const initChart = () => {
  if (chart || props.empty) return

  const el = canvasEl.value
  const host = hostEl.value

  if (!el || !host) return

  const { width, height } = host.getBoundingClientRect()

  if (width <= 0 || height <= 0) return

  // HMR / DOM 复用时可能有残留实例（同一 dom 重复 init 会告警）
  const stale = echarts.getInstanceByDom(el)

  if (stale) stale.dispose()

  chart = echarts.init(el, themeNameFor(theme.value), { renderer: 'canvas' })
  chart.on('click', (params) => emit('click', params))

  const opt = resolveOption()

  if (opt) {
    chart.setOption(opt, props.setOptionOpts)
    seriesCount.value = Array.isArray(opt.series) ? opt.series.length : opt.series ? 1 : 0
  }

  applyLoading()

  if (!ready.value) {
    ready.value = true
    emit('ready', chart)
  }
}

/* ------------------------------------------------------------
   尺寸自适应：ResizeObserver 盯容器本身
   （**不能用 window.resize** —— 卡片折叠/展开、拖拽改宽、布局重排都不触发 window.resize）
   ------------------------------------------------------------ */
let resizeObserver = null
let rafId = 0

const handleResize = () => {
  const host = hostEl.value

  if (!host) return

  const { width, height } = host.getBoundingClientRect()

  // 折叠成 0 尺寸时不要 resize（会把画布压成 0）；等它回来
  if (width <= 0 || height <= 0) return

  if (!chart) {
    initChart()
    return
  }

  chart.resize({ animation: { duration: 0 } })
}

/** rAF 节流：拖拽 HUD 卡片时 ResizeObserver 会连续触发，一帧只处理一次 */
const scheduleResize = () => {
  if (rafId) return

  if (typeof requestAnimationFrame !== 'function') {
    handleResize()
    return
  }

  rafId = requestAnimationFrame(() => {
    rafId = 0
    handleResize()
  })
}

/* ------------------------------------------------------------
   主题自适应：<html data-theme> 变化 → 换色板 → 重新 setOption
   ------------------------------------------------------------ */
let attrObserver = null

const onThemeAttrChange = () => {
  const next = readTheme()

  if (next === theme.value) return

  theme.value = next
}

// 主题变了：强制整份重设（数据在 option 里，不会丢；notMerge 是为了不留旧主题残余样式）
watch(theme, () => applyOption({ forceFull: true }))

// option 变了（数据刷新）
watch(() => props.option, () => applyOption(), { deep: true })

watch(
  () => props.loading,
  () => applyLoading(),
)

// 空态切换：进入空态销毁实例（契约：空态不初始化图表），离开空态重建
watch(
  () => props.empty,
  async (isEmpty) => {
    if (isEmpty) {
      disposeChart()
      return
    }

    await nextTick() // 等 v-else 的 canvas div 渲染出来
    initChart()
  },
)

// 高度变化：容器尺寸随之变化，等 DOM 更新后再校正画布
watch(
  () => props.height,
  async () => {
    await nextTick()
    scheduleResize()
  },
)

onMounted(() => {
  if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined') {
    attrObserver = new MutationObserver(onThemeAttrChange)
    attrObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: [THEME_ATTR],
    })
  }

  if (props.autoResize && typeof ResizeObserver !== 'undefined' && hostEl.value) {
    resizeObserver = new ResizeObserver(scheduleResize)
    resizeObserver.observe(hostEl.value) // 首次回调会带一次初始尺寸
  }

  // 容器此刻已有尺寸时立即画第一帧（不等 ResizeObserver 的异步首回调）
  initChart()
})

onBeforeUnmount(() => {
  if (rafId) {
    cancelAnimationFrame(rafId)
    rafId = 0
  }

  resizeObserver?.disconnect()
  resizeObserver = null
  attrObserver?.disconnect()
  attrObserver = null

  disposeChart()
})

defineExpose({
  /** ECharts 实例（未初始化 / 空态 / 已卸载 → null） */
  getInstance: () => chart,
  /** 手动校正尺寸（一般不需要） */
  resize: () => handleResize(),
  /** getInstance 的别名（老写法兼容） */
  chart: () => chart,
})
</script>

<style scoped>
/* 根容器：宽度撑满父级，高度由 height prop 决定（默认 100%） */
.echart-host {
  position: relative;
  display: flex;
  align-items: stretch;
  width: 100%;
  min-width: 0;
  min-height: 0;
}

/* ECharts 的挂载点：必须自己有尺寸，ECharts 不会帮你撑高 */
.echart-canvas {
  width: 100%;
  height: 100%;
  min-width: 0;
  min-height: 0;
}

/* 空态：占满容器并居中。颜色交给 Element Plus 自己的主题变量
   （themeBridge 会把 data-theme 同步成 html.dark，所以空态也跟着换肤） */
.echart-empty {
  width: 100%;
  padding: 6px 0;
}

.echart-empty :deep(.el-empty__description) {
  margin-top: 6px;
}

.echart-empty :deep(.el-empty__description p) {
  font-size: 12px;
  line-height: 1.45;
}
</style>
