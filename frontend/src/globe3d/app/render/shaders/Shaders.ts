import ShaderPrecompiler from "./ShaderPrecompiler";

type ShadersCollection = Record<string, {vertex: string; fragment: string}>;

// Vite 适配：webpack 的 require.context 在 Vite 中不可用，改用 import.meta.glob 以原始文本收集 shader。
// import.meta.glob 的 key 形如 '../../../resources/shaders/basic.vert'，
// 这里按 basename 归一化，语义与原来的 require.context('...', true, /\.vert|.frag$/i) 一致。
const shaderSources = import.meta.glob('../../../resources/shaders/*.{vert,frag}', {
	query: '?raw',
	import: 'default',
	eager: true
}) as Record<string, string>;

const mapShaderFiles = (modules: Record<string, string>): ShadersCollection => {
	return Object.entries(modules).reduce((accumulator: ShadersCollection, [path, source]) => {
		const fileName = path.split('/').pop();
		const type = fileName.endsWith('.vert') ? 'vertex' : 'fragment';
		const key = fileName.slice(0, -5);

		return {
			...accumulator,
			[key]: {
				...accumulator[key],
				[type]: source
			}
		};
	}, {});
}

const Shaders: ShadersCollection = mapShaderFiles(shaderSources);

for (const collection of Object.values(Shaders)) {
	if (collection.vertex) {
		collection.vertex = ShaderPrecompiler.resolveIncludes(collection.vertex);
	}

	if (collection.fragment) {
		collection.fragment = ShaderPrecompiler.resolveIncludes(collection.fragment);
	}
}

export default Shaders;
