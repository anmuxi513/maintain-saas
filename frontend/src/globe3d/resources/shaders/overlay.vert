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
/**
 * ★2026-09-24：sprite（图钉 / 巡检 / 聚合 icon / 聚合角标圆底 / 聚合数字）的形状码判定区间。
 *
 * 图集 **20 格**（0/1/2 病害、3/4/5 巡检、6 历史圆底、7..16 数字、17..19 带样式的角标圆底），
 * 形状码是**分段映射**（片元里按段算格号），所以这里要**五个互不相邻**的区间：
 *   病害 2/3/4 · 巡检 7/8/9 · 历史圆底 12 · 数字 13..22 · 角标圆底 40..42
 * 左边界取 **1.9**（不是 1.5！）：色带的"两端接缝"码是 1.75，用 1.5 会把色带误判成 sprite。
 * ⚠️ 中间的 5（贴地脉冲）、6（路灯亮光）不能被吞进来 —— 区间分开写，别合并。
 *
 * ★2026-09-25：**聚合 icon 直接复用病害/巡检图钉**（用户：「就用我已经有的病害 icon 当聚合样式」）
 *   ⇒ 它的形状码就是 2/3/4 或 7/8/9，**不需要新区间**；只有"角标圆底"新增了 40..42。
 */
const float SpriteMinCode = 1.9;
const float DiseaseSpriteMaxCode = 4.1;
const float ManualSpriteMinCode = 6.9;
const float ManualSpriteMaxCode = 9.1;
const float ClusterBadgeCode = 12.0;
const float ClusterDigitMinCode = 12.9;
const float ClusterDigitMaxCode = 22.1;
/**
 * ★2026-09-25：**带样式的角标圆底**（码 40+严重度序号 → 图集格 17+序号）。
 *
 * 它是"数字角标的底盘"：**中心锚定 + 吃像素偏移**（和数字一样），所以必须算进
 * `isClusterCode` 里；圆本身取自病害图钉的头部（深色圆盘 + 同色外圈 + 细白描边），
 * 于是数字角标与图钉是同一套样式（用户要求「数字的样式也贴合病害点的 icon 样式」）。
 */
const float ClusterBadgeMinCode = 39.5;
const float ClusterBadgeMaxCode = 42.5;

/** 本实例是不是"聚合角标圆底 / 聚合数字"（这些要走像素偏移 + 中心锚定，见下面的 offsetPx） */
bool isClusterCode(float code) {
	return (code > ClusterBadgeCode - 0.1 && code < ClusterBadgeCode + 0.1)
		|| (code > ClusterDigitMinCode && code < ClusterDigitMaxCode)
		|| (code > ClusterBadgeMinCode && code < ClusterBadgeMaxCode);
}

/**
 * ★2026-09-24：**路灯亮灯光晕**的形状码（= OverlayLayer.OverlayShapeCode.LampGlow）。
 * 与 sprite 共用同一条 billboard 几何路径，只有一处差别：**面片以锚点为中心**
 * （sprite 是"底边贴锚点、向上长"）。片元里程序化画柔光，不读图集。
 * ⚠️ 6 夹在 sprite（2~4）与 ring（5）之间，所以这里必须用**两个独立区间**判定，
 * 不能用 `> SpriteMinCode && < 6.1` 这种合并写法（那会把 ring 当成 billboard 画）。
 */
const float LampGlowCode = 6.0;

/**
 * ★2026-09-24：**贴地圆形脉冲**的形状码（= OverlayLayer.OverlayShapeCode.GroundRing = 5）。
 *
 * ── 为什么需要它（修用户报的 bug）──────────────────────────────────────────────
 * 用户原话：「这个标记点的闪烁效果我放大层级他才正好在标记点下方，我缩小地图展示层级他就偏移了。」
 * 根因：**标记与脉冲锚在同一个世界坐标（同 lat/lon、同为 lift = 0.4 m），但尺寸口径不同**：
 *   · 病害标记 = sprite（码 2/3/4）：`sizeX/sizeY` 是**屏显像素**（现 64 px），
 *     世界尺寸 = 像素 × (2·tan(fovY/2)/视口高) × 视线深度 ⇒ 缩放到任何层级在屏幕上都一样大，
 *     且面片是**从锚点向上长**（见上面 billboard 分支）⇒ 徽章永远浮在锚点上方约 64 px；
 *   · 贴地脉冲 = ring（本码 5）：`sizeX/sizeZ` 是**米**（业务给 18 m）⇒
 *     近景 18 m ≈ 100+ px，环包住水滴尖，看着正好在标记点下方；
 *     远景 18 m ≈ 13 px，缩成锚点上的一个小点，而徽章仍浮在上方 64 px
 *     ⇒ 用户看到的"偏移 / 和标记点脱节"。位置其实一直是对的（圆心就在锚点）。
 *
 * ── 修法 ──────────────────────────────────────────────────────────────────────
 * 给 ring 的**世界尺寸**取 `max(米制尺寸, 最小屏显直径对应的米数)`（见下面 RingMinScreenPx）：
 * 几何**仍是贴地四边形**（语义与 drawLayer 不变，绝不改成 billboard / 屏幕空间 sprite），
 * 圆心仍精确落在锚点上 ⇒ 近景不变（18 m 米制尺寸占主导，还是那个贴地涟漪），
 * 远景变成"屏幕恒定 ≈ 46 px"的地面椭圆，永远贴在标记点下方。
 */
const float RingCode = 5.0;

/**
 * ★2026-09-24：贴地脉冲（ring）的**屏幕最小直径**（像素）。
 *
 * 46 px 的出处：病害标记图 PNG（`frontend/public/markers/disease_markers.png`，整图 64 px 见方，
 * 业务常量 `DISEASE_MARKER_PX = 64`）里那圈**地面涟漪的宽度 ≈ 0.72 × 64 ≈ 46 px**。
 * 取同一个数，远景时贴地脉冲就与图钉自带的那圈涟漪同宽，两者看着仍是一体的。
 * ⚠️ 改 `DISEASE_MARKER_PX`（业务侧，现 64）时必须一起改这个数（≈ 0.72 × 新值），
 *    否则远景下脉冲又和图钉的涟漪对不齐。
 *
 * 效果（实测见 local/脚本/research/probe_pulse_zoom.py）：
 *   · 近景（250 m 飞到该点）：18 m ＞ 46 px 对应的米数 ⇒ 尺寸不变，仍是 18 m 贴地涟漪；
 *   · 远景（默认 2000 m 视距）：环变成屏幕恒定 ≈ 46 px 的地面椭圆（修复前约 13 px），圆心仍在锚点。
 * ⚠️ 只影响 ring 一个形状码，其它码（色带 1~1.75 / sprite 2/3/4 / 光晕 6 / 盒子 -1）一律走原路径。
 */
const float RingMinScreenPx = 46.0;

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
	// ⚠️⚠️ 判据必须用下面这几个常量，别写成 `> 1.5 && < 4.5`：
	//   色带的"两端都是接缝"码正好是 **1.75**，用 1.5 当左边界会把那一整类色带
	//   误送进 sprite 分支（按"米的尺寸"当像素画图钉）⇒ 路网会整片消失/糊掉
	//   （2026-09-23 实测踩过）。
	// 五个区间：病害图钉 2/3/4（聚合 icon 也用它）· 巡检图钉 7/8/9 · 角标圆底 40..42
	//   · 历史圆底 12 · 数字 13..22
	//   + 路灯亮光 6（程序化光晕，不走图集）—— 中间的 5 是贴地脉冲，绝不能被吞进来。
	if ((instanceShape > SpriteMinCode && instanceShape < DiseaseSpriteMaxCode)
			|| (instanceShape > ManualSpriteMinCode && instanceShape < ManualSpriteMaxCode)
			|| (isClusterCode(instanceShape))
			|| (instanceShape > LampGlowCode - 0.1 && instanceShape < LampGlowCode + 0.1)) {
		// 几何是 ±QuadHalfExtent 的方片（躺在 XZ 平面上）⇒ 归一化成 [-1,1] 的方形坐标
		vec2 quad = vec2(position.x, position.z) / QuadHalfExtent;
		/** 本实例是不是"路灯亮灯光晕"（以锚点为中心），否则是图钉（底边贴锚点、向上长） */
		float isLampGlow = abs(instanceShape - LampGlowCode) < 0.5 ? 1.0 : 0.0;
		/** 聚合徽标/数字：**以锚点为中心**（徽标圆心 = 簇心），数字再叠像素偏移 */
		float isCluster = isClusterCode(instanceShape) ? 1.0 : 0.0;
		float centerAnchor = max(isLampGlow, isCluster);

		vec4 anchor = modelViewMatrix * vec4(instancePosition, 1.0);
		float depth = max(-anchor.z, 1.0);
		float metersPerPixel = 2.0 * uTanHalfFovY / max(uViewportSize.y, 1.0);
		vec2 sizeWorld = max(instanceScale.xy, vec2(1.0)) * metersPerPixel * depth;

		// ★聚合徽标/数字的**像素偏移**：`instanceMiter` 这两个分量对贴地图元是"斜接半转角"，
		//   对 billboard 图元（sprite/lamp）本来恒为 0、没人用 ⇒ 这里复用它当 `offsetPx(x, y)`：
		//   一个圆心徽标 + N 个数字各自带 ±几十 px 的横向偏移，就能拼出"圆底 + 精确数字"的簇标，
		//   不需要给实例缓冲加分量（stride 仍是 15）。
		vec2 offsetPx = isCluster > 0.5 ? instanceMiter : vec2(0.0);

		vec3 viewPosition = anchor.xyz + vec3(
			quad.x * sizeWorld.x * 0.5 + offsetPx.x * metersPerPixel * depth,
			// 图钉：底边贴锚点、向上铺满高度；光晕/簇标：**以锚点为中心**
			mix((quad.y * 0.5 + 0.5), quad.y * 0.5, centerAnchor) * sizeWorld.y
				+ offsetPx.y * metersPerPixel * depth,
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
		// 贴地图元的 XZ 尺寸口径 = **米**（`instanceScale.x/z`），与 sprite 的"像素"完全不同。
		// ★2026-09-24：ring（贴地脉冲）额外有一个**屏幕最小直径**下限，修"远景下脉冲与标记点脱节"
		//   （根因与效果见文件头 RingCode / RingMinScreenPx 的注释）。
		vec2 sizeMeters = vec2(instanceScale.x, instanceScale.z);

		if (abs(instanceShape - RingCode) < 0.5) {
			// 与 sprite billboard 分支**同一条口径**：世界尺寸 = 像素 × (2·tan(fovY/2)/视口高) × 视线深度。
			// 深度取**锚点**的视线深度（脉冲围着自己的锚点铺开），下限 1.0 防病态值。
			float anchorDepth = max(-(modelViewMatrix * vec4(instancePosition, 1.0)).z, 1.0);
			float metersPerPixel = 2.0 * uTanHalfFovY / max(uViewportSize.y, 1.0);

			// 米制尺寸占主导时（近景的 18 m）max 取到的是原值 ⇒ 近景观感一字不变；
			// 只有缩远了米制尺寸落到下限以下，环才被抬到"屏幕恒定 RingMinScreenPx"。
			sizeMeters = max(abs(sizeMeters), vec2(RingMinScreenPx * metersPerPixel * anchorDepth));
		}

		vec2 halfSize = max(abs(sizeMeters), vec2(0.001)) * 0.5;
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
			position.x * sizeMeters.x * factor.x,
			position.y * instanceScale.y,
			position.z * sizeMeters.y * factor.y
		);

		// ★ vHalfSize 与 vLocalMeters 必须基于**同一个** sizeMeters：片元里的 ring 分支用
		//   `length(vLocalMeters) / min(vHalfSize)` 算归一化半径 ⇒ 抬起 sizeMeters 就等于把
		//   整圈涟漪等比放大，无需改 overlay.frag。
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
