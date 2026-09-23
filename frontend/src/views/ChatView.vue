<script setup>
import { ref, computed, nextTick, watch, onMounted, onBeforeUnmount } from 'vue'
import { useChatStore } from '../stores/chat'
import { useTenantStore } from '../stores/tenant'
import ChatMessage from '../components/ChatMessage.vue'
import { bizT as t } from '../i18n/business'

const chat = useChatStore()
const tenant = useTenantStore()
const input = ref('')
const searchText = ref('')
const scrollArea = ref(null)
const inputBox = ref(null)
const showScrollBtn = ref(false)

// 示例问题（界面文案，随语言切换；点选后按当前语言作为提问内容发送）
const SUGGESTION_KEYS = ['chat.sug.1', 'chat.sug.2', 'chat.sug.3', 'chat.sug.4']
const suggestions = computed(() => SUGGESTION_KEYS.map((k) => t(k)))

/* ---------------- 输入框高度自适应 ---------------- */
function autoResize() {
  const el = inputBox.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 160)}px`
}
watch(input, () => autoResize())

/* ---------------- 会话分组 + 搜索 ---------------- */
// 分组键固定（不随语言变，保持 map 命中），显示时再按语言取词条
const GROUP_ORDER = ['today', 'yesterday', 'week', 'earlier']

function groupOf(ts) {
  if (!ts) return 'earlier'
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const that = new Date(ts * 1000)
  that.setHours(0, 0, 0, 0)
  const days = Math.floor((today - that) / 86400000)
  if (days <= 0) return 'today'
  if (days === 1) return 'yesterday'
  if (days <= 7) return 'week'
  return 'earlier'
}

const groups = computed(() => {
  const kw = searchText.value.trim().toLowerCase()
  const map = {}
  for (const s of chat.sessions) {
    if (kw && !s.title.toLowerCase().includes(kw)) continue
    const g = groupOf(s.updated)
    ;(map[g] ||= []).push(s)
  }
  return map
})

function relTime(ts) {
  if (!ts) return ''
  const diff = Date.now() / 1000 - ts
  if (diff < 60) return t('chat.time.justNow')
  if (diff < 3600) return t('chat.time.minutes', { n: Math.floor(diff / 60) })
  if (diff < 86400) return t('chat.time.hours', { n: Math.floor(diff / 3600) })
  if (diff < 172800) return t('chat.time.yesterday')
  const d = new Date(ts * 1000)
  return t('chat.time.monthDay', { m: d.getMonth() + 1, d: d.getDate() })
}

/* ---------------- 滚动 ---------------- */
function scrollToBottom() {
  const el = scrollArea.value
  if (!el) return
  el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  showScrollBtn.value = false
}

let userScrolledUp = false
let scrollRaf = null
watch(() => chat.messages, () => {
  // 流式更新时高频触发：用 rAF 合并，仅当用户贴近底部时跟随
  if (userScrolledUp) return
  if (scrollRaf) return
  scrollRaf = requestAnimationFrame(() => {
    scrollRaf = null
    scrollToBottom()
  })
}, { deep: true })

function onScroll() {
  const el = scrollArea.value
  if (!el) return
  const dist = el.scrollHeight - el.scrollTop - el.clientHeight
  userScrolledUp = dist > 120
  showScrollBtn.value = dist > 300 && chat.messages.length > 3
}

function focusInput() {
  nextTick(() => inputBox.value?.focus())
}

/* ---------------- 发送 ---------------- */
// 档位码 → 词条 key（未知档位仍原样回显，保持原行为）
const LEVEL_KEYS = {
  fast_l0: 'chat.level.fast_l0',
  fast_l1: 'chat.level.fast_l1',
  fast_l2: 'chat.level.fast_l2',
  full: 'chat.level.full',
  refuse: 'chat.level.refuse',
}
function levelLabel(lv) {
  return LEVEL_KEYS[lv] ? t(LEVEL_KEYS[lv]) : lv
}

// 依据摘要：取证据 basis 首条（命中租户案例/通用工艺句等）
const evidenceBasis = computed(() => {
  const ev = chat.lastEvidence
  if (!ev || !Array.isArray(ev.basis) || !ev.basis.length) return ''
  if (ev.band === 'zero') return ''
  return ev.basis[0].length > 46 ? ev.basis[0].slice(0, 46) + '…' : ev.basis[0]
})

// 取价来源（细目清单）：本租户合同清单 / 公共清单标准价
const priceSourceLabel = computed(() => {
  const s = chat.lastHits?.price_source
  if (s === 'tenant_case') return t('chat.price.tenantCase')
  if (s === 'tenant') return t('chat.price.tenant')
  if (s === 'public') return t('chat.price.public')
  return t('chat.price.standard')
})
const priceFromTenant = computed(() => chat.lastHits?.price_source === 'tenant')

async function send(text) {
  const msg = (text ?? input.value).trim()
  if (!msg || chat.streaming) return
  input.value = ''
  await chat.sendMessage(msg, tenant.currentId)
  scrollToBottom()
}

function onKeydown(e) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    send()
  }
}

// 切换会话：若正在生成先停止，避免流式状态串到新会话
async function openSession(sid) {
  if (chat.streaming && sid !== chat.activeSid) chat.stop()
  await chat.openSession(sid)
}

// 全局快捷键：Esc 停止生成；"/" 聚焦输入框
function onGlobalKeydown(e) {  const tag = document.activeElement?.tagName
  const typing = tag === 'INPUT' || tag === 'TEXTAREA'
  if (e.key === 'Escape' && chat.streaming) {
    chat.stop()
    e.preventDefault()
  } else if (e.key === '/' && !typing) {
    e.preventDefault()
    focusInput()
  }
}

onMounted(() => {
  autoResize()
  window.addEventListener('keydown', onGlobalKeydown)
  tenant.fetchTenants()
  // 恢复会话；无会话则新建一个
  if (chat.sessions.length) {
    chat.openSession(chat.sessions[0].sid)
  } else {
    chat.newSession()
  }
  scrollToBottom()
  focusInput()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
})
</script>

<template>
  <div class="chat-layout">
    <!-- 会话面板 -->
    <aside class="session-panel" :aria-label="t('chat.panelAria')">
      <button class="btn new-btn" :disabled="chat.streaming" @click="chat.newSession()">
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" />
        </svg>
        {{ t('chat.new') }}
      </button>

      <div class="search-box">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true" class="search-icon">
          <circle cx="11" cy="11" r="7" stroke="currentColor" stroke-width="1.8" />
          <path d="M20 20l-3.5-3.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
        </svg>
        <input
          v-model="searchText"
          class="search-input"
          type="text"
          :placeholder="t('chat.searchPlaceholder')"
          :aria-label="t('chat.searchAria')"
        />
        <button
          v-if="searchText"
          class="search-clear"
          :aria-label="t('chat.clearSearch')"
          @click="searchText = ''"
        >
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
          </svg>
        </button>
      </div>

      <div class="session-list">
        <template v-for="g in GROUP_ORDER" :key="g">
          <div v-if="groups[g]?.length" class="session-group">
            <div class="group-head">
              <span class="group-label">{{ t('chat.grp.' + g) }}</span>
              <span class="group-count mono">{{ groups[g].length }}</span>
            </div>
            <div
              v-for="s in groups[g]"
              :key="s.sid"
              class="session-item"
              :class="{ active: s.sid === chat.activeSid }"
              role="button"
              tabindex="0"
              @click="openSession(s.sid)"
              @keydown.enter="openSession(s.sid)"
            >
              <span class="item-indicator" aria-hidden="true"></span>
              <span class="sess-icon" aria-hidden="true">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none">
                  <path d="M21 12a8 8 0 0 1-8 8H4l2.3-2.9A8 8 0 1 1 21 12z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
                </svg>
              </span>
              <span class="sess-title">{{ s.title }}</span>
              <span class="sess-time mono">{{ relTime(s.updated) }}</span>
              <button
                class="sess-del"
                :aria-label="t('chat.deleteSession', { title: s.title })"
                @click.stop="chat.deleteSession(s.sid)"
              >
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
                </svg>
              </button>
            </div>
          </div>
        </template>

        <!-- 空状态 -->
        <div v-if="!chat.sessions.length" class="session-empty">
          <svg width="30" height="30" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M21 12a8 8 0 0 1-8 8H4l2.3-2.9A8 8 0 1 1 21 12z" stroke="var(--color-muted-foreground)" stroke-width="1.5" stroke-linejoin="round" />
          </svg>
          <p>{{ t('chat.emptySessions') }}</p>
        </div>
        <div v-else-if="!Object.keys(groups).length" class="session-empty">
          <svg width="30" height="30" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <circle cx="11" cy="11" r="7" stroke="var(--color-muted-foreground)" stroke-width="1.5" />
            <path d="M20 20l-3.5-3.5" stroke="var(--color-muted-foreground)" stroke-width="1.5" stroke-linecap="round" />
          </svg>
          <p>{{ t('chat.noMatch', { kw: searchText }) }}</p>
        </div>
      </div>
    </aside>

    <!-- 消息区 -->
    <div class="chat-main">
      <!-- 会话信息条 -->
      <div v-if="chat.messages.length" class="chat-head">
        <div class="chat-head-left">
          <span class="chat-head-title">{{ chat.activeTitle }}</span>
          <span class="badge badge-running mono">{{ t('chat.ragBadge') }}</span>
        </div>
        <div class="chat-head-right">
          <label class="tenant-label" for="tenant-select">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M3 21h18M5 21V7l7-4 7 4v14M9 9h.01M15 9h.01M9 13h.01M15 13h.01M9 17h.01M15 17h.01" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            {{ t('chat.tenant') }}
          </label>
          <select
            id="tenant-select"
            class="tenant-select mono"
            :value="tenant.current?.code ?? tenant.currentId"
            :disabled="chat.streaming"
            @change="tenant.select(tenant.tenants.find(x => (x.code ?? x.id) == $event.target.value))"
          >
            <option
              v-for="tn in tenant.tenants"
              :key="tn.code ?? tn.id"
              :value="tn.code ?? tn.id"
            >{{ tn.name }}（{{ tn.code }}）</option>
            <option v-if="!tenant.tenants.length" value="1">{{ t('chat.defaultTenant') }}</option>
          </select>
        </div>
        <button class="chat-head-clear" :disabled="chat.streaming" @click="chat.clearConversation()">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M4 6h16M9 6V4h6v2m-8 0l1 14h8l1-14" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          {{ t('chat.clearConv') }}
        </button>
      </div>

      <div ref="scrollArea" class="message-area" @scroll="onScroll">
        <transition name="view-fade" mode="out-in">
          <!-- 欢迎屏 -->
          <div v-if="!chat.messages.length" key="welcome" class="welcome">
          <div class="welcome-logo">
            <svg width="38" height="38" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <rect x="3" y="3" width="18" height="18" rx="5" fill="#fff" />
              <path d="M8 8v8M12 8v8M16 8v8" stroke="#1E40AF" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </div>
          <h2 class="welcome-title">{{ t('chat.welcomeTitle') }}</h2>
          <p class="welcome-sub">{{ t('chat.welcomeSub') }}</p>
          <div class="capabilities" :aria-label="t('chat.capAria')">
            <span class="cap">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M12 3v3m0 12v3M3 12h3m12 0h3M5.6 5.6l2.1 2.1m8.6 8.6l2.1 2.1m0-12.8l-2.1 2.1M7.7 16.3l-2.1 2.1" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
              </svg>
              {{ t('chat.cap.diagnose') }}
            </span>
            <span class="cap">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M13 2L4 14h6l-1 8 9-12h-6l1-8z" stroke="currentColor" stroke-width="2" stroke-linejoin="round" />
              </svg>
              {{ t('chat.cap.stream') }}
            </span>
            <span class="cap">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
              </svg>
              {{ t('chat.cap.cost') }}
            </span>
            <span class="cap">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <rect x="4" y="4" width="16" height="16" rx="3" stroke="currentColor" stroke-width="2" />
                <path d="M9 9v6M12 9v6M15 9v6" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
              </svg>
              {{ t('chat.cap.isolation') }}
            </span>
          </div>
          <div class="suggestion-grid">
            <button
              v-for="s in suggestions"
              :key="s"
              class="suggestion"
              @click="send(s)"
            >
              <span class="suggestion-text">{{ s }}</span>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true" class="arrow">
                <path d="M5 12h14M13 6l6 6-6 6" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
            </button>
          </div>
        </div>

        <!-- 消息流 -->
        <div v-else key="messages" class="messages">
          <!-- 回答档位徽标（速答自动升级时提示；依据摘要可核） -->
          <div v-if="chat.lastLevel || evidenceBasis" class="answer-level">
            <span v-if="chat.lastLevel" class="level-chip" :class="'lv-' + chat.lastLevel">{{ levelLabel(chat.lastLevel) }}</span>
            <span v-if="chat.lastUpgraded" class="level-note">{{ t('chat.upgraded') }}</span>
            <span v-if="evidenceBasis" class="level-note evidence-note" :title="chat.lastEvidence?.basis?.join('；')">
              {{ evidenceBasis }}
            </span>
          </div>
          <!-- 云端模型不可用 → 后端已自动降级到本地模型（透明告知，回答仍可用） -->
          <div v-if="chat.lastFallback" class="provider-fallback" role="status">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M12 9v4m0 4h.01M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            <span>{{ t('chat.fallbackNote', { note: chat.lastNote || t('chat.cloudUnavailable') }) }}</span>
          </div>
          <!-- 向量检索通道不可用 → 已自动改用结构化字段 + 文本匹配召回 -->
          <div v-if="chat.lastSearchNote" class="provider-fallback" role="status">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M12 9v4m0 4h.01M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            <span>{{ chat.lastSearchNote }}</span>
          </div>
          <!-- 检索命中提示（可选展开） -->
          <details v-if="chat.lastHits" class="hits-panel">
            <summary>{{ t('chat.hits.summary', {
              general: chat.lastHits.general_hits?.length || 0,
              full: chat.lastHits.full_hits?.length || 0,
              tenant: chat.lastHits.tenant_hits?.length || 0,
              sec: chat.lastHits.search_latency_s,
            }) }}</summary>
            <!-- 细目清单标准价（金额依据） -->
            <div v-if="chat.lastHits.price_standard" class="price-strip">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="1.8" />
                <path d="M12 6v12M9 9c0-1.1 1.3-2 3-2s3 .9 3 2-1.3 2-3 2-3 .9-3 2 1.3 2 3 2 3-.9 3-2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
              </svg>
              <span class="price-label" :class="{ 'price-label-tenant': priceFromTenant }">{{ priceSourceLabel }}</span>
              <span class="price-text">{{ chat.lastHits.price_standard }}</span>
            </div>
            <div class="hits-body">
              <div class="hits-col">
                <div class="hits-col-title">{{ t('chat.hits.colGeneral') }}</div>
                <div v-for="(h, i) in chat.lastHits.general_hits" :key="'g' + i" class="hit-item">
                  <span class="hit-score mono">{{ h.score.toFixed(3) }}</span>
                  <span class="hit-text">{{ h.text.slice(0, 60) }}</span>
                </div>
                <div v-if="!chat.lastHits.general_hits?.length" class="hit-empty">{{ t('chat.hits.none') }}</div>
              </div>
              <div class="hits-col">
                <div class="hits-col-title">{{ t('chat.hits.colFull') }}</div>
                <div v-for="(h, i) in chat.lastHits.full_hits" :key="'f' + i" class="hit-item">
                  <span class="hit-score mono">{{ h.score.toFixed(3) }}</span>
                  <span class="hit-text">{{ h.text.slice(0, 60) }}</span>
                </div>
                <div v-if="!chat.lastHits.full_hits?.length" class="hit-empty">{{ t('chat.hits.notTriggered') }}</div>
              </div>
              <div class="hits-col">
                <div class="hits-col-title">{{ t('chat.hits.colTenant') }}</div>
                <div v-for="(h, i) in chat.lastHits.tenant_hits" :key="'t' + i" class="hit-item">
                  <span class="hit-score mono">{{ h.score.toFixed(3) }}</span>
                  <span class="hit-text">{{ h.text.slice(0, 60) }}</span>
                </div>
                <div v-if="!chat.lastHits.tenant_hits?.length" class="hit-empty">{{ t('chat.hits.noneTenant') }}</div>
              </div>
            </div>
          </details>
          <ChatMessage
            v-for="(m, i) in chat.messages"
            :key="i"
            :message="m"
            :streaming="chat.streaming && i === chat.messages.length - 1"
          />
        </div>
        </transition>

        <!-- 回到底部按钮 -->
        <transition name="fade-pop">
          <button
            v-if="showScrollBtn"
            class="scroll-btn"
            :aria-label="t('chat.scrollBottom')"
            @click="scrollToBottom"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M12 4v14m0 0l-6-6m6 6l6-6" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
          </button>
        </transition>
      </div>

      <!-- 输入区（模式/模型切换集成到发送按钮左侧，参考截图式紧凑布局） -->
      <div class="input-area">
        <div class="composer">
          <textarea
            ref="inputBox"
            v-model="input"
            class="input chat-input"
            rows="1"
            :placeholder="chat.streaming ? t('chat.placeholderStreaming') : t('chat.placeholderIdle')"
            @keydown="onKeydown"
          ></textarea>
          <div class="composer-bar">
            <div class="bar-left">
              <div class="cm-sw" role="tablist" :aria-label="t('chat.modeAria')">
                <button class="cm-opt" :class="{ on: chat.mode === 'fast' }" :disabled="chat.streaming" @click="chat.setMode('fast')" :title="t('chat.mode.fastTitle')">{{ t('chat.mode.fast') }}</button>
                <button class="cm-opt" :class="{ on: chat.mode === 'full' }" :disabled="chat.streaming" @click="chat.setMode('full')" :title="t('chat.mode.fullTitle')">{{ t('chat.mode.full') }}</button>
              </div>
              <div class="cm-sw" role="tablist" :aria-label="t('chat.providerAria')">
                <button class="cm-opt" :class="{ on: chat.provider === 'local' }" :disabled="chat.streaming" @click="chat.setProvider('local')" :title="t('chat.provider.localTitle')">{{ t('chat.provider.local') }}</button>
                <button class="cm-opt" :class="{ on: chat.provider === 'deepseek' }" :disabled="chat.streaming" @click="chat.setProvider('deepseek')" :title="t('chat.provider.cloudTitle')">DeepSeek</button>
              </div>
            </div>
            <div class="bar-right">
              <span class="model-chip mono" :title="chat.provider === 'deepseek' ? t('chat.chip.cloudTitle') : t('chat.chip.localTitle')">
                <span class="model-chip-dot" aria-hidden="true"></span>
                {{ chat.provider === 'deepseek' ? 'DeepSeek' : t('chat.chip.local') }}
              </span>
              <button
                class="send-btn"
                :class="{ 'stop-btn': chat.streaming }"
                :disabled="chat.streaming ? false : !input.trim()"
                :aria-label="chat.streaming ? t('chat.stopAria') : t('chat.sendAria')"
                @click="chat.streaming ? chat.stop() : send()"
              >
                <svg v-if="!chat.streaming" width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <path d="M4 12l16-7-7 16-2-7-7-2z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" fill="currentColor" />
                </svg>
                <svg v-else width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" />
                </svg>
              </button>
            </div>
          </div>
        </div>
        <p class="input-hint muted">{{ t('chat.inputHint') }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.chat-layout {
  display: flex;
  flex: 1;
  min-height: 0;
  background: var(--color-background);

  /* 品牌深蓝渐变 —— **带白字的品牌块**专用（新建按钮 / 会话选中行 / 欢迎图标 / 发送按钮）。
     浅色下 = --color-primary(#1e40af) → #2563eb，与改动前的写死值逐字一致；
     暗色下 --color-primary 会被 theme.css 抬亮成 #3b82f6，白字只剩 3.67:1（正文不达标），
     所以暗色由本文件末尾第 2.1 节把它钉回同一对深蓝（白字 5.1:1）。
     "亮蓝只做强调色、不做带白字的填充色"——这就是两套主题里品牌块的统一口径。 */
  --chat-brand-fill: linear-gradient(135deg, var(--color-primary) 0%, #2563eb 100%);
}

/* ================= 会话面板 ================= */
.session-panel {
  width: 272px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  padding: 16px 12px;
  border-right: 1px solid var(--color-border);
  background: var(--color-card);
  overflow-y: auto;
  /* 滚动条不再本地自写：全站统一走 styles/scrollbar.css 的 #app * 提权层
     （10px 槽 + 4px 悬浮胶囊 + 透明轨道）。这里连 scrollbar-width / scrollbar-color
     也一并去掉——标准属性会压掉 ::-webkit-scrollbar 伪元素写法，
     留着它反而把胶囊打回"系统细灰条"（见 scrollbar.css 文件头第 4 节）。 */
}

/* 会话面板要比消息区亮一档、并有一道 1px 描边，深底上才看得出"左右两个分区"：
   面板 = --color-card(#131c2e)，消息区 = --color-background(#0b1220)，描边 = --color-border。
   （暗色下这三个值由 theme.css 第 1 节提供，本页不需要额外覆盖。） */

/* 新建对话按钮：大气主按钮，hover 高光扫过（sheen），无位移无旋转 */
.new-btn {
  position: relative;
  overflow: hidden;
  width: 100%;
  min-height: 48px;
  padding: 12px 18px;
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0.02em;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 9px;
  border-radius: 13px;
  background: var(--chat-brand-fill);
  color: var(--color-on-primary);
  box-shadow:
    var(--shadow-md),
    inset 0 1px 0 rgba(255, 255, 255, 0.2);   /* 白高光压在品牌色块上（不压在深底文字上），两套主题同值 */
  transition: box-shadow var(--transition-base);
}
/* 高光带：hover 时从左向右扫过 */
.new-btn::after {
  content: '';
  position: absolute;
  top: 0;
  left: -70%;
  width: 45%;
  height: 100%;
  background: linear-gradient(105deg, transparent, rgba(255, 255, 255, 0.32), transparent);
  transform: skewX(-20deg);
  pointer-events: none;
}
.new-btn:hover:not(:disabled)::after {
  animation: btn-sheen 0.7s ease;
}
@keyframes btn-sheen {
  from { left: -70%; }
  to { left: 130%; }
}
.new-btn:hover:not(:disabled) {
  box-shadow:
    var(--shadow-lg),
    inset 0 1px 0 rgba(255, 255, 255, 0.26);
}
.new-btn:active:not(:disabled) {
  box-shadow:
    var(--shadow-sm),
    inset 0 2px 8px rgba(0, 0, 0, 0.16);
}
/* 禁用态：浅色下"品牌色 × 半透明"看不出边界，深色下更是一坨暗块
   ⇒ 统一改成中性面 + 次要字色（暗色由第 2.8 节把 opacity 收回去） */
.new-btn:disabled { opacity: 0.55; cursor: not-allowed; }
.new-btn:disabled::after { display: none; }

/* 搜索框 */
.search-box {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 14px 2px 6px;
  padding: 8px 11px;
  border: 1px solid var(--color-border);
  border-radius: 10px;
  background: var(--color-muted);
  transition: all var(--transition-base);
}
/* 聚焦态刻意"零变化"（用户确认全局统一去蓝框）：边框色 / 背景 / 阴影与未聚焦时逐项相同。
   只去视觉：输入框仍可 Tab 聚焦、仍有插入光标。 */
.search-box:focus-within {
  border-color: var(--color-border);
  background: var(--color-muted);
  box-shadow: none;
}
.search-icon { color: var(--color-muted-foreground); flex-shrink: 0; }
.search-input {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  font-family: var(--font-body);
  font-size: 13px;
  color: var(--color-foreground);
  outline: none;
}
.search-input::placeholder { color: var(--color-muted-foreground); opacity: 0.7; }
.search-clear {
  display: inline-flex;
  border: none;
  background: transparent;
  color: var(--color-muted-foreground);
  cursor: pointer;
  padding: 2px;
  border-radius: 4px;
}
.search-clear:hover { color: var(--color-foreground); }

/* 会话分组 */
.session-list {
  display: flex;
  flex-direction: column;
  gap: 6px;              /* 会话项之间的间距 */
  margin-top: 6px;
}
.session-group { margin-top: 12px; }
.session-group:first-child { margin-top: 0; }
.group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 10px 6px;
}
.group-label {
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: var(--color-muted-foreground);
}
.group-count {
  font-size: 10.5px;
  color: var(--color-muted-foreground);
  background: var(--color-muted);
  padding: 0 6px;
  border-radius: 999px;
  line-height: 16px;
}

/* 会话项：hover 只变背景/指示条，时间与删除按钮绝对定位重叠（布局恒定，杜绝抖动） */
.session-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 34px 9px 12px;   /* 右侧预留时间/删除按钮空间 */
  border-radius: 9px;
  font-size: 13px;
  color: var(--color-muted-foreground);
  cursor: pointer;
  transition: background var(--transition-fast), color var(--transition-fast);
}
.item-indicator {
  position: absolute;
  left: 0;
  top: 50%;
  transform: translateY(-50%) scaleY(0);
  width: 3px;
  height: 60%;
  border-radius: 0 3px 3px 0;
  background: var(--color-secondary);
  opacity: 0;
  transition: transform var(--transition-fast), opacity var(--transition-fast);
}
.session-item:hover { background: var(--color-muted); }
.session-item:hover .item-indicator { opacity: 1; transform: translateY(-50%) scaleY(1); }
.session-item.active {
  background: var(--chat-brand-fill);          /* 选中态 = 品牌深蓝填充，两套主题下都最"跳" */
  color: var(--color-on-primary);
  box-shadow: var(--shadow-sm);
}
.session-item.active .item-indicator {
  background: var(--color-on-primary);
  opacity: 1;
  transform: translateY(-50%) scaleY(1);
}
.sess-icon {
  display: inline-flex;
  flex-shrink: 0;
  opacity: 0.7;
  transition: opacity var(--transition-fast);
}
.session-item:hover .sess-icon { opacity: 1; }
.session-item.active .sess-icon { opacity: 1; }
.sess-title {
  flex: 1;
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  font-weight: 500;
}
/* 时间与删除按钮：同一位置重叠，透明度交叉过渡，不参与布局变化 */
.sess-time,
.sess-del {
  position: absolute;
  right: 9px;
  top: 50%;
  transform: translateY(-50%);
  transition: opacity var(--transition-fast);
}
.sess-time {
  font-size: 10.5px;
  color: var(--color-muted-foreground);
  opacity: 0.75;
  pointer-events: none;
}
.session-item:hover .sess-time { opacity: 0; }
/* 选中行上的时间：白字 72% 压在品牌深蓝(#1e40af)上 ≈ 4.9:1，正文达标 —— 保留淡一档的层次，
   不改成整白（那就是"用透明度压字"的反面：这里是"品牌色上的白"，不是深底上的灰） */
.session-item.active .sess-time { color: rgba(255, 255, 255, 0.72); }
.sess-del {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  opacity: 0;
}
.session-item:hover .sess-del { opacity: 1; }
.session-item:not(.active) .sess-del:hover { background: rgba(220, 38, 38, 0.14); color: var(--color-destructive); }
/* 选中行上的删除按钮 hover 底：白 22% 叠在品牌深蓝上（品牌色块内的悬浮层，与主题无关） */
.session-item.active .sess-del:hover { background: rgba(255, 255, 255, 0.22); }

/* 空状态 */
.session-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 36px 12px;
  text-align: center;
  color: var(--color-muted-foreground);
  font-size: 13px;
}
.session-empty p { margin: 0; line-height: 1.6; }

/* ================= 消息区 ================= */
.chat-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}
.chat-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-md);
  padding: 12px 32px;
  /* 顶栏是一层"半透明玻璃"：浅色 = 白 80%，暗色由第 2.2 节换成卡面色玻璃
     （令牌只给不透明色，玻璃层必须两套主题各给一个值） */
  background: rgba(255, 255, 255, 0.8);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--color-border);
}
.chat-head-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.chat-head-title {
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 420px;
}
.chat-head-clear {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: 1px solid var(--color-border);
  background: var(--color-card);
  color: var(--color-muted-foreground);
  font-size: 12px;
  padding: 5px 10px;
  border-radius: 8px;
  cursor: pointer;
  transition: all var(--transition-fast);
}
.chat-head-clear:hover:not(:disabled) {
  color: var(--color-destructive);
  border-color: var(--color-destructive);
}
.chat-head-clear:disabled { opacity: 0.5; cursor: not-allowed; }

.message-area {
  flex: 1;
  overflow-y: auto;
  padding: 28px 32px;
  scroll-behavior: smooth;
  /* 消息区底色 = 页面底（--color-background），**不再**写"近白→底"的渐变：
     助手气泡本身就是 --color-card，消息区一旦亮到卡面色，气泡顶到上沿就"糊"进去了
     （深色下尤其明显：原来的 #fafcff 起点在深底上是一块刺眼的白）。 */
  background: var(--color-background);
  position: relative;
}
.messages {
  max-width: 860px;
  margin: 0 auto;
}

/* 欢迎屏 / 消息流 切换过渡 */
.view-fade-enter-active { transition: opacity 0.22s ease, transform 0.22s ease; }
.view-fade-leave-active { transition: opacity 0.15s ease; }
.view-fade-enter-from { opacity: 0; transform: translateY(8px); }
.view-fade-leave-to { opacity: 0; }

/* 回到底部按钮 */
.scroll-btn {
  position: sticky;
  float: right;
  bottom: 18px;
  margin-right: 8px;
  width: 38px;
  height: 38px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--color-border);
  border-radius: 50%;
  background: var(--color-card);
  color: var(--color-primary);
  cursor: pointer;
  box-shadow: var(--shadow-md);
  transition: all var(--transition-fast);
}
.scroll-btn:hover {
  border-color: var(--color-secondary);
  box-shadow: var(--shadow-lg);
  background: var(--color-muted);
}
.fade-pop-enter-active, .fade-pop-leave-active { transition: opacity 0.18s ease, transform 0.18s ease; }
.fade-pop-enter-from, .fade-pop-leave-to { opacity: 0; transform: translateY(6px); }

/* ---- 欢迎屏 ---- */
.welcome {
  max-width: 680px;
  margin: 10vh auto 0;
  text-align: center;
}
.welcome-logo {
  display: inline-flex;
  padding: 18px;
  border-radius: 22px;
  background: var(--chat-brand-fill);          /* 品牌深蓝底：里面的白色 Logo 两套主题下都清楚 */
  box-shadow: var(--shadow-lg);
  margin-bottom: 22px;
}
.welcome-title {
  font-family: var(--font-heading);
  font-size: 26px;
  font-weight: 600;
  margin-bottom: 8px;
  color: var(--color-foreground);
}
.welcome-sub {
  font-size: 14px;
  color: var(--color-muted-foreground);
  margin-bottom: 20px;
}
.capabilities {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-bottom: 30px;
}
.cap {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  font-weight: 500;
  color: var(--color-muted-foreground);
  background: var(--color-card);
  border: 1px solid var(--color-border);
  padding: 4px 11px;
  border-radius: 999px;
  transition: all var(--transition-fast);
}
.cap svg { color: var(--color-secondary); transition: transform var(--transition-fast); }
.cap:hover {
  border-color: var(--color-secondary);
  color: var(--color-primary);
  background: var(--color-muted);
}
.cap:hover svg { transform: scale(1.2); }   /* 图标轻微放大 */
.suggestion-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 12px;
  text-align: left;
}
.suggestion {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 15px 16px;
  border: 1px solid var(--color-border);
  border-radius: 12px;
  background: var(--color-card);
  font-size: 14px;
  font-weight: 500;
  color: var(--color-foreground);
  cursor: pointer;
  transition: all var(--transition-base);
  text-align: left;
  box-shadow: var(--shadow-sm);
}
.suggestion:hover {
  border-color: var(--color-secondary);
  box-shadow: var(--shadow-md);
  background: var(--color-muted);
}
.suggestion-text { line-height: 1.45; }
.arrow {
  color: var(--color-muted-foreground);
  flex-shrink: 0;
  transition: transform var(--transition-fast), color var(--transition-fast);
}
.suggestion:hover .arrow {
  color: var(--color-primary);
  transform: translateX(2px);    /* 箭头右移，指向感 */
}

/* ---- 输入区（集成式 composer：输入框 + 底部 切换/发送 一行） ---- */
.input-area {
  flex-shrink: 0;
  padding: 14px 32px 20px;
  background: linear-gradient(transparent, var(--color-background) 35%);
}
.composer {
  max-width: 860px;
  margin: 0 auto;
  border: 1px solid var(--color-border);
  border-radius: 20px;
  padding: 14px 16px 10px;
  background: var(--color-card);
  box-shadow: var(--shadow-sm);
  transition: box-shadow 0.2s ease;
}
/* 聚焦：**视觉完全不变**（用户确认全局统一去蓝框：不要边框变化、不要蓝色光圈、不要外发光）。
   这里连原来那条"极轻微阴影"也去掉 —— 聚焦前/后的 computed 六项逐项相同。
   只去视觉描边，不动键盘可达性（textarea 仍可 Tab 聚焦、插入光标仍在）。 */
.composer:focus-within {
  border-color: var(--color-border);
  box-shadow: var(--shadow-sm);
}
.composer .chat-input {
  width: 100%;
  border: none;
  outline: none;
  background: transparent;
  resize: none;
  font-size: 15px;
  line-height: 1.7;
  padding: 4px 2px;
  max-height: 260px;
  color: var(--color-foreground);
  caret-color: var(--color-primary);
}
.composer .chat-input::placeholder { color: var(--color-muted-foreground); }
/* 底部工具行：左=模式/模型切换，右=模型标签+发送；温和分隔 */
.composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 12px;
  padding-top: 8px;
  border-top: 1px solid var(--color-border);
}
.bar-left { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.bar-right { display: flex; align-items: center; gap: 10px; }
.cm-sw {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  background: var(--color-muted);      /* 槽 */
  border-radius: 999px;
  border: none;
}
.cm-opt {
  border: none;
  border-radius: 999px;
  background: transparent;
  color: var(--color-muted-foreground);
  font-size: 12px;
  font-weight: 600;
  padding: 4px 12px;
  cursor: pointer;
  transition: all 0.15s ease;
}
.cm-opt:hover:not(:disabled) { color: var(--color-primary); }
/* 选中胶囊：浅色 = 槽(浅灰)上浮起一颗白胶囊；深色下卡面色比槽色更暗，会变成"凹陷"，
   所以暗色由第 2.3 节反转（槽压到页面底、胶囊抬到 --color-muted） */
.cm-opt.on { background: var(--color-card); color: var(--color-primary); box-shadow: var(--shadow-sm); }
.cm-opt:disabled { opacity: 0.5; cursor: not-allowed; }

/* 模型徽标（轻量，无边框） */
.model-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: var(--color-muted-foreground);
  background: var(--color-muted);
  border: none;
  padding: 5px 12px;
  border-radius: 999px;
}
.model-chip-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-accent);     /* "在线"语义绿：浅色 #16a34a / 暗色 #22c55e */
}

/* 发送按钮（圆形） */
.send-btn {
  width: 38px;
  height: 38px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 50%;
  background: var(--chat-brand-fill);
  color: var(--color-on-primary);
  cursor: pointer;
  transition: all 0.15s ease;
  box-shadow: var(--shadow-md);
}
.send-btn:hover:not(:disabled) { filter: brightness(1.06); transform: translateY(-1px); }
.send-btn:disabled { opacity: 0.45; cursor: not-allowed; box-shadow: none; }
.send-btn.stop-btn { background: var(--color-destructive); box-shadow: var(--shadow-md); }
.input-hint { text-align: center; font-size: 12px; margin: 8px 0 0; }
@media (max-width: 700px) {
  .bar-left { flex-direction: column; align-items: flex-start; }
}
.input-hint {
  max-width: 860px;
  margin: 10px auto 0;
  font-size: 12px;
  text-align: center;
}

@media (max-width: 900px) {
  .session-panel { display: none; }
  .message-area { padding: 20px 16px; }
  .input-area { padding: 12px 16px 18px; }
}

/* ---- 租户选择器 ---- */
.chat-head-right {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
  margin-right: var(--space-md);
}
.tenant-label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: var(--color-muted-foreground);
}
.tenant-select {
  padding: 5px 10px;
  border: 1px solid var(--color-border);
  border-radius: 8px;
  background: var(--color-card);
  color: var(--color-foreground);
  font-size: 12px;
  cursor: pointer;
  transition: all var(--transition-fast);
}
/* 聚焦态刻意"零变化"（用户确认全局统一去蓝框）：边框色 / 阴影与未聚焦时逐项相同 */
.tenant-select:focus {
  border-color: var(--color-border);
  outline: none;
  box-shadow: none;
}
.tenant-select:disabled { opacity: 0.5; cursor: not-allowed; }

/* ---- 回答档位徽标 ---- */
.answer-level {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  margin: 0 auto 12px;
  max-width: 860px;
}
.level-chip {
  display: inline-flex;
  align-items: center;
  font-size: 11px;
  font-weight: 600;
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--color-border);
  background: var(--color-muted);
  color: var(--color-muted-foreground);
}
/* 档位徽标：语义色（绿=速答直接用 / 蓝=速答升级 / 紫=完整档），浅色是"浅底深字"，
   暗色由第 2.5 节反过来（深底浅字） */
.level-chip.lv-fast_l0, .level-chip.lv-fast_l1 {
  color: #15803d;
  border-color: #bbf7d0;
  background: #f0fdf4;
}
.level-chip.lv-fast_l2 {
  color: var(--color-primary);
  border-color: var(--color-secondary);
  background: var(--color-muted);
}
.level-chip.lv-full {
  color: #7c3aed;
  border-color: #e9d5ff;
  background: #faf5ff;
}
.level-note {
  font-size: 12px;
  color: var(--color-muted-foreground);
}
.evidence-note {
  color: #15803d;
  max-width: 460px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
/* 云端不可用 → 自动降级本地模型提示（琥珀色警示条；暗色见第 2.6 节） */
.provider-fallback {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 4px 0 8px;
  padding: 7px 11px;
  border: 1px solid #FDE68A;
  background: #FFFBEB;
  border-radius: 8px;
  color: #92400E;
  font-size: 12px;
  line-height: 1.5;
}
.provider-fallback svg { flex: 0 0 auto; color: #B45309; }
/* ---- 检索命中面板 ---- */
.hits-panel {
  margin: 0 auto 18px;
  max-width: 860px;
  border: 1px solid var(--color-border);
  border-radius: 10px;
  background: var(--color-card);
  overflow: hidden;
}
.hits-panel summary {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 14px;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-primary);
  cursor: pointer;
  transition: background var(--transition-fast);
  user-select: none;
}
.hits-panel summary:hover { background: var(--color-muted); }

/* 细目标准价条（浅色 = 绿色淡染渐变；暗色见第 2.7 节） */
.price-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 14px;
  background: linear-gradient(90deg, #f0fdf4, #f8fafc);
  border-bottom: 1px solid var(--color-border);
  font-size: 12px;
}
.price-strip svg { color: var(--color-accent); flex-shrink: 0; }
.price-label {
  flex-shrink: 0;
  font-weight: 700;
  color: var(--color-accent);
  font-size: 11px;
  letter-spacing: 0.05em;
}
/* 取价来源为本租户合同清单时用主色强调（区别于公共标准价） */
.price-label-tenant { color: var(--color-primary); }
.price-text { color: var(--color-foreground); line-height: 1.5; }
.hits-panel summary::before {
  content: '';
  width: 0;
  height: 0;
  border-left: 5px solid currentColor;
  border-top: 4px solid transparent;
  border-bottom: 4px solid transparent;
  transition: transform var(--transition-fast);
}
.hits-panel[open] summary::before { transform: rotate(90deg); }
.hits-body {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 1px;
  background: var(--color-border);
  border-top: 1px solid var(--color-border);
}
.hits-col { background: var(--color-card); padding: 10px 14px; min-width: 0; }
.hits-col-title {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.05em;
  color: var(--color-muted-foreground);
  margin-bottom: 6px;
}
.hit-item {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 12px;
  padding: 3px 0;
}
.hit-score {
  flex-shrink: 0;
  font-size: 11px;
  color: var(--color-secondary);
}
.hit-text {
  color: var(--color-muted-foreground);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hit-empty { font-size: 12px; color: var(--color-muted-foreground); font-style: italic; }

@media (max-width: 900px) {
  .hits-body { grid-template-columns: 1fr; }
  .tenant-label { display: none; }
}

/* ============================================================
   暗色主题覆盖（写在本页自己的 scoped 样式块里，**不改 styles/theme.css**）
   ------------------------------------------------------------
   上面第 1 节已把写死的浅色全部换成设计令牌，而令牌在
   :root[data-theme='dark'] 下会自动换成暗色值（styles/theme.css 第 1 节），
   所以绝大多数元素**不需要**在这里再写一遍：卡面 / 页面底 / 描边 / 次要面 /
   正文与次要文字 / 焦点环 / 阴影 全部由令牌负责。
   这里只补令牌表达不了的三类：
     ① 带白字的品牌色块 —— 暗色主色抬亮成 #3b82f6/#60a5fa 后白字只剩 3.7:1 / 2.5:1，
        正文不达标 ⇒ 钉回品牌深蓝（白字 5.1:1）；
     ② 半透明玻璃层（.chat-head）与渐变高光（.price-strip）—— 浅色那份是写死的白，
        暗色必须另给一个值；
     ③ 语义色徽标（绿/紫/琥珀）—— 浅色用的是"浅底深字"，深底上必须反过来。
   取值口径：**一律从 tokens.css / theme.css 里逐字取材**（#1e40af/#2563eb 是浅色主题
   的品牌蓝原值；#7ee2a8 / rgba(22,101,52,.34) / rgba(74,222,128,.32) 取自 theme.css 的
   --hud-ok-ink / --hud-ok-bg / --hud-ok-border；#f0b45e / rgba(240,180,94,.16/.34) 取自
   --hud-warn / --hud-warnchip-bg / --hud-warnchip-border；rgba(19,28,46,.86) 取自 theme.css
   第 6 节的顶栏玻璃），**不新造一套配色**。
   权重：`:root[data-theme='dark'] xxx` 比原规则多一层属性选择器（scoped 把 [data-v-*] 加在
   最后一个复合选择器上，属性选择器仍然生效），所以不需要 !important。
   ---- */

/* 2.1 带白字的品牌块：钉回品牌深蓝（= 浅色主题那对蓝，白字 5.1:1）；
     亮蓝 --color-primary/#3b82f6 在暗色下只做强调色（描边、图标、链接、命中分），
     不做"白字填充色" */
:root[data-theme='dark'] .chat-layout {
  --chat-brand-fill: linear-gradient(135deg, #1e40af 0%, #2563eb 100%);
}

/* 2.2 顶栏玻璃层：浅色写死 rgba(255,255,255,.8)，深底上换成卡面色玻璃 */
:root[data-theme='dark'] .chat-head {
  background: rgba(19, 28, 46, 0.86);
}

/* 2.3 分段控件（速答/完整、本地/DeepSeek）：浅色是"浅灰槽 + 白色选中胶囊"；
     深色下 --color-card 比槽色 --color-muted 更暗，白胶囊会变成"凹陷"
     ⇒ 把槽压到页面底、选中胶囊抬到 --color-muted，字色用亮一档的 --color-secondary（6.1:1） */
:root[data-theme='dark'] .cm-sw { background: var(--color-background); }
:root[data-theme='dark'] .cm-opt.on {
  background: var(--color-muted);
  color: var(--color-secondary);
  box-shadow: var(--shadow-sm);
}

/* 2.4 RAG 徽标（base.css 的 .badge-running 是全局规则，这里只作用于本页）：
     --color-primary(#3b82f6) 压在 --color-muted 上只有 4.2:1，亮一档到 --color-secondary 得 6.1:1 */
:root[data-theme='dark'] .badge-running { color: var(--color-secondary); }

/* 2.5 档位徽标 / 依据摘要：浅色"浅底深字"→ 深色"深底浅字"（绿取自 theme.css 的 --hud-ok-*） */
:root[data-theme='dark'] .level-chip.lv-fast_l0,
:root[data-theme='dark'] .level-chip.lv-fast_l1 {
  color: #7ee2a8;
  border-color: rgba(74, 222, 128, 0.32);
  background: rgba(22, 101, 52, 0.34);
}
:root[data-theme='dark'] .level-chip.lv-fast_l2 {
  color: var(--color-secondary);
  border-color: var(--color-secondary);
  background: rgba(120, 170, 255, 0.18);
}
/* "完整档"是紫色语义（浅色 #7c3aed = violet-600）⇒ 深色用同色族的 violet-400 #a78bfa，
     不借用主色，避免与 lv-fast_l2 撞色 */
:root[data-theme='dark'] .level-chip.lv-full {
  color: #a78bfa;
  border-color: rgba(167, 139, 250, 0.34);
  background: rgba(124, 58, 237, 0.18);
}
:root[data-theme='dark'] .evidence-note { color: #7ee2a8; }

/* 2.6 云端降级提示（琥珀警示条）：浅色 #FFFBEB/#92400E 在深底上是一块刺眼的白
     ⇒ 换成 theme.css 的深色警示底/描边/字色 */
:root[data-theme='dark'] .provider-fallback {
  border-color: rgba(240, 180, 94, 0.34);
  background: rgba(240, 180, 94, 0.16);
  color: #f0b45e;
}
:root[data-theme='dark'] .provider-fallback svg { color: #f0b45e; }

/* 2.7 细目标准价条：浅色绿色淡染 → 深色用 --hud-ok-bg 的深色口径（绿染 → 卡面色收尾） */
:root[data-theme='dark'] .price-strip {
  background: linear-gradient(90deg, rgba(22, 101, 52, 0.34), var(--color-muted));
}

/* 2.8 禁用态：深底上"品牌色 × 半透明"是一坨看不清的暗块 ⇒ 中性面 + 次要字色，
     边界清楚（浅色主题维持原来的"淡化"观感，不受影响） */
:root[data-theme='dark'] .new-btn:disabled,
:root[data-theme='dark'] .send-btn:disabled {
  background: var(--color-muted);
  color: var(--color-muted-foreground);
  opacity: 1;
  box-shadow: none;
}
:root[data-theme='dark'] .chat-head-clear:disabled,
:root[data-theme='dark'] .cm-opt:disabled,
:root[data-theme='dark'] .tenant-select:disabled {
  opacity: 0.62;
}
</style>
