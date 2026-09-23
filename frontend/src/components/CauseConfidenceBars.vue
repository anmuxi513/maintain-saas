<script setup>
/**
 * 成因分析 · 置信度条形图（**ECharts 渲染**）
 *
 * 红线（v3 §5.3.2）与迁移后的对应关系：
 *   R3「无法判断」→ confidence 为 null：**值取 0**（ECharts 里就是"没有条"），
 *      轨道保留**虚线空框**（bar 的 showBackground + backgroundStyle.borderType='dashed'），
 *      绝不放一根 0 长条或补 0 的实心条；
 *   R4 已排除方向**同一个 `.bars` 列表里列出**，空框换色并叠斜纹（decal），条尾写「已排除 · —」；
 *   R9 条尾**直接印出「等级 · 分值」**（画布上的 label，位置 = 轨道右端；DOM 里另留一份
 *      视觉隐藏的同文本 `<span class="tail">`，供读屏与文本抽取），证据标签逐条列出（不变）。
 *
 * ★ 布局与信息量都不降级：名称 / 分类 chip / 证据标签 / 底部「分值规则」**仍是原来的 DOM 结构**
 *   （网格列、紧凑版两列布局、字号都保留），只有"轨道"那一段从 `div.emptybox + div.fill + span.tail`
 *   换成了 ECharts 画布；因此不存在画布行与 DOM 行对不齐的问题。
 * ★ 数据接入未变：只读 `bars.series` / `bars.level_colors` / `bars.score_rule`，口径与取值规则原样。
 * ★ props 全部保留；`palette` 默认改为 null = 走色板（禁止写死颜色），/globe 卡片传入的那套仍然优先生效。
 */
import { computed } from 'vue'

import EChart from './charts/EChart.vue'
import { chartMotion, withAlpha, useChartPalette } from './charts/chartPalette'
import { buildConfidenceRowOption } from './charts/causeBarsOption'

const props = defineProps({
  bars: { type: Object, required: true },
  /** 紧凑版：两列网格 + 小字号，适合窄卡片（不隐藏任何信息，只改排版） */
  compact: { type: Boolean, default: false },
  /** 是否显示底部的「分值规则」一行 */
  showRule: { type: Boolean, default: true },
  /** 可选配色（后台页面不传 = 用色板主题色；浅色玻璃浮层传一套更淡的） */
  palette: { type: Object, default: null },
  /**
   * 可选文案（多语言用）：{ excluded, indeterminate, scoreRule }
   * 不传 = 原有中文文案，CauseView.vue 的既有用法不受影响。
   */
  labels: { type: Object, default: null },
})

const palette = useChartPalette()

/** 文字/线/标签的色（props.palette 显式传入优先） */
const toneOf = (p) => ({
  text: p.text,
  muted: p.textSecondary,
  border: p.axisLine,
  tagBg: withAlpha(p.primary, 0.07),
  tagText: p.text,
  ...(props.palette || {}),
})

const tones = computed(() => toneOf(palette.value))

/** 等级色：色板语义色打底，后端 level_colors 优先 */
const levelColorsOf = (p) => ({ 高: p.danger, 中: p.warn, 低: withAlpha(p.textSecondary, 0.5) })

/** 尾部文案与分值规则前缀词条（可选；不传 = 原有中文） */
const tailLabels = computed(() => ({
  excluded: props.labels?.excluded || '已排除 · —',
  indeterminate: props.labels?.indeterminate || '无法判断 · —',
  scoreRule: props.labels?.scoreRule || '分值规则：',
}))

const rows = computed(() => props.bars?.series || [])

function isVoid(s) {
  return s.excluded || s.level === '无法判断' || s.confidence === null || s.confidence === undefined
}

/** 条长（0~1）：无法判断/已排除 = 0；其余按原规则（最小 2%，0.02 也看得见） */
function barValue(s) {
  if (isVoid(s)) return 0

  return Math.max(2, Math.round((s.confidence || 0) * 100)) / 100
}

function tail(s) {
  if (s.excluded) return tailLabels.value.excluded
  if (isVoid(s)) return tailLabels.value.indeterminate

  return `${s.level} · ${Number(s.confidence).toFixed(2)}`
}

/** 轨道几何：与原 CSS 一致（普通 20px/14px、紧凑 16px/10px） */
const track = computed(() => (props.compact
  ? { height: 16, barWidth: 10, fontSize: 10 }
  : { height: 20, barWidth: 14, fontSize: 12 }))

/** 空框的语义化标记（虚线空框 = 无法判断/已排除的呈现方式；canvas 里画，DOM 上留锚点） */
const frameKind = (s) => (s.excluded ? 'excluded' : (isVoid(s) ? 'void' : 'track'))

/** one row → 函数式 option（EChart 契约：主题切换时用新色板重调） */
const rowOption = (s, p) => {
  const tonesNow = toneOf(p)
  const colorsNow = { ...levelColorsOf(p), ...(props.bars?.level_colors || {}) }
  const trackNow = track.value
  const voidNow = isVoid(s)

  return buildConfidenceRowOption({
    value: barValue(s),
    barColor: voidNow ? 'transparent' : (colorsNow[s.level] || p.textSecondary),
    frame: { color: voidNow ? withAlpha(p.textSecondary, 0.65) : tonesNow.border },
    excluded: Boolean(s.excluded),
    stripeColor: withAlpha(p.textSecondary, 0.12),
    tail: {
      text: tail(s),
      color: voidNow ? p.textSecondary : tonesNow.text,
      background: withAlpha(p.cardBg, 0.86),
      fontSize: trackNow.fontSize,
    },
    geometry: trackNow,
    motion: chartMotion(),
  })
}

const rowOptions = computed(() => rows.value.map((s) => (p) => rowOption(s, p)))

const rowAria = (s) => `${s.cause}${s.category ? ` · ${s.category}` : ''}：${tail(s)}`
</script>

<template>
  <div class="bars" :class="{ 'is-compact': compact }">
    <div
      v-for="(s, i) in rows"
      :key="i"
      class="row"
      :class="{ void: isVoid(s), excluded: s.excluded }"
      :style="{ color: tones.text }"
    >
      <div class="cause">
        <span class="name" :style="{ color: tones.text }">{{ s.cause }}</span>
        <span v-if="s.category" class="cat" :style="{ color: tones.muted, borderColor: tones.border }">{{ s.category }}</span>
      </div>

      <div class="barwrap" :data-emptybox="frameKind(s)" :style="{ height: `${track.height}px` }">
        <!-- 虚线空框 + 实心条 + 条尾「等级 · 分值」全部由 ECharts 画 -->
        <EChart class="bar-track" :option="rowOptions[i]" :height="track.height" :aria-label="rowAria(s)" />
        <!-- 同文本镜像：画布对 DOM 不可见，这里留一份给读屏/文本抽取（aria-hidden 避免重复朗读） -->
        <span class="tail" aria-hidden="true">{{ tail(s) }}</span>
      </div>

      <div class="tags">
        <span
          v-for="(t, ti) in s.evidence_tags || []"
          :key="ti"
          class="tag"
          :style="{ color: tones.tagText, background: tones.tagBg }"
        >{{ t }}</span>
      </div>
    </div>
    <p v-if="showRule" class="item-meta rule" :style="{ color: tones.muted }">{{ tailLabels.scoreRule }}{{ bars.score_rule }}</p>
  </div>
</template>

<style scoped>
.bars { display: flex; flex-direction: column; gap: 10px; }
.row { display: grid; grid-template-columns: minmax(180px, 1.4fr) minmax(220px, 2fr) minmax(160px, 1.6fr); gap: 10px; align-items: center; }
.cause { font-size: 13px; }
.cause .cat { margin-left: 6px; font-size: 11px; border: 1px solid; border-radius: 4px; padding: 0 4px; }
.barwrap { position: relative; display: flex; align-items: center; min-width: 0; }
.bar-track { flex: 1 1 auto; }
/* 条尾文本镜像：视觉上不占位（画布已画），只保留文本语义 */
.tail { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.tags { display: flex; flex-wrap: wrap; gap: 4px; }
.tag { font-size: 11px; border-radius: 4px; padding: 1px 5px; }
.rule { margin-top: 4px; }

/* ---- 紧凑版（/globe 340px 宽的浮层卡片用）：两列网格 + 小字号 ----
   注意：只改排版，不动任何取值/等级/证据标签的呈现规则。 */
.bars.is-compact { gap: 7px; }
.bars.is-compact .row { grid-template-columns: minmax(96px, 1.15fr) minmax(110px, 1fr); gap: 6px; align-items: start; }
.bars.is-compact .cause { font-size: 11px; line-height: 1.35; }
.bars.is-compact .cause .cat { font-size: 9.5px; padding: 0 3px; }
.bars.is-compact .tags { grid-column: 1 / -1; margin-top: -2px; }
.bars.is-compact .tag { font-size: 9.5px; padding: 0 4px; line-height: 1.5; }
.bars.is-compact .rule { font-size: 10px; }
</style>
