import Vec2 from "~/lib/math/Vec2";
import System from "../System";
import PickingSystem from "./PickingSystem";
import GBufferPass from "../render/passes/GBufferPass";
import WebGL2Renderer from "~/lib/renderer/webgl2-renderer/WebGL2Renderer";
import AbstractRenderer from "~/lib/renderer/abstract-renderer/AbstractRenderer";
import * as RG from "~/lib/render-graph";
import RenderGraphResourceFactory from "../render/render-graph/RenderGraphResourceFactory";
import PassManager from '../render/PassManager';
import SceneSystem from './SceneSystem';
import TAAPass from '../render/passes/TAAPass';
import ShadowMappingPass from "../render/passes/ShadowMappingPass";
import ShadingPass from "../render/passes/ShadingPass";
import ScreenPass from "../render/passes/ScreenPass";
import SSAOPass from "../render/passes/SSAOPass";
import SelectionPass from "../render/passes/SelectionPass";
import LabelPass from "../render/passes/LabelPass";
import AtmosphereLUTPass from "../render/passes/AtmosphereLUTPass";
import SSRPass from "../render/passes/SSRPass";
import DoFPass from "../render/passes/DoFPass";
import TerrainTexturesPass from "../render/passes/TerrainTexturesPass";
import BloomPass from "../render/passes/BloomPass";
import FullScreenTriangle from "../objects/FullScreenTriangle";
import Node from "../../lib/render-graph/Node";
import SettingsSystem from "~/app/systems/SettingsSystem";
import SlippyMapPass from "~/app/render/passes/SlippyMapPass";
import OverlayPass from "~/app/render/passes/OverlayPass";
import AbstractTexture2D from "~/lib/renderer/abstract-renderer/AbstractTexture2D";
import ResourceLoader from "~/app/world/ResourceLoader";
import {RendererTypes} from "~/lib/renderer/RendererTypes";
import ControlsSystem from "~/app/systems/ControlsSystem";
import CursorStyleSystem from "~/app/systems/CursorStyleSystem";

export default class RenderSystem extends System {
	private renderer: AbstractRenderer;
	private frameCount: number = 0;
	/**
	 * ★2026-09-24：**相机静止时冻结 TAA 抖动相位**用的状态。
	 *   `frameCount` 仍逐帧自增（其它地方用它当"第几帧"），这里单独记"喂给抖动的那一帧号"。
	 *   上一帧的相机签名（世界矩阵 + 投影矩阵 + 场景分辨率）与当前一致 ⇒ 相位不动。
	 *   见 `resolveJitterFrame()` 的注释（成因与实测数据都在那儿）。
	 */
	private jitterFrame: number = 0;
	/** 上一帧的相机姿态（位置 / 旋转基 / 焦距 / 场景分辨率），用于判"静止" */
	private lastCameraState: {
		px: number; py: number; pz: number;
		r0: number; r1: number; r2: number;
		r4: number; r5: number; r6: number;
		p00: number; p11: number; w: number; h: number;
	} | null = null;
	/** 静止帧抖动锁：默认开；置 false 即退回"每帧推进相位"的老行为（A/B 用） */
	private jitterLockEnabled: boolean = true;

	private renderGraph: RG.RenderGraph;
	private renderGraphResourceFactory: RenderGraphResourceFactory;
	private passManager: PassManager;
	public fullScreenTriangle: FullScreenTriangle;

	public postInit(): void {
		const canvas = <HTMLCanvasElement>document.getElementById('canvas');

		this.renderer = new WebGL2Renderer(canvas.getContext('webgl2', {powerPreference: "high-performance"}));
		this.renderer.setSize(this.resolutionUI.x, this.resolutionUI.y);

		console.log(`Vendor: ${this.renderer.rendererInfo[0]} \nRenderer: ${this.renderer.rendererInfo[1]}`);

		window.addEventListener('resize', () => this.resize());

		this.initScene();

		/**
		 * ★2026-09-24：静止帧抖动锁的 dev 自检钩子（与 `__globeOverlay` 同一套做法）。
		 * 用途：同一机位、同一会话里 A/B 对比"锁相位 / 不锁相位"的逐帧像素差
		 * （脚本 `local/脚本/research/probe_jitter_flicker.py`）。
		 */
		if (import.meta.env?.DEV) {
			(<any>window).__globeRender = {
				jitterLock: (): boolean => this.jitterLockEnabled,
				setJitterLock: (value: boolean): void => {
					this.jitterLockEnabled = !!value;
					this.lastCameraState = null;
				},
				/** [喂给抖动的帧号, 累计帧号] —— 静止时前者应当停住 */
				jitter: (): [number, number] => [this.jitterFrame, this.frameCount]
			};
		}
	}

	private initScene(): void {
		this.fullScreenTriangle = new FullScreenTriangle(this.renderer);

		this.renderGraph = new RG.RenderGraph();
		this.renderGraphResourceFactory = new RenderGraphResourceFactory(this.renderer);
		this.passManager = new PassManager(
			this.systemManager,
			this.renderer,
			this.renderGraphResourceFactory,
			this.renderGraph,
			this.systemManager.getSystem(SettingsSystem).settings
		);

		this.passManager.addPasses(
			new GBufferPass(this.passManager),
			new TAAPass(this.passManager),
			new ShadowMappingPass(this.passManager),
			new ShadingPass(this.passManager),
			new ScreenPass(this.passManager),
			new SSAOPass(this.passManager),
			new SelectionPass(this.passManager),
			new LabelPass(this.passManager),
			new AtmosphereLUTPass(this.passManager),
			new SSRPass(this.passManager),
			new DoFPass(this.passManager),
			new BloomPass(this.passManager),
			new TerrainTexturesPass(this.passManager),
			new SlippyMapPass(this.passManager),
			// 业务叠加图层（病害点标记 + 路段热力覆盖）；是否真的执行由
			// PassManager.updateRenderGraph() 读取 ?overlay=1 开关决定
			new OverlayPass(this.passManager)
		);

		this.passManager.listenToSettings();
	}

	private resize(): void {
		const {x: widthUI, y: heightUI} = this.resolutionUI;
		const {x: widthScene, y: heightScene} = this.resolutionUI;

		this.renderer.setSize(widthUI, heightUI);
		this.passManager.resize();

		for (const pass of this.passManager.passes) {
			pass.setSize(widthScene, heightScene);
		}
	}

	public update(deltaTime: number): void {
		const controlsSystem = this.systemManager.getSystem(ControlsSystem);
		const sceneSystem = this.systemManager.getSystem(SceneSystem);
		const settings = this.systemManager.getSystem(SettingsSystem).settings;
		const tiles = sceneSystem.objects.tiles;

		this.passManager.updateRenderGraph(
			controlsSystem.isSlippyMapVisible,
			controlsSystem.isTilesVisible
		);

		if (settings.get('labels').statusValue === 'on') {
			sceneSystem.objects.labels.updateFromTiles(tiles, sceneSystem.objects.camera, this.resolutionScene);
		}

		for (const object of sceneSystem.getObjectsToUpdateMesh()) {
			object.updateMesh(this.renderer);
		}

		const jitterFactor = settings.get('taa').statusValue === 'on' ? 1 : 0;

		sceneSystem.objects.camera.updateJitteredProjectionMatrix(
			this.resolveJitterFrame(sceneSystem.objects.camera),
			this.resolutionScene.x,
			this.resolutionScene.y,
			jitterFactor
		);

		this.renderGraph.render();

		this.pickObjectId();

		++this.frameCount;
	}

	/**
	 * ★2026-09-24：**静止帧不再推进 TAA 抖动相位**（修「3D 模型 / 路网与设施重叠处抖动」）。
	 *
	 * 【为什么会抖】TAA 靠"每帧把投影抖动 1/8 像素"（`Camera.jitterOffsets` 共 8 个相位）再多帧平均
	 * 得到抗锯齿；但 `taa.frag` 里那段防拖影逻辑会把历史值**夹到当前帧 3×3 邻域**
	 * （`accumSample = clamp(accumSample, minNeighbor, maxNeighbor)`），在**边缘像素**上等于
	 * "历史被拉回当前帧" ⇒ 相机完全静止时，轮廓仍随抖动相位逐帧摆动。
	 * 【实测】同一机位、不选中任何要素、5 帧间隔 0.6s：平均像素差 0.703、**3.18% 的像素在变**，
	 *   差异集中出现在所有建筑/道路轮廓上（放大 8× 的差异图一眼可见）；
	 *   关掉叠加层深度遮挡后 0.799（**更差**）⇒ 证明与叠加层的遮挡判据无关，是 TAA 自身的边缘摆动。
	 *   而路灯亮光/路网色带叠在 3D 模型上时之所以"看起来是模型在抖"，是因为那些半透明图元
	 *   把背后模型的边缘抖动罩了出来。
	 * 【怎么修】相机（世界矩阵 + 投影矩阵 + 场景分辨率）与上一帧完全一致时，**沿用同一个抖动相位**：
	 *   同一相位 ⇒ 每帧栅格化结果逐像素一致 ⇒ 边缘静止、叠加层的深度判据也稳定；
	 *   一旦相机开始动（拖拽/缩放/飞行/切视图），相位立刻恢复逐帧推进 —— 抗锯齿与拖影抑制
	 *   的行为与改造前完全一样，动态画面一点没变。
	 * 代价：静止画面会慢慢收敛到"该相位"的图像（亚像素级，肉眼不可见；相位差 ≤ 1/8 像素表值）。
	 */
	private resolveJitterFrame(camera: any): number {
		if (!this.jitterLockEnabled) {
			// 老行为：每帧推进相位（`jitter()` 读数也据此如实反映"实际喂给相机的那一帧号"）
			this.jitterFrame = this.frameCount;

			return this.jitterFrame;
		}

		const world = camera.matrixWorld?.values;
		const projection = camera.projectionMatrix?.values;

		if (!world || !projection) {
			return this.frameCount;
		}

		// 相机是否"基本没动"：位移 / 旋转基 / 焦距 / 分辨率都在阈值内 ⇒ 视为静止。
		// 用显式阈值而不是字符串相等：浮点噪声（引擎内部的平滑收尾）不该让相位一直往前跑。
		const moved = !this.lastCameraState
			|| Math.abs(world[12] - this.lastCameraState.px) > 1e-3
			|| Math.abs(world[13] - this.lastCameraState.py) > 1e-3
			|| Math.abs(world[14] - this.lastCameraState.pz) > 1e-3
			|| Math.abs(world[0] - this.lastCameraState.r0) > 1e-5
			|| Math.abs(world[1] - this.lastCameraState.r1) > 1e-5
			|| Math.abs(world[2] - this.lastCameraState.r2) > 1e-5
			|| Math.abs(world[4] - this.lastCameraState.r4) > 1e-5
			|| Math.abs(world[5] - this.lastCameraState.r5) > 1e-5
			|| Math.abs(world[6] - this.lastCameraState.r6) > 1e-5
			|| Math.abs(projection[0] - this.lastCameraState.p00) > 1e-6
			|| Math.abs(projection[5] - this.lastCameraState.p11) > 1e-6
			|| this.resolutionScene.x !== this.lastCameraState.w
			|| this.resolutionScene.y !== this.lastCameraState.h;

		if (moved) {
			this.lastCameraState = {
				px: world[12], py: world[13], pz: world[14],
				r0: world[0], r1: world[1], r2: world[2],
				r4: world[4], r5: world[5], r6: world[6],
				p00: projection[0], p11: projection[5],
				w: this.resolutionScene.x, h: this.resolutionScene.y
			};
			this.jitterFrame = this.frameCount;
		}

		return this.jitterFrame;
	}

	public getLastRenderGraph(): Set<RG.Node> {
		return this.renderGraph.lastGraph;
	}

	public getLastRenderGraphPassList(): RG.Pass<any>[] {
		return this.renderGraph.lastSortedPassList;
	}

	public getRenderGraphNodeConnectionSets(): {
		indegree: Map<Node, Set<Node>>;
		outdegree: Map<Node, Set<Node>>;
	} {
		return {
			indegree: this.renderGraph.indegreeSets,
			outdegree: this.renderGraph.outdegreeSets
		};
	}

	public createTileTexture(image: HTMLImageElement): AbstractTexture2D {
		return this.renderer.createTexture2D({
			width: image.width,
			height: image.height,
			data: image,
			minFilter: RendererTypes.MinFilter.Linear,
			magFilter: RendererTypes.MagFilter.Linear,
			wrap: RendererTypes.TextureWrap.ClampToEdge,
			format: RendererTypes.TextureFormat.RGBA8Unorm,
			mipmaps: false,
			flipY: false
		});
	}

	private pickObjectId(): void {
		const pickingSystem = this.systemManager.getSystem(PickingSystem);
		const controlsSystem = this.systemManager.getSystem(ControlsSystem);
		const pass = <GBufferPass>this.passManager.getPass('GBufferPass');

		if (!pass || !controlsSystem.isTilesVisible) {
			pickingSystem.clearHoveredObjectId();
			return;
		}

		pass.objectIdX = pickingSystem.pointerPosition.x;
		pass.objectIdY = pickingSystem.pointerPosition.y;

		pickingSystem.readObjectId(pass.objectIdBuffer);
	}

	public get resolutionUI(): Vec2 {
		const pixelRatio = window.devicePixelRatio;
		return new Vec2(window.innerWidth * pixelRatio, window.innerHeight * pixelRatio);
	}

	public get resolutionScene(): Vec2 {
		const pixelRatio = 1;
		return new Vec2(window.innerWidth * pixelRatio, window.innerHeight * pixelRatio);
	}
}
