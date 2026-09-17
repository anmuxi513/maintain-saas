<script setup>
import { ref, reactive } from 'vue'

import { API_BASE as API } from '../apiBase'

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
    error.value = `需求分析失败：${e.message}`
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
    error.value = `项目库生成失败：${e.message}`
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

function typeBadge(t) {
  return { '预防养护': 'badge-success', '修复养护': 'badge-warning', '日常养护': 'badge-running' }[t] || ''
}
</script>

<template>
  <div class="plan-page">
    <div class="plan-head">
      <div>
        <h2 class="plan-title">养护规划</h2>
        <p class="plan-desc muted">JTG/T 5310-2026 · 输入路网技术状况 → 养护需求分析 → 项目库（规范 5.6 / 6.3）</p>
      </div>
      <span class="badge badge-running mono">需求 {{ summary ? Object.values(summary).reduce((a, b) => a + b, 0) : 0 }} 项</span>
    </div>

    <!-- 输入：路网路段 -->
    <section class="card plan-card">
      <div class="card-head">
        <h3>路网路段技术状况</h3>
        <button class="btn btn-secondary btn-sm" @click="addSegment">+ 添加路段</button>
      </div>
      <div class="seg-table-wrap">
        <table class="table seg-table">
          <thead>
            <tr>
              <th>路段编号</th><th>公路等级</th><th>路面类型</th><th>长度(km)</th>
              <th>PCI</th><th>RQI</th><th>RDI</th><th>SRI</th><th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(s, i) in segments" :key="i">
              <td><input v-model="s.seg_id" class="input input-sm mono" placeholder="如 S101-K0" /></td>
              <td>
                <select v-model="s.road_class" class="input input-sm">
                  <option v-for="c in ROAD_CLASSES" :key="c" :value="c">{{ c }}</option>
                </select>
              </td>
              <td>
                <select v-model="s.road_type" class="input input-sm">
                  <option v-for="t in ROAD_TYPES" :key="t" :value="t">{{ t }}</option>
                </select>
              </td>
              <td><input v-model.number="s.length_km" type="number" step="0.1" class="input input-sm" /></td>
              <td><input v-model.number="s.pci" type="number" class="input input-sm" /></td>
              <td><input v-model.number="s.rqi" type="number" class="input input-sm" /></td>
              <td><input v-model.number="s.rdi" type="number" class="input input-sm" /></td>
              <td><input v-model.number="s.sri" type="number" class="input input-sm" /></td>
              <td><button class="icon-btn" aria-label="删除路段" @click="removeSegment(i)">✕</button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="card-actions">
        <button class="btn btn-primary" :disabled="loading" @click="analyze">
          {{ loading ? '分析中…' : '① 养护需求分析' }}
        </button>
        <button v-if="analyzed" class="btn btn-secondary" :disabled="loading" @click="buildProjects">
          {{ loading ? '生成中…' : '② 生成项目库' }}
        </button>
      </div>
      <div v-if="error" class="err-box" role="alert">{{ error }}</div>
    </section>

    <!-- 输出：需求清单 -->
    <section v-if="analyzed" class="card plan-card">
      <div class="card-head">
        <h3>养护需求清单</h3>
        <span class="muted mono">共 {{ needs.length }} 项</span>
      </div>
      <div class="summary-chips">
        <span v-for="(v, k) in summary" :key="k" class="badge" :class="typeBadge(k)">{{ k }} {{ v }}</span>
      </div>
      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr><th>路段</th><th>等级/类型</th><th>触发指标</th><th>指标值</th><th>阈值</th><th>需求类型</th><th>对策</th><th>工程量</th><th>资金(万)</th></tr>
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
        <h3>养护工程项目库</h3>
        <span class="muted mono">按优先级排序（规范 6.3）</span>
      </div>
      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr><th>优先级</th><th>路段</th><th>需求类型</th><th>计划年份</th><th>对策</th><th>资金(万)</th><th>排序理由</th></tr>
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
</style>
