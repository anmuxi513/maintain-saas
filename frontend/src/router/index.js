import { createRouter, createWebHashHistory } from 'vue-router'

// ---------------------------------------------------------------------------
// 一律重定向到干净地址：**必须用函数式 redirect 显式只给 path**。
// 踩坑：写成 `redirect: '/screen'`（字符串）时，vue-router 会**保留当前 query**，
// 实测 `/#/qatar?tenant=qa-demo` 会跳成 `#/screen?tenant=qa-demo` ——
// 地址栏仍然带参，与"单一路由、不带参数"的口径不符（`useCockpit.readUrlTenant()`
// 还会把 URL 里的租户当最高优先级，等于旧参数仍能覆盖后台选的租户）。
// 函数式只返回 `{ path }` ⇒ query 与 hash 都被丢掉，地址栏永远只有 `#/screen`。
// ---------------------------------------------------------------------------
const toScreen = () => ({ path: '/screen' })

// 首页落地路由：默认大屏；可用环境变量 VITE_HOME_ROUTE 覆盖它。
// 只有 `/` 走这里；`/globe`、`/qatar` 是历史地址，永远回大屏。
// 用途：frontend-only 分支（产品同事用）在 frontend/.env 里设 VITE_HOME_ROUTE=/chat，
// 让打开根地址时直接进普通页面而不是三维大屏；主分支不设该变量 ⇒ 行为与原来完全一致。
const HOME_PATH = import.meta.env.VITE_HOME_ROUTE || '/screen'
const toHome = () => ({ path: HOME_PATH })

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
    // 一律重定向到干净地址（口径见文件顶部 `toScreen` 的注释）
    // 根路径 → 大屏（后台各页仍可直接访问，见下面路由表）
    { path: '/', redirect: toHome },
    // ---- 旧地址兼容（历史上曾是两个大屏：`/globe` 主屏 + `/qatar` 卡塔尔屏）----
    // 只做重定向、**不再挂任何组件**：两个旧地址最终都落到 `/screen`，
    // 老书签 / 老验收脚本 / 别人发出去的链接都不会 404。
    { path: '/globe', redirect: toScreen },
    { path: '/qatar', redirect: toScreen },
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
    // ⚠️ 这里原本还有一段 `{ path: '/qatar', name: 'qatar', component: … }` 的旧定义，
    //    与上面那条 `{ path: '/qatar', redirect: '/screen' }` **路径重复**：
    //    vue-router 只认先注册的那条（后者永远不会命中，还会在控制台刷重复路径告警）。
    //    第七轮"大屏只剩一个"之后它已无意义，故删除；大屏本体仍由 App.vue 常驻挂载的
    //    GlobeView 渲染（WebGL 引擎是全局单例，`/screen` 只放占位组件，详见 App.vue 与
    //    GlobeView.vue 顶部注释）。
    { path: '/:pathMatch(.*)*', redirect: toScreen },
  ],
})

export default router
