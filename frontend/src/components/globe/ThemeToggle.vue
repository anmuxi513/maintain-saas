<script setup>
/**
 * 大屏主题切换按钮（暗↔浅）。
 *
 * 位置：挂在 GlobeHud 标题卡第一行（租户下拉 / 语言切换之后），与 .hud-lang 同一套玻璃胶囊语言。
 *
 * 三个实现约定：
 *   1. 图标是**内联 SVG**（太阳 / 月亮），不依赖图标库，也不依赖 i18n 词条；
 *      显示的是“**点一下会切到哪套主题**”：浅色下显示月亮，深色下显示太阳。
 *   2. 提示语用本文件自带的**中 / EN / ع 常量**（见 LABELS），只按当前语言选一条，
 *      不往 ./i18n.js 的词条表里加东西（那边有并行改动，避免冲突）。
 *   3. 颜色全部引用 HUD 主题变量（--hud-*），因此**按钮自己也跟随主题**，
 *      不需要在 styles/theme.css 里为它单独写规则。
 */
import { computed, onMounted } from 'vue'

import { locale } from './i18n'
import { initTheme, theme, toggleTheme } from './useTheme'

/** 三语提示语常量（不写进 i18n 词条表） */
const LABELS = {
  zh: { toLight: '切换到浅色主题', toDark: '切换到深色主题', aria: '主题切换' },
  en: { toLight: 'Switch to light theme', toDark: 'Switch to dark theme', aria: 'Theme switch' },
  ar: { toLight: 'التبديل إلى السمة الفاتحة', toDark: 'التبديل إلى السمة الداكنة', aria: 'تبديل السمة' },
}

/** 当前语言取不到（异常环境）时按中文 */
const lang = computed(() => (LABELS[locale?.value] ? locale.value : 'zh'))

const isDark = computed(() => theme.value === 'dark')

/** 按钮提示语 = “将要切换到的主题” */
const label = computed(() => (isDark.value ? LABELS[lang.value].toLight : LABELS[lang.value].toDark))

/**
 * 兜底初始化（幂等）：即使父组件漏调 initTheme，按钮自己也会把
 * <html data-theme> 与 localStorage 记录就位。
 */
onMounted(initTheme)
</script>

<template>
  <button
    type="button"
    class="hud-theme-toggle"
    data-role="theme-toggle"
    :title="label"
    :aria-label="`${LABELS[lang].aria}：${label}`"
    :aria-pressed="isDark"
    @click="toggleTheme()"
  >
    <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true" focusable="false">
      <!-- 深色态：显示太阳（点一下切到浅色） -->
      <g
        v-if="isDark"
        fill="none"
        stroke="currentColor"
        stroke-width="1.7"
        stroke-linecap="round"
      >
        <circle cx="12" cy="12" r="4.2" />
        <path d="M12 2.6v2.2M12 19.2v2.2M2.6 12h2.2M19.2 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M18.7 5.3l-1.6 1.6M6.9 17.1l-1.6 1.6" />
      </g>

      <!-- 浅色态：显示月亮（点一下切到深色） -->
      <path
        v-else
        d="M20.4 14.6A8.6 8.6 0 1 1 9.4 3.6a7 7 0 0 0 11 11z"
        fill="none"
        stroke="currentColor"
        stroke-width="1.7"
        stroke-linejoin="round"
      />
    </svg>
  </button>
</template>

<style scoped>
/* 尺寸对齐标题卡里的 .hud-lang / .hud-tenant（20~24px 高的玻璃小控件） */
.hud-theme-toggle {
  flex: 0 0 auto;
  width: 26px;
  height: 22px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border-radius: 9px;
  /* 变量都来自 styles/theme.css（两套主题各定义一次），缺省值 = 当前浅色观感 */
  border: 1px solid var(--hud-border, rgba(30, 64, 175, 0.14));
  background: var(--hud-sfc, rgba(255, 255, 255, 0.7));
  color: var(--hud-primary, #1e40af);
  cursor: pointer;
  transition: background 0.16s ease, border-color 0.16s ease, color 0.16s ease;
}
.hud-theme-toggle:hover {
  border-color: var(--hud-primary, #1e40af);
  background: var(--hud-sfc-hover, rgba(255, 255, 255, 0.95));
}
/* 键盘可达性：按钮聚焦框保留（与 base.css 的 :focus-visible 口径一致） */
.hud-theme-toggle:focus-visible {
  outline: 2px solid var(--hud-primary, #1e40af);
  outline-offset: 1px;
}
</style>
