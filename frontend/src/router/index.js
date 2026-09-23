import { createRouter, createWebHashHistory } from 'vue-router'

// 使用 hash 模式：构建产物可被任意静态服务器直接托管
const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    /**
     * ★ 第七轮：**只保留一个养护大屏**，地址是干净的单路由 `/#/screen`（不带任何 query 参数）。
     *
     * 背景（用户原话）："当前有两个大屏，我现在需要只留卡塔尔这个大屏，以后其他租户大屏也用这个；
     * 把大屏路由地址做成简单的一个路由访问，不要带参路由传参了；通过后台切换租户来修改大屏
     * 访问的租户数据就可以了。"
     *
     * 具体口径：
     *   · 大屏 = 卡塔尔演示大屏（原 `/qatar`）。原主屏 `/globe`（hneg 那套）**不再作为独立大屏**，
     *     它与旧地址 `/qatar` 一起**重定向到 `/screen`**，老书签/老脚本不至于 404；
     *   · 租户**不再从 URL 读**（原来是 `/#/qatar?tenant=qa-demo`）。租户由后台切换
     *     （`switchTenant()` 会写 localStorage），大屏进入时按当前租户取数；
     *   · 现阶段（用户明确说"其余租户的数据后面再说"）：**所有租户都先展示卡塔尔那套数据**，
     *     实现见 `views/GlobeView.vue` 的 `bootQatarDemo()`（暂时强制切到 qa-demo）。
     */
    {
      path: '/screen',
      name: 'screen',
      // 大屏本体由 App.vue 常驻挂载（WebGL 引擎全局只能初始化一次，
      // 卸载再挂载会拿到失效的 canvas），这里只占位路由，避免被 router-view 二次渲染。
      component: { render: () => null },
      // fullscreen: 走独立全屏布局，不套后台的侧边栏/顶栏（见 App.vue）
      meta: { fullscreen: true, title: '养护决策大屏' },
    },
    { path: '/', redirect: '/screen' },
    // ---- 旧地址兼容（曾是两个大屏：/globe 主屏 + /qatar 卡塔尔屏）----
    { path: '/globe', redirect: '/screen' },
    { path: '/qatar', redirect: '/screen' },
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
    // ---- 卡塔尔养护决策大屏（阶段 7：qa-demo 租户的养护历史 / 设施功能）----
    {
      path: '/maintenance',
      name: 'maintenance',
      component: () => import('../views/MaintenanceView.vue'),
    },
    {
      path: '/facility',
      name: 'facility',
      component: () => import('../views/FacilityView.vue'),
    },
    // ---- 卡塔尔**演示大屏**（专屏专用：整屏布局，不进主系统导航）----
    // 与 /globe 同样只放**占位组件**，真身由 App.vue 常驻挂载的 GlobeView 渲染：
    // WebGL 引擎全局只能启动一次，而 fullscreen 路由下 `<router-view v-if="!isGlobe" />`
    // 不渲染 —— 独立页面拿不到引擎 canvas（详见 GlobeView.vue 里 isQatarDemo 的注释）。
    // GlobeView 会在进入本路由时把浮层换成 QatarDemoHud、并把租户切到 qa-demo。
    {
      path: '/qatar',
      name: 'qatar',
      component: { render: () => null },
      meta: { fullscreen: true, title: '卡塔尔演示大屏' },
    },
    { path: '/:pathMatch(.*)*', redirect: '/globe' },
  ],
})

export default router
