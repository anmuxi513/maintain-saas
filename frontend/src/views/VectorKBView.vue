<script setup>
import { ref, computed, onMounted, watch } from 'vue'

import { API_BASE as API } from '../apiBase'
// 业务词条（中/EN/ع）；只翻界面文案，租户名/集合名/条目正文等数据原样保留
import { bizT as t } from '../i18n/business'

/* ================= 模块结构 ================= */
// 模块定义：通过集合名前缀与租户表把集合归类到业务模块（label/desc 走词条，随语言切换）
const MODULES = [
  { key: 'tenant', labelKey: 'vec.mod.tenant', descKey: 'vec.mod.tenantDesc' },
  { key: 'general', labelKey: 'vec.mod.general', descKey: 'vec.mod.generalDesc' },
  { key: 'spec', labelKey: 'vec.mod.spec', descKey: 'vec.mod.specDesc' },
]

/* ================= 数据 ================= */
const tenants = ref([])          // 租户元数据（用于租户名映射）
const collections = ref([])      // 全部集合名
const points = ref([])           // 当前集合全部点
const activeModule = ref('tenant')
const activeKey = ref('')        // 当前选中的"数据源 key"（租户 code 或集合名）
const search = ref('')           // 关键词筛选
const sourceFilter = ref('all')  // 来源/分类筛选（二级筛选）
const loading = ref(false)
const error = ref(null)

// 集合名 → 易读名（词条 key；集合名本身是数据，不做翻译）
const MODULE_LABELS = {
  general_maintain: 'vec.pack.generalMaintain',
  jtg5310_full: 'vec.pack.jtg5310',
  cjj36_full: 'vec.pack.cjj36',
  cement_pavement_full: 'vec.pack.cement',
  asphalt_spec_full: 'vec.pack.asphalt',
}

/* 当前模块说明（模块行内一行展示） */
const activeModuleDesc = computed(() => t(MODULES.find((m) => m.key === activeModule.value)?.descKey || ''))

/* ============ 归类：集合 → 模块 ============ */
const byModule = computed(() => {
  const out = { tenant: [], general: [], spec: [] }
  for (const name of collections.value) {
    if (name.startsWith('collection_tenant_')) out.tenant.push(name)
    else if (name === 'collection_general_maintain') out.general.push(name)
    else out.spec.push(name)
  }
  return out
})

/* 模块下的"数据源"列表：租户模块显示租户（code），其他模块显示集合 */
const moduleSources = computed(() => {
  if (activeModule.value === 'tenant') {
    // 只列出有集合的租户（避免空租户点进去没数据），并显示租户名
    return tenants.value
      .filter((t) => byModule.value.tenant.includes(t.collection))
      .map((t) => ({ key: t.collection, label: t.name, sub: `${t.code} · ${t.collection}` }))
  }
  const names = byModule.value[activeModule.value] || []
  return names.map((n) => ({ key: n, label: keyLabel(n), sub: n }))
})

/* ============ 加载 ============ */
let reqSeq = 0            // 请求序号：丢弃过期响应，避免竞态
let kwTimer = null        // 关键词输入防抖

async function loadTenants() {
  try {
    const resp = await fetch(`${API}/auth/tenants`)
    if (resp.ok) tenants.value = await resp.json()
  } catch { /* 忽略，集合名够用 */ }
}

async function loadCollections() {
  loading.value = true
  error.value = null
  try {
    const resp = await fetch(`${API}/knowledge/collections`)
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    collections.value = await resp.json()
  } catch (e) {
    error.value = t('vec.err.load', { msg: e.message })
  } finally {
    loading.value = false
  }
}

/* 拉取当前集合数据：keyword 服务端过滤（真正的数据请求），左侧知识库列表保持展示 */
async function fetchPoints() {
  const key = activeKey.value
  if (!key) return
  const seq = ++reqSeq
  const q = search.value.trim()
  loading.value = true
  error.value = null
  try {
    const url =
      `${API}/knowledge/points?collection=${encodeURIComponent(key)}&limit=1000` +
      (q ? `&keyword=${encodeURIComponent(q)}` : '')
    const resp = await fetch(url)
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const data = await resp.json()
    if (seq !== reqSeq) return // 已有更新的请求，丢弃本次结果
    points.value = data.points || []
    // 关键词结果里已无当前分类时，自动回到"全部分类"
    if (sourceFilter.value !== 'all' && !sourceOptions.value.includes(sourceFilter.value)) {
      sourceFilter.value = 'all'
    }
  } catch (e) {
    if (seq === reqSeq) error.value = t('vec.err.points', { msg: e.message })
  } finally {
    if (seq === reqSeq) loading.value = false
  }
}

function selectSource(src) {
  if (activeKey.value === src.key) return
  activeKey.value = src.key
  sourceFilter.value = 'all'
  fetchPoints()
}

/* 切换模块：自动选中该模块第一个数据源并加载数据 */
function switchModule(m) {
  if (m === activeModule.value) return // 已是当前模块，不重置
  activeModule.value = m
  search.value = ''
  sourceFilter.value = 'all'
  reqSeq++ // 作废在途请求
  const first = moduleSources.value[0]
  if (first) {
    activeKey.value = first.key
    fetchPoints()
  } else {
    activeKey.value = ''
    points.value = []
    loading.value = false
    error.value = null
  }
}

/* 关键词输入：防抖后请求数据（不隐藏左侧知识库列表） */
watch(search, () => {
  clearTimeout(kwTimer)
  kwTimer = setTimeout(() => {
    if (activeKey.value) fetchPoints()
  }, 300)
})

/* ============ 筛选 ============ */
// 二级筛选项：从当前点提取 category/source 作为小分类
const sourceOptions = computed(() => {
  const set = new Set()
  for (const p of points.value) {
    const cat = p.payload?.category || p.payload?.source || ''
    if (cat) set.add(String(cat).slice(0, 40))
  }
  return ['all', ...set]
})

const filteredPoints = computed(() => {
  const q = search.value.trim().toLowerCase()
  const sf = sourceFilter.value
  return points.value.filter((p) => {
    const text = String(p.payload?.text || '')
    const cat = String(p.payload?.category || p.payload?.source || '')
    if (sf !== 'all' && !cat.startsWith(sf)) return false
    if (q) {
      const hay = (text + ' ' + cat).toLowerCase()
      if (!hay.includes(q)) return false
    }
    return true
  })
})

/* ============ payload 标签 ============ */
function metaTags(payload) {
  if (!payload) return []
  return Object.entries(payload)
    .filter(([k]) => k !== 'text')
    .map(([k, v]) => ({ key: k, value: String(v).slice(0, 60) }))
}

/* 数据源名友好显示（集合名是数据，只把已知集合映射成可翻译的易读名） */
function keyLabel(k) {
  const short = String(k).replace('collection_', '')
  return MODULE_LABELS[short] ? t(MODULE_LABELS[short]) : short
}

function moduleBadgeCount() {
  if (activeModule.value === 'tenant') return byModule.value.tenant.length
  return (byModule.value[activeModule.value] || []).length
}

onMounted(async () => {
  await Promise.all([loadTenants(), loadCollections()])
  // 默认选中第一个模块的首个数据源
  if (moduleSources.value.length) selectSource(moduleSources.value[0])
})
</script>

<template>
  <div class="kb-browse">
    <div class="kb-head">
      <div>
        <h2 class="kb-title">{{ t('vec.title') }}</h2>
        <p class="kb-desc muted">{{ t('vec.desc') }}</p>
      </div>
    </div>

    <!-- 一级：模块切换 + 模块说明（一行展示） -->
    <div class="mod-bar">
      <nav class="mod-tabs" role="tablist" :aria-label="t('vec.modulesAria')">
        <button
          v-for="m in MODULES"
          :key="m.key"
          class="mod-tab"
          :class="{ active: m.key === activeModule }"
          role="tab"
          :aria-selected="m.key === activeModule"
          @click="switchModule(m.key)"
        >
          <span class="mod-name">{{ t(m.labelKey) }}</span>
          <span class="mod-count mono">{{ m.key === 'tenant' ? byModule.tenant.length : (byModule[m.key] || []).length }}</span>
        </button>
      </nav>
      <p class="mod-desc muted" :title="activeModuleDesc">{{ activeModuleDesc }}</p>
    </div>

    <div class="kb-body">
      <!-- 左侧：模块内数据源列表（常驻展示，请求数据时不消失） -->
      <aside class="src-panel">
        <div class="src-list">
          <button
            v-for="s in moduleSources"
            :key="s.key"
            class="src-item"
            :class="{ active: s.key === activeKey }"
            @click="selectSource(s)"
          >
            <span class="src-label">{{ s.label }}</span>
            <span class="src-sub mono">{{ s.sub }}</span>
          </button>
          <p v-if="!moduleSources.length" class="muted src-empty">{{ t('vec.srcEmpty') }}</p>
        </div>
      </aside>

      <!-- 右侧：数据详情 -->
      <section class="data-panel">
        <!-- 顶部：当前源 + 筛选 -->
        <div v-if="activeKey" class="data-toolbar">
          <div class="data-title">
            <span class="data-name">{{ keyLabel(activeKey) }}</span>
            <span class="data-side">
              <span v-if="loading && points.length" class="updating">{{ t('vec.querying') }}</span>
              <span class="badge badge-running mono">{{ t('vec.nPoints', { shown: filteredPoints.length, total: points.length }) }}</span>
            </span>
          </div>
          <div class="filters">
            <input v-model="search" class="input search-input" type="search" :placeholder="t('vec.searchPlaceholder')" />
            <select v-if="sourceOptions.length > 1" v-model="sourceFilter" class="input source-select">
              <option value="all">{{ t('vec.allCategories') }}</option>
              <option v-for="s in sourceOptions.slice(1)" :key="s" :value="s">{{ s }}</option>
            </select>
          </div>
        </div>

        <!-- 列表 -->
        <div v-if="!activeKey" class="empty muted">{{ t('vec.pickSource') }}</div>
        <div v-else-if="loading" class="loading muted">{{ t('vec.loading') }}</div>
        <div v-else-if="error" class="err-box" role="alert">{{ error }}</div>
        <div v-else-if="!filteredPoints.length" class="empty muted">
          {{ !points.length ? (search.trim() ? t('vec.noKeywordMatch') : t('vec.sourceEmpty')) : t('vec.noCategoryMatch') }}
        </div>
        <div v-else class="points-scroll">
          <article v-for="(p, i) in filteredPoints" :key="p.id" class="point-card">
            <div class="point-meta">
              <span class="point-id mono">#{{ i + 1 }}</span>
              <span v-for="tag in metaTags(p.payload)" :key="tag.key" class="tag" :title="`${tag.key}: ${tag.value}`">{{ tag.key }}: {{ tag.value }}</span>
            </div>
            <p class="point-text">{{ p.payload?.text || t('vec.noBody') }}</p>
          </article>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
/* ---- 页面布局规范：flex 占满 .content，四周边距固定 20px，不整页滚动（详见 docs/前端页面布局规范.md）---- */
.kb-browse {
  flex: 1;
  min-width: 0;
  min-height: 0;
  width: 100%;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  padding: 20px;
  overflow: hidden;
}
.kb-head { margin-bottom: var(--space-md); flex-shrink: 0; }
.kb-title { font-family: var(--font-heading); font-size: 20px; margin: 0 0 4px; }
.kb-desc { font-size: 13px; margin: 0; }

/* ---- 模块 Tab ---- */
.mod-tabs {
  display: flex;
  gap: 6px;
  padding: 4px;
  background: var(--color-muted);
  border-radius: 12px;
  flex-shrink: 0;
}

/* 模块行：Tab + 模块说明（说明恒一行，超宽省略，悬停看全） */
.mod-bar {
  display: flex;
  align-items: center;
  gap: var(--space-md);
  margin-bottom: var(--space-md);
  flex-shrink: 0;
}
.mod-desc {
  flex: 1;
  min-width: 0;
  margin: 0;
  font-size: 12.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mod-tab {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 18px;
  border: none;
  border-radius: 9px;
  background: transparent;
  color: var(--color-muted-foreground);
  font-size: 13.5px;
  font-weight: 600;
  cursor: pointer;
  transition: all var(--transition-fast);
}
.mod-tab:hover { color: var(--color-primary); }
.mod-tab.active {
  background: var(--color-card);
  color: var(--color-primary);
  box-shadow: var(--shadow-sm);
}
.mod-count {
  font-size: 11px;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--color-border);
}
.mod-tab.active .mod-count { background: rgba(37, 99, 235, 0.12); }

/* ---- 主体两栏 ---- */
.kb-body {
  flex: 1;
  min-height: 0;
  display: flex;
  gap: var(--space-lg);
}
.src-panel {
  width: 280px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.src-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 2px;
  scrollbar-width: thin;
}
.src-list::-webkit-scrollbar { width: 8px; }
.src-list::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }
.src-item {
  text-align: left;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-card);
  cursor: pointer;
  transition: all var(--transition-fast);
}
.src-item:hover { border-color: var(--color-secondary); }
.src-item.active {
  border-color: var(--color-secondary);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.1);
}
.src-label { font-size: 13.5px; font-weight: 600; color: var(--color-foreground); }
.src-sub { font-size: 11px; color: var(--color-muted-foreground); }
.src-empty { font-size: 12.5px; padding: 10px 0; }

/* ---- 右侧数据 ---- */
.data-panel {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.data-toolbar {
  flex-shrink: 0;
  margin-bottom: var(--space-md);
}
.data-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-sm);
}
.data-name {
  font-family: var(--font-heading);
  font-size: 16px;
  font-weight: 600;
}
.data-side {
  display: flex;
  align-items: center;
  gap: 10px;
}
.updating {
  font-size: 12px;
  color: var(--color-primary);
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.updating::before {
  content: '';
  width: 12px;
  height: 12px;
  border-radius: 50%;
  border: 2px solid rgba(37, 99, 235, 0.25);
  border-top-color: var(--color-primary);
  animation: vkb-spin 0.8s linear infinite;
}
@keyframes vkb-spin { to { transform: rotate(360deg); } }
.filters { display: flex; gap: 8px; }
.search-input { flex: 1; font-size: 13px; padding: 8px 12px; }
.source-select { width: 200px; font-size: 13px; padding: 8px 10px; }

.points-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-right: 4px;
  scrollbar-width: thin;
}
.points-scroll::-webkit-scrollbar { width: 8px; }
.points-scroll::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }

.point-card {
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 14px 18px;
  transition: all var(--transition-fast);
  flex-shrink: 0;
}
.point-card:hover { border-color: var(--color-secondary); box-shadow: var(--shadow-md); }
.point-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.point-id { font-size: 11px; color: var(--color-muted-foreground); }
.tag {
  display: inline-flex;
  padding: 2px 9px;
  border-radius: 6px;
  font-size: 11px;
  font-weight: 600;
  background: var(--color-muted);
  color: var(--color-primary);
  max-width: 260px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.point-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--color-foreground);
}

/* ---- 状态 ---- */
.loading { padding: 30px 0; text-align: center; font-size: 13px; }
.empty { padding: 40px 0; text-align: center; font-size: 13px; }
.err-box {
  border: 1px solid #fecaca;
  background: #fef2f2;
  color: var(--color-destructive);
  padding: 12px 16px;
  border-radius: var(--radius-md);
  font-size: 13px;
}

@media (max-width: 900px) {
  .kb-browse { overflow-y: auto; }
  .kb-body { flex-direction: column; }
  .src-panel { width: 100%; }
  .src-list { max-height: 40vh; }
}
</style>
