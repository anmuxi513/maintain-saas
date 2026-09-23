import AbstractRenderer from "~/lib/renderer/abstract-renderer/AbstractRenderer";
import Vec2 from "~/lib/math/Vec2";
import MathUtils from "~/lib/math/MathUtils";
import Object3D from "~/lib/core/Object3D";
import GenericInstancedObject from "~/app/objects/GenericInstancedObject";
import ModelManager, {ModelSourceBuffers} from "~/app/objects/models/ModelManager";
import TerrainHeightProvider from "~/app/terrain/TerrainHeightProvider";
import {Tile3DInstanceType} from "~/lib/tile-processing/tile3d/features/Tile3DInstance";
import {
	FacilityArchetypeName,
	FacilityArchetypeTextureSlot,
	FacilityArchetypeTextureSlots,
	getFacilityArchetypeBuffers,
	getFacilityArchetypeTextureId,
	isFacilityArchetype
} from "~/app/facilities/FacilityArchetypes";

/**
 * 业务设施模型图层（养护站 / 养护机械 / 标志杆 / 监控杆 …摆在真实经纬度上）。
 *
 * 为什么单独做一层、而不是塞进引擎已有的瓦片实例通道：
 *   引擎那 17 种实例（tree / utilityPole / towerCrane …）的实例数据**只来自矢量瓦片**
 *   （SceneSystem.updateInstancedObjectsBuffers 每帧用 tile 的数据覆盖，
 *   且拿 `Tile3DInstanceLODConfig[name]` 查 LOD 配置，未登记的名字会直接抛错）。
 *   业务数据（我方数据库里的设施经纬度）进不去那条通道，所以这里照
 *   **飞机通道**的结构另开一层：实例缓冲由业务数据算、每帧随浮动原点重建，
 *   几何与纹理**完全复用引擎既有资产**（ModelManager + instance 纹理数组）。
 *
 * ★ 2026-xx 起 `FacilityFeature.model` 接受**两类**名字（见 `FacilityModelKey`）：
 *   1) 引擎资源库里已登记的 GLB 名（`FacilityModelNames`，走 `ModelManager.getGLTFModel`）；
 *   2) 程序化原型名（`FacilityArchetypeNames`：lampPole / cctvPole / gantry …，
 *      走 `FacilityArchetypes.getFacilityArchetypeBuffers`，**不依赖任何外部 GLB 资产**）。
 *   两类可以在同一批要素里混用：按"模型键"分组，一个键一个 draw call。
 *
 * 渲染方式（见 GBufferPass.renderFacilities / ShadowMappingPass.renderFacilities）：
 *   - 走 GBuffer ⇒ 与地形、建筑共用同一个深度缓冲 ⇒ **真实的互相遮挡**；
 *   - 走 ShadowMappingPass 的 genericInstance 深度材质 ⇒ **投影到 CSM 级联阴影贴图**。
 *   ★ 那两处 pass 取纹理用的是 `InstanceTextureIdList[group.name]`（既有接法，不在这轮改动范围），
 *     所以 `FacilityGroup.name` 必须是 **InstanceTextureIdList 的槽位名**、
 *     而"业务模型键"放在 `FacilityGroup.key` —— 详见 FacilityGroup 的字段注释。
 *
 * 坐标口径（与引擎一致，见 lib/math/MathUtils.degrees2meters 与 SceneSystem 的浮动原点）：
 *   x = 北向米、z = 东向米、y = 绝对高度（米）。
 *   实例缓冲里 x/z 存**相对 10km 网格原点的偏移**（避免大数值精度抖动），y 存绝对高度。
 */

/**
 * 允许使用的设施模型名。
 * ★ 必须是引擎 resources.json 里已登记、且结构为 Generic 的实例模型
 *   （即 InstanceStructureSchemas[Generic] = 5 个分量：x, y, z, scale, rotation）。
 *   换成真实模型时：把 .glb 放进 frontend/public/models/<名>/，
 *   在 src/globe3d/resources/resources.json 里登记，并在 app/render/textures/createInstanceTexture.ts
 *   的 InstanceTextureIdList 里给一个贴图槽位（diffuse/normal 各一层）。
 */
export const FacilityModelNames = [
	'towerCrane',
	'trackedCrane',
	'utilityPole',
	'transmissionTower',
	'busStop',
	'bench',
	'hydrant',
	'picnicTable',
	'memorial',
	'statueSmall',
	'statueBig',
	'sculpture',
	'shrubbery',
	'adColumn',
	'windTurbine',
	'trafficLight',
	// 路灯（业务模型）：Geometry 与贴图槽位由资源侧登记（resources.json 的 streetLight / streetLightDiffuse / streetLightNormal，InstanceTextureIdList.streetLight = 17）。
	// 不走矢量瓦片，只由业务设施通道按真实经纬度摆放（卡塔尔 288 根路灯杆）。
	'streetLight',
	// ★2026-09-23：卡塔尔设施台账 11 类设备各配真实模型（用户提供的 GLB）。
	// 几何/贴图资源：`resources.json` 的 <name> / <name>Diffuse / <name>Normal
	// + `createInstanceTexture.InstanceTextureIdList`（槽位 18~27）；
	// 台账 device_type → 这里模型名的映射在 `frontend/src/components/qatardemo/facilitySymbols.js`。
	'cctvCamera',
	'plateReaderSign',
	'magnetometer',
	'microwaveDetector',
	'overheadDetector',
	'ptzSpotlight',
	'inductionLoop',
	'feederPillar',
	'pointDetector',
	'dmsBillboard'
] as const;

export type FacilityModelName = typeof FacilityModelNames[number];

/**
 * `FacilityFeature.model` 允许的**模型键**：GLB 名 ∪ 原型名。
 * 两者共用一套实例化渲染路径，只是"几何从哪来"不同（见 `resolveGroups`）。
 */
export type FacilityModelKey = FacilityModelName | FacilityArchetypeName;

/** 一个待摆放的设施要素（业务侧只给这些，其余都由引擎算） */
export interface FacilityFeature {
	/** 纬度（WGS84 十进制度） */
	lat: number;
	/** 经度（WGS84 十进制度） */
	lon: number;
	/**
	 * 用哪个模型：`FacilityModelNames`（引擎既有 GLB）**或**
	 * `FacilityArchetypeNames`（程序化原型，不依赖外部资产）。
	 */
	model: FacilityModelKey;
	/** 缩放倍数（相对模型原始尺寸，默认 1；如"桥"用一个放大的吊车占位可给 3） */
	scale?: number;
	/** 绕 Y 轴偏航角（弧度，默认 0 = 模型原始朝向；正方向与引擎 overlay 的 yaw 一致） */
	rotation?: number;
	/** 离地抬升（米，默认 0；贴地放置时一般不需要） */
	lift?: number;
	/** 业务主键（养护站/设备编号），当前仅用于调试标识 */
	featureId?: string | number;
}

/** 一个模型键对应一个实例组：同类设施一次 drawElementsInstanced 全部画完 */
export interface FacilityGroup {
	/**
	 * ★ 渲染口径的**纹理槽位名**：`GBufferPass.renderFacilities` 与
	 *   `ShadowMappingPass.renderFacilities` 都是拿 `InstanceTextureIdList[group.name]` 取纹理的
	 *   （两处都是既有接法、不在这轮改动范围），所以它必须是 `InstanceTextureIdList` 的键：
	 *     · GLB 模型组 = GLB 名（与改造前完全一致，行为零变化）；
	 *     · 原型组    = `FacilityArchetypeTextureSlots[原型名]`（当前 8 个原型全是 'utilityPole'）。
	 *   想拿"业务模型键"（业务侧写进 `model` 的那个名字）请用 `key`。
	 */
	name: FacilityArchetypeTextureSlot;
	/** ★ 模型键：GLB 模型名 或 原型名（= groupsMap 的 key = `FacilityFeature.model` 原值；`state.models` / `state.groups[].name` 用的就是它） */
	key: FacilityModelKey;
	/** 模型几何（GLB 或程序化原型：position/normal/uv/indices + 原始包围盒） */
	buffers: ModelSourceBuffers;
	/** 渲染对象（位置 = 当前浮动原点） */
	object: GenericInstancedObject;
	/** 每实例 5 个 float：x, y, z, scale, rotation */
	interleaved: Float32Array;
	/** 当前实例数 */
	count: number;
}

/** 每实例分量数：与 InstanceStructureSchemas[InstanceStructure.Generic] 必须一致 */
const ComponentsPerInstance = 5;

export default class FacilityInstances {
	private features: FacilityFeature[] = [];
	private readonly groupsMap: Map<FacilityModelKey, FacilityGroup> = new Map();
	private attachedParent: Object3D = null;
	private warnedModels: Set<string> = new Set();
	private groupsDirty: boolean = true;
	private drawnInstances: number = 0;
	/** 诊断用：pass 真正为某一组发出绘制的次数 / 最后一次的实例数（只累加，便于自检脚本判断"绘制路径是否执行"） */
	public drawCalls: number = 0;
	public lastDrawnInstances: number = 0;

	/** 由 pass 在每次 draw 前调用（诊断计数，不影响渲染） */
	public recordDraw(instanceCount: number): void {
		this.drawCalls += 1;
		this.lastDrawnInstances = instanceCount;
	}

	/** 业务侧灌入的全部设施（替换语义，同 setGlobeOverlay） */
	public setFeatures(features: FacilityFeature[]): void {
		this.features = Array.isArray(features) ? features.slice() : [];
		this.groupsDirty = true;
	}

	public clearFeatures(): void {
		this.features = [];
		this.groupsDirty = true;

		for (const group of this.groupsMap.values()) {
			group.interleaved = new Float32Array(0);
			group.count = 0;
			group.object.setInstancesInterleavedBuffer(group.interleaved);
		}

		this.drawnInstances = 0;
	}

	public get featureCount(): number {
		return this.features.length;
	}

	public get instanceCount(): number {
		return this.drawnInstances;
	}

	public get groups(): FacilityGroup[] {
		return Array.from(this.groupsMap.values());
	}

	public get modelNames(): string[] {
		return Array.from(this.groupsMap.keys());
	}

	/**
	 * 只读读数：每个**模型键**的实例数（`getGlobeFacilityState().groups` 用）。
	 * 注意用 `group.key`（模型键）而不是 `group.name`（纹理槽位名）。
	 */
	public get groupCounts(): Array<{name: string; count: number}> {
		return Array.from(this.groupsMap.values()).map(group => ({name: group.key, count: group.count}));
	}

	/**
	 * 只读读数：本次用到的**原型名**（`getGlobeFacilityState().archetypes` 用）。
	 * 口径 = "已经建好实例组的原型"（是否本帧有实例见 `groupCounts` 的 count）。
	 */
	public get archetypeNames(): string[] {
		return Array.from(this.groupsMap.keys()).filter(isFacilityArchetype);
	}

	/**
	 * 按当前要素列表准备实例组（懒建 + 幂等）。
	 * ★ 必须在**引擎资源加载完成之后**调用（GLB 依赖 ResourceLoader 里的模型），
	 *   所以这里不在 setFeatures 时建，而是在每帧渲染时建。
	 * ★ 关键：只要有模型没建成就**保持 dirty**，下一帧继续重试 ——
	 *   否则一旦赶上"资源还没加载完"（或 ready 超时兜底提前放行），
	 *   这一层就会永久失效（实测踩过：models=[] 且 draws=0，直到刷新页面才恢复）。
	 * ★ 原型组不依赖任何外部资源，**任何一帧都能建成**；混批（原型 + GLB）时
	 *   原型组照常出画，只有还没就绪的 GLB 组会等到下一帧。
	 */
	private resolveGroups(): void {
		if (!this.groupsDirty) {
			return;
		}

		const needed: Set<FacilityModelKey> = new Set();

		for (const feature of this.features) {
			if (feature && feature.model) {
				needed.add(feature.model);
			}
		}

		let allResolved = true;

		for (const name of needed) {
			if (this.groupsMap.has(name)) {
				continue;
			}

			// —— 程序化原型：纯代码几何，不查资源库、不联网 ⇒ 不会"静默跳过" ——
			if (isFacilityArchetype(name)) {
				try {
					const slot = FacilityArchetypeTextureSlots[name];
					const textureId = getFacilityArchetypeTextureId(name);

					// 槽位名必须能在 InstanceTextureIdList 里查到、且不是无贴图的 -1
					// （否则 pass 会往 PerInstanceType 里塞 NaN/负层号，采样结果不可预期）
					if (!(textureId >= 0)) {
						console.warn(
							`[facility] 原型 "${name}" 的纹理槽位 "${slot}" 在 InstanceTextureIdList 里查不到有效 textureId（` +
							`got ${textureId}）——几何会照画，但贴图不可预期；请检查 FacilityArchetypes.FacilityArchetypeTextureSlots`
						);
					}

					const buffers = getFacilityArchetypeBuffers(name);

					this.groupsMap.set(name, {
						key: name,
						name: slot,
						buffers,
						object: new GenericInstancedObject(buffers),
						interleaved: new Float32Array(0),
						count: 0
					});
				} catch (error) {
					allResolved = false;

					if (!this.warnedModels.has(name)) {
						this.warnedModels.add(name);
						console.warn(`[facility] 原型 "${name}" 生成几何失败，将在后续帧重试`, error);
					}
				}

				continue;
			}

			// —— 引擎既有 GLB 模型：走原路径（行为与改造前完全一致）——
			try {
				const buffers = ModelManager.getGLTFModel(name);

				this.groupsMap.set(name, {
					key: name,
					// GLB 组的槽位名就是 GLB 名（InstanceTextureIdList 里按模型名登记）
					name: name,
					buffers,
					object: new GenericInstancedObject(buffers),
					interleaved: new Float32Array(0),
					count: 0
				});
			} catch (error) {
				allResolved = false;

				if (!this.warnedModels.has(name)) {
					this.warnedModels.add(name);
					console.warn(`[facility] 模型 "${name}" 暂不可用（资源未加载完或不是 GLB），将在后续帧重试`, error);
				}
			}
		}

		// 本轮不再使用的模型：实例清零（保留对象与 mesh，避免反复重建）
		for (const [name, group] of this.groupsMap) {
			if (!needed.has(name) && group.count !== 0) {
				group.interleaved = new Float32Array(0);
				group.count = 0;
				group.object.setInstancesInterleavedBuffer(group.interleaved);
			}
		}

		// ★ 还有模型没建成就留着 dirty，下一帧重试
		this.groupsDirty = !allResolved;
	}

	/**
	 * 把实例组挂进场景树。
	 * 挂到 wrapper 下是必须的：wrapper 每帧被 SceneSystem 移到 -cameraPosition（浮动原点），
	 * 叠加层/实例组都靠它保持小坐标。
	 *
	 * ★ 这里**不能**"父节点没变就早退"（旧写法 `if (this.attachedParent === parent) return`）：
	 *   pass 里的调用顺序是 `attachTo(wrapper)` → `ensureMeshes` → `updateBuffers`，而实例组是在
	 *   `updateBuffers → resolveGroups` 里**懒建**的 ⇒ 第一次 attachTo 时 groupsMap 还是空的
	 *   （什么都没挂），`attachedParent` 却已经被置成 wrapper；之后每帧直接早退，
	 *   于是**所有实例组永远进不了场景树**。
	 *
	 *   后果不是"不画"这么简单：组的 `position` 存的是 10km 网格原点（绝对墨卡托米，
	 *   量级 1e6~1e7），没有 wrapper 抵消浮动原点，`matrixWorld` 就停在那个原点 ——
	 *   在视图空间里"离相机约 13000 km"，被 far 平面整批裁掉。症状极具迷惑性：
	 *   `drawCalls` 在涨、`instances` 对得上、顶点一个不缺，**画面上一个像素都没有**。
	 *   （2026-09 实测：补挂前把 15 个实例摆到相机前方 25~85 m，用引擎相机矩阵投影
	 *   in-view = 0/15；补挂后 13/15，清空设施时投影区域 1500 px 变化。）
	 *
	 * 所以这里每帧都补挂一遍：新组/换父都能挂上，`object.parent !== parent` 保证幂等。
	 * 注意别改成 `parent.add(...groups)` 一次传多个 —— `Object3D.add` 内部遇到
	 * "已在 children 里"的对象是 `return`（不是 continue），会把它后面的对象全跳过。
	 */
	public attachTo(parent: Object3D): void {
		this.attachedParent = parent;

		for (const group of this.groupsMap.values()) {
			if (group.object.parent !== parent) {
				parent.add(group.object);
			}
		}
	}

	/**
	 * 建 mesh（幂等）。
	 * 正常情况下 RenderSystem 会扫场景树自动调用 updateMesh，但本层是在 pass 内部才挂进树的，
	 * 所以同一帧内先自己建一次，避免第一帧画空。
	 */
	public ensureMeshes(renderer: AbstractRenderer): void {
		for (const group of this.groupsMap.values()) {
			if (!group.object.isMeshReady()) {
				group.object.updateMesh(renderer);
			}
		}
	}

	/**
	 * 重建实例缓冲（每帧、每个 pass 用各自的原点调用一次，与瓦片实例通道的做法一致）。
	 *
	 * @param origin 浮动原点（10km 网格，由调用方按当前相机算）
	 * @param heightProvider 地形高度（用于把模型"脚"落到地面上）
	 * @param fallbackHeight 地形高度拿不到时的兜底高度（一般给相机所在高度）
	 */
	public updateBuffers(
		origin: Vec2,
		heightProvider: TerrainHeightProvider,
		fallbackHeight: number
	): void {
		this.resolveGroups();

		if (this.features.length === 0) {
			this.drawnInstances = 0;

			return;
		}

		const byName: Map<FacilityModelKey, FacilityFeature[]> = new Map();

		for (const feature of this.features) {
			if (!feature || !feature.model || !Number.isFinite(feature.lat) || !Number.isFinite(feature.lon)) {
				continue;
			}

			if (!byName.has(feature.model)) {
				byName.set(feature.model, []);
			}

			byName.get(feature.model).push(feature);
		}

		let total = 0;

		for (const [name, features] of byName) {
			const group = this.groupsMap.get(name);

			if (!group) {
				continue;
			}

			const buffer = new Float32Array(features.length * ComponentsPerInstance);

			// 让模型"脚"落在地面：GLB 的几何原点不一定在脚底，用它自己的包围盒下沿校正。
			// ★ 程序化原型的脚底恒在 y = 0（见 FacilityArchetypes 的坐标口径）⇒ 校正量为 0，
			//   原型正好站在地形高度上。
			const feetOffset = group.buffers.boundingBox ? group.buffers.boundingBox.min.y : 0;

			for (let i = 0; i < features.length; i++) {
				const feature = features[i];
				const position = MathUtils.degrees2meters(feature.lat, feature.lon);
				const scale = Number.isFinite(feature.scale) ? feature.scale : 1;
				const rotation = Number.isFinite(feature.rotation) ? feature.rotation : 0;
				const lift = Number.isFinite(feature.lift) ? feature.lift : 0;

				let height = heightProvider
					? heightProvider.getHeightGlobalInterpolated(position.x, position.y, true)
					: null;

				if (!Number.isFinite(height)) {
					height = Number.isFinite(fallbackHeight) ? fallbackHeight : 0;
				}

				buffer[i * ComponentsPerInstance] = position.x - origin.x;
				buffer[i * ComponentsPerInstance + 1] = height - feetOffset * scale + lift;
				buffer[i * ComponentsPerInstance + 2] = position.y - origin.y;
				buffer[i * ComponentsPerInstance + 3] = scale;
				buffer[i * ComponentsPerInstance + 4] = rotation;
			}

			group.interleaved = buffer;
			group.count = features.length;

			group.object.position.set(origin.x, 0, origin.y);
			group.object.updateMatrix();
			group.object.updateMatrixWorld();
			group.object.setInstancesInterleavedBuffer(buffer);

			total += features.length;
		}

		this.drawnInstances = total;
	}
}

/** 引擎内部单例（同 OverlayRegistry 的写法：跨模块共享，不用 System） */
let facilityInstances: FacilityInstances = null;

export const getFacilityInstances = (): FacilityInstances => {
	if (!facilityInstances) {
		facilityInstances = new FacilityInstances();
	}

	return facilityInstances;
};

/** 类型守卫：把业务字符串收敛到引擎的实例类型联合（供 InstanceTextureIdList 取值用） */
export const isFacilityModelName = (name: string): name is FacilityModelName => {
	return (FacilityModelNames as readonly string[]).includes(name);
};

/** 便于在别处按 Tile3DInstanceType 索引纹理表 */
export type FacilityInstanceType = Extract<Tile3DInstanceType, FacilityModelName>;
