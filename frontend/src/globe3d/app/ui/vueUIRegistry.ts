import {shallowRef} from "vue";
import type {ShallowRef} from "vue";
import type VueUI from "~/app/ui/VueUI";

/**
 * Vue 壳体与引擎之间的桥：引擎在 UISystem.postInit 里 new VueUI(state)，
 * VueUI 构造时把自己登记到这里，Vue 组件即可拿到引擎状态（fps/加载进度/时间…）与动作。
 *
 * 放在独立模块里是为了避免 VueUI ↔ bridge 的循环依赖。
 */
export const activeVueUI: ShallowRef<VueUI | null> = shallowRef<VueUI | null>(null);

export const setActiveVueUI = (ui: VueUI | null): void => {
	activeVueUI.value = ui;
};
