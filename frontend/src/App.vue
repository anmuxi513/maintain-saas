<script setup>
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useChatStore } from './stores/chat'
import { useTenantStore } from './stores/tenant'
import GlobeView from './views/GlobeView.vue'
// 外壳多语言（导航/顶栏/页脚/品牌）：词条独立成文件，locale 与 /globe 浮层共用同一个单例
import { locale, locales, setLocale, shellDir, shellT } from './i18n/shell'
// 业务页面词条聚合表：这里 import 一次（副作用）保证三语 key 对齐检查与 dev 句柄 __i18nBiz 一定就位；
// 各业务页 import 的是同一个 ESM 单例，不会重复注册。
import './i18n/business'

const route = useRoute()
const router = useRouter()

/**
 * 顶栏「养护大屏」入口（第七轮新增）。
 *
 * 用户原话："后台也要加一个跳转大屏的按钮，点击跳转大屏"。
 * 跳转目标是大屏的**唯一干净地址** `/#/screen`（第七轮起两个大屏合并成一个，
 * 不再有 `?tenant=` 之类的 query；租户由后台切换决定，现阶段统一展示卡塔尔那套数据）。
 */
const goScreen = () => router.push('/screen')
const chat = useChatStore()
const tenant = useTenantStore()

// 全屏布局标记：走独立全屏布局，隐藏后台侧边栏/顶栏（/globe 为全屏页）
// 三维大屏（/globe）由 App.vue 常驻挂载（见 styles 里 .globe-host），并走全屏布局
const isGlobe = computed(() => route.meta.fullscreen === true)

/**
 * 左侧导航：文案走词条 key（`nameKey` / `descKey`），**不写死中文**。
 * 路由与图标保持不变（本次只做多语言，不动任何业务逻辑）。
 */
const NAV_ITEMS = [
  { nameKey: 'nav.chat', descKey: 'nav.chat.desc', to: '/chat', icon: 'chat' },
  { nameKey: 'nav.tenants', descKey: 'nav.tenants.desc', to: '/knowledge', icon: 'library' },
  { nameKey: 'nav.vector', descKey: 'nav.vector.desc', to: '/vector-kb', icon: 'database' },
  { nameKey: 'nav.planning', descKey: 'nav.planning.desc', to: '/planning', icon: 'plan' },
  { nameKey: 'nav.pricing', descKey: 'nav.pricing.desc', to: '/price-list', icon: 'price' },
  { nameKey: 'nav.patrol', descKey: 'nav.patrol.desc', to: '/patrol', icon: 'patrol' },
  { nameKey: 'nav.maintenance', descKey: 'nav.maintenance.desc', to: '/maintenance', icon: 'plan' },
  { nameKey: 'nav.facility', descKey: 'nav.facility.desc', to: '/facility', icon: 'patrol' },
  { nameKey: 'nav.cause', descKey: 'nav.cause.desc', to: '/cause', icon: 'patrol' },
  { nameKey: 'nav.coder', descKey: 'nav.coder.desc', to: '/coder', icon: 'code' },
]

// 导航项（文案已按当前语言解析；模板里直接渲染 item.name / item.desc）
const navItems = computed(() =>
  NAV_ITEMS.map((item) => ({...item, name: shellT(item.nameKey), desc: shellT(item.descKey)}))
)

const pageTitle = computed(() => {
  const hit = NAV_ITEMS.find((n) => route.path.startsWith(n.to))

  return hit ? shellT(hit.nameKey) : shellT('title.default')
})

/** 顶栏副标题：优先用该路由的固定词条；会话标题属于用户数据，保持原值不翻译 */
const topbarSub = computed(() => {
  const path = route.path

  if (path.startsWith('/chat')) {
    return chat.activeSid ? chat.activeTitle : shellT('sub.chat.new')
  }

  if (path.startsWith('/knowledge')) return shellT('sub.tenants')
  if (path.startsWith('/vector-kb')) return shellT('sub.vector')
  if (path.startsWith('/planning')) return shellT('sub.planning')
  if (path.startsWith('/price-list')) return shellT('sub.pricing')
  if (path.startsWith('/patrol/map')) return shellT('sub.patrol.map')
  if (path.startsWith('/patrol/ask')) return shellT('sub.patrol.ask')
  if (path.startsWith('/patrol')) return shellT('sub.patrol')
  if (path.startsWith('/maintenance')) return shellT('sub.maintenance')
  if (path.startsWith('/facility')) return shellT('sub.facility')
  if (path.startsWith('/coder')) return shellT('sub.coder')

  const hit = NAV_ITEMS.find((n) => path.startsWith(n.to))

  return hit ? shellT(hit.descKey) : ''
})

/** 语言切换（与 /globe 浮层同一个 locale 单例：这里切，浮层也变） */
const pickLang = (item) => setLocale(item.key)

onMounted(() => {
  tenant.fetchTenants()
})

// dev 专用自检句柄（生产构建会被摇掉）：外壳多语言的验收脚本直接读它，
// 避免 Vite 的 `?t=` 模块实例差异导致读到另一份 locale。
if (import.meta.env.DEV && typeof window !== 'undefined') {
  window.__shellI18n = {
    locale,
    dir: shellDir,
    langSwitch: () => locales.map((l) => l.key),
    shellT,
    navKeys: NAV_ITEMS.map((i) => ({nameKey: i.nameKey, descKey: i.descKey, to: i.to})),
    setLocale,
  }
}
</script>

<template>
  <!-- dir 只挂在外壳根节点上（不动 documentElement）：阿语下侧边栏/顶栏按 RTL 镜像，
       业务页面内部文案本次不在范围内，但布局容器仍然正常 -->
  <div class="app-shell" :dir="shellDir" :data-locale="locale" data-role="app-shell">
    <!-- 三维大屏：常驻挂载（WebGL 引擎全局只初始化一次，卸载会丢上下文），
         非大屏路由时 v-show 隐藏并由组件内部暂停渲染循环 -->
    <div class="globe-host" v-show="isGlobe">
      <GlobeView :active="isGlobe" />
    </div>

    <!-- 深色侧边栏 -->
    <aside class="sidebar" v-show="!isGlobe">
      <div class="brand">
        <div class="brand-logo">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <rect x="3" y="3" width="18" height="18" rx="5" fill="#fff" />
            <path d="M8 8v8M12 8v8M16 8v8" stroke="#1E40AF" stroke-width="1.8" stroke-linecap="round" />
          </svg>
        </div>
        <div class="brand-text">
          <div class="brand-name" data-role="shell-brand-name">{{ shellT('brand.name') }}</div>
          <div class="brand-sub" data-role="shell-brand-sub">{{ shellT('brand.sub') }}</div>
        </div>
      </div>

      <nav class="nav" :aria-label="shellT('nav.aria')">
        <router-link
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="nav-link"
          active-class="nav-link-active"
        >
          <span class="nav-icon" aria-hidden="true">
            <!-- chat 图标 -->
            <svg v-if="item.icon === 'chat'" width="18" height="18" viewBox="0 0 24 24" fill="none">
              <path d="M21 12a8 8 0 0 1-8 8H4l2.3-2.9A8 8 0 1 1 21 12z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
            </svg>
            <!-- library 图标 -->
            <svg v-else-if="item.icon === 'library'" width="18" height="18" viewBox="0 0 24 24" fill="none">
              <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20M4 19.5A2.5 2.5 0 0 0 6.5 22H20V2H6.5A2.5 2.5 0 0 0 4 4.5v15z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
            </svg>
            <!-- database 图标 -->
            <svg v-else-if="item.icon === 'database'" width="18" height="18" viewBox="0 0 24 24" fill="none">
              <ellipse cx="12" cy="5" rx="8" ry="3" stroke="currentColor" stroke-width="1.8" />
              <path d="M4 5v14c0 1.66 3.58 3 8 3s8-1.34 8-3V5" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
              <path d="M4 12c0 1.66 3.58 3 8 3s8-1.34 8-3" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
            </svg>
            <!-- plan 图标 -->
            <svg v-else-if="item.icon === 'plan'" width="18" height="18" viewBox="0 0 24 24" fill="none">
              <rect x="3" y="4" width="18" height="17" rx="2" stroke="currentColor" stroke-width="1.8" />
              <path d="M3 9h18M8 4v5M16 4v5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
              <path d="M8 14h.01M12 14h.01M16 14h.01M8 17h.01M12 17h.01M16 17h.01" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
            </svg>
            <!-- patrol 图标（巡查数据：路线 + 定位点） -->
            <svg v-else-if="item.icon === 'patrol'" width="18" height="18" viewBox="0 0 24 24" fill="none">
              <path d="M3 7.5c3.5-3 7-3 9 0s5.5 3 9 0M3 16.5c3.5-3 7-3 9 0s5.5 3 9 0" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
              <circle cx="12" cy="12" r="2.4" stroke="currentColor" stroke-width="1.8" />
            </svg>
            <!-- code 图标 -->
            <svg v-else-if="item.icon === 'code'" width="18" height="18" viewBox="0 0 24 24" fill="none">
              <path d="M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 4l-3 16" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
            </svg>
            <!-- price 图标 -->
            <svg v-else width="18" height="18" viewBox="0 0 24 24" fill="none">
              <circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.8" />
              <path d="M12 7v10M9.5 9.5c0-1.2 1.1-2 2.5-2s2.5.8 2.5 2-1.1 2-2.5 2-2.5.8-2.5 2 1.1 2 2.5 2 2.5-.8 2.5-2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </span>
          <span class="nav-text">
            <span class="nav-name" data-role="shell-nav-name">{{ item.name }}</span>
            <span class="nav-desc" data-role="shell-nav-desc">{{ item.desc }}</span>
          </span>
        </router-link>
      </nav>

      <div class="sidebar-foot">
        <span class="status-dot ok" aria-hidden="true"></span>
        <span class="foot-text" data-role="shell-foot-status">{{ shellT('foot.status') }}</span>
        <span class="foot-ver mono">v0.3</span>
      </div>
    </aside>

    <!-- 主区域 -->
    <div class="main-area" v-show="!isGlobe">
      <header class="topbar">
        <div class="topbar-left">
          <h1 class="topbar-title" data-role="shell-topbar-title">{{ pageTitle }}</h1>
          <span v-if="topbarSub" class="topbar-sub" data-role="shell-topbar-sub">{{ topbarSub }}</span>
        </div>
        <div class="topbar-right">
          <!-- 养护大屏入口（第七轮）：跳到唯一的大屏路由 /#/screen（不再带 tenant 参数）。
               形制与左侧语言切换同一套（同高、同圆角、同描边），只是它是一个"动作按钮"。 -->
          <button
            type="button"
            class="shell-screen-btn"
            data-role="shell-screen-entry"
            :title="shellT('screen.enterTitle')"
            @click="goScreen"
          >
            <span class="shell-screen-icon" aria-hidden="true">🖥</span>{{ shellT('screen.enter') }}
          </button>

          <!-- 语言切换：与 /globe 浮层共享同一个 locale（切这里，大屏浮层也变；反之亦然） -->
          <span class="shell-lang" role="group" :aria-label="shellT('lang.aria')" data-role="shell-lang-switch">
            <button
              v-for="item in locales"
              :key="item.key"
              type="button"
              class="shell-lang-btn"
              :class="{ 'is-active': locale === item.key }"
              :title="shellT('lang.switchTo', { name: item.name })"
              :data-locale="item.key"
              @click="pickLang(item)"
            >
              {{ item.label }}
            </button>
          </span>

          <span class="badge badge-tech mono">
            <span class="badge-dot" aria-hidden="true"></span>
            qwen3.5 · bge-m3
          </span>
        </div>
      </header>

      <main class="content">
        <!-- 大屏路由不在这里渲染（见 router 里 /globe 的占位组件） -->
        <router-view v-if="!isGlobe" />
      </main>
    </div>
  </div>
</template>

<style scoped>
.app-shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
  background: var(--color-background);
}

/* 三维大屏容器：固定铺满视口，盖住后台壳层 */
.globe-host {
  position: fixed;
  inset: 0;
  z-index: 10;
  background: #05080f;
}

/* ---- 深色侧边栏 ---- */
.sidebar {
  width: 240px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: linear-gradient(180deg, #10204f 0%, #14295f 60%, #1a3478 100%);
  color: #fff;
}
.brand {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 22px 20px 18px;
}
.brand-logo {
  width: 38px;
  height: 38px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.12);
  backdrop-filter: blur(4px);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.14);
}
.brand-name {
  font-family: var(--font-heading);
  font-weight: 700;
  font-size: 16px;
  letter-spacing: 0.01em;
  line-height: 1.25;
}
.brand-sub {
  font-size: 10.5px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: rgba(255, 255, 255, 0.55);
  margin-top: 1px;
}

.nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px;
  margin-top: 4px;
}
.nav-link {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  color: rgba(255, 255, 255, 0.68);
  transition: all var(--transition-fast);
  cursor: pointer;
}
.nav-link:hover {
  color: #fff;
  background: rgba(255, 255, 255, 0.08);
  text-decoration: none;
}
.nav-link-active {
  color: #fff;
  background: rgba(255, 255, 255, 0.14);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.12);
}
.nav-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 22px;
}
.nav-text { display: flex; flex-direction: column; gap: 1px; }
.nav-name { font-size: 14px; font-weight: 600; line-height: 1.3; }
.nav-desc { font-size: 11px; color: rgba(255, 255, 255, 0.45); }

.sidebar-foot {
  margin-top: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 16px 20px;
  border-top: 1px solid rgba(255, 255, 255, 0.1);
  font-size: 12px;
  color: rgba(255, 255, 255, 0.7);
}
.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.status-dot.ok { background: #4ade80; box-shadow: 0 0 0 3px rgba(74, 222, 128, 0.2); }
.foot-text { flex: 1; }
.foot-ver { font-size: 11px; color: rgba(255, 255, 255, 0.4); }

/* ---- 主区域 ---- */
.main-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
}
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 60px;
  flex-shrink: 0;
  padding: 0 var(--space-xl);
  background: rgba(255, 255, 255, 0.86);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--color-border);
}
.topbar-left {
  display: flex;
  align-items: baseline;
  gap: 12px;
  min-width: 0;
}
.topbar-title {
  font-family: var(--font-heading);
  font-size: 16px;
  font-weight: 600;
  margin: 0;
  white-space: nowrap;
}
.topbar-sub {
  font-size: 13px;
  color: var(--color-muted-foreground);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 320px;
}
.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

/* ---- 「养护大屏」入口按钮（第七轮）：与语言切换同高同圆角，语义是动作故加主色描边 ---- */
.shell-screen-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 9px;
  border: 1px solid var(--color-border);
  background: var(--color-card);
  color: var(--color-card-foreground);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
  cursor: pointer;
  transition: border-color var(--transition-fast), background var(--transition-fast), color var(--transition-fast);
}

.shell-screen-btn:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: var(--color-muted);
}

.shell-screen-icon {
  font-size: 12px;
  line-height: 1;
}

/* ---- 外壳语言切换（与 /globe 浮层的 .hud-lang 同一套视觉语言）---- */
.shell-lang {
  display: inline-flex;
  padding: 2px;
  gap: 2px;
  border-radius: 9px;
  border: 1px solid var(--color-border);
  background: var(--color-muted);
}
.shell-lang-btn {
  min-width: 30px;
  padding: 3px 7px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--color-muted-foreground);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
  cursor: pointer;
  transition: background var(--transition-fast), color var(--transition-fast);
}
.shell-lang-btn:hover { color: var(--color-foreground); }
.shell-lang-btn.is-active {
  background: linear-gradient(135deg, #1e40af, #3b82f6);
  color: #fff;
}
.badge-tech {
  background: var(--color-muted);
  color: var(--color-primary);
  gap: 6px;
  border: 1px solid var(--color-border);
}
.badge-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #16a34a;
}
.content {
  flex: 1;
  display: flex;
  min-height: 0;
  overflow: hidden;
}

@media (max-width: 768px) {
  .sidebar { width: 68px; }
  .brand-text, .nav-text, .foot-text, .foot-ver { display: none; }
  .brand { justify-content: center; padding: 18px 0; }
  .nav-link { justify-content: center; padding: 10px; }
  .topbar { padding: 0 var(--space-md); }
  .topbar-sub { display: none; }
}
</style>
