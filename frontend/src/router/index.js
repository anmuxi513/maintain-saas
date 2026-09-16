import { createRouter, createWebHashHistory } from 'vue-router'

// 使用 hash 模式：构建产物可被任意静态服务器直接托管
const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', redirect: '/chat' },
    {
      path: '/chat',
      name: 'chat',
      component: () => import('../views/ChatView.vue'),
    },
    {
      path: '/knowledge',
      name: 'knowledge',
      component: () => import('../views/KnowledgeView.vue'),
    },
    {
      path: '/vector-kb',
      name: 'vector-kb',
      component: () => import('../views/VectorKBView.vue'),
    },
    {
      path: '/planning',
      name: 'planning',
      component: () => import('../views/PlanningView.vue'),
    },
    {
      path: '/price-list',
      name: 'price-list',
      component: () => import('../views/PriceListView.vue'),
    },
    {
      path: '/coder',
      name: 'coder',
      component: () => import('../views/CoderView.vue'),
    },
    {
      path: '/cause',
      name: 'cause',
      component: () => import('../views/CauseView.vue'),
    },
    // ---- 巡查数据模块（BVR 巡查数据）----
    {
      path: '/patrol',
      name: 'patrol',
      component: () => import('../views/PatrolView.vue'),
    },
    {
      path: '/patrol/map',
      name: 'patrol-map',
      component: () => import('../views/PatrolMapView.vue'),
    },
    {
      path: '/patrol/ask',
      name: 'patrol-ask',
      component: () => import('../views/PatrolAskView.vue'),
    },
    { path: '/:pathMatch(.*)*', redirect: '/chat' },
  ],
})

export default router
