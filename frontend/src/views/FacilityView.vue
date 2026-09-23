<script setup>
/* ============================================================
   卡塔尔养护决策大屏 · 设施功能（/facility）
   ------------------------------------------------------------
   三个 Tab（契约 docs/卡塔尔大屏-API契约-阶段7.md 第 6~9 节）：
     ① 设施盘点      GET /api/v1/qa/facility/inventory
     ② 状态监控      GET /api/v1/qa/facility/status
     ③ 特殊设施数据链接 GET /api/v1/qa/facility/links   （9 类设备区块）
     点任一设备      GET /api/v1/qa/facility/device    （台账 + 遥测曲线 + 事件）
   三语：
     · 接口给的 *_name（device_type_name / status_name / category_name / title …）直接用；
     · `unit` 在遥测/链接里是**原文**（次/日、辆/h），走 qa.unitText.* 词条；
     · 设施状态分布 status_dist 的 4 个 key 是 code（normal/warning/fault/offline），
       接口无名称 → 用 qa.fac.status.* 词条补（不硬编码中文）。
   布局：遵循 docs/前端页面布局规范.md（根元素 flex:1 + padding:20px，内部滚动）。
   ============================================================ */
import { computed, onMounted, ref, watch } from 'vue'

import { API_BASE as API } from '../apiBase'
import { bizT as t, locale } from '../i18n/business'
import { QA_UNIT_KEYS, QA_VALUE_KEYS } from '../i18n/views/qatar'

/* ============================================================
   0. 取数 / 格式化 / 枚举词条
   ============================================================ */
async function req(path) {
  const resp = await fetch(`${API}${path}`, { headers: { Accept: 'application/json' } })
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

const int = (n) => (n === null || n === undefined || n === '' ? '—' : Number(n).toLocaleString('en-US'))
const dec = (n, d = 1) => (n === null || n === undefined || n === '' ? '—' : Number(n).toFixed(d))
const dash = (v) => (v === null || v === undefined || v === '' ? '—' : v)
const latlon = (lon, lat) => (lon === null || lon === undefined || lat === null || lat === undefined
  ? '—' : `${Number(lon).toFixed(5)}, ${Number(lat).toFixed(5)}`)
const shortTime = (ts) => (ts ? String(ts).replace('T', ' ').slice(0, 16) : '—')
const shortDay = (ts) => (ts ? String(ts).replace('T', ' ').slice(5, 10) : '—')

/** 词条查询：命中返回译文，未命中返回 fallback（key 本身绝不落到界面上） */
const keyed = (prefix, code, fallback) => {
  if (!code) return fallback === undefined ? '—' : fallback
  const key = `${prefix}.${code}`
  const txt = t(key)

  return txt === key ? (fallback === undefined ? String(code) : fallback) : txt
}

/** 单位：遥测 / 链接里 unit 是原文（次/日、辆/h），先查单位原文词条再查 unit code 词条 */
const unitText = (u) => {
  if (!u) return ''
  const rawKey = QA_VALUE_KEYS[u]

  if (rawKey) return t(rawKey)
  const codeKey = QA_UNIT_KEYS[u]

  return codeKey ? t(codeKey) : String(u)
}

/** 后端原值（事件说明等自由文本）→ 当前语言词条；未收录原样返回 */
const free = (v) => {
  if (v === null || v === undefined || v === '') return '—'
  const key = QA_VALUE_KEYS[v]

  return key ? t(key) : String(v)
}

const metricLabel = (code) => keyed('qa.metric', code)
const evTypeLabel = (code) => keyed('qa.evType', code)
const sevLabel = (code) => keyed('qa.fac.sev', code)
const vehicleLabel = (code) => keyed('qa.vehicle', code)
const countryLabel = (code) => keyed('qa.country', code)

/** 设施状态：接口给了 status_name 就用它（随 lang），否则用词条 */
const statusLabel = (status, name) => name || keyed('qa.fac.status', status)
const STATUS_CODES = ['normal', 'warning', 'fault', 'offline']
const STATUS_COLOR = { normal: '#16a34a', warning: '#f59e0b', fault: '#dc2626', offline: '#94a3b8' }

/* ============================================================
   1. 静态快照（CCTV / PTZ）：后端 No-Auth /static/qa-cctv/*.jpg
   dev 走后端静态目录（vite.config.js 已代理 /static）；若仍取不到（例如代理没生效）
   自动回退到后端 8000 端口的绝对地址，保证「快照真能显示」而不是裂图。
   ============================================================ */
const mediaOverride = ref({})
const mediaUrl = (u) => {
  if (!u) return ''
  if (/^(https?:|data:)/i.test(u)) return u
  const abs = u.startsWith('/') ? u : `/${u}`

  return mediaOverride.value[abs] || abs
}
const onMediaError = (u) => {
  if (!u) return
  const abs = u.startsWith('/') ? u : `/${u}`

  if (mediaOverride.value[abs]) return
  if (window.location.port === '8000') return
  mediaOverride.value = {
    ...mediaOverride.value,
    [abs]: `${window.location.protocol}//${window.location.hostname}:8000${abs}`,
  }
}

/* ============================================================
   2. Tab + 三份数据
   ============================================================ */
const TABS = [
  { key: 'inventory', labelKey: 'qa.fac.tab.inventory' },
  { key: 'status', labelKey: 'qa.fac.tab.status' },
  { key: 'links', labelKey: 'qa.fac.tab.links' },
]
const tab = ref('inventory')

const TENANT_KEY = 'qa.tenant'
const tenantCode = ref((() => {
  try { return localStorage.getItem(TENANT_KEY) || 'qa-demo' } catch { return 'qa-demo' }
})())

const LIMIT = 100

const inv = ref({ items: [], total: 0, summary: null })
const invLoading = ref(false)
const invError = ref('')
const invLoaded = ref(false)

const st = ref({ items: [], total: 0, summary: null })
const stLoading = ref(false)
const stError = ref('')
const stLoaded = ref(false)

const links = ref([])
const lkLoading = ref(false)
const lkError = ref('')
const lkLoaded = ref(false)

async function loadInventory(force = false) {
  if (invLoaded.value && !force) return
  invLoading.value = true
  invError.value = ''
  try {
    const data = await req(`/qa/facility/inventory?${qs({
      tenant_code: tenantCode.value, lang: locale.value, limit: LIMIT, offset: 0,
    })}`)

    inv.value = { items: data.items || [], total: data.total || 0, summary: data.summary || null }
    invLoaded.value = true
  } catch (e) {
    invError.value = e.message
  } finally {
    invLoading.value = false
  }
}

async function loadStatus(force = false) {
  if (stLoaded.value && !force) return
  stLoading.value = true
  stError.value = ''
  try {
    const data = await req(`/qa/facility/status?${qs({
      tenant_code: tenantCode.value, lang: locale.value, limit: LIMIT, offset: 0,
    })}`)

    st.value = { items: data.items || [], total: data.total || 0, summary: data.summary || null }
    stLoaded.value = true
  } catch (e) {
    stError.value = e.message
  } finally {
    stLoading.value = false
  }
}

async function loadLinks(force = false) {
  if (lkLoaded.value && !force) return
  lkLoading.value = true
  lkError.value = ''
  try {
    const data = await req(`/qa/facility/links?${qs({ tenant_code: tenantCode.value, lang: locale.value })}`)

    links.value = data.groups || []
    lkLoaded.value = true
  } catch (e) {
    lkError.value = e.message
  } finally {
    lkLoading.value = false
  }
}

function selectTab(key) {
  tab.value = key
  if (key === 'inventory') loadInventory()
  if (key === 'status') loadStatus()
  if (key === 'links') loadLinks()
}

async function refreshAll() {
  await Promise.all([
    loadInventory(true),
    tab.value === 'status' ? loadStatus(true) : Promise.resolve(),
    tab.value === 'links' ? loadLinks(true) : Promise.resolve(),
  ])
}

// 切语言 → 三份数据都用新 lang 重新取（*_name / 单位显示名由服务端解析）
watch(locale, () => {
  loadInventory(true)
  if (stLoaded.value) loadStatus(true)
  if (lkLoaded.value) loadLinks(true)
  if (deviceCode.value) openDevice(deviceCode.value)
})

/* ============================================================
   3. 设施盘点：统计条 + 列表
   ============================================================ */
const invByCategory = computed(() => ((inv.value.summary || {}).by_category || []))
const invBySubCategory = computed(() => ((inv.value.summary || {}).by_sub_category || []))

/* ============================================================
   4. 状态监控：四状态卡片 + 类型分布 + 设备列表
   ============================================================ */
const statusDist = computed(() => {
  const dist = (st.value.summary || {}).status_dist || {}

  return STATUS_CODES.map((code) => ({
    code,
    label: t(`qa.fac.status.${code}`),
    n: Number(dist[code] || 0),
    color: STATUS_COLOR[code],
  }))
})
const byType = computed(() => ((st.value.summary || {}).by_type || []))

/* ============================================================
   5. 特殊设施数据链接：9 类区块
   ============================================================ */
/** 组内设备的折线点串（纯前端绘制，不改数值口径） */
const sparkPoints = (series, w = 120, h = 26) => {
  const vals = (series || []).map((p) => Number(p.value)).filter((v) => Number.isFinite(v))

  if (vals.length < 2) return ''
  const min = Math.min(...vals)
  const max = Math.max(...vals)
  const span = max - min || 1

  return vals.map((v, i) => {
    const x = (i / (vals.length - 1)) * w
    const y = h - 2 - ((v - min) / span) * (h - 4)

    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
}
const seriesBox = (series, w = 120, h = 26) => ({ w, h, points: sparkPoints(series, w, h) })

//: 累计 / 平均的口径（与后端 LINK_GROUPS 的 agg 一致，只用于拼文案，不改数值）
const AGG_TOTAL = ['light_on_count', 'power_kwh', 'plate_count']
const sumText = (item) => {
  const metric = metricLabel(item.metric)
  const unit = unitText(item.unit)
  const value = dec(item.value, 2)
  const key = AGG_TOTAL.includes(item.metric) ? 'qa.fac.lk.sumTotal' : 'qa.fac.lk.sumAvg'

  return t(key, { days: 30, metric, value, unit })
}

/** 车牌识别区块的表格行（接口恒返回最近 20 条，按时间倒序） */
const plateGroup = computed(() => links.value.find((g) => g.device_type === 'License Plate Reader') || null)
const plateRows = computed(() => ((plateGroup.value || {}).recent_plates || []))

/* ============================================================
   6. 设备详情抽屉：台账 + 遥测曲线 + 事件
   ============================================================ */
const device = ref(null)
const deviceCode = ref('')
const deviceLoading = ref(false)
const deviceError = ref('')
const deviceOpen = ref(false)

async function openDevice(code) {
  if (!code) return
  deviceCode.value = code
  deviceOpen.value = true
  deviceLoading.value = true
  deviceError.value = ''
  try {
    device.value = await req(`/qa/facility/device?${qs({
      tenant_code: tenantCode.value, device_code: code, lang: locale.value,
    })}`)
  } catch (e) {
    deviceError.value = e.message
    device.value = null
  } finally {
    deviceLoading.value = false
  }
}

function closeDevice() {
  deviceOpen.value = false
  device.value = null
  deviceError.value = ''
  deviceCode.value = ''
}

const telemetry = computed(() => Object.entries((device.value || {}).telemetry || {}))
const deviceEvents = computed(() => ((device.value || {}).events) || [])
const deviceLedger = computed(() => (device.value || {}).device || null)
const devicePlates = computed(() => ((device.value || {}).recent_plates) || [])

onMounted(() => {
  loadInventory()
  loadStatus()
})
</script>

<template>
  <div class="qf-page" :dir="locale === 'ar' ? 'rtl' : 'ltr'" data-role="qa-facility">
    <!-- ============ 头部：标题 + Tab ============ -->
    <header class="qf-head card">
      <div class="head-row">
        <div class="head-left">
          <h2 class="qf-title" data-role="fac-title">{{ t('qa.fac.title') }}</h2>
          <p class="qf-desc muted">{{ t('qa.fac.desc') }}</p>
        </div>
        <div class="head-right">
          <span class="badge badge-src mono">{{ tenantCode }}</span>
          <button class="btn btn-secondary btn-sm" :disabled="invLoading || stLoading || lkLoading" @click="refreshAll">
            {{ (invLoading || stLoading || lkLoading) ? t('qa.common.refreshing') : t('qa.common.refresh') }}
          </button>
        </div>
      </div>

      <nav class="tabs" role="tablist" :aria-label="t('qa.fac.title')">
        <button
          v-for="tb in TABS"
          :key="tb.key"
          type="button"
          class="tab"
          :class="{ 'is-active': tab === tb.key }"
          role="tab"
          :aria-selected="tab === tb.key"
          data-role="fac-tab"
          :data-tab="tb.key"
          @click="selectTab(tb.key)"
        >
          {{ t(tb.labelKey) }}
        </button>
      </nav>
    </header>

    <!-- ============ 主体 ============ -->
    <div class="qf-body">
      <!-- ---------- ① 设施盘点 ---------- -->
      <section v-if="tab === 'inventory'" class="qf-panel card" data-role="fac-panel-inventory">
        <div v-if="invLoading && !inv.items.length" class="state-box">{{ t('qa.common.loading') }}</div>

        <div v-else-if="invError" class="state-box err" role="alert">
          <p class="state-title">{{ t('qa.fac.loadFailed', { msg: invError }) }}</p>
          <button class="btn btn-primary btn-sm" @click="loadInventory(true)">{{ t('qa.common.retry') }}</button>
        </div>

        <template v-else>
          <div class="stat-bar" data-role="fac-inv-summary">
            <span class="stat-total">
              {{ t('qa.fac.inv.total') }} <b class="mono">{{ int(inv.total) }}</b>
            </span>
            <span class="stat-group">
              <span class="sum-label">{{ t('qa.fac.inv.byCategory') }}</span>
              <span v-for="c in invByCategory" :key="c.category" class="chip" :data-category="c.category">
                {{ c.category_name }} {{ int(c.count) }}
              </span>
            </span>
          </div>
          <div class="stat-bar" data-role="fac-inv-subsummary">
            <span class="sum-label">{{ t('qa.fac.inv.bySubCategory') }}</span>
            <span v-for="c in invBySubCategory" :key="c.sub_category" class="chip" :data-sub-category="c.sub_category">
              {{ c.sub_category_name }} {{ int(c.count) }}
            </span>
          </div>

          <div v-if="!inv.items.length" class="state-box">{{ t('qa.fac.inv.empty') }}</div>

          <div v-else class="table-scroll">
            <table class="table qf-table">
              <thead>
                <tr>
                  <th>{{ t('qa.fac.inv.col.asset') }}</th>
                  <th>{{ t('qa.fac.inv.col.category') }}</th>
                  <th>{{ t('qa.fac.inv.col.subCategory') }}</th>
                  <th>{{ t('qa.fac.inv.col.name') }}</th>
                  <th>{{ t('qa.fac.inv.col.road') }}</th>
                  <th>{{ t('qa.fac.inv.col.stake') }}</th>
                  <th class="num">{{ t('qa.fac.inv.col.defects') }}</th>
                  <th>{{ t('qa.fac.inv.col.lonlat') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in inv.items" :key="row.asset_code" data-role="fac-inv-row" :data-asset-code="row.asset_code">
                  <td class="mono">{{ row.asset_code }}</td>
                  <td>{{ dash(row.category_name) }}</td>
                  <td>{{ dash(row.sub_category_name) }}</td>
                  <td class="cell-wrap">{{ dash(row.name) }}</td>
                  <td>{{ dash(row.road_name) }}</td>
                  <td class="mono">{{ dash(row.stake) }}</td>
                  <td class="num mono">{{ int(row.defect_count) }}</td>
                  <td class="mono">{{ latlon(row.longitude, row.latitude) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </section>

      <!-- ---------- ② 状态监控 ---------- -->
      <section v-else-if="tab === 'status'" class="qf-panel card" data-role="fac-panel-status">
        <div v-if="stLoading && !st.items.length" class="state-box">{{ t('qa.common.loading') }}</div>

        <div v-else-if="stError" class="state-box err" role="alert">
          <p class="state-title">{{ t('qa.fac.loadFailed', { msg: stError }) }}</p>
          <button class="btn btn-primary btn-sm" @click="loadStatus(true)">{{ t('qa.common.retry') }}</button>
        </div>

        <template v-else>
          <div class="status-cards" data-role="fac-status-dist">
            <div
              v-for="s in statusDist"
              :key="s.code"
              class="status-card"
              data-role="fac-status-card"
              :data-status="s.code"
              :style="{ borderColor: s.color, background: s.color + '14' }"
            >
              <span class="st-label" :style="{ color: s.color }">{{ s.label }}</span>
              <b class="st-value mono" :style="{ color: s.color }">{{ int(s.n) }}</b>
            </div>
            <div class="status-note muted">{{ t('qa.fac.st.hint') }}</div>
          </div>

          <div class="stat-bar" data-role="fac-type-dist">
            <span class="sum-label">{{ t('qa.fac.st.byType') }}</span>
            <span v-for="x in byType" :key="x.device_type" class="chip" :data-device-type="x.device_type">
              {{ x.device_type_name }} {{ int(x.count) }}
            </span>
          </div>

          <div v-if="!st.items.length" class="state-box">{{ t('qa.fac.st.empty') }}</div>

          <div v-else class="table-scroll">
            <table class="table qf-table">
              <thead>
                <tr>
                  <th>{{ t('qa.fac.st.col.device') }}</th>
                  <th>{{ t('qa.fac.st.col.type') }}</th>
                  <th>{{ t('qa.fac.st.col.road') }}</th>
                  <th>{{ t('qa.fac.st.col.status') }}</th>
                  <th class="num">{{ t('qa.fac.st.col.openDefect') }}</th>
                  <th class="num">{{ t('qa.fac.st.col.slaBreach') }}</th>
                  <th class="num">{{ t('qa.fac.st.col.uptime') }}</th>
                  <th class="num">{{ t('qa.fac.st.col.mtbf') }}</th>
                  <th>{{ t('qa.fac.st.col.lastEvent') }}</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in st.items"
                  :key="row.device_code"
                  class="qf-row"
                  data-role="fac-device-row"
                  :data-device-code="row.device_code"
                  @click="openDevice(row.device_code)"
                >
                  <td class="mono">{{ row.device_code }}</td>
                  <td>{{ dash(row.device_type_name) }}</td>
                  <td>{{ dash(row.road_name) }}</td>
                  <td>
                    <span class="st-dot" :style="{ background: STATUS_COLOR[row.status] || '#94a3b8' }" aria-hidden="true"></span>
                    {{ statusLabel(row.status, row.status_name) }}
                  </td>
                  <td class="num mono">{{ int(row.open_defect_count) }}</td>
                  <td class="num mono">{{ int(row.sla_breach_count) }}</td>
                  <td class="num mono">{{ row.uptime_pct_30d === null || row.uptime_pct_30d === undefined ? '—' : dec(row.uptime_pct_30d, 1) + '%' }}</td>
                  <td class="num mono">{{ dec(row.mtbf_hours, 1) }}</td>
                  <td class="mono">{{ shortTime(row.last_event_time) }}</td>
                  <td>
                    <button class="btn btn-secondary btn-xs" @click.stop="openDevice(row.device_code)">
                      {{ t('qa.fac.lk.viewDevice') }}
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </section>

      <!-- ---------- ③ 特殊设施数据链接（9 类区块） ---------- -->
      <section v-else class="qf-panel card" data-role="fac-panel-links">
        <div v-if="lkLoading && !links.length" class="state-box">{{ t('qa.common.loading') }}</div>

        <div v-else-if="lkError" class="state-box err" role="alert">
          <p class="state-title">{{ t('qa.fac.loadFailed', { msg: lkError }) }}</p>
          <button class="btn btn-primary btn-sm" @click="loadLinks(true)">{{ t('qa.common.retry') }}</button>
        </div>

        <div v-else class="lk-scroll">
          <section
            v-for="g in links"
            :key="g.device_type"
            class="lk-group"
            data-role="fac-links-group"
            :data-device-type="g.device_type"
            :data-group="g.group"
          >
            <div class="lk-head">
              <b class="lk-title" data-role="fac-links-title">{{ dash(g.title || g.device_type_name) }}</b>
              <span class="lk-sub muted">{{ dash(g.device_type_name) }} · {{ g.device_type }}</span>
              <span class="chip">{{ t('qa.fac.lk.devices', { n: int(g.count || (g.items || []).length) }) }}</span>
              <span v-if="g.metric_name" class="chip">{{ metricLabel(g.metric) }}</span>
            </div>

            <!-- 路灯杆 / 馈电柱 / 四类车流检测：带 series 折线 -->
            <div v-if="g.group === 'light' || g.group === 'power' || g.group === 'traffic'" class="lk-list">
              <div
                v-for="it in (g.items || [])"
                :key="it.device_code"
                class="lk-item"
                data-role="fac-links-item"
                :data-device-code="it.device_code"
              >
                <div class="lk-item-head">
                  <span class="mono lk-code">{{ it.device_code }}</span>
                  <span class="st-dot" :style="{ background: STATUS_COLOR[it.status] || '#94a3b8' }" aria-hidden="true"></span>
                  <span class="chip-sm">{{ statusLabel(it.status, it.status_name) }}</span>
                  <span class="muted">{{ dash(it.road_name) }} {{ dash(it.stake) }}</span>
                </div>
                <div class="lk-item-body">
                  <svg class="spark" :width="120" :height="26" :aria-label="t('qa.fac.lk.series', { n: (it.series || []).length })">
                    <polyline v-if="seriesBox(it.series).points" :points="seriesBox(it.series).points" fill="none" stroke="#2563eb" stroke-width="1.4" />
                  </svg>
                  <span v-if="(it.open_defect_count || 0) > 0" class="chip-sm warn">{{ t('qa.fac.st.col.openDefect') }} {{ int(it.open_defect_count) }}</span>
                  <span class="lk-sum muted" data-role="fac-links-summary">{{ sumText(it) }}</span>
                  <button class="btn btn-secondary btn-xs" @click="openDevice(it.device_code)">{{ t('qa.fac.lk.viewDevice') }}</button>
                </div>
              </div>
              <p v-if="!(g.items || []).length" class="muted">{{ t('qa.fac.lk.empty') }}</p>
            </div>

            <!-- CCTV / PTZ：stream_url 直接 <img> 展示（后端 No-Auth 静态快照） -->
            <div v-else-if="g.group === 'camera'" class="cam-grid">
              <figure
                v-for="it in (g.items || [])"
                :key="it.device_code"
                class="cam-box"
                data-role="fac-camera-item"
                :data-device-code="it.device_code"
              >
                <img
                  v-if="it.stream_url"
                  class="cam-img"
                  data-role="fac-cctv-img"
                  :src="mediaUrl(it.stream_url)"
                  :alt="`${it.device_code} · ${t('qa.fac.lk.camera')}`"
                  referrerpolicy="no-referrer"
                  @error="onMediaError(it.stream_url)"
                />
                <div v-else class="cam-ph">{{ t('qa.fac.lk.snapshotFailed') }}</div>
                <figcaption class="cam-cap">
                  <span class="mono">{{ it.device_code }}</span>
                  <span class="chip-sm">{{ statusLabel(it.status, it.status_name) }}</span>
                  <span class="muted">{{ dash(it.road_name) }} {{ dash(it.stake) }}</span>
                  <span v-if="it.ptz_capable" class="chip-sm ptz" data-role="fac-ptz-badge">
                    {{ t('qa.fac.lk.ptz') }} · {{ t('qa.fac.lk.ptzPresets', { n: int(it.preset_count) }) }}
                  </span>
                  <button class="btn btn-secondary btn-xs" @click="openDevice(it.device_code)">{{ t('qa.fac.lk.viewDevice') }}</button>
                </figcaption>
              </figure>
              <p v-if="!(g.items || []).length" class="muted">{{ t('qa.fac.lk.empty') }}</p>
            </div>

            <!-- 车牌识别：recent_plates 表格（接口恒返回最近 20 条，全部渲染） -->
            <div v-else-if="g.group === 'plate'" class="plate-box">
              <div class="lk-item-head">
                <b>{{ t('qa.fac.lk.platesTitle', { n: int(plateRows.length) }) }}</b>
                <span class="muted">{{ dash(g.device_type_name) }}</span>
              </div>
              <div v-if="plateRows.length" class="table-scroll plate-scroll" data-role="fac-plate-table">
                <table class="table qf-table">
                  <thead>
                    <tr>
                      <th>{{ t('qa.fac.pl.col.plate') }}</th>
                      <th>{{ t('qa.fac.pl.col.country') }}</th>
                      <th>{{ t('qa.fac.pl.col.vehicle') }}</th>
                      <th class="num">{{ t('qa.fac.pl.col.lane') }}</th>
                      <th class="num">{{ t('qa.fac.pl.col.speed') }}</th>
                      <th class="num">{{ t('qa.fac.pl.col.confidence') }}</th>
                      <th>{{ t('qa.fac.pl.col.time') }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(p, i) in plateRows" :key="`${p.plate}-${p.recognize_time}-${i}`" data-role="fac-plate-row">
                      <td class="mono">{{ p.plate }}</td>
                      <td>{{ countryLabel(p.plate_country) }} <span class="muted mono">{{ p.plate_country }}</span></td>
                      <td>{{ vehicleLabel(p.vehicle_type) }}</td>
                      <td class="num mono">{{ dash(p.lane) }}</td>
                      <td class="num mono">{{ dec(p.speed_kmh, 1) }}</td>
                      <td class="num mono">{{ dec(p.confidence, 4) }}</td>
                      <td class="mono">{{ shortTime(p.recognize_time) }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <p v-else class="muted">{{ t('qa.fac.lk.plate.empty') }}</p>

              <div class="lk-list plate-devices">
                <div v-for="it in (g.items || [])" :key="it.device_code" class="lk-item" data-role="fac-links-item" :data-device-code="it.device_code">
                  <div class="lk-item-head">
                    <span class="mono lk-code">{{ it.device_code }}</span>
                    <span class="chip-sm">{{ statusLabel(it.status, it.status_name) }}</span>
                    <span class="muted">{{ dash(it.road_name) }} {{ dash(it.stake) }}</span>
                    <button class="btn btn-secondary btn-xs" @click="openDevice(it.device_code)">{{ t('qa.fac.lk.viewDevice') }}</button>
                  </div>
                </div>
              </div>
            </div>

            <!-- 兜底：其它分组 -->
            <div v-else class="lk-list">
              <div v-for="it in (g.items || [])" :key="it.device_code" class="lk-item" data-role="fac-links-item">
                <div class="lk-item-head">
                  <span class="mono lk-code">{{ it.device_code }}</span>
                  <span class="muted">{{ dash(it.road_name) }} {{ dash(it.stake) }}</span>
                  <button class="btn btn-secondary btn-xs" @click="openDevice(it.device_code)">{{ t('qa.fac.lk.viewDevice') }}</button>
                </div>
              </div>
            </div>
          </section>
        </div>
      </section>

      <!-- ---------- 设备详情抽屉（点任一设备） ---------- -->
      <aside v-if="deviceOpen" class="qf-drawer card" data-role="fac-device-drawer">
        <div class="dw-head">
          <h3 class="dw-title">{{ t('qa.fac.dev.title') }}</h3>
          <button class="op-btn" :title="t('qa.common.close')" :aria-label="t('qa.common.close')" @click="closeDevice">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
            </svg>
          </button>
        </div>

        <div class="dw-scroll">
          <p v-if="deviceLoading" class="muted">{{ t('qa.common.loading') }}</p>

          <div v-else-if="deviceError" class="state-box err" role="alert">
            <p class="state-title">{{ t('qa.fac.loadFailed', { msg: deviceError }) }}</p>
            <button class="btn btn-primary btn-sm" @click="openDevice(deviceCode)">{{ t('qa.common.retry') }}</button>
          </div>

          <template v-else-if="deviceLedger">
            <div class="dw-sub">{{ t('qa.fac.dev.ledger') }}</div>
            <dl class="dw-grid">
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.code') }}</dt><dd class="mono">{{ deviceLedger.device_code }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.type') }}</dt><dd>{{ dash(deviceLedger.device_type_name) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.road') }}</dt><dd>{{ dash(deviceLedger.road_name) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.segment') }}</dt><dd class="mono">{{ dash(deviceLedger.segment_code) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.stake') }}</dt><dd class="mono">{{ dash(deviceLedger.stake) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.status') }}</dt><dd>{{ statusLabel(deviceLedger.status, deviceLedger.status_name) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.openDefect') }}</dt><dd class="mono">{{ int(deviceLedger.open_defect_count) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.slaBreach') }}</dt><dd class="mono">{{ int(deviceLedger.sla_breach_count) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.uptime') }}</dt><dd class="mono">{{ deviceLedger.uptime_pct_30d === null || deviceLedger.uptime_pct_30d === undefined ? '—' : dec(deviceLedger.uptime_pct_30d, 1) + '%' }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.mtbf') }}</dt><dd class="mono">{{ dec(deviceLedger.mtbf_hours, 1) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.municipality') }}</dt><dd>{{ dash(deviceLedger.municipality) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.provider') }}</dt><dd>{{ dash(deviceLedger.provider) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.manufacturer') }}</dt><dd>{{ dash(deviceLedger.manufacturer) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.model') }}</dt><dd>{{ dash(deviceLedger.model) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.installDate') }}</dt><dd class="mono">{{ dash(deviceLedger.install_date) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.ip') }}</dt><dd class="mono">{{ dash(deviceLedger.ip_address) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.lonlat') }}</dt><dd class="mono">{{ latlon(deviceLedger.longitude, deviceLedger.latitude) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.lastEvent') }}</dt><dd class="mono">{{ shortTime(deviceLedger.last_event_time) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.fac.dev.f.lastHeartbeat') }}</dt><dd class="mono">{{ shortTime(deviceLedger.last_heartbeat) }}</dd></div>
            </dl>

            <div class="dw-sub">{{ t('qa.fac.dev.telemetry') }}</div>
            <div v-if="telemetry.length" class="tel-list" data-role="fac-telemetry">
              <div v-for="[code, series] in telemetry" :key="code" class="tel-box" :data-metric="code">
                <div class="tel-head">
                  <b>{{ metricLabel(code) }}</b>
                  <span class="muted">{{ (series[0] || {}).unit ? unitText((series[0] || {}).unit) : '' }} · {{ t('qa.fac.lk.series', { n: (series || []).length }) }}</span>
                </div>
                <svg class="spark big" width="260" height="72" :aria-label="metricLabel(code)">
                  <polyline v-if="seriesBox(series, 260, 72).points" :points="seriesBox(series, 260, 72).points" fill="none" stroke="#2563eb" stroke-width="1.6" />
                </svg>
                <div class="tel-axis muted">
                  <span>{{ shortDay((series[0] || {}).ts) }}</span>
                  <span>{{ shortDay((series[series.length - 1] || {}).ts) }}</span>
                </div>
              </div>
            </div>
            <p v-else class="muted" data-role="fac-telemetry">{{ t('qa.fac.dev.noTelemetry') }}</p>

            <div class="dw-sub">{{ t('qa.fac.dev.events') }}</div>
            <div v-if="deviceEvents.length" class="table-scroll" data-role="fac-events">
              <table class="table qf-table">
                <thead>
                  <tr>
                    <th>{{ t('qa.fac.dev.col.eventType') }}</th>
                    <th>{{ t('qa.fac.dev.col.severity') }}</th>
                    <th>{{ t('qa.fac.dev.col.time') }}</th>
                    <th>{{ t('qa.fac.dev.col.detail') }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(e, i) in deviceEvents" :key="i" data-role="fac-event-row">
                    <td>{{ evTypeLabel(e.event_type) }}</td>
                    <td>{{ sevLabel(e.severity) }}</td>
                    <td class="mono">{{ shortTime(e.event_time) }}</td>
                    <td class="cell-wrap">{{ free(e.detail) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-else class="muted" data-role="fac-events">{{ t('qa.fac.dev.noEvents') }}</p>

            <template v-if="devicePlates.length">
              <div class="dw-sub">{{ t('qa.fac.lk.platesTitle', { n: int(devicePlates.length) }) }}</div>
              <div class="table-scroll">
                <table class="table qf-table">
                  <thead>
                    <tr>
                      <th>{{ t('qa.fac.pl.col.plate') }}</th>
                      <th>{{ t('qa.fac.pl.col.country') }}</th>
                      <th>{{ t('qa.fac.pl.col.vehicle') }}</th>
                      <th class="num">{{ t('qa.fac.pl.col.speed') }}</th>
                      <th>{{ t('qa.fac.pl.col.time') }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(p, i) in devicePlates" :key="i">
                      <td class="mono">{{ p.plate }}</td>
                      <td>{{ countryLabel(p.plate_country) }}</td>
                      <td>{{ vehicleLabel(p.vehicle_type) }}</td>
                      <td class="num mono">{{ dec(p.speed_kmh, 1) }}</td>
                      <td class="mono">{{ shortTime(p.recognize_time) }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </template>
          </template>
        </div>
      </aside>
    </div>

    <p class="page-foot muted">
      {{ t('qa.common.tenant') }}{{ t('qa.common.sep') }}{{ tenantCode }} · /api/v1/qa/facility/inventory · status · links · device
    </p>
  </div>
</template>

<style scoped>
/* 布局规范：根元素占满 .content，四周 20px，整页不滚动（内部滚动） */
.qf-page {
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

.qf-head { flex-shrink: 0; padding: 12px 14px; }
.head-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.head-left { min-width: 0; }
.qf-title { font-family: var(--font-heading); font-size: 18px; margin: 0 0 4px; }
.qf-desc { font-size: 12.5px; margin: 0; line-height: 1.5; }
.head-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.badge-src { background: #e0e7ff; color: #3730a3; border: 1px solid #c7d2fe; }

.tabs { display: inline-flex; gap: 4px; padding: 3px; background: var(--color-muted); border-radius: 9px; margin-top: 10px; }
.tab {
  padding: 5px 14px; border: none; border-radius: 7px; font-size: 13px; font-weight: 600;
  background: transparent; color: var(--color-muted-foreground); cursor: pointer; font-family: inherit;
}
.tab:hover { color: var(--color-primary); }
.tab.is-active { background: var(--color-card); color: var(--color-primary); box-shadow: var(--shadow-sm); }

/* ---------------- 主体 ---------------- */
.qf-body { flex: 1; min-height: 0; display: flex; gap: 12px; }
.qf-panel { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; padding: 10px 12px; }
.table-scroll { flex: 1; min-height: 0; overflow: auto; }
.qf-table { width: 100%; font-size: 12.5px; }
.qf-table th { position: sticky; top: 0; z-index: 1; background: var(--color-card); white-space: nowrap; }
.qf-table td { white-space: nowrap; }
.qf-table .num { text-align: right; }
.qf-row { cursor: pointer; }
.qf-row:hover { background: var(--color-muted); }
.cell-wrap { max-width: 220px; white-space: normal !important; line-height: 1.4; }
.btn-xs { padding: 3px 8px; font-size: 11.5px; }

/* 统计 / 分布条 */
.stat-bar {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 6px 0; flex-shrink: 0;
}
.stat-total { font-size: 13px; }
.stat-group { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.sum-label { font-size: 12px; color: var(--color-muted-foreground); }
.chip {
  font-size: 11.5px; padding: 2px 8px; border-radius: 999px; white-space: nowrap;
  background: var(--color-muted); border: 1px solid var(--color-border);
}
.chip-sm {
  font-size: 11px; padding: 1px 6px; border-radius: 999px; white-space: nowrap;
  background: var(--color-muted); border: 1px solid var(--color-border); color: var(--color-muted-foreground);
}
.chip-sm.warn { background: #fffbeb; border-color: #fde68a; color: #92400e; }
.chip-sm.ptz { background: #eef2ff; border-color: #c7d2fe; color: #3730a3; }
.st-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; margin-inline-end: 4px; }

.status-cards { display: flex; align-items: stretch; gap: 10px; flex-wrap: wrap; flex-shrink: 0; }
.status-card {
  min-width: 132px; display: flex; flex-direction: column; gap: 2px;
  border: 2px solid var(--color-border); border-radius: var(--radius-md); padding: 8px 12px;
}
.st-label { font-size: 12px; font-weight: 600; }
.st-value { font-size: 22px; line-height: 1.1; }
.status-note { font-size: 11px; align-self: center; max-width: 320px; line-height: 1.4; }

/* ---------------- 特殊设施数据链接 ---------------- */
.lk-scroll { flex: 1; min-height: 0; overflow-y: auto; padding-right: 2px; }
.lk-group { border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 8px 10px; margin-bottom: 10px; }
.lk-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding-bottom: 6px; border-bottom: 1px dashed var(--color-border); }
.lk-title { font-size: 13px; }
.lk-sub { font-size: 11.5px; }
.lk-list { display: flex; flex-direction: column; gap: 4px; margin-top: 6px; }
.lk-item { border-bottom: 1px dashed var(--color-border); padding: 4px 0; }
.lk-item:last-child { border-bottom: none; }
.lk-item-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; }
.lk-code { font-size: 11.5px; }
.lk-item-body { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 2px; }
.lk-sum { font-size: 11.5px; }
.spark { display: block; background: var(--color-muted); border-radius: 4px; }
.spark.big { width: 100%; max-width: 100%; height: 72px; }

.cam-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 10px; margin-top: 8px; }
.cam-box { margin: 0; border: 1px solid var(--color-border); border-radius: var(--radius-md); overflow: hidden; }
.cam-img { display: block; width: 100%; height: 118px; object-fit: cover; background: var(--color-muted); }
.cam-ph {
  height: 118px; display: flex; align-items: center; justify-content: center;
  background: var(--color-muted); color: var(--color-muted-foreground); font-size: 11.5px;
}
.cam-cap { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 5px 7px; font-size: 11px; }

.plate-box { margin-top: 8px; }
.plate-scroll { max-height: 320px; }
.plate-devices { margin-top: 8px; }

/* ---------------- 设备抽屉 ---------------- */
.qf-drawer {
  width: 460px; flex-shrink: 0; min-height: 0;
  display: flex; flex-direction: column; padding: 12px 14px;
}
.dw-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-shrink: 0; }
.dw-title { font-size: 14.5px; margin: 0; }
.op-btn {
  width: 26px; height: 26px; flex-shrink: 0; display: flex; align-items: center; justify-content: center;
  border: 1px solid transparent; background: transparent; border-radius: 6px;
  cursor: pointer; color: var(--color-muted-foreground);
}
.op-btn:hover { border-color: var(--color-border); color: var(--color-primary); background: var(--color-muted); }
.dw-scroll { flex: 1; min-height: 0; overflow-y: auto; scrollbar-width: thin; padding-right: 2px; }
.dw-sub {
  font-size: 12.5px; font-weight: 700; margin: 12px 0 6px;
  padding-bottom: 4px; border-bottom: 1px solid var(--color-border);
}
.dw-grid { margin: 0; }
.dw-line { display: flex; gap: 8px; font-size: 12px; padding: 3px 0; border-bottom: 1px dashed var(--color-border); }
.dw-line dt { width: 100px; flex-shrink: 0; color: var(--color-muted-foreground); margin: 0; }
.dw-line dd { margin: 0; min-width: 0; word-break: break-word; }

.tel-list { display: flex; flex-direction: column; gap: 8px; }
.tel-box { border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 6px 8px; }
.tel-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; font-size: 12px; }
.tel-axis { display: flex; align-items: center; justify-content: space-between; font-size: 10.5px; }

/* 状态框 */
.state-box {
  padding: 26px 18px; text-align: center; margin: 12px;
  border: 1px dashed var(--color-border); border-radius: var(--radius-lg);
  background: var(--color-card); font-size: 13px; line-height: 1.7;
}
.state-title { font-size: 14px; font-weight: 700; margin: 0 0 6px; }
.state-box.err { border-style: solid; border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }

.page-foot { flex-shrink: 0; font-size: 11px; margin: 0; }

@media (max-width: 1280px) {
  .qf-body { flex-direction: column; overflow-y: auto; }
  .qf-panel { min-height: 46vh; }
  .qf-drawer { width: 100%; max-height: 60vh; flex-shrink: 1; }
}
</style>
