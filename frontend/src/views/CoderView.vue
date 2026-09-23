<script setup>
import { ref, computed, onMounted } from 'vue'
import { useCoderStore } from '../stores/coder'

const coder = useCoderStore()
import { API_BASE as API } from '../apiBase'
// 页面界面文案三语词条（词条表：../i18n/views/coder.js，命名空间 coder.）
import { bizT as t } from '../i18n/business'

/* ================= 数据源元信息 ================= */
const meta = ref(null)
const tenants = ref([])
const collections = ref([])
const others = ref([])

const ready = computed(() => !!(meta.value && meta.value.ready))
const statusText = computed(() => ({
  idle: t('coder.statusIdle'), meta: t('coder.statusMeta'), generating: t('coder.statusGenerating'),
  done: t('coder.statusDone'), error: t('coder.statusError'), stopped: t('coder.statusStopped'),
}[coder.status] || coder.status))

/* 历史记录里的 status 是 store 存的中文字面值（数据），仅在渲染时映射成界面文案 */
const HIST_STATUS = { '生成中': 'histRunning', '完成': 'histDone', '已停止': 'histStopped', '失败': 'histFailed' }
const histText = (s) => (HIST_STATUS[s] ? t(`coder.${HIST_STATUS[s]}`) : s)

onMounted(async () => {
  try {
    const resp = await fetch(`${API}/coder/meta`)
    meta.value = await resp.json()
    for (const s of meta.value?.sources || []) {
      if (s.type === 'tenant') tenants.value.push(s)
      else if (s.type === 'collection') collections.value.push(s)
      else others.value.push(s)
    }
  } catch { /* 后端不可达 */ }
})

/* ================= 导出（基于 store.html） ================= */
const exporting = ref('')
const frameEl = ref(null)
const info = ref('')

function download(blob, name) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(blob)
}

async function downloadSnapshot() {
  if (!coder.hasHtml || exporting.value) return
  exporting.value = 'snapshot'
  try {
    const resp = await fetch(`${API}/coder/export`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ html: coder.html, sources: coder.buildSources(), fmt: 'snapshot' }),
    })
    const d = await resp.json()
    if (!resp.ok || d.ok === false) throw new Error(d.error || `HTTP ${resp.status}`)
    download(new Blob([d.html], { type: 'text/html;charset=utf-8' }), t('coder.fileSnapshot', { ts: Date.now() }))
    info.value = t('coder.snapshotDone', { n: d.inline_entries ?? 0 })
  } catch (e) { info.value = t('coder.snapshotFail', { msg: e.message }) } finally { exporting.value = '' }
}

async function exportWord() {
  if (!coder.hasHtml || exporting.value) return
  exporting.value = 'word'
  try {
    const g = await fetch(`${API}/coder/chat`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_prompt: '把当前页面改造成「静态 Word 报告版」：所有数据直接以表格和文字内嵌（不用 JS/fetch 渲染、无交互按钮），简洁打印风。', sources: coder.buildSources(), current_html: coder.html }),
    }).then((r) => r.json())
    if (g.ok === false || !g.html) throw new Error(g.error || t('coder.staticGenFail'))
    const resp = await fetch(`${API}/coder/export`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ html: g.html, sources: [], fmt: 'word' }),
    })
    const d = await resp.json()
    if (!resp.ok || d.ok === false) throw new Error(d.error || `HTTP ${resp.status}`)
    download(new Blob([d.content], { type: 'application/msword;charset=utf-8' }), t('coder.fileWord', { ts: Date.now() }))
    info.value = t('coder.wordDone')
  } catch (e) { info.value = t('coder.wordFail', { msg: e.message }) } finally { exporting.value = '' }
}

async function exportPdf() {
  if (!coder.hasHtml || exporting.value) return
  exporting.value = 'pdf'
  info.value = t('coder.pdfExporting')
  let wrap = null, styleEl = null
  try {
    const [{ default: html2canvas }, { jsPDF }] = await Promise.all([
      import('html2canvas-pro'),
      import('jspdf'),
    ])
    const doc = frameEl.value?.contentDocument
    if (!doc) throw new Error(t('coder.previewUnavailable'))
    wrap = document.createElement('div')
    wrap.style.cssText = 'position:fixed;left:0;top:0;width:1100px;background:#ffffff;z-index:2147483000;'
    for (const s of doc.querySelectorAll('style')) {
      const st = document.createElement('style'); st.textContent = s.textContent; wrap.appendChild(st)
    }
    const body = document.createElement('div')
    body.innerHTML = doc.body.innerHTML
    wrap.appendChild(body)
    styleEl = document.createElement('style')
    styleEl.textContent = 'body.pdf-export-mode #app{visibility:hidden;height:0;overflow:hidden}body.pdf-export-mode{background:#ffffff}'
    document.head.appendChild(styleEl)
    document.body.appendChild(wrap)
    document.body.classList.add('pdf-export-mode')
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
    // 先出画布，随即恢复界面，避免长时间白屏
    const canvas = await html2canvas(wrap, {
      scale: 2, useCORS: true, backgroundColor: '#ffffff',
      windowWidth: Math.max(wrap.scrollWidth, document.documentElement.clientWidth),
      windowHeight: Math.max(wrap.scrollHeight, document.documentElement.clientHeight),
    })
    document.body.classList.remove('pdf-export-mode')
    wrap.remove(); wrap = null
    styleEl.remove(); styleEl = null
    // jsPDF 分页（A4，mm）
    const pdf = new jsPDF({ unit: 'mm', format: 'a4', orientation: 'portrait' })
    const mg = 6, drawW = 210 - mg * 2, drawH = 297 - mg * 2
    const totalH = (canvas.height / canvas.width) * drawW
    const pages = Math.max(1, Math.ceil(totalH / drawH))
    for (let p = 0; p < pages; p++) {
      if (p > 0) pdf.addPage()
      pdf.addImage(canvas, 'JPEG', mg, mg - p * drawH, drawW, totalH, undefined, 'FAST')
    }
    pdf.save(t('coder.filePdf', { ts: Date.now() }))
    info.value = t('coder.pdfDone', { n: pages })
  } catch (e) {
    info.value = t('coder.pdfFail', { msg: e.message })
  } finally {
    if (wrap) wrap.remove()
    if (styleEl) styleEl.remove()
    document.body.classList.remove('pdf-export-mode')
    exporting.value = ''
  }
}

function printPdf() {
  try { frameEl.value?.contentWindow?.print() } catch { info.value = t('coder.printBlocked') }
}

async function copyHtml() {
  try { await navigator.clipboard.writeText(coder.html); info.value = t('coder.copied') }
  catch { info.value = t('coder.copyFail') }
}
</script>

<template>
  <div class="coder-page">
    <!-- 页头 -->
    <div class="head">
      <div>
        <h2 class="coder-title">{{ t('coder.title') }}</h2>
        <p class="muted coder-desc">{{ t('coder.desc') }}</p>
      </div>
      <div class="head-right">
        <span class="status-chip" :class="coder.status">
          <span class="spinner" v-if="coder.streaming"></span>{{ statusText }}
        </span>
        <template v-if="coder.model || coder.tokens || coder.latency">
          <span class="mono stat">{{ coder.model }}</span>
          <span class="mono stat">⏱ {{ coder.latency ?? '…' }}s</span>
          <span class="mono stat">{{ coder.tokens.toLocaleString() }} tok</span>
        </template>
        <span class="badge" :class="ready ? 'badge-running' : ''">{{ ready ? t('coder.modelReady') : t('coder.modelNotReady') }}</span>
      </div>
    </div>

    <div class="body">
      <!-- 左：需求 + 数据源 + 历史 -->
      <aside class="panel left">
        <label class="field-label" for="coder-prompt">{{ t('coder.promptLabel') }}</label>
        <textarea
          id="coder-prompt"
          v-model="coder.prompt"
          class="input prompt-input"
          rows="6"
          :placeholder="t('coder.promptPlaceholder')"
        ></textarea>

        <div class="src-title">{{ t('coder.srcTitle') }}</div>
        <div class="src-grid">
          <label class="field">
            <span class="field-label">{{ t('coder.srcTenant') }}</span>
            <select v-model="coder.cfg.tenant" class="input" @change="coder.setCfg({ tenant: $event.target.value })">
              <option value="">{{ t('coder.srcNone') }}</option>
              <option v-for="src in tenants" :key="src.tenant_id" :value="src.tenant_id">{{ src.label }}</option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">{{ t('coder.srcCollection') }}</span>
            <select v-model="coder.cfg.collection" class="input" @change="coder.setCfg({ collection: $event.target.value })">
              <option value="">{{ t('coder.srcNone') }}</option>
              <option v-for="c in collections" :key="c.collection" :value="c.collection">{{ c.label }}</option>
            </select>
          </label>
        </div>
        <div class="checks">
          <label v-for="o in others" :key="o.type" class="check">
            <input type="checkbox" :checked="coder.cfg.others.includes(o.type)" :disabled="coder.streaming" @change="coder.toggleOther(o.type)" />
            {{ o.label }}
          </label>
        </div>

        <div class="actions">
          <button class="btn btn-primary" :disabled="coder.streaming || !coder.prompt.trim() || !ready" @click="coder.generate(false)">
            {{ coder.hasHtml ? t('coder.btnUpdate') : t('coder.btnGenerate') }}
          </button>
          <button v-if="coder.hasHtml" class="btn btn-secondary" :disabled="coder.streaming" @click="coder.generate(true)">{{ t('coder.btnRegenerate') }}</button>
          <button v-if="coder.streaming" class="btn btn-danger-ghost" @click="coder.stop()">{{ t('coder.btnStop') }}</button>
          <button v-if="coder.hasHtml && !coder.streaming" class="btn btn-ghost" @click="coder.reset()">{{ t('coder.btnClear') }}</button>
        </div>
        <p v-if="info" class="info-line">{{ info }}</p>
        <p v-if="coder.error" class="err-box" role="alert">{{ coder.error }}</p>

        <div class="history-title">{{ t('coder.historyTitle', { n: coder.history.length }) }}</div>
        <div v-if="coder.history.length" class="history-list">
          <div v-for="h in coder.history" :key="h.id" class="h-item">
            <div class="h-main">
              <span class="h-dot" :class="h.status === '完成' ? 'ok' : (h.status === '失败' ? 'bad' : 'run')"></span>
              <span class="h-text">{{ h.prompt }}</span>
            </div>
            <div class="h-meta muted">
              <span>{{ histText(h.status) }}</span>
              <span class="mono">{{ new Date(h.ts).toLocaleTimeString('zh-CN', { hour12: false }) }}</span>
            </div>
          </div>
        </div>
        <p v-else class="muted hist-empty">{{ t('coder.historyEmpty') }}</p>
      </aside>

      <!-- 右：预览 / 代码 -->
      <section class="panel right">
        <div class="toolbar">
          <div class="view-tabs">
            <button class="vt" :class="{ on: coder.viewTab === 'preview' }" @click="coder.setViewTab('preview')" :disabled="coder.streaming && !coder.hasHtml">{{ t('coder.tabPreview') }}</button>
            <button class="vt" :class="{ on: coder.viewTab === 'code' }" @click="coder.setViewTab('code')">{{ t('coder.tabCode') }}<template v-if="coder.tokens"> · {{ coder.tokens.toLocaleString() }}</template></button>
          </div>
          <div class="toolbar-btns">
            <button class="mini" :disabled="!coder.hasHtml || !!exporting" @click="copyHtml" :title="t('coder.btnCopyTitle')">{{ t('coder.btnCopy') }}</button>
            <button class="mini" :disabled="!coder.hasHtml || !!exporting" @click="downloadSnapshot" :title="t('coder.btnSnapshotTitle')">{{ t('coder.btnSnapshot') }}</button>
            <button class="mini" :disabled="!coder.hasHtml || !!exporting" @click="exportWord">{{ exporting === 'word' ? t('coder.btnWordBusy') : t('coder.btnWord') }}</button>
            <button class="mini" :disabled="!coder.hasHtml || !!exporting" @click="exportPdf">{{ exporting === 'pdf' ? t('coder.btnPdfBusy') : t('coder.btnPdf') }}</button>
            <button class="mini" :disabled="!coder.hasHtml || !!exporting" @click="printPdf" :title="t('coder.btnPrintTitle')">{{ t('coder.btnPrint') }}</button>
          </div>
        </div>

        <!-- 预览视图 -->
        <div v-if="coder.viewTab === 'preview'" class="stage">
          <div v-if="coder.hasHtml" class="preview">
            <iframe ref="frameEl" :srcdoc="coder.html" sandbox="allow-scripts allow-same-origin allow-modals" :title="t('coder.previewFrameTitle')"></iframe>
            <div v-if="coder.streaming" class="gen-veil"><span class="spinner lg"></span><p>{{ t('coder.regenVeil') }}</p></div>
          </div>
          <div v-else class="empty muted">
            <div v-if="coder.streaming">
              <span class="spinner lg"></span>
              <p>{{ t('coder.emptyStreaming') }}</p>
            </div>
            <p v-else>{{ t('coder.emptyIdle') }}</p>
          </div>
        </div>

        <!-- 代码视图（生成过程流式展示） -->
        <div v-else class="stage code-stage">
          <pre class="code-view"><code>{{ coder.streaming ? coder.streamText : (coder.html || t('coder.noCode')) }}</code></pre>
          <div class="code-foot muted">
            {{ coder.streaming
              ? t('coder.streamingChars', { n: coder.tokens.toLocaleString() })
              : (coder.html ? t('coder.totalChars', { n: coder.html.length.toLocaleString() }) : '') }}
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
/* 页面布局规范：flex 占满 .content、四周 20px、内部滚动 */
.coder-page { flex: 1; min-width: 0; min-height: 0; width: 100%; box-sizing: border-box;
  display: flex; flex-direction: column; padding: 20px; overflow: hidden; gap: 12px; }
.head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-shrink: 0; flex-wrap: wrap; }
.coder-title { font-family: var(--font-heading); font-size: 20px; margin: 0 0 4px; }
.coder-desc { font-size: 12.5px; margin: 0; }
.head-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.status-chip { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600;
  padding: 4px 12px; border-radius: 999px; background: #F1F5F9; color: #64748B; }
.status-chip.generating, .status-chip.meta { color: var(--color-primary); background: rgba(37,99,235,.08); }
.status-chip.done { color: #166534; background: #DCFCE7; }
.status-chip.error { color: #991B1B; background: #FEE2E2; }
.status-chip.stopped { color: #92400E; background: #FEF3C7; }
.stat { font-size: 11.5px; color: var(--color-muted-foreground); }
.spinner { width: 12px; height: 12px; border-radius: 50%; border: 2px solid rgba(37,99,235,.2);
  border-top-color: var(--color-primary); animation: spin .8s linear infinite; display: inline-block; }
.spinner.lg { width: 26px; height: 26px; border-width: 3px; }
@keyframes spin { to { transform: rotate(360deg); } }

.body { flex: 1; min-height: 0; display: flex; gap: 12px; }
.panel { background: var(--color-card); border: 1px solid var(--color-border); border-radius: 16px; box-shadow: var(--shadow-sm); }
.left { width: 360px; flex-shrink: 0; display: flex; flex-direction: column; gap: 10px;
  padding: 14px; overflow-y: auto; scrollbar-width: thin; }
.field-label { font-size: 12px; color: var(--color-muted-foreground); }
.prompt-input { font-size: 13.5px; line-height: 1.6; resize: vertical; min-height: 104px; }
.src-title { font-size: 12.5px; font-weight: 600; margin-top: 2px; }
.src-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.checks { display: flex; flex-direction: column; gap: 6px; font-size: 12.5px; }
.check { display: flex; align-items: center; gap: 6px; cursor: pointer; color: var(--color-foreground); }
.actions { display: flex; gap: 8px; flex-wrap: wrap; }
.btn-ghost { border: 1px solid var(--color-border); background: transparent; color: var(--color-muted-foreground); }
.btn-danger-ghost { border: 1px solid #fecaca; background: #fef2f2; color: var(--color-destructive); }
.err-box { border: 1px solid #fecaca; background: #fef2f2; color: var(--color-destructive);
  border-radius: 10px; padding: 8px 12px; font-size: 12.5px; }
.info-line { font-size: 12px; color: #15803d; margin: 0; }
.history-title { font-size: 12.5px; font-weight: 600; border-top: 1px solid var(--color-border); padding-top: 10px; }
.history-list { display: flex; flex-direction: column; gap: 6px; overflow-y: auto; min-height: 0; }
.h-item { border: 1px solid var(--color-border); border-radius: 10px; padding: 8px 10px; background: #FAFBFF; }
.h-main { display: flex; gap: 8px; align-items: flex-start; }
.h-dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 5px; flex-shrink: 0; background: #CBD5E1; }
.h-dot.ok { background: #16a34a; } .h-dot.bad { background: #dc2626; } .h-dot.run { background: var(--color-primary); animation: pulse 1s infinite; }
@keyframes pulse { 50% { opacity: .3; } }
.h-text { font-size: 12.5px; line-height: 1.5; word-break: break-all; }
.h-meta { display: flex; justify-content: space-between; font-size: 11px; margin-top: 4px; }
.hist-empty { font-size: 12px; }

.right { flex: 1; min-width: 0; display: flex; flex-direction: column; overflow: hidden; }
.toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  padding: 10px 14px; border-bottom: 1px solid var(--color-border); flex-shrink: 0; }
.view-tabs { display: inline-flex; gap: 2px; padding: 3px; background: #F1F5F9; border-radius: 10px; }
.vt { border: none; background: transparent; border-radius: 8px; font-size: 13px; font-weight: 600;
  color: var(--color-muted-foreground); padding: 5px 14px; cursor: pointer; }
.vt.on { background: #fff; color: var(--color-primary); box-shadow: 0 1px 4px rgba(30,64,175,.14); }
.toolbar-btns { display: flex; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
.mini { border: 1px solid var(--color-border); background: var(--color-muted); color: var(--color-foreground);
  border-radius: 8px; font-size: 12px; padding: 4px 12px; cursor: pointer; }
.mini:disabled { opacity: .5; cursor: not-allowed; }

.stage { flex: 1; min-height: 0; position: relative; }
.preview { position: absolute; inset: 12px; }
.preview iframe { width: 100%; height: 100%; border: 1px solid var(--color-border); border-radius: 12px; background: #fff; display: block; }
.gen-veil { position: absolute; inset: 12px; border-radius: 12px; background: rgba(255,255,255,.72);
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; color: var(--color-primary); font-size: 13px; }
.empty { height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; font-size: 13px; text-align: center; padding: 20px; }
.code-stage { display: flex; flex-direction: column; min-height: 0; }
.code-view { flex: 1; min-height: 0; overflow: auto; margin: 12px; padding: 14px; border: 1px solid var(--color-border);
  border-radius: 12px; background: #0F172A; color: #E2E8F0; font-family: var(--font-mono); font-size: 12.5px;
  line-height: 1.7; white-space: pre-wrap; word-break: break-all; }
.code-foot { padding: 0 12px 12px; font-size: 12px; text-align: right; }
@media (max-width: 1050px) { .body { flex-direction: column; overflow-y: auto; } .left { width: 100%; } .right { min-height: 62vh; } }
</style>
