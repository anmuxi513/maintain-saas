<script setup>
/**
 * 成因分析 · 变量显著度雷达图（**ECharts 渲染**）
 *
 * ★ 业务红线（v3 §5.3.1）：**缺数据的维度必须留缺口，不得补 0**。
 *   这条在 ECharts 的 radar 系列上表达不出来（缺失值会被画成"缩到圆心的点"并且多边形强制闭合，
 *   见 charts/causeRadarOption.js 文件头的源码依据），所以：
 *     · 轴 / 网格 / 维名 → ECharts 的 radar 组件（多边形网格 + rich 富文本标签）
 *     · 数据面          → 一个 custom 系列，**按连续非空段**逐段绘制，缺口处什么都不画
 *   缺口因此是"没有图形"，不可能是"0 或者很小的值"。
 *
 * ★ 数据接入与改造前**完全一致**：仍然只读 `radar.indicator` / `radar.series[0].value`
 *   （值原样透传，null 保持 null），`null_dims` / `value_basis` / `formula` 只用于图注文案，
 *   前端不做任何补值、重算或口径转换。
 *
 * ★ props 全部保留（含可选配色），默认值改为 null = 交给色板（禁止写死颜色）；
 *   `/globe` 浮层传进来的那套颜色仍然原样生效，卡片无需改动。
 */
import { computed } from 'vue'

import EChart from './charts/EChart.vue'
import { buildCauseRadarOption, buildRadarModel, RADAR_BASE } from './charts/causeRadarOption'
import { chartMotion, withAlpha } from './charts/chartPalette'

const props = defineProps({
  radar: { type: Object, required: true },
  /** 渲染尺寸（CSS 像素，正方形）。默认 340 = 改造前尺寸 */
  size: { type: Number, default: 340 },
  /** 标注字号（基准 340 下的像素值，会按 size 等比换算；默认 11 = 改造前字号） */
  labelSize: { type: Number, default: 11 },
  /** 数据面描边色（不传 = 色板 danger） */
  stroke: { type: String, default: null },
  /** 数据面填充色（不传 = 描边色 16% 透明） */
  fill: { type: String, default: null },
  /** 网格（多边形圈）颜色（不传 = 色板网格线） */
  gridColor: { type: String, default: null },
  /** 轴线（辐条）颜色（不传 = 色板坐标轴色） */
  spokeColor: { type: String, default: null },
  /** 维名颜色（不传 = 色板主文本色） */
  labelColor: { type: String, default: null },
  /** 缺数据维度的颜色（不传 = 色板次要文本色） */
  missingColor: { type: String, default: null },
  /** 是否显示图下方的口径说明（浮层里空间紧张，可关掉，说明文字由卡片自己写一行） */
  showMeta: { type: Boolean, default: true },
  /** 可选无障碍标签（多语言用）；不传 = 原中文，既有用法不受影响 */
  ariaLabel: { type: String, default: '变量显著度雷达图' },
  /**
   * 可选文案（多语言用）：{ valueBasis, formulaOpen, formulaClose, missingPrefix, missingStrong, missingSuffix, noMissing, dimsSep }
   * 不传 = 原有中文文案，/globe 浮层与既有用法的呈现一字未变。
   */
  labels: { type: Object, default: null },
})

/** 图下口径说明的文案（可选；不传 = 原有中文） */
const L = computed(() => ({
  valueBasis: props.labels?.valueBasis ?? '取值口径：',
  formulaOpen: props.labels?.formulaOpen ?? '（',
  formulaClose: props.labels?.formulaClose ?? '）',
  missingPrefix: props.labels?.missingPrefix ?? '缺数据维度留缺口（',
  missingStrong: props.labels?.missingStrong ?? '不得补 0',
  missingSuffix: props.labels?.missingSuffix ?? '）：',
  noMissing: props.labels?.noMissing ?? '本图无缺数据维度',
  dimsSep: props.labels?.dimsSep ?? '、',
}))

/** 轴序 / 缺口分段（与 ECharts radar.indicator 同序） */
const model = computed(() => buildRadarModel(props.radar))

/** 尺寸换算基准：原手写 SVG 的 viewBox 是 340，字号与维名外移量都按 size/340 等比换算 */
const scale = computed(() => props.size / RADAR_BASE)

const nullDims = computed(() => props.radar?.null_dims || [])

/**
 * 画布容器尺寸：宽高都取 size（与原 SVG 的 width/height 一致，容器尺寸确定，ECharts 才量得到边），
 * `maxWidth: 100%` 让窄栏（HUD 卡 / 小窗）里跟着父级变窄 —— 雷达半径按 min(宽,高) 算，不会溢出。
 */
const boxStyle = computed(() => ({
  width: `${props.size}px`,
  maxWidth: '100%',
  height: `${props.size}px`,
}))

/** 画布外的语义锚点：canvas 图对 DOM 不可见，维名/缺数据维度以 data-* 保留下来（无视觉影响） */
const dimsText = computed(() => model.value.labels.join(L.value.dimsSep))
const missingText = computed(() => model.value.labels.filter((_, i) => model.value.missing[i]).join(L.value.dimsSep))

/** 颜色：props 显式传入优先（/globe 卡片），否则一律取色板 */
const resolveColors = (p) => {
  const stroke = props.stroke || p.danger

  return {
    stroke,
    fill: props.fill || withAlpha(stroke, 0.16),
    grid: props.gridColor || p.grid,
    spoke: props.spokeColor || p.axisLine,
    label: props.labelColor || p.text,
    missing: props.missingColor || p.textSecondary,
  }
}

/**
 * option 由**函数**给出（EChart 契约）：主题切换时封装会用新色板再调一次，
 * 所以配色一定跟着主题变，而数据（props.radar）仍是唯一来源。
 */
const optionFactory = computed(() => (palette) => buildCauseRadarOption({
  model: model.value,
  colors: resolveColors(palette),
  palette,
  fontSize: props.labelSize * scale.value,
  nameGap: 28 * scale.value,
  dotRadius: 3 * scale.value,
  motion: chartMotion(),
}))
</script>

<template>
  <div class="radar-wrap" :class="{ 'is-bare': !showMeta }">
    <div
      class="radar"
      :style="boxStyle"
      :data-dims="dimsText"
      :data-missing-dims="missingText"
      :data-missing-count="model.missing.filter(Boolean).length"
    >
      <EChart :option="optionFactory" height="100%" :aria-label="ariaLabel" />
    </div>

    <div v-if="showMeta" class="radar-meta">
      <p class="item-meta">{{ L.valueBasis }}{{ radar.value_basis }}{{ L.formulaOpen }}{{ radar.formula }}{{ L.formulaClose }}</p>
      <p v-if="nullDims.length" class="warn-text">
        {{ L.missingPrefix }}<b>{{ L.missingStrong }}</b>{{ L.missingSuffix }}{{ nullDims.join(L.dimsSep) }}
      </p>
      <p v-else class="item-meta">{{ L.noMissing }}</p>
    </div>
  </div>
</template>

<style scoped>
.radar-wrap { display: flex; gap: 18px; align-items: center; flex-wrap: wrap; }
.radar-wrap.is-bare { display: block; gap: 0; }
/* 画布容器：默认 size×size；窄栏里被 max-width 压窄（容器不是固定宽，ResizeObserver 会跟上） */
.radar { flex: 0 0 auto; }
.radar-meta { flex: 1 1 220px; min-width: 200px; }
</style>
