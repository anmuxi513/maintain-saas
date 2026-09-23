<script setup>
/**
 * 病害成因分析（Cause Analysis）· 企业级交互版
 *
 * 体验要点：
 *  1) 分析过程可视化：分阶段进度（取数→特征→云端归因→校验→渲染）+ 计时 + 骨架屏，
 *     长任务不再只有一个"加载中"；超过阈值给出"仍在生成"安抚提示。
 *  2) 结果可核验：顶部摘要条（主控形态/点数/最高置信度/耗时/provider/数据源）
 *     + 程序指标面板（滞后扫描、阈值、事件对齐、水荷耦合、养护匹配、时间可信度）。
 *  3) 列表可用性：搜索 + 排序（点数/活动天/补丁占比）+ 只显示已分析/未分析筛选 + 已分析标记。
 *  4) 产出可用：复制/下载六段 Markdown、复制深链分享、错误重试、键盘 Enter 触发。
 *  5) 合规可见：MOCK 数据水印 + 数据限制（time_quality=batch）醒目提示。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useTenantStore } from '../stores/tenant'
import CauseRadar from '../components/CauseRadar.vue'
import CauseConfidenceBars from '../components/CauseConfidenceBars.vue'
// 业务词条（中/EN/ع）；只翻界面文案，后端返回的数据值原样保留
import { bizT as t } from '../i18n/business'

const route = useRoute()
const tenant = useTenantStore()
import { API_ROOT as BASE } from '../apiBase'

const DEFAULT_TENANT = 'hneg'
const TENANT_KEY = 'cause.tenant'
const LAST_SEG_KEY = 'cause.lastSeg'
function readLS(k, d = '') {
  try { return localStorage.getItem(k) || d } catch { return d }
}
function writeLS(k, v) {
  try { localStorage.setItem(k, v) } catch { /* 隐私模式忽略 */ }
}

const tenantCode = ref(String(readLS(TENANT_KEY, DEFAULT_TENANT)))

const segs = ref([])
const segTotal = ref(0)
const loadingSegs = ref(false)
const segQuery = ref('')
const sortKey = ref('points')          // points | days | patch
const onlyAnalyzed = ref(false)
const onlyUnanalyzed = ref(false)

const provider = ref('deepseek')
const current = ref(null)              // { segment_id, payload, features }
const features = ref(null)
const analyzing = ref(false)
const analyzeSeg = ref('')
const elapsed = ref(0)
const stage = ref(-1)                  // 当前阶段索引
const error = ref('')
const history = ref([])
const tasks = ref([])
const copied = ref('')
const resultBox = ref(null)

/* ---------- 分析阶段（前端按真实耗时推进，最后一步以接口返回为准） ---------- */
const STAGES = [
  { key: 'load', labelKey: 'cause.stage.load', at: 0 },
  { key: 'feat', labelKey: 'cause.stage.feat', at: 2 },
  { key: 'llm', labelKey: 'cause.stage.llm', at: 7 },
  { key: 'check', labelKey: 'cause.stage.check', at: 16 },
  { key: 'render', labelKey: 'cause.stage.render', at: 19 },
]
let timer = null

function startTimer() {
  elapsed.value = 0
  stage.value = 0
  timer = setInterval(() => {
    elapsed.value += 0.1
    const next = STAGES.filter((s) => elapsed.value >= s.at).length - 1
    if (next > stage.value) stage.value = Math.min(next, STAGES.length - 2)
  }, 100)
}
function stopTimer() {
  if (timer) { clearInterval(timer); timer = null }
  stage.value = STAGES.length - 1
}

const elapsedText = computed(() => (elapsed.value >= 60
  ? t('cause.elapsedMinSec', { m: Math.floor(elapsed.value / 60), s: Math.round(elapsed.value % 60) })
  : t('cause.elapsedSec', { s: elapsed.value.toFixed(1) })))
const slowHint = computed(() => (analyzing.value && elapsed.value > 45
  ? t('cause.slowHint', { elapsed: elapsedText.value })
  : ''))

/* ---------- 列表 ---------- */
const filtered = computed(() => {
  const q = segQuery.value.trim().toLowerCase()
  const analyzedSet = new Set(history.value.map((h) => h.segment_id))
  let list = segs.value.filter((s) => {
    if (q && !(s.segment_id || '').toLowerCase().includes(q)) return false
    if (onlyAnalyzed.value && !analyzedSet.has(s.segment_id)) return false
    if (onlyUnanalyzed.value && analyzedSet.has(s.segment_id)) return false
    return true
  })
  const key = sortKey.value
  list = [...list].sort((a, b) => {
    if (key === 'days') return b.active_days - a.active_days
    if (key === 'patch') return (b.patch_points / b.points) - (a.patch_points / a.points)
    return b.points - a.points
  })
  return list
})
const tenantEmpty = computed(() => !loadingSegs.value && segs.value.length === 0)
const analyzedSet = computed(() => new Set(history.value.map((h) => h.segment_id)))

/* ---------- 请求 ---------- */
async function req(path, options = {}) {
  const resp = await fetch(`${BASE}${path}`, options)
  if (!resp.ok) {
    const e = await resp.json().catch(() => ({}))
    throw new Error(e.detail || `HTTP ${resp.status}`)
  }
  return resp.json()
}

async function loadSegments() {
  loadingSegs.value = true
  error.value = ''
  try {
    const d = await req(`/v1/cause/segments?tenant_code=${encodeURIComponent(tenantCode.value)}&limit=120`)
    segs.value = d.segments || []
    segTotal.value = d.total_segments || segs.value.length
  } catch (e) {
    error.value = t('cause.err.segments', { msg: e.message })
    segs.value = []
  } finally {
    loadingSegs.value = false
  }
}

async function loadHistory() {
  try {
    const d = await req(`/v1/cause/results?tenant_code=${encodeURIComponent(tenantCode.value)}&limit=50`)
    history.value = d.results || []
  } catch (e) { /* 留痕列表失败不阻塞主流程 */ }
}

async function analyze(seg) {
  if (analyzing.value || !seg) return
  analyzing.value = true
  analyzeSeg.value = seg.segment_id
  error.value = ''
  startTimer()
  try {
    const d = await req('/v1/cause/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tenant_code: tenantCode.value, segment_id: seg.segment_id, provider: provider.value, save: true }),
    })
    current.value = { segment_id: d.segment_id, payload: d.payload }
    features.value = d.features || null
    writeLS(LAST_SEG_KEY, seg.segment_id)
    await loadHistory()
    await nextTick()
    resultBox.value?.scrollTo({ top: 0, behavior: 'smooth' })
  } catch (e) {
    error.value = t('cause.err.analyze', { msg: e.message })
  } finally {
    stopTimer()
    analyzing.value = false
    analyzeSeg.value = ''
  }
}

async function openHistory(row) {
  if (analyzing.value) return
  error.value = ''
  try {
    const d = await req(`/v1/cause/result?tenant_code=${encodeURIComponent(tenantCode.value)}&segment_id=${encodeURIComponent(row.segment_id)}`)
    current.value = { segment_id: row.segment_id, payload: d.payload }
    features.value = null            // 历史缓存不含特征摘要，面板显示提示
    const hit = segs.value.find((s) => s.segment_id === row.segment_id)
    if (hit) analyzeSeg.value = ''   // 不触发新分析
  } catch (e) {
    error.value = t('cause.err.history', { msg: e.message })
  }
}

async function batchTop3() {
  if (analyzing.value) return
  error.value = ''
  try {
    const task = await req('/v1/cause/batch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tenant_code: tenantCode.value, limit: 3, provider: provider.value, save: true }),
    })
    if (!task.task_id) throw new Error(task.detail || t('cause.err.taskCreate'))
    tasks.value.unshift({ ...task, label: t('cause.batchTop3') })
    poll(task.task_id)
  } catch (e) {
    error.value = t('cause.err.batch', { msg: e.message })
  }
}

async function poll(taskId) {
  for (let i = 0; i < 120; i++) {
    await new Promise((r) => setTimeout(r, 3000))
    try {
      const d = await req(`/v1/cause/batch/${taskId}`)
      const idx = tasks.value.findIndex((x) => x.task_id === taskId)
      if (idx >= 0) tasks.value[idx] = { ...tasks.value[idx], ...d }
      if (d.status === 'success' || d.status === 'failed') { loadHistory(); return }
    } catch (e) { /* 继续轮询 */ }
  }
}

function switchTenant() {
  writeLS(TENANT_KEY, tenantCode.value)
  current.value = null
  features.value = null
  error.value = ''
  segQuery.value = ''
  loadSegments()
  loadHistory()
}

/* ---------- 产出 ---------- */
const nlText = computed(() => current.value?.payload?._natural_language || '')
const topHyp = computed(() => (current.value?.payload?.cause_hypotheses || [])[0] || null)
const meta = computed(() => current.value?.payload?._meta || {})
const isMock = computed(() => meta.value.data_source === 'mock')
const segMeta = computed(() => segs.value.find((s) => s.segment_id === current.value?.segment_id) || {})

/* ---------- v3：区域画像 / 可视化 / 数据可得性 ---------- */
const region = computed(() => current.value?.payload?.region_profile || null)
const vis = computed(() => current.value?.payload?.visualization || null)
const holiday = computed(() => current.value?.payload?.holiday_analysis || null)
const coupling = computed(() => current.value?.payload?.coupling_analysis || null)
/** 数据可得性徽标：v3 的 11 项分区必需 + 台账侧补充项（缺数据一律显示"缺失"，不粉饰） */
const AVAIL_LABELS = [
  ['rainfall', 'cause.avail.rainfall'], ['temperature', 'cause.avail.temperature'],
  ['diurnal_range', 'cause.avail.diurnalRange'], ['humidity', 'cause.avail.humidity'],
  ['wind_sand', 'cause.avail.windSand'], ['soil_chemistry', 'cause.avail.soilChemistry'],
  ['groundwater', 'cause.avail.groundwater'], ['geology', 'cause.avail.geology'],
  ['utility_records', 'cause.avail.utilityRecords'], ['holiday', 'cause.avail.holiday'],
  ['maintenance', 'cause.avail.maintenance'],
  ['geometry', 'cause.avail.geometry'], ['direction_lane', 'cause.avail.directionLane'],
]
const availList = computed(() => AVAIL_LABELS.map(([k, labelKey]) => ({
  k, label: t(labelKey), ok: !!current.value?.payload?.data_availability?.[k],
})))

/* 两个图组件的文案（组件自带中文默认值，这里按当前语言注入；数据仍在组件内取原值） */
const radarLabels = computed(() => ({
  valueBasis: t('cause.radar.valueBasis'),
  formulaOpen: t('cause.radar.formulaOpen'),
  formulaClose: t('cause.radar.formulaClose'),
  missingPrefix: t('cause.radar.missingPrefix'),
  missingStrong: t('cause.radar.missingStrong'),
  missingSuffix: t('cause.radar.missingSuffix'),
  noMissing: t('cause.radar.noMissing'),
  dimsSep: t('cause.radar.dimsSep'),
}))
const barLabels = computed(() => ({
  excluded: t('cause.bars.excluded'),
  indeterminate: t('cause.bars.indeterminate'),
  scoreRule: t('cause.bars.scoreRule'),
}))

/** 列表分隔符：中文顿号/分号，英阿用逗号/分号（只影响排版，不改数据值） */
const listSep = computed(() => t('cause.list.sep'))
const clauseSep = computed(() => t('cause.list.clauseSep'))

const summaryChips = computed(() => {
  const f = features.value
  const chips = []
  if (topHyp.value) chips.push({ k: t('cause.chip.topConfidence'), v: topHyp.value.confidence, cls: confClass(topHyp.value.confidence) })
  chips.push({ k: t('cause.chip.model'), v: meta.value.provider || '-', cls: '' })
  if (meta.value.data_source) chips.push({ k: t('cause.chip.dataSource'), v: meta.value.data_source === 'mock' ? t('cause.chip.mock') : meta.value.data_source, cls: meta.value.data_source === 'mock' ? 'warn' : 'ok' })
  if (meta.value.degraded) chips.push({ k: t('cause.chip.status'), v: t('cause.chip.degraded'), cls: 'warn' })
  if (meta.value.forbidden_softened) chips.push({ k: t('cause.chip.softened'), v: t('cause.chip.softenedCount', { n: meta.value.forbidden_softened }), cls: '' })
  if (f?.time_quality) chips.push({ k: t('cause.chip.timeQuality'), v: f.time_quality.verdict === 'batch' ? t('cause.chip.batchDistribution') : t('cause.chip.dailyDiscovery'), cls: f.time_quality.verdict === 'batch' ? 'warn' : 'ok' })
  if (f?.maintenance?.repeated_maintenance_alert) chips.push({ k: t('cause.chip.alert'), v: t('cause.chip.repeatedMaintenance'), cls: 'warn' })
  if (region.value?.climate_type) chips.push({ k: t('cause.chip.climateZone'), v: region.value.climate_type, cls: '' })
  if (region.value?.determination_confidence) chips.push({ k: t('cause.chip.regionDetermination'), v: t('cause.chip.confidenceSuffix', { level: region.value.determination_confidence }), cls: '' })
  if (meta.value.packs?.length) chips.push({ k: t('cause.chip.knowledgePacks'), v: meta.value.packs.join(listSep.value), cls: '' })
  const rl = current.value?.payload?._redlines
  if (rl?.errors) chips.push({ k: t('cause.chip.redlines'), v: t('cause.chip.redlineErrors', { n: rl.errors }), cls: 'warn' })
  return chips
})

function confClass(c) {
  return { 高: 'c-high', 中: 'c-mid', 低: 'c-low', 无法判断: 'c-none' }[c] || 'c-low'
}

async function copyText(text, tag) {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    document.body.removeChild(ta)
  }
  copied.value = tag
  setTimeout(() => { copied.value = '' }, 2000)
}

function copyMarkdown() { copyText(nlText.value, 'md') }

function downloadMarkdown() {
  const head = `# ${t('cause.md.title', { seg: current.value.segment_id })}\n\n` +
    `> ${t('cause.md.generated', { time: new Date().toLocaleString(), model: meta.value.provider || '-', source: meta.value.data_source || '-' })}\n` +
    (meta.value.data_source === 'mock' ? `> ⚠️ ${t('cause.md.mockNote')}\n` : '') + '\n'
  const blob = new Blob([head + nlText.value], { type: 'text/markdown;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `${t('cause.md.segmentSuffix')}-${current.value.segment_id.replace(/[|/\\]/g, '_')}.md`
  a.click()
  URL.revokeObjectURL(a.href)
}

function copyDeepLink() {
  const url = `${location.origin}${location.pathname}#/cause?tenant=${tenantCode.value}&seg=${encodeURIComponent(current.value.segment_id)}`
  copyText(url, 'link')
}

function onSearchKey(e) {
  if (e.key === 'Enter' && filtered.value.length) analyze(filtered.value[0])
}

async function runDeepLink() {
  const seg = String(route.query.seg || '')
  if (!seg) return
  const hit = segs.value.find((s) => s.segment_id === seg)
  if (hit) await analyze(hit)
  else error.value = t('cause.err.deeplink', { seg })
}

onMounted(async () => {
  const qTenant = String(route.query.tenant || '')
  if (qTenant) { tenantCode.value = qTenant; writeLS(TENANT_KEY, qTenant) }
  await loadSegments()
  loadHistory()
  if (String(route.query.auto || '') === '1') await runDeepLink()
})
onBeforeUnmount(() => { if (timer) clearInterval(timer) })
</script>

<template>
  <div class="cause-page">
    <!-- ── 左栏：参数与路段 ── -->
    <aside class="panel left">
      <div class="block">
        <div class="row">
          <span class="label">{{ t('cause.tenant') }}</span>
          <select v-model="tenantCode" class="sel" :disabled="analyzing" @change="switchTenant">
            <option v-for="x in (tenant.tenants || [])" :key="x.code" :value="x.code">
              {{ x.name }}（{{ x.code }}）
            </option>
          </select>
        </div>
        <div class="row">
          <span class="label">{{ t('cause.attributionModel') }}</span>
          <select v-model="provider" class="sel" :disabled="analyzing">
            <option value="deepseek">{{ t('cause.providerDeepseek') }}</option>
            <option value="local">{{ t('cause.providerLocal') }}</option>
          </select>
        </div>
        <div class="row actions">
          <button class="btn ghost" :disabled="analyzing || !segs.length" @click="batchTop3">
            {{ t('cause.batchTop3') }}
          </button>
          <span class="hint">{{ t('cause.batchLimit') }}</span>
        </div>
      </div>

      <div class="block grow">
        <div class="block-head">
          <span>{{ t('cause.analyzableSegments') }} <span class="count">{{ segTotal }}</span></span>
        </div>
        <div class="filters">
          <input
            v-model="segQuery"
            class="search"
            :placeholder="t('cause.searchPlaceholder')"
            :disabled="analyzing"
            @keydown="onSearchKey"
          />
          <select v-model="sortKey" class="sel small" :disabled="analyzing">
            <option value="points">{{ t('cause.sortByPoints') }}</option>
            <option value="days">{{ t('cause.sortByDays') }}</option>
            <option value="patch">{{ t('cause.sortByPatch') }}</option>
          </select>
        </div>
        <div class="toggles">
          <label class="chk"><input v-model="onlyAnalyzed" type="checkbox" :disabled="onlyUnanalyzed" />{{ t('cause.onlyAnalyzed') }}</label>
          <label class="chk"><input v-model="onlyUnanalyzed" type="checkbox" :disabled="onlyAnalyzed" />{{ t('cause.onlyUnanalyzed') }}</label>
        </div>

        <div class="list" role="listbox" :aria-label="t('cause.analyzableSegments')">
          <div v-if="loadingSegs" class="sk-list">
            <div v-for="i in 6" :key="i" class="sk-item" />
          </div>
          <template v-else>
            <button
              v-for="s in filtered"
              :key="s.segment_id"
              class="item"
              :class="{ on: current?.segment_id === s.segment_id, busy: analyzing && analyzeSeg === s.segment_id }"
              :disabled="analyzing"
              role="option"
              :aria-selected="current?.segment_id === s.segment_id"
              @click="analyze(s)"
            >
              <span class="item-top">
                <span class="item-name mono">{{ s.segment_id }}</span>
                <span v-if="analyzedSet.has(s.segment_id)" class="done" :title="t('cause.hasResult')">✓</span>
                <span v-if="analyzing && analyzeSeg === s.segment_id" class="spinner" aria-hidden="true" />
              </span>
              <span class="item-meta">{{ t('cause.segMeta', { points: s.points, days: s.active_days, patch: Math.round((s.patch_points / s.points) * 100) })
                }}<template v-if="Object.keys(s.by_morph || {}).length"><span class="sep"> · </span><span>{{ Object.keys(s.by_morph)[0] }}</span></template>
              </span>
              <span class="bar" aria-hidden="true">
                <i :style="{ width: Math.min(100, (s.points / (segs[0]?.points || 1)) * 100) + '%' }" />
              </span>
            </button>
            <p v-if="tenantEmpty" class="hint warn-text">
              {{ t('cause.tenantEmpty', { tenant: tenantCode }) }}
            </p>
            <p v-else-if="!filtered.length" class="hint">{{ t('cause.noMatch') }}</p>
          </template>
        </div>
      </div>

      <div class="block">
        <div class="block-head"><span>{{ t('cause.history') }} <span class="count">{{ history.length }}</span></span></div>
        <div class="list small">
          <button v-for="h in history" :key="h.segment_id + h.crt_time" class="item" :disabled="analyzing" @click="openHistory(h)">
            <span class="item-top">
              <span class="item-name mono">{{ h.segment_id }}</span>
              <span class="chip tiny" :class="confClass(h.top_confidence)">{{ h.top_confidence || '-' }}</span>
            </span>
            <span class="item-meta">{{ h.provider }} · {{ String(h.crt_time).slice(5, 16).replace('T', ' ') }}</span>
          </button>
          <p v-if="!history.length" class="hint">{{ t('cause.historyEmpty') }}</p>
        </div>
      </div>

      <div v-if="tasks.length" class="block">
        <div class="block-head"><span>{{ t('cause.batchTasks') }}</span></div>
        <div v-for="t in tasks" :key="t.task_id" class="task">
          <span class="mono">{{ t.task_id }}</span>
          <span class="task-state" :class="{ done: t.status === 'success', fail: t.status === 'failed' }">
            {{ t.status }} {{ t.done || 0 }}/{{ t.total || 3 }}
          </span>
        </div>
      </div>
    </aside>

    <!-- ── 右栏：结论 ── -->
    <section ref="resultBox" class="panel right">
      <div v-if="error" class="alert" role="alert">
        <span>{{ error }}</span>
        <button class="btn tiny ghost" :disabled="analyzing" @click="loadSegments">{{ t('cause.retry') }}</button>
      </div>

      <!-- 进度（分析中） -->
      <div v-if="analyzing" class="progress" aria-live="polite">
        <div class="prog-head">
          <span class="prog-title">{{ t('cause.analyzing') }} <span class="mono">{{ analyzeSeg }}</span></span>
          <span class="prog-time mono">{{ elapsedText }}</span>
        </div>
        <div class="prog-bar"><i :style="{ width: Math.min(96, (stage + 1) / STAGES.length * 100) + '%' }" /></div>
        <ul class="prog-steps">
          <li v-for="(s, i) in STAGES" :key="s.key" :class="{ done: i < stage, cur: i === stage }">
            <span class="dot" aria-hidden="true" />{{ t(s.labelKey) }}
          </li>
        </ul>
        <p v-if="slowHint" class="hint warn-text">{{ slowHint }}</p>
      </div>

      <!-- 骨架屏 -->
      <div v-else-if="!current" class="empty">
        <h3>{{ t('cause.emptyTitle') }}</h3>
        <div class="steps-cards">
          <div class="sc"><b>{{ t('cause.step1.title') }}</b><p>{{ t('cause.step1.body') }}</p></div>
          <div class="sc"><b>{{ t('cause.step2.title') }}</b><p>{{ t('cause.step2.bodyBefore') }}<strong>{{ t('cause.step2.bodyStrong') }}</strong></p></div>
          <div class="sc"><b>{{ t('cause.step3.title') }}</b><p>{{ t('cause.step3.body') }}</p></div>
        </div>
      </div>

      <!-- 结果 -->
      <div v-else class="result">
        <header class="res-head">
          <div class="res-title">
            <h3 class="mono">{{ current.segment_id }}</h3>
            <span class="hint">
              {{ segMeta.points ? t('cause.segSummary', { points: segMeta.points, days: segMeta.active_days, patch: Math.round((segMeta.patch_points / segMeta.points) * 100) }) : t('cause.fromHistory') }}
            </span>
          </div>
          <div class="res-tools">
            <button class="btn tiny ghost" :disabled="analyzing" @click="copyMarkdown">{{ copied === 'md' ? t('cause.copied') : t('cause.copyConclusion') }}</button>
            <button class="btn tiny ghost" @click="downloadMarkdown">{{ t('cause.downloadMd') }}</button>
            <button class="btn tiny ghost" @click="copyDeepLink">{{ copied === 'link' ? t('cause.copied') : t('cause.copyDeepLink') }}</button>
            <button class="btn tiny" :disabled="analyzing" @click="analyze(segMeta.segment_id ? segMeta : { segment_id: current.segment_id })">{{ t('cause.reanalyze') }}</button>
          </div>
        </header>

        <div class="chips">
          <span v-for="c in summaryChips" :key="c.k" class="chip" :class="c.cls">{{ c.k }}：{{ c.v }}</span>
        </div>

        <div v-if="isMock" class="banner warn">
          {{ t('cause.banner.mockBefore') }}<b>{{ t('cause.banner.mockStrong') }}</b>{{ t('cause.banner.mockAfter') }}
        </div>
        <div v-if="features?.time_quality?.verdict === 'batch'" class="banner warn">
          {{ t('cause.banner.batchBefore') }}<b>{{ t('cause.banner.batchStrong') }}</b>{{ t('cause.banner.batchMid', { pct: Math.round((features.time_quality.top3_share || 0) * 100), max: features.time_quality.max_daily }) }}<b>{{ t('cause.banner.batchStrong2') }}</b>{{ t('cause.banner.batchAfter') }}
        </div>

        <div class="cards">
          <div class="card">
            <h4>{{ t('cause.card.phenomena') }}</h4>
            <p class="big">{{ (current.payload.disease_summary?.main_types || []).join(listSep) || t('cause.card.noMainType') }}</p>
            <p class="item-meta">{{ t('cause.card.totalPoints', { n: current.payload.disease_summary?.total_count }) }}</p>
            <p class="item-meta">{{ current.payload.disease_summary?.spatial_pattern }}</p>
            <p class="item-meta">{{ current.payload.disease_summary?.temporal_pattern }}</p>
          </div>

          <div class="card">
            <h4>{{ t('cause.card.availability') }}</h4>
            <div class="avail">
              <span v-for="a in availList" :key="a.k" class="chip tiny" :class="a.ok ? 'c-high' : 'c-none'">
                {{ a.label }} {{ a.ok ? '✓' : t('cause.avail.missing') }}
              </span>
            </div>
            <p class="item-meta">{{ current.payload.data_availability?.missing_note }}</p>
          </div>

          <div v-if="region" class="card wide">
            <h4>{{ t('cause.card.region') }}</h4>
            <p>
              {{ t('cause.region.climateType') }}<b class="hl">{{ region.climate_type }}</b>
              <span v-if="(region.climate_type_multi || []).length > 1" class="item-meta">
                {{ t('cause.region.multiHit', { list: region.climate_type_multi.join(listSep) }) }}
              </span>
            </p>
            <p>{{ t('cause.region.overlay') }}<b>{{ (region.overlay_features || []).join(listSep) || t('cause.region.none') }}</b></p>
            <p>{{ t('cause.region.mainControls') }}<b>{{ (region.main_controls || []).join(listSep) || t('cause.region.undetermined') }}</b>；
              {{ t('cause.region.paradigm') }}<b>{{ region.analysis_paradigm }}</b>；
              {{ t('cause.region.confidenceLabel') }}<span class="chip" :class="region.determination_confidence === '高' ? 'c-high' : (region.determination_confidence === '中' ? 'c-mid' : 'c-low')">{{ region.determination_confidence }}</span>
            </p>
            <p class="item-meta">{{ t('cause.region.package', { pkg: region.region_package, cal: region.calibration_note }) }}</p>
            <p class="item-meta">{{ t('cause.region.thresholds', { v: region.threshold_system }) }}</p>
            <div v-if="region.determination_inputs" class="kv">
              <span v-for="(v, k) in region.determination_inputs" :key="k" class="chip tiny">{{ k }}={{ v }}</span>
            </div>
            <p v-if="(region.determination_rules_hit || []).length" class="item-meta">
              {{ t('cause.region.rulesHit', { list: region.determination_rules_hit.join(clauseSep) }) }}
            </p>
            <p v-if="(region.data_missing || []).length" class="warn-text">
              {{ t('cause.region.dataMissing', { list: region.data_missing.join(listSep) }) }}
            </p>
            <p v-if="region.note" class="item-meta">{{ region.note }}</p>
          </div>

          <div v-if="vis" class="card wide">
            <h4>{{ t('cause.card.visualization') }}</h4>
            <CauseRadar v-if="vis.radar?.indicator?.length" :radar="vis.radar" :aria-label="t('cause.radar.aria')" :labels="radarLabels" />
            <CauseConfidenceBars v-if="vis.confidence_bars?.series?.length" :bars="vis.confidence_bars" :labels="barLabels" />
            <div v-if="vis.caption" class="caption">
              <p class="item-meta"><b>{{ t('cause.caption.title') }}</b>{{ t('cause.caption.mustHaveAll') }}</p>
              <p class="item-meta">{{ t('cause.caption.valueBasis', { v: vis.caption.value_basis }) }}</p>
              <p class="item-meta">{{ t('cause.caption.region', { v: vis.caption.region }) }}</p>
              <p class="item-meta">{{ t('cause.caption.sampleSize', { v: vis.caption.sample_size }) }}</p>
              <p class="item-meta">{{ t('cause.caption.analysisUnit', { v: vis.caption.analysis_unit }) }}</p>
              <p class="item-meta">{{ t('cause.caption.missing', { v: vis.caption.missing_note }) }}</p>
            </div>
          </div>

          <div class="card wide">
            <h4>{{ t('cause.card.hypotheses') }}</h4>
            <div v-for="h in current.payload.cause_hypotheses" :key="h.rank" class="hyp">
              <div class="hyp-head">
                <span class="hyp-rank">{{ h.rank }}</span>
                <span class="hyp-cause">{{ h.cause }}</span>
                <span class="chip" :class="confClass(h.confidence)">{{ h.confidence }}</span>
              </div>
              <ul class="evi">
                <li v-for="(e, i) in h.evidence" :key="i">{{ e }}</li>
              </ul>
              <p v-if="h.mechanism" class="item-meta"><b>{{ t('cause.hyp.mechanism') }}</b>{{ h.mechanism }}</p>
              <p v-if="h.rule_hits?.length" class="item-meta"><b>{{ t('cause.hyp.rules') }}</b>{{ h.rule_hits.join(clauseSep) }}</p>
            </div>
          </div>

          <div class="card">
            <h4>{{ t('cause.card.excluded') }}</h4>
            <ul class="evi">
              <li v-for="(x, i) in current.payload.excluded_causes" :key="i"><b>{{ x.cause }}</b> — {{ x.reason }}</li>
              <li v-if="!current.payload.excluded_causes?.length" class="item-meta">{{ t('cause.card.noExcluded') }}</li>
            </ul>
          </div>

          <div class="card">
            <h4>{{ t('cause.card.maintenance') }}</h4>
            <p>{{ t('cause.maint.hasHistory') }}<b>{{ current.payload.maintenance_analysis?.has_maintenance_history ? t('cause.maint.yes') : t('cause.maint.no') }}</b></p>
            <p>{{ t('cause.maint.failureType') }}<b class="hl">{{ current.payload.maintenance_analysis?.failure_type }}</b></p>
            <p class="item-meta">{{ t('cause.maint.recurrence') }}{{ current.payload.maintenance_analysis?.recurrence_cycle }}</p>
            <p v-if="current.payload.maintenance_analysis?.repeated_maintenance_alert" class="warn-text">
              {{ t('cause.maint.alert') }}
            </p>
          </div>

          <div class="card wide">
            <h4>{{ t('cause.card.verification') }}</h4>
            <table class="tbl">
              <thead><tr><th style="width:70px">{{ t('cause.tbl.priority') }}</th><th style="width:38%">{{ t('cause.tbl.method') }}</th><th>{{ t('cause.tbl.target') }}</th></tr></thead>
              <tbody>
                <tr v-for="(v, i) in current.payload.verification_suggestions" :key="i">
                  <td><span class="chip tiny" :class="v.priority === '高' ? 'c-low' : 'c-mid'">{{ v.priority }}</span></td>
                  <td>{{ v.method }}</td>
                  <td>{{ v.target }}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="card wide">
            <h4>{{ t('cause.card.risk') }}</h4>
            <p>{{ current.payload.risk_note }}</p>
          </div>

          <!-- 程序指标（可核验） -->
          <div class="card wide metrics">
            <h4>{{ t('cause.card.metrics') }}</h4>
            <p v-if="!features" class="item-meta">{{ t('cause.metrics.noFeatures') }}</p>
            <template v-else>
              <div class="metric-grid">
                <div class="metric">
                  <span class="m-label">{{ t('cause.metric.window') }}</span>
                  <span class="m-val">{{ t('cause.metric.windowVal', { days: features.window?.days, active: features.window?.active_days }) }}</span>
                </div>
                <div class="metric">
                  <span class="m-label">{{ t('cause.metric.thresholds') }}</span>
                  <span class="m-val mono">P85 {{ features.weather_context?.thresholds?.p85 }} · P90 {{ features.weather_context?.thresholds?.p90 }} · P95 {{ features.weather_context?.thresholds?.p95 }}</span>
                </div>
                <div class="metric">
                  <span class="m-label">{{ t('cause.metric.coupling') }}</span>
                  <span class="m-val">{{ t('cause.metric.couplingVal', { verdict: features.water_load_coupling?.superadditive ? t('cause.metric.couplingSuper') : t('cause.metric.couplingNone'), ratio: features.water_load_coupling?.coupling_ratio }) }}</span>
                </div>
                <div class="metric">
                  <span class="m-label">{{ t('cause.metric.maintenanceMatch') }}</span>
                  <span class="m-val">{{ t('cause.metric.patchVal', { patch: features.maintenance?.patch_points, onPatch: features.maintenance?.on_patch, ratio: features.maintenance?.failure_ratio }) }}</span>
                </div>
                <div class="metric">
                  <span class="m-label">{{ t('cause.metric.sensitivity') }}</span>
                  <span class="m-val">{{ t('cause.metric.sensitivityVal', { p85: features.threshold_sensitivity?.P85, p90: features.threshold_sensitivity?.P90, p95: features.threshold_sensitivity?.P95, verdict: features.threshold_sensitivity?.robust ? t('cause.metric.robust') : t('cause.metric.sensitive') }) }}</span>
                </div>
                <div class="metric">
                  <span class="m-label">{{ t('cause.metric.timeQuality') }}</span>
                  <span class="m-val">{{ t('cause.metric.timeQualityVal', { verdict: features.time_quality?.verdict === 'batch' ? t('cause.metric.batchDistribution') : t('cause.metric.dailyDiscovery'), pct: Math.round((features.time_quality?.top3_share || 0) * 100) }) }}</span>
                </div>
              </div>
              <details class="lag">
                <summary>{{ t('cause.lag.summary') }}</summary>
                <table class="tbl">
                  <thead><tr><th>{{ t('cause.lag.var') }}</th><th>{{ t('cause.lag.peakLag') }}</th><th>{{ t('cause.lag.corr') }}</th><th>{{ t('cause.lag.leadPeak') }}</th><th>{{ t('cause.lag.verdict') }}</th></tr></thead>
                  <tbody>
                    <tr v-for="(v, k) in features.lag_significant || {}" :key="k">
                      <td class="mono">{{ k }}</td>
                      <td>{{ t('cause.lag.days', { n: v.lag_days }) }}</td>
                      <td class="mono">{{ v.r }}</td>
                      <td class="mono">{{ v.lead_r }}</td>
                      <td>{{ v.pseudo ? t('cause.lag.pseudo') : t('cause.lag.real') }}</td>
                    </tr>
                    <tr v-if="!Object.keys(features.lag_significant || {}).length">
                      <td colspan="5" class="item-meta">{{ t('cause.lag.none') }}</td>
                    </tr>
                  </tbody>
                </table>
              </details>
              <details class="lag">
                <summary>{{ t('cause.events.summary') }}</summary>
                <table class="tbl">
                  <tbody>
                    <tr><td>{{ t('cause.events.rain06') }}</td><td>{{ features.event_alignment?.rain?.windows?.['0-6']?.mean_daily_increment }}</td>
                        <td>{{ t('cause.events.rain721') }}</td><td>{{ features.event_alignment?.rain?.windows?.['7-21']?.mean_daily_increment }}{{ t('cause.events.baseline', { v: features.event_alignment?.rain?.baseline_daily }) }}</td></tr>
                    <tr><td>{{ t('cause.events.freezeThaw') }}</td><td>{{ features.event_alignment?.temperature?.freeze_thaw?.mean_daily_increment }}{{ t('cause.events.times', { n: features.event_alignment?.temperature?.freeze_thaw?.events }) }}</td>
                        <td>{{ t('cause.events.coldSnap') }}</td><td>{{ features.event_alignment?.temperature?.cold_snap_8c?.mean_daily_increment }}{{ t('cause.events.times', { n: features.event_alignment?.temperature?.cold_snap_8c?.events }) }}</td></tr>
                  </tbody>
                </table>
              </details>
            </template>
          </div>
        </div>

        <details class="nl" open>
          <summary>{{ t('cause.nl.summary') }}</summary>
          <pre class="nl-text">{{ nlText }}</pre>
        </details>
      </div>
    </section>
  </div>
</template>

<style scoped>
/* ============================================================
   暗色 / 浅色取色口径 —— 本文件样式块的**唯一**取色入口
   ------------------------------------------------------------
   本页颜色一律走 CSS 变量，不写死浅色底：theme.css 的
   :root[data-theme='dark']（以及「跟随系统」那一份）覆盖同名令牌后，整页跟着换肤：
     · 页面底          → var(--color-background)              （暗 #0b1220）
     · 面板 / 卡片底   → var(--color-card)                    （暗 #131c2e）
     · 正文 / 次级文字 → var(--color-card-foreground) / var(--color-muted-foreground)
     · 描边 / 分隔线   → var(--color-border)                  （暗 #27324a）
     · 行 hover 的淡底 → var(--color-muted)                   （暗 #1b2438）
     · 主按钮          → var(--color-primary) + var(--color-on-primary)

   令牌覆盖不到的部分（蓝色淡染的选中底、语义色胶囊、进度条槽、骨架屏渐变）
   收敛成下面这组**页面桥变量 --cause-***：
     浅色基准 = 本页原有写死值（浅色观感逐项保持不变），暗色值统一写在文件末尾
     「暗色覆盖」一节 —— 改暗色只改那一处，不散落到各条规则里。

   圆角 / 间距 / 字号沿用本页既有节奏（10px 面板、8px 卡片、6px 控件…）：
   只把与设计令牌**等值**的圆角换成 var(--radius-*)；10px 没有等值令牌（lg=12px），
   保留原值以免改动既有节奏。滚动条不在此处自写样式，全站走 styles/scrollbar.css。
   ============================================================ */
.cause-page {
  flex: 1;
  display: flex;
  gap: 20px;
  padding: 20px;
  min-height: 0;
  background: var(--color-background);
  color: var(--color-foreground);

  /* ---- 页面桥变量（浅色基准 = 本页原有写死值） ---- */
  --cause-heading: var(--color-primary);        /* 卡片标题 / 强调字 / 幽灵按钮字（暗色抬亮，见末尾） */
  --cause-field-bg: var(--color-card);          /* 输入框 / 下拉 / 幽灵按钮底 */
  --cause-subcard-bg: var(--color-card);        /* 结果卡 / 说明卡底 */
  --cause-row-bg: var(--color-card);            /* 批次列表行底 */
  --cause-row-line: transparent;                /* 行的发丝线：浅色保持原观感（无描边），暗色补上 */
  --cause-row-hover: var(--color-muted);        /* 行 hover（令牌） */
  --cause-row-on: #eff6ff;                      /* 行选中：蓝色淡染（令牌里没有等值色，故用桥变量） */
  --cause-track: #e5e7eb;                       /* 进度条 / 占比条槽 */
  --cause-dot: #cbd5e1;                         /* 阶段指示点（未到达） */
  --cause-ring-soft: rgba(30, 64, 175, .16);    /* 当前阶段点的柔光圈 */
  --cause-spinner: #c7d2fe;                     /* 加载转圈（未完成段） */
  --cause-done: #16a34a;                        /* 完成 / 成功（勾、阶段点、任务状态） */
  --cause-metric-bar: #dbeafe;                  /* 指标块左侧强调条 */
  --cause-tint-soft: #eff6ff;                   /* 名次圆点的蓝色淡底 */
  --cause-chip-bg: var(--color-muted);          /* 中性胶囊底（暗色要比卡面亮一档，否则会"融进卡里"） */
  --cause-none-bg: #e2e8f0;                     /* "缺失 / 无法判断"胶囊底（比中性胶囊更平） */
  --cause-progress-bg: #f8fbff;                 /* 分析进度面板底 */
  --cause-progress-line: #dbeafe;               /* 分析进度面板描边 */
  --cause-warn-bg: #fffbeb;                     /* 警示条底 */
  --cause-warn-line: #fde68a;
  --cause-warn-ink: #92400e;                    /* 警示字（同时也是 .warn-text） */
  --cause-danger-bg: #fef2f2;                   /* 错误条底 */
  --cause-danger-line: #fecaca;
  --cause-danger-ink: #991b1b;
  --cause-ok-bg: #dcfce7;                       /* 置信度=高 / 数据可得 */
  --cause-ok-ink: #166534;
  --cause-mid-bg: #fef9c3;                      /* 置信度=中 */
  --cause-mid-ink: #854d0e;
  --cause-low-bg: #fee2e2;                      /* 置信度=低 */
  --cause-low-ink: #991b1b;
  --cause-warnchip-bg: #fef3c7;                 /* 警示胶囊（降级 / 重复养护 / 红线） */
  --cause-warnchip-ink: #92400e;
}
.panel {
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: 10px;                     /* 本页既有节奏（10px 无等值令牌，保留） */
  box-shadow: var(--shadow-sm);
  color: var(--color-card-foreground);
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.left { width: 340px; flex: 0 0 340px; padding: 12px; gap: 10px; overflow: hidden; }
.right { flex: 1; padding: 16px 18px; overflow-y: auto; scroll-behavior: smooth; }
.block { display: flex; flex-direction: column; gap: 8px; }
.block.grow { flex: 1; min-height: 0; }
.block-head { display: flex; justify-content: space-between; align-items: center; font-size: 13px; font-weight: 600; }
.count { font-size: 11px; color: var(--color-muted-foreground); font-weight: 400; }
.row { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 13px; }
.row.actions { justify-content: flex-start; gap: 10px; }
.label { color: var(--color-muted-foreground); }
/* 输入框 / 下拉：暗色下底比面板亮一档（--cause-field-bg），描边走 --color-border，
   否则"深底 + 深输入框"会看不出边界（原来写死白色时是"深底压白块"，同样不可读）。 */
.sel, .search { border: 1px solid var(--color-border); border-radius: var(--radius-sm); padding: 5px 8px; font-size: 12px; background: var(--cause-field-bg); color: var(--color-card-foreground); max-width: 190px; }
.sel.small { max-width: 118px; }
.search::placeholder { color: var(--color-muted-foreground); }
.filters { display: flex; gap: 6px; }
.filters .search { flex: 1; max-width: none; }
.toggles { display: flex; gap: 12px; font-size: 12px; color: var(--color-muted-foreground); }
.chk { display: flex; align-items: center; gap: 4px; cursor: pointer; }
/* 复选框的"选中色"用令牌钉住：原生控件的默认蓝/白面由 html color-scheme 决定，
   不同 Chromium 版本不一致，accent-color 让两套主题都落在本项目的品牌色上 */
.chk input { accent-color: var(--color-primary); cursor: pointer; }
.btn { border: 1px solid var(--color-primary); background: var(--color-primary); color: var(--color-on-primary); border-radius: var(--radius-sm); padding: 6px 10px; font-size: 13px; cursor: pointer; transition: opacity .15s; }
/* 幽灵按钮：底用 --cause-field-bg（暗色下比面板亮一档，才看得出是个可点的块），
   字用 --cause-heading（浅色 = --color-primary，暗色抬到 --color-secondary：
   #3b82f6 压在深色按钮面上只有约 3.9:1，12px 小字不达标） */
.btn.ghost { background: var(--cause-field-bg); color: var(--cause-heading); }
.btn.ghost:hover:not(:disabled) { background: var(--color-muted); }
.btn.tiny { padding: 3px 8px; font-size: 12px; }
.btn:disabled { opacity: .45; cursor: not-allowed; }
.hint { font-size: 12px; color: var(--color-muted-foreground); }
.warn-text { color: var(--cause-warn-ink); font-size: 12px; }
.hl { color: var(--cause-heading); }
.list { overflow-y: auto; display: flex; flex-direction: column; gap: 4px; min-height: 60px; }
.list.small { max-height: 160px; }
/* 批次列表行：底=--cause-row-bg、发丝线=--cause-row-line（浅色透明 = 原观感，暗色补 1px）、
   hover=--color-muted、选中=--cause-row-on（蓝色淡染）+ 主色边框 —— 四档层次，深底上也分得清 */
.item { text-align: left; border: 1px solid var(--cause-row-line); background: var(--cause-row-bg); border-radius: var(--radius-sm); padding: 6px 8px; cursor: pointer; display: flex; flex-direction: column; gap: 3px; transition: border-color .15s, background .15s; }
.item:hover:not(:disabled) { border-color: var(--color-primary); background: var(--cause-row-hover); }
.item.on { background: var(--cause-row-on); border-color: var(--color-primary); }
.item:disabled { opacity: .75; }
.item-top { display: flex; align-items: center; gap: 6px; }
.item-name { font-size: 12px; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.item-meta { font-size: 11px; color: var(--color-muted-foreground); }
.done { color: var(--cause-done); font-size: 11px; }
.bar { display: block; height: 3px; background: var(--cause-track); border-radius: 2px; overflow: hidden; }
.bar i { display: block; height: 100%; background: var(--color-primary); opacity: .55; }
.spinner { width: 11px; height: 11px; border: 2px solid var(--cause-spinner); border-top-color: var(--color-primary); border-radius: 50%; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

/* 骨架屏 */
.sk-list { display: flex; flex-direction: column; gap: 6px; }
.sk-item { height: 44px; border-radius: var(--radius-sm); background: linear-gradient(90deg, var(--color-muted) 25%, var(--color-border) 37%, var(--color-muted) 63%); background-size: 400% 100%; animation: sk 1.3s ease infinite; }
@keyframes sk { 0% { background-position: 100% 50%; } 100% { background-position: 0 50%; } }

/* 进度 */
/* 进度面板：一组蓝色淡染（令牌里没有等值色）⇒ 底色/描边走桥变量，暗色改为半透明淡染 */
.progress { border: 1px solid var(--cause-progress-line); background: var(--cause-progress-bg); border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; }
.prog-head { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 8px; }
.prog-title { font-size: 14px; font-weight: 600; }
.prog-time { font-size: 13px; color: var(--cause-heading); }
.prog-bar { height: 6px; background: var(--cause-track); border-radius: 3px; overflow: hidden; }
.prog-bar i { display: block; height: 100%; background: linear-gradient(90deg, var(--color-secondary), var(--color-primary)); transition: width .35s ease; }
.prog-steps { list-style: none; margin: 10px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 4px 14px; font-size: 12px; color: var(--color-muted-foreground); }
.prog-steps li { display: flex; align-items: center; gap: 6px; }
.prog-steps .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--cause-dot); }
.prog-steps li.cur { color: var(--cause-heading); font-weight: 600; }
.prog-steps li.cur .dot { background: var(--color-primary); box-shadow: 0 0 0 3px var(--cause-ring-soft); }
.prog-steps li.done { color: var(--cause-done); }
.prog-steps li.done .dot { background: var(--cause-done); }

/* 结果 */
.res-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.res-title h3 { margin: 0 0 2px; font-size: 16px; }
.res-tools { display: flex; gap: 6px; flex-wrap: wrap; }
.chips { display: flex; gap: 6px; flex-wrap: wrap; margin: 10px 0; }
/* 胶囊：中性那颗走 --cause-chip-bg / --color-muted-foreground；语义色（高/中/低/警示）
   是一组"淡底 + 深字"，浅色值保持原样，暗色由文件末尾换成"半透明淡染 + 提亮字色" */
.chip { font-size: 11px; border-radius: 999px; padding: 2px 8px; background: var(--cause-chip-bg); color: var(--color-muted-foreground); white-space: nowrap; }
.chip.tiny { font-size: 10.5px; padding: 1px 7px; }
.chip.c-high, .chip.ok { background: var(--cause-ok-bg); color: var(--cause-ok-ink); }
.chip.c-mid { background: var(--cause-mid-bg); color: var(--cause-mid-ink); }
.chip.c-low { background: var(--cause-low-bg); color: var(--cause-low-ink); }
.chip.c-none { background: var(--cause-none-bg); color: var(--color-muted-foreground); }
.chip.warn { background: var(--cause-warnchip-bg); color: var(--cause-warnchip-ink); }
.banner { font-size: 12.5px; border-radius: var(--radius-md); padding: 8px 12px; margin: 8px 0; line-height: 1.7; }
.banner.warn { background: var(--cause-warn-bg); border: 1px solid var(--cause-warn-line); color: var(--cause-warn-ink); }
.alert { display: flex; align-items: center; justify-content: space-between; gap: 10px; background: var(--cause-danger-bg); border: 1px solid var(--cause-danger-line); color: var(--cause-danger-ink); border-radius: var(--radius-md); padding: 8px 12px; font-size: 13px; margin-bottom: 12px; }
.empty h3 { margin: 0 0 12px; font-size: 15px; }
.steps-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }
/* 空态三张说明卡（① 程序算指标 ② 模型做归因 ③ 校验与分级）：
   浅色 = 白卡 + 描边 + 极淡投影；暗色下 --cause-subcard-bg 抬到比面板亮一档，
   配合末尾那条 --shadow-md ⇒ 深底上"有边、有层次" */
.sc { border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 12px; font-size: 12.5px; background: var(--cause-subcard-bg); box-shadow: var(--shadow-sm); }
.sc b { color: var(--cause-heading); }
.sc p { margin: 6px 0 0; color: var(--color-muted-foreground); line-height: 1.7; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; }
/* 结果卡片：底 = --cause-subcard-bg（浅色 = 卡白；暗色比面板亮一档 ⇒ 深底上有层次），
   描边 = --color-border；投影沿用 base.css 的 .card { box-shadow: var(--shadow-md) }，
   暗色下该令牌自动换成"更实的黑投影"（theme.css 第 1 节），无需另写规则 */
.card { border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 12px 14px; font-size: 13px; background: var(--cause-subcard-bg); color: var(--color-card-foreground); }
.card.wide { grid-column: 1 / -1; }
.card h4 { margin: 0 0 8px; font-size: 13px; color: var(--cause-heading); }
.big { font-size: 15px; font-weight: 600; margin: 0 0 4px; }
.avail { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 6px; }
.kv { display: flex; gap: 6px; flex-wrap: wrap; margin: 6px 0; }
.caption { margin-top: 10px; border-top: 1px dashed var(--color-border); padding-top: 8px; }
.hyp { border-top: 1px dashed var(--color-border); padding-top: 10px; margin-top: 10px; }
.hyp:first-of-type { border-top: none; margin-top: 0; padding-top: 0; }
.hyp-head { display: flex; align-items: center; gap: 6px; }
.hyp-rank { width: 20px; height: 20px; border-radius: 50%; background: var(--cause-tint-soft); color: var(--cause-heading); font-size: 11px; display: inline-flex; align-items: center; justify-content: center; }
.hyp-cause { flex: 1; font-weight: 600; }
.evi { margin: 6px 0 4px 18px; padding: 0; line-height: 1.8; }
.tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.tbl th, .tbl td { border-bottom: 1px solid var(--color-border); padding: 5px 6px; text-align: left; vertical-align: top; }
.tbl th { color: var(--color-muted-foreground); font-weight: 600; }
.metric-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 8px 16px; }
.metric { display: flex; flex-direction: column; gap: 2px; border-left: 2px solid var(--cause-metric-bar); padding-left: 8px; }
.m-label { font-size: 11.5px; color: var(--color-muted-foreground); }
.m-val { font-size: 12.5px; }
.lag { margin-top: 10px; }
.lag summary { cursor: pointer; font-size: 12.5px; color: var(--cause-heading); }
.nl { margin-top: 14px; }
.nl summary { cursor: pointer; font-size: 13px; font-weight: 600; }
.nl-text { white-space: pre-wrap; background: var(--color-muted); border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: 12px; font-size: 12.5px; line-height: 1.8; margin-top: 8px; font-family: inherit; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.task { display: flex; justify-content: space-between; font-size: 12px; padding: 2px 0; }
.task-state { color: var(--color-muted-foreground); }
.task-state.done { color: var(--cause-done); }
.task-state.fail { color: var(--cause-danger-ink); }

/* ============================================================
   暗色覆盖（**只写在本文件里**，不动 styles/theme.css）
   ------------------------------------------------------------
   令牌能自动换肤的部分，上面已全部走 var(--color-*)；这里只处理两类：
     ① 桥变量的暗色值 —— 蓝色淡染（行选中 / 进度面板 / 名次圆点）、语义色胶囊
        （高/中/低/警示）、进度条槽、转圈、强调条等"令牌覆盖不到"的淡彩。
        选择器 `:root[data-theme='dark'] .cause-page` 比 `.cause-page[data-v-…]`
        多一层属性选择器 ⇒ 权重更高（(0,4,0) vs (0,2,0)），与加载顺序无关地盖过浅色那份。
     ② 深底上必须额外补的三处：面板/说明卡的层次、卡片标题的对比度、选中行的强调。

   暗色取色口径（不新造一套配色，只从下面两处取）：
     · theme.css 第 1 节的令牌：--color-card #131c2e、--color-muted #1b2438、
       --color-border #27324a、--color-muted-foreground #9fb0c9、--color-secondary #60a5fa；
     · theme.css 已用过的深色控件面与行状态（第 2.1 / 7.2b 节）：
       控件面 #1b2537、行 hover #24304a、行选中 #2a3752；
       语义色沿用第 7.4 节的提亮手法：成功 #7ee2a8、警示 #f0b45e、失败/低 #ff9b9b。
   ---- */
:root[data-theme='dark'] .cause-page {
  /* 标题 / 强调字：#3b82f6 压在 #131c2e 上约 4.3:1（13px 标题偏紧）⇒ 抬到 --color-secondary（≈6.6:1） */
  --cause-heading: var(--color-secondary);
  /* 输入框 / 下拉 / 幽灵按钮：比面板亮一档，深底上才看得出"这是个可点的块" */
  --cause-field-bg: #1b2537;
  /* 结果卡 / 说明卡：比面板亮一档 ⇒ 有边、有层次（配合下面那条 --shadow-md） */
  --cause-subcard-bg: var(--color-muted);
  /* 列表行四档：底 → hover → 选中（选中比 hover 再实一档，深底上"明显高亮"） */
  --cause-row-bg: var(--color-muted);
  --cause-row-line: var(--color-border);
  --cause-row-hover: #24304a;
  --cause-row-on: #2a3752;
  /* 条槽 / 指示点 / 转圈 / 当前阶段的柔光圈 */
  --cause-track: var(--color-border);
  --cause-dot: var(--color-muted-foreground);
  --cause-ring-soft: rgba(96, 165, 250, .22);
  --cause-spinner: rgba(148, 178, 220, .3);
  --cause-done: #4ade80;
  --cause-metric-bar: rgba(96, 165, 250, .42);
  --cause-tint-soft: rgba(96, 165, 250, .16);
  /* 胶囊：卡面（#1b2438）本身就很暗，胶囊底要比卡面再亮一档才看得出是个"标签" */
  --cause-chip-bg: rgba(148, 178, 220, .14);
  --cause-none-bg: rgba(148, 178, 220, .08);
  --cause-progress-bg: rgba(96, 165, 250, .08);
  --cause-progress-line: rgba(96, 165, 250, .32);
  /* 语义色：淡底半透明 + 提亮字色（浅色那套"深字压淡底"在深底上会变成一块块浅斑） */
  --cause-warn-bg: rgba(240, 180, 94, .12);
  --cause-warn-line: rgba(240, 180, 94, .34);
  --cause-warn-ink: #f0b45e;
  --cause-danger-bg: rgba(239, 68, 68, .14);
  --cause-danger-line: rgba(239, 68, 68, .36);
  --cause-danger-ink: #ff9b9b;
  --cause-ok-bg: rgba(34, 197, 94, .18);
  --cause-ok-ink: #7ee2a8;
  --cause-mid-bg: rgba(240, 180, 94, .18);
  --cause-mid-ink: #f0b45e;
  --cause-low-bg: rgba(239, 68, 68, .2);
  --cause-low-ink: #ff9b9b;
  --cause-warnchip-bg: rgba(240, 180, 94, .16);
  --cause-warnchip-ink: #f0b45e;
}

/* 上面那份再挂一份到"跟随系统"的选择器上：直接打开 /#/cause 时可能还没有任何 JS 写过
   <html data-theme>（initTheme 只在 /#/globe、/#/qatar 挂载时调用），此时暗色只由系统偏好
   决定 —— 不复制这一份的话，会出现"令牌已变深、桥变量还是浅色"的深底浅块（正是本次要修的症状）。
   （theme.css 第 65-85 行对令牌是同样的取舍：两处必须同步。） */
@media (prefers-color-scheme: dark) {
  :root:not([data-theme='light']) .cause-page {
    --cause-heading: var(--color-secondary);
    --cause-field-bg: #1b2537;
    --cause-subcard-bg: var(--color-muted);
    --cause-row-bg: var(--color-muted);
    --cause-row-line: var(--color-border);
    --cause-row-hover: #24304a;
    --cause-row-on: #2a3752;
    --cause-track: var(--color-border);
    --cause-dot: var(--color-muted-foreground);
    --cause-ring-soft: rgba(96, 165, 250, .22);
    --cause-spinner: rgba(148, 178, 220, .3);
    --cause-done: #4ade80;
    --cause-metric-bar: rgba(96, 165, 250, .42);
    --cause-tint-soft: rgba(96, 165, 250, .16);
    --cause-chip-bg: rgba(148, 178, 220, .14);
    --cause-none-bg: rgba(148, 178, 220, .08);
    --cause-progress-bg: rgba(96, 165, 250, .08);
    --cause-progress-line: rgba(96, 165, 250, .32);
    --cause-warn-bg: rgba(240, 180, 94, .12);
    --cause-warn-line: rgba(240, 180, 94, .34);
    --cause-warn-ink: #f0b45e;
    --cause-danger-bg: rgba(239, 68, 68, .14);
    --cause-danger-line: rgba(239, 68, 68, .36);
    --cause-danger-ink: #ff9b9b;
    --cause-ok-bg: rgba(34, 197, 94, .18);
    --cause-ok-ink: #7ee2a8;
    --cause-mid-bg: rgba(240, 180, 94, .18);
    --cause-mid-ink: #f0b45e;
    --cause-low-bg: rgba(239, 68, 68, .2);
    --cause-low-ink: #ff9b9b;
    --cause-warnchip-bg: rgba(240, 180, 94, .16);
    --cause-warnchip-ink: #f0b45e;
  }
}

/* ② 深底上的"层次"：左右两块面板与说明卡各加一层更实的投影（浅色下只有极淡的 --shadow-sm）。
   结果卡片 .card 不必写 —— base.css 的 .card 已给 var(--shadow-md)，暗色自动换成"黑投影"。 */
:root[data-theme='dark'] .cause-page .panel,
:root[data-theme='dark'] .cause-page .sc {
  box-shadow: var(--shadow-md);
}

/* ③ 选中批次行的"明显高亮"：除填充（--cause-row-on）外再叠一圈主色内描边 + 一层投影。
   浅色下本来就是"淡蓝底 + 主色边框"，不必再加，所以这条只在暗色生效。 */
:root[data-theme='dark'] .cause-page .item.on {
  box-shadow: inset 0 0 0 1px var(--color-primary), var(--shadow-sm);
}
</style>
