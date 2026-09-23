#include <versionPrecision>

out vec4 FragColor;

in vec2 vUv;

uniform sampler2D tHDR;
uniform sampler2D tLabels;
uniform sampler2D tSlippyMap;
uniform sampler2D tOverlay;

uniform Uniforms {
	vec2 resolution;
	float slippyMapFactor;
};

#include <gamma>

// from https://iquilezles.org/articles/distfunctions
float roundedBoxSDF(vec2 CenterPosition, vec2 Size, float Radius) {
	return length(max(abs(CenterPosition) - Size + Radius, 0.0)) - Radius;
}

void main() {
	vec2 uv = vUv;

	vec4 labels = vec4(0);

	#if LABELS_ENABLED == 1
		labels = texture(tLabels, uv);

		float bordersSDF = roundedBoxSDF(vUv * resolution - resolution * 0.5, resolution * 0.5, 100.);
		labels.a *= smoothstep(0., -100., bordersSDF);
	#endif

	vec3 sceneColor = LINEARtoSRGB(texture(tHDR, uv).rgb);
	vec3 sceneWithLabelsColor = mix(sceneColor, labels.rgb, labels.a);

	vec3 withSlippyMap = mix(sceneWithLabelsColor, texture(tSlippyMap, uv).rgb, slippyMapFactor);

	// 业务叠加图层：**必须放在 slippyMap 混合之后**，否则 2D 模式下会被栅格底图盖住
	// （2D 时 slippyMapFactor=1）。Overlay 附件里存的是预乘 alpha，所以合成用
	// "src + dst * (1 - src.a)" 而不是 mix()。
	#if OVERLAY_ENABLED == 1
		vec4 overlay = texture(tOverlay, uv);
		withSlippyMap = overlay.rgb + withSlippyMap * (1.0 - overlay.a);
	#endif

	FragColor = vec4(withSlippyMap, 1);
}
