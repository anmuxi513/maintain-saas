/**
 * /globe 浮层「智能问答」状态中枢（模块级单例，与 useCockpit 平级）。
 *
 * 【2026-09 改造】单一链路：**用户问题 → DeepSeek → 流式回答**。
 *   POST /api/v1/assistant/stream
 *   body: { query, history }
 *   事件: token × N（增量文本，逐字渲染）
 *         done（answer / model / latency_s / first_token_ms / tokens / usage …）
 *         error（可读文案；例如未配置 CODER_API_KEY）
 *   `: ping` 注释帧（后端每 15s 一次心跳）在解析器里被自然忽略。
 *
 * 与旧实现的区别（**刻意做简单**）：
 *   · 不再调用养护管线 `/api/v1/ask/stream`，**不再传 mode / llm_provider / tenant_id**；
 *     服务端不检索、不取数、不注入、不做意图路由、**不回退本地模型**；
 *   · 支持**多轮追问**：把本次会话已发生的 user/assistant 消息作为 history 带上（只取最近 10 条）；
 *   · 不再依赖 done.price_amount / price_source；若后端哪天返回了金额就照常展示，没有就不显示金额条；
 *   · 选中病害/路段时仍拼中文上下文前缀（**作为问题的补充信息**，不再为检索命中服务）；
 *   · SSE 解析、流式渲染、停止（AbortController）、重发、清空、eventLog 留痕全部保留。
 *
 * 硬约束：
 *   · 金额**只显示后端返回值**，前端不计算、不换算、不补 0；本问答不承诺"程序算价"
 *     （那是 /chat 养护问答 + price.py 的能力，保持不变）；
 *   · 加载 / 空 / 错误三态齐全，错误态可读、不白屏。
 */
import { computed, reactive } from 'vue'

import { API_BASE } from '../../apiBase'
import { locale as globeLocale, dictSize, t } from './i18n'
import { cockpitState, levelLabel } from './useCockpit'

/** 带入多轮上下文的最大消息条数（与后端 assistant.MAX_HISTORY_ITEMS 一致） */
const MAX_HISTORY_ITEMS = 10

/**
 * 示例问题：**通用且实用**（养护专业问题 + 其他领域问题各占一部分）。
 * 送检文本随界面语言切换 —— 新链路直连 DeepSeek，模型会**跟随提问语言**作答，
 * 不再需要"中文口径送检"（那是旧养护管线为了命中细目清单/规范库的做法）。
 */
export const SAMPLE_QUERIES = [
  '沥青路面坑槽怎么修复？',
  '路面沉陷的常见原因有哪些？',
  '卡塔尔高温地区路面养护要注意什么？',
]

const SAMPLE_LABEL_KEYS = ['sample1', 'sample2', 'sample3']

// 示例问题文案（词条缺失时回退中文原句；送检用的就是这里选中的那条）
const SAMPLE_TEXT = {
  zh: SAMPLE_QUERIES,
  en: [
    'How is an asphalt pothole repaired?',
    'What are the common causes of pavement settlement?',
    'What should be noted for pavement maintenance in hot regions like Qatar?',
  ],
  ar: [
    'كيف تُعالَج الحفرة الأسفلتية؟',
    'ما الأسباب الشائعة لهبوط الرصف؟',
    'ما الذي يجب مراعاته في صيانة الرصف في المناطق الحارة مثل قطر؟',
  ],
}

const state = reactive({
  /** [{ role:'user'|'assistant', content, sentQuery, error, stopped }] */
  messages: [],
  streaming: false,
  /** '' | 'thinking' | 'streaming'（用于「模型生成中…」状态条） */
  phase: '',
  error: '',

  /** 最近一次请求留痕（验收脚本逐条打印） */
  lastRequest: null,      // { url, body, status, ms }
  lastUserText: '',       // 用户实际输入的那句话
  lastSentQuery: '',      // 真正发给后端的 query（含上下文前缀）
  lastContext: null,      // 这次请求拼接的上下文（快照）
  /** 事件序列留痕：[{ type, t, summary }] */
  eventLog: [],
  /** done 事件（answer / model / latency_s / first_token_ms / tokens …） */
  meta: null,

  _abort: null,
  _seq: 0,
})

// ---------------------------------------------------------------------------
// 上下文拼接
// ---------------------------------------------------------------------------
const findDiseaseRow = (riskId) => cockpitState.diseases.find((item) => item.risk_id === riskId) || null

/**
 * 当前选中状态 → 上下文快照（病害优先，其次是路段）。
 * 数据（路名 / 桩号 / 病害名）一律取后端原值，只有「路段 / 桩号 / 病害」这几个
 * 标签词是界面文案（决定显示语言，不影响送检口径）。
 */
export const currentContext = () => {
  const disease = cockpitState.diseaseDetail?.disease || null
  const row = findDiseaseRow(cockpitState.riskId) || null

  if (cockpitState.riskId && (disease || row)) {
    const item = disease || row
    const segmentId = item.segment_id || cockpitState.segmentId || ''
    const stake = item.stake || (row ? row.stake : '')

    return {
      type: 'disease',
      segmentId,
      stake,
      diseaseName: item.disease_name || '',
      level: Number(item.risk_level) || null,
      riskId: item.risk_id || cockpitState.riskId,
    }
  }

  if (cockpitState.segmentId) {
    return { type: 'segment', segmentId: cockpitState.segmentId }
  }

  return null
}

/**
 * 送检前缀（canonical 中文口径）：作为问题的**补充信息**告诉模型"问的是哪个范围"
 * （新链路不检索，前缀只是上下文；仍固定中文，保证不同界面语言下指的是同一件事）。
 */
export const contextQueryPrefix = (ctx) => {
  if (!ctx) return ''

  if (ctx.type === 'segment') return `路段 ${ctx.segmentId}。`

  const level = ctx.level ? levelLabel(ctx.level) : ''
  const parts = [ctx.segmentId ? `路段 ${ctx.segmentId}` : '', ctx.stake ? `桩号 ${ctx.stake}` : '']
  const head = parts.filter(Boolean).join(' ')

  return `${head}、病害：${ctx.diseaseName}（${level}级）。`
}

/** 面板上显示的上下文（当前语言；数据部分保持后端原值） */
export const displayContext = (ctx) => {
  if (!ctx) return ''

  const parts = []

  if (ctx.segmentId) parts.push(t('ask.context.segment', { segment: ctx.segmentId }))
  if (ctx.stake) parts.push(t('ask.context.stake', { stake: ctx.stake }))
  if (ctx.diseaseName) parts.push(t('ask.context.disease', { name: ctx.diseaseName, level: ctx.level ? levelLabel(ctx.level) : '' }))

  return parts.join(' · ')
}

/** 示例问题按钮文案（随语言；送检就是当前语言的那一句） */
export const sampleLabels = () => {
  const list = SAMPLE_TEXT[globeLocale.value] || SAMPLE_QUERIES

  return SAMPLE_QUERIES.map((fallback, index) => {
    const text = list[index] || fallback

    return { query: text, label: text, key: SAMPLE_LABEL_KEYS[index] }
  })
}

// ---------------------------------------------------------------------------
// SSE 解析（与 stores/chat.js::parseSSE 同一份逻辑，照抄不改协议）
// ---------------------------------------------------------------------------
async function* parseSSE(resp) {
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  for (;;) {
    const { done, value } = await reader.read()

    if (done) break

    buffer += decoder.decode(value, { stream: true })
    let idx

    while ((idx = buffer.indexOf('\n\n')) >= 0) {
      const raw = buffer.slice(0, idx)

      buffer = buffer.slice(idx + 2)

      let evType = null
      let evData = null

      for (const line of raw.split('\n')) {
        if (line.startsWith('event:')) evType = line.slice(6).trim()
        else if (line.startsWith('data:')) evData = line.slice(5).trim()
      }

      // `: ping` 心跳帧没有 event/data，天然被跳过
      if (evType && evData !== null) {
        try {
          yield { type: evType, data: JSON.parse(evData) }
        } catch {
          /* 忽略坏帧 */
        }
      }
    }
  }
}

const pushEvent = (type, summary) => {
  state.eventLog.push({ type, t: Math.round(performance.now()), summary })

  // 留痕上限 2000：DeepSeek 一个回答常有 300~900 个 token 事件，
  // 上限太小会把**最早的 token** 挤掉，验收时算不出「首 token 延迟」。
  if (state.eventLog.length > 2000) state.eventLog.splice(0, state.eventLog.length - 2000)
}

/** 历史消息（多轮追问）：只取本次会话已发生的 user/assistant 消息，最多 MAX_HISTORY_ITEMS 条 */
const buildHistory = () => {
  const items = []

  for (const m of state.messages) {
    const text = (m.role === 'user' ? (m.sentQuery || m.content) : m.content || '').trim()

    if (!text) continue
    if (m.role === 'user') items.push({ role: 'user', content: text })
    else if (m.role === 'assistant' && !m.error) items.push({ role: 'assistant', content: text })
  }

  return items.slice(-MAX_HISTORY_ITEMS)
}

// ---------------------------------------------------------------------------
// 发送 / 停止 / 重发 / 清空
// ---------------------------------------------------------------------------
export const stopAsk = () => {
  if (state._abort) {
    state._abort.abort()
    state._abort = null
  }

  state.streaming = false
  state.phase = ''

  const last = state.messages[state.messages.length - 1]

  if (last && last.role === 'assistant') {
    if (last.content) last.stopped = true
    else state.messages.pop()
  }
}

export const clearAsk = () => {
  stopAsk()
  state.messages = []
  state.error = ''
  state.meta = null
  state.eventLog = []
  state.lastRequest = null
  state.lastSentQuery = ''
  state.lastUserText = ''
  state.lastContext = null
}

/**
 * 发送一个问题（userText 为用户输入原文；上下文前缀自动拼在最前面）。
 * @param {string} userText
 */
export const sendAsk = async (userText) => {
  const text = (userText || '').trim()

  if (!text || state.streaming) return

  const ctx = currentContext()
  const prefix = contextQueryPrefix(ctx)
  const query = `${prefix}${text}`
  // ★ 历史必须在 push 本轮消息**之前**取（否则会把本轮问题重复带进 history）
  const history = buildHistory()

  state.lastUserText = text
  state.lastSentQuery = query
  state.lastContext = ctx
  state.error = ''
  state.meta = null
  state.eventLog = []

  state.messages.push({ role: 'user', content: text, sentQuery: query, context: ctx })
  state.messages.push({ role: 'assistant', content: '', error: '', stopped: false })

  state.streaming = true
  state.phase = 'thinking'

  const abort = new AbortController()

  state._abort = abort

  const body = { query, history }
  const url = `${API_BASE}/assistant/stream`
  const startedAt = performance.now()

  state.lastRequest = { url, body, status: null, ms: null }

  try {
    const resp = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: abort.signal,
    })

    state.lastRequest.status = resp.status

    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}))

      throw new Error(err.detail || `后端错误 HTTP ${resp.status}`)
    }

    const last = state.messages[state.messages.length - 1]

    for await (const ev of parseSSE(resp)) {
      if (ev.type === 'token') {
        last.content += ev.data
        state.phase = 'streaming'
        pushEvent('token', `${String(ev.data).length} 字`)
      } else if (ev.type === 'done') {
        // 后端 done.answer 是最终成品；以它为准覆盖流式拼接结果
        last.content = ev.data.answer || last.content
        state.meta = ev.data
        pushEvent('done', `answer_len=${(ev.data.answer || '').length} model=${ev.data.model} latency=${ev.data.latency_s}s first_token=${ev.data.first_token_ms}ms tokens=${ev.data.tokens}${ev.data.tokens_estimated ? '(估)' : ''}`)
      } else if (ev.type === 'error') {
        // 后端可读错误（未配置 Key / 上游失败 / 空回答）——不白屏，给错误文案
        const msg = ev.data?.message || String(ev.data)

        state.error = msg
        last.error = msg
        pushEvent('error', msg.slice(0, 120))
      } else {
        pushEvent(ev.type, String(ev.data).slice(0, 60))
      }
    }
  } catch (e) {
    const aborted = e?.name === 'AbortError'

    if (aborted) {
      const last = state.messages[state.messages.length - 1]

      if (last && last.role === 'assistant') {
        if (last.content) last.stopped = true
        else state.messages.pop()
      }
    } else {
      state.error = e?.message || String(e)

      const last = state.messages[state.messages.length - 1]

      if (last && last.role === 'assistant') {
        last.error = state.error
        if (!last.content) state.messages.pop()
      }
    }
  } finally {
    state.lastRequest.ms = Math.round(performance.now() - startedAt)
    state.streaming = false
    state.phase = ''
    state._abort = null
    state._seq += 1

    // 出错且一个字都没生成（例如未配置 CODER_API_KEY / 上游 4xx）→ 不留空气泡；
    // 错误文案仍由 state.error 显示在面板上（可读错误态，不白屏）
    const tail = state.messages[state.messages.length - 1]

    if (tail && tail.role === 'assistant' && tail.error && !tail.content) state.messages.pop()
  }
}

/** 重发上一句（上下文按当前选中重新拼；历史里已含上一轮，故重发不再重复带它） */
export const resendAsk = () => sendAsk(state.lastUserText)

/** 是否已有回答（决定界面显示空态还是消息流） */
export const hasAnswer = computed(() => state.messages.some((m) => m.role === 'assistant' && m.content))

/**
 * 后端返回的金额原文（**只展示，不计算**）。
 * 新接口（/api/v1/assistant/*）不返回金额，故通常为空 → 面板不显示金额条；
 * 若哪天后端返回了 price_amount 就照常展示（兼容保留，不做任何推断）。
 */
export const amountText = computed(() => (state.meta?.price_amount || '').trim())

/** 取价来源标签（仅当后端确实返回了 price_source 时才用） */
export const priceSourceLabel = computed(() => {
  const source = state.meta?.price_source

  if (source === 'tenant_case') return t('ask.priceSource.tenant_case')
  if (source === 'tenant') return t('ask.priceSource.tenant')
  if (source === 'public') return t('ask.priceSource.public')

  return ''
})

export const useAsk = () => ({
  state,
  hasAnswer,
  amountText,
  priceSourceLabel,
  currentContext,
  displayContext,
  sendAsk,
  stopAsk,
  resendAsk,
  clearAsk,
  sampleLabels,
  SAMPLE_QUERIES,
})

export { state as askState }

// ---------------------------------------------------------------------------
// dev 专用自检句柄（生产构建会被摇掉；与 useCockpit 的 window.__cockpit 同一套做法）
// ---------------------------------------------------------------------------
if (import.meta.env.DEV && typeof window !== 'undefined') {
  window.__globeAsk = {
    state,
    api: {
      sendAsk,
      stopAsk,
      resendAsk,
      clearAsk,
      currentContext,
      displayContext,
      contextQueryPrefix,
      sampleLabels,
      sampleQueries: SAMPLE_QUERIES,
      buildHistory,
      localeKey: () => globeLocale.value,
      dictSize,
    },
  }
}
