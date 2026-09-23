<script setup>
import { API_BASE } from '../apiBase'
import { ref, onMounted, onBeforeUnmount, watch } from 'vue'
import { useTenantStore } from '../stores/tenant'
// 业务词条（中/EN/ع）；只翻界面文案，租户名/编码/集合名/后端错误明细等数据原样保留
import { bizT as t } from '../i18n/business'

const tenant = useTenantStore()

/* ---- 台账导入状态 ---- */
const file = ref(null)
const uploading = ref(false)
const result = ref(null)
const error = ref(null)

/* ---- 租户增删改查状态 ---- */
const regName = ref('')
const regCode = ref('')
const regBusy = ref(false)
const editId = ref(null)        // 正在改名的租户 id
const editName = ref('')
const editBusy = ref(false)
const delId = ref(null)         // 待删除确认的租户 id
const actionError = ref('')

let refreshTimer = null

/* ---- 模板下载 ---- */
async function downloadTemplate() {
  try {
    const resp = await fetch(`${API_BASE}/knowledge/template`)
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const blob = await resp.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = t('kb.templateFilename')
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch (e) {
    error.value = t('kb.err.templateDownload', { msg: e.message })
  }
}

/* ---- 文件选择 ---- */
function onFileChange(e) {
  file.value = e.target.files[0] || null
  result.value = null
  error.value = null
}

/* ---- 上传导入（导入到当前选中租户）---- */
async function upload() {
  if (!file.value) {
    error.value = t('kb.err.chooseFirst')
    return
  }
  if (!tenant.current) {
    error.value = t('kb.err.selectTenant')
    return
  }
  const tenantId = tenant.current.code ?? tenant.current.id
  uploading.value = true
  error.value = null
  result.value = null
  try {
    const fd = new FormData()
    fd.append('file', file.value)
    const resp = await fetch(`${API_BASE}/knowledge/import?tenant_id=${tenantId}`, {
      method: 'POST',
      body: fd,
    })
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}))
      throw new Error(err.detail || `HTTP ${resp.status}`)
    }
    result.value = await resp.json()
  } catch (e) {
    error.value = t('kb.err.import', { msg: e.message })
  } finally {
    uploading.value = false
  }
}

/* ---- 新增租户 ---- */
async function register() {
  actionError.value = ''
  if (!regName.value.trim() || !regCode.value.trim()) {
    actionError.value = t('kb.err.fillNameCode')
    return
  }
  if (!/^[A-Za-z0-9_-]+$/.test(regCode.value.trim())) {
    actionError.value = t('kb.err.codePattern')
    return
  }
  regBusy.value = true
  try {
    await tenant.register(regName.value.trim(), regCode.value.trim())
    regName.value = ''
    regCode.value = ''
  } catch (e) {
    actionError.value = e.message
  } finally {
    regBusy.value = false
  }
}

/* ---- 改名 ---- */
function startEdit(t) {
  editId.value = t.id
  editName.value = t.name
}
function cancelEdit() {
  editId.value = null
  editName.value = ''
}
async function saveEdit() {
  actionError.value = ''
  if (!editName.value.trim()) {
    actionError.value = t('kb.err.nameRequired')
    return
  }
  editBusy.value = true
  try {
    await tenant.updateName(editId.value, editName.value.trim())
    editId.value = null
  } catch (e) {
    actionError.value = e.message
  } finally {
    editBusy.value = false
  }
}

/* ---- 删除（确认）---- */
function askDelete(t) {
  delId.value = t.id
}
function cancelDelete() {
  delId.value = null
}
async function confirmDelete() {
  actionError.value = ''
  try {
    await tenant.remove(delId.value)
    delId.value = null
  } catch (e) {
    actionError.value = e.message
    delId.value = null
  }
}

onMounted(() => {
  tenant.fetchTenants()
  refreshTimer = setInterval(() => tenant.fetchTenants(), 30000)
})

onBeforeUnmount(() => {
  if (refreshTimer) clearInterval(refreshTimer)
})

// 导入成功后刷新租户（新案例已入该租户集合）
watch(result, (r) => {
  if (r) tenant.fetchTenants()
})
</script>

<template>
  <div class="kb-page">
    <!-- 左列：租户管理（增删改查） -->
    <section class="card kb-col tenant-col" aria-labelledby="kb-tenant-title">
      <div class="col-head">
        <div>
          <h2 id="kb-tenant-title">{{ t('kb.tenantTitle') }}</h2>
          <p class="muted col-desc">
            {{ t('kb.tenantDescBefore') }}<code class="mono">collection_tenant_{code}</code>{{ t('kb.tenantDescAfter') }}
          </p>
        </div>
        <span class="badge badge-running mono">{{ t('kb.nTenants', { n: tenant.tenants.length }) }}</span>
      </div>

      <!-- 租户列表（内部滚动） -->
      <div class="tenant-list-scroll">
        <div
          v-for="tt in tenant.tenants"
          :key="tt.id"
          class="tenant-item"
          :class="{ active: tenant.current && tenant.current.id === tt.id }"
          @click="tenant.select(tt)"
        >
          <span class="tenant-avatar" aria-hidden="true">{{ (tt.name || t('kb.tenantFallback')).slice(0, 1) }}</span>
          <span class="tenant-info">
            <template v-if="editId === tt.id">
              <input v-model="editName" class="input mono edit-input" type="text" @keydown.enter="saveEdit" @keydown.esc="cancelEdit" @click.stop />
              <span class="edit-actions">
                <button class="mini-btn ok" :disabled="editBusy" @click.stop="saveEdit">{{ t('kb.save') }}</button>
                <button class="mini-btn" @click.stop="cancelEdit">{{ t('kb.cancel') }}</button>
              </span>
            </template>
            <template v-else>
              <span class="tenant-name">{{ tt.name }}</span>
              <span class="tenant-code mono">{{ tt.code }} · {{ tt.collection }}</span>
              <span class="tenant-meta mono">{{ t('kb.tenantMeta', { id: tt.id, status: tt.status === 1 ? t('kb.statusActive') : t('kb.statusDisabled') }) }}</span>
            </template>
          </span>
          <span class="tenant-ops" v-if="editId !== tt.id" @click.stop>
            <button class="op-btn" :title="t('kb.rename')" @click="startEdit(tt)">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5L17 3z" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </button>
            <button class="op-btn danger" :title="t('kb.delete')" @click="askDelete(tt)">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </button>
          </span>
          <svg v-if="tenant.current && tenant.current.id === tt.id && editId !== tt.id" width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true" class="tenant-check">
            <path d="M5 13l4 4L19 7" stroke="#16a34a" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
        </div>
        <p v-if="!tenant.tenants.length" class="muted tenant-empty">{{ t('kb.tenantEmpty') }}</p>
      </div>

      <!-- 删除确认 -->
      <div v-if="delId" class="confirm-bar" role="alertdialog">
        <p class="confirm-text">{{ t('kb.confirmDeleteText') }}</p>
        <div class="confirm-actions">
          <button class="btn btn-danger btn-sm" @click="confirmDelete">{{ t('kb.confirmDelete') }}</button>
          <button class="btn btn-secondary btn-sm" @click="cancelDelete">{{ t('kb.cancel') }}</button>
        </div>
      </div>

      <p v-if="actionError" class="action-error" role="alert">{{ actionError }}</p>

      <!-- 新增表单 -->
      <div class="reg-form">
        <h3 class="reg-title">{{ t('kb.addTenant') }}</h3>
        <div class="reg-fields">
          <label class="field">
            <span class="field-label">{{ t('kb.tenantName') }}</span>
            <input v-model="regName" class="input" type="text" :placeholder="t('kb.namePlaceholder')" />
          </label>
          <label class="field">
            <span class="field-label">{{ t('kb.tenantCode') }}</span>
            <input v-model="regCode" class="input mono" type="text" :placeholder="t('kb.codePlaceholder')" />
          </label>
        </div>
        <button class="btn btn-primary" :disabled="regBusy" @click="register">
          {{ regBusy ? t('kb.adding') : t('kb.addTenant') }}
        </button>
      </div>
    </section>

    <!-- 右列：Excel 台账导入 -->
    <section class="card kb-col import-col" aria-labelledby="kb-import-title">
      <div class="col-head">
        <div>
          <h2 id="kb-import-title">{{ t('kb.importTitle') }}</h2>
          <p class="muted col-desc">
            {{ t('kb.importDescBefore') }}<strong>{{ t('kb.importDescStrong') }}</strong>{{ t('kb.importDescAfter') }}
          </p>
        </div>
        <!-- 租户名是数据（后端原样），单独一个文本节点，不与界面文案拼成一句 -->
        <span class="badge badge-running mono">{{ t('kb.importToLabel') }}<span>{{ tenant.current?.name || t('kb.notSelected') }}</span></span>
      </div>

      <div class="import-scroll">
        <div v-if="tenant.current" class="drop-area" :class="{ 'drop-disabled': uploading }">
          <svg width="30" height="30" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M12 16V4m0 0l-4 4m4-4l4 4M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          <p class="drop-title">{{ file ? file.name : t('kb.dropTitle') }}</p>
          <p class="drop-sub muted">{{ file ? `${(file.size / 1024).toFixed(1)} KB` : t('kb.dropSub') }}</p>
          <div class="drop-actions">
            <label class="btn btn-secondary btn-sm">
              {{ t('kb.chooseFile') }}
              <input type="file" accept=".xlsx,.xls" class="file-input" @change="onFileChange" />
            </label>
            <button class="btn btn-primary btn-sm" :disabled="uploading || !file" @click="upload">
              {{ uploading ? t('kb.importing') : t('kb.startImport') }}
            </button>
          </div>
        </div>
        <div v-else class="empty-tenant">
          {{ t('kb.emptyTenant') }}
        </div>

        <button class="link-btn" @click="downloadTemplate">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M12 4v12m0 0l-4-4m4 4l4-4M4 20h16" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          {{ t('kb.downloadTemplate') }}
        </button>

        <div v-if="result" class="result-box" role="status">
          <div class="result-head">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <circle cx="12" cy="12" r="10" stroke="#16a34a" stroke-width="1.8" />
              <path d="M8 12l3 3 5-6" stroke="#16a34a" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            <span>{{ t('kb.importDone', { ok: result.success_rows, total: result.total }) }}</span>
          </div>
          <div v-if="result.failed_rows" class="result-errors">
            <p v-for="(err, i) in result.errors" :key="i" class="err-line">{{ err }}</p>
          </div>
          <p class="muted result-note">{{ t('kb.resultNote', { collection: result.collection }) }}</p>
        </div>
        <div v-if="error" class="result-box error" role="alert">
          <p>{{ error }}</p>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
/* ---- 页面布局规范：flex 占满 .content，四周边距固定 20px，不整页滚动（详见 docs/前端页面布局规范.md）---- */
.kb-page {
  flex: 1;
  min-width: 0;
  min-height: 0;
  width: 100%;
  box-sizing: border-box;
  display: flex;
  gap: var(--space-lg);
  padding: 20px;
  overflow: hidden;
}

.kb-col {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: var(--space-lg) var(--space-xl);
  overflow: hidden;
}

/* 列头固定 */
.col-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-md);
  margin-bottom: var(--space-md);
  flex-shrink: 0;
}
.col-head h2 { font-size: 17px; margin: 0 0 4px; }
.col-desc {
  font-size: 12.5px;
  line-height: 1.55;
  margin: 0;
}
.badge { flex-shrink: 0; margin-top: 2px; }

code {
  font-family: var(--font-mono);
  font-size: 11.5px;
  background: var(--color-muted);
  padding: 1px 5px;
  border-radius: 4px;
}

/* ---- 左列：租户列表滚动区 ---- */
.tenant-col .tenant-list-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 2px;
  margin-bottom: var(--space-md);
  scrollbar-width: thin;
}
.tenant-list-scroll::-webkit-scrollbar { width: 8px; }
.tenant-list-scroll::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }

.tenant-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: all var(--transition-fast);
  flex-shrink: 0;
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
.tenant-info { display: flex; flex-direction: column; gap: 1px; min-width: 0; flex: 1; }
.tenant-name { font-size: 14px; font-weight: 600; }
.tenant-code { font-size: 11px; color: var(--color-muted-foreground); }
.tenant-meta { font-size: 10.5px; color: var(--color-muted-foreground); opacity: 0.8; }
.edit-input { font-size: 13px; padding: 4px 8px; width: 100%; margin-bottom: 4px; }
.edit-actions { display: flex; gap: 6px; }
.mini-btn {
  border: 1px solid var(--color-border);
  background: transparent;
  border-radius: 6px;
  font-size: 11px;
  padding: 2px 10px;
  cursor: pointer;
  color: var(--color-foreground);
}
.mini-btn.ok { border-color: var(--color-secondary); color: var(--color-primary); }
.tenant-ops { display: flex; gap: 4px; flex-shrink: 0; }
.op-btn {
  width: 26px;
  height: 26px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 6px;
  cursor: pointer;
  color: var(--color-muted-foreground);
  transition: all var(--transition-fast);
}
.op-btn:hover { border-color: var(--color-border); color: var(--color-primary); background: var(--color-muted); }
.op-btn.danger:hover { color: var(--color-destructive); border-color: #fecaca; background: #fef2f2; }
.tenant-check { flex-shrink: 0; }
.tenant-empty { font-size: 13px; }

/* ---- 删除确认 ---- */
.confirm-bar {
  border: 1px solid #fecaca;
  background: #fef2f2;
  border-radius: var(--radius-md);
  padding: 12px 14px;
  margin-bottom: var(--space-md);
  flex-shrink: 0;
}
.confirm-text { font-size: 13px; color: var(--color-destructive); margin-bottom: 10px; line-height: 1.6; }
.confirm-actions { display: flex; gap: 8px; }
.btn-danger { background: var(--color-destructive); color: #fff; border: none; }

.action-error {
  font-size: 12.5px;
  color: var(--color-destructive);
  margin-bottom: var(--space-md);
  flex-shrink: 0;
}

/* ---- 新增表单（左列底部固定）---- */
.reg-form {
  border-top: 1px solid var(--color-border);
  padding-top: var(--space-md);
  flex-shrink: 0;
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

/* ---- 右列：导入区滚动 ---- */
.import-col .import-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding-right: 4px;
  scrollbar-width: thin;
}
.import-scroll::-webkit-scrollbar { width: 8px; }
.import-scroll::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }

.drop-area {
  border: 2px dashed var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-xl) var(--space-lg);
  text-align: center;
  color: var(--color-muted-foreground);
  transition: all var(--transition-base);
}
.drop-area:hover { border-color: var(--color-secondary); background: var(--color-muted); }
.drop-area.drop-disabled { opacity: 0.6; pointer-events: none; }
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
.empty-tenant {
  border: 1px dashed var(--color-border);
  border-radius: var(--radius-lg);
  padding: var(--space-xl);
  text-align: center;
  font-size: 13px;
  color: var(--color-muted-foreground);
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

@media (max-width: 900px) {
  .kb-page { flex-direction: column; overflow-y: auto; }
  .kb-col { max-height: 70vh; }
  .reg-fields { grid-template-columns: 1fr; }
}
</style>
