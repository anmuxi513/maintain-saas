import {OverpassEndpoint} from "~/app/systems/TileLoadingSystem";

export default interface UIActions {
	updateRenderGraph: () => void;
	goToLatLon: (lat: number, lon: number) => void;
	goToState: (lat: number, lon: number, pitch: number, yaw: number, distance: number) => void;
	lookAtNorth: () => void;
	setTime: (time: number) => void;
	resetSettings: () => void;
	setOverpassEndpoints: (endpoints: OverpassEndpoint[]) => void;
	resetOverpassEndpoints: () => void;
	getControlsStateHash: () => string;
	/**
	 * ★2026-09-25 新增：**按需**读引擎的"叠加层屏幕换算"（业务侧算聚合格边长用）。
	 *
	 * 为什么不是"每帧写进 Vue 状态"：这个值随视距**连续**变化（滚轮缩放时每帧都在变），
	 *   写进响应式状态等于每帧推一次 Vue 更新；而业务侧真正需要的只是"缩到某档时重算一次"，
	 *   轮询（`useQatarLayers` 的 `CLUSTER_POLL_MS`）足够，且**引擎热路径一行不动**。
	 *
	 * 语义（与 `overlay.vert` 里那两处 `metersPerPixel` 逐字对应）：
	 *   · `distance`        = 控制器状态里的相机到目标点距离（米），与 `getControlsStateHash()` 同源；
	 *   · `metersPerPixel`  = **在目标点所在平面上，1 个设备像素对应多少米**
	 *     （`2·tan(fovY/2)/视口高 × distance`）。叠加层的 sprite / 聚合偏移都以
	 *     **设备像素**为单位，所以这个值直接就是"px → 米"的换算系数。
	 */
	getOverlayMetrics: () => {distance: number; metersPerPixel: number};
}