<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { activeVueUI } from '../globe3d/app/ui/vueUIRegistry'
import {
  bootGlobe,
  setGlobePaused,
  isWebGL2Supported,
  DEFAULT_START_POSITION,
  // ★2026-09-24：大屏（/#/screen）的起始机位 = 卡塔尔演示路网中心（见该常量注释）
  QATAR_START_POSITION,
  VIEW_2D,
  VIEW_3D,
  NAV_MODE_SLIPPY,
  pickGlobeOverlay,
} from '../globe3d/bridge/globeBridge'
// 养护决策悬浮浮层（浅色玻璃风 HUD）：只是叠在引擎画布之上的 Vue 层，
// 不改动上面的引擎启动 / 暂停 / 2D-3D / 地图时间逻辑
import GlobeHud from '../components/globe/GlobeHud.vue'
// 卡塔尔演示大屏浮层（`/#/screen`）：与本组件争用**同一个**引擎 canvas，
// 由本组件按路由二选一渲染（为什么不能是独立页面，见该文件顶部注释）
import QatarDemoHud from '../components/qatardemo/QatarDemoHud.vue'
// 顶栏文案词条（与浮层同一套 i18n 单例；只换文字，不动任何引擎逻辑）
import { t } from '../components/globe/i18n'
// 浮层与地图共用同一份「选中状态」（useCockpit 是模块级单例）
import {
  FEATURE_PREFIX,
  QATAR_TENANT,
  bootstrapCockpit,
  cockpitState,
  clearSelection,
  resetCockpit,
  selectDisease,
  selectKmBand,
  switchTenant,
  syncOverlay,
} from '../components/globe/useCockpit'
// 业务设施模型图层（3D 场景里的实体：养护机械 / 杆件 / 站台…）。
// ★ 当前是**占位数据 + 占位模型**（最小验证）：换真实数据只改 useFacilities.js 里的数组，
//   GLB 与经纬度都从那一处进来，引擎侧（globe3d/app/facilities）不用动。
import { pushPlaceholderFacilities } from '../components/globe/useFacilities'

const props = defineProps({
  // 由 App.vue 传入：是否正处于大屏路由（用于暂停/恢复渲染循环）
  active: { type: Boolean, default: true },
})

const route = useRoute()
const router = useRouter()

// ---------------------------------------------------------------------------
// 大屏浮层切换：全站只剩**一个**大屏路由 `/#/screen`（第七轮口径）。
// 本组件被 App.vue 常驻挂载（`v-show="isGlobe"`，`isGlobe = meta.fullscreen === true`），
// 且 fullscreen 路由下 `<router-view v-if="!isGlobe" />` 不渲染 —— 引擎 canvas 只有一个宿主，
// 所以大屏不做"独立页面"，而是在这里把浮层换成「演示大屏浮层」。
// 为什么必须这样：引擎全局单例 —— `bootGlobe()` 里 `ensureDomNodes(host)` 只在**第一次**
// 调用时把 canvas 挂进 host，之后 `if (engine) return`；独立页面拿不到 canvas
// （一个 canvas 只能属于一个 DOM 宿主）。
// ---------------------------------------------------------------------------
// 旧地址 `/globe`（主屏）与 `/qatar`（卡塔尔屏）都在路由表里 301 到 `/screen`
// （重定向发生在渲染前，`route.path` 到达这里时已经是 `/screen`），所以这里只认一个路径。
const isQatarDemo = computed(() => route.path === '/screen')

/**
 * 大屏取数口径（第七轮）。
 *
 * 用户原话："只留卡塔尔这个大屏，以后其他租户大屏也用这个；把大屏路由地址做成简单的一个路由访问，
 * 不要带参路由传参了；通过后台切换租户来修改大屏访问的租户数据就可以了。
 * 其余租户的数据逻辑先不管，切换大屏就先都用卡塔尔的大屏数据。"
 *
 * ⇒ 现阶段实现（**临时**，等"其他租户的大屏数据"接上再改这一处）：
 *   无论后台当前选的是哪个租户，进大屏都切到 `qa-demo`，也就是"所有租户都用卡塔尔那套数据"。
 *   地址栏**不再写 `?tenant=`**（租户由后台的 `switchTenant()` 落到 localStorage；
 *   这里强制切 qa-demo 之后也会持久化），所以刷新/分享链接都是同一个干净地址。
 *
 * 走 `switchTenant()`（它会 `resetCockpit()` + `bootstrapCockpit()`，把叠加层/桩号曲线/病害点整屏重载、
 * 并复位相机让卡塔尔路网自动框选）；租户已经是 qa-demo 时它按设计早退，这时补一次 `bootstrapCockpit()`。
 */
const bootQatarDemo = async () => {
  if (!isQatarDemo.value) return

  const changed = await switchTenant(QATAR_TENANT)

  if (!changed) await bootstrapCockpit()
}

/**
 * 演示大屏「数据是否已就绪」——用于**把加载遮罩多留一会儿**，让进入过程与 `/#/globe` 一致。
 *
 * 为什么需要：遮罩原本只按**引擎**进度收（引擎 ~12s 就 100%），而演示浮层的 8 个 `/qa/*`
 * 还要再等 ~2s。若按引擎进度淡出，会出现"遮罩没了、但左栏/右栏还是空的"的空档，
 * 与湖南那屏"加载完直接就是完整页面"的观感不一致。
 * 演示浮层若因接口异常一直不就绪，最多等 `DEMO_READY_MAX_WAIT_MS` 就放行（不能把人卡在加载页）。
 *
 * ★2026-09-24：25s → **40s**。冷启动实测（引擎要拉贴图/模型/瓦片）演示数据到 ~33s 才 ready，
 *   25s 的闸门会在"引擎刚起、叠加层还没落图"时就放行 ⇒ 用户先看到一张*没有卡塔尔数据*的地图；
 *   现在遮罩一直留到演示真的就绪（或 40s 兜底），进去就是完整画面。
 */
const DEMO_READY_MAX_WAIT_MS = 40000
let demoSettled = false

const demoSettledNow = () => {
  try {
    return Boolean(window.__qatarDemo && window.__qatarDemo.ready)
  } catch {
    return false
  }
}

// 进大屏（/screen）就切租户；离开大屏时**不动**租户（用户自己选的那个还在）
watch(isQatarDemo, (on) => {
  // 每次进演示页都重新等一次「演示数据就绪」，避免上回放行过就再也不等
  if (on) demoSettled = false

  if (on) bootQatarDemo()

  // ★ 从卡塔尔切回主屏：`phase` 不会再变（一直是 ready），占位设施必须在**这里**补推 ——
  //   否则主屏那 10 个演示设施永远不会再进通道（离开卡塔尔大屏时它会把设施通道清空）。
  //   `watch` 非 immediate，回调最早也在 setup 之后才跑，此时 `phase` 已初始化，不存在 TDZ 问题。
  if (!on && phase.value === 'ready') pushScreenFacilities()
})

const hostRef = ref(null)
// idle → booting(加载引擎代码) → loading(下载贴图/模型) → ready；出错则 error
const phase = ref('idle')

// 错误态文案：标题/兜底详情走词条 key（切语言即时生效），errorDetail 放引擎原始报错（数据不翻译）
const errorKey = ref('')
const errorDetailKey = ref('')
const errorDetail = ref('')
const errorText = computed(() => (errorDetailKey.value ? t(errorDetailKey.value) : errorDetail.value))

let readyTimer = null
let leaveTimer = null

// ---------------------------------------------------------------------------
// 遮罩退出动画：phase 变成 ready 时**不立刻**卸载 DOM，而是先加「正在淡出」类，
// 让遮罩完成 淡出 + 轻微放大 + 轻微模糊 的过渡（见 .globe-overlay-leaving），
// 过渡时长走 OVERLAY_LEAVE_MS 后（setTimeout 兜底，不依赖 transitionend：
// reduced-motion 或后台标签页下事件可能不来）再从 DOM 移除。
// 只影响遮罩本身，引擎的启动 / 暂停 / 相机 / 2D-3D / 时间逻辑一行未动。
// ---------------------------------------------------------------------------
const OVERLAY_LEAVE_MS = 460
const overlayLeaving = ref(false)
const overlayGone = ref(false)

const resetOverlay = () => {
  if (leaveTimer) {
    window.clearTimeout(leaveTimer)
    leaveTimer = null
  }

  overlayLeaving.value = false
  overlayGone.value = false

  // 头部爬升从"这次启动真正开始"算起：只在 idle/error（即还没开始加载）时重置起点，
  // 免得 booting → loading 的相位切换把已经爬到的读数又打回 0。
  if (phase.value === 'idle' || phase.value === 'error') {
    overlayStartAt = nowMs()
    displayProgress.value = 0
  }

  startDisplayLoop()
}

const beginOverlayLeave = () => {
  if (leaveTimer) window.clearTimeout(leaveTimer)

  overlayLeaving.value = true
  leaveTimer = window.setTimeout(() => {
    overlayGone.value = true
    overlayLeaving.value = false
    leaveTimer = null
  }, OVERLAY_LEAVE_MS)
}

/**
 * 主屏占位设施的灌入（**只属于主屏**）。
 *
 * ⚠️ 为什么必须按路由分流：`useFacilities.FACILITY_PLACEHOLDERS` 是 hneg 的演示数据
 * （10 个模型，坐标在湖南 28.2282N/112.9388E），而卡塔尔大屏的设施模型由
 * `useQatarLayers` 自己推（台账 398 台 + 路口红绿灯 116 盏）。
 * 两条通路共用**同一个** `setGlobeFacilities`（替换语义、后写覆盖先写），
 * 所以"引擎就绪就推占位"这种做法在卡塔尔路由上会把对方那批**覆盖掉**：
 *
 *   实测时间线（headless，真实启动）：
 *     t=37s  卡塔尔图层推送 514 → 通道 features=514（业务读数也是 pushed=514）
 *     t=38s  phase 变 ready → 这 10 个占位覆盖 → 通道 features=10，此后恒为 10
 *   后果：卡塔尔大屏上**看不到任何设施模型与红绿灯**（占位模型在 6000 km 外的湖南）。
 *
 * ⇒ 口径：卡塔尔路由下这条通路不写通道，让 `useQatarLayers` 成为唯一写入方。
 */
const pushScreenFacilities = () => {
  if (isQatarDemo.value) return

  pushPlaceholderFacilities().catch((error) =>
    console.warn('[globe] 设施模型灌入失败', error),
  )
}

// 引擎就绪：收起加载遮罩 + 把业务设施模型灌进 3D 场景（幂等，重复进大屏不会叠加）
watch(phase, (value) => {
  if (value === 'ready') {
    beginOverlayLeave()
    pushScreenFacilities()
  } else {
    resetOverlay()
  }
})

const ui = computed(() => activeVueUI.value)
const atoms = computed(() => ui.value?.atoms ?? null)
const actions = computed(() => ui.value?.actions ?? null)

// 引擎给的真实进度（ready 判定只认它）
const atomProgress = computed(() => (atoms.value ? atoms.value.resourcesLoadingProgress.value : 0))
// dev 自检用：临时覆盖进度条读数（只在 DEV 下由 window.__globeLoader 设置；不参与 ready 判定）
const debugProgress = ref(null)
const progress = computed(() => (debugProgress.value === null ? atomProgress.value : debugProgress.value))
const loadingPath = computed(() => atoms.value?.resourceInProgressPath.value || '')

// ---------------------------------------------------------------------------
// 启动进度：**一个显示值同时喂百分比与进度条**（★ 两者必须永远相等，这是用户提出的问题）
//
// 改造前是两个各自动画的值：数字直接绑 loadingPercent，进度条再给 width 加一条 0.3s 的
// CSS 过渡。而 width 过渡**不能合成加速**、走主线程动画时间线，加载期主线程正忙着下 90MB
// 贴图 / 建场景，过渡根本推不动 —— 实测：数字 100% 时进度条只填了容器的 18%（偏差 82 个百分点）。
// 证据是 A/B 对照（同机同代码，只差这一条 CSS，见 local/backup/oneoff/_loader_ab.py 及
// _loader_ab_out.txt）：带过渡 max 偏差 82.00% / 平均 5.46%，去掉过渡 0.00% / 0.00%。
// 现在：只有 displayProgress 一个值，数字取 Math.round(它×100)、条宽取同一个整数百分比
// ⇒ 结构上不可能对不上；平滑交给这里的 rAF 缓动，**CSS 不再动 width**（GlobeView.vue 样式区）。
//
// 顺带修掉两处"读数与人眼感受对不上"的地方（都来自同一份采样）：
//   ① 开头死区：引擎 JS + 首个大文件期间真实进度恒为 0（实测卡了 5.3s），条僵在 0 像坏了。
//      给一条时间驱动的缓慢爬升，但**封顶 12%**，绝不越过「初始化渲染引擎」的语义边界。
//   ② 收尾：文件下完、场景还在构建时（实测约 4s）真实进度已经是 1.0，改造前直接显示 100%
//      然后干等 4 秒 —— 现在停在 99%，只有 phase 真的到 ready 才跳到 100%。
// ---------------------------------------------------------------------------
const HEAD_CREEP_CAP = 0.12   // 头部死区最多爬到 12%（<15% ⇒ 文案仍是「初始化渲染引擎」）
const HEAD_CREEP_TAU = 2600   // 头部爬升时间常数（ms）
const TAIL_HOLD = 0.99        // 场景构建期封顶 99%（99 ⇒ 文案「构建三维场景」，不会显示 100%）
const SMOOTH_TAU = 180        // 显示值追随目标的时间常数（ms）；只影响手感的柔和度，不影响一致性

const clamp01 = (value) => Math.min(1, Math.max(0, Number(value) || 0))
const nowMs = () => (typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now())
const prefersReducedMotion = () =>
  typeof window !== 'undefined' &&
  typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

// 显示值本身（数字与条都从它来）；由 rAF 缓动推进
const displayProgress = ref(0)
let displayRaf = 0
let displayLastAt = 0
let overlayStartAt = nowMs()

// 目标进度：真实进度 + 头部爬升；文件下完后停在 99% 等 ready。
// 写成**纯函数**（不读 ref），既给 rAF 循环用，也让自检脚本能在 dev 句柄上直接喂参数断言，
// 不必等真实启动时序凑齐条件。
const mapBootTarget = ({ raw, phase: ph, debug = null, elapsedMs = 0 }) => {
  if (debug !== null && debug !== undefined) return clamp01(debug)
  if (ph === 'ready') return 1

  const value = clamp01(raw)

  if (value >= 0.999) return TAIL_HOLD

  const elapsed = Math.max(0, Number(elapsedMs) || 0)
  const head = HEAD_CREEP_CAP * (1 - Math.exp(-elapsed / HEAD_CREEP_TAU))

  // ★ 这里必须**再削一次顶**：真实进度在 0.99~0.999 之间时，若直接返回 value（可能 0.995），
  //   等它涨到 ≥0.999 又会落到 TAIL_HOLD=0.99 —— 目标值先涨后跌，读数就会"回退"
  //   （验收里抓到了 3 个回退点）。统一封顶在 TAIL_HOLD 即可，顺带把"ready 之前绝不显示 100%"
  //   这条不变量也守得更严。
  return Math.min(TAIL_HOLD, Math.max(value, head))
}

const targetProgress = () =>
  mapBootTarget({
    raw: atomProgress.value,
    phase: phase.value,
    debug: debugProgress.value,
    elapsedMs: nowMs() - overlayStartAt,
  })

const stopDisplayLoop = () => {
  if (displayRaf) {
    cancelAnimationFrame(displayRaf)
    displayRaf = 0
  }
}

const displayLoop = (timestamp) => {
  displayRaf = 0

  // 遮罩已卸载：停掉循环（自检脚本再 show() 时会重新起来）
  if (overlayGone.value) return

  const target = targetProgress()
  const last = displayLastAt || timestamp
  const dt = Math.min(120, Math.max(0, timestamp - last))

  displayLastAt = timestamp

  // ready / 调试覆盖 / 减少动效：直接到位，不做缓动
  const snap = debugProgress.value !== null || phase.value === 'ready' || prefersReducedMotion()
  const current = displayProgress.value
  const eased = current + (target - current) * (1 - Math.exp(-dt / SMOOTH_TAU))
  const next = snap || Math.abs(eased - target) < 0.0005 ? target : eased

  displayProgress.value = next
  displayRaf = requestAnimationFrame(displayLoop)
}

const startDisplayLoop = () => {
  if (typeof window === 'undefined') return

  displayLastAt = 0

  if (!displayRaf) displayRaf = requestAnimationFrame(displayLoop)
}

const loadingPercent = computed(() => Math.round(clamp01(displayProgress.value) * 100))

// 阶段文案：按进度阈值切换（<15% 初始化渲染引擎 / 15~60% 加载贴图与模型 /
// 60~99% 构建三维场景 / ≥99% 即将就绪）；纯函数，便于自检脚本按阈值断言。
const stageKeyOf = (value) => {
  const v = Math.min(1, Math.max(0, Number(value) || 0))

  if (v >= 0.99) return 'boot.stage.ready'
  if (v >= 0.6) return 'boot.stage.scene'
  if (v >= 0.15) return 'boot.stage.assets'

  return 'boot.stage.init'
}

const stageKey = computed(() => stageKeyOf(displayProgress.value))

// ---- 2D / 3D：读引擎真实导航模式（滚轮缩放也会切换模式）----
const navigationMode = computed(() => atoms.value?.navigationMode.value ?? 0)
const is2D = computed(() => navigationMode.value === NAV_MODE_SLIPPY)
const is3D = computed(() => !is2D.value)

// ---- 地图时间：默认 0 = 动态（光照与时间跟随真实当前时间）----
const timeMode = computed(() => atoms.value?.mapTimeMode.value ?? 0)
const timeModeLabel = computed(() => (timeMode.value === 0 ? t('topbar.timeDynamic') : t('topbar.timeStatic')))
const multiplier = computed(() => atoms.value?.mapTimeMultiplier.value ?? 1)
const multiplierLabel = computed(() => (multiplier.value === 0 ? t('topbar.speedPaused') : `${multiplier.value}×`))

// 按秒格式化，避免每帧触发重渲染
const clock = computed(() => {
  const value = atoms.value?.mapTime.value

  if (!value) return '--:--:--'

  return new Date(value).toLocaleString('zh-CN', {
    hour12: false,
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
})

const startPosition = computed(() => {
  const query = route.query
  const num = (raw, fallback) => {
    if (raw === undefined || raw === null || raw === '') return fallback
    const parsed = Number(raw)
    return Number.isFinite(parsed) ? parsed : fallback
  }

  /**
   * ★2026-09-24：**大屏路由用卡塔尔的起始机位**（主屏仍用长沙默认）。
   *
   * 引擎是全局单例，起始机位只在第一次 `bootGlobe()` 时生效一次：直接打开 `/#/screen` 时若用
   * 长沙默认值，画面会先落在湖南、要等演示的相机命令（依赖引擎 UI 就绪）到位才切卡塔尔 ——
   * 冷启动实测前 ~30 s 整屏都是湖南，就是用户说的「第一次进去又是没有显示到卡塔尔」。
   * 从主屏切进大屏时引擎早已 boot 过，这个值不生效（由演示的相机命令接管），行为不变。
   */
  const fallback = isQatarDemo.value ? QATAR_START_POSITION : DEFAULT_START_POSITION

  return {
    lat: num(query.lat, fallback.lat),
    lon: num(query.lon, fallback.lon),
    pitch: num(query.pitch, fallback.pitch),
    yaw: num(query.yaw, fallback.yaw),
    distance: num(query.distance, fallback.distance),
  }
})

const start = async () => {
  if (phase.value === 'booting' || phase.value === 'loading' || phase.value === 'ready') return

  if (!isWebGL2Supported()) {
    phase.value = 'error'
    errorKey.value = 'boot.error.webglTitle'
    errorDetailKey.value = 'boot.error.webglDetail'
    errorDetail.value = ''
    return
  }

  phase.value = 'booting'
  // 头部爬升的计时起点（遮罩的读数从这里开始有意义）
  overlayStartAt = nowMs()
  displayProgress.value = 0
  errorKey.value = ''
  errorDetailKey.value = ''
  errorDetail.value = ''

  try {
    await bootGlobe(hostRef.value, {
      startPosition: startPosition.value,
      paused: !props.active,
    })

    phase.value = 'loading'

    // 兜底：个别资源 404 时进度可能到不了 100%，超时后直接放行
    readyTimer = window.setTimeout(() => {
      if (phase.value === 'loading') {
        console.warn('[globe] 资源加载超时，先行进入大屏（可能有资源 404）')
        phase.value = 'ready'
      }
    }, 60000)
  } catch (error) {
    phase.value = 'error'
    errorKey.value = 'boot.error.bootTitle'
    errorDetailKey.value = ''
    errorDetail.value = error?.message || String(error)
    console.error('[globe] 启动失败', error)
  }
}

// 引擎资源加载完成（UI 就绪 + 进度 100%）后收起加载遮罩
//
// 演示大屏（`/#/screen`）多一道闸：除引擎就绪外，**还要等演示浮层的数据也就绪**
// （`window.__qatarDemo.ready`，即 8 个 `/qa/*` 都回来了），见上方 `demoSettledNow` 的说明。
watch(
  [() => ui.value?.ready.value ?? false, atomProgress],
  async ([isReady, value]) => {
    if (phase.value !== 'loading' || !isReady || value < 0.999) return

    if (isQatarDemo.value && !demoSettled) {
      const deadline = Date.now() + DEMO_READY_MAX_WAIT_MS

      while (Date.now() < deadline && !demoSettledNow()) {
        // 每 200ms 探一次；探到就放行
        await new Promise((resolve) => { window.setTimeout(resolve, 200) })
      }

      demoSettled = true
    }

    // 等待期间用户可能已离开大屏（phase 被改过），再确认一次
    if (phase.value === 'loading') phase.value = 'ready'
  }
)

watch(
  () => props.active,
  async (isActive) => {
    if (isActive) {
      if (phase.value === 'idle' || phase.value === 'error') {
        await start()
      } else {
        setGlobePaused(false)
      }

      // 回到大屏：把当前选中状态重新落到地图叠加层（离开时已被清掉）
      syncOverlay()
    } else {
      setGlobePaused(true)

      // 离开大屏（含切租户场景）：释放叠加层，避免脏数据留在引擎里
      resetCockpit()
    }
  }
)

onMounted(() => {
  if (props.active) start()

  // 演示大屏：首屏就要卡塔尔的数据（watch 的 immediate 版本在这里补）
  if (isQatarDemo.value) bootQatarDemo()

  const host = hostRef.value

  if (host) {
    host.addEventListener('pointerdown', onCanvasPointerDown)
    host.addEventListener('pointerup', onCanvasPointerUp)
  }
})

onBeforeUnmount(() => {
  setGlobePaused(true)
  stopDisplayLoop()
  if (readyTimer) window.clearTimeout(readyTimer)
  if (leaveTimer) window.clearTimeout(leaveTimer)

  const host = hostRef.value

  if (host) {
    host.removeEventListener('pointerdown', onCanvasPointerDown)
    host.removeEventListener('pointerup', onCanvasPointerUp)
  }
})

// ---------------------------------------------------------------------------
// 地图点击拾取：「点地图上的要素 → 弹框」
//
// 引擎的 GBuffer 拾取链路里**不含叠加层**（叠加层渲染到独立附件、由 ScreenPass 合成，
// 不进 objectId 缓冲），所以这里走 CPU 侧投影拾取（bridge 的 pickGlobeOverlay）。
//
// ★ 2026-09-20 改口径：两层业务要素（2D 病害点 / 2D 公里段色带）现在**都在平面组**里，
//   命中语义不再靠 group，而是按 **featureId 前缀**判：
//     `disease:<risk_id>` → 病害详情弹框（病种/等级/处置/时间/实拍图 + 演化曲线 + 成因分析）
//     `heat:<band>`       → 公里段弹框（该段实测 PCI/PQI/RQI + 段内病害构成 + 段内病害点列表）
//     `tour-*`            → 巡游陪衬层，bridge 侧已排除，不参与拾取
//
// 关键点：**不能干扰引擎自己的相机拖拽**。
//   引擎在 canvas 上自己监听 pointerdown/move/up 做拖拽与惯性，我们只在旁边记录按下点，
//   并且只有当「按下 → 抬起的屏幕位移 < 4px」时才认作一次点击。
// ---------------------------------------------------------------------------
const CLICK_SLOP_PX = 4

let pressedAt = null

const onCanvasPointerDown = (event) => {
  if (event.button !== 0) {
    pressedAt = null

    return
  }

  pressedAt = {x: event.clientX, y: event.clientY}
}

const onCanvasPointerUp = async (event) => {
  const start = pressedAt

  pressedAt = null

  if (event.button !== 0 || !start) return

  // 位移超过阈值 = 用户在拖拽/旋转相机，不做拾取
  if (Math.hypot(event.clientX - start.x, event.clientY - start.y) >= CLICK_SLOP_PX) return

  // 只认画布本身的点击（#ui 是 pointer-events:none，浮层卡片不在这个 DOM 子树里）
  if (event.target && event.target.id !== 'canvas') return

  let hit = null

  try {
    hit = await pickGlobeOverlay(event.clientX, event.clientY)
  } catch (error) {
    console.warn('[globe] 叠加层拾取失败', error)

    return
  }

  const featureId = String(hit?.featureId ?? '')

  // ① 命中公里段色带 → 打开该段弹框（实测 PCI/PQI/RQI + 病害构成）
  if (featureId.startsWith(FEATURE_PREFIX.heat)) {
    const band = featureId.slice(FEATURE_PREFIX.heat.length)

    if (band && cockpitState.kmBand !== band) await selectKmBand(band)

    return
  }

  // ② 命中病害点 → 选中并打开病害详情弹框
  if (featureId.startsWith(FEATURE_PREFIX.disease)) {
    const riskId = featureId.slice(FEATURE_PREFIX.disease.length)

    if (riskId && cockpitState.riskId !== riskId) await selectDisease(riskId)

    return
  }

  // ③ 命中空白 → 取消要素选中（**保留当前路线**，两层数据继续显示）
  if (cockpitState.riskId || cockpitState.kmBand) {
    await clearSelection()
  }
}

const goAdmin = () => router.push('/chat')

// 保持当前画面中心不变（引擎能以 "lat,lon,pitch,yaw,distance" 形式导出当前相机状态）
const currentLatLon = () => {
  const hash = actions.value?.getControlsStateHash?.()

  if (hash) {
    const [lat, lon] = String(hash).split(',')
    const latValue = Number(lat)
    const lonValue = Number(lon)

    if (Number.isFinite(latValue) && Number.isFinite(lonValue)) {
      return { lat: latValue, lon: lonValue }
    }
  }

  return { lat: startPosition.value.lat, lon: startPosition.value.lon }
}

/** 2D/3D 切换：以当前中心为锚点，按两套预设套用俯仰与距离，引擎会自动切换导航器 */
const switchMode = (mode) => {
  if (!actions.value) return

  const { lat, lon } = currentLatLon()
  const view = mode === '2d' ? VIEW_2D : VIEW_3D

  actions.value.goToState(lat, lon, view.pitch, 0, view.distance)
}

/** 动态（跟随真实时间）⇄ 静态光照 */
const toggleTimeMode = () => atoms.value?.mapTimeMode.set(timeMode.value === 0 ? 1 : 0)

/** 时间倍速：暂停 → 1× → 60× → 600× */
const cycleSpeed = () => {
  const options = [0, 1, 60, 600]
  const index = options.indexOf(multiplier.value)

  atoms.value?.mapTimeMultiplier.set(options[(index + 1) % options.length])
}

// ---------------------------------------------------------------------------
// dev 专用自检句柄（生产构建里 import.meta.env.DEV === false，整段会被摇掉）。
// 与 useCockpit 的 window.__cockpit / useAsk 的 window.__globeAsk 同一套做法：
// 遮罩只在启动那几秒存在，自动化脚本需要「按需把遮罩重新显出来 + 把进度设成指定值」
// 才能逐条断言阶段文案 / 退出动画 / reduced-motion，故暴露一个最小句柄。
// 它**不改任何引擎状态**，只影响遮罩自己的显示与读数。
// ---------------------------------------------------------------------------
if (import.meta.env.DEV && typeof window !== 'undefined') {
  window.__globeLoader = {
    phase: () => phase.value,
    overlayVisible: () => !overlayGone.value,
    overlayLeaving: () => overlayLeaving.value,
    atomProgress: () => atomProgress.value,
    progress: () => progress.value,
    percent: () => loadingPercent.value,
    /** 显示值（数字与进度条的**同一个**来源）与它正在追的目标；用于断言"两者永远相等" */
    displayProgress: () => displayProgress.value,
    targetProgress: () => targetProgress(),
    /** 目标进度的纯函数入口：{raw, phase, debug, elapsedMs} → 0~1（供自检脚本确定性断言） */
    targetOf: (args) => mapBootTarget(args || {}),
    headCreep: { cap: HEAD_CREEP_CAP, tau: HEAD_CREEP_TAU },
    tailHold: TAIL_HOLD,
    stageKey: () => stageKey.value,
    stageKeyOf: (value) => stageKeyOf(value),
    stageTextOf: (value) => t(stageKeyOf(value)),
    /** 覆盖进度条读数（null 恢复真实值）；不参与 ready 判定。
     *  显示值同步到位，保证脚本 setProgress 后立刻读到的 percent() 就是设定值。 */
    setProgress: (value) => {
      debugProgress.value = value === null || value === undefined ? null : Number(value)
      displayProgress.value = targetProgress()
      displayLastAt = 0
      startDisplayLoop()
    },
    /** 截图/断言用：把遮罩按指定进度重新显示出来 */
    show: (value = 0.42) => {
      debugProgress.value = Number(value)
      displayProgress.value = clamp01(Number(value))
      resetOverlay()
    },
    /** 走与生产完全相同的退出动画路径（淡出 + 缩放 + 模糊 → 卸载） */
    leave: () => beginOverlayLeave(),
  }
}
</script>

<template>
  <div class="globe-root">
    <!-- 引擎要求 document 里存在 #canvas 与 #ui，由 bridge 在此容器内创建 -->
    <div ref="hostRef" class="globe-canvas-host"></div>

    <!-- 启动 / 加载 / 错误遮罩：深空背景 + 轨道主视觉 + 细进度条 + 阶段文案。
         phase=ready 时先走 .globe-overlay-leaving（淡出 + 轻微缩放 + 模糊），
         过渡走完（OVERLAY_LEAVE_MS）才从 DOM 卸载。
         遮罩内**只有**加载信息与错误态的「重试」按钮，不提供任何后台管理入口。 -->
    <div
      v-if="!overlayGone"
      class="globe-overlay"
      :class="{ 'globe-overlay-leaving': overlayLeaving, 'globe-overlay-error': phase === 'error' }"
      role="status"
      aria-live="polite"
    >
      <!-- 背景层次 1：静态深空底（径向渐变 + 暗角） -->
      <div class="globe-sky" aria-hidden="true"></div>
      <!-- 背景层次 2/3：两层极淡的极光/星云，20~30s 缓慢漂移，低对比不抢主体 -->
      <div class="globe-aurora globe-aurora-a" aria-hidden="true"></div>
      <div class="globe-aurora globe-aurora-b" aria-hidden="true"></div>

      <div class="globe-stage">
        <!-- 居中主视觉：地球标 + 旋转虚线轨道环 + 反向细环 + 柔和光晕 -->
        <div class="globe-orb">
          <span class="globe-orb-halo" aria-hidden="true"></span>
          <span class="globe-orb-ring-outer" aria-hidden="true"></span>
          <span class="globe-orb-ring-inner" aria-hidden="true"></span>
          <span class="globe-orb-core">
            <svg v-if="phase !== 'error'" width="34" height="34" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <circle cx="12" cy="12" r="9" stroke="#8fbcff" stroke-width="1.5" />
              <path
                d="M3 12h18M12 3c2.6 2.6 3.9 5.6 3.9 9S14.6 18.4 12 21c-2.6-2.6-3.9-5.6-3.9-9S9.4 5.6 12 3z"
                stroke="#8fbcff"
                stroke-width="1.3"
              />
            </svg>
            <svg v-else width="34" height="34" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path
                d="M12 4.6 3.4 19.4h17.2L12 4.6z"
                stroke="#ffc38a"
                stroke-width="1.5"
                stroke-linejoin="round"
              />
              <path d="M12 10v4.2" stroke="#ffc38a" stroke-width="1.6" stroke-linecap="round" />
              <circle cx="12" cy="17" r=".95" fill="#ffc38a" />
            </svg>
          </span>
        </div>

        <h2 class="globe-card-title">{{ phase === 'error' ? t(errorKey) : t('topbar.loadingTitle') }}</h2>

        <template v-if="phase !== 'error'">
          <p class="globe-card-sub">{{ t('topbar.loadingSub') }}</p>

          <!-- 进度：轻字重大号等宽百分比 + 2~3px 细进度条（带流光扫过） -->
          <p class="globe-progress-value">
            <span class="globe-percent">{{ loadingPercent }}</span>
            <span class="globe-percent-unit">%</span>
          </p>

          <div
            class="globe-progress"
            role="progressbar"
            :aria-valuenow="loadingPercent"
            aria-valuemin="0"
            aria-valuemax="100"
          >
            <div class="globe-progress-fill" :style="{ width: loadingPercent + '%' }">
              <div class="globe-progress-bar"></div>
            </div>
          </div>

          <div class="globe-progress-meta">
            <!-- 固定宽度的文案槽：out-in 过渡期间不会把右侧资源路径挤来挤去 -->
            <span class="globe-stage-slot">
              <transition name="globe-stage" mode="out-in">
                <span :key="stageKey" class="globe-stage-label">{{ t(stageKey) }}</span>
              </transition>
            </span>
            <span class="globe-ellipsis">{{ loadingPath }}</span>
          </div>
        </template>

        <!-- 错误态：同一套视觉语言，只有「重试」一个按钮 -->
        <template v-else>
          <p class="globe-card-sub">{{ errorText }}</p>
          <button class="globe-btn globe-btn-primary globe-retry" @click="start">{{ t('topbar.retry') }}</button>
        </template>
      </div>
    </div>

    <!-- 右上角：地图时间 / 2D-3D / 后台管理（演示大屏换掉整套浮层，见下） -->
    <div v-if="!isQatarDemo" class="globe-topbar">
      <div class="globe-group">
        <span class="globe-mono globe-clock">{{ clock }}</span>
        <button
          class="globe-mini"
          :class="{ 'globe-mini-active': timeMode === 0 }"
          :title="timeMode === 0 ? t('topbar.timeDynamicTitle') : t('topbar.timeStaticTitle')"
          @click="toggleTimeMode"
        >
          {{ timeModeLabel }}
        </button>
        <button class="globe-mini" :title="t('topbar.speedTitle')" @click="cycleSpeed">{{ multiplierLabel }}</button>
      </div>

      <div class="globe-mode" role="group" :aria-label="t('topbar.modeAria')">
        <button
          class="globe-mode-btn"
          :class="{ 'globe-mode-btn-active': is2D }"
          :title="t('topbar.mode2dTitle')"
          @click="switchMode('2d')"
        >
          2D
        </button>
        <button
          class="globe-mode-btn"
          :class="{ 'globe-mode-btn-active': is3D }"
          :title="t('topbar.mode3dTitle')"
          @click="switchMode('3d')"
        >
          3D
        </button>
      </div>

      <button class="globe-admin" @click="goAdmin">{{ t('action.admin') }}</button>
    </div>

    <!-- 养护决策悬浮浮层：全部卡片悬浮在地图之上，空隙处地图仍可交互 -->
    <GlobeHud v-if="!isQatarDemo" />

    <!-- 卡塔尔演示大屏（`/#/screen`）的浮层：与上面那套 HUD 二选一，
         两者共享**同一个**引擎 canvas 与 useCockpit 单例。
         ★ 为什么在这里换、而不是让路由渲染一个独立页面：
           引擎是全局单例（bootGlobe 只认第一次的 host），且 App.vue 常驻挂载本组件、
           `router-view` 在 fullscreen 路由下压根不渲染 —— 独立页面拿不到 canvas。
         详见 components/qatardemo/QatarDemoHud.vue 顶部注释。 -->
    <QatarDemoHud v-else />
  </div>
</template>

<!-- 非 scoped：引擎创建的 #canvas / #ui 不在 Vue 的作用域内，需要全局样式兜住 -->
<style>
.globe-root {
  position: absolute;
  inset: 0;
  overflow: hidden;
  background: #05080f;
  color: #e9effc;
  font-family: 'Work Sans', system-ui, -apple-system, 'Segoe UI', sans-serif;
}

.globe-root #canvas {
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
  z-index: 0;
  outline: none;
}

.globe-root #ui {
  position: absolute;
  inset: 0;
  z-index: 1;
  pointer-events: none;
}

/* ---- 右上角控制条（浅色玻璃风，与左下悬浮卡片同一套视觉语言）----
   只改视觉：class 名与结构保持不变，引擎相关逻辑一行未动。 */
.globe-topbar {
  position: absolute;
  top: 18px;
  right: 18px;
  z-index: 3;
  display: flex;
  align-items: center;
  gap: 10px;
  pointer-events: none;
}

.globe-group {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 6px 4px 12px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.88);
  border: 1px solid rgba(30, 64, 175, 0.14);
  color: #0f2447;
  backdrop-filter: blur(14px) saturate(1.1);
  -webkit-backdrop-filter: blur(14px) saturate(1.1);
  box-shadow: 0 10px 30px rgba(15, 36, 71, 0.16);
  pointer-events: auto;
}

.globe-clock {
  font-size: 13px;
  color: #0f2447;
  letter-spacing: 0.02em;
}

.globe-mini {
  padding: 5px 10px;
  border: 1px solid rgba(30, 64, 175, 0.24);
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.72);
  color: #1e40af;
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
  pointer-events: auto;
  transition: background 0.16s ease, color 0.16s ease, border-color 0.16s ease;
}
.globe-mini:hover {
  background: #fff;
  border-color: #1e40af;
}
.globe-mini-active {
  background: linear-gradient(135deg, #1e40af, #3b82f6);
  border-color: transparent;
  color: #fff;
  font-weight: 600;
}

.globe-mode {
  display: inline-flex;
  padding: 3px;
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.88);
  border: 1px solid rgba(30, 64, 175, 0.14);
  backdrop-filter: blur(14px) saturate(1.1);
  -webkit-backdrop-filter: blur(14px) saturate(1.1);
  box-shadow: 0 10px 30px rgba(15, 36, 71, 0.16);
  pointer-events: auto;
}
.globe-mode-btn {
  min-width: 44px;
  padding: 5px 10px;
  border: none;
  border-radius: 11px;
  background: transparent;
  color: #5b7290;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  cursor: pointer;
  pointer-events: auto;
  transition: background 0.16s ease, color 0.16s ease;
}
.globe-mode-btn:hover {
  color: #0f2447;
  background: rgba(30, 64, 175, 0.08);
}
.globe-mode-btn-active {
  background: linear-gradient(135deg, #1e40af, #3b82f6);
  color: #fff;
  box-shadow: 0 2px 10px rgba(30, 64, 175, 0.3);
}

.globe-admin {
  padding: 8px 16px;
  border: 1px solid rgba(30, 64, 175, 0.14);
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.88);
  color: #1e40af;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  pointer-events: auto;
  backdrop-filter: blur(14px) saturate(1.1);
  -webkit-backdrop-filter: blur(14px) saturate(1.1);
  box-shadow: 0 10px 30px rgba(15, 36, 71, 0.16);
  transition: background 0.16s ease, border-color 0.16s ease;
}
.globe-admin:hover {
  background: #fff;
  border-color: #1e40af;
}

/* ==========================================================================
   加载 / 错误遮罩：深空背景 + 两层极光 + 轨道主视觉 + 细进度条 + 阶段文案
   纯 CSS，零依赖。性能口径：所有 @keyframes 只动 transform / opacity，不触发重排
   （宽度过渡只作用在 3px 高的进度填充条上，与改动前一致）。
   无障碍：@media (prefers-reduced-motion: reduce) 关掉全部动画，保留静态观感。
   ========================================================================== */
.globe-overlay {
  position: absolute;
  inset: 0;
  /*
   * ★ 层级口径（**全屏最高层，别再往下调**）
   *
   * 启动加载遮罩必须同时压过：引擎 canvas(0)、引擎 UI(1)、主屏浮层(3)、
   * **卡塔尔演示浮层 `.qd-root`(4)**，以及演示层内部的五区(10)/问答(30)/居中弹框(60)。
   * 原先这里写 5、把演示层放在 4 —— 只差 1 个数字，任何人随手改一下 `.qd-root` 就会
   * 反过来盖住加载画面（实测发生过：屏幕正中命中 `CANVAS` 而不是 `globe-orb-halo`，
   * 也就是"刷新进入看不到加载效果、直接是一张裸地图"）。
   * 取 200 是**留足安全距离**：遮罩只在启动期间存在于 DOM（`v-if="!overlayGone"`），
   * 启动完成后这个数值不再有任何影响，所以高处无害。
   */
  z-index: 200;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  background: #04060c;
  /* 退出动画：淡出 + 轻微放大（scale 1.02）+ 轻微模糊；过渡走完才由 Vue 卸载 DOM */
  opacity: 1;
  transform: scale(1);
  filter: blur(0);
  transition:
    opacity 0.46s cubic-bezier(0.4, 0, 0.2, 1),
    transform 0.46s cubic-bezier(0.4, 0, 0.2, 1),
    filter 0.46s cubic-bezier(0.4, 0, 0.2, 1);
}
.globe-overlay-leaving {
  opacity: 0;
  transform: scale(1.02);
  filter: blur(6px);
  pointer-events: none;
}

/* 背景层次 1：静态深空底（大半径径向渐变 + 暗角，整体低对比） */
.globe-sky {
  position: absolute;
  inset: -6%;
  background:
    radial-gradient(48% 40% at 50% 12%, rgba(48, 94, 190, 0.26), rgba(6, 12, 26, 0) 72%),
    radial-gradient(56% 46% at 14% 92%, rgba(24, 74, 128, 0.2), rgba(6, 12, 26, 0) 74%),
    radial-gradient(70% 62% at 50% 52%, rgba(8, 16, 32, 0) 42%, rgba(2, 4, 9, 0.82) 100%),
    linear-gradient(180deg, #071022 0%, #04070f 58%, #02040a 100%);
}

/* 背景层次 2/3：两层极淡的极光 / 星云（大半径径向渐变），20~30s 缓慢平移 + 缩放 */
.globe-aurora {
  position: absolute;
  inset: -30%;
  pointer-events: none;
  mix-blend-mode: screen;
}
.globe-aurora-a {
  background: radial-gradient(36% 28% at 46% 44%, rgba(62, 132, 255, 0.2), rgba(62, 132, 255, 0) 68%);
  animation: globeAuroraA 24s ease-in-out infinite alternate;
}
.globe-aurora-b {
  background:
    radial-gradient(32% 24% at 56% 58%, rgba(88, 214, 205, 0.13), rgba(88, 214, 205, 0) 66%),
    radial-gradient(26% 20% at 44% 52%, rgba(147, 112, 255, 0.12), rgba(147, 112, 255, 0) 64%);
  animation: globeAuroraB 30s ease-in-out infinite alternate;
}
@keyframes globeAuroraA {
  from {
    transform: translate3d(-7%, -4%, 0) scale(1);
    opacity: 0.72;
  }
  to {
    transform: translate3d(6%, 5%, 0) scale(1.16);
    opacity: 1;
  }
}
@keyframes globeAuroraB {
  from {
    transform: translate3d(8%, 4%, 0) scale(1.12) rotate(4deg);
    opacity: 0.6;
  }
  to {
    transform: translate3d(-5%, -6%, 0) scale(0.99) rotate(-4deg);
    opacity: 0.95;
  }
}

/* ---- 居中主视觉 ---- */
.globe-stage {
  position: relative;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  width: min(560px, calc(100vw - 40px));
  text-align: center;
}
.globe-orb {
  position: relative;
  display: grid;
  place-items: center;
  width: 152px;
  height: 152px;
  margin-bottom: 28px;
}
/* 柔和光晕：radial-gradient + blur（不用硬边阴影） */
.globe-orb-halo {
  position: absolute;
  inset: -36%;
  border-radius: 50%;
  background: radial-gradient(
    circle at 50% 50%,
    rgba(104, 168, 255, 0.4),
    rgba(56, 130, 246, 0.14) 44%,
    rgba(30, 64, 175, 0) 72%
  );
  filter: blur(16px);
  animation: globeHalo 5.6s ease-in-out infinite alternate;
}
@keyframes globeHalo {
  from {
    transform: scale(0.94);
    opacity: 0.7;
  }
  to {
    transform: scale(1.06);
    opacity: 1;
  }
}
/* 虚线轨道环：20s 匀速无限旋转（环上光点让旋转可感知） */
.globe-orb-ring-outer {
  position: absolute;
  inset: 0;
  border: 1px dashed rgba(146, 190, 255, 0.42);
  border-radius: 50%;
  animation: globeSpin 20s linear infinite;
}
.globe-orb-ring-outer::after {
  content: '';
  position: absolute;
  top: -3.5px;
  left: 50%;
  width: 6px;
  height: 6px;
  margin-left: -3px;
  border-radius: 50%;
  background: #d8e8ff;
  box-shadow: 0 0 10px 2px rgba(150, 198, 255, 0.7);
}
/* 反向细环：34s 匀速反向旋转（高亮弧段让方向可感知） */
.globe-orb-ring-inner {
  position: absolute;
  inset: 15px;
  border: 1px solid rgba(146, 190, 255, 0.14);
  border-top-color: rgba(198, 228, 255, 0.6);
  border-radius: 50%;
  animation: globeSpinReverse 34s linear infinite;
}
@keyframes globeSpin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}
@keyframes globeSpinReverse {
  from {
    transform: rotate(360deg);
  }
  to {
    transform: rotate(0deg);
  }
}
.globe-orb-core {
  position: relative;
  display: grid;
  place-items: center;
  width: 92px;
  height: 92px;
  border-radius: 50%;
  background: radial-gradient(circle at 50% 34%, rgba(59, 130, 246, 0.3), rgba(9, 17, 34, 0.92) 70%);
  border: 1px solid rgba(146, 190, 255, 0.3);
  box-shadow: inset 0 0 26px rgba(96, 165, 250, 0.26);
  animation: globeBreath 4.6s ease-in-out infinite alternate;
}
@keyframes globeBreath {
  from {
    transform: scale(1);
  }
  to {
    transform: scale(1.045);
  }
}

.globe-card-title {
  margin: 0;
  font-size: 19px;
  font-weight: 600;
  letter-spacing: 0.06em;
  color: #eaf2ff;
}
.globe-card-sub {
  margin: 10px 0 0;
  max-width: 440px;
  font-size: 12.5px;
  line-height: 1.7;
  color: #8ba3c7;
}

/* ---- 进度表达：轻字重大号等宽百分比 + 2~3px 细进度条（带流光扫过） ---- */
.globe-progress-value {
  display: flex;
  align-items: baseline;
  gap: 3px;
  margin: 24px 0 14px;
  color: #f2f7ff;
}
.globe-percent {
  font-size: 34px;
  font-weight: 300;
  line-height: 1;
  letter-spacing: 0.01em;
  font-variant-numeric: tabular-nums;
  font-feature-settings: 'tnum' 1;
}
.globe-percent-unit {
  font-size: 15px;
  font-weight: 400;
  color: #8fb2e0;
}
.globe-progress {
  position: relative;
  width: min(360px, 84vw);
  height: 3px;
  border-radius: 999px;
  background: rgba(126, 172, 240, 0.16);
  overflow: hidden;
}
.globe-progress-fill {
  position: relative;
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #2f6fe0, #7cc0ff 72%, #cbe6ff);
  /* ★ 这里**刻意没有** transition：width 过渡不能合成加速、走主线程动画时间线，
     而加载期主线程正忙着下 90MB 贴图 / 建场景，过渡根本推不动 —— A/B 对照实测
     （oneoff/_loader_ab.py，同机同代码只差这一条）带过渡时数字 100% 而条只有 18%、
     最大偏差 82.00%，去掉后 0.00%。现在条宽直接 = 显示值（与百分比同一个整数），
     平滑由 JS 侧的 rAF 缓动负责，两者结构上不可能再对不上。 */
  overflow: hidden;
}
/* 流光：2s 无限扫过（只动 transform） */
.globe-progress-bar {
  position: absolute;
  inset: 0;
  background-image: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.55), transparent);
  transform: translate3d(-100%, 0, 0);
  animation: globeShimmer 2s linear infinite;
}
@keyframes globeShimmer {
  from {
    transform: translate3d(-100%, 0, 0);
  }
  to {
    transform: translate3d(100%, 0, 0);
  }
}
.globe-progress-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  width: min(360px, 84vw);
  min-height: 16px;
  margin-top: 9px;
  font-size: 11.5px;
  color: #7f9dc7;
}
/* 阶段文案：相邻阶段切换时 200ms 淡入淡出 */
.globe-stage-slot {
  position: relative;
  display: inline-flex;
  min-width: 118px;
  text-align: left;
}
.globe-stage-label {
  display: inline-block;
  transition: opacity 0.2s ease;
}
.globe-stage-enter-active,
.globe-stage-leave-active {
  transition: opacity 0.2s ease;
}
.globe-stage-enter-from,
.globe-stage-leave-to {
  opacity: 0;
}
.globe-ellipsis {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  direction: rtl;
  max-width: 62%;
}

/* ---- 错误态：同一套视觉语言，只有「重试」一个按钮 ---- */
.globe-retry {
  margin-top: 22px;
}
.globe-btn {
  padding: 9px 22px;
  border-radius: 999px;
  border: 1px solid rgba(140, 180, 255, 0.26);
  background: rgba(19, 30, 50, 0.86);
  color: #dce7fb;
  font-family: inherit;
  font-size: 13px;
  cursor: pointer;
  transition: background 0.18s ease, border-color 0.18s ease, transform 0.18s ease;
}
.globe-btn:hover {
  background: rgba(32, 50, 82, 0.94);
}
.globe-btn-primary {
  background: linear-gradient(135deg, #2563eb, #3b82f6);
  border-color: rgba(120, 170, 255, 0.55);
  color: #fff;
  font-weight: 600;
  box-shadow: 0 8px 26px rgba(37, 99, 235, 0.35);
}
.globe-btn-primary:hover {
  transform: translateY(-1px);
}
.globe-overlay-error .globe-sky {
  background:
    radial-gradient(48% 40% at 50% 14%, rgba(150, 74, 40, 0.22), rgba(6, 12, 26, 0) 72%),
    radial-gradient(70% 62% at 50% 52%, rgba(8, 16, 32, 0) 42%, rgba(4, 3, 6, 0.84) 100%),
    linear-gradient(180deg, #140d16 0%, #08060c 58%, #030204 100%);
}
.globe-overlay-error .globe-orb-halo {
  background: radial-gradient(
    circle at 50% 50%,
    rgba(255, 168, 100, 0.3),
    rgba(255, 130, 60, 0.12) 46%,
    rgba(120, 50, 0, 0) 72%
  );
}
.globe-overlay-error .globe-orb-core {
  background: radial-gradient(circle at 50% 34%, rgba(255, 156, 86, 0.26), rgba(24, 14, 8, 0.92) 70%);
  border-color: rgba(255, 186, 128, 0.34);
  box-shadow: inset 0 0 26px rgba(255, 156, 86, 0.22);
}
.globe-overlay-error .globe-orb-ring-outer {
  border-color: rgba(255, 196, 146, 0.4);
}
.globe-overlay-error .globe-orb-ring-outer::after {
  background: #ffe0c2;
  box-shadow: 0 0 10px 2px rgba(255, 178, 112, 0.7);
}
.globe-overlay-error .globe-orb-ring-inner {
  border-color: rgba(255, 196, 146, 0.14);
  border-top-color: rgba(255, 214, 178, 0.6);
}

/* ---- 无障碍：用户要求「减少动态效果」时关掉全部动画，保留静态观感 ---- */
@media (prefers-reduced-motion: reduce) {
  .globe-overlay,
  .globe-overlay *,
  .globe-overlay *::before,
  .globe-overlay *::after {
    animation: none !important;
    transition-duration: 0.001s !important;
  }
}

.globe-mono {
  font-family: ui-monospace, 'SFMono-Regular', 'Cascadia Mono', Consolas, monospace;
  font-variant-numeric: tabular-nums;
}
</style>
