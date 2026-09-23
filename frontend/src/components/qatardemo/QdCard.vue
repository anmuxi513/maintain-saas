<script setup>
/**
 * 右栏「小卡」的统一骨架（★ 第五轮布局重构 §6）。
 *
 * ============================================================================
 * 为什么要有这个组件（改之前先读）
 * ============================================================================
 * 第五轮用户第 7 条要求："每张小卡可收缩展开 + 统一节奏（间距/内边距/圆角/卡头字号），
 * **高度成比例，不要一个大一个小**"。改之前右栏 14 张卡各写一份
 * `<section class="qd-card"><header class="qd-card-head">…</header>…</section>`：
 *   · 折叠这件事**无处安放**（没有统一的卡头结构）；
 *   · 卡片间距/内边距靠各文件自己拼，观感自然会漂。
 * 所以本轮把"卡片骨架"收成一个组件：**结构、节奏、折叠状态**只有这一处实现，
 * 各业务卡只负责把自己的标题/副标题/内容塞进来。
 *
 * ============================================================================
 * 对外契约（**验收锚点，不要改**）
 * ============================================================================
 * · 根节点仍是 `<section class="qd-card">`，`data-role` 由 `cardRole` 透传
 *   （`qd-panel-radar` 等既有锚点**一个都没少**；弹框里按 `[data-role=…]` 定位的
 *   栅格规则因此完全不受影响）。
 * · 折叠状态双份暴露（设计定稿 §6.2 的原文口径）：
 *     `[data-collapsed="0|1"]` 挂在**卡根节点**（"这张卡现在是展开还是收起"）
 *     `aria-expanded="true|false"` 挂在**折叠按钮**上（"这个控件管着谁"，无障碍语义正确）
 *   另外按钮上也有 `data-collapsed`，方便脚本从按钮反查卡片状态。
 * · 折叠按钮：`data-role="qd-card-toggle"`（每张卡恰好一个）。
 * · **默认展开**（`defaultCollapsed` 默认 false）。
 *
 * ============================================================================
 * 为什么内容用 `v-show` 而不是 `v-if`
 * ============================================================================
 * 卡里有 ECharts（EChart.vue 的契约第 1 条就是"容器尺寸为 0 时不初始化、不 resize，
 * 等它重新有尺寸再补"，见该文件 70-73 行）—— 所以 `display:none` 折叠是**被支持的用法**，
 * 展开时会自动补画，不会留空白画布。而 `v-if` 会把 `.qd-card-body` 从 DOM 里摘掉，
 * 验收脚本按"卡内内容高度"判断时必须先判空，徒增脆弱。故统一 `v-show`。
 */
import { ref } from 'vue'

import { useQatarDemo } from './useQatarDemo'

const props = defineProps({
  /** 卡片的既有 `data-role`（如 `qd-panel-radar`）——**必须**照原样传进来 */
  cardRole: { type: String, default: '' },
  /** 卡头标题（结果数据口径，走本页词条） */
  title: { type: String, default: '' },
  /** 卡头是否横向排（标题 / 副标题 / 右侧控件同一行）；默认纵向两行 */
  headRow: { type: Boolean, default: false },
  /** 默认收起（**默认 false = 全展开**，见设计定稿 §6.2） */
  defaultCollapsed: { type: Boolean, default: false },
  /** 卡体类型：'chart'（雷达/条形，≥160px）/ 'text'（文本类，≥72px）/ 'table'（表格，≤240px）/ ''（不约束） */
  body: { type: String, default: '' },
})

const demo = useQatarDemo()
const { t } = demo

const open = ref(!props.defaultCollapsed)

const toggle = () => {
  open.value = !open.value
}

/**
 * 点卡头也能折叠（整行都是热区）—— 但**卡头里别的控件**（排序按钮 `/qa` 下拉等）
 * 必须保有原本的点击语义，所以从这些元素上冒泡上来的点击一律放过。
 */
const onHeadClick = (event) => {
  if (event.target?.closest?.('button, a, input, select, .el-select, .qd-basis')) return

  toggle()
}

defineExpose({ open, toggle })
</script>

<template>
  <section
    class="qd-card qd-fold-card"
    :data-role="cardRole || null"
    :data-collapsed="open ? '0' : '1'"
  >
    <header
      class="qd-card-head"
      :class="{ 'is-row': headRow }"
      @click="onHeadClick"
    >
      <h3>{{ title }}</h3>
      <span class="qd-card-sub"><slot name="sub" /></span>

      <!-- 卡头右侧的业务控件（排序按钮等）——留在卡头行内，排在折叠按钮之前 -->
      <slot name="head" />

      <button
        type="button"
        class="qd-card-toggle"
        data-role="qd-card-toggle"
        :data-collapsed="open ? '0' : '1'"
        :aria-expanded="open ? 'true' : 'false'"
        :title="open ? t('qd.card.collapse') : t('qd.card.expand')"
        :aria-label="open ? t('qd.card.collapse') : t('qd.card.expand')"
        @click.stop="toggle"
      >
        <!-- 图标由 CSS 画（::before 横杠 + ::after 竖杠，竖杠在展开态缩为 0 ⇒ ＋／－）：
             不用 ▾/▸ 字符，字符基线随字体漂、语义也像"还能往下滚"。样式见
             QatarDemoHud.vue 的 `.qd-card-toggle`（全屏统一令牌）。 -->
        <i aria-hidden="true"></i>
      </button>
    </header>

    <div
      v-show="open"
      class="qd-card-body"
      :class="body ? `is-${body}` : null"
    >
      <slot />
    </div>
  </section>
</template>
