/**
 * 业务叠加图层的 dev 开关。
 *
 * 支持两种写法（本前端用 vue-router 的 hash 模式，query 会落在 hash 里）：
 *   http://localhost:5174/#/globe?overlay=1     ← 大屏路由带参数
 *   http://localhost:5174/?overlay=1#/globe     ← 标准 search 参数
 *
 * 默认**关闭**：不打开这个开关时，ScreenPass 的 Overlay 输入为 null，
 * OverlayPass 会被渲染图整段裁掉（RenderGraph.buildGraphWithCulling），
 * 正式大屏既看不到叠加层、也不付出任何 GPU 代价（见 app/render/PassManager.ts 的 updateRenderGraph）。
 */

const readOverlayParams = (): URLSearchParams => {
	const params = new URLSearchParams(window.location.search);
	const hashQuery = window.location.hash.includes('?')
		? window.location.hash.slice(window.location.hash.indexOf('?') + 1)
		: '';

	if (hashQuery) {
		for (const [key, value] of new URLSearchParams(hashQuery).entries()) {
			if (!params.has(key)) {
				params.set(key, value);
			}
		}
	}

	return params;
};

const parseFlag = (value: string | null): boolean => {
	if (value === null) {
		return false;
	}

	return value !== '0' && value !== 'false' && value !== 'off';
};

let overlayEnabled: boolean = parseFlag(readOverlayParams().get('overlay'));
let overlayDebugEnabled: boolean = parseFlag(readOverlayParams().get('overlayDebug'));

/** 叠加图层当前是否启用（PassManager 每帧读它来决定 ScreenPass 的 Overlay 输入） */
export const isOverlayEnabled = (): boolean => overlayEnabled;

/** 运行时开关（验证脚本用它做「同一页面内 A/B 对照」，避免两次加载导致场景不一致） */
export const setOverlayEnabled = (value: boolean): void => {
	overlayEnabled = value;
};

/** 是否注册 window.__globeOverlay 调试钩子（只在 dev 打开叠加层时注册） */
export const isOverlayDebugEnabled = (): boolean => overlayEnabled || overlayDebugEnabled;
