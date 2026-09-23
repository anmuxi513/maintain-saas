<script setup>
/**
 * 通用悬浮卡片（浅色玻璃风，企业级统一卡头）。
 *
 * 结构（6 张业务卡完全一致）：
 *   标题栏 44px = 左侧 3px 强调色竖条 + 标题(16px/600) + 英文副标题(11.5px)
 *                + 右侧动作区（关键数值 + 「待接入」标签 + 折叠按钮），底部 1px 分隔线；
 *   内容区 = 默认插槽，内边距 14px 16px，超高时卡片内部滚动（细滚动条）。
 *
 * 折叠后只剩标题栏（44px）。
 * 折叠态既可由父组件集中管理（v-model:collapsed，GlobeHud 就是这么用的），
 * 也可以不传 collapsed 让卡片自己管（defaultCollapsed 决定初始态）。
 * 样式全部来自 styles/globe-hud.css（非 scoped，hud- 前缀）。
 */
import { computed, ref } from 'vue'

import { t } from './i18n'

const props = defineProps({
  title: { type: String, default: '' },
  subtitle: { type: String, default: '' },
  collapsible: { type: Boolean, default: true },
  defaultCollapsed: { type: Boolean, default: false },
  /** default | primary | warn | muted —— 只影响强调条/标题配色 */
  tone: { type: String, default: 'default' },
  /** 标题栏右侧「待接入」标签 */
  pending: { type: Boolean, default: false },
  pendingText: { type: String, default: '' },
  /** 受控折叠态（不传则内部自管） */
  collapsed: { type: Boolean, default: undefined },
  /**
   * 标题栏右侧「关键数值」区（6 张卡口径一致）：
   * label 为界面文案（走词条），value/unit 为后端原值，前端不做任何重算。
   * 没有可展示的值时传 '—'（不省略整个区，保证卡头结构一致）。
   */
  keyLabel: { type: String, default: '' },
  keyValue: { type: [String, Number], default: '' },
  keyUnit: { type: String, default: '' },
})

const emit = defineEmits(['update:collapsed'])

const innerCollapsed = ref(props.defaultCollapsed)

const isCollapsed = computed(() =>
  props.collapsed === undefined ? innerCollapsed.value : props.collapsed
)

/** 折叠按钮的提示语（当前语言） */
const actionLabel = computed(() => t(isCollapsed.value ? 'action.expand' : 'action.collapse'))
const pendingLabel = computed(() => props.pendingText || t('common.pendingTag'))

const toggle = () => {
  const next = !isCollapsed.value

  innerCollapsed.value = next
  emit('update:collapsed', next)
}

defineExpose({ toggle, isCollapsed })
</script>

<template>
  <section class="hud-card" :class="[`hud-tone-${tone}`, { 'is-collapsed': isCollapsed }]">
    <header class="hud-card-head">
      <span class="hud-card-accent" aria-hidden="true"></span>

      <div class="hud-card-titles">
        <span class="hud-card-title">{{ title }}</span>
        <span v-if="subtitle" class="hud-card-sub">{{ subtitle }}</span>
      </div>

      <span v-if="keyLabel || keyValue" class="hud-card-key" data-role="card-key">
        <span v-if="keyLabel" class="hud-card-key-label">{{ keyLabel }}</span>
        <b class="hud-card-key-value">{{ keyValue }}</b>
        <span v-if="keyUnit" class="hud-card-key-unit">{{ keyUnit }}</span>
      </span>

      <span v-if="pending" class="hud-tag">{{ pendingLabel }}</span>

      <button
        v-if="collapsible"
        type="button"
        class="hud-collapse"
        :aria-expanded="!isCollapsed"
        :aria-label="`${actionLabel}${title}`"
        :title="actionLabel"
        @click="toggle"
      >
        {{ isCollapsed ? '+' : '−' }}
      </button>
    </header>

    <div v-show="!isCollapsed" class="hud-card-body">
      <slot />
    </div>
  </section>
</template>
