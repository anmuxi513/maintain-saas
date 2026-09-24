import {activeVueUI} from "~/app/ui/vueUIRegistry";
import type VueUI from "~/app/ui/VueUI";
import type UIActions from "~/app/ui/UIActions";
// 只做类型引用（编译后会被抹掉，不会把引擎静态拉进主包）
import type {OverlayFeatureParams} from "~/app/objects/OverlayLayer";
import type {FacilityFeature} from "~/app/facilities/FacilityInstances";

/**
 * Vue 前端 ↔ Streets GL 引擎 的唯一入口。
 *
 * 设计要点：
 * 1. 引擎是「import 即启动」的单例（streets-gl 的 App.ts 里 `export default new App`），
 *    且没有销毁接口，所以整个前端生命周期里只启动一次；这里用动态 import 把
 *    引擎（含 111 个 shader 与大量依赖）从主包中拆出去，后台页面首屏不受影响。
 * 2. 引擎通过 document.getElementById('canvas' | 'ui') 找节点，所以必须在 import 之前
 *    把节点建好。
 * 3. 离开大屏路由时用 setPaused(true) 暂停渲染循环，避免后台管理页面仍占满 GPU。
 */

export interface GlobeStartPosition {
	lat: number;
	lon: number;
	pitch: number;
	yaw: number;
	distance: number;
}

/**
 * 默认视角：湖南·长沙，**近景 3D 模式**（与源项目 Streets GL 的默认观感一致）。
 *
 * 引擎有两套导航器，切换阈值是 Config.MaxCameraDistance(4000)：
 *   - distance <= 4000 → Ground 导航器 = 近景 3D（倾斜 45°、有建筑/道路/地形）
 *   - distance >  4000 → Slippy 导航器 = 栅格俯视（OSM 影像，2D 观感）
 * 建筑/道路来自矢量瓦片服务 Config.TilesEndpointTemplate（tiles.streets.gl/vector/{z}/{x}/{y}），
 * 实测长沙 z16 瓦片 200（7~17KB/块），可正常出 3D 建筑。
 */
export const DEFAULT_START_POSITION: GlobeStartPosition = {
	lat: 28.2282,
	lon: 112.9388,
	pitch: 45,
	yaw: 0,
	distance: 2000
};

/**
 * ★2026-09-24：**卡塔尔演示大屏（`/#/screen`）的起始机位** —— 演示路网中心，近景 3D。
 *
 * 为什么必须有它（用户原话「为什么我的大屏第一次进去又是没有显示到卡塔尔」）：
 *   `DEFAULT_START_POSITION` 是**湖南长沙**（主屏 `/#/globe` 的默认视角），而引擎是**全局单例**、
 *   起始机位只在第一次 `bootGlobe()` 时用一次。直接打开 `/#/screen` 时若仍用长沙，画面会先落在
 *   湖南（且叠加层还没落图 ⇒ 一个要素都没有），要等演示自己的相机命令 `ensure3dView()` 到位才切到
 *   卡塔尔 —— 而 `ensure3dView()` 依赖 `getGlobeActions()`（引擎 UI 就绪才有），冷启动实测到
 *   28~30 s 才生效 ⇒ **前 30 秒整屏是湖南**，"第一次进大屏看不到卡塔尔"就是这么来的。
 *   现在引擎直接从卡塔尔的机位起步：tiles / 建筑 / 地形 / 叠加层从一开始就都在演示区域内。
 *
 * 数值来源（不手填）：`GET /api/v1/qa/road-list?granularity=road` 的 **8 条路 centroid 平均值**
 *   = `(25.1688, 51.4272)` —— 与 `useQatarDemo.ensure3dView()` 的开屏视点**同一个点**
 *   （那边是逐次从接口算，这里是同一个值的常量；两者必须一致，否则开屏会"先卡塔尔A、再跳到卡塔尔B"）。
 *   复核脚本：`local/脚本/research/compute_qatar_view_center.py`；pitch/distance 取 `VIEW_3D`。
 */
export const QATAR_START_POSITION: GlobeStartPosition = {
	lat: 25.1688,
	lon: 51.4272,
	pitch: 45,
	yaw: 0,
	distance: 2000
};

/** 3D 模式（近景、倾斜）参数 */
export const VIEW_3D = { pitch: 45, distance: 2000 };

/** 2D 模式（栅格俯视）参数：俯仰取引擎上限 89.99°，距离要大于 MaxCameraDistance(4000) */
export const VIEW_2D = { pitch: 89.99, distance: 12000 };

/**
 * 引擎 NavigationMode 的数值（ControlsSystem.ts:26）：
 * 0=Ground（近景 3D）、1=Free（自由视角，也是 3D）、2=Slippy（栅格 2D）。
 * 这里用常量重复定义而不是 import 引擎模块，避免把引擎静态拉进主包、破坏代码分割。
 */
export const NAV_MODE_GROUND = 0;
export const NAV_MODE_FREE = 1;
export const NAV_MODE_SLIPPY = 2;

export interface BootGlobeOptions {
	startPosition?: Partial<GlobeStartPosition>;
	paused?: boolean;
}

export class WebGL2UnsupportedError extends Error {
	public readonly code = 'webgl2-unsupported';

	public constructor() {
		super('当前浏览器不支持 WebGL2，无法渲染三维大屏');
		this.name = 'WebGL2UnsupportedError';
	}
}

interface EngineHandle {
	setPaused(paused: boolean): void;
	isPaused: boolean;
}

let engine: EngineHandle | null = null;
let bootPromise: Promise<void> | null = null;

export const isWebGL2Supported = (): boolean => {
	try {
		const canvas = document.createElement('canvas');

		return !!(canvas.getContext('webgl2') || canvas.getContext('webgl2', {failIfMajorPerformanceCaveat: false}));
	} catch (error) {
		return false;
	}
};

export const isGlobeBooted = (): boolean => engine !== null;

export const getGlobeUI = (): VueUI | null => activeVueUI.value;

export const getGlobeActions = (): UIActions | null => activeVueUI.value?.actions ?? null;

export const setGlobePaused = (paused: boolean): void => {
	if (engine) {
		engine.setPaused(paused);
	}
};

const ensureDomNodes = (host: HTMLElement): void => {
	if (!host.querySelector('#canvas')) {
		const canvas = document.createElement('canvas');

		canvas.id = 'canvas';
		canvas.setAttribute('tabindex', '-1');
		host.appendChild(canvas);
	}

	if (!host.querySelector('#ui')) {
		// 引擎会往这里挂 UI（原版是 React 根节点）；纯 Vue 版保留该节点以满足引擎契约，
		// 界面上真正渲染 HUD 的是 Vue 组件。
		const ui = document.createElement('div');

		ui.id = 'ui';
		host.appendChild(ui);
	}
};

const doBoot = async (host: HTMLElement, options: BootGlobeOptions): Promise<void> => {
	if (engine) {
		return;
	}

	if (!isWebGL2Supported()) {
		throw new WebGL2UnsupportedError();
	}

	ensureDomNodes(host);

	// 先改起始视角，再 import App（App 在 import 时就 new 了引擎并读取 Config）
	const {default: Config} = await import("~/app/Config");

	Config.StartPosition = {
		...Config.StartPosition,
		...options.startPosition
	};

	const {default: app} = await import("~/app/App");

	engine = app as unknown as EngineHandle;
	engine.setPaused(options.paused ?? false);
};

export const bootGlobe = (host: HTMLElement, options: BootGlobeOptions = {}): Promise<void> => {
	if (!bootPromise) {
		bootPromise = doBoot(host, options).catch(error => {
			// 失败后允许重试（例如用户换了浏览器/重试按钮）
			bootPromise = null;

			throw error;
		});
	}

	return bootPromise;
};

/**
 * 预留：彻底释放（当前引擎没有 teardown 接口，仅提供 WebGL 上下文丢失兜底）。
 * 正常流程不调用 —— 大屏组件常驻挂载，靠 setGlobePaused 控制渲染。
 */
export const loseGlobeContext = (): void => {
	const canvas = document.getElementById('canvas') as HTMLCanvasElement | null;
	const gl = canvas?.getContext('webgl2');

	gl?.getExtension('WEBGL_lose_context')?.loseContext();
};

// ---------------------------------------------------------------------------
// 业务叠加图层（病害点标记 + 路段热力覆盖）
//   实现在引擎里：app/render/passes/OverlayPass.ts + app/objects/OverlayLayer.ts
//   渲染方式：叠加层画到独立渲染附件，由 ScreenPass 无条件合成 ⇒ 3D 与 2D 两种模式都能看到
//   （已实测：3D 打开叠加层后画面变化 56,691 px，是噪声基线的 555 倍；2D 为 19.8 倍）
// ---------------------------------------------------------------------------

/** 叠加要素：一个病害点贴地方点 或 一段公里段路网色带（或巡游线/游标） */
export type GlobeOverlayFeature = OverlayFeatureParams;

export interface GlobeOverlayData {
	/**
	 * 盒子组（3D 立体标记）。
	 * ★ 2026-09-20 起**业务数据不再用它**：病害点与路网色带都走 `ribbons`（贴地平面组），
	 *   这里保持 `[]` 就等价于「引擎侧不存在任何 3D 盒子」。通道本身保留（引擎能力不动）。
	 */
	markers?: GlobeOverlayFeature[];
	/**
	 * 平面组（贴地四边形 + 逐实例偏航角）。承载**全部**业务图层：
	 *   `disease:<risk_id>` 病害点（贴地小方点，3/3.6/4.2 m = 轻/中/重，sizeY=0）
	 *   `heat:<band>`       公里段路网色带（宽 6 m，按实测 PCI 分档上色，sizeY=0）
	 *   `facility:<id>`     设施点（5 m 方点，按状态上色）
	 *   `tour-line:<road>` / `tour-cursor:<id>` 巡游线与游标
	 * 三类要素靠 **featureId 前缀**区分；拾取结果用 `kind` 回是哪一组，
	 * 调用方**再按前缀**判「公里段 / 病害点 / 巡游」，不靠 group 语义。
	 * ★ 说明：具体尺寸/配色是**业务侧参数**（见 components/globe/useCockpit.js 的
	 *   DISEASE_POINT_SIZES / HEAT_BAND_WIDTH_M 等），这里只记录口径与量级 ——
	 *   2026-09-21 做过一次"企业级"缩小（6/8/10→3/3.6/4.2、10→6 m），以后调样式请以那里为准。
	 */
	ribbons?: GlobeOverlayFeature[];
}

/**
 * 叠加图层里「已解析」的要素（OverlayLayer.ResolvedFeature 的只读投影）。
 * 引擎把它标成 private，这里只做**运行时读取**（TS 的 private 只在编译期生效），
 * 目的仅用于 CPU 侧拾取，不写回、不改动图层状态。
 */
interface OverlayResolvedFeatureLike {
	x: number;
	z: number;
	groundY: number;
	sizeX: number;
	sizeY: number;
	sizeZ: number;
	lift: number;
	/** 绕 Y 轴偏航角（弧度，0 = 本地 +x 轴朝正北）—— 热力色带沿道路走向铺用的就是这个 */
	yaw: number;
	/** 要素不透明度（0~1） */
	alpha: number;
	color: [number, number, number];
	featureId: string | number | null;
	/**
	 * ★2026-09-23：图元形状。'sprite' = 图片标记（billboard：**相机朝向 + 屏幕恒定像素尺寸**，
	 * 锚点在图片下边缘 ⇒ 视觉主体（圆环图标）其实浮在点位上方的 `sizeY/2` 像素处）。
	 * 拾取时必须把参考点往上挪，否则"点在图钉上"会判不中（见 pickGlobeOverlay）。
	 * ★2026-09-24：'ring' = 贴地圆形脉冲、'lamp' = 路灯亮灯光晕（同样是 billboard，
	 * 但锚点在中心；两者都**不参与拾取**，见 pickGlobeOverlay 的前缀跳过）。
	 * ★2026-09-25：'sprite-manual' = 人工巡检图钉（与 'sprite' 同逻辑，只落图集另一段格）；
	 * 'cluster-icon' = 聚合簇的**图钉图标**（落图集第 17 格，同样是底边贴锚点、向上长）；
	 * 'cluster-badge' / 'cluster-digit' = 数字角标的圆底与数字位（**中心锚定**，
	 * 另有 `offsetX/offsetY` 设备像素偏移 —— 靠它摆到 icon 的右上角）。
	 * ⚠️ 注意 `sizeY` 的单位：billboard 类是**设备像素**，贴地图元是米。
	 * （拾取时按 `window.devicePixelRatio` 折成 CSS 像素再比屏幕距离。）
	 */
	shape: 'dot' | 'band' | 'sprite' | 'sprite-manual' | 'ring' | 'lamp'
		| 'cluster-icon' | 'cluster-badge' | 'cluster-digit';
	/** ★2026-09-25：聚合类形状的**屏幕像素偏移**（右正上正，与 overlay.vert 的 offsetPx 同义） */
	offsetX?: number;
	offsetY?: number;
}

interface MatrixLike {
	values: Float64Array;
}

interface OverlayLayerLike {
	markerGroup: {features: OverlayResolvedFeatureLike[]};
	ribbonGroup: {features: OverlayResolvedFeatureLike[]};
	/** 图层原点（绝对米坐标），实例坐标都相对它存 */
	origin: {x: number; y: number};
	/** 与渲染完全一致的世界矩阵（= wrapper.matrixWorld × layer.matrix） */
	matrixWorld: MatrixLike;
}

interface OverlayCameraLike {
	position: {x: number; y: number; z: number};
	matrixWorldInverse: MatrixLike;
	/** 必须用**不带抖动**的投影矩阵（叠加层正是用它合成的，见 OverlayPass.render） */
	projectionMatrix: MatrixLike;
}

interface OverlaySceneSystemLike {
	objects: {camera: OverlayCameraLike};
}

interface OverlayPassLike {
	setMarkers(features: GlobeOverlayFeature[]): void;
	setRibbons(features: GlobeOverlayFeature[]): void;
	clearBusinessData(): void;
	markerCount: number;
	ribbonCount: number;
	/** 运行时才有（引擎把 layer 标成 private，这里靠 unknown 转换取到） */
	layer: OverlayLayerLike | null;
	manager: {sceneSystem: OverlaySceneSystemLike};
}

const getOverlayPass = async (): Promise<OverlayPassLike | null> => {
	const {getActiveOverlayPass} = await import("~/app/overlay/OverlayRegistry");

	return getActiveOverlayPass() as unknown as OverlayPassLike | null;
};

/**
 * 把业务叠加数据灌进地图（增量更新，不重建几何）。
 * 首次调用会自动打开叠加通道，**不需要** URL 上的 ?overlay=1。
 * @returns false = 引擎尚未启动，调用方应在引擎就绪后再调
 */
export const setGlobeOverlay = async (data: GlobeOverlayData): Promise<boolean> => {
	const pass = await getOverlayPass();

	if (!pass) {
		return false;
	}

	if (data.markers) {
		pass.setMarkers(data.markers);
	}

	if (data.ribbons) {
		pass.setRibbons(data.ribbons);
	}

	return true;
};

/** 清空叠加数据（切租户 / 切路段时用） */
export const clearGlobeOverlay = async (): Promise<void> => {
	const pass = await getOverlayPass();

	pass?.clearBusinessData();
};

/** 读取当前叠加要素数量（验证 / 自检用） */
export const getGlobeOverlayState = async (): Promise<{markers: number; ribbons: number} | null> => {
	const pass = await getOverlayPass();

	return pass ? {markers: pass.markerCount, ribbons: pass.ribbonCount} : null;
};

// ---------------------------------------------------------------------------
// 业务设施模型图层（养护站 / 机械 / 标志杆 …按真实经纬度摆模型）
//   实现在引擎里：app/facilities/FacilityInstances.ts（几何来自 GLB 或程序化原型）
//                 app/facilities/FacilityArchetypes.ts（8 个程序化原型，不依赖外部资产）
//   渲染：GBufferPass.renderFacilities（3D 近景，与地形/建筑共用深度 ⇒ 真实遮挡）
//        + ShadowMappingPass.renderFacilities（投 CSM 阴影）
//   ★ 与 setGlobeOverlay 的区别：叠加层是"永远盖在画面上"的标记（2D/3D 都可见），
//     设施模型是**场景里的实体**（会被建筑挡住、会有影子），代价是 2D 俯视模式不显示。
// ---------------------------------------------------------------------------

/** 一个设施要素：经纬度 + 用哪个模型（GLB 名或程序化原型名）+ 可选缩放/朝向 */
export type GlobeFacilityFeature = FacilityFeature;

export interface GlobeFacilityState {
	/** 业务侧灌入的要素总数 */
	features: number;
	/** 当前实际建立实例组的模型名（GLB 名或原型名；未创建的说明资源未加载） */
	models: string[];
	/**
	 * 每个**模型键**（GLB 名 / 原型名）当前的实例数。
	 * 与 `models` 的区别：这里带"每组画了几个"，用来一眼看出"哪个模型没出实例"。
	 * （实现里 `FacilityGroup.name` 是**纹理槽位名**、`key` 才是模型键，读数取的是 key。）
	 */
	groups: Array<{name: string; count: number}>;
	/** 本次用到的**程序化原型名**（已建好实例组的那些；不依赖外部 GLB 资产） */
	archetypes: string[];
	/** 本帧实际绘制的实例数 */
	instances: number;
	/** 诊断：pass 累计发出绘制的次数（>0 = 绘制路径确实执行了） */
	draws: number;
	/** 诊断：最后一次绘制的实例数 */
	lastDrawn: number;
}

/**
 * 灌入业务设施模型（替换语义）。
 *
 * `model` 可以写**两类名字**：
 *   · 引擎既有 GLB 名 —— `FacilityInstances.FacilityModelNames`（towerCrane / utilityPole / busStop …）；
 *   · 程序化原型名 —— `FacilityArchetypes.FacilityArchetypeNames`
 *     （lampPole / lampDualPole / cctvPole / ptzPole / gantry / platePole / cabinet / dmsSign）。
 *   两类可以混在同一批里，各按模型键分组、每组一次 draw call。
 *
 * @returns false = 引擎尚未启动（调用方可在引擎 ready 后再调；这里只是先把数据存下，
 *          实例组会在第一帧渲染时按需建立，所以提前调用也不会丢数据）
 */
export const setGlobeFacilities = async (features: GlobeFacilityFeature[]): Promise<boolean> => {
	const {getFacilityInstances} = await import("~/app/facilities/FacilityInstances");

	getFacilityInstances().setFeatures(features);

	return isGlobeBooted();
};

/** 清空设施模型（切租户 / 离开大屏时用） */
export const clearGlobeFacilities = async (): Promise<void> => {
	const {getFacilityInstances} = await import("~/app/facilities/FacilityInstances");

	getFacilityInstances().clearFeatures();
};

/**
 * 读取设施图层状态（验证 / 自检用）。
 * ★ 字段是**只增不改**的：`features / models / instances / draws / lastDrawn` 语义与数值口径不变，
 *   新增 `groups`（每个模型键的实例数）与 `archetypes`（本次用到的原型名）。
 */
export const getGlobeFacilityState = async (): Promise<GlobeFacilityState | null> => {
	const {getFacilityInstances} = await import("~/app/facilities/FacilityInstances");
	const instances = getFacilityInstances();

	return {
		features: instances.featureCount,
		models: instances.modelNames,
		// 新增只读读数：每个模型键的实例数 / 本次用到的原型名
		groups: instances.groupCounts,
		archetypes: instances.archetypeNames,
		instances: instances.instanceCount,
		// 诊断：pass 真正发出绘制的次数（只增不减）——用来区分"坐标没算出来"和"算了但没画"
		draws: instances.drawCalls,
		lastDrawn: instances.lastDrawnInstances
	};
};

// dev 自检钩子：只在开发构建里挂到 window（生产构建该分支被摇掉），
// 供浏览器验证脚本 set/clear/state 三连用。
try {
	if ((<any>import.meta).env?.DEV) {
		(<any>window).__globeFacilities = {
			set: setGlobeFacilities,
			clear: clearGlobeFacilities,
			state: getGlobeFacilityState
		};
	}
} catch (error) {
	// 非 Vite 环境（例如 tsc 直接跑）：忽略
}

// ---------------------------------------------------------------------------
// CPU 侧拾取（点地图上的病害 → 弹框）
//   为什么不走引擎的 GBuffer 拾取：那条链路（GBufferPass → objectId 附件 →
//   PickingSystem）**不包含叠加层**（叠加层输出到独立附件、由 ScreenPass 合成），
//   所以叠加层永远不会出现在 objectId 里。改 GBuffer 拾取 pass 属于引擎改动，
//   本任务明确禁止。因此这里用「引擎当前相机的视图/投影矩阵」把每个 marker 的
//   世界坐标投影到屏幕，取离点击点最近且 < maxDistancePx 的要素。
// ---------------------------------------------------------------------------

/** 拾取结果：命中哪个要素、是什么类型 */
export interface GlobeOverlayPick {
	featureId: string | number;
	kind: 'marker' | 'ribbon';
}

interface ProjectedPoint {
	sx: number;
	sy: number;
	/** 是否在相机前方（w > 0） */
	front: boolean;
}

/** 把世界坐标（渲染空间）投影到 CSS 像素屏幕坐标 */
const projectToScreen = (
	world: {x: number; y: number; z: number},
	viewMatrix: MatrixLike,
	projectionMatrix: MatrixLike,
	rect: {left: number; top: number; width: number; height: number}
): ProjectedPoint => {
	const m = viewMatrix.values;
	const p = projectionMatrix.values;

	// 视图空间
	const vx = m[0] * world.x + m[4] * world.y + m[8] * world.z + m[12];
	const vy = m[1] * world.x + m[5] * world.y + m[9] * world.z + m[13];
	const vz = m[2] * world.x + m[6] * world.y + m[10] * world.z + m[14];
	const vw = m[3] * world.x + m[7] * world.y + m[11] * world.z + m[15];

	// 裁剪空间
	const cx = p[0] * vx + p[4] * vy + p[8] * vz + p[12] * vw;
	const cy = p[1] * vx + p[5] * vy + p[9] * vz + p[13] * vw;
	const cw = p[3] * vx + p[7] * vy + p[11] * vz + p[15] * vw;

	if (cw <= 1e-6) {
		return {sx: NaN, sy: NaN, front: false};
	}

	const ndcX = cx / cw;
	const ndcY = cy / cw;

	// NDC → CSS 像素：y 轴翻转（与引擎 readPixels 的 `height - y - 1` 口径一致）
	return {
		sx: rect.left + (ndcX * 0.5 + 0.5) * rect.width,
		sy: rect.top + (1 - (ndcY * 0.5 + 0.5)) * rect.height,
		front: true
	};
};

/**
 * 用引擎当前相机做 CPU 侧投影拾取，找离 (screenX, screenY) 最近且 < maxDistancePx 的叠加要素。
 *
 * ★ 2026-09-20 改口径：**两组都扫**（`ribbonGroup` 优先）。
 *   原因：病害点在改造后从盒子组搬到了平面组（需求要"贴地、无厚度"），
 *   如果还是只扫 `markerGroup`，点地图上的病害点就再也拾取不到了。
 *   命中优先级 = 病害点 > 公里段色带（同等距离下先出病害点，因为它是更细的要素）；
 *   判「命中什么」不再看 group，而是由调用方按 **featureId 前缀**
 *   （`disease:` / `heat:` / `tour-*`）决定 —— group 只作为 `kind` 回传。
 *
 * @param screenX 屏幕 X（CSS 像素，与 PointerEvent.clientX 同一口径）
 * @param screenY 屏幕 Y（CSS 像素，与 PointerEvent.clientY 同一口径）
 * @param maxDistancePx 命中阈值（默认 20px，需求给定）
 * @returns 命中要素 → {featureId, kind}；未命中 → null
 */
export const pickGlobeOverlay = async (
	screenX: number,
	screenY: number,
	maxDistancePx = 20
): Promise<GlobeOverlayPick | null> => {
	const pass = await getOverlayPass();

	if (!pass?.layer) {
		return null;
	}

	const canvas = document.getElementById('canvas') as HTMLCanvasElement | null;

	if (!canvas) {
		return null;
	}

	const rect = canvas.getBoundingClientRect();

	if (rect.width <= 0 || rect.height <= 0) {
		return null;
	}

	const camera = pass.manager?.sceneSystem?.objects?.camera;

	if (!camera?.matrixWorldInverse || !camera?.projectionMatrix) {
		return null;
	}

	const layer = pass.layer;
	const matrix = layer.matrixWorld?.values;

	if (!matrix) {
		return null;
	}

	// 闭包里要用，先固定成非空常量（TS 的收窄不穿透闭包）
	const m = matrix;

	// 平面组先扫（病害点/色带都在这里），再扫盒子组（当前恒为空，保留兼容）
	const groups: Array<{kind: 'marker' | 'ribbon'; features: OverlayResolvedFeatureLike[]}> = [
		{kind: 'ribbon', features: layer.ribbonGroup?.features ?? []},
		{kind: 'marker', features: layer.markerGroup?.features ?? []},
	];

	const threshold = maxDistancePx * maxDistancePx;
	let best: GlobeOverlayPick | null = null;
	let bestRank = Number.POSITIVE_INFINITY;
	let bestDistance = Number.POSITIVE_INFINITY;

	/** 命中优先级：数值小的先赢（同距离时偏爱更细的病害点） */
	const priorityOf = (featureId: string): number => {
		// ★2026-09-25：聚合徽标/数字**最优先** —— 它比单点大得多，压在点位上方；
		//   点它就是"要钻进这一簇"，不该被徽标底下的某颗病害点抢走命中。
		if (featureId.startsWith('cluster:')) return -1;
		if (featureId.startsWith('disease:')) return 0;
		if (featureId.startsWith('heat:')) return 2;

		return 1;
	};

	/** 点到线段的最小平方距离（色带是细长四边形，必须按"线段"判，否则只有正中心能点中） */
	const segmentDistanceSq = (
		ax: number, ay: number, bx: number, by: number, px: number, py: number
	): number => {
		const vx = bx - ax;
		const vy = by - ay;
		const lengthSq = vx * vx + vy * vy;

		if (lengthSq <= 1e-9) {
			return (px - ax) ** 2 + (py - ay) ** 2;
		}

		let t = ((px - ax) * vx + (py - ay) * vy) / lengthSq;

		t = t < 0 ? 0 : (t > 1 ? 1 : t);

		return (px - (ax + vx * t)) ** 2 + (py - (ay + vy * t)) ** 2;
	};

	/** 图层本地坐标（x=北向米、z=东向米）→ 屏幕（CSS 像素）；不在相机前方返回 null */
	const projectLocal = (localX: number, localY: number, localZ: number): ProjectedPoint | null => {
		const worldX = m[0] * localX + m[4] * localY + m[8] * localZ + m[12];
		const worldY = m[1] * localX + m[5] * localY + m[9] * localZ + m[13];
		const worldZ = m[2] * localX + m[6] * localY + m[10] * localZ + m[14];
		const projected = projectToScreen({x: worldX, y: worldY, z: worldZ},
			camera.matrixWorldInverse, camera.projectionMatrix, rect);

		return projected.front ? projected : null;
	};

	for (const group of groups) {
		for (let i = 0; i < group.features.length; i++) {
			const feature = group.features[i];
			const featureId = String(feature.featureId ?? '');

			// 巡游线与游标是"陪衬"图层，不参与拾取（否则会挡住它下面的病害点）
			if (featureId.startsWith('tour-')) {
				continue;
			}

			// ★2026-09-23：选中态的**贴地圆形脉冲**（`pulse:<risk_id>`，直径 18 m）同样不参与拾取 ——
			//   它是纯装饰，而且比图钉大得多，放它进来会把"点图钉"整片吃掉。
			if (featureId.startsWith('pulse:')) {
				continue;
			}

			// ★2026-09-24：**路灯亮灯光晕**（`lamp:<device_code>`）也不参与拾取 ——
			//   它是"灯亮着"的视觉表达（程序化 billboard），点它应当落到那台设施本身，
			//   而不是被一层光晕吃掉（光晕比灯头大，命中优先级还更高）。
			if (featureId.startsWith('lamp:')) {
				continue;
			}

			// 实例位置与 OverlayLayer.packGroup / overlay.vert 完全一致：
			//   盒子 = 本地原点在中心，抬高半个身位；平面 = 直接躺在 y=0 + lift
			const localY = group.kind === 'marker'
				? feature.groundY + feature.lift + feature.sizeY / 2
				: feature.groundY + feature.lift;

			// ★2026-09-23：图片标记（sprite）是**屏幕恒定像素**的 billboard：
			//   锚点在图片下边缘，肉眼看到的圆环图标其实在锚点上方约 `sizeY/2` 像素处。
			//   这里不在世界坐标里挪（尺寸随视距变），而是**投影后把参考点往上抬半张图** ——
			//   等价于"点在图标上就算命中"，与 overlay.vert 的 billboard 完全对应。
			// ★2026-09-25：人工巡检图钉（'sprite-manual'）与聚合 icon（'cluster-icon'）走**同一条**
			//   口径（都是底边贴锚点向上长的图钉）；数字角标/数字是**中心锚定**（不抬半张图），
			//   再叠它们自己的设备像素偏移（摆到 icon 右上角）。
			const devicePixelRatio = window.devicePixelRatio || 1;
			const isPinnedSprite = feature.shape === 'sprite' || feature.shape === 'sprite-manual'
				|| feature.shape === 'cluster-icon';
			const isClusterShape = feature.shape === 'cluster-badge' || feature.shape === 'cluster-digit';
			const spriteHalfCssPx = isPinnedSprite
				? (Number(feature.sizeY) || 0) / devicePixelRatio * 0.5
				: 0;
			// 聚合类的像素偏移（overlay.vert：右正 **上** 正）→ CSS 像素；屏幕 y 向下，故取负
			const clusterOffsetXCssPx = isClusterShape ? (Number(feature.offsetX) || 0) / devicePixelRatio : 0;
			const clusterOffsetYCssPx = isClusterShape ? -(Number(feature.offsetY) || 0) / devicePixelRatio : 0;
			// 聚合徽标/数字的命中半径：把"徽标半张图"算进去，点数字也能命中同一簇
			const clusterRadiusCssPx = isClusterShape
				? Math.max((Number(feature.sizeY) || 0) / devicePixelRatio * 0.5, 22)
				: 0;
			const hitThreshold = isClusterShape
				? (maxDistancePx + clusterRadiusCssPx) ** 2
				: threshold;

			const distance = (() => {
				if (group.kind === 'marker') {
					const p = projectLocal(feature.x, localY, feature.z);

					return p ? (p.sx - screenX) ** 2 + (p.sy - screenY) ** 2 : Number.POSITIVE_INFINITY;
				}

				if (isPinnedSprite || isClusterShape) {
					const p = projectLocal(feature.x, localY, feature.z);

					if (!p) {
						return Number.POSITIVE_INFINITY;
					}

					// billboard 的锚点：图钉抬半张图（底边贴锚点），聚合类不抬、加自己的像素偏移
					const cx = p.sx + clusterOffsetXCssPx;
					const cy = p.sy - spriteHalfCssPx + clusterOffsetYCssPx;

					return (cx - screenX) ** 2 + (cy - screenY) ** 2;
				}

				// 平面组：本地 +x 轴按 yaw 旋转后的长轴两端
				// 见 overlay.vert：localPosition = (x·c + z·s, y, −x·s + z·c)
				// → 对 quad 的 (±sizeX/2, 0) 两个顶点，(北向, 东向) 偏移 = (±L·c, ∓L·s)
				const half = feature.sizeX / 2;
				const c = Math.cos(feature.yaw);
				const s = Math.sin(feature.yaw);
				const a = projectLocal(feature.x + half * c, localY, feature.z - half * s);
				const b = projectLocal(feature.x - half * c, localY, feature.z + half * s);

				if (a && b) {
					return segmentDistanceSq(a.sx, a.sy, b.sx, b.sy, screenX, screenY);
				}

				const mid = a || b;

				return mid ? (mid.sx - screenX) ** 2 + (mid.sy - screenY) ** 2 : Number.POSITIVE_INFINITY;
			})();

			if (distance > hitThreshold) {
				continue;
			}

			const rank = priorityOf(featureId);

			if (rank < bestRank || (rank === bestRank && distance < bestDistance)) {
				bestRank = rank;
				bestDistance = distance;
				best = {featureId: feature.featureId ?? '', kind: group.kind};
			}
		}
	}

	return best;
};

/**
 * 当前相机在**引擎世界坐标**里的位置（米）。
 *
 * 用途：给「点曲线数据点 → 地图飞行」这类**相机联动**做客观断言 —— 外部脚本只需比较
 * 调用前后的返回值，不必去猜内部状态（引擎本身没有对外暴露相机）。
 * 只读，不改任何渲染状态；引擎未就绪 / 拾取通道不可用时返回 null。
 */
export const getGlobeCameraPosition = async (): Promise<{x: number; y: number; z: number} | null> => {
	const pass = await getOverlayPass();
	const camera = pass?.manager?.sceneSystem?.objects?.camera;

	if (!camera?.position) {
		return null;
	}

	return {x: camera.position.x, y: camera.position.y, z: camera.position.z};
};

