<script setup>
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import { useTenantStore } from '../stores/tenant'

const tenant = useTenantStore()

const file = ref(null)
const uploading = ref(false)
const result = ref(null)
const error = ref(null)
const regName = ref('')
const regCode = ref('')
const regBusy = ref(false)

let refreshTimer = null

/* ---- 模板下载 ---- */
async function downloadTemplate() {
  try {
    const resp = await fetch('/api/v1/knowledge/template')
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = '台账导入模板.xlsx'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch (e) {
    error.value = `模板下载失败：${e.message}`
  }
}

/* ---- 文件选择 ---- */
function onFileChange(e) {
  file.value = e.target.files[0] || null
  result.value = null
  error.value = null
}

/* ---- 上传导入 ---- */
async function upload() {
  if (!file.value) {
    error.value = '请先选择 Excel 文件'
    return
  }
  const tenantId = tenant.currentId
  uploading.value = true
  error.value = null
  result.value = null
  try {
    const fd = new FormData()
    fd.append('file', file.value)
    const resp = await fetch(`/api/v1/knowledge/import?tenant_id=${tenantId}`, {
      method: 'POST',
      body: fd,
    })
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}))
      throw new Error(err.detail || `HTTP ${resp.status}`)
    }
    result.value = await resp.json()
  } catch (e) {
    error.value = `导入失败：${e.message}`
  } finally {
    uploading.value = false
  }
}

/* ---- 租户注册 ---- */
async function register() {
  if (!regName.value.trim() || !regCode.value.trim()) {
    error.value = '请填写租户名称与编码'
    return
  }
  regBusy.value = true
  error.value = null
  try {
    await tenant.register(regName.value.trim(), regCode.value.trim())
    regName.value = ''
    regCode.value = ''
  } catch (e) {
    error.value = e.message
  } finally {
    regBusy.value = false
  }
}

onMounted(() => {
  tenant.fetchTenants()
  // 30s 自动刷新租户列表（对齐 /admin 数据页）
  refreshTimer = setInterval(() => tenant.fetchTenants(), 30000)
})

onBeforeUnmount(() => {
  if (refreshTimer) clearInterval(refreshTimer)
})

// 上传完成后刷新租户库数据（提示用户可到问答页提问）
watch(result, (r) => {
  if (r) tenant.fetchTenants()
})
</script>

<template>
  <div class="kb-page">
    <div class="kb-grid">
      <!-- 左列：台账导入 -->
      <section class="card kb-card" aria-labelledby="kb-import-title">
        <div class="card-head">
          <h2 id="kb-import-title">Excel 台账导入</h2>
          <span class="badge badge-running mono">上传到租户 {{ tenant.current?.name || tenant.currentId }}</span>
        </div>
        <p class="muted card-desc">
          上传历史养护台账（.xlsx），系统自动清洗并向量化入库，之后提问即可引用本租户历史造价案例。
        </p>

        <div class="drop-area">
          <svg width="30" height="30" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M12 16V4m0 0l-4 4m4-4l4 4M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          <p class="drop-title">{{ file ? file.name : '选择 Excel 台账文件' }}</p>
          <p class="drop-sub muted">{{ file ? `${(file.size / 1024).toFixed(1)} KB` : '支持 .xlsx / .xls，列结构见下方模板' }}</p>
          <div class="drop-actions">
            <label class="btn btn-secondary btn-sm">
              选择文件
              <input type="file" accept=".xlsx,.xls" class="file-input" @change="onFileChange" />
            </label>
            <button class="btn btn-primary btn-sm" :disabled="uploading || !file" @click="upload">
              {{ uploading ? '导入中…' : '开始导入' }}
            </button>
          </div>
        </div>

        <button class="link-btn" @click="downloadTemplate">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M12 4v12m0 0l-4-4m4 4l4-4M4 20h16" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          下载 Excel 导入模板
        </button>

        <!-- 导入结果 -->
        <div v-if="result" class="result-box" role="status">
          <div class="result-head">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <circle cx="12" cy="12" r="10" stroke="#16a34a" stroke-width="1.8" />
              <path d="M8 12l3 3 5-6" stroke="#16a34a" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            <span>导入完成：成功 {{ result.success_rows }} / {{ result.total }} 行</span>
          </div>
          <div v-if="result.failed_rows" class="result-errors">
            <p v-for="(err, i) in result.errors" :key="i" class="err-line">{{ err }}</p>
          </div>
          <p class="muted result-note">集合：{{ result.collection }} · 可前往「病害问答」引用本租户案例提问</p>
        </div>
        <div v-if="error" class="result-box error" role="alert">
          <p>{{ error }}</p>
        </div>
      </section>

      <!-- 右列：租户管理 -->
      <section class="card kb-card" aria-labelledby="kb-tenant-title">
        <div class="card-head">
          <h2 id="kb-tenant-title">租户管理</h2>
          <span class="badge badge-running mono">{{ tenant.tenants.length }} 个租户</span>
        </div>
        <p class="muted card-desc">
          注册新租户会自动创建独立的向量集合 <code class="mono">collection_tenant_{code}</code>，数据完全隔离。
        </p>

        <!-- 租户列表 -->
        <div class="tenant-list">
          <div
            v-for="t in tenant.tenants"
            :key="t.code ?? t.id"
            class="tenant-item"
            :class="{ active: tenant.current && (tenant.current.code ?? tenant.current.id) === (t.code ?? t.id) }"
            role="button"
            tabindex="0"
            @click="tenant.select(t)"
            @keydown.enter="tenant.select(t)"
          >
            <span class="tenant-avatar" aria-hidden="true">{{ (t.name || '租户').slice(0, 1) }}</span>
            <span class="tenant-info">
              <span class="tenant-name">{{ t.name }}</span>
              <span class="tenant-code mono">{{ t.code }} · {{ t.collection }}</span>
              <span class="tenant-meta mono">
                id={{ t.id }} · {{ t.status === 1 ? '正常' : '禁用' }} · {{ t.created_at }}
              </span>
            </span>
            <svg v-if="tenant.current && (tenant.current.code ?? tenant.current.id) === (t.code ?? t.id)" width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true" class="tenant-check">
              <path d="M5 13l4 4L19 7" stroke="#16a34a" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
          </div>
          <p v-if="!tenant.tenants.length" class="muted tenant-empty">暂无租户，请注册第一个租户</p>
        </div>

        <!-- 注册表单 -->
        <div class="reg-form">
          <h3 class="reg-title">注册新租户</h3>
          <div class="reg-fields">
            <label class="field">
              <span class="field-label">租户名称</span>
              <input v-model="regName" class="input" type="text" placeholder="如：市政集团三分公司" />
            </label>
            <label class="field">
              <span class="field-label">租户编码</span>
              <input v-model="regCode" class="input mono" type="text" placeholder="如：muni3（英文/数字）" />
            </label>
          </div>
          <button class="btn btn-primary" :disabled="regBusy" @click="register">
            {{ regBusy ? '注册中…' : '注册租户' }}
          </button>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.kb-page {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-xl);
}
.kb-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-lg);
  max-width: 1200px;
  margin: 0 auto;
}
.kb-card { padding: var(--space-lg) var(--space-xl); }
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-md);
  margin-bottom: var(--space-sm);
}
.card-head h2 {
  font-size: 17px;
  margin: 0;
}
.card-desc {
  font-size: 13px;
  line-height: 1.6;
  margin-bottom: var(--space-lg);
}
code {
  font-family: var(--font-mono);
  font-size: 12px;
  background: var(--color-muted);
  padding: 1px 5px;
  border-radius: 4px;
}

/* ---- 上传区 ---- */
.drop-area {
  border: 2px dashed var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-xl) var(--space-lg);
  text-align: center;
  color: var(--color-muted-foreground);
  transition: all var(--transition-base);
}
.drop-area:hover { border-color: var(--color-secondary); background: var(--color-muted); }
.drop-area svg { margin-bottom: 8px; color: var(--color-primary); }
.drop-title { font-weight: 600; color: var(--color-foreground); margin-bottom: 2px; font-size: 14px; }
.drop-sub { font-size: 12px; margin-bottom: var(--space-md); }
.drop-actions { display: flex; justify-content: center; gap: var(--space-sm); }
.btn-sm { padding: 8px 16px; font-size: 14px; }
.file-input {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  overflow: hidden;
}

.link-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-top: var(--space-md);
  border: none;
  background: transparent;
  color: var(--color-primary);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  padding: 4px 0;
  transition: color var(--transition-fast);
}
.link-btn:hover { color: var(--color-secondary); text-decoration: underline; }

/* ---- 结果 ---- */
.result-box {
  margin-top: var(--space-md);
  border: 1px solid #bbf7d0;
  background: #f0fdf4;
  border-radius: var(--radius-md);
  padding: 12px 16px;
  font-size: 13px;
}
.result-box.error {
  border-color: #fecaca;
  background: #fef2f2;
  color: var(--color-destructive);
}
.result-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
  color: #166534;
}
.result-errors { margin-top: 8px; }
.err-line { font-size: 12px; color: var(--color-muted-foreground); margin-bottom: 2px; }
.result-note { font-size: 12px; margin-top: 8px; }

/* ---- 租户列表 ---- */
.tenant-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: var(--space-lg);
}
.tenant-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: all var(--transition-fast);
}
.tenant-item:hover { background: var(--color-muted); }
.tenant-item.active {
  border-color: var(--color-secondary);
  background: var(--color-muted);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.1);
}
.tenant-avatar {
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  background: linear-gradient(135deg, var(--color-primary), #2563eb);
  color: #fff;
  font-weight: 700;
  font-size: 15px;
}
.tenant-info { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.tenant-name { font-size: 14px; font-weight: 600; }
.tenant-code { font-size: 11px; color: var(--color-muted-foreground); }
.tenant-meta { font-size: 10.5px; color: var(--color-muted-foreground); opacity: 0.8; }
.tenant-check { margin-left: auto; flex-shrink: 0; }
.tenant-empty { font-size: 13px; }

/* ---- 注册表单 ---- */
.reg-form {
  border-top: 1px solid var(--color-border);
  padding-top: var(--space-md);
}
.reg-title { font-size: 14px; margin-bottom: var(--space-sm); }
.reg-fields {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-sm);
  margin-bottom: var(--space-md);
}
.field { display: flex; flex-direction: column; gap: 4px; }
.field-label { font-size: 12px; color: var(--color-muted-foreground); }
.field .input { font-size: 14px; padding: 9px 12px; width: 100%; }

@media (max-width: 900px) {
  .kb-grid { grid-template-columns: 1fr; }
  .reg-fields { grid-template-columns: 1fr; }
  .kb-page { padding: var(--space-md); }
}
</style>
