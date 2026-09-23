<script setup>
import { computed, onMounted, ref, reactive, watch } from 'vue'

import { API_BASE as API } from '../apiBase'
// 界面文案词条（命名空间 plan.）；切语言响应式
import { bizT as t, locale } from '../i18n/business'
// 卡塔尔方案/资源词条（命名空间 qa.，见 i18n/views/qatar.js）
import {
  qaPlanLabel, QA_METHOD_KEYS, QA_RESOURCE_KEYS, QA_SPEC_PREFIX, QA_UNIT_KEYS, QA_VALUE_KEYS,
} from '../i18n/views/qatar'

/* ---- 输入：路网路段数据 ---- */
const segments = ref([
  { seg_id: 'S101-K0', road_class: '一级', road_type: '沥青', length_km: 3.2, pci: 88, rqi: 86, rdi: 82, sri: 84 },
  { seg_id: 'S101-K3', road_class: '一级', road_type: '沥青', length_km: 2.8, pci: 72, rqi: 80 },
  { seg_id: 'G318-K10', road_class: '二级', road_type: '沥青', length_km: 5.0, pci: 60, rqi: 75 },
  { seg_id: 'G318-K15', road_class: '二级', road_type: '沥青', length_km: 4.1, pci: 86 },
  { seg_id: 'X204-K5', road_class: '三级', road_type: '水泥', length_km: 6.0, pci: 78 },
  { seg_id: 'X204-K11', road_class: '三级', road_type: '水泥', length_km: 3.5, pci: 91 },
])

const loading = ref(false)
const error = ref(null)
const needs = ref([])
const summary = ref(null)
const projects = ref([])
const analyzed = ref(false)

const ROAD_CLASSES = ['高速', '一级', '二级', '三级', '四级']
const ROAD_TYPES = ['沥青', '水泥']

/* 枚举值 → 词条 key：value 保持原中文枚举（接口参数不变），只翻下拉里显示的文本 */
const ROAD_CLASS_KEYS = {
  高速: 'plan.roadClassHighway',
  一级: 'plan.roadClassL1',
  二级: 'plan.roadClassL2',
  三级: 'plan.roadClassL3',
  四级: 'plan.roadClassL4',
}
const ROAD_TYPE_KEYS = {
  沥青: 'plan.roadTypeAsphalt',
  水泥: 'plan.roadTypeCement',
}

async function analyze() {
  loading.value = true
  error.value = null
  try {
    const resp = await fetch(`${API}/planning/analyze`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(segments.value),
    })
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const data = await resp.json()
    needs.value = data.needs
    summary.value = data.summary
    analyzed.value = true
    projects.value = []
  } catch (e) {
    error.value = t('plan.analyzeFailed', { msg: e.message })
  } finally {
    loading.value = false
  }
}

async function buildProjects() {
  if (!needs.value.length) return
  loading.value = true
  error.value = null
  try {
    const resp = await fetch(`${API}/planning/projects`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(needs.value),
    })
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    projects.value = (await resp.json()).projects
  } catch (e) {
    error.value = t('plan.projectsFailed', { msg: e.message })
  } finally {
    loading.value = false
  }
}

function addSegment() {
  segments.value.push({ seg_id: '', road_class: '二级', road_type: '沥青', length_km: 1, pci: 85 })
}
function removeSegment(i) {
  segments.value.splice(i, 1)
}

function typeBadge(needType) {
  return { '预防养护': 'badge-success', '修复养护': 'badge-warning', '日常养护': 'badge-running' }[needType] || ''
}

/* ============================================================
   卡塔尔「养护方案与资源投入」（阶段 7 新增区块）
   ------------------------------------------------------------
   数据源（契约第 4 / 5 节）：
     · GET /api/v1/qa/plan-cost        30 个方案（按病种分组、三型并列）
     · GET /api/v1/qa/plan-resources   单方案：工具 / 器械 / 材料 / 人力四类明细
   ★ 该区块是**新增**的，不触碰上面既有的 /planning/analyze 与 /planning/projects 两块。
   三语：接口的 *_name（disease_name / plan_type_name / unit_name）直接用；
        方案名与工艺名由「病种 + 型别」重拼 / 词条表补齐（后端这两个字段是中文自由文本）。
   ============================================================ */
const QA_TENANT_KEY = 'qa.tenant'
const planTenant = ref((() => {
  try { return localStorage.getItem(QA_TENANT_KEY) || 'qa-demo' } catch { return 'qa-demo' }
})())

const planCost = ref([])
const planLoading = ref(false)
const planError = ref('')

const planExpanded = ref('')
const resCache = ref({})
const resLoading = ref(false)
const resError = ref('')

const RES_GROUPS = [
  { key: 'material', labelKey: 'qa.resType.material' },
  { key: 'machine', labelKey: 'qa.resType.machine' },
  { key: 'labor', labelKey: 'qa.resType.labor' },
  { key: 'tool', labelKey: 'qa.resType.tool' },
]

async function reqQa(path) {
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

async function loadPlanCost() {
  planLoading.value = true
  planError.value = ''
  try {
    const data = await reqQa(`/qa/plan-cost?tenant_code=${encodeURIComponent(planTenant.value)}&lang=${locale.value}`)

    planCost.value = (data && data.items) || []
  } catch (e) {
    planError.value = e.message
    planCost.value = []
  } finally {
    planLoading.value = false
  }
}

function savePlanTenant() {
  try { localStorage.setItem(QA_TENANT_KEY, planTenant.value) } catch { /* ignore */ }
  planExpanded.value = ''
  resCache.value = {}
  loadPlanCost()
}

/** 按病种分组（接口已按病种排序，这里只做保序聚合） */
const planGroups = computed(() => {
  const out = []

  for (const row of planCost.value) {
    const last = out[out.length - 1]

    if (last && last.disease_code === row.disease_code) last.rows.push(row)
    else out.push({ disease_code: row.disease_code, disease_name: row.disease_name, rows: [row] })
  }
  return out
})

/** 方案名：disease_name + plan_type_name 重组（后端 plan_name 是中文自由文本，见 qaPlanLabel） */
const planNameOf = (row) => qaPlanLabel(row, t, locale.value)
/** 工艺名：接口给的是中文自由文本 → 词条表补齐（未收录原样返回） */
const methodLabel = (v) => {
  if (!v) return '—'
  const key = QA_METHOD_KEYS[v]

  return key ? t(key) : String(v)
}
const resName = (v) => {
  if (!v) return '—'
  const key = QA_RESOURCE_KEYS[v]

  return key ? t(key) : String(v)
}
const unitLabel = (row) => {
  if (!row) return '—'
  if (row.unit_name) return row.unit_name
  const code = row.unit

  if (!code) return '—'
  const key = QA_UNIT_KEYS[code]
  const valKey = QA_VALUE_KEYS[code]

  if (valKey) return t(valKey)

  return key ? t(key) : String(code)
}
const specLabel = (row) => {
  const spec = String(row.spec || '')

  if (spec.startsWith(QA_SPEC_PREFIX)) return `${t('qa.spec.prefix')} ${resName(row.resource_name)}`
  if (!spec) return row.resource_name ? `${t('qa.spec.prefix')} ${resName(row.resource_name)}` : '—'

  return spec
}
const money = (n, d = 2) => (n === null || n === undefined || n === '' ? '—'
  : Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }))
const pct = (v) => (v === null || v === undefined || v === '' ? '—' : `${(Number(v) * 100).toFixed(1)}%`)
const dec = (n, d = 1) => (n === null || n === undefined || n === '' ? '—' : Number(n).toFixed(d))

async function loadResources(code) {
  resLoading.value = true
  resError.value = ''
  try {
    const data = await reqQa(`/qa/plan-resources?tenant_code=${encodeURIComponent(planTenant.value)}`
      + `&plan_code=${encodeURIComponent(code)}&lang=${locale.value}`)

    resCache.value = { ...resCache.value, [code]: data }
  } catch (e) {
    resError.value = e.message
  } finally {
    resLoading.value = false
  }
}

async function togglePlan(row) {
  if (planExpanded.value === row.plan_code) {
    planExpanded.value = ''

    return
  }
  planExpanded.value = row.plan_code
  if (!resCache.value[row.plan_code]) await loadResources(row.plan_code)
}

const resOf = (code) => resCache.value[code] || null
const resRows = (res, key) => (res && Array.isArray((res.resources || {})[key]) ? res.resources[key] : [])

// 切语言 → 方案与资源明细都重新取（*_name 由服务端按 lang 解析）
watch(locale, async () => {
  const code = planExpanded.value

  resCache.value = {}
  await loadPlanCost()
  if (code && planCost.value.some((r) => r.plan_code === code)) await loadResources(code)
})

onMounted(loadPlanCost)
</script>

<template>
  <div class="plan-page">
    <div class="plan-head">
      <div>
        <h2 class="plan-title">{{ t('plan.title') }}</h2>
        <p class="plan-desc muted">{{ t('plan.desc') }}</p>
      </div>
      <span class="badge badge-running mono">{{ t('plan.needsBadge', { n: summary ? Object.values(summary).reduce((a, b) => a + b, 0) : 0 }) }}</span>
    </div>

    <!-- 输入：路网路段 -->
    <section class="card plan-card">
      <div class="card-head">
        <h3>{{ t('plan.inputTitle') }}</h3>
        <button class="btn btn-secondary btn-sm" @click="addSegment">{{ t('plan.addSegment') }}</button>
      </div>
      <div class="seg-table-wrap">
        <table class="table seg-table">
          <thead>
            <tr>
              <th>{{ t('plan.colSegId') }}</th><th>{{ t('plan.colRoadClass') }}</th><th>{{ t('plan.colRoadType') }}</th><th>{{ t('plan.colLength') }}</th>
              <th>PCI</th><th>RQI</th><th>RDI</th><th>SRI</th><th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(s, i) in segments" :key="i">
              <td><input v-model="s.seg_id" class="input input-sm mono" :placeholder="t('plan.segIdPlaceholder')" /></td>
              <td>
                <select v-model="s.road_class" class="input input-sm">
                  <option v-for="c in ROAD_CLASSES" :key="c" :value="c">{{ t(ROAD_CLASS_KEYS[c]) }}</option>
                </select>
              </td>
              <td>
                <select v-model="s.road_type" class="input input-sm">
                  <option v-for="ty in ROAD_TYPES" :key="ty" :value="ty">{{ t(ROAD_TYPE_KEYS[ty]) }}</option>
                </select>
              </td>
              <td><input v-model.number="s.length_km" type="number" step="0.1" class="input input-sm" /></td>
              <td><input v-model.number="s.pci" type="number" class="input input-sm" /></td>
              <td><input v-model.number="s.rqi" type="number" class="input input-sm" /></td>
              <td><input v-model.number="s.rdi" type="number" class="input input-sm" /></td>
              <td><input v-model.number="s.sri" type="number" class="input input-sm" /></td>
              <td><button class="icon-btn" :aria-label="t('plan.removeSegment')" @click="removeSegment(i)">✕</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="card-actions">
        <button class="btn btn-primary" :disabled="loading" @click="analyze">
          {{ loading ? t('plan.analyzing') : t('plan.analyze') }}
        </button>
        <button v-if="analyzed" class="btn btn-secondary" :disabled="loading" @click="buildProjects">
          {{ loading ? t('plan.building') : t('plan.buildProjects') }}
        </button>
      </div>
      <div v-if="error" class="err-box" role="alert">{{ error }}</div>
    </section>

    <!-- 输出：需求清单 -->
    <section v-if="analyzed" class="card plan-card">
      <div class="card-head">
        <h3>{{ t('plan.needsTitle') }}</h3>
        <span class="muted mono">{{ t('plan.totalNeeds', { n: needs.length }) }}</span>
      </div>
      <div class="summary-chips">
        <span v-for="(v, k) in summary" :key="k" class="badge" :class="typeBadge(k)">{{ k }} {{ v }}</span>
      </div>
      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr><th>{{ t('plan.colSegment') }}</th><th>{{ t('plan.colClassType') }}</th><th>{{ t('plan.colIndicator') }}</th><th>{{ t('plan.colIndicatorValue') }}</th><th>{{ t('plan.colThreshold') }}</th><th>{{ t('plan.colNeedType') }}</th><th>{{ t('plan.colCountermeasure') }}</th><th>{{ t('plan.colQuantity') }}</th><th>{{ t('plan.colFunds') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="(n, i) in needs" :key="i">
              <td class="mono">{{ n.seg_id }}</td>
              <td>{{ n.road_class }}{{ n.road_type }}</td>
              <td class="mono">{{ n.indicator }}</td>
              <td class="mono">{{ n.indicator_value }}</td>
              <td class="mono">{{ n.threshold }}</td>
              <td><span class="badge" :class="typeBadge(n.need_type)">{{ n.need_type }}</span></td>
              <td class="cell-wrap">{{ n.countermeasure }}</td>
              <td class="mono">{{ n.quantity_km }}km</td>
              <td class="mono">{{ n.est_cost_wan }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 输出：项目库 -->
    <section v-if="projects.length" class="card plan-card">
      <div class="card-head">
        <h3>{{ t('plan.projectsTitle') }}</h3>
        <span class="muted mono">{{ t('plan.projectsHint') }}</span>
      </div>
      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr><th>{{ t('plan.colPriority') }}</th><th>{{ t('plan.colSegment') }}</th><th>{{ t('plan.colNeedType') }}</th><th>{{ t('plan.colPlanYear') }}</th><th>{{ t('plan.colCountermeasure') }}</th><th>{{ t('plan.colFunds') }}</th><th>{{ t('plan.colReason') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="p in projects" :key="p.priority">
              <td class="prio mono">#{{ p.priority }}</td>
              <td class="mono">{{ p.need.seg_id }}</td>
              <td><span class="badge" :class="typeBadge(p.need.need_type)">{{ p.need.need_type }}</span></td>
              <td class="mono">{{ p.plan_year }}</td>
              <td class="cell-wrap">{{ p.need.countermeasure }}</td>
              <td class="mono">{{ p.need.est_cost_wan }}</td>
              <td class="muted">{{ p.reason }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <!-- ============================================================
         卡塔尔「养护方案与资源投入」（阶段 7 新增：/qa/plan-cost + /qa/plan-resources）
         点任一方案行 → 展开该方案的工具 / 器械 / 材料 / 人力四类明细（每 1 个方案单位）
         ============================================================ -->
    <section class="card plan-card" data-role="plan-cost-section">
      <div class="card-head">
        <h3>{{ t('qa.plan.title') }}</h3>
        <div class="qa-head-right">
          <label class="pick">
            <span class="pick-label">{{ t('qa.plan.tenant') }}</span>
            <input v-model="planTenant" class="input input-sm qa-tenant" @change="savePlanTenant" />
          </label>
          <span class="muted mono">{{ t('qa.plan.total', { n: planCost.length }) }}</span>
          <button class="btn btn-secondary btn-sm" :disabled="planLoading" @click="loadPlanCost">
            {{ planLoading ? t('qa.common.refreshing') : t('qa.common.refresh') }}
          </button>
        </div>
      </div>
      <p class="qa-desc muted">{{ t('qa.plan.desc') }}</p>

      <div v-if="planLoading && !planCost.length" class="qa-state muted">{{ t('qa.plan.loading') }}</div>

      <div v-else-if="planError" class="err-box" role="alert">{{ t('qa.plan.loadFailed', { msg: planError }) }}</div>

      <div v-else-if="!planCost.length" class="qa-state muted">{{ t('qa.plan.empty') }}</div>

      <div v-else class="table-wrap qa-table-wrap">
        <table class="table qa-table">
          <thead>
            <tr>
              <th>{{ t('qa.plan.col.planName') }}</th>
              <th>{{ t('qa.plan.col.type') }}</th>
              <th>{{ t('qa.plan.col.method') }}</th>
              <th>{{ t('qa.plan.col.unit') }}</th>
              <th class="num">{{ t('qa.plan.col.unitCost') }}</th>
              <th class="num">{{ t('qa.plan.col.durability') }}</th>
              <th class="num">{{ t('qa.plan.col.pciGain') }}</th>
              <th class="num">{{ t('qa.plan.col.decay') }}</th>
              <th>{{ t('qa.plan.col.share') }}</th>
              <th class="num">{{ t('qa.plan.col.resourceCount') }}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <template v-for="grp in planGroups" :key="grp.disease_code">
              <tr class="qa-group-row">
                <td :colspan="11">
                  <span class="qa-group-name">{{ t('qa.plan.disease') }}{{ t('qa.common.sep') }}{{ grp.disease_name }}</span>
                  <span class="muted mono"> ({{ grp.disease_code }})</span>
                </td>
              </tr>
              <template v-for="row in grp.rows" :key="row.plan_code">
                <tr
                  class="qa-row"
                  :class="{ 'is-open': planExpanded === row.plan_code }"
                  data-role="plan-cost-row"
                  :data-plan-code="row.plan_code"
                  @click="togglePlan(row)"
                >
                  <td>{{ planNameOf(row) }}</td>
                  <td><span class="badge badge-running">{{ row.plan_type_name }}</span></td>
                  <td class="cell-wrap">{{ methodLabel(row.method) }}</td>
                  <td>{{ unitLabel(row) }}</td>
                  <td class="num mono">{{ money(row.unit_cost) }}</td>
                  <td class="num mono">{{ dec(row.durability_years, 1) }}</td>
                  <td class="num mono">{{ dec(row.pci_gain, 1) }}</td>
                  <td class="num mono">{{ dec(row.decay_per_year, 1) }}</td>
                  <td>
                    <span class="qa-share" :title="t('qa.plan.col.share')">
                      <span class="qa-seg mat" :style="{ width: pct(row.material_share) }"></span>
                      <span class="qa-seg mac" :style="{ width: pct(row.machine_share) }"></span>
                      <span class="qa-seg lab" :style="{ width: pct(row.labor_share) }"></span>
                      <span class="qa-seg tool" :style="{ width: pct(row.tool_share) }"></span>
                    </span>
                    <span class="qa-share-text muted mono">
                      {{ pct(row.material_share) }} / {{ pct(row.machine_share) }} / {{ pct(row.labor_share) }} / {{ pct(row.tool_share) }}
                    </span>
                  </td>
                  <td class="num mono">{{ row.resource_count }}</td>
                  <td>
                    <button class="btn btn-secondary btn-sm" @click.stop="togglePlan(row)">
                      {{ planExpanded === row.plan_code ? t('qa.common.close') : t('qa.plan.openDetail') }}
                    </button>
                  </td>
                </tr>
                <!-- 展开：四类资源明细（每 1 个方案单位） -->
                <tr v-if="planExpanded === row.plan_code" class="qa-detail-row">
                  <td :colspan="11">
                    <div class="qa-detail" data-role="plan-res-panel" :data-plan-code="row.plan_code">
                      <div class="qa-detail-head">
                        <b>{{ t('qa.plan.res.title') }}</b>
                        <span class="muted">{{ planNameOf(row) }} · {{ row.plan_code }}</span>
                        <span class="muted mono"
                          >{{ t('qa.plan.res.unitCostHint', { cost: money((resOf(row.plan_code) || {}).cost ? resOf(row.plan_code).cost.unit_cost : row.unit_cost) }) }}</span
                        >
                      </div>

                      <p v-if="resLoading && !resOf(row.plan_code)" class="muted">{{ t('qa.common.loading') }}</p>
                      <div v-else-if="resError" class="err-box" role="alert">
                        {{ t('qa.plan.resFailed', { msg: resError }) }}
                      </div>

                      <div v-else class="qa-res-grid">
                        <section
                          v-for="rg in RES_GROUPS"
                          :key="rg.key"
                          class="qa-res-box"
                          data-role="plan-res-group"
                          :data-res-type="rg.key"
                        >
                          <div class="qa-res-head">
                            <b>{{ t(rg.labelKey) }}</b>
                            <span class="muted">{{ resRows(resOf(row.plan_code), rg.key).length }}</span>
                          </div>
                          <div v-if="resRows(resOf(row.plan_code), rg.key).length" class="qa-res-scroll">
                            <table class="table qa-res-table">
                              <thead>
                                <tr>
                                  <th>{{ t('qa.plan.res.col.name') }}</th>
                                  <th>{{ t('qa.plan.res.col.spec') }}</th>
                                  <th>{{ t('qa.plan.res.col.unit') }}</th>
                                  <th class="num">{{ t('qa.plan.res.col.qtyPerUnit') }}</th>
                                  <th class="num">{{ t('qa.plan.res.col.rate') }}</th>
                                  <th class="num">{{ t('qa.plan.res.col.amount') }}</th>
                                </tr>
                              </thead>
                              <tbody>
                                <tr v-for="(r, i) in resRows(resOf(row.plan_code), rg.key)" :key="i" data-role="plan-res-row">
                                  <td>{{ resName(r.resource_name) }}</td>
                                  <td class="cell-wrap">{{ specLabel(r) }}</td>
                                  <td>{{ unitLabel(r) }}</td>
                                  <td class="num mono">{{ dec(r.qty_per_unit, 4) }}</td>
                                  <td class="num mono">{{ money(r.unit_rate) }}</td>
                                  <td class="num mono">{{ money(r.amount_per_unit) }}</td>
                                </tr>
                              </tbody>
                            </table>
                          </div>
                          <p v-else class="muted qa-res-none" data-role="plan-res-none">{{ t('qa.plan.res.none') }}</p>
                        </section>
                      </div>
                    </div>
                  </td>
                </tr>
              </template>
            </template>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
/* ---- 页面布局规范：flex 占满 .content，四周边距固定 20px（详见 docs/前端页面布局规范.md）---- */
.plan-page {
  flex: 1;
  min-width: 0;
  min-height: 0;
  width: 100%;
  box-sizing: border-box;
  overflow-y: auto;
  padding: 20px;
}
.plan-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-md);
  margin-bottom: var(--space-lg);
  flex-wrap: wrap;
}
.plan-title { font-family: var(--font-heading); font-size: 20px; margin: 0 0 4px; }
.plan-desc { font-size: 13px; margin: 0; }
.plan-card { margin-bottom: var(--space-lg); }
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-md);
}
.card-head h3 { font-size: 15px; margin: 0; }
.btn-sm { padding: 7px 14px; font-size: 13px; }
.input-sm { padding: 6px 8px; font-size: 13px; width: 100%; }
.seg-table input, .seg-table select { min-width: 70px; }
.icon-btn {
  border: none; background: transparent; color: var(--color-muted-foreground);
  cursor: pointer; font-size: 13px; padding: 4px 6px; border-radius: 6px;
}
.icon-btn:hover { color: var(--color-destructive); background: #fee2e2; }
.card-actions { display: flex; gap: var(--space-sm); margin-top: var(--space-md); }
.err-box {
  border: 1px solid #fecaca; background: #fef2f2; color: var(--color-destructive);
  padding: 10px 14px; border-radius: var(--radius-md); font-size: 13px; margin-top: var(--space-sm);
}
.table-wrap { overflow-x: auto; }
.summary-chips { display: flex; gap: 8px; margin-bottom: var(--space-md); flex-wrap: wrap; }
.cell-wrap { max-width: 240px; white-space: normal; line-height: 1.4; }
.prio { color: var(--color-primary); font-weight: 700; }

/* ---- 卡塔尔「养护方案与资源投入」区块（阶段 7 新增）---- */
.qa-head-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.pick { display: inline-flex; align-items: center; gap: 6px; }
.pick-label { font-size: 12.5px; color: var(--color-muted-foreground); white-space: nowrap; }
.qa-tenant { width: 130px; }
.qa-desc { font-size: 12.5px; margin: 0 0 var(--space-md); line-height: 1.5; }
.qa-state { padding: 18px; font-size: 13px; text-align: center; }
.qa-table-wrap { max-height: 62vh; overflow: auto; }
.qa-table { font-size: 12.5px; width: 100%; }
.qa-table th { position: sticky; top: 0; z-index: 1; background: var(--color-card); white-space: nowrap; }
.qa-table td { white-space: nowrap; vertical-align: middle; }
.qa-table .num { text-align: right; }
.qa-group-row td { background: var(--color-muted); font-weight: 700; font-size: 12.5px; }
.qa-group-name { color: var(--color-primary); }
.qa-row { cursor: pointer; }
.qa-row:hover { background: var(--color-muted); }
.qa-row.is-open { background: #eff6ff; }
.qa-share {
  display: inline-flex; width: 120px; height: 8px; border-radius: 4px; overflow: hidden;
  background: var(--color-muted); vertical-align: middle; margin-inline-end: 6px;
}
.qa-seg { display: inline-block; height: 100%; }
.qa-seg.mat { background: #2563eb; }
.qa-seg.mac { background: #7c3aed; }
.qa-seg.lab { background: #059669; }
.qa-seg.tool { background: #d97706; }
.qa-share-text { font-size: 11px; }
.qa-detail { padding: 10px 12px; background: #f8fafc; border: 1px solid var(--color-border); border-radius: var(--radius-md); }
.qa-detail-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; font-size: 12.5px; margin-bottom: 8px; }
.qa-res-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 8px; }
.qa-res-box { border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 6px 8px; background: var(--color-card); }
.qa-res-head { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; font-size: 12px; margin-bottom: 4px; }
.qa-res-scroll { max-height: 200px; overflow: auto; }
.qa-res-table { font-size: 11px; width: 100%; }
.qa-res-table .num { text-align: right; }
.qa-res-none { font-size: 11.5px; margin: 2px 0 4px; }
</style>
