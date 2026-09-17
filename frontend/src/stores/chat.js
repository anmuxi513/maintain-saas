import { defineStore } from 'pinia'

// ============================================================
// 聊天会话 Store（对接养护管理后端）
//   - 会话/消息持久化到 localStorage
//   - 回复来自后端 /api/v1/ask/stream（SSE 流式）
//   - 支持打字机流式输出与停止生成
// ============================================================

const STORAGE_KEY = 'maintain.chat.sessions'
import { API_ROOT as API_BASE } from '../apiBase'

function loadPersisted() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? JSON.parse(raw) : []
  } catch {
    return []
  }
}

function savePersisted(sessions) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(sessions))
  } catch { /* 忽略 */ }
}

let persisted = loadPersisted()

function makeTitle(text) {
  const clean = text.trim().replace(/\s+/g, ' ')
  return clean.length > 18 ? `${clean.slice(0, 18)}…` : clean || '新对话'
}

// 解析 SSE 事件流（fetch ReadableStream）
async function* parseSSE(resp) {
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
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
      if (evType && evData !== null) {
        try { yield { type: evType, data: JSON.parse(evData) } } catch { /* 忽略坏帧 */ }
      }
    }
  }
}

export const useChatStore = defineStore('chat', {
  state: () => ({
    sessions: persisted,
    activeSid: null,
    messages: [],          // [{ role, content, hits? }]
    streaming: false,
    error: null,
    lastHits: null,        // 最近一次检索命中（通用/租户）
    lastLevel: null,       // 最近一次回答实际档位 fast_l0/fast_l1/fast_l2/full/refuse
    lastUpgraded: false,   // 速答是否自动升级过
    lastEvidence: null,    // 最近一次回答的证据强度 {score, band, basis, same_n}
    lastFallback: false,   // 最近一次回答是否发生"云端不可用→自动切本地"
    lastNote: '',          // 模型降级说明（直接展示给用户）
    lastSearchNote: '',    // 检索通道降级说明（向量通道不可用）
    abortController: null, // 停止生成
    mode: 'fast',          // 回答模式：fast=养护专家速答（秒回）；full=全量专家详细
    provider: 'deepseek',  // 回答模型：deepseek=DeepSeek 云端（默认，快）；local=本地 qwen3（CPU 上很慢）
  }),

  getters: {
    activeTitle: (s) => s.sessions.find((x) => x.sid === s.activeSid)?.title || '新对话',
  },

  actions: {
    _persist() {
      persisted = this.sessions
      savePersisted(this.sessions)
    },

    newSession() {
      if (this.streaming) return
      const now = Math.floor(Date.now() / 1000)
      const sid = `s-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
      this.sessions.unshift({ sid, title: '新对话', created: now, updated: now, messages: [], mode: this.mode })
      this.activeSid = sid
      this.messages = []
      this.lastHits = null
      this.lastLevel = null
      this.lastUpgraded = false
      this.lastEvidence = null
      this._persist()
      return sid
    },

    openSession(sid) {
      if (this.streaming) return
      this.activeSid = sid
      const s = this.sessions.find((x) => x.sid === sid)
      this.messages = s ? (s.messages || []) : []
      this.lastHits = null
      this.lastLevel = null
      this.lastUpgraded = false
      this.lastEvidence = null
      // 恢复该会话记忆的回答模式（旧会话无记录则按全量，保持原行为）
      if (s) this.mode = s.mode || 'full'
    },

    // 切换回答模型（本地/DeepSeek；生成中禁止切换）
    setProvider(p) {
      if (this.streaming || (p !== 'local' && p !== 'deepseek')) return
      this.provider = p
    },

    // 切换回答模式（记录到当前会话；生成中禁止切换）
    setMode(m) {
      if (this.streaming || (m !== 'fast' && m !== 'full')) return
      this.mode = m
      const s = this.sessions.find((x) => x.sid === this.activeSid)
      if (s) {
        s.mode = m
        this._persist()
      }
    },

    deleteSession(sid) {
      this.sessions = this.sessions.filter((x) => x.sid !== sid)
      if (this.activeSid === sid) {
        this.activeSid = null
        this.messages = []
      }
      this._persist()
    },

    clearConversation() {
      if (!this.activeSid) return
      this.messages = []
      this.lastHits = null
      const s = this.sessions.find((x) => x.sid === this.activeSid)
      if (s) { s.messages = []; s.updated = Math.floor(Date.now() / 1000) }
      this._persist()
    },

    stop() {
      if (this.abortController) {
        this.abortController.abort()
        this.abortController = null
      }
      this.streaming = false
      const last = this.messages[this.messages.length - 1]
      if (last && last.role === 'assistant' && !last.content) this.messages.pop()
    },

    // 发送消息 → 后端 SSE 流式回复
    async sendMessage(text, tenantId = 1) {
      const msg = (text || '').trim()
      if (!msg || this.streaming) return
      if (!this.activeSid) this.newSession()
      const sid = this.activeSid
      if (!sid) return

      const s = this.sessions.find((x) => x.sid === sid)
      if (s && s.title === '新对话') s.title = makeTitle(msg)

      this.messages.push({ role: 'user', content: msg })
      this.messages.push({ role: 'assistant', content: '' })
      this.streaming = true
      this.error = null
      this.lastHits = null
      this.lastLevel = null
      this.lastUpgraded = false
      this.lastEvidence = null
      this.lastFallback = false
      this.lastNote = ''
      this.lastSearchNote = ''

      const abort = new AbortController()
      this.abortController = abort

      try {
        const resp = await fetch(`${API_BASE}/v1/ask/stream`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query: msg, tenant_id: tenantId, mode: this.mode, llm_provider: this.provider }),
          signal: abort.signal,
        })
        if (!resp.ok) {
          const err = await resp.json().catch(() => ({}))
          throw new Error(err.detail || `后端错误 HTTP ${resp.status}`)
        }

        const last = this.messages[this.messages.length - 1]
        for await (const ev of parseSSE(resp)) {
          if (ev.type === 'search') {
            this.lastHits = ev.data
            // 云端不可用提前告知（search 事件即带回降级说明）
            if (ev.data && ev.data.fallback) {
              this.lastFallback = true
              this.lastNote = ev.data.provider_note || '已自动改用本地模型'
            }
            this.lastSearchNote = (ev.data && ev.data.search_note) || ''
          } else if (ev.type === 'token') {
            last.content += ev.data
          } else if (ev.type === 'done') {
            last.content = ev.data.answer || last.content
            this.lastLevel = ev.data.level || null
            this.lastUpgraded = !!ev.data.upgraded
            this.lastEvidence = ev.data.evidence || null
            this.lastFallback = !!ev.data.fallback
            this.lastNote = ev.data.provider_note || ''
            this.lastSearchNote = ev.data.search_note || ''
          }
        }

        // 同步会话消息
        const s2 = this.sessions.find((x) => x.sid === sid)
        if (s2) {
          s2.messages = this.messages
          s2.updated = Math.floor(Date.now() / 1000)
        }
        this._persist()
      } catch (e) {
        if (e.name === 'AbortError') {
          const last = this.messages[this.messages.length - 1]
          if (last && !last.content) this.messages.pop()
        } else {
          this.error = e.message
          const last = this.messages[this.messages.length - 1]
          if (last && !last.content) last.content = `⚠️ 请求失败：${e.message}`
        }
      } finally {
        this.streaming = false
        this.abortController = null
        this._persist()
      }
    },
  },
})
