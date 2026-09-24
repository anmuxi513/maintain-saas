#include <versionPrecision>

// 业务叠加图层（病害点 / 路网色带 / 巡游线 / 设施点）专用顶点着色器。
//
// 每个要素是一个实例（分量布局见 app/objects/OverlayLayer.ts 的 OverlayInstanceComponents）：
//   instancePosition  相对图层原点的位移（米）
//   instanceScale     sizeX/sizeY/sizeZ（米；贴地图元的 y 分量恒为 1，且 position.y = 0）
//   instanceColor     per-feature 颜色 + 不透明度
//   instanceRotation  绕 Y 轴的偏航角（弧度，单分量）
//   instanceShape     ★2026-09-22 新增：形状码（0 = 圆点 / 1~1.75 = 色带+两端处理 / -1 = 立体盒子）
//   instanceEmphasis  ★2026-09-22 新增：0 = 静止，1 = 脉冲（片元里由 uTime 驱动）
//
// ★ 几何外扩（2026-09-22）：贴地图元的几何四边形被故意做成 ±0.5 * GeometryExtent
//   （见 OverlayLayer.ts 的 QuadPositions），这里再按实例把它**收缩**到
//   「要素尺寸 + 余量」：
//     · 普通实例：1.6 倍要素尺寸 —— 多出来的只有抗锯齿要用的亚像素级余量，几乎不增加 overdraw；
//     · emphasis 实例：4.6 倍要素尺寸 —— 给脉冲光环留整圈余量（全场景只有 1~2 个实例）。
//   形状本身仍由片元着色器用 SDF 精确画在要素尺寸以内 ⇒ 尺寸语义不变。

in vec3 position;
in vec3 instancePosition;
in vec3 instanceScale;
in vec4 instanceColor;
in float instanceRotation;
in float instanceShape;
in float instanceEmphasis;
in vec2 instanceMiter;

out vec4 vColor;
out vec2 vHalfSize;
out vec2 vLocalMeters;
out vec3 vUnitPosition;
out float vShape;
out float vEmphasis;
out vec2 vMiter;
/**
 * ★2026-09-23：图片标记（sprite）在本格图集里的归一化 UV（0~1，v=0 对应图片**上边缘**）。
 * 只有 sprite 实例会用到（片元里按形状码选分支），其余实例是常量。
 */
out vec2 vSpriteUv;
/**
 * ★2026-09-22：本片元到相机的视线深度（米，正数）。
 * 片元着色器用它和 GBuffer 深度附件里的"场景表面深度"比较，做**真实深度遮挡**：
 * 叠加层贴在地上，凡是"场景几何（3D 设施模型 / 建筑 / 地形）在它前面"的像素直接丢弃，
 * 于是路网色带不可能再盖住路灯、信号灯这些 3D 模型（见 overlay.frag）。
 */
out float vViewDepth;

uniform MainBlock {
	mat4 modelViewMatrix;
	mat4 projectionMatrix;
	float opacityScale;
};

/* ── ★2026-09-23 图片标记（sprite）需要的几个普通 uniform ────────────────────────
 * 这几个同时在 overlay.frag 里声明（GLSL 链接同名 uniform），口径必须一致。
 */
/** 视口尺寸（像素，= 叠加层附件的尺寸 = UI 分辨率），用来算"一米等于几个像素" */
uniform vec2 uViewportSize;
/** tan(fovY / 2)：由 OverlayPass 每帧从投影矩阵取（透视矩阵的 m11 = 1/tan(fovY/2)） */
uniform float uTanHalfFovY;
/** 叠加层抬离地面的高度（米）与"抬升→视线深度"的换算系数：见 overlay.frag 的遮挡判据 */
uniform float uOverlayLiftM;
uniform float uLiftDepthScale;
/** 图集格号上限（= 格子数 - 1），越界即夹住（与 OverlayLayer.OverlaySpriteCellCount 一致） */
const float SpriteMaxCell = 2.0;
/**
 * ★2026-09-23：sprite 形状码的判定区间。
 *   sprite 码 = `2 + 图集格号` ⇒ 2 / 3 / 4；
 *   左边界取 **1.9**（不是 1.5！）：色带的"两端接缝"码是 1.75，用 1.5 会把色带误判成 sprite
 *   （见下面的注释与 OverlayShapeCode 的说明）。
 */
const float SpriteMinCode = 1.9;
const float SpriteMaxCode = 2.0 + SpriteMaxCell + 0.1;

/**
 * ★2026-09-24：**路灯亮灯光晕**的形状码（= OverlayLayer.OverlayShapeCode.LampGlow）。
 * 与 sprite 共用同一条 billboard 几何路径，只有一处差别：**面片以锚点为中心**
 * （sprite 是"底边贴锚点、向上长"）。片元里程序化画柔光，不读图集。
 * ⚠️ 6 夹在 sprite（2~4）与 ring（5）之间，所以这里必须用**两个独立区间**判定，
 * 不能用 `> SpriteMinCode && < 6.1` 这种合并写法（那会把 ring 当成 billboard 画）。
 */
const float LampGlowCode = 6.0;

/** 几何四边形相对要素尺寸的最大放大倍数（与 OverlayLayer.ts 的 OverlayGeometryExtent 一致，改一处必须改另一处） */
const float GeometryExtent = 4.6;
/** 普通实例的抗锯齿余量（相对要素半尺寸） */
const float AaMargin = 0.30;
/** emphasis 实例的余量（相对要素半尺寸）：几何 = 要素的 4.6 倍，够脉冲光环跑一整圈 */
const float PulseMargin = 1.80;
/** 贴地图元几何的半边长（= GeometryExtent / 2）：sprite 用它把几何归一化成 [-1,1] 的方形 */
const float QuadHalfExtent = GeometryExtent * 0.5;

void main() {
	vec3 scaled;

	vShape = instanceShape;
	vEmphasis = instanceEmphasis;
	vMiter = instanceMiter;
	vUnitPosition = position;
	vColor = vec4(instanceColor.rgb, instanceColor.a * opacityScale);
	vSpriteUv = vec2(0.0);

	// ── ★2026-09-23：图片标记（billboard）────────────────────────────────────────
	// 与贴地图元**完全不同的两条几何路径**：
	//   · 相机朝向：直接在**视图空间**里组面片（view 空间的 XY 平面天然面向相机）；
	//   · 屏幕恒定像素尺寸：世界尺寸 = 像素尺寸 × (2·tan(fovY/2)/视口高) × 视线深度
	//     ⇒ 无论缩放到哪一级，图钉在屏幕上都是同样大（像地图 App 的 POI 图钉）；
	//   · 锚点 = 要素位置（贴地点），面片从锚点**向上**长 ⇒ 图钉的尖正好落在点位上；
	//   · `sizeX`/`sizeY` 在这里是**像素**宽度/高度（贴地图元是米）。
	//
	// ⚠️⚠️ 判据必须用 **SpriteMinCode / SpriteMaxCode**，别写成 `> 1.5 && < 4.5`：
	//   色带的"两端都是接缝"码正好是 **1.75**，用 1.5 当左边界会把那一整类色带
	//   误送进 sprite 分支（按"米的尺寸"当像素画图钉）⇒ 路网会整片消失/糊掉
	//   （2026-09-23 实测踩过）。sprite 码是 **2/3/4 三个整数**，所以左边界取 1.9。
	// 两个**互不相邻**的区间：sprite（2/3/4，图集图钉）与 lamp（6，程序化亮灯光晕）
	if ((instanceShape > SpriteMinCode && instanceShape < SpriteMaxCode)
			|| (instanceShape > LampGlowCode - 0.1 && instanceShape < LampGlowCode + 0.1)) {
		// 几何是 ±QuadHalfExtent 的方片（躺在 XZ 平面上）⇒ 归一化成 [-1,1] 的方形坐标
		vec2 quad = vec2(position.x, position.z) / QuadHalfExtent;
		/** 本实例是不是"路灯亮灯光晕"（以锚点为中心），否则是图钉（底边贴锚点、向上长） */
		float isLampGlow = abs(instanceShape - LampGlowCode) < 0.5 ? 1.0 : 0.0;

		vec4 anchor = modelViewMatrix * vec4(instancePosition, 1.0);
		float depth = max(-anchor.z, 1.0);
		float metersPerPixel = 2.0 * uTanHalfFovY / max(uViewportSize.y, 1.0);
		vec2 sizeWorld = max(instanceScale.xy, vec2(1.0)) * metersPerPixel * depth;

		vec3 viewPosition = anchor.xyz + vec3(
			quad.x * sizeWorld.x * 0.5,
			// 图钉：底边贴锚点、向上铺满高度；光晕：**以锚点为中心**（罩在灯泡上）
			mix((quad.y * 0.5 + 0.5), quad.y * 0.5, isLampGlow) * sizeWorld.y,
			0.0
		);

		gl_Position = projectionMatrix * vec4(viewPosition, 1.0);
		// UV：v 轴翻过来，让图片的"上边缘"落在面片顶部（引擎上传图片时 flipY = false）。
		// ★ 路灯亮灯光晕用同一个 0~1 的方形 UV 在片元里算"到中心的归一化距离"（不读图集）。
		vSpriteUv = vec2(quad.x * 0.5 + 0.5, 0.5 - quad.y * 0.5);
		vHalfSize = vec2(0.5);
		vLocalMeters = vec2(0.0);
		// 深度遮挡用**锚点**的视线深度：片元里的判据会再把抬升折算回地面，
		// 而图钉本身是站在地面上的 ⇒ 这里先减掉抬升，等于让判据对图钉做"纯地面比较"。
		// 光晕的锚点本来就在灯泡高度（由业务用 lift 给），同样照这个公式走即可。
		vViewDepth = depth - uOverlayLiftM * uLiftDepthScale;

		return;
	}

	if (instanceShape < -0.5) {
		// 立体盒子（markerGroup 的历史几何，业务已不用）：几何即实例尺寸，不做外扩/收缩
		scaled = position * instanceScale;
		vHalfSize = vec2(0.5);
		vLocalMeters = vec2(0.0);
	} else {
		vec2 halfSize = max(abs(instanceScale.xz), vec2(0.001)) * 0.5;
		float emph = step(0.5, instanceEmphasis);

		// 相对外扩量：普通实例 0.30（几何 = 1.6 倍要素尺寸）；emphasis 1.80（几何 = 4.6 倍）
		vec2 relMargin = mix(vec2(AaMargin), vec2(PulseMargin), emph);
		// 色带长度方向留出斜接楔形的位置（半宽的 2.5 倍），转角外侧才能画满且不靠重叠。
		// 圆点仍走原来的抗锯齿余量。
		if (instanceShape >= 0.5) {
			relMargin.x = max(relMargin.x, halfSize.y * 2.5 / halfSize.x);
		} else {
			relMargin.x = mix(min(relMargin.x, halfSize.y * 1.5 / halfSize.x), relMargin.x, emph);
		}

		vec2 factor = (1.0 + relMargin) / GeometryExtent;

		// 按实例把放大的几何收缩到「要素尺寸 + 余量」
		scaled = vec3(
			position.x * instanceScale.x * factor.x,
			position.y * instanceScale.y,
			position.z * instanceScale.z * factor.y
		);

		vHalfSize = halfSize;
		// 片元要用的是**未旋转**的本地米坐标（形状在本地坐标系里定义，靠旋转整体朝向）
		vLocalMeters = scaled.xz;
	}

	// 绕 Y 轴旋转。约定（与 CPU 侧 OverlayLayer 的 yaw 计算严格一致）：
	// 引擎坐标 x = 北向米、z = 东向米；yaw = atan2(-dz, dx)，
	// 于是本地 +x 轴（sizeX 方向）正好对齐「从 a 点到 b 点」的走向。
	float c = cos(instanceRotation);
	float s = sin(instanceRotation);
	vec3 localPosition = vec3(scaled.x * c + scaled.z * s, scaled.y, -scaled.x * s + scaled.z * c);

	vec4 cameraSpacePosition = modelViewMatrix * vec4(localPosition + instancePosition, 1.0);

	// 引擎视图空间：相机朝 -z 看 ⇒ 视线深度 = -z（正数，米）
	vViewDepth = -cameraSpacePosition.z;

	gl_Position = projectionMatrix * cameraSpacePosition;
}
