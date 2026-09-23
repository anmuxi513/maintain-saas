<script setup>
/* ============================================================
   巡查数据 · 病害问诊（/patrol/ask）
   左栏：病害列表（路段/病种/等级/关键字筛选，点选即问诊）
   右栏：回显提问 → 映射结果 → 数量补录重问 → 提示 → 三段式答案 → 留痕编号
   接口：POST /api/v1/bvr/ask（本地模型，L0 约数秒，L3 可能 30 秒以上）
   布局遵循 docs/前端页面布局规范.md（根元素 flex:1 + padding:20px，整页不滚动）
   ============================================================ */
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { API_BASE as API } from '../apiBase'
import { bizT as t } from '../i18n/business'
const route = useRoute()
const router = useRouter()

/* ============================================================
   0. 通用
   ============================================================ */
async function req(path, options = {}) {
  const resp = await fetch(`${API}${path}`, options)
  const text = await resp.text()
  let data = null
  if (text) {
    try { data = JSON.parse(text) } catch { data = null }
  }
  if (!resp.ok) {
    const detail = data && (data.detail || data.message)
    throw new Error(typeof detail === 'string' && detail ? detail : `HTTP ${resp.status}`)
  }
  return data
}
function qs(obj) {
  const p = new URLSearchParams()
  Object.entries(obj).forEach(([k, v]) => {
    if (v !== '' && v !== null && v !== undefined) p.set(k, String(v))
  })
  return p.toString()
}
const toast = ref(null)
let toastTimer = null
function showToast(text, type = 'ok') {
  toast.value = { text, type }
  if (toastTimer) clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = null }, type === 'ok' ? 3200 : 6000)
}
const int = (n) => Number(n || 0).toLocaleString('zh-CN')
const shortTime = (t) => (t ? String(t).replace('T', ' ').slice(0, 16) : '—')

const LEVELS = [
  { k: 1, name: '轻', color: '#16a34a' },
  { k: 2, name: '中', color: '#f59e0b' },
  { k: 3, name: '重', color: '#dc2626' },
]
const UNKNOWN_LEVEL = { k: -1, nameKey: 'patrol.levelUnknown', color: '#94a3b8' }
const levelMeta = (k) => LEVELS.find((l) => l.k === Number(k)) || UNKNOWN_LEVEL

const PRICE_SOURCE = {
  tenant_case: { label: t('patrol.priceTenantCase'), cls: 'badge-success' },
  tenant: { label: t('patrol.priceTenantContract'), cls: 'badge-running' },
  public: { label: t('patrol.pricePublic'), cls: 'badge-warning' },
}
const EVIDENCE_BAND = { strong: 'patrol.bandStrong', medium: 'patrol.bandMedium', weak: 'patrol.bandWeak', zero: 'patrol.bandZero' }

/* ============================================================
   1. 租户（默认 hneg，跨页记住）
   ============================================================ */
const DEFAULT_TENANT = 'hneg'
const TENANT_KEY = 'patrol.tenant'
function readSavedTenant() {
  try { return localStorage.getItem(TENANT_KEY) || '' } catch { return '' }
}
const tenants = ref([])
const tenantCode = ref(String(route.query.tenant || readSavedTenant() || DEFAULT_TENANT))
const tenantName = computed(() => {
  const t = tenants.value.find((x) => x.code === tenantCode.value)
  return t ? t.name : tenantCode.value
})
async function loadTenants() {
  try {
    const list = await req('/auth/tenants')
    tenants.value = Array.isArray(list) ? list : []
    if (!tenants.value.some((t) => t.code === tenantCode.value)) {
      tenantCode.value = tenants.value.some((t) => t.code === DEFAULT_TENANT)
        ? DEFAULT_TENANT
        : (tenants.value[0] ? tenants.value[0].code : DEFAULT_TENANT)
    }
  } catch { /* 不阻塞问诊 */ }
}
function onTenantChange() {
  try { localStorage.setItem(TENANT_KEY, tenantCode.value) } catch { /* ignore */ }
  router.replace({ path: route.path, query: { tenant: tenantCode.value } })
}

const subNav = [
  { key: 'patrol.navBoard', path: '/patrol' },
  { key: 'patrol.navMap', path: '/patrol/map' },
  { key: 'patrol.navAsk', path: '/patrol/ask' },
]
const navQuery = computed(() => (tenantCode.value ? { tenant: tenantCode.value } : {}))
const subNavTo = (p) => ({ path: p, query: navQuery.value })

/* ============================================================
   2. 左栏：病害列表
   ============================================================ */
const PAGE_STEP = 50
const filters = ref({ road: '', level: '', riskType: '', keyword: '' })
const keywordInput = ref('')
const limit = ref(PAGE_STEP)
const list = ref([])
const listTotal = ref(0)
const listLoading = ref(false)
const listError = ref('')
const overview = ref(null)

const roadOptions = computed(() => ((overview.value || {}).by_road || []))
const typeDupNames = computed(() => {
  const m = {}
  ;((overview.value || {}).by_type || []).forEach((t) => { m[t.name] = (m[t.name] || 0) + 1 })
  return m
})
// 同名病种（如多个「未映射」）追加 ID 尾号以便区分
const typeOptions = computed(() => ((overview.value || {}).by_type || []).map((t) => ({
  ...t,
  label: typeDupNames.value[t.name] > 1 ? `${t.name} · ${String(t.k).slice(-4)}` : t.name,
})))
const levelOptions = computed(() => {
  const src = ((overview.value || {}).by_level || []).map((d) => Number(d.k))
  return LEVELS.filter((l) => src.includes(l.k)).concat(src.includes(-1) ? [UNKNOWN_LEVEL] : [])
})

async function loadOverview() {
  try {
    overview.value = await req(`/patrol/overview?${qs({ tenant_code: tenantCode.value })}`)
  } catch { /* 下拉为空不影响列表 */ }
}

async function loadList() {
  listLoading.value = true
  listError.value = ''
  try {
    const f = filters.value
    const data = await req(`/patrol/risk-points?${qs({
      tenant_code: tenantCode.value,
      road: f.road,
      level: f.level,
      risk_type: f.riskType,
      keyword: f.keyword,
      limit: limit.value,
      offset: 0,
    })}`)
    list.value = (data && data.points) || []
    listTotal.value = Number((data && data.total) || 0)
  } catch (e) {
    listError.value = e.message
  } finally {
    listLoading.value = false
  }
}
async function loadMore() {
  if (listLoading.value) return
  limit.value += PAGE_STEP
  await loadList()
  showToast(`t('patrol.askLoadedToast', { n: int(list.value.length) })`)
}
function resetList() {
  limit.value = PAGE_STEP
  loadList()
}

let kwTimer = null
watch(keywordInput, (v) => {
  if (kwTimer) clearTimeout(kwTimer)
  kwTimer = setTimeout(() => { filters.value.keyword = v.trim() }, 300)
})
watch(() => [filters.value.road, filters.value.level, filters.value.riskType, filters.value.keyword], () => {
  limit.value = PAGE_STEP
  loadList()
})
watch(tenantCode, () => {
  filters.value = { road: '', level: '', riskType: '', keyword: '' }
  keywordInput.value = ''
  selected.value = null
  result.value = null
  loadOverview()
  loadList()
})

/* ============================================================
   3. 右栏：问诊
   ============================================================ */
const UNITS = ['平方米', '米', '吨', '处']  // 值仍按后端口径传（不翻），显示走 patrol.unit.* 词条
/** 单位显示名：值是后端口径（不翻），只有按钮上的字随语言变 */
const UNIT_KEYS = {
  平方米: 'patrol.unitSqm',
  米: 'patrol.unitM',
  吨: 'patrol.unitTon',
  处: 'patrol.unitSpot',
}
const selected = ref(null)
const qty = ref(null)
const unit = ref('平方米')
const asking = ref(false)
const askError = ref('')
const notFound = ref('')
const result = ref(null)
let controller = null

const display = computed(() => {
  const m = (result.value && result.value.mapped) || {}
  const s = selected.value || {}
  return {
    risk_id: s.risk_id || (route.query.risk_id ? String(route.query.risk_id) : ''),
    road: m.road || s.road_name || '—',
    stake: m.stake || s.stake || '—',
    type_name: m.type_name || s.type_name || '—',
    risk_level: s.risk_level,
    dispose_name: s.dispose_name || '—',
    risk_time: s.risk_time,
  }
})
const priceMeta = computed(() => {
  const s = (result.value && result.value.price_source) || ''
  return PRICE_SOURCE[s] || null
})
const answerLines = computed(() => {
  const t = (result.value && result.value.answer) || ''
  return t.split('\n').map((text) => ({
    text,
    amt: /维修金额|金额/.test(text) && /元/.test(text),
    quote: /^\s*>/.test(text),
  }))
})
const evidenceBasis = computed(() => {
  const ev = (result.value && result.value.evidence) || null
  return ev && Array.isArray(ev.basis) ? ev.basis : []
})
const evidenceMeta = computed(() => {
  const ev = (result.value && result.value.evidence) || null
  if (!ev) return ''
  const bandKey = EVIDENCE_BAND[ev.band]
  const band = bandKey ? t(bandKey) : (ev.band || '')
  const score = ev.score === null || ev.score === undefined ? '' : ` · 置信度 ${Number(ev.score).toFixed(2)}`
  return `${band}${score}`
})

function syncUrl(riskId) {
  router.replace({ path: '/patrol/ask', query: riskId ? { tenant: tenantCode.value, risk_id: riskId } : { tenant: tenantCode.value } })
}

async function doAsk(riskId, withQty) {
  if (asking.value) return
  const body = {
    tenant_code: tenantCode.value,
    risk_id: String(riskId),
    road_type: '沥青',
    mode: 'fast',
    provider: 'local',
  }
  if (withQty) {
    const n = Number(qty.value)
    if (!n || n <= 0) {
      showToast(t('patrol.askQtyWarn'), 'warn')
      return
    }
    body.qty = n
    body.unit = unit.value
  }
  asking.value = true
  askError.value = ''
  notFound.value = ''
  if (withQty) result.value = null
  if (controller) controller.abort()
  controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 180000)
  try {
    const data = await req('/bvr/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: controller.signal,
    })
    if (data && data.found === false) {
      notFound.value = data.reason || t('patrol.askNotFound')
      result.value = null
    } else {
      result.value = data
      showToast(withQty ? t('patrol.askReasked') : t('patrol.askDone'))
    }
  } catch (e) {
    askError.value = e.name === 'AbortError'
      ? t('patrol.askTimeout')
      : e.message
  } finally {
    clearTimeout(timer)
    asking.value = false
  }
}

function selectPoint(p) {
  selected.value = p
  qty.value = null
  askError.value = ''
  notFound.value = ''
  result.value = null
  syncUrl(p.risk_id)
  doAsk(p.risk_id, false)
}

async function copyQuery() {
  const text = (result.value && result.value.query) || ''
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    showToast(t('patrol.askCopied'))
  } catch {
    try {
      const ta = document.createElement('textarea')
      ta.value = text
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      ta.remove()
      showToast(t('patrol.askCopied'))
    } catch {
      showToast(t('patrol.askCopyFailed'), 'err')
    }
  }
}

async function refreshAll() {
  await Promise.all([loadTenants(), loadOverview(), loadList()])
  if (selected.value) await doAsk(selected.value.risk_id, false)
}

onMounted(async () => {
  await loadTenants()
  await Promise.all([loadOverview(), loadList()])
  const rid = route.query.risk_id
  if (rid) {
    const hit = list.value.find((p) => String(p.risk_id) === String(rid))
    selected.value = hit || { risk_id: String(rid) }
    if (!hit) {
      // 深链的记录不在当前列表首屏，直接问诊（映射信息由服务端返回）
      const more = await req(`/patrol/risk-points?${qs({ tenant_code: tenantCode.value, limit: 2000, offset: 0 })}`).catch(() => null)
      const found = more && (more.points || []).find((p) => String(p.risk_id) === String(rid))
      if (found) selected.value = found
    }
    doAsk(rid, false)
  }
})
onBeforeUnmount(() => {
  if (toastTimer) clearTimeout(toastTimer)
  if (kwTimer) clearTimeout(kwTimer)
  if (controller) controller.abort()
})
</script>

<template>
  <div class="qa-page">
    <!-- ==================== 顶部：子导航 + 租户 + 刷新 ==================== -->
    <header class="qa-head card">
      <nav class="subnav" :aria-label="t('patrol.navAria')">
        <router-link
          v-for="n in subNav"
          :key="n.path"
          :to="subNavTo(n.path)"
          class="subnav-link"
          :class="{ active: route.path === n.path }"
        >{{ t(n.key) }}</router-link>
      </nav>
      <div class="head-right">
        <label class="pick">
          <span class="pick-label">{{ t('patrol.tenant') }}</span>
          <select v-model="tenantCode" class="input sel" :aria-label="t('patrol.tenantSelectAria')" @change="onTenantChange">
            <option v-if="!tenants.length" :value="tenantCode">{{ tenantName }}</option>
            <option v-for="t in tenants" :key="t.code" :value="t.code">{{ t.name }}（{{ t.code }}）</option>
          </select>
        </label>
        <span class="badge badge-src">{{ t('patrol.sourceBadge') }}</span>
        <span class="badge badge-tech">{{ t('patrol.localModelBadge') }}</span>
        <button class="btn btn-secondary btn-sm" :disabled="listLoading || asking" @click="refreshAll">
          {{ listLoading || asking ? t('patrol.refreshing') : t('patrol.refresh') }}
        </button>
      </div>
    </header>

    <div v-if="toast" class="toast" :class="toast.type" role="status" aria-live="polite">{{ toast.text }}</div>

    <!-- ==================== 主体：左列表 + 右问诊 ==================== -->
    <div class="qa-body">
      <!-- ---------- 左栏 ---------- -->
      <aside class="qa-side card">
        <div class="side-head">
          <h2 class="side-title">{{ t('patrol.askListTitle') }}</h2>
          <p class="side-desc muted">{{ t('patrol.askListLoaded', { total: int(listTotal), loaded: int(list.length) }) }}</p>
        </div>

        <div class="side-filters">
          <select v-model="filters.road" class="input sel" :aria-label="t('patrol.filterRoadAria')">
            <option value="">{{ t('patrol.allRoads') }}</option>
            <option v-for="r in roadOptions" :key="r.k" :value="r.k">{{ r.k }}（{{ int(r.n) }}）</option>
          </select>
          <select v-model="filters.riskType" class="input sel" :aria-label="t('patrol.filterTypeAria')">
            <option value="">{{ t('patrol.allTypes') }}</option>
            <option v-for="t in typeOptions" :key="t.k" :value="String(t.k)" :title="`${t.name}（${t.k}）`">{{ t.label }}（{{ int(t.n) }}）</option>
          </select>
          <select v-model="filters.level" class="input sel" :aria-label="t('patrol.filterLevelAria')">
            <option value="">{{ t('patrol.allLevels') }}</option>
            <option v-for="l in levelOptions" :key="l.k" :value="String(l.k)">{{ l.name }}</option>
          </select>
          <input v-model="keywordInput" class="input kw" type="text" :placeholder="t('patrol.askKeywordPlaceholder')" :aria-label="t('patrol.askKeywordAria')" />
        </div>

        <div class="side-scroll">
          <div v-if="listLoading && !list.length" class="side-hint muted">{{ t('patrol.askListLoading') }}</div>

          <div v-else-if="listError" class="state-box err mini" role="alert">
            <p class="state-title">{{ t('patrol.askListFailed') }}</p>
            <p class="state-sub">{{ listError }}</p>
            <button class="btn btn-primary btn-sm" :disabled="listLoading" @click="loadList">
              {{ listLoading ? t('patrol.retryingShort') : t('patrol.retryShort') }}
            </button>
          </div>

          <div v-else-if="!list.length" class="state-box mini">
            当前筛选条件下没有病害记录，可放宽筛选条件。
          </div>

          <template v-else>
            <button
              v-for="p in list"
              :key="p.risk_id"
              class="item"
              :class="{ active: selected && String(selected.risk_id) === String(p.risk_id) }"
              @click="selectPoint(p)"
            >
              <span class="it-top">
                <span class="it-road">{{ p.road_name || '未知路段' }}</span>
                <span class="it-stake mono">{{ p.stake || '无桩号' }}</span>
                <span class="badge lv" :style="{ background: levelMeta(p.risk_level).color + '22', color: levelMeta(p.risk_level).color }">
                  {{ t(levelMeta(p.risk_level).nameKey) }}
                </span>
              </span>
              <span class="it-mid">{{ p.type_name || '未映射' }}</span>
              <span class="it-bot muted">
                <span class="mono">{{ shortTime(p.risk_time) }}</span>
                <span> · {{ p.dispose_name || '未标注' }}</span>
              </span>
            </button>

            <button
              v-if="list.length < listTotal"
              class="btn btn-secondary btn-sm more-btn"
              :disabled="listLoading"
              @click="loadMore"
            >{{ listLoading ? t('patrol.loading') : t('patrol.askMore', { n: int(listTotal - list.length) }) }}</button>
            <p v-else class="side-hint muted">{{ t('patrol.askListEnd') }}</p>
          </template>
        </div>
      </aside>

      <!-- ---------- 右栏 ---------- -->
      <main class="qa-main card">
        <!-- 未选中 -->
        <div v-if="!selected" class="state-box big">
          <p class="state-title">{{ t('patrol.askPickTitle') }}</p>
          <p class="state-sub">
            {{ t('patrol.askPickDesc') }}<br />
            {{ t('patrol.askPickPrefix') }} <router-link :to="{ path: '/patrol', query: navQuery }">{{ t('patrol.askGoBoard') }}</router-link> {{ t('patrol.askPickOr') }}
            <router-link :to="{ path: '/patrol/map', query: navQuery }">{{ t('patrol.navMap') }}</router-link> {{ t('patrol.askPickSuffix') }}
          </p>
        </div>

        <template v-else>
          <header class="ask-head">
            <div class="ah-left">
              <h2 class="ah-title">
                {{ display.road }} · <span class="mono">{{ display.stake }}</span> · {{ display.type_name }}
                <span v-if="display.risk_level !== undefined && display.risk_level !== null" class="badge lv" :style="{ background: levelMeta(display.risk_level).color + '22', color: levelMeta(display.risk_level).color }">
                  {{ t(levelMeta(display.risk_level).nameKey) }}
                </span>
              </h2>
              <p class="ah-sub muted">
                <span class="mono">{{ display.risk_id }}</span>
                <template v-if="display.risk_time"> · {{ shortTime(display.risk_time) }}</template>
                · {{ t('patrol.thDispose') }}：{{ display.dispose_name }}
              </p>
            </div>
            <div class="ah-right">
              <button class="btn btn-secondary btn-sm" :disabled="asking" @click="doAsk(display.risk_id, Number(qty) > 0)">
                {{ asking ? t('patrol.askBusyShort') : t('patrol.askReask') }}
              </button>
            </div>
          </header>

          <div class="ask-scroll">
            <!-- 问诊中 -->
            <div v-if="asking" class="asking">
              <div class="typing"><span></span><span></span><span></span></div>
              <p class="asking-text">{{ t('patrol.askBusy') }}</p>
              <p class="asking-hint muted">
                快速档（L0）通常 2 秒内返回；证据不足触发升档（L3）时可能需要 30 秒以上，请耐心等待，不要关闭页面。
              </p>
            </div>

            <!-- 错误态（可重试） -->
            <div v-else-if="askError" class="state-box err" role="alert">
              <p class="state-title">{{ t('patrol.askFailed') }}</p>
              <p class="state-sub">{{ askError }}</p>
              <button class="btn btn-primary btn-sm" :disabled="asking" @click="doAsk(display.risk_id, false)">
                {{ asking ? t('patrol.retryingShort') : t('patrol.retryShort') }}
              </button>
            </div>

            <!-- 未找到 -->
            <div v-else-if="notFound" class="state-box err" role="alert">
              <p class="state-title">{{ t('patrol.askRecordMissing') }}</p>
              <p class="state-sub">{{ notFound }}<br />{{ t('patrol.askConfirmTenant', { tenant: tenantCode }) }}</p>
              <button class="btn btn-secondary btn-sm" :disabled="listLoading" @click="loadList">{{ t('patrol.askRefreshList') }}</button>
            </div>

            <template v-else-if="result">
              <!-- ① 回显区 -->
              <section class="blk">
                <div class="blk-head">
                  <h3 class="blk-title">{{ t('patrol.askEchoLead') }}</h3>
                  <button class="mini-btn" @click="copyQuery">{{ t('patrol.askCopyPrompt') }}</button>
                </div>
                <pre class="echo">{{ result.query || t('patrol.askNoEcho') }}</pre>
              </section>

              <!-- ② 映射区 -->
              <section class="blk">
                <div class="blk-head"><h3 class="blk-title">{{ t('patrol.askMapping') }}</h3></div>
                <div class="map-grid">
                  <div class="mg-cell"><span class="mg-k">{{ t('patrol.thType') }}</span><span class="mg-v">{{ (result.mapped || {}).disease_name || (result.mapped || {}).type_name || '—' }}</span></div>
                  <div class="mg-cell"><span class="mg-k">{{ t('patrol.askLevel') }}</span><span class="mg-v">{{ (result.mapped || {}).level || '—' }}</span></div>
                  <div class="mg-cell"><span class="mg-k">{{ t('patrol.askItemNo') }}</span><span class="mg-v mono">{{ (result.mapped || {}).item_no || t('patrol.askNotConfigured') }}</span></div>
                  <div class="mg-cell"><span class="mg-k">{{ t('patrol.askCategory') }}</span><span class="mg-v">{{ (result.mapped || {}).category || '—' }}</span></div>
                  <div class="mg-cell"><span class="mg-k">{{ t('patrol.askCode') }}</span><span class="mg-v mono">{{ (result.mapped || {}).disease_code || '—' }}</span></div>
                  <div class="mg-cell"><span class="mg-k">{{ t('patrol.askRoadStake') }}</span><span class="mg-v mono">{{ (result.mapped || {}).road || '—' }} / {{ (result.mapped || {}).stake || '—' }}</span></div>
                </div>
              </section>

              <!-- ③ 数量补录 -->
              <section class="blk qty-blk">
                <div class="blk-head">
                  <h3 class="blk-title">{{ t('patrol.askQtyTitle') }}</h3>
                  <span class="muted blk-tip">{{ t('patrol.askQtyHint') }}</span>
                </div>
                <div class="qty-row">
                  <input v-model.number="qty" class="input qty-input" type="number" min="0" step="0.1" :placeholder="t('patrol.askQtyUnitPlaceholder')" :aria-label="t('patrol.askQtyAria')" />
                  <div class="seg-group" role="group" :aria-label="t('patrol.askUnitAria')">
                    <button
                      v-for="u in UNITS" :key="u"
                      class="seg-btn" :class="{ on: unit === u }" :disabled="asking"
                      @click="unit = u"
                    >{{ t(UNIT_KEYS[u]) }}</button>
                  </div>
                  <button class="btn btn-primary btn-sm" :disabled="asking" @click="doAsk(display.risk_id, true)">
                    {{ asking ? t('patrol.askBusyShort') : t('patrol.askReask') }}
                  </button>
                  <span class="muted blk-tip">{{ t('patrol.askRecompute') }}</span>
                </div>
              </section>

              <!-- ④ 警告 -->
              <div v-if="(result.warnings || []).length" class="warnbar" role="alert">
                <strong class="wb-title">⚠ {{ t('patrol.askPriceNoteTitle') }}</strong>
                <ul class="wb-list">
                  <li v-for="(w, i) in result.warnings" :key="i">{{ w }}</li>
                </ul>
              </div>

              <!-- ⑤ 答案 -->
              <section class="blk ans-blk">
                <div class="blk-head">
                  <h3 class="blk-title">{{ t('patrol.askConclusion') }}</h3>
                  <span class="ans-tags">
                    <span v-if="priceMeta" class="badge" :class="priceMeta.cls">{{ priceMeta.label }}</span>
                    <span v-else class="badge badge-warning">{{ t('patrol.askPending') }}</span>
                  </span>
                </div>
                <div class="ans-body"><template v-for="(l, i) in answerLines" :key="i"><span :class="{ 'ans-amt': l.amt, 'ans-quote': l.quote }">{{ l.text }}</span>{{ '\n' }}</template></div>
                <div class="ans-price">
                  <span class="ap-k">{{ t('patrol.askAmount') }}</span>
                  <span class="ap-v">{{ result.price_amount || t('patrol.askPendingNote') }}</span>
                </div>
              </section>

              <!-- ⑥ 档位与证据 -->
              <section class="blk">
                <div class="blk-head">
                  <h3 class="blk-title">{{ t('patrol.askEvidence') }}</h3>
                  <span class="muted blk-tip">
                    档位 <span class="mono">{{ result.level || '—' }}</span>
                    <template v-if="evidenceMeta"> · 证据 {{ evidenceMeta }}</template>
                    <template v-if="result.provider"> · {{ result.provider }}</template>
                  </span>
                </div>
                <ul v-if="evidenceBasis.length" class="basis">
                  <li v-for="(b, i) in evidenceBasis" :key="i">{{ b }}</li>
                </ul>
                <p v-else class="muted blk-tip">{{ t('patrol.askNoEvidence') }}</p>
              </section>

              <p class="advice muted">
                留痕编号 advice_id：<span class="mono">{{ result.advice_id || '—' }}</span>
                <template v-if="result.search_latency_s !== undefined"> · 检索 {{ result.search_latency_s }}s</template>
                <template v-if="result.llm_latency_s !== undefined"> · 生成 {{ result.llm_latency_s }}s</template>
              </p>
            </template>

            <!-- 兜底空态 -->
            <div v-else class="state-box">
              <p class="state-title">{{ t('patrol.askIdleTitle') }}</p>
              <p class="state-sub">{{ t('patrol.askIdleHint') }}</p>
              <button class="btn btn-primary btn-sm" :disabled="asking" @click="doAsk(display.risk_id, false)">{{ t('patrol.askStart') }}</button>
            </div>
          </div>
        </template>
      </main>
    </div>
  </div>
</template>

<style scoped>
/* 布局规范：根元素 flex 占满，四周 20px，整页不滚动（内部滚动） */
.qa-page {
  flex: 1;
  min-width: 0;
  min-height: 0;
  width: 100%;
  box-sizing: border-box;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  overflow: hidden;
}

.qa-head {
  flex-shrink: 0;
  display: flex; align-items: center; justify-content: space-between;
  gap: 12px; flex-wrap: wrap; padding: 10px 14px;
}
.subnav { display: inline-flex; gap: 4px; padding: 3px; background: var(--color-muted); border-radius: 9px; }
.subnav-link {
  padding: 5px 14px; border-radius: 7px; font-size: 13px; font-weight: 600;
  color: var(--color-muted-foreground); text-decoration: none;
}
.subnav-link:hover { color: var(--color-primary); text-decoration: none; }
.subnav-link.active { background: var(--color-card); color: var(--color-primary); box-shadow: var(--shadow-sm); }
.head-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.pick { display: inline-flex; align-items: center; gap: 6px; }
.pick-label { font-size: 12.5px; color: var(--color-muted-foreground); }
.sel { font-size: 12.5px; padding: 6px 8px; cursor: pointer; max-width: 200px; }
.badge-src { background: #e0e7ff; color: #3730a3; border: 1px solid #c7d2fe; }
.badge-tech { background: var(--color-muted); color: var(--color-primary); border: 1px solid var(--color-border); }

.toast {
  flex-shrink: 0; font-size: 13px; padding: 8px 14px;
  border-radius: var(--radius-md); border: 1px solid #bbf7d0;
  background: #f0fdf4; color: #166534; line-height: 1.5;
}
.toast.err { border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }
.toast.warn { border-color: #fde68a; background: #fffbeb; color: #92400e; }

/* ---------------- 主体 ---------------- */
.qa-body { flex: 1; min-height: 0; display: flex; gap: 12px; }

/* 左栏 */
.qa-side {
  width: 348px; flex-shrink: 0; min-height: 0;
  display: flex; flex-direction: column; padding: 12px 12px 12px 14px;
}
.side-head { flex-shrink: 0; }
.side-title { font-size: 15px; margin: 0 0 2px; }
.side-desc { font-size: 12px; margin: 0 0 8px; }
.side-filters { flex-shrink: 0; display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-bottom: 8px; }
.side-filters .sel { max-width: none; width: 100%; }
.kw { grid-column: 1 / -1; font-size: 12.5px; padding: 6px 9px; width: 100%; }
.side-scroll { flex: 1; min-height: 0; overflow-y: auto; scrollbar-width: thin; padding-right: 4px; }
.side-scroll::-webkit-scrollbar { width: 8px; }
.side-scroll::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }
.side-hint { font-size: 12px; padding: 6px 0; line-height: 1.6; }

.item {
  width: 100%; display: flex; flex-direction: column; gap: 2px;
  padding: 8px 10px; margin-bottom: 6px;
  border: 1px solid var(--color-border); border-radius: var(--radius-md);
  background: var(--color-card); cursor: pointer; text-align: left;
  font-family: inherit; color: inherit; transition: all var(--transition-fast);
}
.item:hover { background: var(--color-muted); border-color: var(--color-secondary); }
.item.active { border-color: var(--color-secondary); background: var(--color-muted); box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.1); }
.it-top { display: flex; align-items: center; gap: 6px; }
.it-road { font-size: 13px; font-weight: 700; }
.it-stake { font-size: 11.5px; color: var(--color-muted-foreground); }
.it-mid { font-size: 12.5px; }
.it-bot { font-size: 11px; }
.lv { font-size: 11px; padding: 0 7px; margin-left: auto; }
.more-btn { width: 100%; margin: 4px 0 8px; }

/* 右栏 */
.qa-main { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; padding: 12px 16px; }
.ask-head {
  flex-shrink: 0; display: flex; align-items: flex-start; justify-content: space-between;
  gap: 10px; flex-wrap: wrap; padding-bottom: 8px; border-bottom: 1px solid var(--color-border);
}
.ah-title { font-size: 15px; margin: 0 0 3px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ah-sub { font-size: 11.5px; margin: 0; line-height: 1.5; }
.ask-scroll { flex: 1; min-height: 0; overflow-y: auto; scrollbar-width: thin; padding-right: 4px; }
.ask-scroll::-webkit-scrollbar { width: 8px; }
.ask-scroll::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }

.blk { margin-top: 12px; }
.blk-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 6px; }
.blk-title { font-size: 13.5px; margin: 0; }
.blk-tip { font-size: 11.5px; }

.echo {
  margin: 0;
  font-family: var(--font-mono);
  font-size: 12.5px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
  background: var(--color-muted);
  border: 1px solid var(--color-border);
  border-left: 3px solid var(--color-secondary);
  border-radius: var(--radius-md);
  padding: 10px 12px;
  color: var(--color-foreground);
}

.map-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }
.mg-cell {
  display: flex; flex-direction: column; gap: 1px;
  border: 1px solid var(--color-border); border-radius: var(--radius-sm);
  padding: 6px 9px; background: var(--color-card);
}
.mg-k { font-size: 11px; color: var(--color-muted-foreground); }
.mg-v { font-size: 12.5px; font-weight: 600; word-break: break-all; }

.qty-blk { border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 10px 12px; background: #f8fbff; }
.qty-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.qty-input { width: 150px; font-size: 13px; padding: 7px 10px; }
.seg-group { display: inline-flex; border: 1px solid var(--color-border); border-radius: var(--radius-md); overflow: hidden; background: var(--color-card); }
.seg-btn {
  border: none; background: transparent; padding: 7px 12px; font-size: 12.5px;
  cursor: pointer; color: var(--color-muted-foreground); font-family: inherit;
  border-right: 1px solid var(--color-border);
}
.seg-btn:last-child { border-right: none; }
.seg-btn:hover { background: var(--color-muted); }
.seg-btn.on { background: var(--color-primary); color: #fff; font-weight: 600; }
.seg-btn:disabled { opacity: 0.5; cursor: not-allowed; }

.warnbar {
  margin-top: 12px; padding: 10px 12px;
  border: 1px solid #fde68a; background: #fffbeb; color: #92400e;
  border-radius: var(--radius-md); font-size: 12.5px; line-height: 1.6;
}
.wb-title { display: block; font-size: 13px; margin-bottom: 4px; }
.wb-list { margin: 0; padding-left: 18px; }
.wb-list li { margin: 2px 0; }

.ans-blk { border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 10px 12px; }
.ans-tags { display: inline-flex; gap: 6px; align-items: center; }
.ans-body {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.75;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--color-foreground);
}
.ans-amt {
  background: #dcfce7;
  color: #166534;
  font-weight: 700;
  border-radius: 3px;
  padding: 0 2px;
}
.ans-quote { color: var(--color-muted-foreground); font-style: italic; }
.ans-price {
  margin-top: 10px; padding-top: 8px; border-top: 1px dashed var(--color-border);
  display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap;
}
.ap-k { font-size: 12px; color: var(--color-muted-foreground); }
.ap-v { font-family: var(--font-heading); font-size: 15px; font-weight: 700; color: var(--color-primary); }

.basis { margin: 0; padding-left: 18px; font-size: 12.5px; line-height: 1.7; }
.advice { font-size: 11px; margin: 14px 0 4px; line-height: 1.6; }

/* 加载 */
.asking { padding: 34px 20px; text-align: center; }
.typing { display: inline-flex; gap: 5px; margin-bottom: 10px; }
.typing span { width: 8px; height: 8px; border-radius: 50%; background: var(--color-secondary); animation: qa-bounce 1.2s infinite; }
.typing span:nth-child(2) { animation-delay: 0.15s; }
.typing span:nth-child(3) { animation-delay: 0.3s; }
@keyframes qa-bounce {
  0%, 60%, 100% { transform: translateY(0); opacity: 0.35; }
  30% { transform: translateY(-4px); opacity: 1; }
}
.asking-text { font-size: 13.5px; font-weight: 600; margin: 0 0 6px; }
.asking-hint { font-size: 12px; margin: 0; line-height: 1.6; }

.mini-btn {
  border: 1px solid var(--color-border); background: transparent;
  border-radius: 6px; font-size: 11.5px; padding: 3px 10px;
  cursor: pointer; color: var(--color-primary); font-family: inherit;
  transition: all var(--transition-fast); white-space: nowrap;
}
.mini-btn:hover { background: var(--color-muted); border-color: var(--color-secondary); }

/* 状态框 */
.state-box {
  padding: 30px 20px; text-align: center;
  border: 1px dashed var(--color-border); border-radius: var(--radius-lg);
  background: var(--color-card); font-size: 13px; line-height: 1.7;
}
.state-box.big { margin: auto; max-width: 620px; }
.state-box.mini { padding: 18px 14px; margin: 4px 0; }
.state-title { font-size: 15px; font-weight: 700; margin: 0 0 6px; font-family: var(--font-heading); }
.state-sub { font-size: 13px; margin: 0 0 12px; line-height: 1.7; }
.state-box.err { border-style: solid; border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }

/* 响应式 */
@media (max-width: 1180px) {
  .qa-body { flex-direction: column; overflow-y: auto; }
  .qa-side { width: 100%; max-height: 44vh; }
  .qa-main { min-height: 56vh; }
  .map-grid { grid-template-columns: 1fr 1fr; }
}
</style>
