import System from "../System";
import MathUtils from "~/lib/math/MathUtils";
// Vite/Vue 适配：原来的 UI.tsx 用 React + recoil 渲染整个界面，
// 这里换成纯 Vue 的等价实现（同样的状态字段与监听器契约），界面由 Vue 组件渲染。
import UI from "../ui/VueUI";
import RenderSystem from "./RenderSystem";
import SceneSystem from "./SceneSystem";
import * as RG from "~/lib/render-graph";
import ControlsSystem from "./ControlsSystem";
import {getAtoms} from "~/app/ui/state/atoms";
import MapTimeSystem from "~/app/systems/MapTimeSystem";
import PickingSystem from "~/app/systems/PickingSystem";
import SettingsSystem from "~/app/systems/SettingsSystem";
import SettingsStorageDecorator from "~/app/settings/SettingsStorageDecorator";
import Utils from "~/app/Utils";
import TileLoadingSystem, {OverpassEndpoint} from "~/app/systems/TileLoadingSystem";
import UISystemState from "~/app/ui/UISystemState";
import RenderGraphSnapshot from "~/app/ui/RenderGraphSnapshot";
import UIActions from "~/app/ui/UIActions";

const FPSUpdateInterval = 0.4;

export default class UISystem extends System {
	private ui: UI;
	private state: UISystemState = {
		activeFeature: null,
		fps: 0,
		fpsSmooth: 0,
		frameTime: 0,
		frameTimeSmooth: 0,
		mapTime: Date.now(),
		mapTimeMode: this.getMapTimeModeFromLocalStorage(),
		mapTimeMultiplier: 1,
		navigationMode: 0,
		// ★2026-09-25：引擎光照状态（太阳方向 y）。初始 0 —— 与 MapTimeSystem 第一次
		// update() 之前"没有太阳方向"的处境一致，且 0 落在"夜色"那一支，与开屏默认
		// （`mapTimeMode` 默认 0 = Dynamic，按真实时间算）不冲突：真正判定永远来自 MapTimeSystem。
		sunHeight: 0,
		renderGraph: null,
		resourcesLoadingProgress: 0,
		resourceInProgressPath: '',
		northDirection: 0,
		settingsSchema: {},
		overpassEndpoints: [],
		dataTimestamp: null
	};
	private fpsUpdateTimer = 0;

	public postInit(): void {
		this.ui = new UI(this.state);
		this.updateDOM();

		this.systemManager.onSystemReady(MapTimeSystem, system => {
			this.ui.addStateFieldListener('mapTimeMode', value => {
				system.setState(value);
				localStorage.setItem('mapTimeMode', value.toString());
			});
		});

		this.systemManager.onSystemReady(PickingSystem, system => {
			this.ui.addStateFieldListener('activeFeature', value => {
				if (!value) {
					system.clearSelection();
				}
			});
		});

		this.systemManager.onSystemReady(TileLoadingSystem, system => {
			this.ui.addStateFieldListener('overpassEndpoints', value => {
				if (value.length > 0) {
					system.setOverpassEndpoints(value);
				}
			});

			system.fetchTilesTimestamp().then(timestamp => {
				this.ui.setStateFieldValue('dataTimestamp', timestamp);
			});
		});

		this.state.settingsSchema = this.systemManager.getSystem(SettingsSystem).schema;

		this.detectMobile();
	}

	private detectMobile(): void {
		if (Utils.isMobileBrowser() || !window.matchMedia("(pointer: fine)").matches) {
			alert('Mobile devices and touch devices are not supported. Please use a computer with a mouse and keyboard.');
		}
	}

	private updateDOM(): void {
		const settingsSystem = this.systemManager.getSystem(SettingsSystem);
		const commonStorage = this.ui;
		const settingsStorage = new SettingsStorageDecorator(settingsSystem.settings);

		const atoms = getAtoms(commonStorage, settingsStorage);

		const actions: UIActions = {
			updateRenderGraph: () => this.updateRenderGraph(),
			goToLatLon: (lat: number, lon: number): void => {
				this.systemManager.getSystem(ControlsSystem).setLatLon(lat, lon);
			},
			goToState: (lat: number, lon: number, pitch: number, yaw: number, distance: number): void => {
				this.systemManager.getSystem(ControlsSystem).setState(lat, lon, pitch, yaw, distance);
			},
			lookAtNorth: () => {
				this.systemManager.getSystem(ControlsSystem).lookAtNorth();
			},
			setTime: (time: number) => {
				this.ui.setStateFieldValue('mapTime', time);
			},
			resetSettings: () => settingsSystem.resetSettings(),
			setOverpassEndpoints: (endpoints: OverpassEndpoint[]) => {
				this.ui.setStateFieldValue('overpassEndpoints', endpoints);
			},
			resetOverpassEndpoints: () => {
				this.systemManager.getSystem(TileLoadingSystem).resetOverpassEndpoints();
			},
			getControlsStateHash: (): string => {
				return this.systemManager.getSystem(ControlsSystem).getCurrentStateHash();
			},
			// ★2026-09-25：叠加层"设备像素 → 米"的按需读数（业务侧聚合算格边长用）。
			//   口径必须与 `overlay.vert` 的 `metersPerPixel = 2·uTanHalfFovY/uViewportSize.y` 一致：
			//   · `uTanHalfFovY` 由 OverlayPass 从**投影矩阵的 m11** 反推（`1/m11`，`projection[5]`）
			//     —— 这里用同一来源、同一个兜底常数 0.364；
			//   · `uViewportSize` = `renderSystem.resolutionUI`（**设备像素**，含 devicePixelRatio）；
			//   · 深度取"相机到目标点"的距离：目标点就在相机视线正前方 ⇒ 它的视图深度**正好**
			//     等于这个距离，所以对"关注区域"是精确值（离目标很远的点会略偏大，只用于定格的粗细）。
			getOverlayMetrics: (): {distance: number; metersPerPixel: number} => {
				const controls = this.systemManager.getSystem(ControlsSystem);
				const camera = this.systemManager.getSystem(SceneSystem).objects.camera;
				const projection = camera?.projectionMatrix?.values;
				const m11 = projection ? projection[5] : 0;
				const tanHalfFovY = Math.abs(m11) > 1e-6 ? 1 / m11 : 0.364;
				const viewportHeight = Math.max(this.systemManager.getSystem(RenderSystem).resolutionUI.y, 1);
				// 与 `getControlsStateHash()` 同源（`lat,lon,pitch,yaw,distance`）。
				// ⚠️ 必须包 try/catch：控制器状态在第一帧 `ControlsSystem.update()` 之前还是空的，
				//   而 `serializeControlsState` 直接读字段 ⇒ 会在引擎启动瞬间抛错（本 getter 是
				//   业务侧定时调用的公开接口，不能把异常抛给调用方，与 `readCameraState` 同一口径）。
				let distance = Number.NaN;

				try {
					distance = Number(String(controls.getCurrentStateHash()).split(',')[4]);
				} catch (error) {
					distance = Number.NaN;
				}

				const depth = Number.isFinite(distance) && distance > 0
					? distance
					: Math.max(Number(camera?.position?.y) || 1, 1);

				return {distance: depth, metersPerPixel: 2 * tanHalfFovY / viewportHeight * depth};
			}
		}

		this.ui.update(atoms, actions);
	}

	public setResourcesLoadingProgress(progress: number): void {
		this.ui.setStateFieldValue('resourcesLoadingProgress', progress);
	}

	/**
	 * ★2026-09-25 新增：把**引擎自己的光照状态**发布给 Vue（字段语义见 `UISystemState.sunHeight`）。
	 *
	 * 为什么需要这个"对外写入口"：`ui` 是 private，而太阳方向只有 `MapTimeSystem` 自己算得出来
	 * （`navigationMode` / `resourcesLoadingProgress` 那种"UISystem 反过来去读别的 system"的做法
	 * 在这里要多一次 `getSystem(MapTimeSystem)` 取内部字段）。所以按**推**的方式：
	 * `MapTimeSystem.update()` 算完太阳方向就写一次，值没变时 `VueUI.setStateFieldValue` 直接返回，
	 * 每帧调用没有额外开销。
	 */
	public setStateFieldValue<T extends keyof UISystemState>(key: T, value: UISystemState[T]): void {
		if (!this.ui) {
			return;
		}

		this.ui.setStateFieldValue(key, value);
	}

	/** 读回某个 UI 状态字段（同一份 state，供引擎内部自查/发布会话使用） */
	public getStateFieldValue<T extends keyof UISystemState>(key: T): UISystemState[T] {
		return this.state[key];
	}

	public setResourceInProgressPath(path: string): void {
		this.ui.setStateFieldValue('resourceInProgressPath', path);
	}

	public setActiveFeature(type: number, id: number): void {
		console.log(`feature ${type} ${id}`);

		this.ui.setStateFieldValue('activeFeature', {type, id});
	}

	public clearActiveFeature(): void {
		this.ui.setStateFieldValue('activeFeature', null);
	}

	public updateFrameTime(frameTime: number): void {
		const value = MathUtils.lerp(this.state.frameTime, frameTime, 0.1);
		this.ui.setStateFieldValue('frameTime', value);
	}

	public get mapTime(): number {
		return this.state.mapTime;
	}

	private getRenderGraph(): RenderGraphSnapshot {
		const renderSystem = this.systemManager.getSystem(RenderSystem);
		const sourceGraph = renderSystem.getLastRenderGraph();
		const sourcePassList = renderSystem.getLastRenderGraphPassList();

		if (!sourceGraph || !sourcePassList) {
			return null;
		}

		const {indegree, outdegree} = renderSystem.getRenderGraphNodeConnectionSets();

		return <RenderGraphSnapshot>{
			graph: Array.from(sourceGraph).map(node => {
				const prev = Array.from(indegree.get(node)).map(n => n.name);
				const next = Array.from(outdegree.get(node)).map(n => n.name);
				const metadata: Record<string, string> = {};
				let localResources: Record<string, string>[] = null;
				let type: string = '';

				if (node instanceof RG.Pass) {
					type = 'pass';
					metadata.index = sourcePassList.indexOf(node).toString();
					const localResourcesSet = node.getAllResourcesOfType(RG.InternalResourceType.Local);
					localResources = Array.from(localResourcesSet).map(r => ({
						name: r.name,
						isTransient: r.isTransient.toString(),
						isUsedExternally: r.isUsedExternally.toString()
					}));
				} else if (node instanceof RG.Resource) {
					type = 'resource';
					metadata.isTransient = node.isTransient.toString();
					metadata.isUsedExternally = node.isUsedExternally.toString();
				}

				return {
					type,
					name: node.name,
					prev,
					next,
					metadata,
					localResources
				};
			}),
			passOrder: sourcePassList.map(p => p.name)
		}
	}

	public updateRenderGraph(): void {
		this.ui.setStateFieldValue('renderGraph', this.getRenderGraph());
	}

	private getMapTimeModeFromLocalStorage(): number {
		const saved = localStorage.getItem('mapTimeMode');

		if (saved !== null) {
			return parseInt(saved);
		}

		// Vite/Vue 适配：原版默认 1（静态光照预设），大屏要求「默认为当前的状态」，
		// 即 0 = Dynamic：光照与地图时间跟随真实当前时间（见 MapTimeSystem.MapTimeState）。
		return 0;
	}

	private updateNorthDirection(): void {
		const controlsSystem = this.systemManager.getSystem(ControlsSystem);
		if (controlsSystem) {
			this.ui.setStateFieldValue('northDirection', Math.round(-MathUtils.toDeg(controlsSystem.northDirection)));
		}
	}

	private updateOverpassEndpoints(): void {
		const tileLoadingSystem = this.systemManager.getSystem(TileLoadingSystem);
		if (tileLoadingSystem) {
			this.ui.setStateFieldValue('overpassEndpoints', tileLoadingSystem.overpassEndpoints);
		}
	}

	/**
	 * Vite/Vue 适配新增：把当前导航模式同步给 Vue 大屏，
	 * 这样 2D/3D 切换按钮能反映真实状态（用户滚轮缩放也会切换模式）。
	 */
	private updateNavigationMode(): void {
		const controlsSystem = this.systemManager.getSystem(ControlsSystem);

		if (controlsSystem) {
			this.ui.setStateFieldValue('navigationMode', controlsSystem.mode);
		}
	}

	private updateMapTime(deltaTime: number): void {
		const newMapTime = this.state.mapTime + deltaTime * 1000 * this.state.mapTimeMultiplier;
		this.ui.setStateFieldValue('mapTime', newMapTime);
	}

	private updateFPS(deltaTime: number): void {
		const newFps = Math.min(Math.round(1 / deltaTime), 1e3);
		this.ui.setStateFieldValue('fps', MathUtils.lerp(this.state.fps, newFps, 0.1));

		if (this.fpsUpdateTimer >= FPSUpdateInterval) {
			this.fpsUpdateTimer = 0;
			this.ui.setStateFieldValue('fpsSmooth', this.state.fps);
			this.ui.setStateFieldValue('frameTimeSmooth', this.state.frameTime);
		}

		this.fpsUpdateTimer += deltaTime;
	}

	public update(deltaTime: number): void {
		this.updateFPS(deltaTime);
		this.updateMapTime(deltaTime);
		this.updateOverpassEndpoints();
		this.updateNorthDirection();
		this.updateNavigationMode();
	}
}
