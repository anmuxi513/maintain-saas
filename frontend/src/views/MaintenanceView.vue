<script setup>
/* ============================================================
   卡塔尔养护决策大屏 · 养护历史（/maintenance）
   ------------------------------------------------------------
   数据源（契约 docs/卡塔尔大屏-API契约-阶段7.md 第 2 / 3 节）：
     · GET /api/v1/qa/maintenance-history  列表 + summary(type_dist/status_dist/total_amount)
     · GET /api/v1/qa/maintenance-order    单工单：flow[] + items[] + resources{四类} + cost
   三语：
     · 接口按 ?lang= 解析的 *_name 字段**直接用**（order_type_name / status_name /
       main_disease_name / plan_type_name / unit_name …）；
     · 接口**不解析**的自由文本（流转 operate_name/remark/handle_result、资源名、工艺名）
       走词条表 qa.val.*（qa/i18n/views/qatar.js），EN/AR 下不留中文残留；
     · 方案名由 disease_name + plan_type_name 拼装（后端 plan_name 是中文自由文本）。
   布局：遵循 docs/前端页面布局规范.md（根元素 flex:1 + padding:20px，内部滚动）。
   ============================================================ */
import { computed, onMounted, ref, watch } from 'vue'

import { API_BASE as API } from '../apiBase'
import { bizT as t, locale } from '../i18n/business'
import {
  qaPlanLabel, QA_METHOD_KEYS, QA_RESOURCE_KEYS, QA_SPEC_PREFIX, QA_UNIT_KEYS, QA_VALUE_KEYS,
} from '../i18n/views/qatar'

/* ============================================================
   0. 通用：取数 / 格式化 / 原值词条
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

/** 整数千分位（固定 en-US，避免不同语言下数字形态跳变） */
const int = (n) => (n === null || n === undefined || n === '' ? '—' : Number(n).toLocaleString('en-US'))
/** 金额：两位小数 + 千分位（单位 QAR） */
const money = (n) => (n === null || n === undefined || n === '' ? '—'
  : Number(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
const dec = (n, d = 1) => (n === null || n === undefined || n === '' ? '—' : Number(n).toFixed(d))
const dash = (v) => (v === null || v === undefined || v === '' ? '—' : v)
/** ISO → YYYY-MM-DD HH:mm（只做展示裁剪，不做时区换算） */
const shortTime = (ts) => (ts ? String(ts).replace('T', ' ').slice(0, 16) : '—')

/** 后端原值 → 当前语言词条（词条表里没有的原样返回，绝不丢值） */
const free = (v) => {
  if (v === null || v === undefined || v === '') return '—'
  const key = QA_VALUE_KEYS[v]

  return key ? t(key) : String(v)
}
/** 工艺名（词条优先，未收录原样返回） */
const methodLabel = (v) => {
  if (!v) return '—'
  const key = QA_METHOD_KEYS[v]

  return key ? t(key) : String(v)
}
/** 资源名 */
const resName = (v) => {
  if (!v) return '—'
  const key = QA_RESOURCE_KEYS[v]

  return key ? t(key) : String(v)
}
/** 规格：后端为「卡塔尔养护标准 + 资源名」拼串（不随 lang 变），这里按语种重组 */
const specLabel = (row) => {
  const spec = String(row.spec || '')

  if (!spec) return row.resource_name ? `${t('qa.spec.prefix')} ${resName(row.resource_name)}` : '—'
  if (spec.startsWith(QA_SPEC_PREFIX)) return `${t('qa.spec.prefix')} ${resName(row.resource_name)}`

  return free(spec)
}

/** 状态 / 类型：接口给了 *_name 就用接口的，没给才回落到词条（枚举显示名不硬编码中文） */
const statusName = (row) => row.status_name || (row.status ? t(`qa.enum.status.${row.status}`) : '—')
const typeName = (row) => row.order_type_name || (row.order_type ? t(`qa.enum.orderType.${row.order_type}`) : '—')

/** 方案名：后端 plan_name 是中文自由文本 → 用「病种 + 型别」（两者都随 lang 解析）重拼 */
const planLabel = (row) => qaPlanLabel(row, t, locale.value)

/** 单位：优先 unit_name（接口按 lang 解析），其次 unit code 词条，最后原值 */
const unitLabel = (row) => {
  if (!row) return '—'
  if (row.unit_name) return row.unit_name
  const code = row.unit

  if (!code) return '—'
  const key = QA_UNIT_KEYS[code]

  return key ? t(key) : String(code)
}

/** 工单来源（接口回 code，无 *_name） */
const sourceLabel = (row) => {
  if (!row || !row.source) return '—'

  return t(`qa.src.${row.source}`) === `qa.src.${row.source}` ? row.source : t(`qa.src.${row.source}`)
}

/* ============================================================
   1. 租户（默认 qa-demo，跨页记住）
   ============================================================ */
const TENANT_KEY = 'qa.tenant'
const DEFAULT_TENANT = 'qa-demo'
const readSavedTenant = () => {
  try { return localStorage.getItem(TENANT_KEY) || '' } catch { return '' }
}
const tenantCode = ref(readSavedTenant() || DEFAULT_TENANT)

/* ============================================================
   2. 列表 + 筛选 + 汇总
   ============================================================ */
const PAGE_SIZES = [50, 100, 200, 500]
const filters = ref({ road: '', type: '', status: '', limit: 100 })

const rows = ref([])
const total = ref(0)
const summary = ref(null)
const roads = ref([])
const loading = ref(false)
const error = ref('')

/** 道路下拉的候选：一次取全量（236 条 < 上限 500）去重，不受当前筛选影响 */
async function loadRoads() {
  try {
    const data = await req(`/qa/maintenance-history?${qs({
      tenant_code: tenantCode.value, lang: locale.value, limit: 500, offset: 0,
    })}`)

    const names = Array.from(new Set((data.items || []).map((i) => i.road_name).filter(Boolean)))

    roads.value = names.sort((a, b) => a.localeCompare(b))
  } catch {
    /* 道路候选取不到不影响列表（下拉里保持「全部道路」） */
  }
}

async function loadList() {
  loading.value = true
  error.value = ''
  try {
    const data = await req(`/qa/maintenance-history?${qs({
      tenant_code: tenantCode.value,
      lang: locale.value,
      road_name: filters.value.road,
      order_type: filters.value.type,
      status: filters.value.status,
      limit: filters.value.limit,
      offset: 0,
    })}`)

    rows.value = (data && data.items) || []
    total.value = Number((data && data.total) || 0)
    summary.value = (data && data.summary) || null
  } catch (e) {
    error.value = e.message
    rows.value = []
  } finally {
    loading.value = false
  }
}

async function refreshAll() {
  await Promise.all([loadRoads(), loadList()])
}

watch(filters, () => loadList(), { deep: true })
// 切语言 → 用新 lang 重新取数（接口的 *_name 是服务端按 lang 解析的）
watch(locale, () => {
  loadList()
  if (detail.value) openDetail(selectedRow.value)
})

/** summary 的四类类型分布（后端给了 order_type_name，优先用它） */
const typeDist = computed(() => {
  const byType = (summary.value && summary.value.by_type) || []

  if (byType.length) return byType.map((x) => ({ key: x.order_type, label: x.order_type_name || t(`qa.enum.orderType.${x.order_type}`), n: x.count }))

  return Object.entries((summary.value && summary.value.type_dist) || {})
    .map(([k, n]) => ({ key: k, label: t(`qa.enum.orderType.${k}`), n }))
})

/** 六种状态恒列（接口只回有数据的 3 种，且 status_dist 无名称 → 词条补充） */
const STATUS_CODES = ['open', 'dispatched', 'repairing', 'repaired', 'verified', 'closed']
const statusDist = computed(() => {
  const dist = (summary.value && summary.value.status_dist) || {}

  return STATUS_CODES.map((code) => ({ key: code, label: t(`qa.enum.status.${code}`), n: dist[code] || 0 }))
})

const totalAmount = computed(() => (summary.value ? summary.value.total_amount : null))

/* ============================================================
   3. 工单详情抽屉（流转时间线 + 明细 + 四类资源 + 造价）
   ============================================================ */
const RESOURCE_TYPES = [
  { key: 'material', labelKey: 'qa.resType.material' },
  { key: 'machine', labelKey: 'qa.resType.machine' },
  { key: 'labor', labelKey: 'qa.resType.labor' },
  { key: 'tool', labelKey: 'qa.resType.tool' },
]

const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
const selectedRow = ref(null)
const selectedNo = ref('')

async function openDetail(row) {
  if (!row || !row.order_no) return
  selectedRow.value = row
  selectedNo.value = row.order_no
  detailLoading.value = true
  detailError.value = ''
  try {
    detail.value = await req(`/qa/maintenance-order?${qs({
      tenant_code: tenantCode.value, order_no: row.order_no, lang: locale.value,
    })}`)
  } catch (e) {
    detailError.value = e.message
    detail.value = null
  } finally {
    detailLoading.value = false
  }
}

function closeDetail() {
  detail.value = null
  detailError.value = ''
  selectedNo.value = ''
  selectedRow.value = null
}

const flow = computed(() => {
  const list = ((detail.value || {}).flow) || []

  return list.slice().sort((a, b) => Number(a.seq || 0) - Number(b.seq || 0))
})
const items = computed(() => ((detail.value || {}).items) || [])
const resources = computed(() => ((detail.value || {}).resources) || {})
const resRows = (key) => (Array.isArray(resources.value[key]) ? resources.value[key] : [])
const detailOrder = computed(() => (detail.value || {}).order || null)
const cost = computed(() => (detail.value || {}).cost || null)

onMounted(refreshAll)
</script>

<template>
  <div class="qm-page" :dir="locale === 'ar' ? 'rtl' : 'ltr'" data-role="qa-maintenance">
    <!-- ============ 头部：标题 + 筛选 + 汇总条 ============ -->
    <header class="qm-head card">
      <div class="head-row">
        <div class="head-left">
          <h2 class="qm-title" data-role="maint-title">{{ t('qa.maint.title') }}</h2>
          <p class="qm-desc muted">{{ t('qa.maint.desc') }}</p>
        </div>
        <div class="head-right">
          <span class="badge badge-src mono">{{ tenantCode }}</span>
          <button class="btn btn-secondary btn-sm" :disabled="loading" data-role="maint-refresh" @click="refreshAll">
            {{ loading ? t('qa.common.refreshing') : t('qa.common.refresh') }}
          </button>
        </div>
      </div>

      <div class="filter-row">
        <label class="pick">
          <span class="pick-label">{{ t('qa.maint.filterRoad') }}</span>
          <select v-model="filters.road" class="input sel" data-role="maint-filter-road" :aria-label="t('qa.maint.filterRoad')">
            <option value="">{{ t('qa.maint.allRoads') }}</option>
            <option v-for="r in roads" :key="r" :value="r">{{ r }}</option>
          </select>
        </label>
        <label class="pick">
          <span class="pick-label">{{ t('qa.maint.filterType') }}</span>
          <select v-model="filters.type" class="input sel" data-role="maint-filter-type" :aria-label="t('qa.maint.filterType')">
            <option value="">{{ t('qa.maint.allTypes') }}</option>
            <option value="disease_repair">{{ t('qa.enum.orderType.disease_repair') }}</option>
            <option value="routine">{{ t('qa.enum.orderType.routine') }}</option>
            <option value="preventive">{{ t('qa.enum.orderType.preventive') }}</option>
            <option value="overlay">{{ t('qa.enum.orderType.overlay') }}</option>
          </select>
        </label>
        <label class="pick">
          <span class="pick-label">{{ t('qa.maint.filterStatus') }}</span>
          <select v-model="filters.status" class="input sel" data-role="maint-filter-status" :aria-label="t('qa.maint.filterStatus')">
            <option value="">{{ t('qa.maint.allStatus') }}</option>
            <option v-for="c in STATUS_CODES" :key="c" :value="c">{{ t(`qa.enum.status.${c}`) }}</option>
          </select>
        </label>
        <label class="pick">
          <span class="pick-label">{{ t('qa.maint.filterLimit') }}</span>
          <select v-model.number="filters.limit" class="input sel narrow" :aria-label="t('qa.maint.filterLimit')">
            <option v-for="s in PAGE_SIZES" :key="s" :value="s">{{ s }}</option>
          </select>
        </label>
        <span class="filter-gap"></span>
        <span class="count muted" data-role="maint-count">
          {{ t('qa.maint.matched', { total: int(total), taken: int(rows.length) }) }}
        </span>
      </div>

      <!-- 汇总条：type_dist / status_dist / total_amount -->
      <div class="sum-row" data-role="maint-summary">
        <div class="sum-group">
          <span class="sum-label">{{ t('qa.maint.typeDist') }}</span>
          <span v-for="x in typeDist" :key="x.key" class="chip" :data-type="x.key">{{ x.label }} {{ int(x.n) }}</span>
        </div>
        <div class="sum-group">
          <span class="sum-label">{{ t('qa.maint.statusDist') }}</span>
          <span v-for="x in statusDist" :key="x.key" class="chip" :data-status="x.key">{{ x.label }} {{ int(x.n) }}</span>
        </div>
        <div class="sum-group">
          <span class="sum-label">{{ t('qa.maint.totalAmount') }}</span>
          <b class="sum-amount mono" data-role="maint-total-amount">{{ money(totalAmount) }} QAR</b>
        </div>
      </div>
    </header>

    <!-- ============ 主体：列表 + 详情抽屉 ============ -->
    <div class="qm-body">
      <section class="qm-list card">
        <div v-if="loading && !rows.length" class="state-box">{{ t('qa.maint.loading') }}</div>

        <div v-else-if="error" class="state-box err" role="alert">
          <p class="state-title">{{ t('qa.maint.loadFailed', { msg: error }) }}</p>
          <button class="btn btn-primary btn-sm" :disabled="loading" @click="loadList">
            {{ loading ? t('qa.common.retrying') : t('qa.common.retry') }}
          </button>
        </div>

        <div v-else-if="!rows.length" class="state-box">
          <p class="state-title">{{ t('qa.maint.empty') }}</p>
          <p class="state-sub muted">{{ t('qa.maint.emptyHint') }}</p>
        </div>

        <div v-else class="table-scroll">
          <table class="table qm-table">
            <thead>
              <tr>
                <th>{{ t('qa.maint.col.orderNo') }}</th>
                <th>{{ t('qa.maint.col.type') }}</th>
                <th>{{ t('qa.maint.col.road') }}</th>
                <th>{{ t('qa.maint.col.stake') }}</th>
                <th class="num">{{ t('qa.maint.col.length') }}</th>
                <th class="num">{{ t('qa.maint.col.defects') }}</th>
                <th>{{ t('qa.maint.col.mainDisease') }}</th>
                <th>{{ t('qa.maint.col.plan') }}</th>
                <th class="num">{{ t('qa.maint.col.amount') }}</th>
                <th>{{ t('qa.maint.col.status') }}</th>
                <th>{{ t('qa.maint.col.planDate') }}</th>
                <th>{{ t('qa.maint.col.finishTime') }}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in rows"
                :key="row.order_no"
                class="qm-row"
                :class="{ 'is-active': selectedNo === row.order_no }"
                data-role="maint-row"
                :data-order-no="row.order_no"
                @click="openDetail(row)"
              >
                <td class="mono">{{ row.order_no }}</td>
                <td><span class="badge badge-type">{{ typeName(row) }}</span></td>
                <td>{{ dash(row.road_name) }}</td>
                <td class="mono">{{ row.stake_start }} ~ {{ row.stake_end }}</td>
                <td class="num mono">{{ dec(row.length_m, 1) }}</td>
                <td class="num mono">{{ int(row.defect_count) }}</td>
                <td>{{ dash(row.main_disease_name) }}</td>
                <td class="cell-wrap">{{ planLabel(row) }}</td>
                <td class="num mono">{{ money(row.amount) }}</td>
                <td><span class="badge badge-status">{{ statusName(row) }}</span></td>
                <td class="mono">{{ dash(row.plan_date) }}</td>
                <td class="mono">{{ shortTime(row.finish_time) }}</td>
                <td>
                  <button class="btn btn-secondary btn-xs" :aria-label="t('qa.maint.openDetail')" @click.stop="openDetail(row)">
                    {{ t('qa.maint.col.detail') }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- 工单详情抽屉 -->
      <aside v-if="selectedNo" class="qm-drawer card" data-role="maint-drawer">
        <div class="dw-head">
          <h3 class="dw-title">{{ t('qa.maint.drawer.title') }}</h3>
          <button class="op-btn" :title="t('qa.common.close')" :aria-label="t('qa.common.close')" @click="closeDetail">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
            </svg>
          </button>
        </div>

        <div class="dw-scroll">
          <p v-if="detailLoading" class="muted">{{ t('qa.common.loading') }}</p>

          <div v-else-if="detailError" class="state-box err" role="alert">
            <p class="state-title">{{ t('qa.maint.detailFailed', { msg: detailError }) }}</p>
            <button class="btn btn-primary btn-sm" @click="openDetail(selectedRow)">{{ t('qa.common.retry') }}</button>
          </div>

          <template v-else-if="detailOrder">
            <!-- ① 基本信息 -->
            <div class="dw-sub">{{ t('qa.maint.sec.basic') }}</div>
            <dl class="dw-grid" data-role="maint-basic">
              <div class="dw-line"><dt>{{ t('qa.maint.f.orderNo') }}</dt><dd class="mono">{{ detailOrder.order_no }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.type') }}</dt><dd>{{ typeName(detailOrder) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.source') }}</dt><dd>{{ sourceLabel(detailOrder) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.road') }}</dt><dd>{{ dash(detailOrder.road_name) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.segment') }}</dt><dd class="mono">{{ dash(detailOrder.segment_code) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.stake') }}</dt><dd class="mono">{{ detailOrder.stake_start }} ~ {{ detailOrder.stake_end }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.length') }}</dt><dd class="mono">{{ dec(detailOrder.length_m, 1) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.defects') }}</dt><dd class="mono">{{ int(detailOrder.defect_count) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.mainDisease') }}</dt><dd>{{ dash(detailOrder.main_disease_name) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.plan') }}</dt><dd>{{ planLabel(detailOrder) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.planType') }}</dt><dd>{{ dash(detailOrder.plan_type_name) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.qty') }}</dt><dd class="mono">{{ dec(detailOrder.quantity, 3) }} {{ unitLabel(detailOrder) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.amount') }}</dt><dd class="mono">{{ money(detailOrder.amount) }} QAR</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.status') }}</dt><dd>{{ statusName(detailOrder) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.priority') }}</dt><dd class="mono">{{ dash(detailOrder.priority) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.crew') }}</dt><dd>{{ dash(detailOrder.crew) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.org') }}</dt><dd>{{ dash(detailOrder.org_name) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.planDate') }}</dt><dd class="mono">{{ dash(detailOrder.plan_date) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.dispatch') }}</dt><dd class="mono">{{ shortTime(detailOrder.dispatch_time) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.finish') }}</dt><dd class="mono">{{ shortTime(detailOrder.finish_time) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.accept') }}</dt><dd class="mono">{{ shortTime(detailOrder.accept_time) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.pci') }}</dt><dd class="mono">{{ dec(detailOrder.pci_before, 1) }} → {{ dec(detailOrder.pci_after, 1) }}</dd></div>
              <div class="dw-line"><dt>{{ t('qa.maint.f.pqi') }}</dt><dd class="mono">{{ dec(detailOrder.pqi_before, 1) }} → {{ dec(detailOrder.pqi_after, 1) }}</dd></div>
            </dl>

            <!-- ② 处置流转时间线（flow[] 按 seq 排序） -->
            <div class="dw-sub">{{ t('qa.maint.sec.flow') }}</div>
            <ol v-if="flow.length" class="tl" data-role="maint-flow">
              <li v-for="f in flow" :key="f.seq" class="tl-item" data-role="maint-flow-item" :data-seq="f.seq">
                <span class="tl-dot" aria-hidden="true"></span>
                <div class="tl-body">
                  <div class="tl-row1">
                    <b class="tl-name">{{ free(f.operate_name) }}</b>
                    <span class="tl-time mono">{{ shortTime(f.operate_time) }}</span>
                  </div>
                  <div class="tl-row2 muted">
                    <span>{{ t('qa.maint.flow.handler') }}{{ t('qa.common.sep') }}{{ dash(f.handler_name) }}</span>
                    <span v-if="f.handle_result"> · {{ t('qa.maint.flow.result') }}{{ t('qa.common.sep') }}{{ free(f.handle_result) }}</span>
                    <span v-if="f.remark"> · {{ t('qa.maint.flow.remark') }}{{ t('qa.common.sep') }}{{ free(f.remark) }}</span>
                  </div>
                </div>
              </li>
            </ol>
            <p v-else class="muted" data-role="maint-flow">{{ t('qa.maint.flow.empty') }}</p>

            <!-- ③ 修复明细表 -->
            <div class="dw-sub">{{ t('qa.maint.sec.items') }}</div>
            <div v-if="items.length" class="dw-table-wrap" data-role="maint-items">
              <table class="table dw-table">
                <thead>
                  <tr>
                    <th>{{ t('qa.maint.items.defect') }}</th>
                    <th>{{ t('qa.maint.items.severity') }}</th>
                    <th>{{ t('qa.maint.items.stake') }}</th>
                    <th>{{ t('qa.maint.items.method') }}</th>
                    <th class="num">{{ t('qa.maint.items.qty') }}</th>
                    <th class="num">{{ t('qa.maint.items.amount') }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(it, i) in items" :key="it.defect_risk_id || i" data-role="maint-item-row">
                    <td>{{ dash(it.defect_type_name) }}</td>
                    <td>{{ dash(it.severity_name) }}</td>
                    <td class="mono">{{ dash(it.stake) }}</td>
                    <td class="cell-wrap">{{ methodLabel(it.method) }}</td>
                    <td class="num mono">{{ dec(it.quantity, 2) }} {{ it.unit_name || it.unit || '' }}</td>
                    <td class="num mono">{{ money(it.amount) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-else class="muted" data-role="maint-items">{{ t('qa.maint.items.empty') }}</p>

            <!-- ④ 资源投入四类分组（需求文档第 127 行硬要求：四组恒渲染，空组显示「无」） -->
            <div class="dw-sub">
              {{ t('qa.maint.sec.resources') }}
            </div>
            <div class="res-grid">
              <section
                v-for="rt in RESOURCE_TYPES"
                :key="rt.key"
                class="res-box"
                data-role="maint-res-group"
                :data-res-type="rt.key"
              >
                <div class="res-head">
                  <b>{{ t(rt.labelKey) }}</b>
                  <span class="muted">{{ t('qa.maint.res.count', { n: int(resRows(rt.key).length) }) }}</span>
                </div>
                <div v-if="resRows(rt.key).length" class="res-scroll">
                  <table class="table dw-table res-table">
                    <thead>
                      <tr>
                        <th>{{ t('qa.maint.res.name') }}</th>
                        <th>{{ t('qa.maint.res.spec') }}</th>
                        <th>{{ t('qa.maint.res.unit') }}</th>
                        <th class="num">{{ t('qa.maint.res.qty') }}</th>
                        <th class="num">{{ t('qa.maint.res.rate') }}</th>
                        <th class="num">{{ t('qa.maint.res.amount') }}</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr v-for="(r, i) in resRows(rt.key)" :key="i" data-role="maint-res-row">
                        <td>{{ resName(r.resource_name) }}</td>
                        <td class="cell-wrap">{{ specLabel(r) }}</td>
                        <td>{{ r.unit_name || r.unit || '—' }}</td>
                        <td class="num mono">{{ dec(r.quantity, 3) }}</td>
                        <td class="num mono">{{ money(r.unit_rate) }}</td>
                        <td class="num mono">{{ money(r.amount) }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <!-- 空组也必须出现在页面上（显示「无」而不是整块消失） -->
                <p v-else class="res-none muted" data-role="maint-res-none">{{ t('qa.maint.res.none') }}</p>
              </section>
            </div>

            <!-- ⑤ 造价构成 -->
            <div class="dw-sub">{{ t('qa.maint.sec.cost') }}</div>
            <div v-if="cost" class="cost-box" data-role="maint-cost">
              <div class="cost-line">
                <span>{{ t('qa.maint.cost.direct') }}</span>
                <b class="mono">{{ money(cost.direct_amount) }}</b>
              </div>
              <div class="cost-line">
                <span>{{ t('qa.maint.cost.indirect') }}<i class="muted"> ({{ dec((cost.indirect_rate || 0) * 100, 0) }}%)</i></span>
                <b class="mono">{{ money(cost.indirect_amount) }}</b>
              </div>
              <div class="cost-line total">
                <span>{{ t('qa.maint.cost.total') }}</span>
                <b class="mono">{{ money(cost.total_amount) }} {{ cost.currency || 'QAR' }}</b>
              </div>
              <div class="cost-line">
                <span>{{ t('qa.maint.cost.rate') }}</span>
                <b class="mono">{{ dec(cost.indirect_rate, 4) }}</b>
              </div>
              <div class="cost-grid" :aria-label="t('qa.maint.cost.byType')">
                <span class="cost-chip">{{ t('qa.resType.material') }} <b class="mono">{{ money(cost.material_amount) }}</b></span>
                <span class="cost-chip">{{ t('qa.resType.machine') }} <b class="mono">{{ money(cost.machine_amount) }}</b></span>
                <span class="cost-chip">{{ t('qa.resType.labor') }} <b class="mono">{{ money(cost.labor_amount) }}</b></span>
                <span class="cost-chip">{{ t('qa.resType.tool') }} <b class="mono">{{ money(cost.tool_amount) }}</b></span>
              </div>
            </div>
          </template>
        </div>
      </aside>
    </div>

    <p class="page-foot muted">
      {{ t('qa.common.tenant') }}{{ t('qa.common.sep') }}{{ tenantCode }} · /api/v1/qa/maintenance-history · /api/v1/qa/maintenance-order
    </p>
  </div>
</template>

<style scoped>
/* 布局规范：根元素占满 .content，四周 20px，整页不滚动（内部滚动） */
.qm-page {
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

.qm-head { flex-shrink: 0; padding: 12px 14px; }
.head-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.head-left { min-width: 0; }
.qm-title { font-family: var(--font-heading); font-size: 18px; margin: 0 0 4px; }
.qm-desc { font-size: 12.5px; margin: 0; line-height: 1.5; }
.head-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.badge-src { background: #e0e7ff; color: #3730a3; border: 1px solid #c7d2fe; }

.filter-row {
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--color-border);
}
.pick { display: inline-flex; align-items: center; gap: 6px; }
.pick-label { font-size: 12.5px; color: var(--color-muted-foreground); white-space: nowrap; }
.sel { font-size: 12.5px; padding: 6px 8px; cursor: pointer; max-width: 190px; }
.sel.narrow { max-width: 90px; }
.filter-gap { flex: 1; }
.count { font-size: 12px; }

.sum-row {
  display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
  margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--color-border);
}
.sum-group { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.sum-label { font-size: 12px; color: var(--color-muted-foreground); }
.chip {
  font-size: 11.5px; padding: 2px 8px; border-radius: 999px;
  background: var(--color-muted); border: 1px solid var(--color-border); white-space: nowrap;
}
.sum-amount { font-size: 13.5px; color: var(--color-primary); }

/* ---------------- 主体 ---------------- */
.qm-body { flex: 1; min-height: 0; display: flex; gap: 12px; }
.qm-list { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; padding: 8px 10px; }
.table-scroll { flex: 1; min-height: 0; overflow: auto; }
.qm-table { width: 100%; font-size: 12.5px; }
.qm-table th { position: sticky; top: 0; z-index: 1; background: var(--color-card); white-space: nowrap; }
.qm-table td { white-space: nowrap; }
.qm-table .num { text-align: right; }
.qm-row { cursor: pointer; }
.qm-row:hover { background: var(--color-muted); }
.qm-row.is-active { background: #eff6ff; }
.cell-wrap { max-width: 200px; white-space: normal !important; line-height: 1.4; }
.badge-type { background: #eef2ff; color: #3730a3; border: 1px solid #c7d2fe; font-size: 11.5px; }
.badge-status { background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; font-size: 11.5px; }
.btn-xs { padding: 3px 8px; font-size: 11.5px; }

/* ---------------- 抽屉 ---------------- */
.qm-drawer {
  width: 480px; flex-shrink: 0; min-height: 0;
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
.dw-line dt { width: 96px; flex-shrink: 0; color: var(--color-muted-foreground); margin: 0; }
.dw-line dd { margin: 0; min-width: 0; word-break: break-word; }

/* 流转时间线 */
.tl { list-style: none; margin: 0; padding: 0 0 0 6px; }
.tl-item { position: relative; display: flex; gap: 8px; padding: 0 0 10px 12px; border-left: 2px solid var(--color-border); }
.tl-item:last-child { border-left-color: transparent; padding-bottom: 0; }
.tl-dot {
  position: absolute; left: -6px; top: 4px; width: 9px; height: 9px; border-radius: 50%;
  background: var(--color-primary); box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.16);
}
.tl-body { min-width: 0; flex: 1; }
.tl-row1 { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.tl-name { font-size: 12.5px; }
.tl-time { font-size: 11.5px; color: var(--color-muted-foreground); }
.tl-row2 { font-size: 11.5px; line-height: 1.5; word-break: break-word; }

/* 明细 / 资源表 */
.dw-table-wrap { overflow-x: auto; }
.dw-table { width: 100%; font-size: 11.5px; }
.dw-table th { white-space: nowrap; }
.dw-table td { vertical-align: top; }
.dw-table .num { text-align: right; }

.res-grid { display: flex; flex-direction: column; gap: 8px; }
.res-box { border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 6px 8px; }
.res-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; font-size: 12px; margin-bottom: 4px; }
.res-scroll { max-height: 190px; overflow: auto; }
.res-table { font-size: 11px; }
.res-none { font-size: 11.5px; margin: 2px 0 4px; }

/* 造价 */
.cost-box { border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 8px 10px; }
.cost-line { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; font-size: 12px; padding: 3px 0; }
.cost-line.total { border-top: 1px solid var(--color-border); margin-top: 3px; padding-top: 5px; font-weight: 600; }
.cost-grid { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
.cost-chip {
  font-size: 11px; padding: 2px 8px; border-radius: 999px;
  background: var(--color-muted); border: 1px solid var(--color-border);
}

/* 状态框 */
.state-box {
  padding: 26px 18px; text-align: center; margin: 12px;
  border: 1px dashed var(--color-border); border-radius: var(--radius-lg);
  background: var(--color-card); font-size: 13px; line-height: 1.7;
}
.state-title { font-size: 14px; font-weight: 700; margin: 0 0 6px; }
.state-sub { font-size: 12.5px; margin: 0 0 10px; }
.state-box.err { border-style: solid; border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }

.page-foot { flex-shrink: 0; font-size: 11px; margin: 0; }

@media (max-width: 1280px) {
  .qm-body { flex-direction: column; overflow-y: auto; }
  .qm-list { min-height: 46vh; }
  .qm-drawer { width: 100%; max-height: 60vh; flex-shrink: 1; }
}
</style>
