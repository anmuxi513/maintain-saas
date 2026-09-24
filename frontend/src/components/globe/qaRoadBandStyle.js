/**
 * 卡塔尔路网色带（`qa_road_segment` 真几何）的**共享显示口径**：宽度分层 + 常态/选中透明度
 * + 贴地抬升 + 选中提亮。演示大屏 `/#/screen`（`components/qatardemo/useQatarLayers.js`）
 * 与后台各页的底图路网**共用这一份**。
 *
 * ---------------------------------------------------------------------------
 * ★ 为什么单独抽出来（改动前先读）
 * ---------------------------------------------------------------------------
 * 同一个卡塔尔路网层被两条路径各铺一遍（主屏走 `useCockpit.syncOverlay()`，大屏走图层开关的
 * 替换式重推），原来两份代码各自持有一套宽度/透明度常量，已经漂移过一次：
 * 选中透明度主屏是 0.92、卡塔尔演示那份还停在 0.88；宽度主屏已按真实等级分层 6~9 m、
 * 卡塔尔演示那份仍是统一 6 m 且**没有 `shape`**（于是看不到圆角带、看不到选中脉冲）。
 * 几何口径的漂移代价写在 `globeRibbonGeom.js` 文件头；这里漂移的代价是"同一块屏上两套路网
 * 胖瘦/明暗不一，且演示大屏拿不到引擎新落地的圆点/圆角带语义"。
 *
 * ⚠️ 现状与收敛动作（本文件落地时的情况，必须如实记录）：
 *   · `useCockpit.js` 里那份**同名私有常量**（`QA_CLASS_WIDTH_M` / `QA_ROAD_WIDTH_UNKNOWN_M`
 *     / `QA_BRANCH_WIDTH_SCALE` / `qaRoadWidthM` / `QA_ROAD_ALPHA` / `QA_ROAD_SELECT_ALPHA` /
 *     `HEAT_SELECT_LIGHTEN` / `ROAD_BAND_LIFT_M`）在本次改动时**还不能删** —— 那个文件由另一
 *     路在改，本任务禁止触碰。所以库里暂时有**两份数值相同**的常量（主屏私有那份 + 本模块）。
 *   · 收敛只剩一步（留给主屏那条线）：删掉 `useCockpit.js` 里那 6 个常量与 `qaRoadWidthM`，
 *     改成 `import { qaRoadWidthM, QA_ROAD_ALPHA, QA_ROAD_SELECT_ALPHA,
 *     QA_ROAD_SELECT_LIGHTEN, QA_ROAD_BAND_LIFT_M } from './qaRoadBandStyle'`。
 *   · 本模块每条常量都标注了它对应的 useCockpit 侧名字，取值**逐项相同**（见下面的 `= ` 标注）。
 *
 * ★ 数据口径（**只读后端真字段，前端不编造等级**）
 *   `QA_CLASS_WIDTH_M` 的键 = 后端真几何里的 `highway`（Ashghal GeoPackage 的道路等级）取值；
 *   支线降档用的是真字段 `is_branch`。两者都取不到时回落到 `QA_ROAD_WIDTH_UNKNOWN_M` = 6 m
 *   （= 改造前的统一口径）。
 *   实测（`GET /qa/road-segments` 全量 1020 段）：`highway` = unclassified 660 / tertiary 331 /
 *   tertiary_link 12 / primary_link 9 / residential 3 / motorway_link 2 / primary 2 / trunk_link 1，
 *   `is_branch` 为真的 604 段；加权平均带宽 ≈ 6.6 m（改造前统一 6 m，+10%），
 *   所以"面状覆盖"的整体观感不变，变的是**等级层次**。
 *   `width_m`（实测 1020 段全在 3.09~3.70 m，均值 3.43）**只作业务字段带下去，不参与显示宽度**：
 *   它是单车道级的量测值、档间差异 < 20%，既分不出等级，又比 2D 栅格下限还细。
 */

/**
 * 道路等级 → 带宽（米）。键取 `highway` 的小写原值（后端真字段，不做任何归一/猜测）。
 * 区间 6~9 m 的依据：下限贴着既有 6 m（12000 m 视距下 6 m ≈ 0.6 px，接近 2D 栅格化极限，
 * 再细会断成虚线），上限给主干/立交放射道 9 m；3D 近景（2800 m ≈ 0.44 px/m）下
 * 6 vs 9 m 是 2.6 vs 4 px，层次一眼可见。
 * = useCockpit.QA_CLASS_WIDTH_M
 */
export const QA_CLASS_WIDTH_M = {
  motorway: 9, motorway_link: 9, trunk: 9, trunk_link: 9,
  primary: 9, primary_link: 9, secondary: 8, secondary_link: 8,
  tertiary: 7, tertiary_link: 7,
  residential: 6.5, living_street: 6.5,
  unclassified: 6, service: 6, track: 6,
}

/** 等级字段缺失/未知时的回落宽度（= 改造前的统一口径）。= useCockpit.QA_ROAD_WIDTH_UNKNOWN_M */
export const QA_ROAD_WIDTH_UNKNOWN_M = 6

/** 支线（`is_branch === true`）在等级宽度基础上再收一档。= useCockpit.QA_BRANCH_WIDTH_SCALE */
export const QA_BRANCH_WIDTH_SCALE = 0.9

/**
 * 显示宽度相对等级表再放大的比例。
 * 等级表本身是「在地图上能看清」的显示宽，不是路面实测宽；近景下色带仍盖不满黑色路面，
 * 这里整体加宽到 1.44 倍（在原先显示宽上连续加宽两次 20%），让色带铺满路面。
 */
export const QA_ROAD_WIDTH_SCALE = 1.44

/**
 * 全路网同一显示宽度（米）。
 * 不再按 `highway` / `is_branch` 分档，避免相邻路段一粗一细。
 * 10 m ≈ 原先次干路加宽后的宽度，普通路和主干都用这一档。
 */
export const QA_ROAD_UNIFORM_WIDTH_M = 10

/**
 * 路段带宽（米）。参数保留是为了不改调用处，返回值与路段无关。
 */
export const qaRoadWidthM = () => QA_ROAD_UNIFORM_WIDTH_M

/**
 * 卡塔尔路网层的**数据上色板**（比主屏 `PCI_TIER_COLOR` 更饱和）。
 *
 * ★ 与 `useCockpit.PCI_TIER_COLOR` 的关系（改之前先读）：
 *   `PCI_TIER_COLOR` 那一份是三年前为 **hneg G55 的线状色带**调的，刻意压低了饱和度
 *   （原注释：「荧光原色压在路面上发'塑料感'，新值更像'染色'而不是'贴纸'」）。
 *   但卡塔尔这边是**面覆盖**（逐折线段铺满整条路），再叠低透明度 → 实测在深色底图上
 *   发灰、看不出档位差异，用户明确要求「不要显示成透明颜色，根据数据展示为彩色」。
 *   所以卡塔尔单独用这一份更饱和的色板，**不动 G55**（G55 仍走 `PCI_TIER_COLOR` + 线状 0.35）。
 *
 * ★ 第八轮（用户：「上色口径这里的数据渲染给我逐一核对…现在显示的不对」）：
 *   分数类口径（综合评分 / PCI / LCMS评分）改用**后端自己的 5 档等级**（优/良/中/次/差，
 *   JTG 5210），键名直接取 `qd.grade.*` 的词条名 —— 这样"地图色带 / 分档区间表 /
 *   等级分布卡"三处是同一套词汇、同一组断点，逐项核对时能一一对上。
 *   非分数口径（病害数 / 交通疏导）没有官方分档，仍是三档 `green/yellow/red`。
 *
 * 色相沿"绿 → 黄 → 橙 → 红"单调推进（优 → 差），五档之间的差距靠**明度 + 色相**一起拉开，
 * 保证在 10 m 带宽与半透明覆盖下仍能分档。
 */
export const QA_BAND_TIER_COLOR = {
  /* 分数类：JTG 5210 五档（优 / 良 / 中 / 次 / 差） */
  excellent: [0.09, 0.60, 0.28],
  good: [0.27, 0.78, 0.36],
  fair: [0.98, 0.76, 0.13],
  poor: [0.97, 0.47, 0.08],
  bad: [0.89, 0.19, 0.16],
  /* 非分数类：三档（病害数 / 交通疏导） */
  green: [0.13, 0.72, 0.36],
  yellow: [0.98, 0.75, 0.14],
  red: [0.90, 0.22, 0.18],
  unknown: [0.55, 0.60, 0.68],
}

/**
 * 路网面覆盖的透明度。
 *
 * ★2026-09-24（第八轮）复修：这里曾被改回 **0.30**，而"常态 α"在本项目的口径里**已经是 0.95**
 *   —— 依据有三处，互相印证：
 *     · `useCockpit.syncOverlay` 上方那条口径变更注释：「2026-09-21，用户明确要求
 *       **0.30 → 0.95** … 用户原话『不要显示成透明颜色，根据数据来展示为彩色』」；
 *     · `docs/大屏地图内容清单.md` §2.1 列的单一来源常量就是 `QA_ROAD_ALPHA(0.95)`；
 *     · 用户本轮原话「上色口径这里的数据渲染…现在显示的不对」——实测推送出来的
 *       `alpha = 0.3`，在浅色底图上把 5 档颜色冲成一片米白（截图核对）：
 *       切口径时地图几乎看不出变化，"按数据上色"等于没生效。
 *   所以常态恢复 **0.95**（面覆盖、饱和色，档位一眼可辨）；选中态仍是 1.0 + 提亮。
 *   ⚠️ 旧验收脚本 `local/backup/verify_qatar_demo.py` 里那条 `alpha === 0.30` 早已同步成
 *      「≥ 0.9」，改这里记得一起看验收。
 */
export const QA_ROAD_ALPHA = 0.95

/**
 * 选中路段的强调透明度：1.0（比常态更实，配合 `QA_ROAD_SELECT_LIGHTEN` 再提亮）。
 * = useCockpit.QA_ROAD_SELECT_ALPHA
 */
export const QA_ROAD_SELECT_ALPHA = 1

/** 选中要素的颜色提亮幅度（卡塔尔路网与 hneg 色带共用）。= useCockpit.HEAT_SELECT_LIGHTEN */
export const QA_ROAD_SELECT_LIGHTEN = 0.35

/**
 * 路网色带的贴地抬升（米）：4 → **0.4**（第七轮，用户口径「路网要贴合地面，不要悬空」）。
 *
 * 为什么原来 4 m：色带与地形/路面共面会 z-fighting，抬 4 m 是"远离地形"的粗放做法；
 *   但 4 m 在倾斜视角下有 **h/tan(pitch)** 的视差（pitch 45° ⇒ 4 m 的位置偏差），
 *   在 2800 m 近景（≈0.44 px/m）上就是 ~1.8 px 的横向错位 —— 就是用户说的"悬空感"。
 * 为什么 0.4 m 够：色带本来就是**贴着路面**画的（`sizeY = 0` 的贴地四边形），
 *   只要不与地形共面即可；0.4 m 的视差在近景下 ≈ 0.18 px（亚像素），
 *   同时仍然高于地形高度插值的抖动幅度（`groundY` 由地形插值给出，量级为分米），
 *   不会闪。**不要改成 0**：0 会与地形共面闪烁。
 *
 * ★ 层次口径变更：原来靠"抬升递增"分层（色带 4 < 病害点 6 < 巡游线 6 < 游标 8），
 *   第七轮**所有叠加层要素统一 0.4 m**（用户口径：地图内容里的图层都要贴合地面）。
 *   图层间的可辨性改由**颜色/尺寸/形状**区分（`shape` + 按档配色），不再用高度差。
 *   同屏层序因此不再依赖 lift，色带与点位在同一贴地高度上，渲染顺序由引擎的图元分组决定。
 * 两条路径（主屏 `useCockpit` / 卡塔尔演示 `useQatarLayers`）必须用同一个值。
 * = useCockpit.ROAD_BAND_LIFT_M
 */
export const QA_ROAD_BAND_LIFT_M = 0.4
