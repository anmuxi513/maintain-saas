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
  { key: 'load', label: '取数：病害点位与气象序列', at: 0 },
  { key: 'feat', label: '程序特征：滞后扫描 / 事件对齐 / 养护匹配', at: 2 },
  { key: 'llm', label: '云端归因：DeepSeek 生成成因假设', at: 7 },
  { key: 'check', label: '校验：JSON schema / 置信度校正 / 措辞检查', at: 16 },
  { key: 'render', label: '渲染结论', at: 19 },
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
  ? `${Math.floor(elapsed.value / 60)} 分 ${Math.round(elapsed.value % 60)} 秒`
  : `${elapsed.value.toFixed(1)} 秒`))
const slowHint = computed(() => (analyzing.value && elapsed.value > 45
  ? `已等待 ${elapsedText.value}：DeepSeek 偶发抖动时会自动降级本地模型（约 4 分钟/段），请耐心等待或稍后重试`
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
    error.value = `路段加载失败：${e.message}`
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
    error.value = `分析失败：${e.message}`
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
    error.value = `读取历史失败：${e.message}`
  }
}

async function batchTop3() {
  if (analyzing.value) return
  error.value = ''
  try {
    const t = await req('/v1/cause/batch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tenant_code: tenantCode.value, limit: 3, provider: provider.value, save: true }),
    })
    if (!t.task_id) throw new Error(t.detail || '任务创建失败')
    tasks.value.unshift({ ...t, label: '批量 Top3' })
    poll(t.task_id)
  } catch (e) {
    error.value = `批量分析失败：${e.message}`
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

const summaryChips = computed(() => {
  const f = features.value
  const chips = []
  if (topHyp.value) chips.push({ k: '最高置信度', v: topHyp.value.confidence, cls: confClass(topHyp.value.confidence) })
  chips.push({ k: '归因模型', v: meta.value.provider || '-', cls: '' })
  if (meta.value.data_source) chips.push({ k: '数据源', v: meta.value.data_source === 'mock' ? 'MOCK（演示）' : meta.value.data_source, cls: meta.value.data_source === 'mock' ? 'warn' : 'ok' })
  if (meta.value.degraded) chips.push({ k: '状态', v: '已降级到本地模型', cls: 'warn' })
  if (meta.value.forbidden_softened) chips.push({ k: '措辞软化', v: `${meta.value.forbidden_softened} 处`, cls: '' })
  if (f?.time_quality) chips.push({ k: '时间可信度', v: f.time_quality.verdict === 'batch' ? '批次分布（滞后不可作因果）' : '逐日发现', cls: f.time_quality.verdict === 'batch' ? 'warn' : 'ok' })
  if (f?.maintenance?.repeated_maintenance_alert) chips.push({ k: '告警', v: '重复维修迹象', cls: 'warn' })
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
  const head = `# 成因分析 · ${current.value.segment_id}\n\n` +
    `> 生成时间：${new Date().toLocaleString()} | 模型：${meta.value.provider || '-'} | 数据源：${meta.value.data_source || '-'}\n` +
    (meta.value.data_source === 'mock' ? '> ⚠️ 气象与节假日为 MOCK 数据，仅供流程演示\n' : '') + '\n'
  const blob = new Blob([head + nlText.value], { type: 'text/markdown;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `成因分析-${current.value.segment_id.replace(/[|/\\]/g, '_')}.md`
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
  else error.value = `深链指定的路段未找到：${seg}（该租户可能已变更）`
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
          <span class="label">租户</span>
          <select v-model="tenantCode" class="sel" :disabled="analyzing" @change="switchTenant">
            <option v-for="x in (tenant.tenants || [])" :key="x.code" :value="x.code">
              {{ x.name }}（{{ x.code }}）
            </option>
          </select>
        </div>
        <div class="row">
          <span class="label">归因模型</span>
          <select v-model="provider" class="sel" :disabled="analyzing">
            <option value="deepseek">DeepSeek（推荐 · 约 15 秒/段）</option>
            <option value="local">本地 qwen3:1.7b（兜底 · 约 4 分钟/段）</option>
          </select>
        </div>
        <div class="row actions">
          <button class="btn ghost" :disabled="analyzing || !segs.length" @click="batchTop3">
            批量分析 Top3
          </button>
          <span class="hint">单批上限 3 段</span>
        </div>
      </div>

      <div class="block grow">
        <div class="block-head">
          <span>可分析路段 <span class="count">{{ segTotal }}</span></span>
        </div>
        <div class="filters">
          <input
            v-model="segQuery"
            class="search"
            placeholder="搜索路段 / 桩号…按 Enter 分析首条"
            :disabled="analyzing"
            @keydown="onSearchKey"
          />
          <select v-model="sortKey" class="sel small" :disabled="analyzing">
            <option value="points">按病害点数</option>
            <option value="days">按活动天数</option>
            <option value="patch">按补丁占比</option>
          </select>
        </div>
        <div class="toggles">
          <label class="chk"><input v-model="onlyAnalyzed" type="checkbox" :disabled="onlyUnanalyzed" />只看已分析</label>
          <label class="chk"><input v-model="onlyUnanalyzed" type="checkbox" :disabled="onlyAnalyzed" />只看未分析</label>
        </div>

        <div class="list" role="listbox" aria-label="可分析路段">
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
                <span v-if="analyzedSet.has(s.segment_id)" class="done" title="已有分析结果">✓</span>
                <span v-if="analyzing && analyzeSeg === s.segment_id" class="spinner" aria-hidden="true" />
              </span>
              <span class="item-meta">
                {{ s.points }} 点 · {{ s.active_days }} 天 · 补丁 {{ Math.round((s.patch_points / s.points) * 100) }}%
                <template v-if="Object.keys(s.by_morph || {}).length"> · {{ Object.keys(s.by_morph)[0] }}</template>
              </span>
              <span class="bar" aria-hidden="true">
                <i :style="{ width: Math.min(100, (s.points / (segs[0]?.points || 1)) * 100) + '%' }" />
              </span>
            </button>
            <p v-if="tenantEmpty" class="hint warn-text">
              该租户（{{ tenantCode }}）没有路面病害数据，请切换到有台账的租户（如 hneg / blcd）。
            </p>
            <p v-else-if="!filtered.length" class="hint">无匹配路段（试试清空搜索或取消筛选）</p>
          </template>
        </div>
      </div>

      <div class="block">
        <div class="block-head"><span>历史结果 <span class="count">{{ history.length }}</span></span></div>
        <div class="list small">
          <button v-for="h in history" :key="h.segment_id + h.crt_time" class="item" :disabled="analyzing" @click="openHistory(h)">
            <span class="item-top">
              <span class="item-name mono">{{ h.segment_id }}</span>
              <span class="chip tiny" :class="confClass(h.top_confidence)">{{ h.top_confidence || '-' }}</span>
            </span>
            <span class="item-meta">{{ h.provider }} · {{ String(h.crt_time).slice(5, 16).replace('T', ' ') }}</span>
          </button>
          <p v-if="!history.length" class="hint">暂无（分析后会出现在这里）</p>
        </div>
      </div>

      <div v-if="tasks.length" class="block">
        <div class="block-head"><span>批量任务</span></div>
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
        <button class="btn tiny ghost" :disabled="analyzing" @click="loadSegments">重试</button>
      </div>

      <!-- 进度（分析中） -->
      <div v-if="analyzing" class="progress" aria-live="polite">
        <div class="prog-head">
          <span class="prog-title">正在分析 <span class="mono">{{ analyzeSeg }}</span></span>
          <span class="prog-time mono">{{ elapsedText }}</span>
        </div>
        <div class="prog-bar"><i :style="{ width: Math.min(96, (stage + 1) / STAGES.length * 100) + '%' }" /></div>
        <ul class="prog-steps">
          <li v-for="(s, i) in STAGES" :key="s.key" :class="{ done: i < stage, cur: i === stage }">
            <span class="dot" aria-hidden="true" />{{ s.label }}
          </li>
        </ul>
        <p v-if="slowHint" class="hint warn-text">{{ slowHint }}</p>
      </div>

      <!-- 骨架屏 -->
      <div v-else-if="!current" class="empty">
        <h3>选择左侧任一路段开始分析</h3>
        <div class="steps-cards">
          <div class="sc"><b>1 · 程序算指标</b><p>病害构成、滞后扫描（含前移检伪）、事件对齐、水荷耦合、养护 ±20m 匹配、阈值敏感性、时间可信度</p></div>
          <div class="sc"><b>2 · 模型做归因</b><p>输出成因假设排序 / 排除项 / 验证建议；<strong>数值只能引用、不得新造</strong></p></div>
          <div class="sc"><b>3 · 校验与分级</b><p>严格 JSON 校验 + 置信度按证据上限校正；缺数据时明确写"无法判断"</p></div>
        </div>
      </div>

      <!-- 结果 -->
      <div v-else class="result">
        <header class="res-head">
          <div class="res-title">
            <h3 class="mono">{{ current.segment_id }}</h3>
            <span class="hint">
              {{ segMeta.points ? `${segMeta.points} 个病害点 · ${segMeta.active_days} 天有记录 · 补丁占比 ${Math.round((segMeta.patch_points / segMeta.points) * 100)}%` : '来自历史结果（无实时特征）' }}
            </span>
          </div>
          <div class="res-tools">
            <button class="btn tiny ghost" :disabled="analyzing" @click="copyMarkdown">{{ copied === 'md' ? '已复制 ✓' : '复制结论' }}</button>
            <button class="btn tiny ghost" @click="downloadMarkdown">下载 .md</button>
            <button class="btn tiny ghost" @click="copyDeepLink">{{ copied === 'link' ? '已复制 ✓' : '复制深链' }}</button>
            <button class="btn tiny" :disabled="analyzing" @click="analyze(segMeta.segment_id ? segMeta : { segment_id: current.segment_id })">重新分析</button>
          </div>
        </header>

        <div class="chips">
          <span v-for="c in summaryChips" :key="c.k" class="chip" :class="c.cls">{{ c.k }}：{{ c.v }}</span>
        </div>

        <div v-if="isMock" class="banner warn">
          ⚠️ 本结论基于 <b>MOCK 气象与节假日数据</b>（data_source=mock），仅用于流程演示，不得作为技术依据；接入真实数据后需重跑。
        </div>
        <div v-if="features?.time_quality?.verdict === 'batch'" class="banner warn">
          ⚠️ 病害时间为<b>批次分布</b>（Top3 天占 {{ Math.round((features.time_quality.top3_share || 0) * 100) }}%、单日最大 {{ features.time_quality.max_daily }} 点）
          → 滞后类结论<b>不可作为因果证据</b>；建议先向数据方确认 risk_time 口径。
        </div>

        <div class="cards">
          <div class="card">
            <h4>现象概述</h4>
            <p class="big">{{ (current.payload.disease_summary?.main_types || []).join('、') || '未识别主要类型' }}</p>
            <p class="item-meta">共 {{ current.payload.disease_summary?.total_count }} 个病害点</p>
            <p class="item-meta">{{ current.payload.disease_summary?.spatial_pattern }}</p>
            <p class="item-meta">{{ current.payload.disease_summary?.temporal_pattern }}</p>
          </div>

          <div class="card">
            <h4>数据可用性</h4>
            <div class="avail">
              <span v-for="(v, k) in {
                rainfall: '降雨', temperature: '温度', holiday: '节假日',
                maintenance: '养护记录', geometry: '位置', direction_lane: '方向/车道',
              }" :key="k" class="chip tiny" :class="current.payload.data_availability?.[k] ? 'c-high' : 'c-none'">
                {{ v }} {{ current.payload.data_availability?.[k] ? '✓' : '缺失' }}
              </span>
            </div>
            <p class="item-meta">{{ current.payload.data_availability?.missing_note }}</p>
          </div>

          <div class="card wide">
            <h4>成因假设排序</h4>
            <div v-for="h in current.payload.cause_hypotheses" :key="h.rank" class="hyp">
              <div class="hyp-head">
                <span class="hyp-rank">{{ h.rank }}</span>
                <span class="hyp-cause">{{ h.cause }}</span>
                <span class="chip" :class="confClass(h.confidence)">{{ h.confidence }}</span>
              </div>
              <ul class="evi">
                <li v-for="(e, i) in h.evidence" :key="i">{{ e }}</li>
              </ul>
              <p v-if="h.mechanism" class="item-meta"><b>机理：</b>{{ h.mechanism }}</p>
              <p v-if="h.rule_hits?.length" class="item-meta"><b>命中判据：</b>{{ h.rule_hits.join('；') }}</p>
            </div>
          </div>

          <div class="card">
            <h4>已排除方向</h4>
            <ul class="evi">
              <li v-for="(x, i) in current.payload.excluded_causes" :key="i"><b>{{ x.cause }}</b> — {{ x.reason }}</li>
              <li v-if="!current.payload.excluded_causes?.length" class="item-meta">无明确可排除项</li>
            </ul>
          </div>

          <div class="card">
            <h4>养护情况判断</h4>
            <p>是否有养护痕迹：<b>{{ current.payload.maintenance_analysis?.has_maintenance_history ? '有' : '未见' }}</b></p>
            <p>病害性质：<b class="hl">{{ current.payload.maintenance_analysis?.failure_type }}</b></p>
            <p class="item-meta">复发周期：{{ current.payload.maintenance_analysis?.recurrence_cycle }}</p>
            <p v-if="current.payload.maintenance_analysis?.repeated_maintenance_alert" class="warn-text">
              存在重复维修迹象，建议安排结构专项检测
            </p>
          </div>

          <div class="card wide">
            <h4>验证建议</h4>
            <table class="tbl">
              <thead><tr><th style="width:70px">优先级</th><th style="width:38%">验证手段</th><th>验证目标</th></tr></thead>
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
            <h4>风险提示</h4>
            <p>{{ current.payload.risk_note }}</p>
          </div>

          <!-- 程序指标（可核验） -->
          <div class="card wide metrics">
            <h4>程序指标（由后端计算，可核验）</h4>
            <p v-if="!features" class="item-meta">历史结果不含特征摘要，点「重新分析」可查看。</p>
            <template v-else>
              <div class="metric-grid">
                <div class="metric">
                  <span class="m-label">分析窗口</span>
                  <span class="m-val">{{ features.window?.days }} 天 / 活动 {{ features.window?.active_days }} 天</span>
                </div>
                <div class="metric">
                  <span class="m-label">本区域阈值</span>
                  <span class="m-val mono">P85 {{ features.weather_context?.thresholds?.p85 }} · P90 {{ features.weather_context?.thresholds?.p90 }} · P95 {{ features.weather_context?.thresholds?.p95 }}</span>
                </div>
                <div class="metric">
                  <span class="m-label">水荷耦合</span>
                  <span class="m-val">{{ features.water_load_coupling?.superadditive ? '存在超加性' : '未见过叠加' }}（比值 {{ features.water_load_coupling?.coupling_ratio }}）</span>
                </div>
                <div class="metric">
                  <span class="m-label">养护匹配（±20m）</span>
                  <span class="m-val">补丁 {{ features.maintenance?.patch_points }} · 落在补丁内 {{ features.maintenance?.on_patch }} · 失效占比 {{ features.maintenance?.failure_ratio }}</span>
                </div>
                <div class="metric">
                  <span class="m-label">阈值敏感性</span>
                  <span class="m-val">P85 {{ features.threshold_sensitivity?.P85 }} · P90 {{ features.threshold_sensitivity?.P90 }} · P95 {{ features.threshold_sensitivity?.P95 }} → {{ features.threshold_sensitivity?.robust ? '结论稳健' : '存在敏感性' }}</span>
                </div>
                <div class="metric">
                  <span class="m-label">时间可信度</span>
                  <span class="m-val">{{ features.time_quality?.verdict === 'batch' ? '批次分布' : '逐日发现' }}（Top3 天占 {{ Math.round((features.time_quality?.top3_share || 0) * 100) }}%）</span>
                </div>
              </div>
              <details class="lag">
                <summary>滞后扫描（显著变量 · 0~30 天，含前移检伪）</summary>
                <table class="tbl">
                  <thead><tr><th>变量</th><th>峰值滞后</th><th>相关系数</th><th>前移峰值</th><th>判定</th></tr></thead>
                  <tbody>
                    <tr v-for="(v, k) in features.lag_significant || {}" :key="k">
                      <td class="mono">{{ k }}</td>
                      <td>{{ v.lag_days }} 天</td>
                      <td class="mono">{{ v.r }}</td>
                      <td class="mono">{{ v.lead_r }}</td>
                      <td>{{ v.pseudo ? '伪相关（不作因果）' : '非伪相关' }}</td>
                    </tr>
                    <tr v-if="!Object.keys(features.lag_significant || {}).length">
                      <td colspan="5" class="item-meta">无显著变量（|r| ≥ 0.2 且样本 ≥ 30）</td>
                    </tr>
                  </tbody>
                </table>
              </details>
              <details class="lag">
                <summary>事件对齐（事件后的日均病害增量）</summary>
                <table class="tbl">
                  <tbody>
                    <tr><td>强降雨后 0~6 天</td><td>{{ features.event_alignment?.rain?.windows?.['0-6']?.mean_daily_increment }}</td>
                        <td>强降雨后 7~21 天</td><td>{{ features.event_alignment?.rain?.windows?.['7-21']?.mean_daily_increment }}（基线 {{ features.event_alignment?.rain?.baseline_daily }}）</td></tr>
                    <tr><td>冻融日后 0~15 天</td><td>{{ features.event_alignment?.temperature?.freeze_thaw?.mean_daily_increment }}（{{ features.event_alignment?.temperature?.freeze_thaw?.events }} 次）</td>
                        <td>骤降≥8℃后 0~10 天</td><td>{{ features.event_alignment?.temperature?.cold_snap_8c?.mean_daily_increment }}（{{ features.event_alignment?.temperature?.cold_snap_8c?.events }} 次）</td></tr>
                  </tbody>
                </table>
              </details>
            </template>
          </div>
        </div>

        <details class="nl" open>
          <summary>六段式自然语言（工程师阅读版）</summary>
          <pre class="nl-text">{{ nlText }}</pre>
        </details>
      </div>
    </section>
  </div>
</template>

<style scoped>
.cause-page { flex: 1; display: flex; gap: 20px; padding: 20px; min-height: 0; }
.panel { background: #fff; border: 1px solid var(--color-border, #e5e7eb); border-radius: 10px; display: flex; flex-direction: column; min-height: 0; }
.left { width: 340px; flex: 0 0 340px; padding: 12px; gap: 10px; overflow: hidden; }
.right { flex: 1; padding: 16px 18px; overflow-y: auto; scroll-behavior: smooth; }
.block { display: flex; flex-direction: column; gap: 8px; }
.block.grow { flex: 1; min-height: 0; }
.block-head { display: flex; justify-content: space-between; align-items: center; font-size: 13px; font-weight: 600; }
.count { font-size: 11px; color: var(--color-muted-foreground, #6b7280); font-weight: 400; }
.row { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 13px; }
.row.actions { justify-content: flex-start; gap: 10px; }
.label { color: var(--color-muted-foreground, #6b7280); }
.sel, .search { border: 1px solid var(--color-border, #e5e7eb); border-radius: 6px; padding: 5px 8px; font-size: 12px; background: #fff; max-width: 190px; }
.sel.small { max-width: 118px; }
.filters { display: flex; gap: 6px; }
.filters .search { flex: 1; max-width: none; }
.toggles { display: flex; gap: 12px; font-size: 12px; color: var(--color-muted-foreground, #6b7280); }
.chk { display: flex; align-items: center; gap: 4px; cursor: pointer; }
.btn { border: 1px solid var(--color-primary, #1e40af); background: var(--color-primary, #1e40af); color: #fff; border-radius: 6px; padding: 6px 10px; font-size: 13px; cursor: pointer; transition: opacity .15s; }
.btn.ghost { background: #fff; color: var(--color-primary, #1e40af); }
.btn.tiny { padding: 3px 8px; font-size: 12px; }
.btn:disabled { opacity: .45; cursor: not-allowed; }
.hint { font-size: 12px; color: var(--color-muted-foreground, #6b7280); }
.warn-text { color: #92400e; font-size: 12px; }
.hl { color: var(--color-primary, #1e40af); }
.list { overflow-y: auto; display: flex; flex-direction: column; gap: 4px; min-height: 60px; }
.list.small { max-height: 160px; }
.item { text-align: left; border: 1px solid transparent; background: #f8fafc; border-radius: 6px; padding: 6px 8px; cursor: pointer; display: flex; flex-direction: column; gap: 3px; transition: border-color .15s, background .15s; }
.item:hover:not(:disabled) { border-color: var(--color-primary, #1e40af); background: #f1f5ff; }
.item.on { background: #eff6ff; border-color: var(--color-primary, #1e40af); }
.item:disabled { opacity: .75; }
.item-top { display: flex; align-items: center; gap: 6px; }
.item-name { font-size: 12px; flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.item-meta { font-size: 11px; color: var(--color-muted-foreground, #6b7280); }
.done { color: #16a34a; font-size: 11px; }
.bar { display: block; height: 3px; background: #e5e7eb; border-radius: 2px; overflow: hidden; }
.bar i { display: block; height: 100%; background: var(--color-primary, #1e40af); opacity: .55; }
.spinner { width: 11px; height: 11px; border: 2px solid #c7d2fe; border-top-color: #1e40af; border-radius: 50%; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

/* 骨架屏 */
.sk-list { display: flex; flex-direction: column; gap: 6px; }
.sk-item { height: 44px; border-radius: 6px; background: linear-gradient(90deg, #f1f5f9 25%, #e2e8f0 37%, #f1f5f9 63%); background-size: 400% 100%; animation: sk 1.3s ease infinite; }
@keyframes sk { 0% { background-position: 100% 50%; } 100% { background-position: 0 50%; } }

/* 进度 */
.progress { border: 1px solid #dbeafe; background: #f8fbff; border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; }
.prog-head { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 8px; }
.prog-title { font-size: 14px; font-weight: 600; }
.prog-time { font-size: 13px; color: var(--color-primary, #1e40af); }
.prog-bar { height: 6px; background: #e5e7eb; border-radius: 3px; overflow: hidden; }
.prog-bar i { display: block; height: 100%; background: linear-gradient(90deg, #60a5fa, #1e40af); transition: width .35s ease; }
.prog-steps { list-style: none; margin: 10px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 4px 14px; font-size: 12px; color: var(--color-muted-foreground, #6b7280); }
.prog-steps li { display: flex; align-items: center; gap: 6px; }
.prog-steps .dot { width: 7px; height: 7px; border-radius: 50%; background: #cbd5e1; }
.prog-steps li.cur { color: var(--color-primary, #1e40af); font-weight: 600; }
.prog-steps li.cur .dot { background: #1e40af; box-shadow: 0 0 0 3px rgba(30, 64, 175, .16); }
.prog-steps li.done { color: #16a34a; }
.prog-steps li.done .dot { background: #16a34a; }

/* 结果 */
.res-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.res-title h3 { margin: 0 0 2px; font-size: 16px; }
.res-tools { display: flex; gap: 6px; flex-wrap: wrap; }
.chips { display: flex; gap: 6px; flex-wrap: wrap; margin: 10px 0; }
.chip { font-size: 11px; border-radius: 999px; padding: 2px 8px; background: #f1f5f9; color: #334155; white-space: nowrap; }
.chip.tiny { font-size: 10.5px; padding: 1px 7px; }
.chip.c-high, .chip.ok { background: #dcfce7; color: #166534; }
.chip.c-mid { background: #fef9c3; color: #854d0e; }
.chip.c-low { background: #fee2e2; color: #991b1b; }
.chip.c-none { background: #e2e8f0; color: #475569; }
.chip.warn { background: #fef3c7; color: #92400e; }
.banner { font-size: 12.5px; border-radius: 8px; padding: 8px 12px; margin: 8px 0; line-height: 1.7; }
.banner.warn { background: #fffbeb; border: 1px solid #fde68a; color: #92400e; }
.alert { display: flex; align-items: center; justify-content: space-between; gap: 10px; background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; border-radius: 8px; padding: 8px 12px; font-size: 13px; margin-bottom: 12px; }
.empty h3 { margin: 0 0 12px; font-size: 15px; }
.steps-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }
.sc { border: 1px solid var(--color-border, #e5e7eb); border-radius: 8px; padding: 12px; font-size: 12.5px; background: #fafcff; }
.sc b { color: var(--color-primary, #1e40af); }
.sc p { margin: 6px 0 0; color: var(--color-muted-foreground, #6b7280); line-height: 1.7; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 12px; }
.card { border: 1px solid var(--color-border, #e5e7eb); border-radius: 8px; padding: 12px 14px; font-size: 13px; background: #fff; }
.card.wide { grid-column: 1 / -1; }
.card h4 { margin: 0 0 8px; font-size: 13px; color: var(--color-primary, #1e40af); }
.big { font-size: 15px; font-weight: 600; margin: 0 0 4px; }
.avail { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 6px; }
.hyp { border-top: 1px dashed var(--color-border, #e5e7eb); padding-top: 10px; margin-top: 10px; }
.hyp:first-of-type { border-top: none; margin-top: 0; padding-top: 0; }
.hyp-head { display: flex; align-items: center; gap: 6px; }
.hyp-rank { width: 20px; height: 20px; border-radius: 50%; background: #eff6ff; color: #1e40af; font-size: 11px; display: inline-flex; align-items: center; justify-content: center; }
.hyp-cause { flex: 1; font-weight: 600; }
.evi { margin: 6px 0 4px 18px; padding: 0; line-height: 1.8; }
.tbl { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.tbl th, .tbl td { border-bottom: 1px solid var(--color-border, #e5e7eb); padding: 5px 6px; text-align: left; vertical-align: top; }
.tbl th { color: var(--color-muted-foreground, #6b7280); font-weight: 600; }
.metric-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 8px 16px; }
.metric { display: flex; flex-direction: column; gap: 2px; border-left: 2px solid #dbeafe; padding-left: 8px; }
.m-label { font-size: 11.5px; color: var(--color-muted-foreground, #6b7280); }
.m-val { font-size: 12.5px; }
.lag { margin-top: 10px; }
.lag summary { cursor: pointer; font-size: 12.5px; color: var(--color-primary, #1e40af); }
.nl { margin-top: 14px; }
.nl summary { cursor: pointer; font-size: 13px; font-weight: 600; }
.nl-text { white-space: pre-wrap; background: #f8fafc; border: 1px solid var(--color-border, #e5e7eb); border-radius: 8px; padding: 12px; font-size: 12.5px; line-height: 1.8; margin-top: 8px; font-family: inherit; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.task { display: flex; justify-content: space-between; font-size: 12px; padding: 2px 0; }
.task-state { color: #6b7280; }
.task-state.done { color: #16a34a; }
.task-state.fail { color: #b91c1c; }
</style>
