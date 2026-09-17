import { defineStore } from 'pinia'

// 代码生成 Store：状态跨路由保留（sessionStorage 持久化），SSE 流式生成带过程
const STORAGE_KEY = 'maintain.coder.v1'
import { API_BASE as API } from '../apiBase'

function loadPersisted() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    return raw ? JSON.parse(raw) : null
  } catch { return null }
}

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
      let evType = null, evData = null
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

export const useCoderStore = defineStore('coder', {
  state: () => {
    const p = loadPersisted()
    return {
      html: p?.html || '',
      prompt: p?.prompt || '',
      streaming: false,
      status: p?.status || 'idle',       // idle | meta | generating | done | error | stopped
      streamText: p?.streamText || '',   // 生成过程原始代码流
      tokens: p?.tokens || 0,
      latency: p?.latency || null,
      model: p?.model || '',
      error: p?.error || '',
      viewTab: p?.viewTab || 'preview',  // preview | code
      cfg: p?.cfg || { tenant: '', collection: '', others: [] },
      history: p?.history || [],
      abort: null,
    }
  },

  getters: {
    hasHtml: (s) => !!s.html,
  },

  actions: {
    _persist() {
      try {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify({
          html: this.html, prompt: this.prompt, status: this.status,
          streamText: this.streamText, tokens: this.tokens, latency: this.latency,
          model: this.model, error: this.error, viewTab: this.viewTab,
          cfg: this.cfg, history: this.history,
        }))
      } catch { /* 忽略 */ }
    },

    setPrompt(v) { this.prompt = v },
    setCfg(patch) { this.cfg = { ...this.cfg, ...patch }; this._persist() },
    toggleOther(type) {
      const i = this.cfg.others.indexOf(type)
      if (i >= 0) this.cfg.others.splice(i, 1)
      else this.cfg.others.push(type)
      this._persist()
    },
    setViewTab(t) { this.viewTab = t; this._persist() },

    buildSources() {
      const s = []
      if (this.cfg.tenant) s.push({ type: 'tenant', tenant_id: this.cfg.tenant })
      if (this.cfg.collection) s.push({ type: 'collection', collection: this.cfg.collection })
      for (const t of this.cfg.others) s.push({ type: t })
      return s
    },

    stop() {
      if (this.abort) { this.abort.abort(); this.abort = null }
    },

    reset() {
      if (this.streaming) return
      this.html = ''; this.prompt = ''; this.streamText = ''; this.tokens = 0
      this.latency = null; this.model = ''; this.error = ''; this.status = 'idle'
      this.history = []
      this._persist()
    },

    async generate(reset = false) {
      const q = this.prompt.trim()
      if (!q || this.streaming) return
      const sid = `g-${Date.now()}`
      this.history.push({ id: sid, prompt: q, ts: Date.now(), status: '生成中' })
      const prevHtml = reset ? '' : this.html
      this.streaming = true
      this.status = 'meta'
      this.streamText = ''
      this.tokens = 0
      this.error = ''
      this.latency = null
      this.model = ''
      const abort = new AbortController()
      this.abort = abort
      this._persist()
      try {
        const resp = await fetch(`${API}/coder/chat/stream`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ user_prompt: q, sources: this.buildSources(), current_html: prevHtml }),
          signal: abort.signal,
        })
        if (!resp.ok || !resp.body) {
          const err = await resp.json().catch(() => ({}))
          throw new Error(err.detail || `后端错误 HTTP ${resp.status}`)
        }
        for await (const ev of parseSSE(resp)) {
          if (ev.type === 'meta') {
            this.status = 'generating'
            this.model = ev.data.model || ''
          } else if (ev.type === 'token') {
            this.streamText += ev.data
            this.tokens++
          } else if (ev.type === 'done') {
            this.html = ev.data.html || this.html
            this.latency = ev.data.latency_s
            this.model = ev.data.model || this.model
            this.status = 'done'
          } else if (ev.type === 'error') {
            this.error = ev.data.error || '生成失败'
            this.status = 'error'
          }
        }
        if (this.status === 'generating' || this.status === 'meta') this.status = 'done'
      } catch (e) {
        if (e.name === 'AbortError') {
          this.status = 'stopped'
          this.error = ''
        } else {
          this.error = `生成失败：${e.message}`
          this.status = 'error'
        }
      } finally {
        this.streaming = false
        this.abort = null
        const last = this.history[this.history.length - 1]
        if (last) last.status = this.status === 'done' ? '完成' : (this.status === 'stopped' ? '已停止' : '失败')
        this._persist()
      }
    },
  },
})
