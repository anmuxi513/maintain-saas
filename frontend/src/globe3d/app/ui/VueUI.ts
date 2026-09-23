import {shallowRef} from "vue";
import type {ShallowRef} from "vue";
import type {AtomsCollection} from "~/app/ui/state/atoms";
import type {StateStorage} from "~/app/ui/state/utils";
import type UISystemState from "~/app/ui/UISystemState";
import type UIActions from "~/app/ui/UIActions";
import {setActiveVueUI} from "~/app/ui/vueUIRegistry";

type Listeners = {
	[Key in keyof UISystemState]?: ((value: UISystemState[Key]) => void)[];
};

/**
 * 原 UI.tsx 的纯 Vue 版：把 React 的 createRoot(<RecoilRoot><Root/></RecoilRoot>) 换掉，
 * 其余（状态字段 + 监听器）逐行保留 —— 引擎里 MapTimeSystem / PickingSystem / App
 * 都只依赖这几个方法和 mapTime 读写，UI 的渲染职责交给 Vue 组件。
 */
export default class VueUI implements StateStorage {
	private readonly state: UISystemState;
	private readonly listeners: Listeners = {};
	private atomsValue: AtomsCollection | null = null;
	private actionsValue: UIActions | null = null;

	/** Vue 侧用来判断「引擎已就绪、可以渲染 HUD」 */
	public readonly ready: ShallowRef<boolean> = shallowRef(false);

	public constructor(state: UISystemState) {
		this.state = state;

		setActiveVueUI(this);
	}

	public update(atoms: AtomsCollection, actions: UIActions): void {
		this.atomsValue = atoms;
		this.actionsValue = actions;

		const element = document.getElementById('ui');

		if (element) {
			// 与原 React 版一致：UI 区域内的点击不应穿透到 canvas
			element.addEventListener('click', event => {
				event.stopPropagation();
			});
		}

		this.ready.value = true;
	}

	public get atoms(): AtomsCollection | null {
		return this.atomsValue;
	}

	public get actions(): UIActions | null {
		return this.actionsValue;
	}

	public setStateFieldValue<T extends keyof UISystemState>(key: T, value: UISystemState[T]): void {
		if (this.state[key] === value) {
			return;
		}

		this.state[key] = value;

		if (this.listeners[key]) {
			for (const callback of this.listeners[key]) {
				callback(value);
			}
		}
	}

	public getStateFieldValue<T extends keyof UISystemState>(key: T): UISystemState[T] {
		return this.state[key];
	}

	public addStateFieldListener<T extends keyof UISystemState>(key: T, callback: (value: UISystemState[T]) => void): void {
		if (!this.listeners[key]) {
			this.listeners[key] = [];
		}

		this.listeners[key].push(callback);
		callback(this.state[key]);
	}

	public removeStateFieldListener<T extends keyof UISystemState>(key: T, callback: (value: UISystemState[T]) => void): void {
		if (!this.listeners[key]) {
			return;
		}

		const index = this.listeners[key].indexOf(callback);

		if (index === -1) {
			return;
		}

		this.listeners[key].splice(index, 1);
	}
}
