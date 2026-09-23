<script setup>
/* ============================================================
   细目清单（价格库）— 交互重做版
   设计目标（对应 8 条用户反馈）：
   1 找细目       → 输入即过滤（300ms 防抖）+ 命中祖先自动展开 + 关键词 <mark> 高亮
   2 改价步骤多   → 单击单价单元格就地编辑，Enter/失焦即保存（≤2 次操作）
   3 建/删清单繁琐 → 左栏「＋新建租户清单」向导弹窗；租户行 hover 才出现删除图标 + 二次确认
   4 Tab/搜索占行 → 工具栏一行 + 紧凑筛选一行，主区更大
   5 缺批量操作   → 勾选后底部固定批量条：统一价 / 按比例±% / 加减金额±元 / 批量删除
   6 导入不清楚   → 拖拽 + 自动预览（新增/覆盖/无价/问题行 + 价格变化明细）+ 结果可复制/下载
   7 新增要手填   → 章节走下拉；「加子项」自动带入父级编号与章节且不可改
   8 更好用       → 状态/空态/错误态、键盘 / 与 Esc、二次确认、toast
   布局规范见 docs/前端页面布局规范.md（根元素 flex:1 + padding:20px，内部滚动）
   ============================================================ */
import { ref, shallowRef, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'

import { API_BASE as API } from '../apiBase'
import { bizT as t } from '../i18n/business'

/* ============================================================
   0. 通用：请求封装 / toast / 确认弹窗
   ============================================================ */
async function req(path, options = {}) {
  const resp = await fetch(`${API}${path}`, options)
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

function reqJson(path, method, body) {
  return req(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

const toast = ref(null)
let toastTimer = null
function showToast(text, type = 'ok') {
  toast.value = { text, type }
  if (toastTimer) clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = null }, type === 'ok' ? 3000 : 5000)
}

/* 通用二次确认（危险操作） */
const confirmState = ref(null)   // { title, text, hint, okText, danger, busy, run }
function askConfirm(cfg) { confirmState.value = { busy: false, danger: false, okText: t('price.confirmOk'), ...cfg } }
function closeConfirm() { if (!confirmState.value || confirmState.value.busy) return; confirmState.value = null }
async function runConfirm() {
  const c = confirmState.value
  if (!c || c.busy) return
  c.busy = true
  try {
    await c.run()
    confirmState.value = null
  } catch (e) {
    showToast(t('price.err.opFailed', { msg: e.message }), 'err')
  } finally {
    if (confirmState.value) confirmState.value.busy = false
  }
}

/* ============================================================
   1. 左栏：清单列表
   ============================================================ */
const lists = shallowRef([])
const listQuery = ref('')
const listsLoading = ref(false)
const currentListId = ref(null)

const publicLists = computed(() => lists.value.filter((l) => Number(l.is_public) === 1))
const tenantLists = computed(() =>
  lists.value
    .filter((l) => Number(l.is_public) !== 1)
    .slice()
    .sort((a, b) => String(a.name || a.tenant_code).localeCompare(String(b.name || b.tenant_code), 'zh')),
)
const filteredPublicLists = computed(() => {
  const q = listQuery.value.trim().toLowerCase()
  if (!q) return publicLists.value
  return publicLists.value.filter((l) => listMatch(l, q))
})
const filteredTenantLists = computed(() => {
  const q = listQuery.value.trim().toLowerCase()
  if (!q) return tenantLists.value
  return tenantLists.value.filter((l) => listMatch(l, q))
})
function listMatch(l, q) {
  return (`${l.name || ''} ${l.tenant_code || ''} ${l.tenant_name || ''}`).toLowerCase().includes(q)
}

const currentList = computed(() => lists.value.find((l) => l.id === currentListId.value) || null)
const isPublicList = computed(() => Number((currentList.value || {}).is_public) === 1)
const currentListName = computed(() => (currentList.value && currentList.value.name) || t('price.title'))

async function loadLists(silent = false) {
  if (!silent) listsLoading.value = true
  try {
    const data = await req('/price-lists')
    lists.value = data.lists || []
    if (!lists.value.some((l) => l.id === currentListId.value)) {
      const pub = lists.value.find((l) => Number(l.is_public) === 1) || lists.value[0]
      currentListId.value = pub ? pub.id : null
    }
  } catch (e) {
    if (!silent) showToast(t('price.err.listLoad', { msg: e.message }), 'err')
  } finally {
    listsLoading.value = false
  }
}

function selectList(id) {
  if (id === currentListId.value) return
  currentListId.value = id
  clearFilters()
  loadItems()
}

/* 删除清单（二次确认） */
function askDeleteList(l) {
  askConfirm({
    title: t('price.delList.title'),
    danger: true,
    okText: t('price.confirmDelete'),
    text: t('price.delList.text', { name: l.name, tenant: l.tenant_name || l.tenant_code, n: l.item_count ?? 0 }),
    run: async () => {
      await req(`/price-lists/${l.id}`, { method: 'DELETE' })
      if (currentListId.value === l.id) currentListId.value = null
      await loadLists(true)
      await loadItems()
      showToast(t('price.delList.done', { name: l.name }))
    },
  })
}

/* ============================================================
   2. 树数据：一次全量加载，前端过滤
   ============================================================ */
const chaptersRaw = shallowRef([])   // 接口原始树（不参与深响应，靠 treeVersion 触发重建）
const treeVersion = ref(0)
const loading = ref(false)
const treeError = ref('')

/* 章节编号缺省时的数据层哨兵：接口没返回章节编号时使用，参与章节筛选比较，值不可改；
   仅在显示层用 price.uncategorized 词条呈现（见 chapterNoText）。 */
const NO_CHAPTER = '未分类'
function chapterNoText(no) {
  return !no || no === NO_CHAPTER ? t('price.uncategorized') : no
}

function normPrice(p) {
  if (p === null || p === undefined || p === '') return null
  const n = Number(p)
  return Number.isNaN(n) ? null : n
}
function isPriced(p) { return p !== null && p !== undefined && Number(p) > 0 }
function priceText(p) { return isPriced(p) ? Number(p).toFixed(2) : '—' }

/* 一次性建索引：条目带 depth / 父链 / 章节 / 子树规模，避免每次输入重建 */
function buildEntries(items, depth, parent, chapter, out, byId) {
  const list = []
  for (const it of items || []) {
    const entry = {
      id: it.id,
      no: it.no || '',
      name: it.name || '',
      unit: it.unit || '',
      price: normPrice(it.price),
      node: it,
      depth,
      parentId: parent ? parent.id : null,
      parentNo: parent ? parent.no : '',
      chapterNo: parent ? parent.chapterNo : (chapter.no || ''),
      chapterName: parent ? parent.chapterName : (chapter.name || ''),
      chapterCode: parent ? parent.chapterCode : (chapter.code || ''),
      children: [],
      descendants: 0,
      subtreeSize: 1,
    }
    entry.children = buildEntries(it.children, depth + 1, entry, chapter, out, byId)
    entry.descendants = entry.children.reduce((n, c) => n + c.subtreeSize, 0)
    entry.subtreeSize = entry.descendants + 1
    list.push(entry)
    out.push(entry)
    if (entry.id !== undefined && entry.id !== null) byId.set(entry.id, entry)
  }
  return list
}

const index = computed(() => {
  void treeVersion.value
  const byId = new Map()
  const chapters = []
  let total = 0
  for (const ch of chaptersRaw.value || []) {
    const rows = []
    const entries = buildEntries(ch.items, 0, null, { no: ch.no, name: ch.name, code: ch.code }, rows, byId)
    const count = entries.reduce((n, e) => n + e.subtreeSize, 0)
    chapters.push({
      key: `${ch.no || ''}__${ch.name || ''}`,
      no: ch.no || NO_CHAPTER,
      name: ch.name || '',
      code: ch.code || '',
      entries,
      count,
    })
    total += count
  }
  return { chapters, byId, total }
})

const stats = computed(() => {
  let items = 0, priced = 0, zero = 0
  for (const e of index.value.byId.values()) {
    items += 1
    if (e.price !== null && e.price !== undefined) {
      if (e.price > 0) priced += 1
      else zero += 1
    }
  }
  return { items, priced, unpriced: items - priced, zero, chapters: index.value.chapters.length }
})

async function loadItems() {
  if (!currentListId.value) {
    chaptersRaw.value = []
    treeError.value = ''
    return
  }
  loading.value = true
  treeError.value = ''
  try {
    const data = await req(`/price-lists/${currentListId.value}/items`)
    chaptersRaw.value = data.chapters || []
    treeVersion.value += 1
    collapsedIds.value = new Set()
    clearSelection()
  } catch (e) {
    treeError.value = e.message
    chaptersRaw.value = []
    treeVersion.value += 1
  } finally {
    loading.value = false
  }
}

/* 结构变化后重新拉取；改价/改名只做本地更新（不整树刷新） */
async function reloadAfterStructureChange(msg) {
  await Promise.all([loadItems(), loadLists(true)])
  if (msg) showToast(msg)
}

/* ============================================================
   3. 筛选（前端）+ 折叠 + 高亮
   ============================================================ */
const searchInput = ref('')    // 输入框即时值
const keyword = ref('')        // 300ms 防抖后生效
const chapterFilter = ref('')
const statusFilter = ref('all')   // all | priced | unpriced
const collapsedIds = ref(new Set())
let searchTimer = null

watch(searchInput, (v) => {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { keyword.value = v }, 300)
})

const filtering = computed(() => !!keyword.value.trim() || !!chapterFilter.value || statusFilter.value !== 'all')
const hasFilter = filtering

function clearFilters() {
  searchInput.value = ''
  keyword.value = ''
  chapterFilter.value = ''
  statusFilter.value = 'all'
}
function clearSearch() {
  searchInput.value = ''
  keyword.value = ''
}
function toggleCollapse(entry) {
  if (filtering.value) return
  const next = new Set(collapsedIds.value)
  if (next.has(entry.id)) next.delete(entry.id)
  else next.add(entry.id)
  collapsedIds.value = next
}
const allExpanded = computed(() =>
  index.value.chapters.every((ch) => ch.entries.every(function check(e) {
    return !collapsedIds.value.has(e.id) && e.children.every(check)
  })),
)
function expandAll() {
  if (allExpanded.value) {
    const next = new Set()
    for (const e of index.value.byId.values()) if (e.children.length) next.add(e.id)
    collapsedIds.value = next
  } else {
    collapsedIds.value = new Set()
  }
}

const chapterOptions = computed(() =>
  index.value.chapters.map((ch) => ({
    no: ch.no === NO_CHAPTER ? '' : ch.no,
    name: ch.name,
    label: `${ch.no}${ch.name ? ' ' + ch.name : ''}`,
    count: ch.count,
    code: ch.code || '',
  })),
)

/* 过滤后的可见行（含章节分组），过滤时自动展开命中祖先、收起其它父级 */
const view = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const chap = chapterFilter.value
  const st = statusFilter.value
  const active = !!kw || !!chap || st !== 'all'
  const collapsed = collapsedIds.value
  const groups = []
  let total = 0

  const selfMatch = (e) => {
    if (chap && e.chapterNo !== chap) return false
    if (st === 'priced' && !isPriced(e.price)) return false
    if (st === 'unpriced' && isPriced(e.price)) return false
    if (kw && !(`${e.no} ${e.name}`.toLowerCase().includes(kw))) return false
    return true
  }

  for (const ch of index.value.chapters) {
    if (chap && ch.no !== chap) continue
    const rows = []
    if (!active) {
      const walk = (e) => {
        const expanded = !collapsed.has(e.id)
        rows.push({ entry: e, expanded })
        if (expanded) for (const c of e.children) walk(c)
      }
      for (const e of ch.entries) walk(e)
    } else {
      const hits = new Map()
      const mark = (e) => {
        let any = selfMatch(e)
        for (const c of e.children) if (mark(c)) any = true
        hits.set(e.id, any)
        return any
      }
      const emit = (e, force) => {
        const self = selfMatch(e)
        if (!force && !self && !hits.get(e.id)) return
        rows.push({ entry: e, expanded: true })
        for (const c of e.children) emit(c, force || (self && !!kw))
      }
      for (const e of ch.entries) mark(e)
      for (const e of ch.entries) emit(e, false)
    }
    if (rows.length) {
      groups.push({ key: ch.key, no: ch.no, name: ch.name, code: ch.code, count: ch.count, rows })
      total += rows.length
    }
  }
  return { groups, total, active }
})

/* 关键词高亮切分（只在有搜索词时使用） */
function hl(text, kw) {
  const s = String(text ?? '')
  const k = (kw || '').trim()
  if (!k) return [{ t: s, hit: false }]
  const low = s.toLowerCase()
  const kl = k.toLowerCase()
  const parts = []
  let i = 0
  let at = low.indexOf(kl)
  while (at !== -1) {
    if (at > i) parts.push({ t: s.slice(i, at), hit: false })
    parts.push({ t: s.slice(at, at + k.length), hit: true })
    i = at + k.length
    at = low.indexOf(kl, i)
  }
  if (i < s.length) parts.push({ t: s.slice(i), hit: false })
  return parts.length ? parts : [{ t: s, hit: false }]
}

/* ============================================================
   4. 勾选 + 批量操作
   ============================================================ */
const selectedIds = ref(new Set())
const visibleIds = computed(() => {
  const out = []
  for (const g of view.value.groups) for (const r of g.rows) out.push(r.entry.id)
  return out
})
const selectedCount = computed(() => selectedIds.value.size)
const allVisibleSelected = computed(() =>
  visibleIds.value.length > 0 && visibleIds.value.every((id) => selectedIds.value.has(id)),
)
const someVisibleSelected = computed(() => selectedIds.value.size > 0 && !allVisibleSelected.value)

function toggleRow(id) {
  const next = new Set(selectedIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedIds.value = next
}
function toggleSelectAllVisible() {
  if (allVisibleSelected.value) {
    selectedIds.value = new Set()
    return
  }
  selectedIds.value = new Set(visibleIds.value)
}
function clearSelection() { selectedIds.value = new Set() }

const batchValue = ref('')
/* 选中项 + 其全部子级的总数（用于删除确认文案） */
function withDescendantCount(ids) {
  const set = new Set()
  const add = (e) => {
    if (set.has(e.id)) return
    set.add(e.id)
    for (const c of e.children) add(c)
  }
  for (const id of ids) {
    const e = index.value.byId.get(id)
    if (e) add(e)
  }
  return set.size
}

function askBatchPrice(op) {
  const ids = [...selectedIds.value]
  if (!ids.length) return
  const raw = String(batchValue.value).trim()
  const val = Number(raw)
  if (raw === '' || Number.isNaN(val)) {
    showToast(t('price.batch.needValue'), 'err')
    return
  }
  if (op === 'set' && val < 0) { showToast(t('price.batch.negative'), 'err'); return }
  if (op === 'percent' && val <= -100) { showToast(t('price.batch.percentLimit'), 'err'); return }
  const signed = `${val > 0 ? '+' : ''}${val}`
  const label = op === 'set'
    ? t('price.batchSet')
    : op === 'percent'
      ? t('price.batch.opPercent', { val: signed })
      : t('price.batch.opDelta', { val: signed })
  const skipTip = op === 'set' ? '' : t('price.batch.skipTip')
  askConfirm({
    title: op === 'set' ? t('price.batch.titleSet') : t('price.batch.titleAdjust'),
    okText: t('price.batch.ok'),
    text: op === 'set'
      ? t('price.batch.textSet', { n: ids.length, val: val.toFixed(2) })
      : t('price.batch.textAdjust', { n: ids.length, label, skip: skipTip }),
    run: async () => {
      const r = await reqJson('/price-items/batch-update', 'POST', { ids, op, value: val })
      await reloadAfterStructureChange()
      clearSelection()
      batchValue.value = ''
      const skipped = r.skipped ? t('price.batch.skipped', { n: r.skipped }) : ''
      showToast(t('price.batch.updated', { n: r.updated, skipped }), r.errors && r.errors.length ? 'warn' : 'ok')
    },
  })
}

function askBatchDelete() {
  const ids = [...selectedIds.value]
  if (!ids.length) return
  const total = withDescendantCount(ids)
  askConfirm({
    title: t('price.batchDel.title'),
    danger: true,
    okText: t('price.confirmDelete'),
    text: t('price.batchDel.text', { n: ids.length, total }),
    run: async () => {
      const r = await reqJson('/price-items/batch-delete', 'POST', { ids })
      await reloadAfterStructureChange()
      clearSelection()
      const skipped = r.failed ? t('price.batchDel.failed', { n: r.failed }) : ''
      showToast(t('price.batchDel.done', { n: r.deleted, skipped }), r.failed ? 'warn' : 'ok')
    },
  })
}

/* ============================================================
   5. 行内编辑（单价单击 / 名称双击）
   ============================================================ */
const tableAreaEl = ref(null)
const priceEdit = ref(null)   // { id, value, saving }
const nameEdit = ref(null)    // { id, value, saving }

async function focusCellInput(selector) {
  await nextTick()
  const el = tableAreaEl.value && tableAreaEl.value.querySelector(selector)
  if (el) { el.focus(); if (el.select) el.select() }
}

function startPriceEdit(entry) {
  if (priceEdit.value || nameEdit.value) return
  priceEdit.value = { id: entry.id, value: entry.price === null ? '' : String(entry.price), saving: false }
  focusCellInput('input.js-price-input')
}
function cancelPriceEdit() {
  if (priceEdit.value && priceEdit.value.saving) return
  priceEdit.value = null
}
function startNameEdit(entry) {
  if (priceEdit.value || nameEdit.value) return
  nameEdit.value = { id: entry.id, value: entry.name || '', saving: false }
  focusCellInput('input.js-name-input')
}
function cancelNameEdit() {
  if (nameEdit.value && nameEdit.value.saving) return
  nameEdit.value = null
}

function onCellKeydown(e, kind) {
  if (e.key === 'Enter') {
    e.preventDefault()
    if (kind === 'price') commitPrice()
    else commitName()
  } else if (e.key === 'Escape') {
    e.preventDefault()
    if (kind === 'price') cancelPriceEdit()
    else cancelNameEdit()
  }
}

function parsePriceInput(raw) {
  const s = String(raw).trim()
  if (s === '') return { ok: true, value: null }
  const n = Number(s.replace(/,/g, ''))
  if (Number.isNaN(n) || n < 0) return { ok: false }
  return { ok: true, value: Math.round(n * 100) / 100 }
}

async function commitPrice() {
  const ed = priceEdit.value
  if (!ed || ed.saving) return
  const entry = index.value.byId.get(ed.id)
  if (!entry) { priceEdit.value = null; return }
  const parsed = parsePriceInput(ed.value)
  if (!parsed.ok) {
    showToast(t('price.err.priceNumber'), 'err')
    priceEdit.value = null
    return
  }
  if (parsed.value === entry.price) { priceEdit.value = null; return }   // 值没变 → 不请求
  ed.saving = true
  try {
    await reqJson(`/price-items/${ed.id}`, 'PUT', { price: parsed.value })
    entry.node.price = parsed.value
    entry.price = parsed.value
    treeVersion.value += 1
    priceEdit.value = null
    loadLists(true)
    showToast(t('price.toast.priceSaved', {
      no: entry.no,
      price: parsed.value === null ? t('price.unpriced') : t('price.yuan', { v: parsed.value.toFixed(2) }),
    }))
  } catch (e) {
    priceEdit.value = null                 // 失败 → 单元格回到原值
    showToast(t('price.err.saveFailed', { msg: e.message }), 'err')
  }
}

async function commitName() {
  const ed = nameEdit.value
  if (!ed || ed.saving) return
  const entry = index.value.byId.get(ed.id)
  if (!entry) { nameEdit.value = null; return }
  const next = String(ed.value).trim()
  if (!next) { showToast(t('price.err.nameRequired'), 'err'); nameEdit.value = null; return }
  if (next === entry.name) { nameEdit.value = null; return }
  ed.saving = true
  try {
    await reqJson(`/price-items/${ed.id}`, 'PUT', { item_name: next })
    entry.node.name = next
    entry.name = next
    treeVersion.value += 1
    nameEdit.value = null
    showToast(t('price.toast.nameSaved'))
  } catch (e) {
    nameEdit.value = null
    showToast(t('price.err.saveFailed', { msg: e.message }), 'err')
  }
}

/* ============================================================
   6. 新增细目 / 加子项（父级与章节自动带入）
   ============================================================ */
const itemModal = ref(null)
/* { mode:'root'|'child', parentId, parentNo, chapterNo, chapterName, form:{...}, busy, error } */
function openCreateRoot() {
  const fallback = chapterOptions.value[0] || { no: '', code: '', name: '' }
  const chapNo = chapterFilter.value || fallback.no
  const chap = chapterOptions.value.find((c) => c.no === chapNo) || fallback
  itemModal.value = {
    mode: 'root',
    parentNo: '',
    chapterNo: chap.no,
    chapterName: chap.name,
    chapterCode: chap.code,
    busy: false,
    error: '',
    form: { item_no: '', item_name: '', unit: '', price: '' },
  }
}
function openCreateChild(entry) {
  itemModal.value = {
    mode: 'child',
    parentId: entry.id,
    parentNo: entry.no,
    chapterNo: entry.chapterNo,
    chapterName: entry.chapterName,
    chapterCode: entry.chapterCode,
    busy: false,
    error: '',
    form: { item_no: '', item_name: '', unit: '', price: '' },
  }
}
function onItemChapterPick(no) {
  if (!itemModal.value) return
  const ch = chapterOptions.value.find((c) => c.no === no)
  itemModal.value.chapterNo = no
  itemModal.value.chapterName = ch ? ch.name : ''
  itemModal.value.chapterCode = ch ? ch.code : ''
}
function closeItemModal() {
  const m = itemModal.value
  if (!m || m.busy) return
  const dirty = !!(m.form.item_no.trim() || m.form.item_name.trim() || m.form.unit.trim() || String(m.form.price).trim())
  if (dirty && !m.warned) {
    m.warned = true
    showToast(t('price.warn.unsaved'), 'warn')
    setTimeout(() => { if (itemModal.value) itemModal.value.warned = false }, 3000)
    return
  }
  itemModal.value = null
}
/* 新增成功后：若当前筛选会把新行挡住，则只清掉挡它的那一项，保证新行一定可见 */
function revealAfterCreate(item) {
  const kw = keyword.value.trim().toLowerCase()
  if (kw && !(`${item.no} ${item.name}`.toLowerCase().includes(kw))) clearSearch()
  if (statusFilter.value === 'priced' && !isPriced(item.price)) statusFilter.value = 'all'
  if (statusFilter.value === 'unpriced' && isPriced(item.price)) statusFilter.value = 'all'
  if (chapterFilter.value && chapterFilter.value !== item.chapterNo) chapterFilter.value = ''
}

async function submitItem() {
  const m = itemModal.value
  if (!m || m.busy) return
  m.error = ''
  const no = m.form.item_no.trim()
  const name = m.form.item_name.trim()
  if (!no || !name) { m.error = t('price.err.noNameRequired'); return }
  const parsed = parsePriceInput(m.form.price)
  if (!parsed.ok) { m.error = t('price.err.priceNumber'); return }
  m.busy = true
  try {
    await reqJson('/price-items', 'POST', {
      list_id: currentListId.value,
      item_no: no,
      item_name: name,
      unit: m.form.unit.trim(),
      price: parsed.value,
      chapter_no: m.chapterNo,
      chapter_name: m.chapterName,
      chapter_code: m.chapterCode,
      parent_no: m.parentNo,
    })
    const parentId = m.parentId
    itemModal.value = null
    revealAfterCreate({ no, name, chapterNo: m.chapterNo, price: parsed.value })
    await Promise.all([loadItems(), loadLists(true)])
    if (parentId !== null && parentId !== undefined) {
      const next = new Set(collapsedIds.value)
      next.delete(parentId)
      collapsedIds.value = next
    }
    showToast(m.mode === 'child'
      ? t('price.itemAddedChild', { no, parent: m.parentNo })
      : t('price.itemAdded', { no }))
  } catch (e) {
    m.error = e.message
  } finally {
    if (itemModal.value) itemModal.value.busy = false
  }
}

/* 删除单条细目（二次确认，文案含子级数量） */
function askDeleteItem(entry) {
  askConfirm({
    title: t('price.delItem.title'),
    danger: true,
    okText: t('price.confirmDelete'),
    text: entry.descendants > 0
      ? t('price.delItem.textWithChildren', { no: entry.no, name: entry.name, n: entry.descendants })
      : t('price.delItem.text', { no: entry.no, name: entry.name }),
    run: async () => {
      const r = await req(`/price-items/${entry.id}`, { method: 'DELETE' })
      const n = (r && r.deleted) || 1
      await reloadAfterStructureChange()
      showToast(n > 1
        ? t('price.delItem.doneWithChildren', { no: entry.no, n: n - 1 })
        : t('price.delItem.done', { no: entry.no }))
    },
  })
}

/* ============================================================
   7. 新建租户清单向导
   ============================================================ */
const tenants = shallowRef([])
const tenantsLoading = ref(false)
const wizard = ref(null)
/* { tenantCode, name, nameTouched, mode:'public'|'empty', busy, error } */

const tenantListCodes = computed(() => new Set(tenantLists.value.map((l) => l.tenant_code)))
const publicItemCount = computed(() => {
  const pub = publicLists.value[0]
  return (pub && pub.item_count) || stats.value.items
})
const sortedTenants = computed(() =>
  tenants.value.slice().sort((a, b) => String(a.name || a.code).localeCompare(String(b.name || b.code), 'zh')),
)

async function loadTenants() {
  tenantsLoading.value = true
  try {
    const data = await req('/auth/tenants')
    tenants.value = Array.isArray(data) ? data : []
  } catch (e) {
    tenants.value = []
    showToast(t('price.err.tenantLoad', { msg: e.message }), 'err')
  } finally {
    tenantsLoading.value = false
  }
}

function openWizard() {
  if (!tenants.value.length && !tenantsLoading.value) loadTenants()
  wizard.value = { tenantCode: '', name: '', nameTouched: false, mode: 'public', busy: false, error: '' }
}
function closeWizard() { if (wizard.value && !wizard.value.busy) wizard.value = null }

function onWizardTenantPick(code) {
  const w = wizard.value
  if (!w) return
  w.tenantCode = code
  w.error = ''
  if (!w.nameTouched) {
    const tn = tenants.value.find((x) => x.code === code)
    const base = tn ? tn.name : code
    w.name = base ? `${base} ${t('price.wizard.nameSuffix')}` : ''
  }
}
async function createTenantList() {
  const w = wizard.value
  if (!w || w.busy) return
  if (!w.tenantCode) { w.error = t('price.err.pickTenant'); return }
  const name = w.name.trim()
  if (!name) { w.error = t('price.err.needListName'); return }
  w.busy = true
  w.error = ''
  try {
    const row = await reqJson('/price-lists', 'POST', {
      tenant_code: w.tenantCode,
      name,
      copy_from: w.mode === 'public' ? 'public' : null,
    })
    wizard.value = null
    await loadLists(true)
    if (row && row.id) {
      currentListId.value = row.id
      clearFilters()
      await loadItems()
    }
    const tn = tenants.value.find((x) => x.code === w.tenantCode)
    showToast(w.mode === 'public'
      ? t('price.wizard.createdCopied', { tenant: tn ? tn.name : w.tenantCode })
      : t('price.wizard.createdEmpty', { tenant: tn ? tn.name : w.tenantCode }))
  } catch (e) {
    w.error = e.message
    w.busy = false
  }
}

/* ============================================================
   8. Excel：模板 / 导出 / 导入向导
   ============================================================ */
function triggerDownload(url, filename) {
  const a = document.createElement('a')
  a.href = url
  a.download = filename || ''
  document.body.appendChild(a)
  a.click()
  a.remove()
}
function downloadTemplate() {
  triggerDownload(`${API}/price-items/template`, 'price_items_template.xlsx')
  showToast(t('price.toast.templateStarted'))
}
function exportCurrent() {
  if (!currentListId.value) return
  triggerDownload(`${API}/price-items/export?list_id=${currentListId.value}`, `${currentListName.value}.xlsx`)
  showToast(t('price.toast.exporting', { name: currentListName.value }))
}

const importState = ref(null)
/* { file, dragOver, mode:'merge', replaceConfirm, preview, previewing, previewError,
     importing, result, error } */
function openImport() {
  if (!currentListId.value) return
  importState.value = {
    file: null, dragOver: false, mode: 'merge', replaceConfirm: false,
    preview: null, previewing: false, previewError: '',
    importing: false, result: null, error: '',
  }
}
function closeImport() {
  const s = importState.value
  if (!s || s.importing) return
  importState.value = null
}
function onImportDrop(e) {
  const s = importState.value
  if (!s || s.importing) return
  s.dragover = false
  s.dragOver = false
  const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]
  if (f) pickImportFile(f)
}
function onImportFileChange(e) {
  const f = e.target.files && e.target.files[0]
  if (f) pickImportFile(f)
  e.target.value = ''
}
async function pickImportFile(file) {
  const s = importState.value
  if (!s || s.importing) return
  if (!/\.xlsx$/i.test(file.name) && !/\.xlsm$/i.test(file.name)) {
    s.error = t('price.err.onlyXlsx')
    return
  }
  s.file = file
  s.result = null
  s.error = ''
  await runPreview()
}
async function runPreview() {
  const s = importState.value
  if (!s || !s.file || s.previewing || s.importing) return
  s.previewing = true
  s.previewError = ''
  s.preview = null
  try {
    const fd = new FormData()
    fd.append('file', s.file)
    s.preview = await req(
      `/price-items/import/preview?list_id=${currentListId.value}&mode=${s.mode}`,
      { method: 'POST', body: fd },
    )
  } catch (e) {
    s.previewError = e.message
  } finally {
    s.previewing = false
  }
}
watch(() => importState.value && importState.value.mode, (v, old) => {
  const s = importState.value
  if (!s || v === old) return
  s.replaceConfirm = false
  if (s.file) runPreview()
})

const importBlocked = computed(() => {
  const s = importState.value
  if (!s) return true
  return s.importing || !s.file || !s.preview || s.mode === 'replace' && !s.replaceConfirm
})

async function submitImport() {
  const s = importState.value
  if (!s || s.importing || importBlocked.value) return
  s.importing = true
  s.error = ''
  try {
    const fd = new FormData()
    fd.append('file', s.file)
    s.result = await req(`/price-items/import?list_id=${currentListId.value}&mode=${s.mode}`, { method: 'POST', body: fd })
    await Promise.all([loadItems(), loadLists(true)])
    clearSelection()
    const r = s.result
    showToast(r.failed_rows
      ? t('price.import.doneFailed', { ok: r.success_rows, bad: r.failed_rows })
      : t('price.import.done', { n: r.success_rows }), r.failed_rows ? 'warn' : 'ok')
  } catch (e) {
    s.error = e.message
  } finally {
    s.importing = false
  }
}
const importErrorText = computed(() => {
  const s = importState.value
  if (!s || !s.result || !s.result.errors || !s.result.errors.length) return ''
  return s.result.errors.join('\n')
})
async function copyImportErrors() {
  const text = importErrorText.value
  if (!text) return
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(text)
    else throw new Error('unsupported')
    showToast(t('price.toast.errCopied'))
  } catch {
    showToast(t('price.err.copyFailed'), 'err')
  }
}
function downloadImportErrors() {
  const text = importErrorText.value
  if (!text) return
  const blob = new Blob([text], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = t('price.import.errFileName', { name: currentListName.value })
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  showToast(t('price.toast.errDownloadStarted'))
}

/* ============================================================
   9. 键盘：/ 聚焦搜索，Esc 关闭弹窗 / 清空搜索
   ============================================================ */
const searchEl = ref(null)
function isTypingTarget(el) {
  if (!el || !el.tagName) return false
  const tag = el.tagName.toLowerCase()
  return tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable
}
function onWindowKeydown(e) {
  if (e.key === 'Escape') {
    if (confirmState.value) { closeConfirm(); return }
    if (importState.value) { closeImport(); return }
    if (itemModal.value) { closeItemModal(); return }
    if (wizard.value) { closeWizard(); return }
    if (document.activeElement === searchEl.value) { clearSearch(); return }
    return
  }
  if (e.key === '/' && !isTypingTarget(e.target)) {
    e.preventDefault()
    if (searchEl.value) searchEl.value.focus()
  }
}

/* ============================================================
   10. 生命周期
   ============================================================ */
onMounted(async () => {
  await Promise.all([loadLists(), loadTenants()])
  await loadItems()
  window.addEventListener('keydown', onWindowKeydown)
})
onBeforeUnmount(() => {
  if (toastTimer) clearTimeout(toastTimer)
  if (searchTimer) clearTimeout(searchTimer)
  window.removeEventListener('keydown', onWindowKeydown)
})
</script>

<template>
  <div class="pl-page">
    <!-- ==================== 左栏（做轻） ==================== -->
    <aside class="pl-side card">
      <div class="side-head">
        <h2 class="side-title">{{ t('price.title') }}</h2>
        <p class="side-desc muted">{{ t('price.sideDesc') }}</p>
      </div>

      <button class="btn btn-primary btn-sm side-create" @click="openWizard">{{ t('price.newTenantListBtn') }}</button>

      <div class="side-search">
        <input
          v-model="listQuery"
          class="input side-search-input"
          type="text"
          :placeholder="t('price.searchListPlaceholder')"
          :aria-label="t('price.searchListAria')"
        />
        <button v-if="listQuery" class="side-search-clear" :aria-label="t('price.clearListSearchAria')" @click="listQuery = ''">×</button>
      </div>

      <div class="side-scroll">
        <div v-if="listsLoading && !lists.length" class="side-hint muted">{{ t('price.listsLoading') }}</div>
        <div v-else-if="!lists.length" class="side-hint muted">{{ t('price.noLists') }}</div>
        <template v-else>
          <div class="group-label">{{ t('price.publicLists') }}</div>
          <div
            v-for="l in filteredPublicLists"
            :key="l.id"
            class="list-item"
            :class="{ active: l.id === currentListId }"
            role="button"
            tabindex="0"
            @click="selectList(l.id)"
            @keydown.enter="selectList(l.id)"
          >
            <span class="li-main">
              <span class="li-name">
                <span class="li-text">{{ l.name }}</span>
                <span class="badge badge-success li-badge">{{ t('price.publicBadge') }}</span>
              </span>
              <span class="li-meta mono">{{ t('price.listMeta', { items: l.item_count, priced: l.priced_count }) }}</span>
            </span>
            <span class="li-del disabled" :title="t('price.publicListHint')">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </span>
          </div>

          <div class="group-label">{{ t('price.tenantListsCount', { n: tenantLists.length }) }}</div>
          <p v-if="!tenantLists.length" class="side-hint muted">{{ t('price.noTenantLists') }}</p>
          <p v-else-if="!filteredTenantLists.length" class="side-hint muted">{{ t('price.noMatchLists', { kw: listQuery }) }}</p>
          <div
            v-for="l in filteredTenantLists"
            :key="l.id"
            class="list-item"
            :class="{ active: l.id === currentListId }"
            role="button"
            tabindex="0"
            @click="selectList(l.id)"
            @keydown.enter="selectList(l.id)"
          >
            <span class="li-main">
              <span class="li-name"><span class="li-text">{{ l.name }}</span></span>
              <span class="li-code mono">{{ l.tenant_code }}</span>
              <span class="li-meta mono">{{ t('price.listMeta', { items: l.item_count, priced: l.priced_count }) }}</span>
            </span>
            <button
              class="li-del"
              :title="t('price.delListHint')"
              :aria-label="t('price.delListAria')"
              @click.stop="askDeleteList(l)"
            >
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </button>
          </div>
        </template>
      </div>
      <p class="side-foot muted">{{ t('price.sideFootnote') }}</p>
    </aside>

    <!-- ==================== 主区 ==================== -->
    <main class="pl-main">
      <!-- 工具栏 -->
      <header class="main-head card">
        <div class="head-row">
          <div class="head-info">
            <h1 class="head-title">
              {{ currentListName }}
              <span v-if="isPublicList" class="badge badge-success">{{ t('price.publicBadge') }}</span>
              <span v-else-if="currentList" class="badge badge-running">{{ t('price.tenantListBadge') }}</span>
            </h1>
            <p class="head-sub muted">
              <template v-if="currentList"><span class="mono">{{ currentList.tenant_code }}</span> · </template>
              {{ t('price.statPrefix', { items: stats.items, priced: stats.priced, unpriced: stats.unpriced }) }}
              <strong>{{ view.total }}</strong> {{ t('price.unitItems') }}
              <template v-if="stats.zero">{{ t('price.statZero', { n: stats.zero }) }}</template>
            </p>
          </div>
          <div class="head-actions">
            <button class="btn btn-primary btn-sm" :disabled="!currentListId || loading" @click="openCreateRoot">{{ t('price.newItem') }}</button>
            <button class="btn btn-secondary btn-sm" :disabled="!currentListId || !index.total" @click="openImport">{{ t('price.importExcel') }}</button>
            <button class="btn btn-secondary btn-sm" :disabled="!currentListId || !index.total" @click="exportCurrent">{{ t('price.exportBtn') }}</button>
            <button class="btn btn-secondary btn-sm" @click="downloadTemplate">{{ t('price.template') }}</button>
            <button class="btn btn-secondary btn-sm icon-btn" :disabled="loading" :title="t('price.refresh')" :aria-label="t('price.refresh')" @click="loadItems(); loadLists(true)">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </button>
          </div>
        </div>

        <!-- 紧凑筛选条 -->
        <div class="filter-row">
          <div class="kw">
            <svg class="kw-ico" width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <circle cx="11" cy="11" r="7" stroke="currentColor" stroke-width="1.8" />
              <path d="M20 20l-3.5-3.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
            <input
              ref="searchEl"
              v-model="searchInput"
              class="kw-input"
              type="text"
              :placeholder="t('price.searchItemPlaceholder')"
              :aria-label="t('price.searchItemAria')"
            />
            <button v-if="searchInput" class="kw-clear" :title="t('price.clearSearchHint')" :aria-label="t('price.clearSearchAria')" @click="clearSearch">×</button>
          </div>

          <select v-model="chapterFilter" class="input filter-select" :aria-label="t('price.chapterFilterAria')">
            <option value="">{{ t('price.allChapters') }}</option>
            <option v-for="o in chapterOptions" :key="o.no || '__none__'" :value="o.no">{{ o.label }}（{{ o.count }}）</option>
          </select>

          <select v-model="statusFilter" class="input filter-select" :aria-label="t('price.statusFilterAria')">
            <option value="all">{{ t('price.allStatus') }}</option>
            <option value="priced">{{ t('price.onlyPriced') }}</option>
            <option value="unpriced">{{ t('price.onlyUnpriced') }}</option>
          </select>

          <button
            class="btn btn-secondary btn-sm"
            :disabled="!index.total || filtering"
            :title="filtering ? t('price.autoExpandHint') : (allExpanded ? t('price.collapseLevelHint') : t('price.expandLevelHint'))"
            @click="expandAll"
          >
            {{ allExpanded ? t('price.collapseAll') : t('price.expandAll') }}
          </button>

          <span class="filter-right muted">
            <template v-if="hasFilter">{{ t('price.filteredPrefix') }} <strong>{{ view.total }}</strong> {{ t('price.unitItems') }}<button class="link-btn" @click="clearFilters">{{ t('price.clearFilters') }}</button></template>
            <template v-else>{{ t('price.shownPrefix') }} <strong>{{ view.total }}</strong> {{ t('price.unitItems') }}</template>
          </span>
        </div>
      </header>

      <!-- toast -->
      <div v-if="toast" class="toast" :class="toast.type" role="status" aria-live="polite">{{ toast.text }}</div>

      <!-- 表格区（内部滚动 + 表头 sticky） -->
      <div ref="tableAreaEl" class="table-area card">
        <!-- 加载态：骨架 -->
        <div v-if="loading" class="skeleton">
          <div v-for="i in 9" :key="i" class="skel-row" :style="{ width: `${64 + (i % 4) * 9}%` }"></div>
        </div>

        <!-- 错误态 -->
        <div v-else-if="treeError" class="state-box err" role="alert">
          <p class="state-title">{{ t('price.loadError') }}</p>
          <p class="state-sub">{{ treeError }}</p>
          <button class="btn btn-primary btn-sm" @click="loadItems">{{ t('price.retry') }}</button>
        </div>

        <!-- 未选清单 -->
        <div v-else-if="!currentListId" class="state-box">
          <p class="state-title">{{ t('price.noListTitle') }}</p>
          <p class="state-sub muted">{{ t('price.noListSub') }}</p>
        </div>

        <!-- 清单为空 -->
        <div v-else-if="!index.total" class="state-box">
          <p class="state-title">{{ t('price.emptyTitle') }}</p>
          <p class="state-sub muted">{{ t('price.emptySub') }}</p>
          <div class="state-actions">
            <button class="btn btn-primary btn-sm" @click="openCreateRoot">{{ t('price.newItem') }}</button>
            <button class="btn btn-secondary btn-sm" @click="openImport">{{ t('price.importExcel') }}</button>
          </div>
        </div>

        <!-- 筛选无结果 -->
        <div v-else-if="!view.total" class="state-box">
          <p class="state-title">{{ t('price.noMatchTitle') }}</p>
          <p class="state-sub muted">
            <template v-if="keyword">{{ t('price.matchKeyword', { kw: keyword }) }}</template>
            <template v-if="chapterFilter"> {{ t('price.matchChapter', { no: chapterFilter }) }}</template>
            <template v-if="statusFilter === 'priced'"> {{ t('price.onlyPriced') }}</template>
            <template v-if="statusFilter === 'unpriced'"> {{ t('price.onlyUnpriced') }}</template>
            {{ t('price.noMatchSub') }}
          </p>
          <button class="btn btn-primary btn-sm" @click="clearFilters">{{ t('price.clearFilters') }}</button>
        </div>

        <table v-else class="table price-table">
          <thead>
            <tr>
              <th class="col-check">
                <input
                  type="checkbox"
                  :aria-label="t('price.selectAllAria')"
                  :checked="allVisibleSelected"
                  :indeterminate.prop="someVisibleSelected"
                  @change="toggleSelectAllVisible"
                />
              </th>
              <th class="col-no">{{ t('price.colNo') }}</th>
              <th>{{ t('price.colName') }}</th>
              <th class="col-unit">{{ t('price.colUnit') }}</th>
              <th class="col-price">{{ t('price.colPrice') }}</th>
              <th class="col-ops">{{ t('price.colOps') }}</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="g in view.groups" :key="g.key">
              <tr class="chap-row">
                <td colspan="6">
                  <span class="chap-no mono">{{ chapterNoText(g.no) }}</span>
                  <span v-if="g.name" class="chap-name">{{ g.name }}</span>
                  <span class="muted mono chap-count">{{ t('price.chapterCount', { n: g.count }) }}</span>
                </td>
              </tr>
              <tr
                v-for="row in g.rows"
                :key="row.entry.id ?? row.entry.no"
                class="item-row"
                :class="{ selected: selectedIds.has(row.entry.id) }"
              >
                <td class="col-check">
                  <input
                    type="checkbox"
                    :checked="selectedIds.has(row.entry.id)"
                    :aria-label="t('price.selectRowAria', { no: row.entry.no })"
                    @change="toggleRow(row.entry.id)"
                  />
                </td>
                <td class="mono col-no">
                  <template v-for="(p, i) in hl(row.entry.no, keyword)" :key="i"><mark v-if="p.hit">{{ p.t }}</mark><span v-else>{{ p.t }}</span></template>
                </td>
                <td class="name-cell">
                  <span class="name-wrap" :style="{ paddingLeft: `${row.entry.depth * 16}px` }">
                    <button
                      v-if="row.entry.children.length"
                      class="tri"
                      :class="{ collapsed: !row.expanded, locked: filtering }"
                      :disabled="filtering"
                      :title="filtering ? t('price.autoExpandHint') : (row.expanded ? t('price.collapseChildren') : t('price.expandChildren'))"
                      :aria-label="row.expanded ? t('price.collapseChildren') : t('price.expandChildren')"
                      @click="toggleCollapse(row.entry)"
                    >
                      <svg width="10" height="10" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                        <path d="M6 9l6 6 6-6" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />
                      </svg>
                    </button>
                    <span v-else class="tri-placeholder"></span>

                    <template v-if="nameEdit && nameEdit.id === row.entry.id">
                      <input
                        v-model="nameEdit.value"
                        class="input cell-input js-name-input"
                        type="text"
                        :disabled="nameEdit.saving"
                        :placeholder="t('price.colName')"
                        @keydown="onCellKeydown($event, 'name')"
                        @blur="commitName"
                      />
                      <span v-if="nameEdit.saving" class="cell-saving">{{ t('price.saving') }}</span>
                    </template>
                    <span v-else class="name-text" :title="t('price.nameEditHint')" @dblclick="startNameEdit(row.entry)">
                      <template v-for="(p, i) in hl(row.entry.name, keyword)" :key="i"><mark v-if="p.hit">{{ p.t }}</mark><span v-else>{{ p.t }}</span></template>
                    </span>
                    <span v-if="row.entry.children.length" class="child-cnt mono">{{ t('price.childCount', { n: row.entry.children.length }) }}</span>
                  </span>
                </td>
                <td class="mono">{{ row.entry.unit || '—' }}</td>
                <td class="col-price">
                  <template v-if="priceEdit && priceEdit.id === row.entry.id">
                    <input
                      v-model="priceEdit.value"
                      class="input cell-input js-price-input"
                      type="text"
                      inputmode="decimal"
                      :disabled="priceEdit.saving"
                      :placeholder="t('price.priceEmptyPlaceholder')"
                      @keydown="onCellKeydown($event, 'price')"
                      @blur="commitPrice"
                    />
                    <span v-if="priceEdit.saving" class="cell-saving">{{ t('price.saving') }}</span>
                  </template>
                  <button
                    v-else
                    class="price-cell"
                    :class="{ empty: !isPriced(row.entry.price) }"
                    :title="t('price.priceEditHint')"
                    @click="startPriceEdit(row.entry)"
                  >
                    <span class="mono">{{ priceText(row.entry.price) }}</span>
                  </button>
                </td>
                <td class="col-ops">
                  <div class="row-ops">
                    <button class="mini-btn" :title="t('price.addChildHint')" @click="openCreateChild(row.entry)">{{ t('price.addChild') }}</button>
                    <button class="mini-btn danger" :title="t('price.delItemHint')" @click="askDeleteItem(row.entry)">{{ t('price.deleteBtn') }}</button>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>

      <!-- 底部固定批量条 -->
      <div v-if="selectedCount" class="batch-bar card">
        <span class="batch-count">{{ t('price.selectedPrefix') }} <strong>{{ selectedCount }}</strong> {{ t('price.unitItems') }}</span>
        <input v-model="batchValue" class="input batch-input" type="text" inputmode="decimal" :placeholder="t('price.batchValuePlaceholder')" :aria-label="t('price.batchValueAria')" />
        <button class="btn btn-primary btn-sm" @click="askBatchPrice('set')">{{ t('price.batchSet') }}</button>
        <button class="btn btn-secondary btn-sm" @click="askBatchPrice('percent')">{{ t('price.batchPercent') }}</button>
        <button class="btn btn-secondary btn-sm" @click="askBatchPrice('delta')">{{ t('price.batchDelta') }}</button>
        <span class="batch-gap"></span>
        <button class="btn btn-danger btn-sm" @click="askBatchDelete">{{ t('price.batchDelete') }}</button>
        <button class="btn btn-secondary btn-sm" @click="clearSelection">{{ t('price.clearSelection') }}</button>
      </div>
    </main>

    <!-- ==================== 弹窗：新建租户清单向导 ==================== -->
    <div v-if="wizard" class="mask" @click.self="closeWizard">
      <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="wz-title">
        <div class="modal-head">
          <h3 id="wz-title">{{ t('price.wizard.title') }}</h3>
          <button class="op-btn" :aria-label="t('price.close')" :disabled="wizard.busy" @click="closeWizard">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </button>
        </div>

        <div class="wz-step">
          <span class="wz-no">1</span>
          <div class="wz-body">
            <p class="wz-label">{{ t('price.wizard.pickTenant') }}</p>
            <select
              class="input"
              :value="wizard.tenantCode"
              :disabled="wizard.busy || tenantsLoading"
              @change="onWizardTenantPick($event.target.value)"
            >
              <option value="">{{ tenantsLoading ? t('price.wizard.tenantsLoading') : t('price.wizard.pickTenantPlaceholder') }}</option>
              <option
                v-for="tn in sortedTenants"
                :key="tn.id"
                :value="tn.code"
                :disabled="tenantListCodes.has(tn.code)"
              >
                {{ tn.name }}（{{ tn.code }}）{{ tenantListCodes.has(tn.code) ? t('price.wizard.hasList') : '' }}
              </option>
            </select>
            <p class="wz-hint muted">{{ t('price.wizard.hasListHint') }}</p>
          </div>
        </div>

        <div class="wz-step">
          <span class="wz-no">2</span>
          <div class="wz-body">
            <p class="wz-label">{{ t('price.wizard.listName') }}</p>
            <input
              v-model="wizard.name"
              class="input"
              type="text"
              :placeholder="t('price.wizard.namePlaceholder')"
              :disabled="wizard.busy"
              @input="wizard.nameTouched = true"
            />
          </div>
        </div>

        <div class="wz-step">
          <span class="wz-no">3</span>
          <div class="wz-body">
            <p class="wz-label">{{ t('price.wizard.initialData') }}</p>
            <div class="mode-group">
              <label class="mode-item" :class="{ active: wizard.mode === 'public' }">
                <input v-model="wizard.mode" type="radio" value="public" :disabled="wizard.busy" />
                <span>
                  <strong>{{ t('price.wizard.copyAll', { n: publicItemCount }) }}</strong>
                  <em class="muted">{{ t('price.wizard.copyHint') }}</em>
                </span>
              </label>
              <label class="mode-item" :class="{ active: wizard.mode === 'empty' }">
                <input v-model="wizard.mode" type="radio" value="empty" :disabled="wizard.busy" />
                <span>
                  <strong>{{ t('price.wizard.emptyMode') }}</strong>
                  <em class="muted">{{ t('price.wizard.emptyHint') }}</em>
                </span>
              </label>
            </div>
          </div>
        </div>

        <p v-if="wizard.error" class="form-error" role="alert">{{ wizard.error }}</p>

        <div class="modal-actions">
          <button class="btn btn-secondary btn-sm" :disabled="wizard.busy" @click="closeWizard">{{ t('price.cancel') }}</button>
          <button class="btn btn-primary btn-sm" :disabled="wizard.busy || !wizard.tenantCode" @click="createTenantList">
            {{ wizard.busy ? t('price.wizard.creating') : t('price.wizard.create') }}
          </button>
        </div>
      </div>
    </div>

    <!-- ==================== 弹窗：新增细目 / 加子项 ==================== -->
    <div v-if="itemModal" class="mask" @click.self="closeItemModal">
      <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="item-title">
        <div class="modal-head">
          <h3 id="item-title">{{ itemModal.mode === 'child' ? t('price.itemModal.titleChild', { parent: itemModal.parentNo }) : t('price.itemModal.title') }}</h3>
          <button class="op-btn" :aria-label="t('price.close')" :disabled="itemModal.busy" @click="closeItemModal">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </button>
        </div>

        <div class="ctx-box">
          <div class="ctx-line"><span class="ctx-k">{{ t('price.itemModal.writeToList') }}</span><span>{{ currentListName }}</span></div>
          <div class="ctx-line">
            <span class="ctx-k">{{ t('price.itemModal.chapter') }}</span>
            <template v-if="itemModal.mode === 'child'">
              <span class="mono">{{ chapterNoText(itemModal.chapterNo) }}</span>
              <span class="ctx-lock muted">{{ itemModal.chapterName }}{{ t('price.itemModal.chapterLocked') }}</span>
            </template>
            <select
              v-else
              class="input filter-select"
              :value="itemModal.chapterNo"
              :disabled="itemModal.busy"
              @change="onItemChapterPick($event.target.value)"
            >
              <option value="">{{ t('price.uncategorized') }}</option>
              <option v-for="o in chapterOptions" :key="o.no || '__none__'" :value="o.no">{{ o.label }}</option>
            </select>
          </div>
          <div class="ctx-line">
            <span class="ctx-k">{{ t('price.itemModal.parent') }}</span>
            <template v-if="itemModal.mode === 'child'">
              <span class="mono">{{ itemModal.parentNo }}</span>
              <span class="ctx-lock muted">{{ t('price.itemModal.parentLocked') }}</span>
            </template>
            <span v-else class="muted">{{ t('price.itemModal.noParent') }}</span>
          </div>
        </div>

        <div class="modal-grid">
          <label class="field">
            <span class="field-label">{{ t('price.colNo') }} <em>*</em></span>
            <input
              v-model="itemModal.form.item_no"
              class="input mono"
              type="text"
              :placeholder="itemModal.mode === 'child' ? t('price.itemModal.noPlaceholderChild', { parent: itemModal.parentNo }) : t('price.itemModal.noPlaceholder')"
              :disabled="itemModal.busy"
            />
          </label>
          <label class="field">
            <span class="field-label">{{ t('price.colName') }} <em>*</em></span>
            <input v-model="itemModal.form.item_name" class="input" type="text" :placeholder="t('price.itemModal.namePlaceholder')" :disabled="itemModal.busy" />
          </label>
          <label class="field">
            <span class="field-label">{{ t('price.colUnit') }}</span>
            <input v-model="itemModal.form.unit" class="input mono" type="text" :placeholder="t('price.itemModal.unitPlaceholder')" :disabled="itemModal.busy" />
          </label>
          <label class="field">
            <span class="field-label">{{ t('price.colPrice') }}</span>
            <input v-model="itemModal.form.price" class="input mono" type="text" inputmode="decimal" :placeholder="t('price.itemModal.pricePlaceholder')" :disabled="itemModal.busy" />
          </label>
        </div>

        <p v-if="itemModal.error" class="form-error" role="alert">{{ itemModal.error }}</p>

        <div class="modal-actions">
          <button class="btn btn-secondary btn-sm" :disabled="itemModal.busy" @click="closeItemModal">{{ t('price.cancel') }}</button>
          <button class="btn btn-primary btn-sm" :disabled="itemModal.busy" @click="submitItem">
            {{ itemModal.busy ? t('price.itemModal.submitting') : t('price.itemModal.submit') }}
          </button>
        </div>
      </div>
    </div>

    <!-- ==================== 弹窗：Excel 导入向导 ==================== -->
    <div v-if="importState" class="mask" @click.self="closeImport">
      <div class="modal card modal-wide" role="dialog" aria-modal="true" aria-labelledby="imp-title">
        <div class="modal-head">
          <h3 id="imp-title">{{ t('price.import.title') }}</h3>
          <button class="op-btn" :aria-label="t('price.close')" :disabled="importState.importing" @click="closeImport">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </button>
        </div>
        <p class="modal-sub muted">
          {{ t('price.import.targetList') }}<strong>{{ currentListName }}</strong>
          <span v-if="isPublicList" class="warn-inline">{{ t('price.import.publicWarn') }}</span>
        </p>

        <!-- 1. 选择文件（拖拽） -->
        <div
          class="drop-area"
          :class="{ over: importState.dragOver, hasfile: !!importState.file }"
          @dragover.prevent="importState.dragOver = true"
          @dragleave.prevent="importState.dragOver = false"
          @drop.prevent="onImportDrop"
        >
          <p class="drop-title">{{ importState.file ? importState.file.name : t('price.import.dropTitle') }}</p>
          <p class="drop-sub muted">
            {{ importState.file ? t('price.import.fileMeta', { size: (importState.file.size / 1024).toFixed(1) }) : t('price.import.columns') }}
          </p>
          <div class="drop-actions">
            <label class="btn btn-secondary btn-sm">
              {{ importState.file ? t('price.import.reselectFile') : t('price.import.selectFile') }}
              <input type="file" accept=".xlsx,.xlsm" class="file-input" :disabled="importState.importing || importState.previewing" @change="onImportFileChange" />
            </label>
            <button class="btn btn-secondary btn-sm" :disabled="importState.importing" @click="downloadTemplate">{{ t('price.template') }}</button>
          </div>
        </div>

        <!-- 2. 模式 -->
        <div class="mode-group imp-modes">
          <label class="mode-item" :class="{ active: importState.mode === 'merge' }">
            <input v-model="importState.mode" type="radio" value="merge" :disabled="importState.importing" />
            <span>
              <strong>{{ t('price.import.mergeTitle') }}</strong>
              <em class="muted">{{ t('price.import.mergeHint') }}</em>
            </span>
          </label>
          <label class="mode-item" :class="{ active: importState.mode === 'replace' }">
            <input v-model="importState.mode" type="radio" value="replace" :disabled="importState.importing" />
            <span>
              <strong>{{ t('price.import.replaceTitle', { n: importState.preview ? importState.preview.existing_items : index.total }) }}</strong>
              <em class="muted">{{ t('price.import.replaceHint') }}</em>
            </span>
          </label>
        </div>

        <!-- 3. 预览 -->
        <div v-if="importState.previewing" class="prev-box muted">{{ t('price.import.previewing') }}</div>
        <div v-else-if="importState.previewError" class="prev-box err-box" role="alert">{{ importState.previewError }}</div>
        <div v-else-if="importState.preview" class="prev-box">
          <div class="prev-stats">
            <span class="ps-item">{{ t('price.import.newPrefix') }} <strong>{{ importState.preview.new }}</strong> {{ t('price.unitItems') }}</span>
            <span class="ps-item">{{ t('price.import.updatePrefix') }} <strong>{{ importState.preview.update }}</strong> {{ t('price.unitItems') }}</span>
            <span class="ps-item">{{ t('price.import.unpricedPrefix') }} <strong>{{ importState.preview.unpriced }}</strong> {{ t('price.unitItems') }}</span>
            <span class="ps-item" :class="{ warn: importState.preview.error_count }">{{ t('price.import.errorPrefix') }} <strong>{{ importState.preview.error_count }}</strong> {{ t('price.import.rowUnitStat') }}</span>
            <span class="ps-item muted">{{ t('price.import.fileTotals', { total: importState.preview.total, valid: importState.preview.valid }) }}</span>
          </div>

          <p v-if="importState.preview.will_clear" class="prev-warn">
            {{ t('price.import.replaceWarnA') }}<strong>{{ t('price.import.replaceWarnB', { n: importState.preview.existing_items }) }}</strong>{{ t('price.import.replaceWarnC') }}
          </p>

          <!-- 价格变化明细 -->
          <div v-if="importState.preview.changes && importState.preview.changes.length" class="prev-sec">
            <p class="prev-title">{{ t('price.import.changesTitle', { n: importState.preview.price_changes }) }}</p>
            <div class="prev-list">
              <p v-for="(c, i) in importState.preview.changes.slice(0, 10)" :key="i" class="prev-line mono">
                {{ c.item_no }}
                <span class="muted">{{ c.item_name }}</span>
                <span class="old-val">{{ c.old_price === null ? t('price.unpriced') : Number(c.old_price).toFixed(2) }}</span>
                <span class="arrow">→</span>
                <span class="new-val">{{ c.new_price === null ? t('price.unpriced') : Number(c.new_price).toFixed(2) }}</span>
              </p>
            </div>
            <p v-if="importState.preview.price_changes > 10" class="prev-more muted">
              {{ t('price.import.moreChanges', { n: importState.preview.price_changes - 10 }) }}
            </p>
          </div>

          <!-- 问题行 -->
          <div v-if="importState.preview.errors && importState.preview.errors.length" class="prev-sec">
            <p class="prev-title">{{ t('price.import.errorsTitle', { n: importState.preview.error_count }) }}</p>
            <div class="prev-list">
              <p v-for="(err, i) in importState.preview.errors.slice(0, 20)" :key="i" class="prev-line err-line">{{ err }}</p>
            </div>
            <p v-if="importState.preview.error_count > 20" class="prev-more muted">
              {{ t('price.import.moreErrors', { n: importState.preview.error_count }) }}
            </p>
          </div>
        </div>

        <!-- 4. 替换模式二次确认 -->
        <label v-if="importState.mode === 'replace'" class="check-line strong">
          <input v-model="importState.replaceConfirm" type="checkbox" :disabled="importState.importing" />
          <span>{{ t('price.import.replaceConfirm') }}</span>
        </label>
        <p v-if="importState.mode === 'replace' && !importState.replaceConfirm" class="form-error">
          {{ t('price.import.replaceConfirmRequired') }}
        </p>

        <p v-if="importState.error" class="form-error" role="alert">{{ importState.error }}</p>

        <!-- 5. 结果 -->
        <div v-if="importState.result" class="result-box" :class="{ 'has-error': importState.result.failed_rows }" role="status">
          <div class="result-head">
            {{ t('price.import.resultDone') }} <strong>{{ importState.result.success_rows }}</strong> {{ t('price.import.rowUnit') }} ·
            {{ t('price.import.resultFailed') }} <strong>{{ importState.result.failed_rows }}</strong> {{ t('price.import.rowUnit') }} ·
            {{ t('price.import.resultTotal', {
              n: importState.result.total,
              mode: importState.result.mode === 'merge' ? t('price.import.modeMerge') : t('price.import.modeReplace'),
            }) }}
          </div>
          <div v-if="importState.result.errors && importState.result.errors.length" class="result-errors">
            <p v-for="(err, i) in importState.result.errors.slice(0, 20)" :key="i" class="err-line mono">{{ err }}</p>
            <p v-if="importState.result.failed_rows > importState.result.errors.length" class="err-line muted">
              {{ t('price.import.resultErrorsMore', { shown: importState.result.errors.length, total: importState.result.failed_rows }) }}
            </p>
          </div>
          <div v-if="importErrorText" class="result-actions">
            <button class="btn btn-secondary btn-sm" @click="copyImportErrors">{{ t('price.import.copyErrors') }}</button>
            <button class="btn btn-secondary btn-sm" @click="downloadImportErrors">{{ t('price.import.downloadTxt') }}</button>
          </div>
        </div>

        <div class="modal-actions">
          <button class="btn btn-secondary btn-sm" :disabled="importState.importing" @click="closeImport">{{ t('price.close') }}</button>
          <button class="btn btn-primary btn-sm" :disabled="importBlocked" @click="submitImport">
            {{ importState.importing ? t('price.import.submitting') : (importState.mode === 'merge' ? t('price.import.submitMerge') : t('price.import.submitReplace')) }}
          </button>
        </div>
      </div>
    </div>

    <!-- ==================== 弹窗：通用二次确认 ==================== -->
    <div v-if="confirmState" class="mask" @click.self="closeConfirm">
      <div class="modal card modal-narrow" role="alertdialog" aria-modal="true">
        <div class="modal-head"><h3>{{ confirmState.title }}</h3></div>
        <p class="confirm-text">{{ confirmState.text }}</p>
        <div class="modal-actions">
          <button class="btn btn-secondary btn-sm" :disabled="confirmState.busy" @click="closeConfirm">{{ t('price.cancel') }}</button>
          <button
            class="btn btn-sm"
            :class="confirmState.danger ? 'btn-danger' : 'btn-primary'"
            :disabled="confirmState.busy"
            @click="runConfirm"
          >
            {{ confirmState.busy ? t('price.processing') : confirmState.okText }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* ============================================================
   布局规范：根元素 flex 占满，四周 20px，整页不滚动（内部滚动）
   ============================================================ */
.pl-page {
  flex: 1;
  min-width: 0;
  min-height: 0;
  width: 100%;
  box-sizing: border-box;
  padding: 20px;
  display: flex;
  gap: var(--space-md);
  overflow: hidden;
}

/* ---------------- 左栏（做轻，280px） ---------------- */
.pl-side {
  width: 280px;
  flex-shrink: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: var(--space-md);
  overflow: hidden;
}
.side-head { flex-shrink: 0; }
.side-title { font-family: var(--font-heading); font-size: 17px; margin: 0 0 4px; }
.side-desc { font-size: 12.5px; margin: 0 0 var(--space-sm); line-height: 1.5; }
.side-create { width: 100%; margin-bottom: var(--space-sm); }

.side-search { position: relative; flex-shrink: 0; margin-bottom: var(--space-sm); }
.side-search-input { width: 100%; font-size: 12.5px; padding: 7px 26px 7px 10px; }
.side-search-clear {
  position: absolute; right: 4px; top: 50%; transform: translateY(-50%);
  width: 20px; height: 20px; border: none; background: transparent; cursor: pointer;
  color: var(--color-muted-foreground); font-size: 15px; line-height: 1; border-radius: 4px;
}
.side-search-clear:hover { background: var(--color-muted); color: var(--color-primary); }

.side-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding-right: 4px;
  scrollbar-width: thin;
}
.side-scroll::-webkit-scrollbar { width: 8px; }
.side-scroll::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }

.group-label {
  font-size: 11.5px; font-weight: 700; letter-spacing: 0.04em;
  color: var(--color-muted-foreground); margin: var(--space-sm) 0 6px;
}
.side-hint { font-size: 12px; padding: 4px 0; line-height: 1.6; }
.side-foot {
  flex-shrink: 0; font-size: 11px; margin: var(--space-sm) 0 0;
  padding-top: var(--space-sm); border-top: 1px solid var(--color-border); line-height: 1.5;
}

.list-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 9px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-card);
  cursor: pointer;
  text-align: left;
  font-family: inherit;
  color: inherit;
  transition: all var(--transition-fast);
  margin-bottom: 6px;
}
.list-item:hover { background: var(--color-muted); }
.list-item.active {
  border-color: var(--color-secondary);
  background: var(--color-muted);
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.1);
}
.li-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.li-name { display: flex; align-items: center; gap: 6px; min-width: 0; }
.li-text {
  font-size: 13px; font-weight: 600;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.li-badge { font-size: 10.5px; padding: 1px 7px; flex-shrink: 0; }
.li-code { font-size: 10.5px; color: var(--color-muted-foreground); }
.li-meta {
  font-size: 11px; color: var(--color-muted-foreground);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}

/* 租户行 hover 才显示删除图标 */
.li-del {
  width: 22px; height: 22px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  border: 1px solid transparent; background: transparent;
  border-radius: 6px; color: var(--color-muted-foreground);
  opacity: 0; cursor: pointer; transition: all var(--transition-fast);
  padding: 0;
}
.list-item:hover .li-del, .list-item:focus-within .li-del { opacity: 1; }
.li-del:hover { color: var(--color-destructive); background: #fef2f2; border-color: #fecaca; }
.li-del.disabled { opacity: 0; cursor: not-allowed; }
.list-item:hover .li-del.disabled { opacity: 0.35; color: var(--color-muted-foreground); background: transparent; border-color: transparent; }

/* ---------------- 主区 ---------------- */
.pl-main {
  flex: 1; min-width: 0; min-height: 0;
  display: flex; flex-direction: column; gap: var(--space-sm); overflow: hidden;
}

.main-head { flex-shrink: 0; padding: var(--space-sm) var(--space-md) var(--space-sm); }
.head-row {
  display: flex; align-items: flex-start; justify-content: space-between;
  gap: var(--space-md); flex-wrap: wrap;
}
.head-info { min-width: 0; }
.head-title {
  font-family: var(--font-heading); font-size: 18px; margin: 0 0 3px;
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
}
.head-sub { font-size: 12.5px; margin: 0; line-height: 1.5; }
.head-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
.icon-btn { padding: 7px 10px; }

/* 紧凑筛选条（一行） */
.filter-row {
  display: flex; align-items: center; gap: var(--space-sm);
  flex-wrap: wrap; margin-top: 10px; padding-top: 10px;
  border-top: 1px solid var(--color-border);
}
.kw {
  position: relative; display: flex; align-items: center;
  flex: 1 1 260px; min-width: 200px; max-width: 420px;
  border: 1px solid var(--color-border); border-radius: var(--radius-md);
  background: var(--color-card); transition: border-color var(--transition-base);
}
/* 聚焦态刻意"零变化"（2026-09-18 用户确认全局统一去蓝框）：
   边框色 / 阴影与未聚焦时逐项相同 —— 不回落到主题色边框、不留蓝色光圈。
   只去视觉：输入框仍可 Tab 聚焦、仍有插入光标。 */
.kw:focus-within { border-color: var(--color-border); box-shadow: none; }
.kw-ico { position: absolute; left: 9px; color: var(--color-muted-foreground); pointer-events: none; }
.kw-input {
  width: 100%; border: none; outline: none; background: transparent;
  font-family: var(--font-body); font-size: 13px; color: var(--color-foreground);
  padding: 8px 28px 8px 28px;
}
.kw-clear {
  position: absolute; right: 5px; width: 20px; height: 20px;
  border: none; background: transparent; cursor: pointer; border-radius: 4px;
  color: var(--color-muted-foreground); font-size: 15px; line-height: 1;
}
.kw-clear:hover { background: var(--color-muted); color: var(--color-primary); }

.filter-select {
  font-size: 12.5px; padding: 7px 8px; cursor: pointer;
  max-width: 220px; min-width: 120px;
}
.filter-right { font-size: 12px; margin-left: auto; display: flex; align-items: center; gap: 8px; white-space: nowrap; }
.link-btn {
  border: none; background: transparent; color: var(--color-primary);
  font-size: 12px; cursor: pointer; text-decoration: underline; padding: 0;
  font-family: inherit;
}

/* toast */
.toast {
  flex-shrink: 0; font-size: 13px; padding: 8px 14px;
  border-radius: var(--radius-md); border: 1px solid #bbf7d0;
  background: #f0fdf4; color: #166534; line-height: 1.5;
}
.toast.err { border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }
.toast.warn { border-color: #fde68a; background: #fffbeb; color: #92400e; }

/* ---------------- 表格区 ---------------- */
.table-area {
  flex: 1; min-height: 0;
  overflow: auto;
  padding: 0;
  scrollbar-width: thin;
}
.table-area::-webkit-scrollbar { width: 8px; height: 8px; }
.table-area::-webkit-scrollbar-thumb { background: var(--color-border); border-radius: 4px; }

.price-table { font-size: 13px; }
.price-table th {
  position: sticky; top: 0; z-index: 2;
  background: var(--color-muted);
  padding: 9px 10px;
  border-bottom: 1px solid var(--color-border);
  white-space: nowrap;
}
.price-table td { padding: 6px 10px; vertical-align: middle; }
.item-row { cursor: default; }
.item-row.selected { background: #eff6ff; }
.item-row.selected:hover { background: #e0ecff; }
.item-row:hover .row-ops .mini-btn { opacity: 1; }

.col-check { width: 38px; text-align: center; }
.col-check input { cursor: pointer; width: 15px; height: 15px; accent-color: var(--color-primary); }
.col-no { width: 160px; white-space: nowrap; }
.col-unit { width: 84px; }
.col-price { width: 132px; }
.col-ops { width: 132px; }

.chap-row td {
  background: var(--color-muted);
  border-bottom: 1px solid var(--color-border);
  border-top: 1px solid var(--color-border);
  padding: 5px 10px;
  font-size: 12.5px;
}
.chap-no { font-weight: 700; color: var(--color-primary); }
.chap-name { margin-left: 8px; }
.chap-count { margin-left: 8px; font-size: 11.5px; }

.name-cell { min-width: 240px; }
.name-wrap { display: flex; align-items: center; gap: 6px; min-width: 0; }
.tri {
  width: 16px; height: 16px; flex-shrink: 0;
  display: inline-flex; align-items: center; justify-content: center;
  border: none; background: transparent; color: var(--color-muted-foreground);
  cursor: pointer; border-radius: 4px; transition: transform var(--transition-fast);
}
.tri:hover:not(:disabled) { background: var(--color-muted); color: var(--color-primary); }
.tri.collapsed { transform: rotate(-90deg); }
.tri.locked { cursor: default; opacity: 0.5; }
.tri-placeholder { width: 16px; flex-shrink: 0; }
.name-text { cursor: text; }
.name-text:hover { color: var(--color-primary); }
.child-cnt { font-size: 10.5px; color: var(--color-muted-foreground); flex-shrink: 0; }

.price-cell {
  width: 100%; min-height: 26px;
  border: 1px dashed transparent; background: transparent;
  border-radius: 6px; cursor: pointer; text-align: left;
  font-family: var(--font-heading); font-size: 13px; font-weight: 600;
  color: var(--color-primary); padding: 3px 8px;
  transition: all var(--transition-fast);
}
.price-cell:hover { border-color: var(--color-border); background: var(--color-muted); }
.price-cell.empty { color: var(--color-muted-foreground); font-weight: 400; }

.cell-input { font-size: 12.5px; padding: 4px 7px; width: 100%; min-width: 84px; }
.cell-saving { font-size: 11px; color: var(--color-muted-foreground); white-space: nowrap; }
.js-price-input, .js-name-input { border-color: var(--color-primary); }

mark { background: #fde68a; color: inherit; padding: 0 1px; border-radius: 2px; }

.row-ops { display: flex; gap: 6px; align-items: center; }
.mini-btn {
  border: 1px solid var(--color-border); background: transparent;
  border-radius: 6px; font-size: 11.5px; padding: 3px 9px;
  cursor: pointer; color: var(--color-foreground); font-family: inherit;
  transition: all var(--transition-fast); white-space: nowrap; opacity: 0.65;
}
.mini-btn:hover:not(:disabled) {
  border-color: var(--color-secondary); color: var(--color-primary);
  background: var(--color-muted); opacity: 1;
}
.mini-btn.danger:hover:not(:disabled) {
  border-color: #fecaca; color: var(--color-destructive); background: #fef2f2; opacity: 1;
}
.mini-btn:disabled { opacity: 0.35; cursor: not-allowed; }

/* 状态框 */
.state-box {
  padding: 44px 20px; text-align: center;
  border: 1px dashed var(--color-border); border-radius: var(--radius-lg);
  background: var(--color-card); margin: var(--space-md);
}
.state-title { font-size: 15px; font-weight: 700; margin: 0 0 6px; font-family: var(--font-heading); }
.state-sub { font-size: 13px; margin: 0 0 var(--space-md); line-height: 1.6; }
.state-box.err { border-style: solid; border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }
.state-actions { display: flex; gap: var(--space-sm); justify-content: center; }

/* 骨架 */
.skeleton { padding: var(--space-md); display: flex; flex-direction: column; gap: 12px; }
.skel-row {
  height: 15px; border-radius: 6px;
  background: linear-gradient(90deg, var(--color-muted) 25%, #f5f8fc 37%, var(--color-muted) 63%);
  background-size: 400% 100%;
  animation: pl-shimmer 1.4s ease infinite;
}
@keyframes pl-shimmer { 0% { background-position: 100% 50%; } 100% { background-position: 0 50%; } }

/* ---------------- 批量条（主区底部固定，不遮挡表格） ---------------- */
.batch-bar {
  flex-shrink: 0;
  display: flex; align-items: center; gap: var(--space-sm); flex-wrap: wrap;
  padding: 8px var(--space-md);
  border-color: var(--color-secondary);
  box-shadow: 0 -2px 12px rgba(30, 64, 175, 0.08);
}
.batch-count { font-size: 13px; }
.batch-input { width: 96px; font-size: 12.5px; padding: 7px 9px; }
.batch-gap { flex: 1; }

/* ---------------- 弹窗 ---------------- */
.mask {
  position: fixed; inset: 0; background: rgba(30, 58, 138, 0.35);
  display: flex; align-items: center; justify-content: center;
  padding: var(--space-lg); z-index: 50;
}
.modal {
  width: 660px; max-width: 100%; max-height: 100%;
  overflow-y: auto; padding: var(--space-lg); scrollbar-width: thin;
}
.modal-wide { width: 760px; }
.modal-narrow { width: 460px; }
.modal-head {
  display: flex; align-items: center; justify-content: space-between;
  gap: var(--space-sm); margin-bottom: var(--space-sm);
}
.modal-head h3 { font-size: 16px; margin: 0; }
.modal-sub { font-size: 12.5px; margin: 0 0 var(--space-sm); line-height: 1.6; }
.warn-inline { color: var(--color-destructive); font-weight: 600; }

.op-btn {
  width: 26px; height: 26px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  border: 1px solid transparent; background: transparent;
  border-radius: 6px; cursor: pointer; color: var(--color-muted-foreground);
  transition: all var(--transition-fast);
}
.op-btn:hover:not(:disabled) { border-color: var(--color-border); color: var(--color-primary); background: var(--color-muted); }
.op-btn:disabled { opacity: 0.4; cursor: not-allowed; }

/* 向导步骤 */
.wz-step { display: flex; gap: var(--space-sm); margin-bottom: var(--space-md); }
.wz-no {
  width: 22px; height: 22px; flex-shrink: 0; margin-top: 2px;
  display: flex; align-items: center; justify-content: center;
  border-radius: 50%; background: var(--color-primary); color: #fff;
  font-size: 12px; font-weight: 700;
}
.wz-body { flex: 1; min-width: 0; }
.wz-label { font-size: 12.5px; font-weight: 600; margin: 0 0 6px; }
.wz-body .input { width: 100%; font-size: 13px; padding: 8px 10px; }
.wz-hint { font-size: 11.5px; margin: 5px 0 0; line-height: 1.5; }

.mode-group { display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-sm); }
.imp-modes { margin-bottom: var(--space-md); }
.mode-item {
  display: flex; align-items: flex-start; gap: 8px;
  border: 1px solid var(--color-border); border-radius: var(--radius-md);
  padding: 10px 12px; cursor: pointer; transition: all var(--transition-fast);
}
.mode-item.active { border-color: var(--color-secondary); background: var(--color-muted); }
.mode-item input { margin-top: 2px; accent-color: var(--color-primary); }
.mode-item span { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.mode-item strong { font-size: 12.5px; line-height: 1.4; }
.mode-item em { font-size: 11.5px; font-style: normal; line-height: 1.5; }

/* 上下文信息盒（新增细目：章节 / 父级自动带入） */
.ctx-box {
  border: 1px solid var(--color-border); border-radius: var(--radius-md);
  background: var(--color-muted); padding: 10px 12px; margin-bottom: var(--space-md);
  display: flex; flex-direction: column; gap: 7px;
}
.ctx-line { display: flex; align-items: center; gap: 8px; font-size: 12.5px; flex-wrap: wrap; }
.ctx-k { width: 62px; flex-shrink: 0; color: var(--color-muted-foreground); font-size: 12px; }
.ctx-lock { font-size: 11.5px; }

.modal-grid {
  display: grid; grid-template-columns: 1fr 1fr;
  gap: var(--space-sm) var(--space-md); margin-bottom: var(--space-sm);
}
.field { display: flex; flex-direction: column; gap: 4px; }
.field-label { font-size: 12px; color: var(--color-muted-foreground); }
.field-label em { color: var(--color-destructive); font-style: normal; }
.field .input { font-size: 13px; padding: 8px 10px; width: 100%; }

.form-error { font-size: 12.5px; color: var(--color-destructive); margin: var(--space-sm) 0 0; line-height: 1.5; }
.check-line { display: flex; align-items: center; gap: 7px; font-size: 12.5px; cursor: pointer; margin-top: var(--space-sm); }
.check-line.strong { font-weight: 600; color: var(--color-destructive); }
.check-line input { accent-color: var(--color-primary); }

.modal-actions {
  display: flex; justify-content: flex-end; gap: var(--space-sm);
  margin-top: var(--space-md); padding-top: var(--space-sm);
  border-top: 1px solid var(--color-border);
}

/* 导入拖拽区 */
.drop-area {
  border: 2px dashed var(--color-border); border-radius: var(--radius-lg);
  padding: var(--space-md); text-align: center; margin-bottom: var(--space-md);
  transition: all var(--transition-base);
}
.drop-area:hover { border-color: var(--color-secondary); background: var(--color-muted); }
.drop-area.over { border-color: var(--color-primary); background: #eff6ff; }
.drop-area.hasfile { border-style: solid; border-color: var(--color-secondary); }
.drop-title { font-weight: 600; font-size: 13.5px; margin: 0 0 3px; }
.drop-sub { font-size: 12px; margin: 0 0 var(--space-sm); line-height: 1.5; }
.drop-actions { display: flex; justify-content: center; gap: var(--space-sm); }
.file-input { position: absolute; width: 1px; height: 1px; opacity: 0; overflow: hidden; }

/* 预览 */
.prev-box {
  border: 1px solid var(--color-border); border-radius: var(--radius-md);
  padding: 10px 12px; margin-bottom: var(--space-sm);
  background: var(--color-card); font-size: 12.5px;
}
.prev-box.err-box { border-color: #fecaca; background: #fef2f2; color: var(--color-destructive); }
.prev-stats { display: flex; flex-wrap: wrap; gap: 6px 16px; }
.ps-item { font-size: 12.5px; }
.ps-item.warn { color: #92400e; font-weight: 600; }
.prev-warn {
  margin: 10px 0 0; padding: 7px 10px; border-radius: var(--radius-sm);
  background: #fffbeb; border: 1px solid #fde68a; color: #92400e; font-size: 12px; line-height: 1.55;
}
.prev-sec { margin-top: 10px; border-top: 1px dashed var(--color-border); padding-top: 8px; }
.prev-title { font-size: 12px; font-weight: 700; margin: 0 0 5px; }
.prev-list { max-height: 150px; overflow-y: auto; scrollbar-width: thin; }
.prev-line { font-size: 11.5px; margin: 0 0 3px; line-height: 1.6; display: flex; gap: 8px; flex-wrap: wrap; }
.prev-line .old-val { color: var(--color-muted-foreground); text-decoration: line-through; }
.prev-line .new-val { color: var(--color-primary); font-weight: 700; }
.prev-line .arrow { color: var(--color-muted-foreground); }
.prev-more { font-size: 11.5px; margin: 4px 0 0; }

.result-box {
  margin-top: var(--space-sm); border: 1px solid #bbf7d0; background: #f0fdf4;
  border-radius: var(--radius-md); padding: 12px 14px; font-size: 13px;
}
.result-box.has-error { border-color: #fde68a; background: #fffbeb; }
.result-head { font-weight: 600; color: #166534; line-height: 1.6; }
.result-box.has-error .result-head { color: #92400e; }
.result-errors { margin-top: 8px; max-height: 160px; overflow-y: auto; scrollbar-width: thin; }
.err-line { font-size: 12px; color: var(--color-muted-foreground); margin: 0 0 2px; line-height: 1.55; }
.result-actions { display: flex; gap: var(--space-sm); margin-top: 10px; }

.confirm-text { font-size: 13px; line-height: 1.65; margin: 0; }

.btn-sm { padding: 7px 14px; font-size: 13px; }
.btn-danger { background: var(--color-destructive); color: #fff; border: none; }
.btn-danger:hover:not(:disabled) { opacity: 0.9; }
.btn-danger:disabled { opacity: 0.5; cursor: not-allowed; }

/* ---------------- 响应式 ---------------- */
@media (max-width: 1180px) {
  .pl-page { flex-direction: column; overflow-y: auto; }
  .pl-side { width: 100%; max-height: 42vh; }
  .pl-main { min-height: 62vh; }
  .modal-grid, .mode-group, .imp-modes { grid-template-columns: 1fr; }
  .filter-right { margin-left: 0; width: 100%; }
}
</style>
