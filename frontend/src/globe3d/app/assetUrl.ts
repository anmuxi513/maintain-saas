/**
 * Vite 适配新增：静态资源 URL 前缀。
 *
 * 引擎原本把贴图/模型写成绝对路径（/textures、/models、/misc），webpack 构建时
 * 用 CopyPlugin 拷到 build 根目录，因此根路径部署可以直接用。
 * 本前端支持部署在子路径（VITE_BASE=/maintain/），Vite 会把 public/ 下的文件
 * 挂到 base 之下，所以这里统一拼上 import.meta.env.BASE_URL：
 *   - base 为 '/'      → 原样返回（行为与原生 streets-gl 完全一致）
 *   - base 为 '/maintain/' → 返回 '/maintain/textures/...'
 */
export const assetUrl = (path: string): string => {
	const base = import.meta.env.BASE_URL || '/';

	if (base === '/') {
		return path;
	}

	return (base.endsWith('/') ? base.slice(0, -1) : base) + path;
};
