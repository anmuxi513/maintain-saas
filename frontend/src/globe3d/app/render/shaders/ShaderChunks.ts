// Vite 适配：webpack 的 require.context 在 Vite 中不可用，改用 import.meta.glob 读取原始文本。
// key 归一化为「无扩展名的文件名」，与 #include <name> 的写法对应（见 ShaderPrecompiler）。
const shaderChunkSources = import.meta.glob('../../../resources/shaders/chunks/*.glsl', {
	query: '?raw',
	import: 'default',
	eager: true
}) as Record<string, string>;

const mapFiles = (modules: Record<string, string>): Record<string, string> => {
	return Object.entries(modules).reduce((accumulator: Record<string, string>, [path, source]) => {
		accumulator[path.split('/').pop().replace('.glsl', '')] = source;

		return accumulator;
	}, {});
}

const ShaderChunks = mapFiles(shaderChunkSources);

export default ShaderChunks;
