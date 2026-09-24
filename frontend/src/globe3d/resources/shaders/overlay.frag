#include <versionPrecision>

// ★2026-09-22：图元的"圆润形状 + 脉冲动效"全部在这里做。
//   · 圆点 / 圆角色带的形状用 SDF 解析式画出来（不是矩形贴图），边缘 1px 抗锯齿；
//   · 尺寸语义不变：圆点直径 = sizeX，色带宽 = sizeZ、长 = sizeX（圆头包含在 sizeX 内）；
//   · 接缝端（同一条路上相邻段的拼接处）用**方端硬切**，与邻段的硬边互补 ⇒
//     既不会出现缝隙，也不会因重叠叠出暗线（接缝判定见 OverlayLayer.resolveBandEnds）；
//   · emphasis 实例（全场景 1~2 个）由 uTime 驱动脉冲光环，其余实例完全静止、不额外耗时；
//   · 全部是每实例常量级的 ALU 运算：无纹理采样、无循环、无 dependent texture read。

in vec4 vColor;
in vec2 vHalfSize;
in vec2 vLocalMeters;
in vec3 vUnitPosition;
in float vShape;
in float vEmphasis;
in vec2 vMiter;
/** ★2026-09-23：图片标记在本格图集里的归一化 UV（只有 sprite 分支会用到） */
in vec2 vSpriteUv;
/** ★2026-09-22：本片元的视线深度（米，正数），由 overlay.vert 写入 */
in float vViewDepth;

out vec4 FragColor;

/** ★2026-09-22 新增：时间（秒）。由 OverlayPass 每帧写入 performance.now() * 0.001 */
uniform float uTime;

/* ── ★2026-09-22 深度遮挡（"路网/病害点不能盖住 3D 设施模型"）────────────────────
 * 叠加层在 ScreenPass 里是最后一个合成的（在 TAA/DoF/Bloom 之后），所以默认会盖住一切 ——
 * 包括 3D 设施模型（路灯 / 信号灯 / 机柜）。这里用 GBuffer 的深度附件做**真实遮挡**。
 *
 * ★★ 2026-09-23 修正（用户反馈："3D 设施跟路网/病害层重叠会抖动，边缘发毛"）：
 *
 *   ① 判据改成「场景比**叠加层脚下那块地面**近 bias 米」（不再用"比叠加层本身近"）。
 *      叠加层是**抬离地面**的（`uOverlayLiftM` = 0.4 m），在视线深度上天生比脚下地面近
 *      `lift × uLiftDepthScale`（pitch 45° ≈ 0.28 m）。旧写法把这部分"抬升富余"误当成遮挡
 *      证据 ⇒ 有效容差被吃掉大半，贴地色带/圆点的边缘被地形网格插值误差一点点啃成
 *      "砂砾状毛边"，镜头一动就闪。修正后抬升先折算回地面（`liftDepth`）再比较，
 *      容差完整留给地形误差 ⇒ 既不再毛边，也不需要用 1 m 的大偏置硬扛
 *      （模型因此能从更靠近**根部**的位置正常遮挡住叠加层）。
 *
 *   ② 场景深度改用**带抖动**的逆投影矩阵反投影（由 OverlayPass 传入 jittered 逆矩阵）。
 *      深度附件是 jittered 投影渲染的；用不带抖动的逆矩阵会差半个像素 ⇒ 在设施轮廓处
 *      "钉住/放开"的判定随 TAA 每帧的抖动相位翻转 = 轮廓边上 1 px 抖动。改成 jittered 后
 *      同一像素取到的就是同一根光线的深度，判定逐帧稳定。
 *
 *   ③ 临界区加一段很窄的**软过渡**（`uDepthFadeM`）：差距落在 [bias, bias+fade] 时按覆盖率
 *      淡出，而不是二值地"开/关" ⇒ 残余的临界抖动表现为极小的透明度变化，不再闪。
 *
 * DEPTH_OCCLUSION 由 OverlayPass 按"本帧有没有 GBuffer 深度可用"设置：
 * 2D（Slippy）模式下 GBuffer 链整段被裁掉 ⇒ 定义关闭 ⇒ 退回"永远在最上层"的老行为
 * （那时本来也没有 3D 模型需要遮挡）。关闭时 tDepth 不会被采样（避免采样未绑定纹理）。
 */
uniform sampler2D tDepth;
uniform mat4 uProjectionInverse;
uniform vec2 uViewportSize;
/** 运行时开关（1 = 开）。给验证/调试用：同一帧画面可对比开与关 */
uniform float uDepthEnabled;
/** 遮挡判据的绝对偏置（米）：只吸收地形误差，**不再用来吸收叠加层自身的抬升** */
uniform float uDepthBiasM;
/** 与视线深度成正比的偏置系数 */
uniform float uDepthBiasRel;
/** 叠加层抬离地面的高度（米）：把"抬升富余"折算回地面用，见上方 ① */
uniform float uOverlayLiftM;
/** 抬升 → 视线深度的换算系数 = -forward.y（pitch 45° ⇒ 0.707，正俯视 ⇒ 1） */
uniform float uLiftDepthScale;
/** 临界区软过渡宽度（米），见上方 ③ */
uniform float uDepthFadeM;

/* ── ★2026-09-23 图片标记（sprite）─────────────────────────────────────────────
 * `tSprite` = 3 格横排图集（轻 / 中 / 重），由 OverlayPass 在启动时从
 * `/markers/disease_markers.png` 载入；`uSpriteReady` 在图片到位前是 0（那种帧直接不画，
 * 避免用一个空的 sampler 画出黑块）。图片自带颜色 ⇒ 这里的 `vColor.rgb` 只当占位，
 * **只有 alpha 参与合成**（业务侧固定 1，选中态靠下面的光环 + 提亮表达）。
 */
uniform sampler2D tSprite;
uniform float uSpriteReady;
/* ⚠️ sprite 的深度遮挡也要折算抬升，用的是上面那几个 uniform（uOverlayLiftM / uLiftDepthScale）
   —— 它们在本文件里**只声明一次**（GLSL 重复声明会直接报 redefinition），
   同时也在 overlay.vert 里声明过一次（顶点着色器要用它给 sprite 定深度）。 */

#include <reconstructPositionFromDepth>

/** 脉冲周期（秒）：1.8s 的"呼吸"节奏，落在 1.6~2.4s 的克制区间内 */
const float PulsePeriod = 1.8;
const float Pi = 3.14159265;
/** 圆点轮廓提亮强度（改造前是 0.75 的方块轮廓提亮，改成沿真实圆形轮廓后收敛到 0.5） */
const float DotRimStrength = 0.50;
/** 色带轮廓提亮强度 */
const float BandRimStrength = 0.40;

/* ── ★2026-09-23 图片标记（sprite）：图集 + 选中光环的几何常量 ──────────────────
 * 图集 3 格横排（轻 / 中 / 重），每格是**正方形**，格内圆环的圆心与半径已由
 * `local/脚本/research/build_disease_markers.py` 归一化到固定位置：
 *   · 环心（格内 UV，v 从上往下）= (0.5, 58/144 ≈ 0.403)
 *   · 环半径（UV）                 = 51.75/144 ≈ 0.359
 * 改图集/改比例 → 这三个常量必须一起改（脚本里有同名说明）。
 */
const float SpriteBase = 2.0;
const float SpriteCells = 3.0;
/**
 * sprite 形状码的上界 = `SpriteBase + (格子数 - 1) + 0.1` = **4.1**（与 overlay.vert 的
 * `SpriteMaxCode` 同值）。
 *
 * ⚠️⚠️ 2026-09-24 修：这里原来写的是 `SpriteBase + SpriteCells + 0.1` = **5.1** —— 多算了 1，
 *   而 `GroundRing` 的码正好是 **5**，于是"贴地圆形脉冲"会被 sprite 分支抢先接住：
 *   按 `floor(5 - 2 + 0.5) = 3` 夹到最后一格去读图集，成为一个 18×(sizeY=0→1) 像素的
 *   细条 —— **实际等于看不见**（选中病害脚下的地面脉冲一直是失效的）。
 *   现在区间与顶点着色器严格一致：**2/3/4 = 图集三格**，5 = 地面脉冲，6 = 路灯亮灯光晕。
 */
const float SpriteMaxCode = SpriteBase + (SpriteCells - 1.0) + 0.1;
const vec2 SpriteBadgeCenter = vec2(0.5, 0.403);
const float SpriteBadgeRadius = 0.359;

/* ── ★2026-09-23 贴地圆形脉冲（选中病害脚下的"雷达涟漪"）──────────────────────
 * 形状码 `OverlayShapeCode.GroundRing = 5`：贴地平铺的圆盘，片元里画 3 圈从圆心向外扩张、
 * 越往外越细、首尾淡出的同心环 —— 比"整块要素放大"克制得多，也更像专业 GIS 的选中反馈。
 * 与 sprite 的区别：sprite 是站起来的图钉（billboard），本图元**完全贴合地面**。
 */
const float RingPeriod = 2.4;      // 一圈的周期（秒）：慢一点更"高级"
const float RingCount = 3.0;       // 同时在跑的同心环数量

/**
 * 方端沿角平分线切开。
 * phi 是半转角（弧度，右转为正）；atEnd = 1 切终点，0 切起点。
 * 返回 1 = 保留。终点含分界线，起点去掉分界线，两段不会叠在同一像素上。
 */
float miterKeep(vec2 m, float halfX, float phi, float atEnd) {
	float x = atEnd > 0.5 ? m.x : -m.x;
	float relX = x - halfX;
	float s = sin(phi);
	float c = cos(phi);
	float crossValue = s * m.y + c * relX;

	return atEnd > 0.5 ? step(crossValue, 0.0) : step(crossValue, -0.0001);
}

void main() {
	// ── 深度遮挡（最便宜的一步，先做早退）：被 3D 几何挡住的片元直接丢弃 ──
	// 于是"路网最下面 / 病害点在路网上面 / 其余（3D 模型）最上面"这条层级由真实遮挡关系保证：
	// 模型是立在地面上的实心几何，任何落在它轮廓内的色带/圆点像素都会被这里丢掉。
	// `occFactor` = 可见度（1 = 完全可见；临界区里按覆盖率淡出，见文件头 ③），到最后乘进 alpha。
	float occFactor = 1.0;

	#if DEPTH_OCCLUSION == 1
	if (uDepthEnabled > 0.5) {
		vec2 uv = gl_FragCoord.xy / max(uViewportSize, vec2(1.0));
		float sceneDepth = -reconstructPositionFromDepth(uv, texture(tDepth, uv).r, uProjectionInverse).z;
		// 叠加层抬离地面 uOverlayLiftM ⇒ 它比"脚下那块地面"的视线深度近这么多（见文件头 ①）
		float liftDepth = uOverlayLiftM * uLiftDepthScale;
		float bias = uDepthBiasM + uDepthBiasRel * vViewDepth;
		float gap = (vViewDepth + liftDepth) - sceneDepth;   // >0：有东西比"地面"更近

		// sceneDepth <= 0 说明深度附件里是天空/未写入（NaN 时比较为 false）⇒ 不遮挡
		if (sceneDepth > 0.0 && gap > bias + uDepthFadeM) {
			discard;
		}

		if (sceneDepth > 0.0 && gap > bias) {
			occFactor = 1.0 - smoothstep(bias, bias + max(uDepthFadeM, 1e-4), gap);
		}
	}
	#endif

	// ── ★2026-09-23：图片标记（sprite）—— 独立分支：取图集、按 alpha 合成、选中态画光环 ──
	// 形状码 2/3/4 = SpriteBase + 格号；尺寸语义（像素）与位置锚点见 overlay.vert。
	// ⚠️ 左边界必须是 1.9：色带的"两端接缝"码是 1.75，写成 1.5 会把那一类色带当 sprite 画
	//   （路网会整片消失/糊掉，2026-09-23 实测踩过）。
	if (vShape > 1.9 && vShape < SpriteMaxCode) {
		if (uSpriteReady < 0.5) {
			discard;
		}

		float cell = clamp(floor(vShape - SpriteBase + 0.5), 0.0, SpriteCells - 1.0);
		vec2 cellUv = clamp(vSpriteUv, 0.0, 1.0);
		vec4 sprite = texture(tSprite, vec2((cell + cellUv.x) / SpriteCells, cellUv.y));

		float alpha = sprite.a * vColor.a * occFactor;
		vec3 color = sprite.rgb;

		if (vEmphasis > 0.5) {
			// 选中/该闪：沿**圆环**画一圈向外扩张并淡出的光环（几何口径见文件头的 SpriteBadge* 常量）
			float phase = fract(uTime / PulsePeriod);
			float grow = 1.0 - (1.0 - phase) * (1.0 - phase);
			float fade = sin(phase * Pi);
			vec2 p = (cellUv - SpriteBadgeCenter) / SpriteBadgeRadius;
			float radial = length(p);
			float ringRadius = mix(1.0, 1.55, grow);
			float ringWidth = mix(0.18, 0.06, phase);
			float halo = (1.0 - smoothstep(0.0, max(ringWidth, 1e-4), abs(radial - ringRadius))) * fade;
			float breathe = 0.06 * sin(phase * 2.0 * Pi);

			color *= 1.22 * (1.0 + breathe);
			alpha = clamp(alpha * (1.0 + breathe * 0.4) + halo * 0.60 * clamp(vColor.a, 0.0, 1.0), 0.0, 1.0);
			color = mix(color, vec3(1.0), halo * 0.45);
		}

		FragColor = vec4(color * alpha, alpha);

		return;
	}

	// ── ★2026-09-24：**路灯亮灯光晕**（程序化 billboard，不读图集）──────────────────
	// 形状码 6 = OverlayShapeCode.LampGlow；面片由 overlay.vert **以锚点为中心**铺开
	// （屏幕恒定像素），锚点高度 = 灯泡离地高度（业务用 lift 给）。
	// 这里按"到面片中心的归一化距离"画暖色柔光：亮核 + 平滑衰减的光晕。
	// `vColor.rgb` = 灯光颜色、`vColor.a` = 亮度（白天业务不推这类要素 ⇒ 白天根本不画）。
	if (vShape > 5.9 && vShape < 6.1) {
		vec2 p = vSpriteUv * 2.0 - 1.0;
		float r = length(p);

		if (r > 1.0) {
			discard;
		}

		float core = 1.0 - smoothstep(0.0, 0.20, r);            // 灯芯（很小、很亮）
		float halo = (1.0 - r) * (1.0 - r);                     // 柔光（平方衰减，边缘无硬边）
		float alpha = clamp(vColor.a * (core * 0.95 + halo * 0.70), 0.0, 1.0) * occFactor;
		vec3 color = mix(vColor.rgb, vec3(1.0), core * 0.60);   // 灯芯偏白，外围保留灯色

		FragColor = vec4(color * alpha, alpha);

		return;
	}

	// ── ★2026-09-23：**贴地圆形脉冲**（选中病害脚下的"雷达涟漪"）────────────────
	// 形状码 5 = OverlayShapeCode.GroundRing。与 dot 共用贴地四边形：`vHalfSize` 是要素半径、
	// `vLocalMeters` 是未旋转的本地米坐标 ⇒ 直接算归一化半径就能画同心环。
	// 3 圈错相跑：每圈从 0.12R 扩到 1.0R、越往外越细、首尾亮度为 0（循环处无跳变）。
	// ⚠️ 上界写死 5.5（不是 4.5 以上的"通吃"）：6 是路灯亮灯光晕、7+ 预留给后续形状，
	//   区间写开一点就会把别的图元按同心环画出来（这个坑上面 SpriteMaxCode 刚踩过一次）。
	if (vShape > 4.5 && vShape < 5.5) {
		float radius = max(min(vHalfSize.x, vHalfSize.y), 0.001);
		float r = length(vLocalMeters) / radius;
		float phase = fract(uTime / RingPeriod);
		float ring = 0.0;

		for (int i = 0; i < 3; i++) {
			float p = fract(phase + float(i) / RingCount);
			float ringRadius = mix(0.12, 1.0, p);
			float ringWidth = mix(0.055, 0.012, p);
			float fade = sin(p * Pi);
			ring = max(ring, (1.0 - smoothstep(0.0, max(ringWidth, 1e-4), abs(r - ringRadius))) * fade);
		}

		// 圆心一点点常亮，让"选中点位"本身有个落点感（很淡，不抢图钉）
		float core = (1.0 - smoothstep(0.0, 0.28, r)) * 0.16;
		float alpha = (ring * 0.50 + core) * vColor.a * occFactor;

		FragColor = vec4(vColor.rgb * alpha, alpha);

		return;
	}

	// ── 立体盒子（markerGroup 的历史几何，业务已不用）：保留改造前的体积边缘提亮 ──
	if (vShape < -0.5) {
		float edgeDistance = max(abs(vUnitPosition.x), max(abs(vUnitPosition.y), abs(vUnitPosition.z)));
		float edge = smoothstep(0.40, 0.5, edgeDistance);
		vec3 boxColor = vColor.rgb * (1.0 + 0.75 * edge);
		float boxAlpha = vColor.a;

		FragColor = vec4(boxColor * boxAlpha, boxAlpha);

		return;
	}

	vec2 halfSize = max(vHalfSize, vec2(0.001));
	vec2 m = vLocalMeters;
	bool isDot = vShape < 0.5;

	// d = 形状的有符号距离（米，< 0 在形状内部）
	// jointCut = 接缝端的硬切（1 = 保留，0 = 切掉；圆点恒为 1）
	float d = 1e6;
	float jointCut = 1.0;

	if (isDot) {
		// 圆盘 SDF。用椭圆通用式（sizeX == sizeZ 时就是正圆），直径严格 = sizeX
		// ⇒ 改造前 3.5m 的方点，现在还是占 3.5m 的圆点，尺寸语义不变。
		d = (length(m / halfSize) - 1.0) * min(halfSize.x, halfSize.y);
	} else {
		// 色带形状 = 「横跨整条带子的长条（两侧边）」 + 每个**圆头端**用「半空间 ∩ 长条」并上
		// 一个圆盘（圆盘的弧线就是圆头）。
		//   · 侧边用长条 SDF（|z| - halfW）：**接缝端不参与距离场** ⇒ 接缝处不会产生抗锯齿
		//     斜坡，不会与邻段叠加出暗线/亮线；
		//   · 圆头端既要"封边"（半空间约束住长条，否则长条会漏出端点）又要有圆弧（圆盘），
		//     两者取并集 = min；半空间的直边落在圆盘内部，所以不会留下直角的接缝痕迹；
		//   · 端点是否圆头由形状码决定（见 OverlayLayer 的 OverlayShapeCode）：
		//     e = (vShape - 1) * 4 ∈ {0,1,2,3}；起点圆头 = e ≤ 1，终点圆头 = e 为偶数。
		float e = (vShape - 1.0) * 4.0;
		float startRound = step(e, 1.4);
		float endRound = step(mod(e, 2.0), 0.5);
		float capRadius = min(halfSize.y, halfSize.x);

		d = abs(m.y) - halfSize.y;

		if (startRound > 0.5) {
			float capCenterMinus = -(halfSize.x - capRadius);
			d = min(max(d, capCenterMinus - m.x), length(vec2(m.x - capCenterMinus, m.y)) - capRadius);
		}

		if (endRound > 0.5) {
			float capCenterPlus = halfSize.x - capRadius;
			d = min(max(d, m.x - capCenterPlus), length(vec2(m.x - capCenterPlus, m.y)) - capRadius);
		}

		// 方端：沿角平分线硬切（phi = 0 时就是与走向垂直的矩形）。
		// 终点含边界、起点不含边界，交界像素只属于上一段，不会叠出一条更深的缝。
		float keepStart = startRound > 0.5 ? 1.0 : miterKeep(m, halfSize.x, vMiter.x, 0.0);
		float keepEnd = endRound > 0.5 ? 1.0 : miterKeep(m, halfSize.x, vMiter.y, 1.0);
		jointCut = keepStart * keepEnd;
	}

	// 1px 抗锯齿：d 的单位就是米，fwidth(d) 就是"一个像素对应多少米"
	float aa = max(fwidth(d), 1e-6);
	float coverage = (1.0 - smoothstep(-aa * 0.5, aa * 0.5, d)) * jointCut;
	// 深度遮挡的可见度（临界区软过渡；没有遮挡时恒为 1，见 main 开头）
	coverage *= occFactor;

	// 轮廓提亮：沿**真实形状轮廓**（改造前沿 max(|x|,|y|,|z|)，圆点会亮出一个方块轮廓）
	float rimWidth = isDot ? min(halfSize.x, halfSize.y) * 0.18 : halfSize.y * 0.20;
	float rim = 1.0 - smoothstep(0.0, max(rimWidth, 1e-4), -d);
	vec3 color = vColor.rgb * (1.0 + (isDot ? DotRimStrength : BandRimStrength) * rim);

	float alpha = vColor.a * coverage;

	// 色带横向轻微柔化：外缘 α 略降，看起来像"描出来的路"而不是一块贴纸（中心保持原 α）
	if (!isDot) {
		alpha *= mix(1.0, 0.78, smoothstep(0.70, 1.0, abs(m.y) / halfSize.y));
	}

	// ── 脉冲动效：只有 emphasis 实例进入这个分支，其余实例一行都不执行 ──
	if (vEmphasis > 0.5) {
		float phase = fract(uTime / PulsePeriod);
		float grow = 1.0 - (1.0 - phase) * (1.0 - phase);   // ease-out：先快后慢
		float fade = sin(phase * Pi);                        // 首尾都为 0 ⇒ 循环处无跳变、不闪烁
		float halo = 0.0;

		if (isDot) {
			// 圆点：一圈从点边缘向外扩张并淡出的光环。
			// ringOffset 是相对**点边缘**的外扩距离（0 → r0），于是光环中心线的半径从 r0
			// 长到 2r0（= 2 倍半径），环越来越细；最大范围 2r0 + ringWidth ≈ 2.1r0，
			// 正好落在 emphasis 实例的几何余量（2.8r0）之内。
			float r0 = min(halfSize.x, halfSize.y);
			float ringOffset = mix(0.0, 1.0, grow) * r0;
			float ringWidth = mix(0.30, 0.12, phase) * r0;
			halo = (1.0 - smoothstep(0.0, max(ringWidth, 1e-4), abs(d - ringOffset))) * fade;
		} else {
			// ★2026-09-23 收敛（用户反馈"太显眼，要高级一点"）：选中色带改成**贴身细描边**——
			//   · 外扩幅度 1.60 → **0.42** 倍半宽：不再甩出一大圈，只在色带轮廓外侧轻轻扩一点；
			//   · 环宽度 0.55/0.95 → **0.30/0.13** 倍半宽：越走越细，像描边而不是"发光管"；
			//   · 亮度/提白与 α 系数一起下调（见下面 haloAlpha / color 的 0.30 / 0.20），
			//     整体从"高亮脉冲"变成"克制的呼吸描边"。
			float offset = mix(0.06, 0.42, grow) * halfSize.y;
			float haloWidth = mix(0.30, 0.13, phase) * halfSize.y;
			halo = (1.0 - smoothstep(0.0, max(haloWidth, 1e-4), abs(d - offset))) * fade;
		}

		// 呼吸：主体亮度/不透明度极小幅度起伏（±6%），克制、不闪烁
		float breathe = 0.06 * sin(phase * 2.0 * Pi);
		color *= 1.0 + breathe;
		// 光环强度跟着要素自身的不透明度走（低透明要素不会突然跳出一个亮圈）
		// ★2026-09-23 收敛：0.55 → **0.30**，并且提白 0.35×0.8 → **0.20×0.6**
		//   （只看得出"轮廓在轻轻呼吸"，不会抢走色带本身的颜色）。
		float haloAlpha = halo * 0.30 * clamp(vColor.a, 0.0, 1.0);
		alpha = clamp(alpha * (1.0 + breathe * 0.5) + haloAlpha, 0.0, 1.0);
		color = mix(color, mix(color, vec3(1.0), 0.20), halo * 0.6);
	}

	// 预乘 alpha 输出：配合 blend(color: One/OneMinusSrcAlpha, alpha: One/OneMinusSrcAlpha)，
	// 多次叠加（重叠的病害点/路段）也能得到物理正确的合成结果。
	FragColor = vec4(color * alpha, alpha);
}
