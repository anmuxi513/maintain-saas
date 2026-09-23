<script setup>
/**
 * 卡片内的统一状态提示（加载 / 空 / 错误）。
 *
 * 需求硬性约束：异步加载必须有加载态 / 空态 / 错误态，不许白屏、不许显示假数字。
 * 所有卡片共用这一个组件，保证口径一致。
 */
import { computed } from 'vue'

import { t } from './i18n'

const props = defineProps({
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
  empty: { type: Boolean, default: false },
  loadingText: { type: String, default: '' },
  emptyText: { type: String, default: '' },
})

// 未显式传文案时用当前语言的默认词条（这样加载/空/错误三态在任何语言下都有文字）
const loadingLabel = computed(() => props.loadingText || t('common.loading'))
const emptyLabel = computed(() => props.emptyText || t('common.empty'))
</script>

<template>
  <p v-if="error" class="hud-state is-error" role="status">{{ t('common.errorPrefix') }}{{ error }}</p>
  <p v-else-if="loading" class="hud-state is-loading" role="status">{{ loadingLabel }}</p>
  <p v-else-if="empty" class="hud-state" role="status">{{ emptyLabel }}</p>
</template>
