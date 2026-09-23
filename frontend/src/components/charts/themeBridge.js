/**
 * Element Plus 桥接层（**本项目唯一**处理 EP 主题/语言的地方）。
 *
 * 为什么需要它：Element Plus 的暗色主题靠 `<html class="dark">`，
 * 而本项目的主题标记是 `<html data-theme="dark">`（由 components/globe/useTheme.js 维护，
 * **那是个被别的任务占用的文件，本模块一行都不碰它**）。
 * 这里用 MutationObserver 单向同步：data-theme → classList('dark')，方向只有一个，不会互相打架。
 *
 * 另外两件事：
 *   · 引入 EP 的暗色变量表 theme-chalk/dark/css-vars.css（必须在 base 变量之后加载，
 *     按需引入的组件样式会自带 base，这里的 import 顺序由 ESM 求值顺序保证：本模块
 *     在 main.js 里被引入时，组件样式都还没用到，但变量表是 `html.dark {}` 覆盖，
 *     不依赖先后 —— 变量后定义者胜，本文件在 main.js 末尾引入，时序上足够靠后）。
 *   · 语言：EP 组件文案跟随 components/globe/i18n.js 的 locale（zh/en/ar），
 *     通过 epLocale 传给 <el-config-provider>（在 EChart.vue 里用）。
 *     EP 自带 ar 语言包（element-plus/es/locale/lang/ar.mjs 已确认存在），无需回退。
 *
 * 用法：main.js 里调用一次 initElementThemeBridge()（幂等）。
 */
import { computed } from 'vue'

// EP 暗色变量表（html.dark 下的 --el-* 覆盖），全项目只在这里引入一次
import 'element-plus/theme-chalk/dark/css-vars.css'

// EP 语言包（静态引入三份，每个约几 KB；避免 locale 切换时的异步抖动）
import arLocale from 'element-plus/es/locale/lang/ar'
import enLocale from 'element-plus/es/locale/lang/en'
import zhCnLocale from 'element-plus/es/locale/lang/zh-cn'

import { locale } from '../globe/i18n'
import { THEME_ATTR, readTheme } from './chartPalette'

/** 本项目 locale key → Element Plus 语言包 */
const EP_LOCALES = Object.freeze({
  zh: zhCnLocale,
  en: enLocale,
  ar: arLocale, // EP 官方提供阿拉伯语包（已核对 node_modules 内确实存在 ar.mjs）
})

/** 默认语言包（未知 key 时的兜底） */
const FALLBACK_LOCALE = enLocale

/**
 * 响应式的 Element Plus 语言包：i18n.locale 一变，用它的 <el-config-provider> 立即重渲染。
 * 注意：EP 的 RTL 还需要 `<html dir="rtl">`，那个属性由 components/globe/i18n.js + GlobeHud
 * 负责（i18n.js 注释里写明的分工），本模块**不重复设置**。
 */
export const epLocale = computed(() => EP_LOCALES[locale.value] || FALLBACK_LOCALE)

/** 把主题同步到 EP 需要的 class 上（幂等） */
const syncDarkClass = () => {
  if (typeof document === 'undefined') return

  const theme = readTheme()

  document.documentElement.classList.toggle('dark', theme === 'dark')
}

let started = false
let attrObserver = null
let mediaQuery = null

/** media 变化回调（只在 data-theme 缺失时才会真正改变结果，readTheme 内部自己判断） */
const onSystemThemeChange = () => syncDarkClass()

/**
 * 启动桥接（**幂等**，重复调用只生效一次）：
 *   ① 立刻同步一次当前主题（处理"刷新后已是暗色"的场景）；
 *   ② 监听 <html data-theme> 的属性变化（=== useTheme.js 的写入点）；
 *   ③ 监听系统主题变化（对应 theme.css 那条 prefers-color-scheme 兜底规则）。
 */
export const initElementThemeBridge = () => {
  if (started || typeof document === 'undefined') return
  started = true

  syncDarkClass()

  if (typeof MutationObserver !== 'undefined') {
    attrObserver = new MutationObserver(() => syncDarkClass())
    attrObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: [THEME_ATTR],
    })
  }

  try {
    mediaQuery = window.matchMedia?.('(prefers-color-scheme: dark)')
    mediaQuery?.addEventListener?.('change', onSystemThemeChange)
  } catch {
    /* 老浏览器没有 addEventListener：忽略，属性变化那条路仍然有效 */
  }
}

/** 停止桥接（一般不用；给测试/HMR 留一个对称的入口） */
export const stopElementThemeBridge = () => {
  attrObserver?.disconnect()
  attrObserver = null
  try {
    mediaQuery?.removeEventListener?.('change', onSystemThemeChange)
  } catch {
    /* 忽略 */
  }
  mediaQuery = null
  started = false
}

export default { initElementThemeBridge, epLocale }
