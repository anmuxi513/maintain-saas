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
function askConfirm(cfg) { confirmState.value = { busy: false, danger: false, okText: '确认', ...cfg } }
function closeConfirm() { if (!confirmState.value || confirmState.value.busy) return; confirmState.value = null }
async function runConfirm() {
  const c = confirmState.value
  if (!c || c.busy) return
  c.busy = true
  try {
    await c.run()
    confirmState.value = null
  } catch (e) {
    showToast(`操作失败：${e.message}`, 'err')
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
const currentListName = computed(() => (currentList.value && currentList.value.name) || '细目清单')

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
    if (!silent) showToast(`清单加载失败：${e.message}`, 'err')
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
    title: '删除租户清单',
    danger: true,
    okText: '确认删除',
    text: `确认删除清单「${l.name}」（租户 ${l.tenant_name || l.tenant_code}）？该清单的 ${l.item_count ?? 0} 条细目将一并删除且不可恢复；删除后该租户将回退使用公共清单取价。`,
    run: async () => {
      await req(`/price-lists/${l.id}`, { method: 'DELETE' })
      if (currentListId.value === l.id) currentListId.value = null
      await loadLists(true)
      await loadItems()
      showToast(`已删除清单「${l.name}」及其全部细目`)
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
      no: ch.no || '未分类',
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
    no: ch.no === '未分类' ? '' : ch.no,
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
    showToast('请先填写数值', 'err')
    return
  }
  if (op === 'set' && val < 0) { showToast('统一价不能为负数', 'err'); return }
  if (op === 'percent' && val <= -100) { showToast('下调比例不能超过 100%', 'err'); return }
  const label = op === 'set' ? '统一价' : op === 'percent' ? `按 ${val > 0 ? '+' : ''}${val}% 调整` : `${val > 0 ? '+' : ''}${val} 元`
  const skipTip = op === 'set' ? '' : '未定价（空/0 元）的行会被跳过。'
  askConfirm({
    title: `批量${op === 'set' ? '统一改价' : '调价'}`,
    okText: '确认应用',
    text: op === 'set'
      ? `已选 ${ids.length} 条细目将统一变为 ${val.toFixed(2)} 元。`
      : `已选 ${ids.length} 条细目单价将${label}。${skipTip}`,
    run: async () => {
      const r = await reqJson('/price-items/batch-update', 'POST', { ids, op, value: val })
      await reloadAfterStructureChange()
      clearSelection()
      batchValue.value = ''
      const skipped = r.skipped ? `，跳过 ${r.skipped} 条` : ''
      showToast(`已更新 ${r.updated} 条单价${skipped}`, r.errors && r.errors.length ? 'warn' : 'ok')
    },
  })
}

function askBatchDelete() {
  const ids = [...selectedIds.value]
  if (!ids.length) return
  const total = withDescendantCount(ids)
  askConfirm({
    title: '批量删除细目',
    danger: true,
    okText: '确认删除',
    text: `将删除 ${ids.length} 条细目（含子级共 ${total} 条），删除后不可恢复。`,
    run: async () => {
      const r = await reqJson('/price-items/batch-delete', 'POST', { ids })
      await reloadAfterStructureChange()
      clearSelection()
      showToast(`已删除 ${r.deleted} 条细目${r.failed ? `，失败 ${r.failed} 条` : ''}`, r.failed ? 'warn' : 'ok')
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
    showToast('单价必须是不小于 0 的数字（留空表示未定价）', 'err')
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
    showToast(`已将 ${entry.no} 单价改为 ${parsed.value === null ? '未定价' : parsed.value.toFixed(2) + ' 元'}`)
  } catch (e) {
    priceEdit.value = null                 // 失败 → 单元格回到原值
    showToast(`保存失败：${e.message}`, 'err')
  }
}

async function commitName() {
  const ed = nameEdit.value
  if (!ed || ed.saving) return
  const entry = index.value.byId.get(ed.id)
  if (!entry) { nameEdit.value = null; return }
  const next = String(ed.value).trim()
  if (!next) { showToast('细目名称不能为空', 'err'); nameEdit.value = null; return }
  if (next === entry.name) { nameEdit.value = null; return }
  ed.saving = true
  try {
    await reqJson(`/price-items/${ed.id}`, 'PUT', { item_name: next })
    entry.node.name = next
    entry.name = next
    treeVersion.value += 1
    nameEdit.value = null
    showToast('名称已保存')
  } catch (e) {
    nameEdit.value = null
    showToast(`保存失败：${e.message}`, 'err')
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
    showToast('有未保存的输入，再按一次 Esc 或点取消将放弃', 'warn')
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
  if (!no || !name) { m.error = '细目编号与细目名称必填'; return }
  const parsed = parsePriceInput(m.form.price)
  if (!parsed.ok) { m.error = '单价必须是不小于 0 的数字（留空表示未定价）'; return }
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
    showToast(`已新增细目 ${no}${m.mode === 'child' ? `（父级 ${m.parentNo}）` : ''}`)
  } catch (e) {
    m.error = e.message
  } finally {
    if (itemModal.value) itemModal.value.busy = false
  }
}

/* 删除单条细目（二次确认，文案含子级数量） */
function askDeleteItem(entry) {
  askConfirm({
    title: '删除细目',
    danger: true,
    okText: '确认删除',
    text: entry.descendants > 0
      ? `确认删除 ${entry.no}（${entry.name}）？将连带删除其 ${entry.descendants} 个子级细目，且不可恢复。`
      : `确认删除 ${entry.no}（${entry.name}）？删除后不可恢复。`,
    run: async () => {
      const r = await req(`/price-items/${entry.id}`, { method: 'DELETE' })
      const n = (r && r.deleted) || 1
      await reloadAfterStructureChange()
      showToast(n > 1 ? `已删除 ${entry.no} 及其 ${n - 1} 条子级细目` : `已删除细目 ${entry.no}`)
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
    showToast(`租户列表加载失败：${e.message}`, 'err')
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
    const t = tenants.value.find((x) => x.code === code)
    w.name = t ? `${t.name} 合同细目清单` : (code ? `${code} 合同细目清单` : '')
  }
}
async function createTenantList() {
  const w = wizard.value
  if (!w || w.busy) return
  if (!w.tenantCode) { w.error = '请先选择租户'; return }
  const name = w.name.trim()
  if (!name) { w.error = '请填写清单名称'; return }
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
    const t = tenants.value.find((x) => x.code === w.tenantCode)
    showToast(`已为「${t ? t.name : w.tenantCode}」创建清单${w.mode === 'public' ? '（已复制公共清单）' : '（空清单）'}`)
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
  showToast('模板下载已开始')
}
function exportCurrent() {
  if (!currentListId.value) return
  triggerDownload(`${API}/price-items/export?list_id=${currentListId.value}`, `${currentListName.value}.xlsx`)
  showToast(`正在导出「${currentListName.value}」`)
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
    s.error = '仅支持 .xlsx 文件（建议用「下载模板」填写）'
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
    showToast(r.failed_rows ? `导入完成：成功 ${r.success_rows} 行，失败 ${r.failed_rows} 行` : `导入完成：成功 ${r.success_rows} 行`, r.failed_rows ? 'warn' : 'ok')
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
    showToast('错误明细已复制到剪贴板')
  } catch {
    showToast('复制失败，请手动选中文本复制', 'err')
  }
}
function downloadImportErrors() {
  const text = importErrorText.value
  if (!text) return
  const blob = new Blob([text], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `导入错误明细_${currentListName.value}.txt`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  showToast('错误明细下载已开始')
}

/* ============================================================
   9. 键盘：/ 聚焦搜索，Esc 关闭弹窗 / 清空搜索
   ============================================================ */
const searchEl = ref(null)
function isTypingTarget(t) {
  if (!t || !t.tagName) return false
  const tag = t.tagName.toLowerCase()
  return tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable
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
        <h2 class="side-title">细目清单</h2>
        <p class="side-desc muted">公共清单 + 每个租户一份独立清单</p>
      </div>

      <button class="btn btn-primary btn-sm side-create" @click="openWizard">＋ 新建租户清单</button>

      <div class="side-search">
        <input
          v-model="listQuery"
          class="input side-search-input"
          type="text"
          placeholder="搜索清单名 / 租户编码"
          aria-label="搜索清单"
        />
        <button v-if="listQuery" class="side-search-clear" aria-label="清空清单搜索" @click="listQuery = ''">×</button>
      </div>

      <div class="side-scroll">
        <div v-if="listsLoading && !lists.length" class="side-hint muted">清单加载中…</div>
        <div v-else-if="!lists.length" class="side-hint muted">暂无清单</div>
        <template v-else>
          <div class="group-label">公共清单</div>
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
                <span class="badge badge-success li-badge">公共</span>
              </span>
              <span class="li-meta mono">{{ l.item_count }} 条 · 带价 {{ l.priced_count }}</span>
            </span>
            <span class="li-del disabled" title="公共清单为平台默认取价来源，不可删除">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </span>
          </div>

          <div class="group-label">租户清单（{{ tenantLists.length }}）</div>
          <p v-if="!tenantLists.length" class="side-hint muted">暂无租户清单；未配置清单的租户自动使用公共清单取价。</p>
          <p v-else-if="!filteredTenantLists.length" class="side-hint muted">没有匹配「{{ listQuery }}」的清单。</p>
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
              <span class="li-meta mono">{{ l.item_count }} 条 · 带价 {{ l.priced_count }}</span>
            </span>
            <button
              class="li-del"
              title="删除该租户清单（连同其全部细目）"
              aria-label="删除该租户清单"
              @click.stop="askDeleteList(l)"
            >
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </button>
          </div>
        </template>
      </div>
      <p class="side-foot muted">未配置清单的租户自动使用公共清单取价。</p>
    </aside>

    <!-- ==================== 主区 ==================== -->
    <main class="pl-main">
      <!-- 工具栏 -->
      <header class="main-head card">
        <div class="head-row">
          <div class="head-info">
            <h1 class="head-title">
              {{ currentListName }}
              <span v-if="isPublicList" class="badge badge-success">公共</span>
              <span v-else-if="currentList" class="badge badge-running">本租户清单</span>
            </h1>
            <p class="head-sub muted">
              <template v-if="currentList"><span class="mono">{{ currentList.tenant_code }}</span> · </template>
              共 {{ stats.items }} 条 · 带价 {{ stats.priced }} · 未定价 {{ stats.unpriced }} · 当前显示
              <strong>{{ view.total }}</strong> 条
              <template v-if="stats.zero"> · 其中 0 元 {{ stats.zero }} 条</template>
            </p>
          </div>
          <div class="head-actions">
            <button class="btn btn-primary btn-sm" :disabled="!currentListId || loading" @click="openCreateRoot">＋ 新增细目</button>
            <button class="btn btn-secondary btn-sm" :disabled="!currentListId || !index.total" @click="openImport">导入 Excel</button>
            <button class="btn btn-secondary btn-sm" :disabled="!currentListId || !index.total" @click="exportCurrent">导出</button>
            <button class="btn btn-secondary btn-sm" @click="downloadTemplate">下载模板</button>
            <button class="btn btn-secondary btn-sm icon-btn" :disabled="loading" title="刷新" aria-label="刷新" @click="loadItems(); loadLists(true)">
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
              placeholder="搜索细目编号 / 名称，输入即过滤（按 / 快速聚焦）"
              aria-label="搜索细目"
            />
            <button v-if="searchInput" class="kw-clear" title="清空搜索（Esc）" aria-label="清空搜索" @click="clearSearch">×</button>
          </div>

          <select v-model="chapterFilter" class="input filter-select" aria-label="章节筛选">
            <option value="">全部章节</option>
            <option v-for="o in chapterOptions" :key="o.no || '__none__'" :value="o.no">{{ o.label }}（{{ o.count }}）</option>
          </select>

          <select v-model="statusFilter" class="input filter-select" aria-label="状态筛选">
            <option value="all">全部状态</option>
            <option value="priced">仅有价</option>
            <option value="unpriced">仅未定价</option>
          </select>

          <button
            class="btn btn-secondary btn-sm"
            :disabled="!index.total || filtering"
            :title="filtering ? '筛选状态下自动展开命中项' : (allExpanded ? '收起全部层级' : '展开全部层级')"
            @click="expandAll"
          >
            {{ allExpanded ? '收起全部' : '展开全部' }}
          </button>

          <span class="filter-right muted">
            <template v-if="hasFilter">筛选后 <strong>{{ view.total }}</strong> 条<button class="link-btn" @click="clearFilters">清空筛选</button></template>
            <template v-else>当前显示 <strong>{{ view.total }}</strong> 条</template>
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
          <p class="state-title">细目加载失败</p>
          <p class="state-sub">{{ treeError }}</p>
          <button class="btn btn-primary btn-sm" @click="loadItems">重试</button>
        </div>

        <!-- 未选清单 -->
        <div v-else-if="!currentListId" class="state-box">
          <p class="state-title">未选择清单</p>
          <p class="state-sub muted">请在左侧选择一份清单；若租户还没有清单，可点「＋ 新建租户清单」。</p>
        </div>

        <!-- 清单为空 -->
        <div v-else-if="!index.total" class="state-box">
          <p class="state-title">该清单暂无细目</p>
          <p class="state-sub muted">可以直接新增细目，或从 Excel 批量导入（先「下载模板」）。</p>
          <div class="state-actions">
            <button class="btn btn-primary btn-sm" @click="openCreateRoot">＋ 新增细目</button>
            <button class="btn btn-secondary btn-sm" @click="openImport">导入 Excel</button>
          </div>
        </div>

        <!-- 筛选无结果 -->
        <div v-else-if="!view.total" class="state-box">
          <p class="state-title">没有符合筛选条件的细目</p>
          <p class="state-sub muted">
            <template v-if="keyword">关键词「{{ keyword }}」</template>
            <template v-if="chapterFilter"> 章节「{{ chapterFilter }}」</template>
            <template v-if="statusFilter === 'priced'"> 仅有价</template>
            <template v-if="statusFilter === 'unpriced'"> 仅未定价</template>
            未命中任何行。
          </p>
          <button class="btn btn-primary btn-sm" @click="clearFilters">清空筛选</button>
        </div>

        <table v-else class="table price-table">
          <thead>
            <tr>
              <th class="col-check">
                <input
                  type="checkbox"
                  aria-label="全选当前筛选结果"
                  :checked="allVisibleSelected"
                  :indeterminate.prop="someVisibleSelected"
                  @change="toggleSelectAllVisible"
                />
              </th>
              <th class="col-no">细目编号</th>
              <th>细目名称</th>
              <th class="col-unit">单位</th>
              <th class="col-price">单价（元）</th>
              <th class="col-ops">操作</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="g in view.groups" :key="g.key">
              <tr class="chap-row">
                <td colspan="6">
                  <span class="chap-no mono">{{ g.no }}</span>
                  <span v-if="g.name" class="chap-name">{{ g.name }}</span>
                  <span class="muted mono chap-count">{{ g.count }} 条</span>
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
                    :aria-label="`选择 ${row.entry.no}`"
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
                      :title="filtering ? '筛选状态下自动展开命中项' : (row.expanded ? '收起子级' : '展开子级')"
                      :aria-label="row.expanded ? '收起子级' : '展开子级'"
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
                        placeholder="细目名称"
                        @keydown="onCellKeydown($event, 'name')"
                        @blur="commitName"
                      />
                      <span v-if="nameEdit.saving" class="cell-saving">保存中…</span>
                    </template>
                    <span v-else class="name-text" title="双击可改名称" @dblclick="startNameEdit(row.entry)">
                      <template v-for="(p, i) in hl(row.entry.name, keyword)" :key="i"><mark v-if="p.hit">{{ p.t }}</mark><span v-else>{{ p.t }}</span></template>
                    </span>
                    <span v-if="row.entry.children.length" class="child-cnt mono">{{ row.entry.children.length }} 子项</span>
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
                      placeholder="留空=未定价"
                      @keydown="onCellKeydown($event, 'price')"
                      @blur="commitPrice"
                    />
                    <span v-if="priceEdit.saving" class="cell-saving">保存中…</span>
                  </template>
                  <button
                    v-else
                    class="price-cell"
                    :class="{ empty: !isPriced(row.entry.price) }"
                    title="单击即可改价（Enter 保存 / Esc 取消）"
                    @click="startPriceEdit(row.entry)"
                  >
                    <span class="mono">{{ priceText(row.entry.price) }}</span>
                  </button>
                </td>
                <td class="col-ops">
                  <div class="row-ops">
                    <button class="mini-btn" title="在该行下方新增子项（父级编号与章节自动带入）" @click="openCreateChild(row.entry)">加子项</button>
                    <button class="mini-btn danger" title="删除该细目" @click="askDeleteItem(row.entry)">删除</button>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>

      <!-- 底部固定批量条 -->
      <div v-if="selectedCount" class="batch-bar card">
        <span class="batch-count">已选 <strong>{{ selectedCount }}</strong> 条</span>
        <input v-model="batchValue" class="input batch-input" type="text" inputmode="decimal" placeholder="数值" aria-label="批量改价数值" />
        <button class="btn btn-primary btn-sm" @click="askBatchPrice('set')">统一价</button>
        <button class="btn btn-secondary btn-sm" @click="askBatchPrice('percent')">按比例 ±%</button>
        <button class="btn btn-secondary btn-sm" @click="askBatchPrice('delta')">加减金额 ±元</button>
        <span class="batch-gap"></span>
        <button class="btn btn-danger btn-sm" @click="askBatchDelete">批量删除</button>
        <button class="btn btn-secondary btn-sm" @click="clearSelection">取消选择</button>
      </div>
    </main>

    <!-- ==================== 弹窗：新建租户清单向导 ==================== -->
    <div v-if="wizard" class="mask" @click.self="closeWizard">
      <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="wz-title">
        <div class="modal-head">
          <h3 id="wz-title">新建租户清单</h3>
          <button class="op-btn" aria-label="关闭" :disabled="wizard.busy" @click="closeWizard">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </button>
        </div>

        <div class="wz-step">
          <span class="wz-no">1</span>
          <div class="wz-body">
            <p class="wz-label">选择租户</p>
            <select
              class="input"
              :value="wizard.tenantCode"
              :disabled="wizard.busy || tenantsLoading"
              @change="onWizardTenantPick($event.target.value)"
            >
              <option value="">{{ tenantsLoading ? '租户加载中…' : '请选择租户…' }}</option>
              <option
                v-for="t in sortedTenants"
                :key="t.id"
                :value="t.code"
                :disabled="tenantListCodes.has(t.code)"
              >
                {{ t.name }}（{{ t.code }}）{{ tenantListCodes.has(t.code) ? ' · 已有清单' : '' }}
              </option>
            </select>
            <p class="wz-hint muted">已有清单的租户不可重复创建（删除原清单后可再建）。</p>
          </div>
        </div>

        <div class="wz-step">
          <span class="wz-no">2</span>
          <div class="wz-body">
            <p class="wz-label">清单名称</p>
            <input
              v-model="wizard.name"
              class="input"
              type="text"
              placeholder="选择租户后自动填写，可修改"
              :disabled="wizard.busy"
              @input="wizard.nameTouched = true"
            />
          </div>
        </div>

        <div class="wz-step">
          <span class="wz-no">3</span>
          <div class="wz-body">
            <p class="wz-label">初始数据</p>
            <div class="mode-group">
              <label class="mode-item" :class="{ active: wizard.mode === 'public' }">
                <input v-model="wizard.mode" type="radio" value="public" :disabled="wizard.busy" />
                <span>
                  <strong>从公共清单复制全部（{{ publicItemCount }} 条）</strong>
                  <em class="muted">推荐：先复制一份，再按合同改价</em>
                </span>
              </label>
              <label class="mode-item" :class="{ active: wizard.mode === 'empty' }">
                <input v-model="wizard.mode" type="radio" value="empty" :disabled="wizard.busy" />
                <span>
                  <strong>创建空清单（自己录入）</strong>
                  <em class="muted">之后可新增细目或 Excel 导入</em>
                </span>
              </label>
            </div>
          </div>
        </div>

        <p v-if="wizard.error" class="form-error" role="alert">{{ wizard.error }}</p>

        <div class="modal-actions">
          <button class="btn btn-secondary btn-sm" :disabled="wizard.busy" @click="closeWizard">取消</button>
          <button class="btn btn-primary btn-sm" :disabled="wizard.busy || !wizard.tenantCode" @click="createTenantList">
            {{ wizard.busy ? '创建中…' : '创建清单' }}
          </button>
        </div>
      </div>
    </div>

    <!-- ==================== 弹窗：新增细目 / 加子项 ==================== -->
    <div v-if="itemModal" class="mask" @click.self="closeItemModal">
      <div class="modal card" role="dialog" aria-modal="true" aria-labelledby="item-title">
        <div class="modal-head">
          <h3 id="item-title">{{ itemModal.mode === 'child' ? `在 ${itemModal.parentNo} 下新增子项` : '新增细目' }}</h3>
          <button class="op-btn" aria-label="关闭" :disabled="itemModal.busy" @click="closeItemModal">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </button>
        </div>

        <div class="ctx-box">
          <div class="ctx-line"><span class="ctx-k">写入清单</span><span>{{ currentListName }}</span></div>
          <div class="ctx-line">
            <span class="ctx-k">章节</span>
            <template v-if="itemModal.mode === 'child'">
              <span class="mono">{{ itemModal.chapterNo || '未分类' }}</span>
              <span class="ctx-lock muted">{{ itemModal.chapterName }}（随父级自动带入）</span>
            </template>
            <select
              v-else
              class="input filter-select"
              :value="itemModal.chapterNo"
              :disabled="itemModal.busy"
              @change="onItemChapterPick($event.target.value)"
            >
              <option value="">未分类</option>
              <option v-for="o in chapterOptions" :key="o.no || '__none__'" :value="o.no">{{ o.label }}</option>
            </select>
          </div>
          <div class="ctx-line">
            <span class="ctx-k">父级细目</span>
            <template v-if="itemModal.mode === 'child'">
              <span class="mono">{{ itemModal.parentNo }}</span>
              <span class="ctx-lock muted">（自动带入，不可修改）</span>
            </template>
            <span v-else class="muted">无（顶级细目）</span>
          </div>
        </div>

        <div class="modal-grid">
          <label class="field">
            <span class="field-label">细目编号 <em>*</em></span>
            <input
              v-model="itemModal.form.item_no"
              class="input mono"
              type="text"
              :placeholder="itemModal.mode === 'child' ? `如 ${itemModal.parentNo}-9` : '如：B202'"
              :disabled="itemModal.busy"
            />
          </label>
          <label class="field">
            <span class="field-label">细目名称 <em>*</em></span>
            <input v-model="itemModal.form.item_name" class="input" type="text" placeholder="如：沥青路面面层修补" :disabled="itemModal.busy" />
          </label>
          <label class="field">
            <span class="field-label">单位</span>
            <input v-model="itemModal.form.unit" class="input mono" type="text" placeholder="如：m² / m / 处" :disabled="itemModal.busy" />
          </label>
          <label class="field">
            <span class="field-label">单价（元）</span>
            <input v-model="itemModal.form.price" class="input mono" type="text" inputmode="decimal" placeholder="留空表示未定价" :disabled="itemModal.busy" />
          </label>
        </div>

        <p v-if="itemModal.error" class="form-error" role="alert">{{ itemModal.error }}</p>

        <div class="modal-actions">
          <button class="btn btn-secondary btn-sm" :disabled="itemModal.busy" @click="closeItemModal">取消</button>
          <button class="btn btn-primary btn-sm" :disabled="itemModal.busy" @click="submitItem">
            {{ itemModal.busy ? '新增中…' : '确认新增' }}
          </button>
        </div>
      </div>
    </div>

    <!-- ==================== 弹窗：Excel 导入向导 ==================== -->
    <div v-if="importState" class="mask" @click.self="closeImport">
      <div class="modal card modal-wide" role="dialog" aria-modal="true" aria-labelledby="imp-title">
        <div class="modal-head">
          <h3 id="imp-title">导入 Excel 细目</h3>
          <button class="op-btn" aria-label="关闭" :disabled="importState.importing" @click="closeImport">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </button>
        </div>
        <p class="modal-sub muted">
          目标清单：<strong>{{ currentListName }}</strong>
          <span v-if="isPublicList" class="warn-inline">（公共清单：导入会影响所有使用公共清单取价的租户）</span>
        </p>

        <!-- 1. 选择文件（拖拽） -->
        <div
          class="drop-area"
          :class="{ over: importState.dragOver, hasfile: !!importState.file }"
          @dragover.prevent="importState.dragOver = true"
          @dragleave.prevent="importState.dragOver = false"
          @drop.prevent="onImportDrop"
        >
          <p class="drop-title">{{ importState.file ? importState.file.name : '把 .xlsx 拖到这里，或点击选择文件' }}</p>
          <p class="drop-sub muted">
            {{ importState.file ? `${(importState.file.size / 1024).toFixed(1)} KB · 选择后自动预览` : '列：章节编号 | 章节名称 | 细目编号 | 细目名称 | 单位 | 单价(元) | 父级编号' }}
          </p>
          <div class="drop-actions">
            <label class="btn btn-secondary btn-sm">
              {{ importState.file ? '重新选择文件' : '选择文件' }}
              <input type="file" accept=".xlsx,.xlsm" class="file-input" :disabled="importState.importing || importState.previewing" @change="onImportFileChange" />
            </label>
            <button class="btn btn-secondary btn-sm" :disabled="importState.importing" @click="downloadTemplate">下载模板</button>
          </div>
        </div>

        <!-- 2. 模式 -->
        <div class="mode-group imp-modes">
          <label class="mode-item" :class="{ active: importState.mode === 'merge' }">
            <input v-model="importState.mode" type="radio" value="merge" :disabled="importState.importing" />
            <span>
              <strong>合并（按编号覆盖，推荐）</strong>
              <em class="muted">文件里出现的编号按新值覆盖，未出现的编号保持不动</em>
            </span>
          </label>
          <label class="mode-item" :class="{ active: importState.mode === 'replace' }">
            <input v-model="importState.mode" type="radio" value="replace" :disabled="importState.importing" />
            <span>
              <strong>替换（先清空当前 {{ importState.preview ? importState.preview.existing_items : index.total }} 条再写入）</strong>
              <em class="muted">不可撤销，请谨慎选择</em>
            </span>
          </label>
        </div>

        <!-- 3. 预览 -->
        <div v-if="importState.previewing" class="prev-box muted">预览中…</div>
        <div v-else-if="importState.previewError" class="prev-box err-box" role="alert">{{ importState.previewError }}</div>
        <div v-else-if="importState.preview" class="prev-box">
          <div class="prev-stats">
            <span class="ps-item">将新增 <strong>{{ importState.preview.new }}</strong> 条</span>
            <span class="ps-item">覆盖 <strong>{{ importState.preview.update }}</strong> 条</span>
            <span class="ps-item">其中无价 <strong>{{ importState.preview.unpriced }}</strong> 条</span>
            <span class="ps-item" :class="{ warn: importState.preview.error_count }">问题行 <strong>{{ importState.preview.error_count }}</strong> 行</span>
            <span class="ps-item muted">文件共 {{ importState.preview.total }} 行（有效 {{ importState.preview.valid }} 行）</span>
          </div>

          <p v-if="importState.preview.will_clear" class="prev-warn">
            替换模式：确认后<strong>先清空当前清单的 {{ importState.preview.existing_items }} 条细目</strong>，再写入文件内容，且不可撤销。
          </p>

          <!-- 价格变化明细 -->
          <div v-if="importState.preview.changes && importState.preview.changes.length" class="prev-sec">
            <p class="prev-title">价格变化明细（{{ importState.preview.price_changes }} 条）</p>
            <div class="prev-list">
              <p v-for="(c, i) in importState.preview.changes.slice(0, 10)" :key="i" class="prev-line mono">
                {{ c.item_no }}
                <span class="muted">{{ c.item_name }}</span>
                <span class="old-val">{{ c.old_price === null ? '未定价' : Number(c.old_price).toFixed(2) }}</span>
                <span class="arrow">→</span>
                <span class="new-val">{{ c.new_price === null ? '未定价' : Number(c.new_price).toFixed(2) }}</span>
              </p>
            </div>
            <p v-if="importState.preview.price_changes > 10" class="prev-more muted">
              还有 {{ importState.preview.price_changes - 10 }} 条价格变化未显示…
            </p>
          </div>

          <!-- 问题行 -->
          <div v-if="importState.preview.errors && importState.preview.errors.length" class="prev-sec">
            <p class="prev-title">问题行（{{ importState.preview.error_count }} 行，前 20 条）</p>
            <div class="prev-list">
              <p v-for="(err, i) in importState.preview.errors.slice(0, 20)" :key="i" class="prev-line err-line">{{ err }}</p>
            </div>
            <p v-if="importState.preview.error_count > 20" class="prev-more muted">
              仅显示前 20 条，共 {{ importState.preview.error_count }} 条；导入后可在结果里复制 / 下载完整明细。
            </p>
          </div>
        </div>

        <!-- 4. 替换模式二次确认 -->
        <label v-if="importState.mode === 'replace'" class="check-line strong">
          <input v-model="importState.replaceConfirm" type="checkbox" :disabled="importState.importing" />
          <span>我确认清空当前清单的全部细目</span>
        </label>
        <p v-if="importState.mode === 'replace' && !importState.replaceConfirm" class="form-error">
          替换模式需先勾选上方确认项才能导入。
        </p>

        <p v-if="importState.error" class="form-error" role="alert">{{ importState.error }}</p>

        <!-- 5. 结果 -->
        <div v-if="importState.result" class="result-box" :class="{ 'has-error': importState.result.failed_rows }" role="status">
          <div class="result-head">
            导入完成：成功 <strong>{{ importState.result.success_rows }}</strong> 行 ·
            失败 <strong>{{ importState.result.failed_rows }}</strong> 行 ·
            共 {{ importState.result.total }} 行（{{ importState.result.mode === 'merge' ? '合并' : '替换' }}）
          </div>
          <div v-if="importState.result.errors && importState.result.errors.length" class="result-errors">
            <p v-for="(err, i) in importState.result.errors.slice(0, 20)" :key="i" class="err-line mono">{{ err }}</p>
            <p v-if="importState.result.failed_rows > importState.result.errors.length" class="err-line muted">
              仅显示前 {{ importState.result.errors.length }} 条，共 {{ importState.result.failed_rows }} 条失败行。
            </p>
          </div>
          <div v-if="importErrorText" class="result-actions">
            <button class="btn btn-secondary btn-sm" @click="copyImportErrors">复制错误明细</button>
            <button class="btn btn-secondary btn-sm" @click="downloadImportErrors">下载为 txt</button>
          </div>
        </div>

        <div class="modal-actions">
          <button class="btn btn-secondary btn-sm" :disabled="importState.importing" @click="closeImport">关闭</button>
          <button class="btn btn-primary btn-sm" :disabled="importBlocked" @click="submitImport">
            {{ importState.importing ? '导入中…' : (importState.mode === 'merge' ? '确认导入（合并）' : '确认导入（替换）') }}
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
          <button class="btn btn-secondary btn-sm" :disabled="confirmState.busy" @click="closeConfirm">取消</button>
          <button
            class="btn btn-sm"
            :class="confirmState.danger ? 'btn-danger' : 'btn-primary'"
            :disabled="confirmState.busy"
            @click="runConfirm"
          >
            {{ confirmState.busy ? '处理中…' : confirmState.okText }}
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
.kw:focus-within { border-color: var(--color-primary); box-shadow: 0 0 0 3px rgba(30, 64, 175, 0.13); }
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
