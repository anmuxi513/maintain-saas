import {SettingsSchema} from "~/app/settings/SettingsSchema";
import {OverpassEndpoint} from "~/app/systems/TileLoadingSystem";
import RenderGraphSnapshot from "~/app/ui/RenderGraphSnapshot";

export default interface UISystemState {
	activeFeature: {type: number; id: number};
	fps: number;
	fpsSmooth: number;
	frameTime: number;
	frameTimeSmooth: number;
	mapTime: number;
	mapTimeMultiplier: number;
	mapTimeMode: number;
	// Vite/Vue 适配新增：当前导航模式（NavigationMode：0=Ground/3D，1=Free，2=Slippy/2D），
	// 供 Vue 大屏的 2D/3D 切换按钮反映真实状态（用户滚轮也可能切换模式）
	navigationMode: number;
	/**
	 * ★2026-09-25 新增：**引擎自己的光照状态** —— 当前太阳方向的 y 分量（`MapTimeSystem.sunDirection.y`）。
	 *
	 * 语义（与 `MapTimeSystem.update()` 逐字对应，别按字面理解成"太阳高度"）：
	 *   · `sunHeight >= 0` ⇒ 引擎正在渲染**夜色**（`sunDirection.y >= 0` 那一支：
	 *     `lightIntensity = 0`、`ambientIntensity = 0.1`、光照方向切到月亮）；
	 *   · `sunHeight < 0`  ⇒ 引擎在渲染**白天**（`lightIntensity = 10`、方向 = 太阳）。
	 * 之所以能这么判：`getTargetSunAndMoonDirection()` 返回的太阳方向 = 极坐标 → 笛卡尔后**取负**，
	 * 于是"太阳在地平线下（altitude < 0）"恰好对应 `y < 0`；4 个静态预设里唯一的夜景预设
	 * （`mapTimeMode === 4`）给的就是 `Vec3(0, 1, 0)` ⇒ `y = +1 >= 0`，与动态档同一口径。
	 *
	 * 谁在读：业务侧（`components/qatardemo/useQatarLayers.computeIsNight`）按它决定"路灯亮不亮"
	 * （用户要求「亮灯逻辑根据当地地图的引擎来，暗色就亮、浅色不亮」）⇒ 画面与灯光不可能互相矛盾。
	 */
	sunHeight: number;
	renderGraph: RenderGraphSnapshot;
	resourcesLoadingProgress: number;
	resourceInProgressPath: string;
	northDirection: number;
	settingsSchema: SettingsSchema;
	overpassEndpoints: OverpassEndpoint[];
	dataTimestamp: Date;
}
