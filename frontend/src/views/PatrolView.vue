<script setup>
/* ============================================================
   巡查数据 · 巡查看板（/patrol）
   - 数据来源：BVR 巡查库（后端 /api/v1/patrol/*、/api/v1/bvr/*）
   - 图表全部原生 SVG 自绘（不引任何图表库），含 hover 提示
   - 点图表条形 → 明细表联动筛选（把条形对应值填进筛选条件）
   - 布局遵循 docs/前端页面布局规范.md：根元素 flex:1 + padding:20px，
     整页不滚动，超高内容交给内部滚动区
   ============================================================ */
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { API_BASE as API } from '../apiBase'
import { bizT as t } from '../i18n/business'
const route = useRoute()
const router = useRouter()

/* ============================================================
   0. 通用：请求封装 / toast / 格式化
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
const num = (n, d = 2) => (n === null || n === undefined || n === '' ? '—' : Number(n).toFixed(d))
const shortTime = (t) => (t ? String(t).replace('T', ' ').slice(0, 16) : '—')
const shortDate = (t) => (t ? String(t).replace('T', ' ').slice(0, 10) : '—')

const LEVELS = [
  { k: 1, color: '#16a34a' },
  { k: 2, color: '#f59e0b' },
  { k: 3, color: '#dc2626' },
]
const UNKNOWN_LEVEL = { k: -1, color: '#94a3b8' }
/* 等级名走词条（切语言响应式生效）；键名与颜色保持纯数据 */
const LEVEL_KEYS = { 1: 'patrol.level1', 2: 'patrol.level2', 3: 'patrol.level3' }
const levelName = (k) => t(LEVEL_KEYS[Number(k)] || 'patrol.levelUnknown')
function levelMeta(k) {
  const hit = LEVELS.find((l) => l.k === Number(k)) || UNKNOWN_LEVEL
  return { k: hit.k, color: hit.color, name: levelName(hit.k) }
}
const CAT_COLORS = ['#1e40af', '#3b82f6', '#16a34a', '#f59e0b', '#94a3b8', '#8b5cf6', '#0ea5e9']
/* 价格来源 code 是后端数据，展示文案走词条 */
const PRICE_SOURCE_KEYS = {
  tenant_case: 'patrol.priceTenantCase',
  tenant: 'patrol.priceTenantContract',
  public: 'patrol.pricePublic',
}
const priceSourceLabel = (s) => (PRICE_SOURCE_KEYS[s] ? t(PRICE_SOURCE_KEYS[s]) : (s ? String(s) : '—'))

/* ============================================================
   1. 租户选择（默认 hneg，跨页记住）
   ============================================================ */
const DEFAULT_TENANT = 'hneg'
const TENANT_KEY = 'patrol.tenant'
function readSavedTenant() {
  try { return localStorage.getItem(TENANT_KEY) || '' } catch { return '' }
}
function saveTenant(code) {
  try { localStorage.setItem(TENANT_KEY, code) } catch { /* 隐私模式忽略 */ }
}

const tenants = ref([])
const tenantsError = ref('')
const tenantCode = ref(String(route.query.tenant || readSavedTenant() || DEFAULT_TENANT))
const tenantName = computed(() => {
  const t = tenants.value.find((x) => x.code === tenantCode.value)
  return t ? t.name : tenantCode.value
})

async function loadTenants() {
  try {
    const list = await req('/auth/tenants')
    tenants.value = Array.isArray(list) ? list : []
    tenantsError.value = ''
    if (!tenants.value.some((t) => t.code === tenantCode.value)) {
      tenantCode.value = tenants.value.some((t) => t.code === DEFAULT_TENANT)
        ? DEFAULT_TENANT
        : (tenants.value[0] ? tenants.value[0].code : DEFAULT_TENANT)
    }
  } catch (e) {
    tenantsError.value = e.message
  }
}

function onTenantChange() {
  saveTenant(tenantCode.value)
  router.replace({ path: route.path, query: { ...route.query, tenant: tenantCode.value } })
}

/* 子导航（三页一致）—— 名称走词条 */
const subNav = [
  { key: 'patrol.navBoard', path: '/patrol' },
  { key: 'patrol.navMap', path: '/patrol/map' },
  { key: 'patrol.navAsk', path: '/patrol/ask' },
]
const navQuery = computed(() => (tenantCode.value ? { tenant: tenantCode.value } : {}))
const subNavTo = (p) => ({ path: p, query: navQuery.value })

/* ============================================================
   2. 看板数据
   ============================================================ */
const loading = ref(false)
const error = ref('')
const overview = ref(null)
const daily = ref([])
const pothole = ref([])
const categories = ref([])
const coverage = ref(null)
const disposeDict = ref([])

const riskTotal = computed(() => Number((overview.value || {}).risk_total || 0))
const hasData = computed(() => riskTotal.value > 0)
const checkTask = computed(() => Number((overview.value || {}).check_task || 0))
const potholeInfo = computed(() => (overview.value || {}).pothole || { count: 0, area: 0, repaired_area: 0, pending_area: 0 })
const timeRange = computed(() => (overview.value || {}).time_range || { from: '', to: '' })
const timeRangeText = computed(() => {
  const r = timeRange.value
  if (!r.from && !r.to) return t('patrol.timeNoData')
  return `${shortDate(r.from)} ~ ${shortDate(r.to)}`
})
const potholeAmount = computed(() =>
  pothole.value.reduce((s, it) => s + Number(it.amount || 0), 0),
)
const potholeUnitPrice = computed(() => {
  const hit = pothole.value.find((it) => it.unit_price)
  return hit ? { price: hit.unit_price, unit: hit.unit || 'm²', source: hit.price_source } : null
})
const unknownDispose = computed(() => {
  const hit = ((overview.value || {}).by_dispose || []).find((d) => d.k === '未标注')
  return hit ? Number(hit.n || 0) : 0
})

async function loadDashboard() {
  loading.value = true
  error.value = ''
  try {
    const tc = tenantCode.value
    const [ov, dy, ph, cat, cov, dic] = await Promise.all([
      req(`/patrol/overview?${qs({ tenant_code: tc })}`),
      req(`/patrol/daily?${qs({ tenant_code: tc, days: 60 })}`),
      req(`/patrol/pothole?${qs({ tenant_code: tc })}`),
      req(`/patrol/categories?${qs({ tenant_code: tc })}`),
      req(`/patrol/type-map/coverage?${qs({ tenant_code: tc })}`),
      req(`/bvr/dict?${qs({ dict_type: 'dispose_type' })}`),
    ])
    overview.value = ov
    daily.value = (dy && dy.items) || []
    pothole.value = (ph && ph.items) || []
    categories.value = (cat && cat.items) || []
    coverage.value = cov
    disposeDict.value = (dic && dic.items) || []
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function refreshAll() {
  await Promise.all([loadTenants(), loadDashboard(), loadPoints()])
  if (!error.value) showToast(t('patrol.toastRefreshed'))
}

/* ============================================================
   3. 图表几何（原生 SVG，1:1 像素，文字不缩放）
   ============================================================ */
const scrollEl = ref(null)
const innerEl = ref(null)
const innerW = ref(760)
let ro = null

onMounted(() => {
  if (typeof ResizeObserver !== 'undefined' && innerEl.value) {
    ro = new ResizeObserver(() => {
      if (innerEl.value) innerW.value = Math.max(320, innerEl.value.clientWidth)
    })
    ro.observe(innerEl.value)
    innerW.value = Math.max(320, innerEl.value.clientWidth)
  }
})
onBeforeUnmount(() => { if (ro) ro.disconnect() })

const CHART_GAP = 12
const CARD_PAD = 34 // 卡片左右内边距 + 边框
const chartCols = computed(() => (innerW.value >= 980 ? 2 : 1))
const chartW = computed(() =>
  Math.max(300, Math.floor((innerW.value - (chartCols.value - 1) * CHART_GAP) / chartCols.value - CARD_PAD)),
)
const fullW = computed(() => Math.max(320, innerW.value - CARD_PAD))

/* ---- 横向条形图几何 ---- */
const BAR = { label: 108, value: 62, rowH: 26, barH: 15, padTop: 30, padBottom: 6 }
function barGeom(items, W) {
  const plot = Math.max(60, W - BAR.label - BAR.value)
  const max = Math.max(1, ...items.map((d) => Number(d.n || 0)))
  const rows = items.map((d, i) => {
    const len = Math.max(1.5, (Number(d.n || 0) / max) * plot)
    return {
      ...d,
      i,
      len,
      x: BAR.label,
      y: BAR.padTop + i * BAR.rowH,
      rowTop: BAR.padTop + i * BAR.rowH - 6,
    }
  })
  return { rows, plot, height: BAR.padTop + items.length * BAR.rowH + BAR.padBottom }
}

const roadChart = computed(() => barGeom(((overview.value || {}).by_road || []).slice(0, 10), chartW.value))
const typeChart = computed(() => {
  const all = (overview.value || {}).by_type || []
  const top = all.slice(0, 10)
  const dup = {}
  all.forEach((t) => { dup[t.name] = (dup[t.name] || 0) + 1 })
  return barGeom(
    top.map((t) => ({ ...t, label: dup[t.name] > 1 ? `${t.name} · ${String(t.k).slice(-4)}` : t.name })),
    chartW.value,
  )
})

/* ---- 堆叠条几何 ---- */
function stackGeom(items, W) {
  const total = items.reduce((s, d) => s + Number(d.n || 0), 0)
  let x = 0
  const segs = items
    .filter((d) => Number(d.n || 0) > 0)
    .map((d) => {
      const w = total ? (Number(d.n) / total) * W : 0
      const seg = { ...d, x, w, pct: total ? (Number(d.n) / total) * 100 : 0 }
      x += w
      return seg
    })
  return { segs, total }
}

const levelSegs = computed(() => {
  const src = ((overview.value || {}).by_level || []).filter((d) => Number(d.n || 0) > 0)
  const order = [1, 2, 3, -1]
  const items = src
    .slice()
    .sort((a, b) => order.indexOf(Number(a.k)) - order.indexOf(Number(b.k)))
    .map((d) => {
      const m = levelMeta(d.k)
      return { key: String(d.k), label: m.name, n: Number(d.n), color: m.color, level: Number(d.k) }
    })
  return stackGeom(items, fullW.value)
})

const categorySegs = computed(() => {
  const keep = ['路面病害', '交安设施', '路面污染', '城市事件']
  const named = []
  let other = 0
  const src = categories.value || []
  src.forEach((d) => {
    if (keep.includes(d.category)) named.push({ key: d.category, label: d.category, n: Number(d.n || 0), types: d.types })
    else other += Number(d.n || 0)
  })
  const items = keep
    .filter((k) => named.some((x) => x.key === k))
    .map((k) => named.find((x) => x.key === k))
  if (other > 0) items.push({ key: '其他', label: t('patrol.otherLabel'), n: other })
  return stackGeom(items.map((it, i) => ({ ...it, color: CAT_COLORS[i % CAT_COLORS.length] })), fullW.value)
})

const disposeSegs = computed(() => {
  const dictName = (code) => {
    const hit = disposeDict.value.find((d) => String(d.code) === String(code))
    return hit ? hit.name : t('patrol.disposeCode', { code })
  }
  const items = ((overview.value || {}).by_dispose || [])
    .filter((d) => Number(d.n || 0) > 0)
    .map((d, i) => {
      const isNull = d.k === '未标注' // 空处置值：后端原值，仅用于判定，不翻译
      return {
        key: String(d.k),
        label: isNull ? t('patrol.unlabeled') : dictName(d.k),
        n: Number(d.n),
        color: isNull ? '#cbd5e1' : CAT_COLORS[i % CAT_COLORS.length],
        filter: isNull ? '' : String(d.k),
      }
    })
  return stackGeom(items, fullW.value)
})

/* ---- 日趋势折线 ---- */
function parseDay(s) {
  const [y, m, d] = String(s).slice(0, 10).split('-').map(Number)
  return new Date(y, m - 1, d)
}
function fmtDay(dt) {
  const p = (n) => String(n).padStart(2, '0')
  return `${dt.getFullYear()}-${p(dt.getMonth() + 1)}-${p(dt.getDate())}`
}
const LINE = { padTop: 34, padBottom: 24, padLeft: 44, padRight: 16, height: 210 }
const dailySeries = computed(() => {
  const items = daily.value || []
  if (!items.length) return { points: [], mean: 0, max: 0, height: LINE.height, anomalies: 0 }
  const map = new Map(items.map((it) => [String(it.risk_date).slice(0, 10), Number(it.n || 0)]))
  const start = parseDay(items[0].risk_date)
  const end = parseDay(items[items.length - 1].risk_date)
  const list = []
  for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
    const key = fmtDay(d)
    list.push({ date: key, n: map.has(key) ? map.get(key) : 0, hasRow: map.has(key) })
  }
  const W = chartW.value
  const vals = list.map((p) => p.n)
  const max = Math.max(1, ...vals)
  const mean = vals.reduce((s, v) => s + v, 0) / (vals.length || 1)
  const innerW = Math.max(40, W - LINE.padLeft - LINE.padRight)
  const innerH = LINE.height - LINE.padTop - LINE.padBottom
  const step = list.length > 1 ? innerW / (list.length - 1) : 0
  const points = list.map((p, i) => {
    const x = LINE.padLeft + i * step
    const y = LINE.padTop + (1 - p.n / max) * innerH
    return { ...p, i, x, y, anomaly: p.n > 0 && p.n > mean * 2, missing: !p.hasRow }
  })
  return { points, mean, max, height: LINE.height, anomalies: points.filter((p) => p.anomaly).length }
})
const linePath = computed(() => dailySeries.value.points.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' '))
const lineArea = computed(() => {
  const pts = dailySeries.value.points
  if (!pts.length) return ''
  const base = LINE.height - LINE.padBottom
  return `M${pts[0].x.toFixed(1)},${base} ` + pts.map((p) => `L${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ') +
    ` L${pts[pts.length - 1].x.toFixed(1)},${base} Z`
})
const avgDaily = computed(() => (dailySeries.value.mean ? Math.round(dailySeries.value.mean) : 0))
const xTicks = computed(() => {
  const pts = dailySeries.value.points
  if (!pts.length) return []
  const n = 6
  const out = []
  for (let i = 0; i < n; i++) {
    const idx = Math.round((i * (pts.length - 1)) / (n - 1))
    const p = pts[idx]
    if (p && !out.some((o) => o.i === p.i)) out.push(p)
  }
  return out
})
const yTicks = computed(() => {
  const max = dailySeries.value.max
  const innerH = LINE.height - LINE.padTop - LINE.padBottom
  const n = 4
  const out = []
  for (let i = 0; i <= n; i++) {
    const v = Math.round((max * i) / n)
    out.push({ v, y: LINE.padTop + (1 - i / n) * innerH })
  }
  return out
})

/* ---- hover 状态（各图表独立） ---- */
const hovRoad = ref(null)
const hovType = ref(null)
const hovLine = ref(null)
const hovLevel = ref(null)
const hovDispose = ref(null)
const hovCat = ref(null)

/* 堆叠条 hover 文案（用固定提示条展示，避免与图例重叠） */
const levelTipText = computed(() => {
  const s = levelSegs.value.segs.find((x) => x.key === hovLevel.value)
  return s ? t('patrol.levelTip', { label: s.label, n: int(s.n), pct: s.pct.toFixed(1) }) : ''
})
const disposeTipText = computed(() => {
  const s = disposeSegs.value.segs.find((x) => x.key === hovDispose.value)
  if (!s) return ''
  const key = s.filter ? 'patrol.disposeTip' : 'patrol.disposeTipNoFilter'
  return t(key, { label: s.label, n: int(s.n), pct: s.pct.toFixed(1) })
})
const catTipText = computed(() => {
  const s = categorySegs.value.segs.find((x) => x.key === hovCat.value)
  if (!s) return ''
  const key = s.types ? 'patrol.catTipTypes' : 'patrol.catTip'
  return t(key, { label: s.label, n: int(s.n), pct: s.pct.toFixed(1), types: s.types })
})

const roadTip = computed(() => {
  const hit = roadChart.value.rows.find((r) => r.i === hovRoad.value)
  if (!hit) return null
  const pct = riskTotal.value ? ((Number(hit.n) / riskTotal.value) * 100).toFixed(1) : '0.0'
  return { x: Math.min(Math.max(hit.x + hit.len, 78), chartW.value - 78), y: hit.rowTop, text: t('patrol.shareTip', { label: hit.k, n: int(hit.n), pct }) }
})
const typeTip = computed(() => {
  const hit = typeChart.value.rows.find((r) => r.i === hovType.value)
  if (!hit) return null
  const pct = riskTotal.value ? ((Number(hit.n) / riskTotal.value) * 100).toFixed(1) : '0.0'
  return { x: Math.min(Math.max(hit.x + hit.len, 90), chartW.value - 90), y: hit.rowTop, text: t('patrol.shareTip', { label: hit.name, n: int(hit.n), pct }) }
})
const lineTip = computed(() => {
  const pts = dailySeries.value.points
  const hit = pts[hovLine.value]
  if (!hit) return null
  const W = chartW.value
  return {
    x: Math.min(Math.max(hit.x, 80), W - 80),
    y: Math.max(hit.y - 10, 12),
    text: t(hit.anomaly ? 'patrol.lineTipAnomaly' : 'patrol.lineTip', { date: hit.date, n: int(hit.n) }),
  }
})
function onLineMove(e) {
  const pts = dailySeries.value.points
  if (!pts.length) return
  const rect = e.currentTarget.getBoundingClientRect()
  const offset = e.clientX - rect.left // 相对绘图区左边界
  const innerWpx = Math.max(40, chartW.value - LINE.padLeft - LINE.padRight)
  const step = pts.length > 1 ? innerWpx / (pts.length - 1) : 1
  const idx = Math.round(offset / step)
  hovLine.value = Math.min(Math.max(idx, 0), pts.length - 1)
}

/* ============================================================
   4. 明细表（筛选 + 分页）
   ============================================================ */
const PAGE_SIZE = 20
const filters = ref({ road: '', level: '', riskType: '', dispose: '', keyword: '' })
const keywordInput = ref('')
const page = ref(0)
const points = ref([])
const pointsTotal = ref(0)
const pointsLoading = ref(false)
const pointsError = ref('')
const detailEl = ref(null)

const roadOptions = computed(() => ((overview.value || {}).by_road || []))
const typeOptions = computed(() => ((overview.value || {}).by_type || []))
const levelOptions = computed(() => {
  const src = ((overview.value || {}).by_level || []).map((d) => Number(d.k))
  const items = LEVELS.filter((l) => src.includes(l.k)).concat(src.includes(-1) ? [UNKNOWN_LEVEL] : [])
  return items.map((l) => ({ k: l.k, name: levelMeta(l.k).name }))
})
const disposeOptions = computed(() =>
  (disposeDict.value || []).map((d) => ({ code: String(d.code), name: d.name })),
)
const filterChips = computed(() => {
  const f = filters.value
  const out = []
  if (f.road) out.push({ k: 'road', text: t('patrol.filterChipRoad', { v: f.road }) })
  if (f.level) out.push({ k: 'level', text: t('patrol.filterChipLevel', { v: levelMeta(f.level).name }) })
  if (f.riskType) {
    const hit = typeOptions.value.find((x) => String(x.k) === String(f.riskType))
    out.push({ k: 'riskType', text: t('patrol.filterChipType', { v: hit ? hit.name : f.riskType }) })
  }
  if (f.dispose) {
    const d = disposeOptions.value.find((x) => x.code === f.dispose)
    out.push({ k: 'dispose', text: t('patrol.filterChipDispose', { v: d ? d.name : f.dispose }) })
  }
  if (f.keyword) out.push({ k: 'keyword', text: t('patrol.filterChipKeyword', { v: f.keyword }) })
  return out
})
const pageCount = computed(() => Math.max(1, Math.ceil(pointsTotal.value / PAGE_SIZE)))
const rangeText = computed(() => {
  if (!pointsTotal.value) return t('patrol.zeroItems')
  const from = page.value * PAGE_SIZE + 1
  const to = Math.min(pointsTotal.value, (page.value + 1) * PAGE_SIZE)
  return t('patrol.rangeText', { from, to, total: int(pointsTotal.value) })
})

async function loadPoints() {
  pointsLoading.value = true
  pointsError.value = ''
  try {
    const f = filters.value
    const data = await req(`/patrol/risk-points?${qs({
      tenant_code: tenantCode.value,
      road: f.road,
      level: f.level,
      risk_type: f.riskType,
      dispose: f.dispose,
      keyword: f.keyword,
      limit: PAGE_SIZE,
      offset: page.value * PAGE_SIZE,
    })}`)
    points.value = (data && data.points) || []
    pointsTotal.value = Number((data && data.total) || 0)
    if (points.value.length === 0 && page.value > 0) {
      page.value = Math.max(0, pageCount.value - 1)
      return loadPoints()
    }
  } catch (e) {
    pointsError.value = e.message
  } finally {
    pointsLoading.value = false
  }
}

let kwTimer = null
watch(keywordInput, (v) => {
  if (kwTimer) clearTimeout(kwTimer)
  kwTimer = setTimeout(() => {
    filters.value.keyword = v.trim()
  }, 300)
})
watch(filters, () => {
  if (page.value !== 0) page.value = 0
  else loadPoints()
}, { deep: true })
watch(page, () => loadPoints())

function applyFilter(k, v, label) {
  const cur = filters.value[k]
  filters.value[k] = String(cur) === String(v) ? '' : v
  if (filters.value[k]) showToast(t('patrol.toastFiltered', { label }))
}
function clearFilter(k) {
  filters.value[k] = ''
  if (k === 'keyword') keywordInput.value = ''
}
function clearFilters() {
  filters.value = { road: '', level: '', riskType: '', dispose: '', keyword: '' }
  keywordInput.value = ''
  showToast(t('patrol.toastCleared'))
}
function pickLevel(seg) {
  applyFilter('level', String(seg.level), t('patrol.filterChipLevel', { v: seg.label }))
}
function pickDispose(seg) {
  if (!seg.filter) {
    showToast(t('patrol.toastUnlabeledNoFilter'), 'warn')
    return
  }
  applyFilter('dispose', seg.filter, t('patrol.filterChipDispose', { v: seg.label }))
}
function focusDetail() {
  if (detailEl.value && detailEl.value.scrollIntoView) {
    detailEl.value.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
}
function askPoint(p) {
  router.push({ path: '/patrol/ask', query: { risk_id: p.risk_id, tenant: tenantCode.value } })
}

/* ============================================================
   5. 生命周期
   ============================================================ */
watch(tenantCode, () => {
  page.value = 0
  filters.value = { road: '', level: '', riskType: '', dispose: '', keyword: '' }
  keywordInput.value = ''
  loadDashboard()
})

onMounted(async () => {
  await loadTenants()
  await Promise.all([loadDashboard(), loadPoints()])
})
onBeforeUnmount(() => {
  if (ro) ro.disconnect()
  if (toastTimer) clearTimeout(toastTimer)
  if (kwTimer) clearTimeout(kwTimer)
})
</script>

<template>
  <div class="pv-page">
    <!-- ==================== 顶部：子导航 + 租户 + 来源徽标 + 刷新 ==================== -->
    <header class="pv-head card">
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
        <label class="tenant-pick">
          <span class="tp-label">{{ t('patrol.tenant') }}</span>
          <select v-model="tenantCode" class="input sel" :aria-label="t('patrol.tenantSelectAria')" @change="onTenantChange">
            <option v-if="!tenants.length" :value="tenantCode">{{ tenantName }}</option>
            <option v-for="tn in tenants" :key="tn.code" :value="tn.code">{{ tn.name }}（{{ tn.code }}）</option>
          </select>
        </label>
        <span class="badge badge-src">{{ t('patrol.sourceBadge') }}</span>
        <span class="range mono" :title="t('patrol.timeRangeTitle', { from: timeRange.from, to: timeRange.to })">
          {{ t('patrol.timeRange', { range: timeRangeText }) }}
        </span>
        <button class="btn btn-secondary btn-sm" :disabled="loading" @click="refreshAll">
          {{ loading ? t('patrol.refreshing') : t('patrol.refresh') }}
        </button>
      </div>
    </header>

    <div v-if="tenantsError" class="banner warn" role="alert">
      {{ t('patrol.tenantError', { msg: tenantsError, tenant: tenantCode }) }}
    </div>

    <!-- toast -->
    <div v-if="toast" class="toast" :class="toast.type" role="status" aria-live="polite">{{ toast.text }}</div>

    <!-- ==================== 指标卡 ==================== -->
    <section class="metrics" :aria-label="t('patrol.metricsAria')">
      <div class="metric card">
        <div class="m-label">{{ t('patrol.metricTotal') }}</div>
        <div class="m-value">{{ int(riskTotal) }}</div>
        <div class="m-sub muted">
          <template v-if="coverage">{{ t('patrol.coverage', { pct: coverage.coverage, named: int(coverage.named), total: int(coverage.total) }) }}</template>
          <template v-else>—</template>
        </div>
        <div v-if="unknownDispose" class="m-sub muted">{{ t('patrol.unlabeledDisposeCount', { n: int(unknownDispose) }) }}</div>
      </div>
      <div class="metric card">
        <div class="m-label">{{ t('patrol.metricPendingArea') }}</div>
        <div class="m-value">{{ num(potholeInfo.pending_area) }}<span class="m-unit">㎡</span></div>
        <div class="m-sub muted">{{ t('patrol.potholeSummary', { n: int(potholeInfo.count), area: num(potholeInfo.repaired_area) }) }}</div>
      </div>
      <div class="metric card">
        <div class="m-label">{{ t('patrol.metricCost') }}</div>
        <div class="m-value">{{ int(Math.round(potholeAmount)) }}<span class="m-unit">{{ t('patrol.yuan') }}</span></div>
        <div class="m-sub muted">
          <template v-if="potholeUnitPrice">
            {{ t('patrol.unitPriceLine', { price: potholeUnitPrice.price, unit: potholeUnitPrice.unit, source: priceSourceLabel(potholeUnitPrice.source) }) }}
          </template>
          <template v-else>{{ t('patrol.noUnitPrice') }}</template>
        </div>
      </div>
      <div class="metric card">
        <div class="m-label">{{ t('patrol.metricTask') }}</div>
        <div class="m-value">{{ int(checkTask) }}</div>
        <div class="m-sub muted">{{ t('patrol.dailyAvg', { n: int(avgDaily) }) }}</div>
      </div>
    </section>

    <!-- ==================== 内部滚动区 ==================== -->
    <div ref="scrollEl" class="pv-scroll">
      <div ref="innerEl" class="pv-inner">
        <!-- 加载态 -->
        <div v-if="loading && !overview" class="card skel-card">
          <div class="skeleton">
            <div v-for="i in 8" :key="i" class="skel-row" :style="{ width: `${58 + (i % 4) * 10}%` }"></div>
          </div>
        </div>

        <!-- 错误态（可重试） -->
        <div v-else-if="error" class="state-box err" role="alert">
          <p class="state-title">{{ t('patrol.dashboardError') }}</p>
          <p class="state-sub">{{ error }}</p>
          <button class="btn btn-primary btn-sm" :disabled="loading" @click="refreshAll">
            {{ loading ? t('patrol.retrying') : t('patrol.retry') }}
          </button>
        </div>

        <!-- 空态 -->
        <div v-else-if="!hasData" class="state-box">
          <p class="state-title">{{ t('patrol.emptyTitle') }}</p>
          <p class="state-sub">
            {{ t('patrol.emptyBody', { tenant: tenantCode, name: tenantName }) }}<br />
            {{ t('patrol.emptySwitch') }} <router-link :to="{ path: '/patrol/ask', query: navQuery }">{{ t('patrol.navAsk') }}</router-link> {{ t('patrol.emptyDiagnoseAfter') }}
          </p>
          <button class="btn btn-secondary btn-sm" :disabled="loading" @click="refreshAll">
            {{ loading ? t('patrol.refreshing') : t('patrol.reload') }}
          </button>
        </div>

        <template v-else>
          <!-- ---------- 图表区 ---------- -->
          <section class="charts" :style="{ gridTemplateColumns: `repeat(${chartCols}, minmax(0, 1fr))` }">
            <!-- ① 按路段 TOP10 -->
            <div class="card chart-card">
              <div class="chart-head">
                <h3 class="chart-title">{{ t('patrol.chartRoadTop10') }}</h3>
                <span class="chart-hint muted">{{ t('patrol.clickBarHint') }}</span>
              </div>
              <div class="chart-wrap" :style="{ height: roadChart.height + 'px' }" @mouseleave="hovRoad = null">
                <svg class="chart" :width="chartW" :height="roadChart.height" role="img" :aria-label="t('patrol.roadBarAria')">
                  <g v-for="r in roadChart.rows" :key="r.k" @mouseenter="hovRoad = r.i" @click="applyFilter('road', r.k, t('patrol.filterChipRoad', { v: r.k })); focusDetail()">
                    <rect :x="0" :y="r.y - 4" :width="chartW" :height="BAR.rowH" fill="transparent" />
                    <rect x="0" :y="r.y - 4" :width="chartW" :height="BAR.rowH" :fill="hovRoad === r.i ? 'rgba(30,64,175,0.06)' : 'transparent'" />
                    <text class="lb" x="0" :y="r.y + 11">{{ r.k }}</text>
                    <rect class="bar-bg" :x="BAR.label" :y="r.y" :width="roadChart.plot" :height="BAR.barH" rx="3" />
                    <rect
                      :x="BAR.label" :y="r.y" :width="r.len" :height="BAR.barH" rx="3"
                      :fill="hovRoad === r.i ? '#1e40af' : '#3b82f6'" class="bar-fg"
                    />
                    <text class="vl" :x="BAR.label + r.len + 6" :y="r.y + 12">{{ int(r.n) }}</text>
                  </g>
                </svg>
                <div v-if="roadTip" class="tt" :style="{ left: roadTip.x + 'px', top: roadTip.y + 'px' }">{{ roadTip.text }}</div>
              </div>
            </div>

            <!-- ② 按病种 TOP10 -->
            <div class="card chart-card">
              <div class="chart-head">
                <h3 class="chart-title">{{ t('patrol.chartTypeTop10') }}</h3>
                <span class="chart-hint muted">{{ t('patrol.clickBarHint') }}</span>
              </div>
              <div class="chart-wrap" :style="{ height: typeChart.height + 'px' }" @mouseleave="hovType = null">
                <svg class="chart" :width="chartW" :height="typeChart.height" role="img" :aria-label="t('patrol.typeBarAria')">
                  <g v-for="r in typeChart.rows" :key="r.k" @mouseenter="hovType = r.i" @click="applyFilter('riskType', r.k, t('patrol.filterChipType', { v: r.label })); focusDetail()">
                    <rect x="0" :y="r.y - 4" :width="chartW" :height="BAR.rowH" fill="transparent" />
                    <rect x="0" :y="r.y - 4" :width="chartW" :height="BAR.rowH" :fill="hovType === r.i ? 'rgba(30,64,175,0.06)' : 'transparent'" />
                    <text class="lb" x="0" :y="r.y + 11">{{ r.label }}</text>
                    <rect class="bar-bg" :x="BAR.label" :y="r.y" :width="typeChart.plot" :height="BAR.barH" rx="3" />
                    <rect
                      :x="BAR.label" :y="r.y" :width="r.len" :height="BAR.barH" rx="3"
                      :fill="hovType === r.i ? '#15803d' : '#22c55e'" class="bar-fg"
                    />
                    <text class="vl" :x="BAR.label + r.len + 6" :y="r.y + 12">{{ int(r.n) }}</text>
                  </g>
                </svg>
                <div v-if="typeTip" class="tt" :style="{ left: typeTip.x + 'px', top: typeTip.y + 'px' }">{{ typeTip.text }}</div>
              </div>
            </div>

            <!-- ③ 按等级堆叠条 -->
            <div class="card chart-card">
              <div class="chart-head">
                <h3 class="chart-title">{{ t('patrol.chartByLevel') }}</h3>
                <span class="chart-hint muted">{{ t('patrol.clickSegHint') }}</span>
              </div>
              <div class="stack-wrap">
                <div class="tipbar" :class="{ on: !!levelTipText }">{{ levelTipText || t('patrol.levelTipHint') }}</div>
                <svg class="chart" :width="fullW" height="34" role="img" :aria-label="t('patrol.levelStackAria')">
                  <g v-for="s in levelSegs.segs" :key="s.key" @mouseenter="hovLevel = s.key" @mouseleave="hovLevel = null" @click="pickLevel(s); focusDetail()">
                    <rect :x="s.x" y="4" :width="s.w" height="24" :fill="s.color" :opacity="hovLevel && hovLevel !== s.key ? 0.45 : 1" class="seg-click" />
                  </g>
                </svg>
                <ul class="legend">
                  <li v-for="s in levelSegs.segs" :key="s.key" @mouseenter="hovLevel = s.key" @mouseleave="hovLevel = null">
                    <span class="dot" :style="{ background: s.color }"></span>
                    <span class="lg-name">{{ s.label }}</span>
                    <span class="lg-num mono">{{ int(s.n) }}</span>
                    <span class="lg-pct muted">{{ s.pct.toFixed(1) }}%</span>
                  </li>
                </ul>
              </div>
            </div>

            <!-- ④ 按日趋势折线 -->
            <div class="card chart-card">
              <div class="chart-head">
                <h3 class="chart-title">{{ t('patrol.chartDailyTrend') }}</h3>
                <span class="chart-hint muted">
                  {{ t('patrol.dailyAvgHint', { n: int(dailySeries.mean) }) }}
                  <template v-if="dailySeries.anomalies"><strong class="danger">{{ t('patrol.anomalyDays', { n: dailySeries.anomalies }) }}</strong></template>
                </span>
              </div>
              <div class="chart-wrap" :style="{ height: dailySeries.height + 'px' }" @mouseleave="hovLine = null">
                <svg class="chart" :width="chartW" :height="dailySeries.height" role="img" :aria-label="t('patrol.dailyLineAria')">
                  <g>
                    <line v-for="(t, gi) in yTicks" :key="'g' + gi" :x1="LINE.padLeft" :x2="chartW - LINE.padRight" :y1="t.y" :y2="t.y" class="grid" />
                    <text v-for="(t, yi) in yTicks" :key="'y' + yi" class="ax" :x="LINE.padLeft - 6" :y="t.y + 4" text-anchor="end">{{ t.v }}</text>
                  </g>
                  <path :d="lineArea" class="area" />
                  <path :d="linePath" class="line" />
                  <g v-for="t in xTicks" :key="'x' + t.date">
                    <text class="ax" :x="t.x" :y="dailySeries.height - 8" text-anchor="middle">{{ t.date.slice(5) }}</text>
                  </g>
                  <circle
                    v-for="p in dailySeries.points" :key="'a' + p.date"
                    v-show="p.anomaly" :cx="p.x" :cy="p.y" r="3.2" class="anomaly"
                  />
                  <line v-if="hovLine !== null && dailySeries.points[hovLine]" :x1="dailySeries.points[hovLine].x" :x2="dailySeries.points[hovLine].x"
                        :y1="LINE.padTop - 8" :y2="dailySeries.height - LINE.padBottom" class="guide" />
                  <circle v-if="hovLine !== null && dailySeries.points[hovLine]" :cx="dailySeries.points[hovLine].x" :cy="dailySeries.points[hovLine].y" r="4" class="hicircle" />
                  <rect
                    :x="LINE.padLeft" :y="0" :width="Math.max(10, chartW - LINE.padLeft - LINE.padRight)"
                    :height="dailySeries.height" fill="transparent" @mousemove="onLineMove"
                  />
                </svg>
                <div v-if="lineTip" class="tt" :style="{ left: lineTip.x + 'px', top: lineTip.y + 'px' }">{{ lineTip.text }}</div>
              </div>
            </div>
          </section>

          <!-- ---------- 结构构成（类别 / 处置） ---------- -->
          <section class="card stack-card">
            <div class="chart-head">
              <h3 class="chart-title">{{ t('patrol.structure') }}</h3>
              <span class="chart-hint muted">{{ t('patrol.structureHint') }}</span>
            </div>

            <div class="stack-block">
              <div class="stack-label">{{ t('patrol.byCategory') }}</div>
              <div class="tipbar" :class="{ on: !!catTipText }">{{ catTipText || t('patrol.categoryTipHint') }}</div>
              <svg class="chart" :width="fullW" height="26" role="img" :aria-label="t('patrol.categoryStackAria')">
                <g v-for="s in categorySegs.segs" :key="s.key" @mouseenter="hovCat = s.key" @mouseleave="hovCat = null">
                  <rect :x="s.x" y="2" :width="s.w" height="22" :fill="s.color" :opacity="hovCat && hovCat !== s.key ? 0.45 : 1" class="seg" />
                </g>
              </svg>
              <ul class="legend">
                <li v-for="s in categorySegs.segs" :key="s.key" @mouseenter="hovCat = s.key" @mouseleave="hovCat = null">
                  <span class="dot" :style="{ background: s.color }"></span>
                  <span class="lg-name">{{ s.label }}</span>
                  <span class="lg-num mono">{{ int(s.n) }}</span>
                  <span class="lg-pct muted">{{ s.pct.toFixed(1) }}%</span>
                  <span v-if="s.types" class="lg-pct muted">{{ t('patrol.typesCount', { n: s.types }) }}</span>
                </li>
              </ul>
            </div>

            <div class="stack-block">
              <div class="stack-label">{{ t('patrol.byDispose') }}</div>
              <div class="tipbar" :class="{ on: !!disposeTipText }">{{ disposeTipText || t('patrol.disposeTipHint') }}</div>
              <svg class="chart" :width="fullW" height="26" role="img" :aria-label="t('patrol.disposeStackAria')">
                <g v-for="s in disposeSegs.segs" :key="s.key" @mouseenter="hovDispose = s.key" @mouseleave="hovDispose = null" @click="pickDispose(s); focusDetail()">
                  <rect :x="s.x" y="2" :width="s.w" height="22" :fill="s.color" :opacity="hovDispose && hovDispose !== s.key ? 0.45 : 1" class="seg-click" />
                </g>
              </svg>
              <ul class="legend">
                <li v-for="s in disposeSegs.segs" :key="s.key" @mouseenter="hovDispose = s.key" @mouseleave="hovDispose = null">
                  <span class="dot" :style="{ background: s.color }"></span>
                  <span class="lg-name">{{ s.label }}</span>
                  <span class="lg-num mono">{{ int(s.n) }}</span>
                  <span class="lg-pct muted">{{ s.pct.toFixed(1) }}%</span>
                </li>
              </ul>
            </div>
          </section>

          <!-- ---------- 坑槽待修造价表 ---------- -->
          <section class="card tbl-card">
            <div class="chart-head">
              <h3 class="chart-title">{{ t('patrol.potholeTitle') }}</h3>
              <span class="chart-hint muted">
                {{ t('patrol.potholeTotal', { area: num(potholeInfo.pending_area), amount: num(potholeAmount) }) }}
              </span>
            </div>
            <div v-if="!pothole.length" class="state-box mini">
              {{ t('patrol.potholeEmpty') }}
            </div>
            <div v-else class="table-wrap">
              <table class="table pv-table">
                <thead>
                  <tr>
                    <th>{{ t('patrol.thRoad') }}</th><th class="ta-r">{{ t('patrol.thDays') }}</th><th class="ta-r">{{ t('patrol.thPotholeCount') }}</th><th class="ta-r">{{ t('patrol.thArea') }}</th>
                    <th class="ta-r">{{ t('patrol.thRepaired') }}</th><th class="ta-r">{{ t('patrol.thPending') }}</th><th class="ta-r">{{ t('patrol.thUnitPrice') }}</th>
                    <th class="ta-r">{{ t('patrol.thAmount') }}</th><th>{{ t('patrol.thPriceSource') }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="it in pothole" :key="it.road_name" class="row-click" @click="applyFilter('road', it.road_name, t('patrol.filterChipRoad', { v: it.road_name })); focusDetail()">
                    <td><strong>{{ it.road_name }}</strong></td>
                    <td class="ta-r mono">{{ it.days }}</td>
                    <td class="ta-r mono">{{ int(it.count) }}</td>
                    <td class="ta-r mono">{{ num(it.area) }}</td>
                    <td class="ta-r mono">{{ num(it.repaired_area) }}</td>
                    <td class="ta-r mono">{{ num(it.pending_area) }}</td>
                    <td class="ta-r mono">{{ it.unit_price ? it.unit_price + ' / ' + (it.unit || '') : '—' }}</td>
                    <td class="ta-r mono"><strong>{{ it.amount === null || it.amount === undefined ? t('patrol.pendingSurvey') : num(it.amount) }}</strong></td>
                    <td>
                      <span class="badge" :class="it.price_source === 'tenant_case' ? 'badge-success' : (it.price_source === 'tenant' ? 'badge-running' : 'badge-warning')">
                        {{ priceSourceLabel(it.price_source) }}
                      </span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p class="foot-note muted">
              {{ t('patrol.potholeNote') }}
            </p>
          </section>

          <!-- ---------- 明细表 ---------- -->
          <section ref="detailEl" class="card tbl-card">
            <div class="chart-head">
              <h3 class="chart-title">{{ t('patrol.detailTitle') }}</h3>
              <span class="chart-hint muted">{{ t('patrol.detailHint') }}</span>
            </div>

            <div class="filter-row">
              <select v-model="filters.road" class="input sel" :aria-label="t('patrol.filterRoadAria')">
                <option value="">{{ t('patrol.allRoads') }}</option>
                <option v-for="r in roadOptions" :key="r.k" :value="r.k">{{ r.k }}（{{ int(r.n) }}）</option>
              </select>
              <select v-model="filters.level" class="input sel" :aria-label="t('patrol.filterLevelAria')">
                <option value="">{{ t('patrol.allLevels') }}</option>
                <option v-for="l in levelOptions" :key="l.k" :value="String(l.k)">{{ l.name }}</option>
              </select>
              <select v-model="filters.riskType" class="input sel wide" :aria-label="t('patrol.filterTypeAria')">
                <option value="">{{ t('patrol.allTypes') }}</option>
                <option v-for="ty in typeOptions" :key="ty.k" :value="String(ty.k)">{{ ty.name }}（{{ int(ty.n) }}）</option>
              </select>
              <select v-model="filters.dispose" class="input sel" :aria-label="t('patrol.filterDisposeAria')">
                <option value="">{{ t('patrol.allDispose') }}</option>
                <option v-for="d in disposeOptions" :key="d.code" :value="d.code">{{ d.name }}</option>
              </select>
              <input v-model="keywordInput" class="input kw" type="text" :placeholder="t('patrol.keywordPlaceholder')" :aria-label="t('patrol.keywordAria')" />
              <span v-if="filterChips.length" class="chips">
                <button v-for="c in filterChips" :key="c.k" class="chip" :title="t('patrol.chipRemove')" @click="clearFilter(c.k)">
                  {{ c.text }} <span class="chip-x">×</span>
                </button>
                <button class="link-btn" @click="clearFilters">{{ t('patrol.clear') }}</button>
              </span>
            </div>

            <div v-if="pointsLoading" class="skeleton">
              <div v-for="i in 6" :key="i" class="skel-row" :style="{ width: `${70 + (i % 3) * 8}%` }"></div>
            </div>

            <div v-else-if="pointsError" class="state-box err" role="alert">
              <p class="state-title">{{ t('patrol.detailError') }}</p>
              <p class="state-sub">{{ pointsError }}</p>
              <button class="btn btn-primary btn-sm" :disabled="pointsLoading" @click="loadPoints">
                {{ pointsLoading ? t('patrol.retrying') : t('patrol.retry') }}
              </button>
            </div>

            <div v-else-if="!points.length" class="state-box mini">
              {{ t('patrol.detailEmpty') }}
              <button v-if="filterChips.length" class="link-btn" @click="clearFilters">{{ t('patrol.clearFilters') }}</button>
            </div>

            <template v-else>
              <div class="table-wrap">
                <table class="table pv-table">
                  <thead>
                    <tr>
                      <th class="c-time">{{ t('patrol.thTime') }}</th><th>{{ t('patrol.thRoad') }}</th><th>{{ t('patrol.thStake') }}</th><th>{{ t('patrol.thType') }}</th>
                      <th>{{ t('patrol.thLevel') }}</th><th>{{ t('patrol.thDispose') }}</th><th class="c-op">{{ t('patrol.thAction') }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="p in points" :key="p.risk_id">
                      <td class="mono c-time">{{ shortTime(p.risk_time) }}</td>
                      <td>{{ p.road_name || '—' }}</td>
                      <td class="mono">{{ p.stake || '—' }}</td>
                      <td>{{ p.type_name || t('patrol.unmapped') }}</td>
                      <td>
                        <span class="badge lv" :style="{ background: levelMeta(p.risk_level).color + '22', color: levelMeta(p.risk_level).color }">
                          {{ levelMeta(p.risk_level).name }}
                        </span>
                      </td>
                      <td>{{ p.dispose_name || t('patrol.unlabeled') }}</td>
                      <td class="c-op">
                        <button class="mini-btn" :title="t('patrol.askTitle', { place: p.stake || p.road_name || t('patrol.askFallbackPlace'), type: p.type_name })" @click="askPoint(p)">{{ t('patrol.ask') }}</button>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <div class="pager">
                <span class="muted">{{ rangeText }}</span>
                <span class="pager-gap"></span>
                <button class="btn btn-secondary btn-sm" :disabled="pointsLoading || page <= 0" @click="page -= 1">{{ t('patrol.prevPage') }}</button>
                <span class="mono page-now">{{ page + 1 }} / {{ int(pageCount) }}</span>
                <button class="btn btn-secondary btn-sm" :disabled="pointsLoading || page >= pageCount - 1" @click="page += 1">{{ t('patrol.nextPage') }}</button>
              </div>
            </template>
          </section>
        </template>

        <p class="page-foot muted">
          {{ t('patrol.footNote', { tenant: tenantCode, name: tenantName }) }}
        </p>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* ============================================================
   布局规范：根元素 flex 占满，四周 20px，整页不滚动（内部滚动）
   ============================================================ */
.pv-page {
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

/* ---------------- 顶部栏 ---------------- */
.pv-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
}
.subnav {
  display: inline-flex;
  gap: 4px;
  padding: 3px;
  background: var(--color-muted);
  border-radius: 9px;
}
.subnav-link {
  padding: 5px 14px;
  border-radius: 7px;
  font-size: 13px;
  font-weight: 600;
  color: var(--color-muted-foreground);
  text-decoration: none;
}
.subnav-link:hover { color: var(--color-primary); text-decoration: none; }
.subnav-link.active { background: var(--color-card); color: var(--color-primary); box-shadow: var(--shadow-sm); }

.head-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.tenant-pick { display: inline-flex; align-items: center; gap: 6px; }
.tp-label { font-size: 12.5px; color: var(--color-muted-foreground); }
.sel { font-size: 12.5px; padding: 6px 8px; cursor: pointer; max-width: 220px; }
.sel.wide { max-width: 260px; }
.badge-src { background: #e0e7ff; color: #3730a3; border: 1px solid #c7d2fe; }
.range { font-size: 12px; color: var(--color-muted-foreground); }

.banner {
  flex-shrink: 0;
  font-size: 12.5px;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  border: 1px solid #fde68a;
  background: #fffbeb;
  color: #92400e;
  line-height: 1.5;
}

.toast {
  flex-shrink: 0;
  font-size: 13px;
  padding: 8px 14px;
  border-radius: var(--radius-md);
  border: 1px solid #bbf7d0;
  background: #f0fdf4;
  color: #166534;
  line-height: 1.5;
}
.toast.err { border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }
.toast.warn { border-color: #fde68a; background: #fffbeb; color: #92400e; }

/* ---------------- 指标卡 ---------------- */
.metrics {
  flex-shrink: 0;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.metric { padding: 12px 14px; }
.m-label { font-size: 12.5px; color: var(--color-muted-foreground); }
.m-value {
  font-family: var(--font-heading);
  font-size: 26px;
  font-weight: 700;
  line-height: 1.25;
  color: var(--color-primary);
}
.m-unit { font-size: 13px; font-weight: 600; margin-left: 3px; color: var(--color-muted-foreground); }
.m-sub { font-size: 11.5px; line-height: 1.5; }

/* ---------------- 内部滚动区 ---------------- */
.pv-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-width: thin;
}
.pv-scroll::-webkit-scrollbar { width: 8px; }
.pv-scroll::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }
.pv-inner { display: flex; flex-direction: column; gap: 12px; padding-right: 4px; }

.charts { display: grid; gap: 12px; }
.chart-card, .stack-card, .tbl-card { padding: 12px 16px; }
.chart-head {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: 10px; flex-wrap: wrap; margin-bottom: 6px;
}
.chart-title { font-size: 14px; margin: 0; }
.chart-hint { font-size: 11.5px; }
.danger { color: var(--color-destructive); }

.chart-wrap { position: relative; width: 100%; }
.chart { display: block; overflow: visible; }
.lb { font-size: 11.5px; fill: var(--color-muted-foreground); }
.vl { font-size: 11.5px; fill: var(--color-primary); font-weight: 600; font-family: var(--font-heading); }
.bar-bg { fill: var(--color-muted); }
.bar-fg { transition: fill var(--transition-fast); }
.bar-fg, .seg-click { cursor: pointer; }
.seg { cursor: default; }
.grid { stroke: var(--color-border); stroke-width: 1; stroke-dasharray: 3 3; }
.ax { font-size: 10.5px; fill: var(--color-muted-foreground); }
.area { fill: rgba(59, 130, 246, 0.14); stroke: none; }
.line { fill: none; stroke: #2563eb; stroke-width: 2; stroke-linejoin: round; }
.anomaly { fill: var(--color-destructive); stroke: #fff; stroke-width: 1.2; }
.guide { stroke: var(--color-primary); stroke-width: 1; stroke-dasharray: 3 3; }
.hicircle { fill: var(--color-primary); stroke: #fff; stroke-width: 1.5; }

.tt {
  position: absolute;
  transform: translate(-50%, -100%);
  pointer-events: none;
  background: rgba(15, 23, 42, 0.92);
  color: #fff;
  font-size: 11.5px;
  line-height: 1.4;
  padding: 4px 8px;
  border-radius: 6px;
  white-space: nowrap;
  z-index: 5;
}
.tt.static { transform: translate(-50%, 0); white-space: normal; max-width: 90%; }
.tipbar {
  min-height: 18px;
  font-size: 11.5px;
  color: var(--color-muted-foreground);
  line-height: 1.5;
  margin-bottom: 2px;
}
.tipbar.on { color: var(--color-primary); font-weight: 600; }

.stack-wrap { position: relative; }
.stack-block { margin-top: 8px; }
.stack-label { font-size: 12px; color: var(--color-muted-foreground); margin-bottom: 4px; }
.legend {
  display: flex; flex-wrap: wrap; gap: 6px 16px;
  list-style: none; margin: 8px 0 0; padding: 0;
}
.legend li { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; }
.dot { width: 9px; height: 9px; border-radius: 3px; flex-shrink: 0; }
.lg-num { font-weight: 600; }
.lg-pct { font-size: 11.5px; }

/* ---------------- 表格 ---------------- */
.table-wrap { overflow-x: auto; scrollbar-width: thin; }
.table-wrap::-webkit-scrollbar { height: 8px; }
.table-wrap::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }
.pv-table { font-size: 12.5px; }
.pv-table th { padding: 8px 10px; white-space: nowrap; font-size: 12px; }
.pv-table td { padding: 7px 10px; }
.ta-r { text-align: right; }
.c-time { width: 128px; white-space: nowrap; }
.c-op { width: 78px; }
.row-click { cursor: pointer; }
.lv { font-size: 11.5px; padding: 1px 8px; }
.foot-note { font-size: 11.5px; margin: 8px 0 0; line-height: 1.5; }

.mini-btn {
  border: 1px solid var(--color-border); background: transparent;
  border-radius: 6px; font-size: 11.5px; padding: 3px 10px;
  cursor: pointer; color: var(--color-primary); font-family: inherit;
  transition: all var(--transition-fast); white-space: nowrap;
}
.mini-btn:hover { background: var(--color-muted); border-color: var(--color-secondary); }

/* ---------------- 筛选条 ---------------- */
.filter-row {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 9px 0; border-top: 1px solid var(--color-border);
  border-bottom: 1px solid var(--color-border); margin-bottom: 8px;
}
.kw { font-size: 12.5px; padding: 6px 9px; flex: 1 1 200px; min-width: 160px; max-width: 300px; }
.chips { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.chip {
  display: inline-flex; align-items: center; gap: 4px;
  border: 1px solid var(--color-border); background: var(--color-muted);
  border-radius: 999px; padding: 2px 9px; font-size: 11.5px;
  color: var(--color-primary); cursor: pointer; font-family: inherit;
}
.chip:hover { border-color: var(--color-secondary); }
.chip-x { color: var(--color-muted-foreground); }
.link-btn {
  border: none; background: transparent; color: var(--color-primary);
  font-size: 12px; cursor: pointer; text-decoration: underline; padding: 0; font-family: inherit;
}

.pager {
  display: flex; align-items: center; gap: 8px;
  padding-top: 10px; font-size: 12.5px;
}
.pager-gap { flex: 1; }
.page-now { font-size: 12px; color: var(--color-muted-foreground); }

/* ---------------- 状态框 / 骨架 ---------------- */
.state-box {
  padding: 34px 20px;
  text-align: center;
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-card);
  font-size: 13px;
  line-height: 1.7;
}
.state-box.mini { padding: 22px 16px; }
.state-title { font-size: 15px; font-weight: 700; margin: 0 0 6px; font-family: var(--font-heading); }
.state-sub { font-size: 13px; margin: 0 0 12px; line-height: 1.7; }
.state-box.err { border-style: solid; border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }
.skel-card { padding: 14px; }
.skeleton { padding: 14px; display: flex; flex-direction: column; gap: 12px; }
.skel-row {
  height: 15px; border-radius: 6px;
  background: linear-gradient(90deg, var(--color-muted) 25%, #f5f8fc 37%, var(--color-muted) 63%);
  background-size: 400% 100%;
  animation: pv-shimmer 1.4s ease infinite;
}
@keyframes pv-shimmer { 0% { background-position: 100% 50%; } 100% { background-position: 0 50%; } }

.page-foot { font-size: 11.5px; margin: 2px 0 6px; line-height: 1.6; }

/* ---------------- 响应式 ---------------- */
@media (max-width: 1180px) {
  .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 720px) {
  .metrics { grid-template-columns: minmax(0, 1fr); }
  .pv-head { align-items: flex-start; flex-direction: column; }
}
</style>
