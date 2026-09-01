<script setup>
import { ref, onMounted } from 'vue'

const API = '/api/v1'

const collections = ref([])
const activeCol = ref('')
const points = ref([])
const loadingCols = ref(false)
const loadingPoints = ref(false)
const error = ref(null)

/* ---- 加载集合列表 ---- */
async function loadCollections() {
  loadingCols.value = true
  error.value = null
  try {
    const resp = await fetch(`${API}/knowledge/collections`)
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    collections.value = await resp.json()
    if (collections.value.length && !activeCol.value) {
      selectCol(collections.value[0])
    } else if (activeCol.value) {
      loadPoints(activeCol.value)
    }
  } catch (e) {
    error.value = `集合加载失败：${e.message}`
  } finally {
    loadingCols.value = false
  }
}

/* ---- 加载选中集合的数据点 ---- */
async function loadPoints(name) {
  activeCol.value = name
  loadingPoints.value = true
  error.value = null
  points.value = []
  try {
    const resp = await fetch(`${API}/knowledge/points?collection=${encodeURIComponent(name)}&limit=500`)
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const data = await resp.json()
    points.value = data.points || []
  } catch (e) {
    error.value = `数据加载失败：${e.message}`
  } finally {
    loadingPoints.value = false
  }
}

function selectCol(name) {
  if (name === activeCol.value) return
  loadPoints(name)
}

/* ---- payload 标签（排除 text 原文） ---- */
function metaTags(payload) {
  if (!payload) return []
  return Object.entries(payload)
    .filter(([k]) => k !== 'text')
    .map(([k, v]) => ({ key: k, value: String(v).slice(0, 60) }))
}

/* ---- 集合名友好显示 ---- */
function colLabel(name) {
  return name.replace('collection_', '').replace('_', ' · ')
}

onMounted(loadCollections)
</script>

<template>
  <div class="kb-browse">
    <div class="kb-head">
      <div>
        <h2 class="kb-title">向量知识库</h2>
        <p class="kb-desc muted">Qdrant 服务器模式 · 全库数据浏览（通用规范 + 各租户历史案例）</p>
      </div>
      <span class="badge badge-running mono">{{ collections.length }} 个集合</span>
    </div>

    <!-- 集合 Tab -->
    <div v-if="loadingCols" class="loading muted">加载集合列表…</div>
    <div v-else class="col-tabs" role="tablist" aria-label="向量集合">
      <button
        v-for="c in collections"
        :key="c"
        class="col-tab"
        :class="{ active: c === activeCol }"
        role="tab"
        :aria-selected="c === activeCol"
        @click="selectCol(c)"
      >
        {{ colLabel(c) }}
      </button>
      <p v-if="!collections.length" class="muted col-empty">暂无集合（注册租户或导入数据后出现）</p>
    </div>

    <!-- 数据点 -->
    <div v-if="loadingPoints" class="loading muted">加载数据…</div>
    <div v-else-if="error" class="err-box" role="alert">{{ error }}</div>
    <div v-else-if="!activeCol" class="empty muted">请选择集合查看数据</div>
    <div v-else-if="!points.length" class="empty muted">
      集合「{{ activeCol }}」暂无数据（0 条向量）
    </div>
    <div v-else class="points-list">
      <div class="points-head">
        <span class="points-count mono">{{ points.length }} 条</span>
        <span class="points-col mono">{{ activeCol }}</span>
      </div>
      <article v-for="(p, i) in points" :key="p.id" class="point-card">
        <div class="point-meta">
          <span class="point-id mono">#{{ i + 1 }}</span>
          <span
            v-for="t in metaTags(p.payload)"
            :key="t.key"
            class="tag"
            :title="`${t.key}: ${t.value}`"
          >{{ t.key }}: {{ t.value }}</span>
        </div>
        <p class="point-text">{{ p.payload?.text || '（无正文）' }}</p>
      </article>
    </div>
  </div>
</template>

<style scoped>
.kb-browse {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-xl);
  max-width: 1100px;
  width: 100%;
  margin: 0 auto;
}
.kb-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-md);
  margin-bottom: var(--space-lg);
  flex-wrap: wrap;
}
.kb-title {
  font-family: var(--font-heading);
  font-size: 20px;
  margin: 0 0 4px;
}
.kb-desc { font-size: 13px; margin: 0; }

/* ---- 集合 Tab ---- */
.col-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: var(--space-lg);
}
.col-tab {
  padding: 8px 16px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  color: var(--color-muted-foreground);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all var(--transition-fast);
}
.col-tab:hover {
  border-color: var(--color-secondary);
  color: var(--color-primary);
}
.col-tab.active {
  background: linear-gradient(135deg, var(--color-primary), #2563eb);
  color: var(--color-on-primary);
  border-color: transparent;
  box-shadow: 0 3px 10px rgba(30, 64, 175, 0.25);
}
.col-empty { font-size: 13px; }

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

/* ---- 数据点列表 ---- */
.points-list { display: flex; flex-direction: column; gap: 10px; }
.points-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 4px;
  font-size: 12px;
}
.points-count { color: var(--color-accent); font-weight: 600; }
.points-col { color: var(--color-muted-foreground); }

.point-card {
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  padding: 14px 18px;
  transition: all var(--transition-fast);
}
.point-card:hover {
  border-color: var(--color-secondary);
  box-shadow: var(--shadow-md);
}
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
</style>
