<script setup>
/* ============================================================
   巡查数据 · 热区地图（/patrol/map）
   - 无地图 Key：把经纬度线性映射到 SVG 画布自绘（等比例，不拉伸）
   - 点位按等级着色（轻=绿 / 中=橙 / 重=红），hover 出 tooltip
   - 点击点位 → 右侧抽屉（详情 + 实拍图 + 问诊入口）
   - 无坐标记录会被过滤，并在页面上提示过滤条数
   - 布局遵循 docs/前端页面布局规范.md（根元素 flex:1 + padding:20px，整页不滚动）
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
const num = (n, d = 4) => (n === null || n === undefined || n === '' ? '—' : Number(n).toFixed(d))
const shortTime = (t) => (t ? String(t).replace('T', ' ').slice(0, 16) : '—')

const LEVELS = [
  { k: 1, nameKey: 'patrol.levelLight', color: '#16a34a' },
  { k: 2, nameKey: 'patrol.levelMedium', color: '#f59e0b' },
  { k: 3, nameKey: 'patrol.levelHeavy', color: '#dc2626' },
]
const UNKNOWN_LEVEL = { k: -1, nameKey: 'patrol.levelUnknown', color: '#94a3b8' }
const levelMeta = (k) => LEVELS.find((l) => l.k === Number(k)) || UNKNOWN_LEVEL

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
  } catch { /* 租户列表失败不阻塞地图 */ }
}
function onTenantChange() {
  try { localStorage.setItem(TENANT_KEY, tenantCode.value) } catch { /* ignore */ }
  router.replace({ path: route.path, query: { ...route.query, tenant: tenantCode.value } })
}

const subNav = [
  { key: 'patrol.navBoard', path: '/patrol' },
  { key: 'patrol.navMap', path: '/patrol/map' },
  { key: 'patrol.navAsk', path: '/patrol/ask' },
]
const navQuery = computed(() => (tenantCode.value ? { tenant: tenantCode.value } : {}))
const subNavTo = (p) => ({ path: p, query: navQuery.value })

/* ============================================================
   2. 数据
   ============================================================ */
const LINE_LIMITS = [500, 1000, 2000]
const filters = ref({ road: '', level: '', riskType: '', limit: 1000 })
const overview = ref(null)
const points = ref([])
const total = ref(0)
const loading = ref(false)
const error = ref('')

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
  } catch (e) {
    if (!error.value) error.value = e.message
  }
}

async function loadPoints() {
  loading.value = true
  error.value = ''
  selected.value = null
  hovered.value = null
  try {
    const data = await req(`/patrol/risk-points?${qs({
      tenant_code: tenantCode.value,
      road: filters.value.road,
      level: filters.value.level,
      risk_type: filters.value.riskType,
      limit: filters.value.limit,
      offset: 0,
    })}`)
    points.value = (data && data.points) || []
    total.value = Number((data && data.total) || 0)
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

const withCoord = computed(() =>
  points.value.filter((p) => p.longitude !== null && p.longitude !== undefined &&
    p.latitude !== null && p.latitude !== undefined),
)
const noCoordCount = computed(() => points.value.length - withCoord.value.length)

async function refreshAll() {
  await Promise.all([loadTenants(), loadOverview(), loadPoints()])
  if (!error.value) showToast(t('patrol.mapToastRefreshed'))
}
watch(filters, () => loadPoints(), { deep: true })
watch(tenantCode, () => {
  filters.value = { road: '', level: '', riskType: '', limit: 1000 }
  loadOverview()
  loadPoints()
})

/* ============================================================
   3. 画布尺寸（1:1 像素，文字不缩放）
   ============================================================ */
const canvasEl = ref(null)
const cw = ref(760)
const ch = ref(460)
let ro = null
onMounted(() => {
  if (typeof ResizeObserver !== 'undefined' && canvasEl.value) {
    ro = new ResizeObserver(() => {
      if (!canvasEl.value) return
      cw.value = Math.max(300, canvasEl.value.clientWidth)
      ch.value = Math.max(220, canvasEl.value.clientHeight)
    })
    ro.observe(canvasEl.value)
    cw.value = Math.max(300, canvasEl.value.clientWidth)
    ch.value = Math.max(220, canvasEl.value.clientHeight)
  }
})
onBeforeUnmount(() => { if (ro) ro.disconnect() })

/* ============================================================
   4. 等比例经纬度投影（cos(lat) 修正，保持比例不拉伸）
   ============================================================ */
const PAD = 26
const proj = computed(() => {
  const W = cw.value
  const H = ch.value
  const pts = withCoord.value
  if (!pts.length) return null
  let lon0 = Infinity, lon1 = -Infinity, lat0 = Infinity, lat1 = -Infinity
  for (const p of pts) {
    const lo = Number(p.longitude), la = Number(p.latitude)
    if (lo < lon0) lon0 = lo
    if (lo > lon1) lon1 = lo
    if (la < lat0) lat0 = la
    if (la > lat1) lat1 = la
  }
  const midLat = (lat0 + lat1) / 2
  const kx = Math.cos((midLat * Math.PI) / 180)
  const dx = Math.max((lon1 - lon0) * kx, 1e-9)
  const dy = Math.max(lat1 - lat0, 1e-9)
  const boxW = Math.max(60, W - PAD * 2)
  const boxH = Math.max(60, H - PAD * 2)
  const s = Math.min(boxW / dx, boxH / dy)
  const ox = PAD + (boxW - dx * s) / 2
  const oy = PAD + (boxH - dy * s) / 2
  return {
    W, H, lon0, lon1, lat0, lat1, kx, s, ox, oy,
    fx: (lon) => ox + (Number(lon) - lon0) * kx * s,
    fy: (lat) => oy + (lat1 - Number(lat)) * s,
    spanLon: lon1 - lon0,
    spanLat: lat1 - lat0,
  }
})
const plotted = computed(() => {
  const P = proj.value
  if (!P) return []
  return withCoord.value.map((p, i) => ({
    p,
    i,
    x: Math.min(Math.max(P.fx(p.longitude), 2), P.W - 2),
    y: Math.min(Math.max(P.fy(p.latitude), 2), P.H - 2),
    color: levelMeta(p.risk_level).color,
  }))
})
const aspectNote = computed(() => {
  const P = proj.value
  if (!P) return ''
  return t('patrol.mapAspectNote', { lon: P.spanLon.toFixed(3), lat: P.spanLat.toFixed(3) })
})

/* 经纬网格 */
function niceStep(span) {
  const cands = [0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10]
  const aim = span / 5
  return cands.find((c) => c >= aim) || cands[cands.length - 1]
}
const graticule = computed(() => {
  const P = proj.value
  if (!P) return { v: [], h: [] }
  const sLon = niceStep(P.spanLon || 1)
  const sLat = niceStep(P.spanLat || 1)
  const v = []
  for (let g = Math.ceil(P.lon0 / sLon) * sLon; g <= P.lon1 + 1e-9; g += sLon) {
    v.push({ x: P.fx(g), label: `${g.toFixed(2)}°E` })
  }
  const h = []
  for (let g = Math.ceil(P.lat0 / sLat) * sLat; g <= P.lat1 + 1e-9; g += sLat) {
    h.push({ y: P.fy(g), label: `${g.toFixed(2)}°N` })
  }
  return { v, h }
})

/* ============================================================
   5. hover / 选中 / 抽屉
   ============================================================ */
const hovered = ref(null)
const selected = ref(null)
const imgError = ref({})
const hoverTip = computed(() => {
  const hit = plotted.value.find((x) => x.i === hovered.value)
  if (!hit) return null
  const p = hit.p
  return {
    x: Math.min(Math.max(hit.x, 96), cw.value - 96),
    y: Math.max(hit.y - 8, 30),
    text: [
      p.road_name || t('patrol.unknownRoad'),
      p.stake || t('patrol.noStake'),
      p.type_name || t('patrol.unmapped'),
      `L${t(levelMeta(p.risk_level).nameKey)}`,
      shortTime(p.risk_time),
    ].join(' · '),
  }
})
function selectPoint(row) {
  selected.value = row.p
}
function closeDrawer() {
  selected.value = null
}
function markImgError(id) {
  imgError.value = { ...imgError.value, [id]: true }
}
function askSelected() {
  const p = selected.value
  if (!p) return
  router.push({ path: '/patrol/ask', query: { risk_id: p.risk_id, tenant: tenantCode.value } })
}

onMounted(async () => {
  await loadTenants()
  await Promise.all([loadOverview(), loadPoints()])
})
onBeforeUnmount(() => {
  if (ro) ro.disconnect()
  if (toastTimer) clearTimeout(toastTimer)
})
</script>

<template>
  <div class="mm-page">
    <!-- ==================== 顶部：子导航 + 租户 + 筛选 ==================== -->
    <header class="mm-head card">
      <div class="head-row">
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
          <button class="btn btn-secondary btn-sm" :disabled="loading" @click="refreshAll">
            {{ loading ? t('patrol.refreshing') : t('patrol.refresh') }}
          </button>
        </div>
      </div>

      <div class="filter-row">
        <label class="pick">
          <span class="pick-label">{{ t('patrol.thRoad') }}</span>
          <select v-model="filters.road" class="input sel" :aria-label="t('patrol.filterRoadAria')">
            <option value="">{{ t('patrol.allRoads') }}</option>
            <option v-for="r in roadOptions" :key="r.k" :value="r.k">{{ r.k }}（{{ int(r.n) }}）</option>
          </select>
        </label>
        <label class="pick">
          <span class="pick-label">{{ t('patrol.filterLevel') }}</span>
          <select v-model="filters.level" class="input sel" :aria-label="t('patrol.filterLevelAria')">
            <option value="">{{ t('patrol.allLevels') }}</option>
            <option v-for="l in levelOptions" :key="l.k" :value="String(l.k)">{{ t(l.nameKey) }}</option>
          </select>
        </label>
        <label class="pick">
          <span class="pick-label">{{ t('patrol.thType') }}</span>
          <select v-model="filters.riskType" class="input sel wide" :aria-label="t('patrol.filterTypeAria')">
            <option value="">{{ t('patrol.allTypes') }}</option>
            <option v-for="t in typeOptions" :key="t.k" :value="String(t.k)" :title="`${t.name}（${t.k}）`">{{ t.label }}（{{ int(t.n) }}）</option>
          </select>
        </label>
        <label class="pick">
          <span class="pick-label">{{ t('patrol.mapLimit') }}</span>
          <select v-model.number="filters.limit" class="input sel" :aria-label="t('patrol.mapLimit')">
            <option v-for="l in LINE_LIMITS" :key="l" :value="l">{{ l }}</option>
          </select>
        </label>
        <span class="filter-note muted">{{ t('patrol.mapLargeNote', { n: filters.limit }) }}</span>
        <span class="filter-gap"></span>
        <span class="count muted">
          {{ t('patrol.mapMatched', { total: int(total), taken: int(points.length) }) }}
          <template v-if="noCoordCount"> · <span class="warn-text">{{ t('patrol.mapFilteredNoCoord', { n: int(noCoordCount) }) }}</span></template>
        </span>
      </div>
    </header>

    <div v-if="toast" class="toast" :class="toast.type" role="status" aria-live="polite">{{ toast.text }}</div>

    <!-- ==================== 主体：地图 + 抽屉 ==================== -->
    <div class="mm-body">
      <section class="mm-map card">
        <div class="map-head">
          <div class="map-legend">
            <span class="lg-title">{{ t('patrol.mapLegendTitle') }}</span>
            <span v-for="l in LEVELS" :key="l.k" class="lg-item">
              <span class="dot" :style="{ background: l.color }"></span>{{ t(l.nameKey) }}
            </span>
            <span v-if="levelOptions.some((l) => l.k === -1)" class="lg-item">
              <span class="dot" :style="{ background: UNKNOWN_LEVEL.color }"></span>{{ t(UNKNOWN_LEVEL.nameKey) }}
            </span>
          </div>
          <span class="map-note muted" :title="aspectNote">
            {{ plotted.length ? t('patrol.mapHint') : '' }}
          </span>
        </div>

        <div ref="canvasEl" class="map-canvas">
          <!-- 加载态 -->
          <div v-if="loading && !plotted.length" class="map-state muted">{{ t('patrol.mapLoading') }}</div>

          <!-- 错误态 -->
          <div v-else-if="error" class="state-box err" role="alert">
            <p class="state-title">{{ t('patrol.mapLoadFailed') }}</p>
            <p class="state-sub">{{ error }}</p>
            <button class="btn btn-primary btn-sm" :disabled="loading" @click="refreshAll">
              {{ loading ? t('patrol.retryingShort') : t('patrol.retryShort') }}
            </button>
          </div>

          <!-- 空态 -->
          <div v-else-if="!plotted.length" class="state-box">
            <p class="state-title">{{ t('patrol.mapEmptyTitle') }}</p>
            <p class="state-sub">
              <template v-if="total === 0">{{ t('patrol.mapEmptyNoRecord') }}</template>
              <template v-else>{{ t('patrol.mapEmptyNoCoord', { n: int(total) }) }}</template>
            </p>
            <button class="btn btn-secondary btn-sm" :disabled="loading" @click="loadPoints">
              {{ loading ? t('patrol.loading') : t('patrol.reload') }}
            </button>
          </div>

          <!-- 自绘地图 -->
          <svg v-else class="map-svg" :width="cw" :height="ch" role="img" :aria-label="t('patrol.mapCanvasAria')">
            <rect x="0" y="0" :width="cw" :height="ch" class="map-bg" />

            <!-- 经纬网格 -->
            <g class="grat">
              <line v-for="(v, i) in graticule.v" :key="'v' + i" :x1="v.x" :x2="v.x" y1="0" :y2="ch" />
              <line v-for="(h, i) in graticule.h" :key="'h' + i" x1="0" :x2="cw" :y1="h.y" :y2="h.y" />
              <text v-for="(v, i) in graticule.v" :key="'vt' + i" class="grat-lb" :x="v.x + 3" :y="ch - 4">{{ v.label }}</text>
              <text v-for="(h, i) in graticule.h" :key="'ht' + i" class="grat-lb" x="4" :y="h.y - 3">{{ h.label }}</text>
            </g>

            <!-- 点位 -->
            <g>
              <circle
                v-for="row in plotted" :key="row.p.risk_id"
                :cx="row.x" :cy="row.y"
                :r="hovered === row.i || (selected && selected.risk_id === row.p.risk_id) ? 6 : 3.4"
                :fill="row.color"
                :opacity="selected && selected.risk_id !== row.p.risk_id ? 0.72 : 0.92"
                class="pt"
                @mouseenter="hovered = row.i"
                @mouseleave="hovered = null"
                @click="selectPoint(row)"
              />
            </g>

            <!-- 选中圈 -->
            <circle
              v-if="selected && plotted.find((x) => x.p.risk_id === selected.risk_id)"
              :cx="plotted.find((x) => x.p.risk_id === selected.risk_id).x"
              :cy="plotted.find((x) => x.p.risk_id === selected.risk_id).y"
              r="10" class="sel-ring"
            />
          </svg>

          <div v-if="hoverTip" class="tt" :style="{ left: hoverTip.x + 'px', top: hoverTip.y + 'px' }">{{ hoverTip.text }}</div>

          <div v-if="loading && plotted.length" class="map-mask">{{ t('patrol.loading') }}</div>
        </div>

        <p class="map-foot muted">
          {{ aspectNote }}
          <template v-if="noCoordCount"> · 另有 {{ int(noCoordCount) }} 条记录缺少经纬度已被过滤，不参与绘制与统计。</template>
        </p>
      </section>

      <!-- 右侧抽屉 -->
      <aside v-if="selected" class="mm-drawer card">
        <div class="dw-head">
          <h3 class="dw-title">{{ t('patrol.detailTitle') }}</h3>
          <button class="op-btn" :title="t('patrol.close')" :aria-label="t('patrol.drawerCloseAria')" @click="closeDrawer">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
            </svg>
          </button>
        </div>

        <div class="dw-scroll">
          <dl class="dw-grid">
            <div class="dw-line"><dt>{{ t('patrol.thRoad') }}</dt><dd>{{ selected.road_name || '—' }}</dd></div>
            <div class="dw-line"><dt>{{ t('patrol.thStake') }}</dt><dd class="mono">{{ selected.stake || '—' }}</dd></div>
            <div class="dw-line"><dt>{{ t('patrol.thType') }}</dt><dd>{{ selected.type_name || '未映射' }}</dd></div>
            <div class="dw-line">
              <dt>{{ t('patrol.filterLevel') }}</dt>
              <dd>
                <span class="badge lv" :style="{ background: levelMeta(selected.risk_level).color + '22', color: levelMeta(selected.risk_level).color }">
                  {{ t(levelMeta(selected.risk_level).nameKey) }}
                </span>
              </dd>
            </div>
            <div class="dw-line"><dt>{{ t('patrol.thDispose') }}</dt><dd>{{ selected.dispose_name || '未标注' }}</dd></div>
            <div class="dw-line"><dt>{{ t('patrol.thTime') }}</dt><dd class="mono">{{ shortTime(selected.risk_time) }}</dd></div>
            <div class="dw-line"><dt>{{ t('patrol.lon') }}</dt><dd class="mono">{{ num(selected.longitude, 6) }}</dd></div>
            <div class="dw-line"><dt>{{ t('patrol.lat') }}</dt><dd class="mono">{{ num(selected.latitude, 6) }}</dd></div>
            <div class="dw-line"><dt>{{ t('patrol.riskId') }}</dt><dd class="mono small">{{ selected.risk_id }}</dd></div>
          </dl>

          <div class="dw-sub">{{ t('patrol.photoTitle') }}</div>
          <div class="dw-img">
            <img
              v-if="selected.image_url && !imgError[selected.risk_id]"
              :src="selected.image_url"
              :alt="t('patrol.photoAlt', { road: selected.road_name, stake: selected.stake, type: selected.type_name })"
              loading="lazy"
              referrerpolicy="no-referrer"
              @error="markImgError(selected.risk_id)"
            />
            <div v-else class="img-ph">
              <svg width="26" height="26" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <rect x="3" y="4" width="18" height="16" rx="2" stroke="currentColor" stroke-width="1.6" />
                <path d="M3 16l4.5-4.5L12 16l3-3 6 6" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
              </svg>
              <span>{{ selected.image_url ? t('patrol.photoFailed') : t('patrol.photoNone') }}</span>
            </div>
          </div>
          <a
            v-if="selected.image_url && !imgError[selected.risk_id]"
            class="dw-link" :href="selected.image_url" target="_blank" rel="noopener noreferrer"
          >{{ t('patrol.photoOpen') }}</a>

          <button class="btn btn-primary btn-sm dw-ask" @click="askSelected">{{ t('patrol.askThis') }}</button>
          <p class="dw-hint muted">{{ t('patrol.askThisHint') }}</p>
        </div>
      </aside>
    </div>

    <p class="page-foot muted">
      {{ t('patrol.mapFootSource', { tenant: tenantCode, name: tenantName }) }}{{ t('patrol.mapFootNote') }}
    </p>
  </div>
</template>

<style scoped>
/* 布局规范：根元素 flex 占满，四周 20px，整页不滚动（内部滚动） */
.mm-page {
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

.mm-head { flex-shrink: 0; padding: 10px 14px; }
.head-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.subnav {
  display: inline-flex; gap: 4px; padding: 3px;
  background: var(--color-muted); border-radius: 9px;
}
.subnav-link {
  padding: 5px 14px; border-radius: 7px; font-size: 13px; font-weight: 600;
  color: var(--color-muted-foreground); text-decoration: none;
}
.subnav-link:hover { color: var(--color-primary); text-decoration: none; }
.subnav-link.active { background: var(--color-card); color: var(--color-primary); box-shadow: var(--shadow-sm); }
.head-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.pick { display: inline-flex; align-items: center; gap: 6px; }
.pick-label { font-size: 12.5px; color: var(--color-muted-foreground); white-space: nowrap; }
.sel { font-size: 12.5px; padding: 6px 8px; cursor: pointer; max-width: 190px; }
.sel.wide { max-width: 240px; }
.badge-src { background: #e0e7ff; color: #3730a3; border: 1px solid #c7d2fe; }

.filter-row {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--color-border);
}
.filter-note { font-size: 11.5px; }
.filter-gap { flex: 1; }
.count { font-size: 12px; }
.warn-text { color: #b45309; font-weight: 600; }

.toast {
  flex-shrink: 0; font-size: 13px; padding: 8px 14px;
  border-radius: var(--radius-md); border: 1px solid #bbf7d0;
  background: #f0fdf4; color: #166534; line-height: 1.5;
}
.toast.err { border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }
.toast.warn { border-color: #fde68a; background: #fffbeb; color: #92400e; }

/* ---------------- 主体 ---------------- */
.mm-body {
  flex: 1; min-height: 0;
  display: flex; gap: 12px;
}
.mm-map {
  flex: 1; min-width: 0; min-height: 0;
  display: flex; flex-direction: column;
  padding: 10px 12px;
}
.map-head {
  flex-shrink: 0; display: flex; align-items: center; justify-content: space-between;
  gap: 10px; flex-wrap: wrap; padding-bottom: 6px;
}
.map-legend { display: flex; align-items: center; gap: 12px; font-size: 12.5px; }
.lg-title { color: var(--color-muted-foreground); }
.lg-item { display: inline-flex; align-items: center; gap: 5px; }
.dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
.map-note { font-size: 11.5px; }

.map-canvas {
  position: relative;
  flex: 1; min-height: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  overflow: hidden;
  background: #f8fbff;
}
.map-svg { display: block; }
.map-bg { fill: #f8fbff; }
.grat line { stroke: #dbeafe; stroke-width: 1; }
.grat-lb { font-size: 10px; fill: #94a3b8; }
.pt { cursor: pointer; transition: r var(--transition-fast); }
.sel-ring { fill: none; stroke: var(--color-primary); stroke-width: 2; pointer-events: none; }
.map-state { padding: 40px; text-align: center; font-size: 13px; }
.map-mask {
  position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  background: rgba(255, 255, 255, 0.55); font-size: 13px; color: var(--color-primary);
}
.tt {
  position: absolute;
  transform: translate(-50%, -100%);
  pointer-events: none;
  background: rgba(15, 23, 42, 0.92);
  color: #fff; font-size: 11.5px; line-height: 1.4;
  padding: 4px 9px; border-radius: 6px; white-space: nowrap; z-index: 5;
}
.map-foot { flex-shrink: 0; font-size: 11px; margin: 6px 0 0; line-height: 1.5; }

/* ---------------- 抽屉 ---------------- */
.mm-drawer {
  width: 340px; flex-shrink: 0; min-height: 0;
  display: flex; flex-direction: column; padding: 12px 14px;
}
.dw-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-shrink: 0; }
.dw-title { font-size: 14.5px; margin: 0; }
.op-btn {
  width: 26px; height: 26px; flex-shrink: 0; display: flex; align-items: center; justify-content: center;
  border: 1px solid transparent; background: transparent; border-radius: 6px;
  cursor: pointer; color: var(--color-muted-foreground); transition: all var(--transition-fast);
}
.op-btn:hover { border-color: var(--color-border); color: var(--color-primary); background: var(--color-muted); }
.dw-scroll { flex: 1; min-height: 0; overflow-y: auto; scrollbar-width: thin; padding-right: 2px; }
.dw-scroll::-webkit-scrollbar { width: 8px; }
.dw-scroll::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }

.dw-grid { margin: 4px 0 10px; }
.dw-line { display: flex; gap: 8px; font-size: 12.5px; padding: 4px 0; border-bottom: 1px dashed var(--color-border); }
.dw-line dt { width: 62px; flex-shrink: 0; color: var(--color-muted-foreground); margin: 0; }
.dw-line dd { margin: 0; min-width: 0; word-break: break-all; }
.dw-line dd.small { font-size: 11px; }
.lv { font-size: 11.5px; padding: 1px 8px; }

.dw-sub { font-size: 12px; font-weight: 700; margin: 4px 0 6px; }
.dw-img {
  border: 1px solid var(--color-border); border-radius: var(--radius-md);
  overflow: hidden; background: var(--color-muted); min-height: 120px;
  display: flex; align-items: center; justify-content: center;
}
.dw-img img { display: block; width: 100%; height: auto; max-height: 220px; object-fit: cover; }
.img-ph {
  display: flex; flex-direction: column; align-items: center; gap: 6px;
  padding: 26px 12px; color: var(--color-muted-foreground); font-size: 11.5px; text-align: center; line-height: 1.5;
}
.dw-link { display: inline-block; font-size: 11.5px; margin-top: 5px; }
.dw-ask { width: 100%; margin-top: 12px; }
.dw-hint { font-size: 11px; margin: 6px 0 0; line-height: 1.5; }

/* ---------------- 状态框 ---------------- */
.state-box {
  padding: 30px 20px; text-align: center;
  border: 1px dashed var(--color-border); border-radius: var(--radius-lg);
  background: var(--color-card); font-size: 13px; line-height: 1.7;
  margin: 20px;
}
.state-title { font-size: 15px; font-weight: 700; margin: 0 0 6px; font-family: var(--font-heading); }
.state-sub { font-size: 13px; margin: 0 0 12px; line-height: 1.7; }
.state-box.err { border-style: solid; border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }

.page-foot { flex-shrink: 0; font-size: 11.5px; margin: 0; line-height: 1.6; }

/* ---------------- 响应式 ---------------- */
@media (max-width: 1180px) {
  .mm-body { flex-direction: column; overflow-y: auto; }
  .mm-map { min-height: 48vh; }
  .mm-drawer { width: 100%; max-height: 44vh; flex-shrink: 1; }
}
</style>
