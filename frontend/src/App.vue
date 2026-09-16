<script setup>
import { computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useChatStore } from './stores/chat'
import { useTenantStore } from './stores/tenant'

const route = useRoute()
const chat = useChatStore()
const tenant = useTenantStore()

const navItems = [
  { name: '病害问答', to: '/chat', icon: 'chat', desc: '养护建议 · 造价参考' },
  { name: '租户管理', to: '/knowledge', icon: 'library', desc: '租户增删改查 · 台账导入' },
  { name: '向量知识库', to: '/vector-kb', icon: 'database', desc: '全库数据浏览' },
  { name: '养护规划', to: '/planning', icon: 'plan', desc: '需求分析 · 项目库' },
  { name: '细目清单', to: '/price-list', icon: 'price', desc: '标准单价浏览' },
  { name: '巡查数据', to: '/patrol', icon: 'patrol', desc: '巡查看板 · 热区地图 · 病害问诊' },
  { name: '成因分析', to: '/cause', icon: 'patrol', desc: '病害成因假设 · 排除项 · 验证建议' },
  { name: '代码生成', to: '/coder', icon: 'code', desc: '对话生成网页 · 读取数据' },
]

const pageTitle = computed(() => {
  const hit = navItems.find((n) => route.path.startsWith(n.to))
  return hit ? hit.name : '养护管理平台'
})

const topbarSub = computed(() => {
  if (route.path.startsWith('/chat')) {
    return chat.activeSid ? chat.activeTitle : '开始新的对话'
  }
  if (route.path.startsWith('/knowledge')) return '租户管理 · 增删改查与台账导入'
  if (route.path.startsWith('/vector-kb')) return '向量知识库 · 全库数据'
  if (route.path.startsWith('/planning')) return '养护规划 · 需求分析到项目库'
  if (route.path.startsWith('/price-list')) return '细目清单 · 标准单价'
  if (route.path.startsWith('/patrol/map')) return '巡查数据 · 热区地图'
  if (route.path.startsWith('/patrol/ask')) return '巡查数据 · 病害问诊'
  if (route.path.startsWith('/patrol')) return '巡查数据 · 巡查看板'
  if (route.path.startsWith('/coder')) return '代码生成 · 对话生成网页'
  const hit = navItems.find((n) => route.path.startsWith(n.to))
  return hit ? hit.desc : ''
})

onMounted(() => {
  tenant.fetchTenants()
})
</script>

<template>
  <div class="app-shell">
    <!-- 深色侧边栏 -->
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-logo">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <rect x="3" y="3" width="18" height="18" rx="5" fill="#fff" />
            <path d="M8 8v8M12 8v8M16 8v8" stroke="#1E40AF" stroke-width="1.8" stroke-linecap="round" />
          </svg>
        </div>
        <div class="brand-text">
          <div class="brand-name">养护管理</div>
          <div class="brand-sub">Maintain SaaS</div>
        </div>
      </div>

      <nav class="nav" aria-label="主导航">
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
            <span class="nav-name">{{ item.name }}</span>
            <span class="nav-desc">{{ item.desc }}</span>
          </span>
        </router-link>
      </nav>

      <div class="sidebar-foot">
        <span class="status-dot ok" aria-hidden="true"></span>
        <span class="foot-text">本地大模型已连接</span>
        <span class="foot-ver mono">v0.3</span>
      </div>
    </aside>

    <!-- 主区域 -->
    <div class="main-area">
      <header class="topbar">
        <div class="topbar-left">
          <h1 class="topbar-title">{{ pageTitle }}</h1>
          <span v-if="topbarSub" class="topbar-sub">{{ topbarSub }}</span>
        </div>
        <div class="topbar-right">
          <span class="badge badge-tech mono">
            <span class="badge-dot" aria-hidden="true"></span>
            qwen3.5 · bge-m3
          </span>
        </div>
      </header>

      <main class="content">
        <router-view />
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
