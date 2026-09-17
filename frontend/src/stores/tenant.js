import { defineStore } from 'pinia'

// ============================================================
// 租户 Store：列表 / 当前租户 / 注册（对接 /api/v1/auth/*）
// ============================================================

import { API_ROOT as API_BASE } from '../apiBase'

export const useTenantStore = defineStore('tenant', {
  state: () => ({
    tenants: [],          // [{ id, name, code, collection }]
    current: null,        // 当前选中的租户（对象）
    loading: false,
    error: null,
    registerOpen: false,
  }),

  getters: {
    currentId: (s) => s.current?.code ?? s.current?.id ?? 1,
  },

  actions: {
    async fetchTenants() {
      this.loading = true
      this.error = null
      try {
        const resp = await fetch(`${API_BASE}/v1/auth/tenants`)
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
        this.tenants = await resp.json()
        // 默认选中第一个租户；没有则用兜底 1
        if (!this.current || !this.tenants.some((t) => t.code === this.current.code)) {
          this.current = this.tenants[0] || null
        }
      } catch (e) {
        this.error = e.message
      } finally {
        this.loading = false
      }
    },

    select(tenant) {
      this.current = tenant
    },

    async register(name, code) {
      this.error = null
      try {
        const resp = await fetch(`${API_BASE}/v1/auth/register`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, code }),
        })
        if (!resp.ok) {
          const err = await resp.json().catch(() => ({}))
          throw new Error(err.detail || `HTTP ${resp.status}`)
        }
        const data = await resp.json()
        await this.fetchTenants()
        this.current = data.tenant
        this.registerOpen = false
        return data
      } catch (e) {
        this.error = e.message
        throw e
      }
    },

    async updateName(id, name) {
      this.error = null
      try {
        const resp = await fetch(`${API_BASE}/v1/auth/tenants/${id}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name }),
        })
        if (!resp.ok) {
          const err = await resp.json().catch(() => ({}))
          throw new Error(err.detail || `HTTP ${resp.status}`)
        }
        const data = await resp.json()
        await this.fetchTenants()
        return data
      } catch (e) {
        this.error = e.message
        throw e
      }
    },

    async remove(id) {
      this.error = null
      try {
        const resp = await fetch(`${API_BASE}/v1/auth/tenants/${id}`, { method: 'DELETE' })
        if (!resp.ok) {
          const err = await resp.json().catch(() => ({}))
          throw new Error(err.detail || `HTTP ${resp.status}`)
        }
        const data = await resp.json()
        await this.fetchTenants()
        return data
      } catch (e) {
        this.error = e.message
        throw e
      }
    },
  },
})
