<script setup>
import { ref, computed, onMounted } from 'vue'

const API = '/api/v1'

const chapters = ref([])
const stats = ref(null)
const loading = ref(false)
const error = ref(null)
const keyword = ref('')
const activeChapter = ref('')

// 搜索态：有关键词时显示所有层级（含父级），否则只显示叶子带价项
const searchActive = computed(() => keyword.value.trim().length > 0)

async function load() {
  loading.value = true
  error.value = null
  try {
    const params = new URLSearchParams()
    if (keyword.value.trim()) params.set('keyword', keyword.value.trim())
    if (activeChapter.value) params.set('chapter', activeChapter.value)
    const resp = await fetch(`${API}/knowledge/price-items?${params}`)
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const data = await resp.json()
    chapters.value = data.chapters
    stats.value = data.stats
  } catch (e) {
    error.value = `加载失败：${e.message}`
  } finally {
    loading.value = false
  }
}

function search() {
  activeChapter.value = ''
  load()
}

function selectChapter(no) {
  activeChapter.value = activeChapter.value === no ? '' : no
  load()
}

function flatCount(items) {
  let n = items.length
  for (const it of items) n += flatCount(it.children || [])
  return n
}

function pricedCount(items) {
  let n = 0
  for (const it of items) {
    if (it.price != null && it.price !== 0) n++
    n += pricedCount(it.children || [])
  }
  return n
}

onMounted(load)
</script>

<template>
  <div class="price-page">
    <div class="price-head">
      <div>
        <h2 class="price-title">细目清单</h2>
        <p class="price-desc muted">合同台账细目清单标准单价 · {{ stats ? `${stats.items} 条细目 / ${stats.priced} 条带价` : '加载中…' }}</p>
      </div>
      <div class="search-box">
        <input
          v-model="keyword"
          class="input search-input"
          type="text"
          placeholder="搜索细目名称或编号（如：坑槽、护栏、B202）"
          @keyup.enter="search"
        />
        <button class="btn btn-primary btn-sm" :disabled="loading" @click="search">搜索</button>
        <button v-if="keyword || activeChapter" class="btn btn-secondary btn-sm" @click="keyword=''; activeChapter=''; load()">重置</button>
      </div>
    </div>

    <!-- 章节 Tab -->
    <div v-if="!loading && chapters.length" class="chap-tabs">
      <button
        v-for="ch in chapters"
        :key="ch.no"
        class="chap-tab"
        :class="{ active: activeChapter === ch.no }"
        @click="selectChapter(ch.no)"
      >
        {{ ch.no }} {{ ch.name }}
        <span class="chap-count mono">{{ flatCount(ch.items) }}</span>
      </button>
    </div>

    <div v-if="loading" class="loading muted">加载中…</div>
    <div v-else-if="error" class="err-box" role="alert">{{ error }}</div>
    <div v-else-if="!chapters.length" class="loading muted">无匹配结果</div>

    <!-- 细目表格 -->
    <section v-for="ch in chapters" :key="ch.no" class="card chap-card">
      <div class="card-head">
        <h3>{{ ch.no }} {{ ch.name }}</h3>
        <span class="muted mono">{{ ch.code }}</span>
      </div>
      <div class="table-wrap">
        <table class="table price-table">
          <thead>
            <tr><th>细目编号</th><th>细目名称</th><th>单位</th><th>单价（元）</th></tr>
          </thead>
          <tbody>
            <template v-for="it in ch.items" :key="it.no">
              <tr v-if="!it.children || searchActive">
                <td class="mono">{{ it.no }}</td>
                <td>{{ it.name }}</td>
                <td class="mono">{{ it.unit }}</td>
                <td class="mono price-val">{{ it.price != null ? it.price.toFixed(2) : '—' }}</td>
              </tr>
              <template v-for="c in it.children || []" :key="c.no">
                <tr>
                  <td class="mono sub">{{ c.no }}</td>
                  <td class="sub">{{ c.name }}</td>
                  <td class="mono">{{ c.unit }}</td>
                  <td class="mono price-val">{{ c.price != null ? c.price.toFixed(2) : '—' }}</td>
                </tr>
                <template v-for="cc in c.children || []" :key="cc.no">
                  <tr>
                    <td class="mono sub2">{{ cc.no }}</td>
                    <td class="sub2">{{ cc.name }}</td>
                    <td class="mono">{{ cc.unit }}</td>
                    <td class="mono price-val">{{ cc.price != null ? cc.price.toFixed(2) : '—' }}</td>
                  </tr>
                </template>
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
.price-page {
  flex: 1;
  min-width: 0;
  min-height: 0;
  width: 100%;
  box-sizing: border-box;
  overflow-y: auto;
  padding: 20px;
}
.price-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-md);
  margin-bottom: var(--space-lg);
  flex-wrap: wrap;
}
.price-title { font-family: var(--font-heading); font-size: 20px; margin: 0 0 4px; }
.price-desc { font-size: 13px; margin: 0; }
.search-box { display: flex; gap: 8px; align-items: center; }
.search-input { width: 300px; font-size: 13px; }
.btn-sm { padding: 7px 14px; font-size: 13px; }

.chap-tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: var(--space-lg); }
.chap-tab {
  padding: 7px 14px; border: 1px solid var(--color-border); border-radius: 999px;
  background: var(--color-card); color: var(--color-muted-foreground);
  font-size: 13px; font-weight: 600; cursor: pointer;
  transition: all var(--transition-fast); display: inline-flex; align-items: center; gap: 6px;
}
.chap-tab:hover { border-color: var(--color-secondary); color: var(--color-primary); }
.chap-tab.active { background: linear-gradient(135deg, var(--color-primary), #2563eb); color: #fff; border-color: transparent; }
.chap-count { font-size: 11px; opacity: 0.8; }

.chap-card { margin-bottom: var(--space-lg); }
.card-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: var(--space-sm); }
.card-head h3 { font-size: 15px; margin: 0; }
.table-wrap { overflow-x: auto; }
.price-table td, .price-table th { padding: 7px 10px; }
.sub { color: var(--color-muted-foreground); }
.sub2 { color: var(--color-muted-foreground); padding-left: 22px !important; }
.price-val { color: var(--color-primary); font-weight: 600; }
.loading { padding: 30px; text-align: center; font-size: 13px; }
.err-box { border: 1px solid #fecaca; background: #fef2f2; color: var(--color-destructive); padding: 12px 16px; border-radius: var(--radius-md); font-size: 13px; }
@media (max-width: 700px) { .search-input { width: 180px; } }
</style>
