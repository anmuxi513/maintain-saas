/**
 * 主题 → 三维地图氛围联动（「地图也要暗色」）。
 *
 * 背景：引擎自带昼夜光照 —— `globe3d/app/systems/MapTimeSystem.ts` 按「地图时间 + 当前经纬度」
 * 用 SunCalc 算太阳高度，太阳在地平线以下时（`sunDirection.y >= 0`）走夜间分支：
 *   `lightIntensity = 0`、`ambientIntensity = 0.1`、光照方向 = 月亮，
 *   配合引擎自带的星空贴图（starmap0..5）与夜间窗光（`windowLightThreshold`）。
 * ⇒ **把地图时间设到夜间，地图自然就是暗的**，不需要改引擎的 systems / render / passes。
 *
 * 契约（勿随手改）：
 *   1. 唯一入口是 `syncGlobeAmbience(themeValue)`，由 `./useTheme.js` 的
 *      `setTheme / toggleTheme / initTheme`（以及系统主题监听）调用 —— 只有这一条路，
 *      避免「日志里改了主题但地图没变」。
 *   2. 引擎侧只碰**官方写入口**，分两级尽早介入：
 *      a. 一等 `getGlobeUI().atoms` 可用（`actions` 还没就绪也行）就用状态原子写
 *         `mapTimeMode` / `mapTimeMultiplier` / `mapTime`（`atoms` 就是引擎 UI 状态的写入口，
 *         `UISystem` 读同一份字段）；
 *      b. `getGlobeActions()` 就绪后再补一次 `setTime(ms)` 兜底。
 *      **不** 直接 import 引擎内部模块，也不碰任何 system / pass。
 *   3. 暗色 = 冻结在「当地夜间」；浅色 = 还原切暗前的 `mapTime` + `mapTimeMultiplier` + `mapTimeMode`。
 *   4. 幂等：同一主题重复应用 = 没有任何写入（`appliedTheme` 门控）；引擎未 boot 时先轮询等待。
 *      **再断言**：应用后 +0.5s / +1.5s / +3s 各复查一次（共 3 次，有上限、不循环）——
 *      引擎自身初始化/别处 UI 可能把值改回去，被改回就按快照语义重写一遍。
 *   5. 2D（Slippy 俯视，`NavigationMode.Slippy = 2`）走 OSM 栅格瓦片，昼夜光照**不生效** ⇒
 *      额外给 `#canvas` 加 `globe-dim-2d` 类做轻度 CSS 暗化（样式在
 *      `styles/globe-2d-dim.css`，由 main.js 全局引入）；3D 与浅色下**必须完全移除**该类。
 */
import { watch } from 'vue'

import { getGlobeActions, getGlobeUI } from '../../globe3d/bridge/globeBridge'

// ---------------------------------------------------------------------------
// 常量
// ---------------------------------------------------------------------------

/**
 * 夜间锚点：本机时区「当天 23:30」。
 * 选 23:30 而不是 00:00，是为了留在「当天」（跨零点会让人以为时间跑到了明天）。
 */
const NIGHT_ANCHOR_HOUR = 23.5

/** 锚点不满足夜间条件时的搜索步长（分钟） */
const SEARCH_STEP_MINUTES = 30

/** 单方向最大搜索步数：48 × 30min = 24h（再找不到就说明这个纬度没有夜） */
const SEARCH_MAX_STEPS = 48

/**
 * 「够黑」的阈值：太阳高度 < -6°（民用暮光结束）。
 * 只要求 `< 0` 的话，日落后 1 分钟（高度 -0.3°）也算「夜间」，
 * 但引擎这时只有 `windowLightThreshold ≈ 0.2`、天空还很亮，看着不像夜景。
 * -6° 时窗光阈值已到 0.72 左右，星空与窗光都能出来。
 */
const NIGHT_ALTITUDE_LIMIT_DEG = -6

/**
 * 验收口径里的两个演示点（经纬度取自代码/需求，不读运行时相机位置：
 * 引擎没有把相机经纬度暴露给前端，见报告「遗留风险」）。
 *   - 湖南长沙：`globeBridge.DEFAULT_START_POSITION`（主屏默认视角）
 *   - 卡塔尔多哈：卡塔尔演示页（`/#/qatar`）的路网所在城市
 */
const DEMO_SITES = [
  { name: 'changsha', lat: 28.2282, lon: 112.9388 },
  { name: 'doha', lat: 25.2854, lon: 51.531 }
]

/** 冻结时间用的倍率（0 = 暂停；`GlobeView.vue` 的时间流速按钮里也是这个值） */
const FROZEN_MULTIPLIER = 0

/** 「跟随真实时间」的默认状态（`UISystem.ts` 的 state 初值：multiplier = 1、mode = 0 = Dynamic） */
const DEFAULT_MULTIPLIER = 1
const DEFAULT_TIME_MODE = 0

/** 引擎未就绪时的等待节奏与上限：200ms × 1500 = 300s（大屏加载 90MB 贴图实测约 30~60s，留足余量） */
const WAIT_INTERVAL_MS = 200
const WAIT_MAX_TICKS = 1500

/**
 * 应用后的「再断言」时刻（毫秒，相对应用成功那一刻）。
 * 三次之后**绝不再复查** —— 用户随后自己改时间流速/模式是正当操作，不能被我们反复改回去。
 */
const REASSERT_DELAYS_MS = [500, 1500, 3000]

/**
 * 2D 暗化：加在引擎 canvas **元素本身**上的类名（不加在宿主容器上，
 * 否则会连带影响浮层/子元素）。数值取自引擎 `NavigationMode`（ControlsSystem.ts:26）：
 * 0 = Ground（近景 3D）、1 = Free（自由视角，也是 3D）、2 = Slippy（栅格俯视 2D）。
 */
const DIM_CLASS_NAME = 'globe-dim-2d'
const NAV_MODE_SLIPPY = 2

// ---------------------------------------------------------------------------
// 模块状态
// ---------------------------------------------------------------------------

/** 期望主题（最近一次请求；轮询就绪后按它应用） */
let desiredTheme = 'light'

/** 已经写进引擎的主题（幂等门控；null = 本次会话还没管过引擎） */
let appliedTheme = null

/** 切暗前的快照（与引擎状态一一对应，切回浅色按它还原） */
let snapshot = null

/** 最近一次写入引擎的夜间时刻（诊断用） */
let lastNightTime = null

/** 最近一次真正写入引擎的时间戳（诊断用：验收看"多早生效"） */
let appliedAt = null

/** 再断言：已复查次数 / 因发现被改回而重写的次数（都有上限） */
let reassertChecks = 0
let reasserts = 0

/** 本次暗色应用的令牌 + 待执行的再断言定时器（令牌不匹配的回调直接作废） */
let applyToken = 0
let reassertTimers = []

/** `navigationMode` 的监听器只绑一次（首份 atoms 到手时绑） */
let modeWatcherBound = false

/** 等待引擎就绪的定时器 */
let waitTimer = null
let waitTicks = 0

/** 串行化应用链：避免「暗 → 浅 → 暗」快点时两次应用交错 */
let chain = Promise.resolve()

// ---------------------------------------------------------------------------
// 引擎读写
// ---------------------------------------------------------------------------

/**
 * 一级就绪：引擎的 UI 状态原子可用（`UISystem.postInit → updateDOM()` 里 `VueUI.update()` 一步到位）。
 * 这是**最早的**写入口 —— 比 `bootGlobe()` 的 promise resolve、比画面出来都早。
 */
const engineAtoms = () => getGlobeUI()?.atoms ?? null

/** 二级就绪：官方 action 也可用了（写时间用它，语义最正） */
const engineActions = () => getGlobeActions()

/** 两级写入口的合体；`actions` 可能为 null（见 engineAtoms 注释） */
const engineHandles = () => {
  const atoms = engineAtoms()

  return atoms ? { atoms, actions: engineActions() } : null
}

/**
 * 写地图时间：优先走官方 action `setTime(ms)`；actions 还没就绪时直接写 `mapTime` 原子
 * ——两者最终都是 `UISystem.setStateFieldValue('mapTime', ms)`，完全等价，只是时机更早。
 */
const writeMapTime = (handles, timestamp) => {
  if (handles.actions?.setTime) {
    handles.actions.setTime(timestamp)
  } else {
    handles.atoms.mapTime.set(timestamp)
  }
}

/**
 * 取两级入口，并顺手做一次性绑定（监听 `navigationMode`，2D↔3D 切换即时刷新暗化）。
 * 幂等：绑定只做一次；引擎未就绪返回 null。
 */
const bindEngineOnce = () => {
  const handles = engineHandles()

  if (handles) {
    bindNavigationModeWatcher(handles.atoms)
  }

  return handles
}

const readAtomNumber = (atom, fallback) => {
  const value = Number(atom?.value)

  return Number.isFinite(value) ? value : fallback
}

/**
 * 读地图时间（毫秒时间戳）。
 * 引擎初值是 `Date.now()`（UISystem.ts:30），正常不会是 0；这里把 0 / 非数值都当成
 * "读不到" → 用当前真实时间，避免万一读到 0 时还原出一个 1970 年的时间。
 */
const readMapTime = (atom) => {
  const value = Number(atom?.value)

  return Number.isFinite(value) && value > 0 ? value : Date.now()
}

/** 记下切暗前的引擎状态（时间 / 流速 / 时间模式） */
const readEngineState = (atoms) => ({
  time: readMapTime(atoms.mapTime),
  multiplier: readAtomNumber(atoms.mapTimeMultiplier, DEFAULT_MULTIPLIER),
  mode: readAtomNumber(atoms.mapTimeMode, DEFAULT_TIME_MODE),
  takenAt: Date.now()
})

// ---------------------------------------------------------------------------
// 夜间时刻计算（SunCalc 校验 + 有界搜索）
// ---------------------------------------------------------------------------

/** suncalc 是引擎已有的依赖；用动态 import，只有真要切暗时才拉进浏览器 */
let sunCalcPromise = null

const loadSunCalc = () => {
  if (!sunCalcPromise) {
    sunCalcPromise = import('suncalc')
      .then((module) => module?.default ?? module)
      .catch(() => null)
  }

  return sunCalcPromise
}

/** 某时刻在某点的太阳高度（度）；算不出来返回 null */
const sunAltitudeDeg = (SunCalc, timestamp, site) => {
  try {
    const { altitude } = SunCalc.getPosition(new Date(timestamp), site.lat, site.lon)
    const value = Number(altitude) * (180 / Math.PI)

    return Number.isFinite(value) ? value : null
  } catch (error) {
    return null
  }
}

/** 两个演示点是否都「够黑」 */
const isNightAtDemoSites = (SunCalc, timestamp) =>
  DEMO_SITES.every((site) => {
    const altitude = sunAltitudeDeg(SunCalc, timestamp, site)

    return altitude !== null && altitude < NIGHT_ALTITUDE_LIMIT_DEG
  })

/** 锚点：本机时区「当天 23:30」（用本地年月日构造，跨月/跨年/夏令时都由 Date 处理） */
export const nightAnchorTime = (now = Date.now()) => {
  const date = new Date(now)
  const startOfDay = new Date(date.getFullYear(), date.getMonth(), date.getDate(), 0, 0, 0, 0).getTime()

  return startOfDay + NIGHT_ANCHOR_HOUR * 3600 * 1000
}

/**
 * 解析「当地夜间」时刻（毫秒时间戳）。
 *
 * 步骤：
 *   1. 取锚点 = 本机时区当天 23:30；
 *   2. 用 SunCalc 校验**两个演示点**是否都低于 -6°；
 *   3. 不合格就从锚点**向两侧**按 30 分钟步进（各最多 24h），取最近一个合格的时刻
 *      —— 双向是因为「浏览器时区 ↔ 演示点当地」未必同向（例如欧洲浏览器看多哈时，
 *      合格时刻在锚点之前）。
 *   4. 极端情况（如极昼）找不到，就用未校验的锚点并打印告警。
 *
 * 之所以校验两个点而不是「当前相机所在点」：相机经纬度不在前端可见范围里（见报告），
 * 而主屏（长沙）与卡塔尔页（多哈）共用同一个引擎、同一份主题状态，两个点都成立才算稳。
 */
export const resolveNightTime = async (now = Date.now()) => {
  const anchor = nightAnchorTime(now)
  const SunCalc = await loadSunCalc()

  if (!SunCalc) {
    // suncalc 拉不下来（离线/被摇掉）：退回未校验的锚点，仍然是「当天 23:30」
    return anchor
  }

  if (isNightAtDemoSites(SunCalc, anchor)) {
    return anchor
  }

  for (let step = 1; step <= SEARCH_MAX_STEPS; step++) {
    const offset = step * SEARCH_STEP_MINUTES * 60000

    if (isNightAtDemoSites(SunCalc, anchor + offset)) {
      return anchor + offset
    }

    if (isNightAtDemoSites(SunCalc, anchor - offset)) {
      return anchor - offset
    }
  }

  console.warn('[globe-ambience] 两个演示点没有同时入夜的时刻（极昼？），回退到当天 23:30 锚点')

  return anchor
}

// ---------------------------------------------------------------------------
// 应用 / 还原
// ---------------------------------------------------------------------------

/**
 * 把引擎切到夜间：冻结时间（倍率 0）+ 时间模式回到 Dynamic + 时刻设到夜间。
 * 写入顺序：模式 → 倍率 → 时刻 —— 先把时间冻住，最后一笔写时刻，中间不会有一帧把时间带跑。
 * （`timeMode` 必须是 Dynamic(0)：静态光照预设下 `MapTimeSystem` 用的是固定光照，改时间没用。）
 * @param reasserting true = 本次是「再断言」发现被改回后的重写，不重取快照、不重新排再断言
 */
const applyNightToEngine = (handles, nightTime, reasserting = false) => {
  const { atoms } = handles

  if (!snapshot) {
    snapshot = readEngineState(atoms)
  }

  atoms.mapTimeMode.set(DEFAULT_TIME_MODE)
  atoms.mapTimeMultiplier.set(FROZEN_MULTIPLIER)
  writeMapTime(handles, nightTime)

  lastNightTime = nightTime
  appliedAt = Date.now()

  if (reasserting) {
    reasserts += 1
  } else {
    scheduleReasserts()
  }
}

/**
 * 还原到切暗前的状态。
 * `mapTime` 按「若没被冻结会走到哪里」推进：`保存值 + 冻结时长 × 保存的倍率`
 *   - 倍率 0（切暗前用户就暂停了）→ 正好等于保存值，逐字还原；
 *   - 倍率 1（跟随真实时间）→ 等于真实当前时间，不会因为冻结了几小时而让太阳位置偏几小时；
 *   - 倍率 600（加速）→ 等于它本来会跑到的地方。
 * `mapTimeMode` / `mapTimeMultiplier` 都按快照原样写回，用户原来的「时间流速」设置不丢。
 * @returns 是否真的写了引擎（false = 引擎里本来就没有需要还原的东西）
 */
const restoreLightOnEngine = (handles) => {
  const { atoms } = handles
  const saved = snapshot

  snapshot = null
  // 浅色下再也不能有任何"稍后把时间改回夜间"的定时器（否则会与用户的操作打架）
  cancelReasserts()

  if (saved) {
    const elapsed = Math.max(0, Date.now() - saved.takenAt)

    atoms.mapTimeMode.set(saved.mode)
    atoms.mapTimeMultiplier.set(saved.multiplier)
    writeMapTime(handles, saved.time + elapsed * saved.multiplier)

    return true
  }

  // 没有快照（本次会话从未冻结过）→ 回到「跟随真实时间」的默认行为，
  // 而不是硬设某个白天时刻。倍率不是 0 说明时间本来就在走，那就什么都不碰
  // （否则会把 localStorage 里记着的「静态光照预设」等用户偏好冲掉）。
  if (readAtomNumber(atoms.mapTimeMultiplier, DEFAULT_MULTIPLIER) !== FROZEN_MULTIPLIER) {
    return false
  }

  atoms.mapTimeMode.set(DEFAULT_TIME_MODE)
  atoms.mapTimeMultiplier.set(DEFAULT_MULTIPLIER)
  writeMapTime(handles, Date.now())

  return true
}

// ---------------------------------------------------------------------------
// 再断言（应用后有限次复查，被改回就重写）
// ---------------------------------------------------------------------------

const cancelReasserts = () => {
  for (const timer of reassertTimers) clearTimeout(timer)

  reassertTimers = []
  applyToken += 1
}

/**
 * 排 3 次复查（+0.5s / +1.5s / +3s，见 REASSERT_DELAYS_MS）。
 * 为什么需要：刷新时引擎自身的初始化（以及任何别处对 `mapTimeMultiplier` 的写入）
 * 可能把我们已经写好的值改回去 —— 那就是"切一下才变暗"的成因。
 * 上限：一次应用最多 3 次复查，每次最多重写 1 遍；令牌不匹配 / 主题已变浅色 → 直接作废。
 */
const scheduleReasserts = () => {
  cancelReasserts()

  const token = applyToken

  for (const delay of REASSERT_DELAYS_MS) {
    reassertTimers.push(setTimeout(() => reassertNightIfDrifted(token), delay))
  }
}

/**
 * 复查 `mapTime` 是否仍是我们写的夜间时刻、`mapTimeMultiplier` 是否仍为 0、模式是否仍为 Dynamic；
 * 任一被改回就按同一套语义重写一遍（幂等：值本来就对时零写入）。
 */
const reassertNightIfDrifted = (token) => {
  if (token !== applyToken || desiredTheme !== 'dark') return

  const handles = engineHandles()

  if (!handles) return

  reassertChecks += 1

  const { atoms } = handles
  const time = readAtomNumber(atoms.mapTime, 0)
  const multiplier = readAtomNumber(atoms.mapTimeMultiplier, DEFAULT_MULTIPLIER)
  const mode = readAtomNumber(atoms.mapTimeMode, DEFAULT_TIME_MODE)
  const drifted = time !== lastNightTime
    || multiplier !== FROZEN_MULTIPLIER
    || mode !== DEFAULT_TIME_MODE

  if (!drifted) return

  console.warn('[globe-ambience] 夜间状态被改回，重写一次', {time, multiplier, mode})
  applyNightToEngine(handles, lastNightTime, true)
}

// ---------------------------------------------------------------------------
// 2D（Slippy 俯视）轻度暗化：只加在 #canvas 元素上
// ---------------------------------------------------------------------------

/** 当前引擎导航模式（0/1 = 3D，2 = Slippy 2D）；读不到返回 null */
const currentNavigationMode = () => {
  const atoms = engineAtoms()
  const mode = Number(atoms?.navigationMode?.value)

  return Number.isFinite(mode) ? mode : null
}

/**
 * 2D + 暗色 ⇒ 给 `#canvas` 加 `globe-dim-2d`（样式在 styles/globe-2d-dim.css）；
 * 其它任何情况（3D / 浅色 / 拿不到 canvas）⇒ 移除，保证没有残留滤镜。
 * 只作用于 canvas **元素本身**：HUD 浮层是它的兄弟节点，不受影响。
 */
const updateCanvasDim = () => {
  if (typeof document === 'undefined') return

  const canvas = document.getElementById('canvas')

  if (!canvas) return

  const want = desiredTheme === 'dark' && currentNavigationMode() === NAV_MODE_SLIPPY

  canvas.classList.toggle(DIM_CLASS_NAME, want)
}

/** canvas 上当前是否带着暗化类（`state().dim2d` 用它，以 DOM 为准） */
const isCanvasDimmed = () => {
  if (typeof document === 'undefined') return false

  return !!document.getElementById('canvas')?.classList.contains(DIM_CLASS_NAME)
}

/** 监听引擎的 `navigationMode`（2D↔3D 切换即时生效）；只绑一次 */
const bindNavigationModeWatcher = (atoms) => {
  if (modeWatcherBound) return

  modeWatcherBound = true

  try {
    // 读 SyncedAtom 内部的 shallowRef ⇒ 依赖被 watch 追踪到；值不变时引擎不会触发
    watch(() => atoms.navigationMode?.value, updateCanvasDim)
  } catch (error) {
    // 极端环境（无 Vue 响应式）：退回"每次主题同步时刷新一次"
    console.warn('[globe-ambience] 监听导航模式失败，将只在主题切换时刷新 2D 暗化', error)
  }

  updateCanvasDim()
}

// ---------------------------------------------------------------------------
// 调度：串行应用 + 引擎就绪轮询
// ---------------------------------------------------------------------------

const stopWaiting = () => {
  if (waitTimer === null) return

  clearInterval(waitTimer)
  waitTimer = null
}

/**
 * 引擎还没 boot（`bootGlobe` 是异步的，主题初始化通常先发生）时的兜底：
 * 每 200ms 探一次 `getGlobeUI().atoms`（**一级就绪**，不等 actions），就绪就应用一次当前主题；
 * 最多 1500 次（300s）后放弃并告警 —— 之后用户再切主题仍会重新走一遍。
 */
const startWaiting = () => {
  if (waitTimer !== null) return

  waitTicks = 0
  waitTimer = setInterval(() => {
    waitTicks += 1

    if (engineAtoms()) {
      stopWaiting()
      requestApply()

      return
    }

    if (waitTicks >= WAIT_MAX_TICKS) {
      stopWaiting()
      console.warn(
        `[globe-ambience] 等待三维引擎就绪超过 ${(WAIT_INTERVAL_MS * WAIT_MAX_TICKS) / 1000}s，放弃本次应用（切主题时会重试）`
      )
    }
  }, WAIT_INTERVAL_MS)
}

/** 应用循环：反复向「当前期望主题」收敛；期间主题又变了就重来（最多 8 轮，防死循环） */
const applyPendingTheme = async () => {
  for (let guard = 0; guard < 8; guard++) {
    const target = desiredTheme

    if (appliedTheme === target) {
      return
    }

    const handles = bindEngineOnce()

    if (!handles) {
      startWaiting()

      return
    }

    if (target === 'dark') {
      const nightTime = await resolveNightTime()

      // 等 suncalc / 算时刻期间用户可能又切回浅色了 → 别再把引擎设成夜间
      if (desiredTheme !== target) {
        continue
      }

      const refreshed = bindEngineOnce()

      if (!refreshed) {
        startWaiting()

        return
      }

      applyNightToEngine(refreshed, nightTime)
    } else {
      restoreLightOnEngine(handles)
    }

    updateCanvasDim()
    appliedTheme = target
    stopWaiting()

    return
  }
}

const requestApply = () => {
  chain = chain
    .then(applyPendingTheme)
    .catch((error) => {
      console.warn('[globe-ambience] 应用地图氛围失败', error)
    })
}

/**
 * 唯一入口：把主题同步到三维地图氛围。
 * - `'dark'` → 地图时间冻到当地夜间（天空 / 光照 / 窗光变成夜景）
 * - 其它   → 还原切暗前的状态（或回到「跟随真实时间」）
 *
 * 幂等（同一主题重复调用不写引擎）、可重复切换（每次切暗都重新取快照）、
 * 引擎未就绪时挂轮询等就绪后补一次。**同步返回**当前已生效的主题（可能还没应用完）。
 */
export const syncGlobeAmbience = (themeValue) => {
  const next = themeValue === 'dark' ? 'dark' : 'light'

  if (next !== desiredTheme) {
    desiredTheme = next
  }

  // 浅色下先把 2D 暗化撤掉（无论引擎状态如何，绝不留残留滤镜）
  if (desiredTheme !== 'dark') {
    updateCanvasDim()
  }

  // 首次同步（引擎从未被本模块管过）不需要「还原」，避免把引擎启动时读到的
  // localStorage 偏好（例如静态光照预设）当成需要改的东西。
  if (appliedTheme === null && desiredTheme === 'light') {
    appliedTheme = 'light'

    return appliedTheme
  }

  if (!bindEngineOnce()) {
    startWaiting()

    return appliedTheme
  }

  requestApply()

  return appliedTheme
}

/** 诊断 / 自检用：当前联动状态（只读快照） */
export const getGlobeAmbienceState = () => ({
  desiredTheme,
  appliedTheme,
  waiting: waitTimer !== null,
  waitTicks,
  lastNightTime,
  /** 最近一次真正写入引擎的时间戳（验收用：看「多早生效」） */
  appliedAt,
  /** 再断言：已复查次数（上限 3）/ 因发现被改回而重写引擎的次数 */
  reassertChecks,
  reasserts,
  /** 当前导航模式（0/1 = 3D、2 = Slippy 2D；引擎未就绪 = null） */
  navigationMode: currentNavigationMode(),
  /** canvas 上此刻是否带着 2D 暗化类（以 DOM 实际状态为准） */
  dim2d: isCanvasDimmed(),
  snapshot: snapshot ? { ...snapshot } : null
})

// dev 自检钩子（生产构建该分支被摇掉）：浏览器里可直接核对夜间时刻与太阳高度。
//   __globeAmbience.state()         → 当前联动状态
//   await __globeAmbience.nightTime()      → 将要使用的夜间时间戳
//   await __globeAmbience.altitudes(ts?)   → 两个演示点在 ts（默认夜间时刻）的太阳高度（度）
try {
  if (import.meta.env?.DEV) {
    window.__globeAmbience = {
      sync: syncGlobeAmbience,
      state: getGlobeAmbienceState,
      nightTime: () => resolveNightTime(),
      altitudes: async (timestamp) => {
        const SunCalc = await loadSunCalc()

        if (!SunCalc) return null

        const at = Number.isFinite(timestamp) ? timestamp : lastNightTime ?? nightAnchorTime()

        return DEMO_SITES.map((site) => ({
          ...site,
          altitude: sunAltitudeDeg(SunCalc, at, site)
        }))
      }
    }
  }
} catch (error) {
  // 非 Vite 环境（例如 tsc 直接跑）：忽略
}

// ---------------------------------------------------------------------------
// 2D（Slippy 俯视）为什么需要单独暗化
//
// 2D = Slippy 俯视（相机距离 > Config.MaxCameraDistance 4000），画面是 OSM **栅格瓦片**，
// 由独立的瓦片渲染通路出图，**不经过** MapTimeSystem 的昼夜光照
// （GBufferPass / ShadingPass 的 sunDirection、windowLightThreshold 都用不到它）
// ⇒ 只设夜间时间对 2D 完全没用，暗色主题下 2D 地图仍然是亮的。
//
// 处理方式：**只在「暗色 + 2D」两个条件同时成立时**，给引擎 canvas **元素本身**
// 加 `globe-dim-2d` 类（`updateCanvasDim()`），样式在 `styles/globe-2d-dim.css`：
//   - 判据是引擎自己的 `atoms.navigationMode === NavigationMode.Slippy(2)`，
//     并由 `watch(() => atoms.navigationMode.value)` 驱动 ⇒ 切模式立即生效；
//   - 类加在 `#canvas` 上而不是宿主容器上：HUD 浮层是它的兄弟节点，不会被连带滤暗，
//     画布被卡塔尔页搬进 `.qd-map` 时类也跟着元素走；
//   - 任何其它情况（3D / 浅色主题 / 引擎未就绪）都会 `classList.remove` —— 无残留滤镜；
//   - 想整体关掉这个效果：删掉 main.js 里那一行 import 即可（过滤器随之消失，
//     类的添加/移除本身无副作用）。
// ---------------------------------------------------------------------------
