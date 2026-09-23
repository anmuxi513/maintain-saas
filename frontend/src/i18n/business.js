/**
 * 业务页面词条 —— 聚合入口（自建轻量方案，零新依赖，与外壳 `i18n/shell.js` 同一套写法）。
 *
 * 为什么要按页面拆文件：
 *   8 个业务页（每个上千行）的词条一次写完，如果全塞一个文件，多人/多智能体并行改必然互相覆盖；
 *   所以**一个页面一个文件**（`views/<page>.js`），本文件只做合并与查表。加页面 = 加一个文件 + 这里 import 一行。
 *
 * 契约（写词条时必须遵守，验收脚本会据此断言）：
 *   1. key 一律带页面命名空间前缀（chat. / price. / cause. / kb. / vec. / plan. / coder. / patrol. / qa.），
 *      三个语言对象的 **key 集合必须完全一致**（缺一个 = 该语言下漏翻，验收会红）；
 *   2. 只放**界面文案**；数据值（路名、租户名、金额、模型名、用户输入、后端返回的病害名）**不进词条**；
 *   3. 占位符统一 `{name}`；缺失词条回退中文、再回退 key（绝不返回 undefined）；
 *   4. locale 与外壳/浮层**共用同一个 ref**（切一处，三处都变）。
 */
import { computed } from 'vue'

// 与外壳、浮层共用同一个 locale 单例（唯一的耦合点）
import { locale as sharedLocale, setLocale as sharedSetLocale } from '../components/globe/i18n'

export { locales, setLocale } from '../components/globe/i18n'

/** 当前语言（与外壳 / 浮层同一个 ref） */
export const locale = sharedLocale

import chat from './views/chat'
import priceList from './views/priceList'
import cause from './views/cause'
import knowledge from './views/knowledge'
import vectorKb from './views/vectorKb'
import planning from './views/planning'
import coder from './views/coder'
import patrol from './views/patrol'
import qatar from './views/qatar'
import qatarDemo from './views/qatarDemo'

/** 页面 → 词条表（加页面只改这两行） */
export const PARTS = { chat, priceList, cause, knowledge, vectorKb, planning, coder, patrol, qatar, qatarDemo }

const LANGS = ['zh', 'en', 'ar']

const DICT = { zh: {}, en: {}, ar: {} }
/** key → 提供它的页面（用于报 key 冲突时定位是谁写的） */
const OWNER = { zh: {}, en: {}, ar: {} }
const CONFLICTS = []
const UNPREFIXED = []

for (const [page, part] of Object.entries(PARTS)) {
  for (const lang of LANGS) {
    const table = part[lang] || {}

    for (const [key, value] of Object.entries(table)) {
      // 裸 key（没有 `页面名.` 前缀）必然跨页撞名 —— 实测踩过：planning 与 coder 都写了 `title`，
      // 合并后 coder 页面显示的是 planning 的标题。这里单独记一份，验收脚本会直接判红。
      if (!key.includes('.')) {
        UNPREFIXED.push(`${key}（${page}）`)
      }

      if (Object.prototype.hasOwnProperty.call(DICT[lang], key)) {
        // 同名 key 来自两个页面：记下来（暴露给验收脚本断言），并保留先到的那个
        CONFLICTS.push(`${key}（${OWNER[lang][key]} ↔ ${page}）`)
        continue
      }

      DICT[lang][key] = value
      OWNER[lang][key] = page
    }
  }
}

if (CONFLICTS.length || UNPREFIXED.length) {
  // 不抛异常（抛了会白屏）；但一定要吵，并且验收脚本会直接判红
  console.error('[i18n] 词条表有问题：',
    CONFLICTS.length ? `key 冲突 ${CONFLICTS.length} 处：${CONFLICTS.join('、')}` : '',
    UNPREFIXED.length ? `裸 key（缺命名空间前缀）${UNPREFIXED.length} 处：${UNPREFIXED.join('、')}` : '')
}

/** 当前语言是否 RTL（业务页沿用外壳的 dir，不自己再挂） */
export const bizRtl = computed(() => locale.value === 'ar')

/**
 * 取业务词条：bizT('cause.title', { name: 'x' })
 * 缺失词条依次回退：当前语言 → 中文 → key 本身。
 */
export const bizT = (key, params) => {
  const table = DICT[locale.value] || DICT.zh
  let text = table[key]

  if (text === undefined) text = DICT.zh[key]
  if (text === undefined) return key
  if (!params) return text

  return text.replace(/\{(\w+)\}/g, (match, name) => {
    const value = params[name]

    return value === undefined || value === null || value === '' ? '—' : String(value)
  })
}

/** 三语 key 对齐情况 + 冲突（验收脚本用；也可在控制台里手工看） */
export const bizDictReport = () => {
  const keys = {}

  for (const lang of LANGS) keys[lang] = Object.keys(DICT[lang]).sort()

  const missing = { en: [], ar: [] }

  for (const lang of ['en', 'ar']) {
    missing[lang] = keys.zh.filter((k) => !keys[lang].includes(k))
  }

  const extra = { en: [], ar: [] }

  for (const lang of ['en', 'ar']) {
    extra[lang] = keys[lang].filter((k) => !keys.zh.includes(k))
  }

  return {
    counts: Object.fromEntries(LANGS.map((l) => [l, keys[l].length])),
    conflicts: CONFLICTS.slice(),
    /** 缺命名空间前缀的裸 key（会跨页撞名，必须为空） */
    unprefixed: [...new Set(UNPREFIXED)].slice(),
    missing,
    extra,
    keys,
  }
}

// dev 自检句柄：验收脚本用它断言"三语 key 对齐、无冲突、无缺翻"
if (import.meta.env.DEV && typeof window !== 'undefined') {
  window.__i18nBiz = {
    t: bizT,
    locale: () => locale.value,
    /** 验收脚本用：不重载页面直接切语言（真实按钮路径另由外壳用例覆盖） */
    set: (lang) => sharedSetLocale(lang),
    report: bizDictReport,
    keyOf: (text) => {
      const table = DICT[locale.value] || DICT.zh

      return Object.keys(table).find((k) => table[k] === text) || null
    },
  }
}
