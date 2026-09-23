import Pass from './Pass';
import * as RG from '~/lib/render-graph';
import RenderPassResource from '../render-graph/resources/RenderPassResource';
import PassManager from '../PassManager';
import AbstractMaterial from '~/lib/renderer/abstract-renderer/AbstractMaterial';
import {UniformFloat1, UniformFloat2, UniformMatrix4, UniformTexture2D} from '~/lib/renderer/abstract-renderer/Uniform';
import AbstractTexture2D from '~/lib/renderer/abstract-renderer/AbstractTexture2D';
import Mat4 from '~/lib/math/Mat4';
import OverlayLayer, {OverlayFeatureParams} from '~/app/objects/OverlayLayer';
import OverlayMaterialContainer from '../materials/OverlayMaterialContainer';
import TerrainSystem from '~/app/systems/TerrainSystem';
import ControlsSystem from '~/app/systems/ControlsSystem';
import Vec2 from '~/lib/math/Vec2';
import {isOverlayEnabled, isOverlayDebugEnabled, setOverlayEnabled} from '~/app/overlay/OverlayDevFlag';
import {setActiveOverlayPass} from '~/app/overlay/OverlayRegistry';
import {RendererTypes} from '~/lib/renderer/RendererTypes';

/**
 * ★2026-09-23：病害点位图片标记的图集（3 格横排：轻 / 中 / 重）。
 *
 * 为什么放 `public/`：它是**纯静态资源**，由前端构建变量 `VITE_BASE` 决定部署子路径，
 * 所以这里用 `import.meta.env.BASE_URL` 拼（子路径部署时也找得到）。
 * 生成脚本：`local/脚本/research/build_disease_markers.py`（三格的环心/半径已归一化，
 * 与 overlay.frag 的 `SpriteBadgeCenter` / `SpriteBadgeRadius` 对应）。
 */
const SpriteAtlasUrl = `${import.meta.env.BASE_URL || '/'}markers/disease_markers.png`;

/** 默认视角（湖南长沙，见 bridge/globeBridge.ts 的 DEFAULT_START_POSITION） */
const DemoCenter = {lat: 28.2282, lon: 112.9388};

/** 病害点标记：5 个盒子，每个要素自己的颜色（per-feature color） */
const createDemoMarkers = (): OverlayFeatureParams[] => {
	const size = {sizeX: 70, sizeY: 60, sizeZ: 70, alpha: 0.3};

	return [
		{...size, lat: DemoCenter.lat + 0.0000, lon: DemoCenter.lon + 0.0000, color: [1, 0.08, 0.85], featureId: 'DM-001'},
		{...size, lat: DemoCenter.lat + 0.0009, lon: DemoCenter.lon + 0.0011, color: [0.05, 0.85, 1], featureId: 'DM-002'},
		{...size, lat: DemoCenter.lat - 0.0010, lon: DemoCenter.lon - 0.0012, color: [1, 0.9, 0.05], featureId: 'DM-003'},
		{...size, lat: DemoCenter.lat + 0.0013, lon: DemoCenter.lon - 0.0013, color: [0.1, 1, 0.2], featureId: 'DM-004'},
		{...size, lat: DemoCenter.lat - 0.0012, lon: DemoCenter.lon + 0.0014, color: [1, 0.15, 0.05], featureId: 'DM-005'}
	];
};

/**
 * 路段热力覆盖：3 条贴地的半透明四边形（宽 90m、长 900~1100m），
 * 中间两条正交相交 —— 用来同时验证「半透明叠加」与「重叠要素的合成是否正确」。
 * 颜色按热力等级给（红=高、橙=中、绿=低）。
 */
const createDemoRibbons = (): OverlayFeatureParams[] => {
	return [
		{
			lat: DemoCenter.lat, lon: DemoCenter.lon, lift: 3,
			sizeX: 90, sizeY: 0, sizeZ: 1100,
			color: [1, 0.12, 0.05], alpha: 0.3, featureId: 'RD-A'
		}, {
			lat: DemoCenter.lat, lon: DemoCenter.lon, lift: 3,
			sizeX: 1100, sizeY: 0, sizeZ: 90,
			color: [1, 0.6, 0.05], alpha: 0.3, featureId: 'RD-B'
		}, {
			lat: DemoCenter.lat, lon: DemoCenter.lon - 0.0042, lift: 3,
			sizeX: 90, sizeY: 0, sizeZ: 900,
			color: [0.15, 1, 0.1], alpha: 0.3, featureId: 'RD-C'
		}
	];
};

/**
 * 业务叠加图层渲染通道（病害点标记 + 路段热力覆盖）。
 *
 * 为什么单独开一个 pass 而不是挂到 GBufferPass 上：
 *   GBufferPass 只跑「近景 3D」——2D（Slippy）模式下 PassManager.updateRenderGraph()
 *   会把 ScreenPass 的 HDR 输入置 null（app/render/PassManager.ts:202），
 *   渲染图反向裁剪后 GBufferPass/ShadingPass 整条 3D 链都不在 pass 列表里（见
 *   lib/render-graph/RenderGraph.ts:81-113 与 lib/render-graph/Pass.ts:61-65），
 *   挂在那里的对象在 2D 下就彻底不渲染。
 *
 * 本 pass 输出到独立的 Overlay 附件，由 ScreenPass 无条件合成（不受模式影响），
 * 所以 3D 与 2D 两种模式都能看到叠加层。
 */
export default class OverlayPass extends Pass<{
	Overlay: {
		type: RG.InternalResourceType.Output;
		resource: RenderPassResource;
	};
	/**
	 * ★2026-09-22 新增：GBuffer（只读用它的**深度附件**做"真实遮挡"）。
	 * 由 PassManager.updateRenderGraph() 按"当前帧有没有 3D 场景"置值：
	 *   · 3D：接上 ⇒ 被 3D 设施模型/建筑挡住的色带、圆点像素一律 discard（见 overlay.frag）；
	 *   · 2D（Slippy）：置 null ⇒ 既不依赖 GBufferPass（否则整条 3D 链在 2D 下都会被留在
	 *     渲染图里），也把着色器的 DEPTH_OCCLUSION 定义成 0（不会去采样未绑定的纹理）。
	 */
	GBuffer: {
		type: RG.InternalResourceType.Input;
		resource: RenderPassResource;
	};
}> {
	private material: AbstractMaterial;
	private layer: OverlayLayer = null;
	private debugHookInstalled: boolean = false;
	/** 是否已经由业务侧灌过数据（灌过之后就不再创建演示要素） */
	private hasBusinessData: boolean = false;
	/** 业务侧在本 pass 第一次 render 之前就调用 setMarkers/setRibbons 时的暂存 */
	private pendingMarkers: OverlayFeatureParams[] = null;
	private pendingRibbons: OverlayFeatureParams[] = null;
	/** ★2026-09-22：深度遮挡运行时开关（默认开）。关掉 = 改造前的"叠加层永远最上层"。 */
	private depthOcclusionEnabled: boolean = true;
	/** ★2026-09-22：深度遮挡的绝对偏置（米），见 overlay.frag 的说明（2026-09-23 起只吸收地形误差） */
	private depthOcclusionBiasM: number = 0.35;
	/** ★2026-09-23：叠加层抬离地面的高度（米）——与业务侧各图层的 lift 一致，用于把"抬升富余"折算回地面 */
	private overlayLiftM: number = 0.4;
	/** ★2026-09-23：临界区软过渡宽度（米）——避免判据在临界值上逐帧二值翻转（抖动） */
	private depthOcclusionFadeM: number = 0.25;
	/** ★2026-09-23：图片标记图集纹理（异步载入；未就绪时 uSpriteReady = 0，片元不画 sprite） */
	private spriteTexture: AbstractTexture2D = null;
	private spriteLoadStarted: boolean = false;

	public constructor(manager: PassManager) {
		super('OverlayPass', manager, {
			Overlay: {type: RG.InternalResourceType.Output, resource: manager.getSharedResource('Overlay')},
			GBuffer: {type: RG.InternalResourceType.Input, resource: manager.getSharedResource('GBufferRenderPass')}
		});

		this.material = new OverlayMaterialContainer(this.renderer).material;

		// 登记给业务侧（Vue 前端通过 bridge 灌数据 / 拾取用）
		setActiveOverlayPass(this);
	}

	/**
	 * 业务侧灌入病害点标记（增量更新，不重建 mesh）。
	 * 首次灌数据时自动打开叠加通道（正式大屏不需要 ?overlay=1）。
	 */
	public setMarkers(features: OverlayFeatureParams[]): void {
		this.pendingMarkers = features;
		this.hasBusinessData = true;
		this.enableForBusiness();

		if (this.layer) {
			this.layer.setMarkers(features);
		}
	}

	/** 业务侧灌入路段热力覆盖（半透明贴地色带） */
	public setRibbons(features: OverlayFeatureParams[]): void {
		this.pendingRibbons = features;
		this.hasBusinessData = true;
		this.enableForBusiness();

		if (this.layer) {
			this.layer.setRibbons(features);
		}
	}

	/** 清空业务数据（切租户 / 切视角时用） */
	public clearBusinessData(): void {
		this.hasBusinessData = false;
		this.pendingMarkers = null;
		this.pendingRibbons = null;

		if (this.layer) {
			this.layer.setMarkers([]);
			this.layer.setRibbons([]);
		}
	}

	public get markerCount(): number {
		return this.layer ? this.layer.markerCount : 0;
	}

	public get ribbonCount(): number {
		return this.layer ? this.layer.ribbonCount : 0;
	}

	private enableForBusiness(): void {
		if (!isOverlayEnabled()) {
			setOverlayEnabled(true);
		}
	}

	/**
	 * ★2026-09-22：深度遮挡开关（运行时）。给验证脚本/调试用 —— 同一帧、同一相机位姿下
	 * 对比"开/关"两种结果的像素差异，也方便出问题时一键退回改造前行为。
	 */
	public setDepthOcclusionEnabled(enabled: boolean): void {
		this.depthOcclusionEnabled = enabled !== false;
	}

	public isDepthOcclusionEnabled(): boolean {
		return this.depthOcclusionEnabled;
	}

	public setDepthOcclusionBias(biasM: number): void {
		if (Number.isFinite(biasM)) {
			this.depthOcclusionBiasM = Math.max(0, biasM);
		}
	}

	/**
	 * ★2026-09-23：把"叠加层抬离地面的高度"告诉遮挡判据（米）。
	 * 传 0 就退回旧口径（把抬升当成遮挡证据）—— 验证脚本用它做同一帧的 A/B。
	 */
	public setOverlayLift(liftM: number): void {
		if (Number.isFinite(liftM)) {
			this.overlayLiftM = Math.max(0, liftM);
		}
	}

	/** ★2026-09-23：临界区软过渡宽度（米）——越小过渡越硬，越大越"糊"；默认 0.25 */
	public setDepthOcclusionFade(fadeM: number): void {
		if (Number.isFinite(fadeM)) {
			this.depthOcclusionFadeM = Math.max(0, fadeM);
		}
	}

	/**
	 * ★2026-09-23：把病害点位的图片标记图集载进显存（只做一次）。
	 *
	 * 载入是异步的：图片没到位之前 `uSpriteReady = 0`，片元着色器里的 sprite 分支直接
	 * `discard` —— 不会出现"用空 sampler 画出黑块"的中间帧。
	 * 失败（404/解码失败）时也保持 0：业务侧那些 sprite 要素就退化成"不显示"，
	 * 而不是让整条叠加通道挂掉。
	 */
	private ensureSpriteTexture(): void {
		if (this.spriteLoadStarted) {
			return;
		}

		this.spriteLoadStarted = true;

		const image = new Image();

		image.crossOrigin = 'anonymous';
		image.onload = (): void => {
			this.spriteTexture = this.renderer.createTexture2D({
				width: image.naturalWidth,
				height: image.naturalHeight,
				format: RendererTypes.TextureFormat.RGBA8Unorm,
				minFilter: RendererTypes.MinFilter.Linear,
				magFilter: RendererTypes.MagFilter.Linear,
				wrap: RendererTypes.TextureWrap.ClampToEdge,
				mipmaps: false,
				flipY: false,
				data: image
			});
		};
		image.onerror = (): void => {
			this.spriteTexture = null;
		};
		image.src = SpriteAtlasUrl;
	}

	private updateSpriteUniforms(): void {
		this.ensureSpriteTexture();

		const ready = this.spriteTexture !== null;

		this.material.getUniform<UniformFloat1>('uSpriteReady').value[0] = ready ? 1 : 0;

		if (ready) {
			// 只设置一次纹理值即可（同一张图集整场不变）；重复赋值也无副作用
			this.material.getUniform<UniformTexture2D>('tSprite').value = this.spriteTexture;
		}

		// sprite 的"屏幕恒定像素尺寸"要用 tan(fovY/2)：透视矩阵的 m11 = 1/tan(fovY/2)
		const projection = this.manager.sceneSystem.objects.camera.projectionMatrix.values;
		const m11 = projection[5];

		this.material.getUniform<UniformFloat1>('uTanHalfFovY').value[0] =
			Math.abs(m11) > 1e-6 ? 1 / m11 : 0.364;
	}

	private updateMaterialDefines(): void {
		let needsRecompilation = false;
		const values = {
			DEPTH_OCCLUSION: this.getResource('GBuffer') ? '1' : '0'
		};

		for (const [key, value] of Object.entries(values)) {
			if (this.material.defines[key] !== value) {
				this.material.defines[key] = value;
				needsRecompilation = true;
			}
		}

		if (needsRecompilation) {
			this.material.recompile();
		}
	}

	private updateDepthUniforms(): void {
		const camera = this.manager.sceneSystem.objects.camera;
		const gBuffer = this.getResource('GBuffer');
		const viewport = this.manager.renderSystem.resolutionUI;

		this.material.getUniform<UniformTexture2D>('tDepth').value = gBuffer
			? <AbstractTexture2D>this.getPhysicalResource('GBuffer').depthAttachment.texture
			: null;

		// ★2026-09-23：**必须用带抖动的逆投影矩阵**。深度附件是 jittered 投影渲染出来的；
		//   用不带抖动的逆矩阵反投影会差半个像素 ⇒ 在设施轮廓处"钉住/放开"的判定随 TAA
		//   每帧的抖动相位翻转，表现为轮廓边 1 px 抖动（用户反馈的"重叠处抖动"）。
		//   注意：叠加层**自己**的 modelView/projection 仍然用不带抖动的矩阵（屏幕对齐需要），
		//   两者不冲突 —— 这里只是把"读场景深度"这件事对齐到场景被渲染时的那套投影。
		const inverse = camera.jitteredProjectionMatrixInverse ?? camera.projectionMatrixInverse;

		this.material.getUniform<UniformMatrix4>('uProjectionInverse').value =
			new Float32Array(inverse.values);

		const viewportUniform = this.material.getUniform<UniformFloat2>('uViewportSize').value;

		viewportUniform[0] = viewport.x;
		viewportUniform[1] = viewport.y;

		// 抬升 → 视线深度的换算系数：相机前向 F 的 -F.y（pitch 45° ⇒ 0.707，正俯视 ⇒ 1）。
		// 视图矩阵的第 3 行 = -F（lookAt 约定），列主序下就是 values[2]/[6]/[10]，
		// 于是 -F.y = values[6]；夹到 [0,1] 防极端视角出现负容差。
		const mv = camera.matrixWorldInverse?.values;
		const liftScale = mv ? Math.min(1, Math.max(0, mv[6])) : 0.707;

		this.material.getUniform<UniformFloat1>('uDepthEnabled').value[0] = this.depthOcclusionEnabled ? 1 : 0;
		this.material.getUniform<UniformFloat1>('uDepthBiasM').value[0] = this.depthOcclusionBiasM;
		this.material.getUniform<UniformFloat1>('uLiftDepthScale').value[0] = liftScale;
		this.material.getUniform<UniformFloat1>('uOverlayLiftM').value[0] = this.overlayLiftM;
		this.material.getUniform<UniformFloat1>('uDepthFadeM').value[0] = this.depthOcclusionFadeM;
	}

	/** 与 GBufferPass.getInstancesOrigin 保持一致的浮动原点（10km 网格），避免大世界坐标精度抖动 */
	private getInstancesOrigin(cameraPosition: {x: number; z: number}): Vec2 {
		return new Vec2(
			Math.floor(cameraPosition.x / 10000) * 10000,
			Math.floor(cameraPosition.z / 10000) * 10000
		);
	}

	private createLayer(): void {
		const camera = this.manager.sceneSystem.objects.camera;
		const origin = this.getInstancesOrigin(camera.position);

		this.layer = new OverlayLayer();

		// 必须先定原点再灌要素数据：实例坐标 = 世界坐标 - 图层原点
		this.layer.setOrigin(origin.x, origin.y);

		// 数据优先级：业务侧灌入的数据 > dev 演示数据 > 空
		// （业务侧可能在本 pass 第一次 render 之前就调用过 setMarkers，所以建层时要补灌暂存数据）
		if (this.hasBusinessData) {
			this.layer.setMarkers(this.pendingMarkers ?? []);
			this.layer.setRibbons(this.pendingRibbons ?? []);
		} else if (isOverlayDebugEnabled()) {
			this.layer.setMarkers(createDemoMarkers());
			this.layer.setRibbons(createDemoRibbons());
		}

		// 挂到 wrapper 下（wrapper 每帧被 SceneSystem 移到 -cameraPosition，等价于浮动原点）
		this.manager.sceneSystem.objects.wrapper.add(this.layer);
	}

	private updateGroundHeights(): void {
		const terrainSystem = this.manager.systemManager.getSystem(TerrainSystem);
		const provider = terrainSystem.terrainHeightProvider;
		const controlsSystem = this.manager.systemManager.getSystem(ControlsSystem);

		let fallbackHeight = 0;

		try {
			const target = controlsSystem.getGroundControlsTarget();

			if (target && Number.isFinite(target.y)) {
				fallbackHeight = target.y;
			}
		} catch (error) {
			// 导航器还没初始化：用 0 兜底，下一帧会纠正
		}

		const groups: Array<'marker' | 'ribbon'> = ['marker', 'ribbon'];

		for (const group of groups) {
			const count = group === 'marker' ? this.layer.markerCount : this.layer.ribbonCount;

			for (let i = 0; i < count; i++) {
				const position = this.layer.getFeatureWorldPosition(group, i);
				const height = provider.getHeightGlobalInterpolated(position.x, position.z, true);

				this.layer.setFeatureGroundHeight(group, i, height === null ? fallbackHeight : height);
			}
		}
	}

	/**
	 * dev 调试钩子：把「当前渲染图真正执行的 pass 列表」暴露给页面，
	 * 用于在页面内直接验证 3D / 2D 两种模式下哪些 pass 被裁掉了。
	 * ★2026-09-22：不再要求 ?overlayDebug=1 —— 业务大屏本来就会打开叠加通道，
	 *   这个对象现在是**常驻**的，深度遮挡的开关/偏置也在这里暴露（验证脚本用同一帧对比）。
	 */
	private installDebugHook(): void {
		if (this.debugHookInstalled) {
			return;
		}

		this.debugHookInstalled = true;

		(<any>window).__globeOverlay = {
			isEnabled: (): boolean => isOverlayEnabled(),
			setEnabled: (value: boolean): void => setOverlayEnabled(value),
			mode: (): number => this.manager.systemManager.getSystem(ControlsSystem).mode,
			passes: (): string[] => (this.manager.renderGraph.lastSortedPassList ?? []).map(pass => pass.name),
			/** ★深度遮挡：当前是否开启 */
			depthOcclusion: (): boolean => this.depthOcclusionEnabled,
			/** ★深度遮挡：运行时开关（同一帧画面即可对比开与关） */
			setDepthOcclusion: (value: boolean): void => this.setDepthOcclusionEnabled(value),
			/** ★深度遮挡：绝对偏置（米） */
			depthBias: (): number => this.depthOcclusionBiasM,
			setDepthBias: (value: number): void => this.setDepthOcclusionBias(value),
			/**
			 * ★2026-09-23：遮挡判据的三个可调参数（同一帧即可做 A/B —— 验证脚本用它对比
			 * 「旧口径：lift=0 + bias=0.8」与「新口径：lift=0.4 + bias=0.35 + fade=0.25」）。
			 */
			depthParams: () => ({
				biasM: this.depthOcclusionBiasM,
				liftM: this.overlayLiftM,
				fadeM: this.depthOcclusionFadeM
			}),
			setOverlayLift: (value: number): void => this.setOverlayLift(value),
			setDepthFade: (value: number): void => this.setDepthOcclusionFade(value),
			/** ★深度遮挡：本帧是否真的接上了 GBuffer 深度（= 着色器里 DEPTH_OCCLUSION 的取值） */
			depthAvailable: (): boolean => !!this.getResource('GBuffer'),
			/**
			 * ★实际绘制顺序读数（压缩成 [drawLayer, 个数, …]）。
			 * `ribbons` 先画（路网在下），`markers` 后画（点在路网之上）；
			 * 每组内部层级单调不减 = 「路网 0 / 病害点 1 / 其余 2」的次序成立。
			 */
			drawOrder: (): {ribbons: number[]; markers: number[]} => ({
				ribbons: this.layer ? this.layer.getDrawOrderRuns('ribbon') : [],
				markers: this.layer ? this.layer.getDrawOrderRuns('marker') : []
			}),
			state: () => {
				const controlsSystem = this.manager.systemManager.getSystem(ControlsSystem);
				const camera = this.manager.sceneSystem.objects.camera;

				return {
					enabled: isOverlayEnabled(),
					mode: controlsSystem.mode,
					markers: this.layer ? this.layer.markerCount : 0,
					ribbons: this.layer ? this.layer.ribbonCount : 0,
					depthOcclusion: this.depthOcclusionEnabled,
					depthAvailable: !!this.getResource('GBuffer'),
					depthBias: this.depthOcclusionBiasM,
					camera: {x: camera.position.x, y: camera.position.y, z: camera.position.z},
					passes: (this.manager.renderGraph.lastSortedPassList ?? []).map(pass => pass.name)
				};
			}
		};
	}

	public render(): void {
		if (!this.layer) {
			this.createLayer();
		}

		this.installDebugHook();

		if (!this.layer.isMeshReady()) {
			this.layer.updateMesh(this.renderer);
		}

		const camera = this.manager.sceneSystem.objects.camera;
		const origin = this.getInstancesOrigin(camera.position);

		this.layer.setOrigin(origin.x, origin.y);
		this.updateGroundHeights();

		this.layer.position.set(origin.x, 0, origin.y);
		this.layer.updateMatrix();
		this.layer.updateMatrixWorld();
		this.layer.prepare(camera.position);

		this.updateMaterialDefines();
		this.updateDepthUniforms();
		this.updateSpriteUniforms();

		this.renderer.beginRenderPass(this.getPhysicalResource('Overlay'));
		// ★2026-09-22：脉冲动效的时间来源（秒）—— 与 GBufferPass 的 time 同一口径。
		// 必须在 useMaterial 之前写值：普通 uniform 是在 material.use() 里上传的。
		// 动效完全由这个 uniform 驱动 ⇒ 每帧不需要重建实例缓冲、不需要重新排序。
		// 取模 3600s：一是避免 float 在长时间运行后精度退化（相位抖动），
		// 二是 3600 正好是脉冲周期 1.8s 的整数倍（2000 倍）⇒ 回绕处不会跳变。
		this.material.getUniform<UniformFloat1>('uTime').value[0] = (performance.now() * 0.001) % 3600;
		this.renderer.useMaterial(this.material);

		const mvMatrix = Mat4.multiply(camera.matrixWorldInverse, this.layer.matrixWorld);

		this.material.getUniform<UniformMatrix4>('modelViewMatrix', 'MainBlock').value = new Float32Array(mvMatrix.values);
		// 叠加层是在 TAA/DoF/Bloom 之后才被 ScreenPass 合成的，所以这里必须用**不带抖动**的
		// 投影矩阵，才能和已经 resolve 过的画面像素对齐（与 SlippyMapPass.ts:51、LabelPass.ts:63 一致）
		this.material.getUniform<UniformMatrix4>('projectionMatrix', 'MainBlock').value =
			new Float32Array(camera.projectionMatrix.values);
		this.material.getUniform<UniformFloat1>('opacityScale', 'MainBlock').value[0] = 1;
		this.material.updateUniformBlock('MainBlock');

		this.layer.draw();
	}

	public setSize(width: number, height: number): void {

	}
}
