import {shallowRef} from "vue";
import type {ShallowRef} from "vue";
import type {StateStorage} from "~/app/ui/state/utils";
import type {SettingsObjectEntry} from "~/app/settings/SettingsObject";
import type {SettingsSchema} from "~/app/settings/SettingsSchema";
import type {OverpassEndpoint} from "~/app/systems/TileLoadingSystem";
import type RenderGraphSnapshot from "~/app/ui/RenderGraphSnapshot";

/**
 * 替代 recoil atom 的最小实现：Vue shallowRef + 与 StateStorage 的双向同步，
 * 语义等价于原来的 bidirectionalSyncEffect(key, storage)：
 *   - 读取：以 storage 当前值初始化
 *   - 写入：set() 写回 storage（由 storage 再回调 listener 更新 ref，避免两份状态不一致）
 *   - 外部变更：storage 触发 listener 时同步到 ref
 *
 * 注意：StateStorage.addStateFieldListener 会「立即以当前值回调一次」，
 * 与 UI 类的实现保持一致，因此构造后 ref 一定是 storage 的最新值。
 */
export class SyncedAtom<T> {
	private readonly ref: ShallowRef<T>;
	private readonly key: string;
	private readonly storage: StateStorage;
	private readonly listener: (value: T) => void;

	public constructor(key: string, storage: StateStorage) {
		this.key = key;
		this.storage = storage;
		this.ref = shallowRef<T>(storage.getStateFieldValue(key));

		this.listener = (value: T): void => {
			if (this.ref.value !== value) {
				this.ref.value = value;
			}
		};

		storage.addStateFieldListener(key, this.listener);
	}

	public get value(): T {
		return this.ref.value;
	}

	public set(value: T): void {
		this.storage.setStateFieldValue(this.key, value);
	}

	public update(updater: (value: T) => T): void {
		this.set(updater(this.ref.value));
	}
}

export interface AtomsCollection {
	activeFeature: SyncedAtom<{type: number; id: number}>;
	fps: SyncedAtom<number>;
	frameTime: SyncedAtom<number>;
	mapTime: SyncedAtom<number>;
	mapTimeMultiplier: SyncedAtom<number>;
	mapTimeMode: SyncedAtom<number>;
	/** 当前导航模式（0=Ground/3D，2=Slippy/2D），见 NavigationMode */
	navigationMode: SyncedAtom<number>;
	/**
	 * ★2026-09-25 新增：引擎自己的光照状态 = `MapTimeSystem.sunDirection.y`
	 * （`>= 0` ⇒ 引擎在渲染夜色）。语义与理由见 `UISystemState.sunHeight` 的注释；
	 * 由 `MapTimeSystem.update()` 每帧写入（值不变时 `VueUI.setStateFieldValue` 会直接返回，
	 * 不会产生无谓的 Vue 更新）。
	 */
	sunHeight: SyncedAtom<number>;
	resourcesLoadingProgress: SyncedAtom<number>;
	resourceInProgressPath: SyncedAtom<string>;
	renderGraph: SyncedAtom<RenderGraphSnapshot>;
	northDirection: SyncedAtom<number>;
	settingsObject: (param: string) => SyncedAtom<SettingsObjectEntry>;
	settingsSchema: SyncedAtom<SettingsSchema>;
	overpassEndpoints: SyncedAtom<OverpassEndpoint[]>;
	dataTimestamp: SyncedAtom<Date>;
}

export const getAtoms = (
	commonStorage: StateStorage,
	settingsStorage: StateStorage
): AtomsCollection => {
	// 设置项 atom 与原实现一样按需创建（atomFamily 语义），避免在设置尚未注册时读到 undefined
	const settingsObjectAtoms = new Map<string, SyncedAtom<SettingsObjectEntry>>();

	return {
		activeFeature: new SyncedAtom('activeFeature', commonStorage),
		fps: new SyncedAtom('fpsSmooth', commonStorage),
		frameTime: new SyncedAtom('frameTimeSmooth', commonStorage),
		mapTime: new SyncedAtom('mapTime', commonStorage),
		mapTimeMultiplier: new SyncedAtom('mapTimeMultiplier', commonStorage),
		mapTimeMode: new SyncedAtom('mapTimeMode', commonStorage),
		navigationMode: new SyncedAtom('navigationMode', commonStorage),
		sunHeight: new SyncedAtom('sunHeight', commonStorage),
		resourcesLoadingProgress: new SyncedAtom('resourcesLoadingProgress', commonStorage),
		resourceInProgressPath: new SyncedAtom('resourceInProgressPath', commonStorage),
		renderGraph: new SyncedAtom('renderGraph', commonStorage),
		northDirection: new SyncedAtom('northDirection', commonStorage),
		settingsObject: (param: string): SyncedAtom<SettingsObjectEntry> => {
			if (!settingsObjectAtoms.has(param)) {
				settingsObjectAtoms.set(param, new SyncedAtom<SettingsObjectEntry>(param, settingsStorage));
			}

			return settingsObjectAtoms.get(param);
		},
		settingsSchema: new SyncedAtom('settingsSchema', commonStorage),
		overpassEndpoints: new SyncedAtom('overpassEndpoints', commonStorage),
		dataTimestamp: new SyncedAtom('dataTimestamp', commonStorage)
	};
}
