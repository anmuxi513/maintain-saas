/**
 * /globe 大屏「暗色 / 浅色」主题状态（模块级单例，写法对齐 ./i18n.js 与 ./useCockpit.js）。
 *
 * 为什么是模块级 ref 而不是 Pinia：
 *   主题只有一处状态（'dark' | 'light'），却要被浮层里的每个组件读到 —— 用 ref 就够了：
 *   `theme` 一变，所有在模板 / computed 里读过它的组件一起重渲染（跨卡片生效）。
 *
 * 契约（勿随手改）：
 *   1. 主题**只写** `documentElement` 上的 data-theme 属性 —— 样式在 styles/theme.css，
 *      本文件不碰任何 DOM 结构、不碰数据、不碰三维引擎的渲染代码。
 *      **唯一的例外**：切主题时会调 `./globeAmbience.js` 的 `syncGlobeAmbience()`，
 *      让「暗色 ⇒ 地图也变暗」——它只走引擎的官方入口（`setTime` + 状态原子
 *      `mapTimeMultiplier` / `mapTimeMode`），不改任何 system / pass。
 *      ⇒ 主题的**唯一入口就是本文件**：绕过 setTheme/toggleTheme/initTheme 直接改
 *      `<html data-theme>` 不会联动地图。
 *   2. 持久化 key = `maintain.globe.theme`（与 `maintain.globe.locale` / `.tenant` 同一命名习惯）。
 *   3. 首次访问（localStorage 无记录）跟随系统 `prefers-color-scheme`；
 *      用户手动切过一次之后，**以 localStorage 为准**，不再跟随系统变化。
 *   4. 取值非法（历史脏数据 / 手改 localStorage）一律回落到按系统判断，不抛错。
 */
import { ref } from 'vue'

import { syncGlobeAmbience } from './globeAmbience'

/** 主题记忆的 localStorage key */
export const THEME_STORAGE_KEY = 'maintain.globe.theme'

/** 合法取值（只有两套：深色玻璃风 / 浅色玻璃风） */
export const THEMES = ['dark', 'light']

/** 读用户手动选择过的主题（没选过 / 存储不可用 → 空串） */
const readStoredTheme = () => {
  try {
    const raw = localStorage.getItem(THEME_STORAGE_KEY)

    return THEMES.includes(raw) ? raw : ''
  } catch {
    /* 隐私模式 / 存储被禁用 */
    return ''
  }
}

/** 系统偏好（读不到 matchMedia 的环境按浅色处理，保证永远有一个确定值） */
export const systemTheme = () => {
  try {
    return window.matchMedia?.('(prefers-color-scheme: dark)')?.matches ? 'dark' : 'light'
  } catch {
    return 'light'
  }
}

/** 生效主题的初始值：用户选过就用它，否则跟随系统 */
const resolveInitialTheme = () => readStoredTheme() || systemTheme()

/** 当前主题（响应式；'dark' | 'light'） */
export const theme = ref(resolveInitialTheme())

/**
 * 把主题写到 <html> 上。
 * `style.colorScheme` 只影响**原生控件**（滚动条 / 下拉 / 表单默认底色），
 * 让它们在深色下不再闪白；DOM 结构与本项目的其它逻辑都不受影响。
 */
const applyTheme = (value) => {
  if (typeof document === 'undefined') return

  document.documentElement.dataset.theme = value
  document.documentElement.style.colorScheme = value
}

/** 程序化设置主题（非法值回落为按系统判断）；会写 localStorage 并立即生效 */
export const setTheme = (value) => {
  const next = THEMES.includes(value) ? value : systemTheme()

  theme.value = next

  try {
    localStorage.setItem(THEME_STORAGE_KEY, next)
  } catch {
    /* 存储失败不影响本次切换 */
  }

  applyTheme(next)

  // 地图氛围联动（暗色 ⇒ 地图时间冻到当地夜间）：幂等，引擎未就绪时会自己等就绪再补一次
  syncGlobeAmbience(next)

  return next
}

/** 深 ↔ 浅切换（按钮用这个） */
export const toggleTheme = () => setTheme(theme.value === 'dark' ? 'light' : 'dark')

/** 系统偏好监听（只注册一次；用户手动选过之后就不再跟随） */
let systemWatcher = null

/**
 * 初始化：把当前主题落到 <html> 上，并挂上「跟随系统」的监听。
 * **幂等** —— 重复调用只更新属性，不会重复注册监听（GlobeHud 与 ThemeToggle 都会调一次）。
 */
export const initTheme = () => {
  applyTheme(theme.value)

  // 引擎可能还没 boot（bootGlobe 是异步的）：这里照常同步一次，
  // 未就绪时 globeAmbience 会轮询等就绪后补应用 —— 所以"刷新后仍是暗色"也能让地图变夜景
  syncGlobeAmbience(theme.value)

  if (systemWatcher) return theme.value

  try {
    const query = window.matchMedia?.('(prefers-color-scheme: dark)')

    if (!query?.addEventListener) return theme.value

    systemWatcher = (event) => {
      // 用户手动切过（localStorage 有记录）→ 系统变化不再生效
      if (readStoredTheme()) return

      const next = event.matches ? 'dark' : 'light'

      theme.value = next
      applyTheme(next)
      // 跟随系统变化时也要联动地图（与 setTheme 同一条路）
      syncGlobeAmbience(next)
    }

    query.addEventListener('change', systemWatcher)
  } catch {
    /* 老浏览器 / 异常环境：保持当前主题即可 */
  }

  return theme.value
}

/**
 * 模块加载即应用一次：这样 ThemeToggle（或任何 import 本文件的组件）一被加载，
 * <html data-theme> 就已经就位，避免"先按原样式画一帧再跳色"的闪动。
 * 同时同步一次地图氛围：主题是暗色时，引擎一 boot 完就会把地图切到夜景。
 */
applyTheme(theme.value)
syncGlobeAmbience(theme.value)
