#include <versionPrecision>

// ★2026-09-22：图元的"圆润形状 + 脉冲动效"全部在这里做。
//   · 圆点 / 圆角色带的形状用 SDF 解析式画出来（不是矩形贴图），边缘 1px 抗锯齿；
//   · 尺寸语义不变：圆点直径 = sizeX，色带宽 = sizeZ、长 = sizeX（圆头包含在 sizeX 内）；
//   · 接缝端（同一条路上相邻段的拼接处）用**方端硬切**，与邻段的硬边互补 ⇒
//     既不会出现缝隙，也不会因重叠叠出暗线（接缝判定见 OverlayLayer.resolveBandEnds）；
//   · emphasis 实例（全场景 1~2 个）由 uTime 驱动动效，其余实例完全静止、不额外耗时：
//     圆点 = 从点边缘外扩的光环；**色带 = 沿色带自身边框（含圆头 / 斜接端）向外扩散的细涟漪**
//     （★2026-09-24 重做，参数与口径见下面 `BandRipplePeriod` 那一段）；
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
 * **只有 alpha 参与合成**。
 * ★2026-09-24：图钉**不再有选中动画**（原来那圈光环已删，见下面 sprite 分支的注释）——
 *   病害点的选中反馈只剩贴地脉冲那一个，所以这里连 `vColor.rgb` 的提亮也不做了。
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

/* ── ★2026-09-24 选中色带的动效重做：**贴着色带边框向外扩散的细涟漪** ────────────────
 * 用户口径原话：「可以直接以**路网的边框**然后**向外扩散脉冲**的效果，**不需要太夸张**」。
 *
 * 与被替换掉的旧实现（`offset = mix(0.06, 0.42, grow) * halfSize.y` 的"沿带宽方向把整条
 * 带子外扩 + 主体整体提亮"）的三点区别：
 *   ① 基准从"色带宽度方向放大"改成**色带自身的闭合轮廓**（`outlineD`：圆头端 = 弧形、
 *      方端 = 斜接端面，跟着 `vMiter` 的几何走）⇒ 涟漪与路网边框同形，不是"一块放大的面"；
 *   ② 涟漪**只画在轮廓外侧**（`smoothstep(-aa, 0, outlineD)`）⇒ 色带本体一个像素都不变白，
 *      选中段的静态外观（业务侧给的 α=1 + 提亮）保持不动；
 *   ③ 是"细线"不是"光管"：线宽 0.95 → 0.55 m（且不小于 1 px），2 圈错相，峰值 α 0.50。
 *
 * 参数取值（带宽现为统一 10 m ⇒ 半宽 5 m，故线宽 ≈ 带宽的 5.5%~9.5%，落在"克制"区间）：
 *   · 圈数 2（`BandRippleLoops`）、周期 2.1 s（用户要求的 1.8~2.4 s 内）；
 *   · 单圈从边框向外扩 2.2 m（"扩几米"），外扩时线宽同步收细；
 *   · 颜色只把**该段档位本色**往白提 0.22，不引入新色系、不加饱和度。
 */
const float BandRipplePeriod = 2.1;
/** 同时在跑的圈数（也用作错相步长 1/圈数） */
const int BandRippleLoops = 2;
/** 单圈从边框向外扩的距离（米） */
const float BandRippleReachM = 2.2;
/** 刚离开边框时的线宽（米） */
const float BandRippleWidthM = 0.95;
/** 扩到最远时的线宽（米）：越往外越细 */
const float BandRippleTailM = 0.55;
/** 涟漪峰值 α（还要乘要素自身的 α） */
const float BandRipplePeakAlpha = 0.50;
/**
 * 与 `overlay.vert` 的 `PulseMargin` **同值**：emphasis 实例在**半宽方向**上多出来的几何余量
 * （几何 = 要素的 1.8 倍半宽）。外扩距离按它封顶，保证涟漪画不满时会被几何四边形切掉 ——
 * ⚠️ 改 vert 里那个常量时必须一起改这里（两处漂移 ⇒ 涟漪要么被切、要么白留一大圈 overdraw）。
 */
const float EmphMarginHalfWidths = 1.80;

/* ── ★2026-09-24 图片标记（sprite）：图集几何常量 ───────────────────────────────
 * 图集 **20 格横排**（每格 144×144），格序：
 *   0/1/2   AI 病害 轻 / 中 / 重（青 / 橙 / 红）的图钉
 *   3/4/5   人工巡检病害 轻 / 中 / 重（用户新给的扁平图标）
 *   6       历史圆底（深蓝圆 + 白描边）—— ★2026-09-25 起业务不再推，见下面的说明
 *   7..16   数字 0..9（白色）
 *   17/18/19 ★2026-09-25：**数字角标的圆底，按严重度取自病害图钉的"头"**
 *            （深色圆盘 + 同色外圈 + 细白描边，与病害图钉逐像素同一套样式）
 * 生成脚本：`local/脚本/research/merge_markers_atlas.py`（格 0..16）+
 *   `local/脚本/research/add_cluster_badge_cells.py`（格 17..19）；格子 UV 原点在左上、v 向下。
 *
 * 形状码与格的对应（**分段映射，不是一条线性式子** —— 这是扩图集时最容易踩的坑）：
 *   病害码 2/3/4     → 格 0/1/2   （`SpriteBase`）
 *   巡检码 7/8/9     → 格 3/4/5   （`ManualSpriteBase`）
 *   历史圆底码 12    → 格 6       （业务已不用，保留映射免得旧数据画错格）
 *   数字码 13..22    → 格 7..16
 *   角标圆底码 40..42 → 格 17..19 （`ClusterBadgeBase` + 严重度序号）
 * ★2026-09-25：**聚合 icon 就是病害/巡检图钉本身**（用户：「就用我已经有的病害 icon 当聚合
 *   样式」）⇒ 它走 2/3/4 或 7/8/9，没有新增格位；只有"数字角标的圆底"新增了 3 个格。
 * 各区间**互不相邻**：5 = 贴地脉冲、6 = 路灯亮光夹在中间，区间不能合并写。
 *
 * ⚠️ 环心/半径常量（`SpriteBadgeCenter` / `SpriteBadgeRadius`）当前没有分支使用：
 *   它们原本只服务于"图钉上的选中光环"，那个光环已按用户要求删除（选中只看贴地脉冲）。
 *   保留是为了记录图集里环的几何，改图集时要一起核对。
 */
const float SpriteBase = 2.0;             // 病害码基（2/3/4）
const float SpriteCells = 20.0;           // 图集总格数（UV 分母，必须与 PNG 实际格数一致）
/** 病害 sprite 码上界 = 2 + (3-1) + 0.1 = **4.1**（与 overlay.vert 同值） */
const float DiseaseSpriteMaxCode = 4.1;
/** 人工巡检 sprite 码基与上界：7/8/9 → 格 3/4/5 */
const float ManualSpriteBase = 7.0;
const float ManualSpriteMaxCode = 9.1;
/** 历史圆底码 12 → 格 6；数字码 13+digit → 格 7+digit */
const float ClusterBadgeCode = 12.0;
const float ClusterDigitBase = 13.0;
const float ClusterDigitMaxCode = 22.1;
/** ★2026-09-25：**带样式的角标圆底** 码 40+序号 → 格 17+序号（0/1/2 = 轻/中/重） */
const float ClusterBadgeBase = 40.0;
const float ClusterBadgeMinCode = 39.5;
const float ClusterBadgeMaxCode = 42.5;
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

	// ── ★2026-09-23：图片标记（sprite）—— 独立分支：取图集、按 alpha 合成 ──────────
	// 形状码 2/3/4 = SpriteBase + 格号；尺寸语义（像素）与位置锚点见 overlay.vert。
	// ⚠️ 左边界必须是 1.9：色带的"两端接缝"码是 1.75，写成 1.5 会把那一类色带当 sprite 画
	//   （路网会整片消失/糊掉，2026-09-23 实测踩过）。
	// ★2026-09-24（用户：「一个标记点的选中效果不需要两个，只需要贴近地面的那个」）：
	//   **删掉了原来"沿图钉圆环画一圈扩张光环 + 呼吸"的选中动画** —— 命中 `emphasis` 的病害点
	//   以前同时有"图钉上的青色光环"和"脚下贴地的绿色同心圆脉冲"两套动效，图上看着是两个效果。
	//   现在病害点的选中反馈**只保留贴地脉冲**（形状码 5 = GroundRing，见下面那个分支；
	//   业务侧只在"该闪的那一个"上推 `pulse:<risk_id>`）。图钉本身与未选中时长得一样。
	//   ⚠️ 路网色带 / 设施点 / 巡检点仍走各自的 `emphasis` 分支（本分支的删除不影响它们）。
	// ★2026-09-24：**四个互不相邻的区间**（图钉/巡检/聚合徽标/聚合数字）——
	//   中间的 5（贴地脉冲）、6（路灯亮光）不能被吞进来，所以只能分开写，不能写成一个大区间。
	if ((vShape > 1.9 && vShape < DiseaseSpriteMaxCode)
			|| (vShape > ManualSpriteBase - 0.1 && vShape < ManualSpriteMaxCode)
			|| (vShape > ClusterBadgeCode - 0.1 && vShape < ClusterBadgeCode + 0.1)
			|| (vShape > ClusterDigitBase - 0.1 && vShape < ClusterDigitMaxCode)
			|| (vShape > ClusterBadgeMinCode && vShape < ClusterBadgeMaxCode)) {
		if (uSpriteReady < 0.5) {
			discard;
		}

		// **分段映射**：病害 2/3/4 → 格 0/1/2；巡检 7/8/9 → 格 3/4/5；历史圆底 12 → 格 6；
		// 数字 13+digit → 格 7+digit；带样式的角标圆底 40+序号 → 格 17+序号。
		// ⚠️ 绝对不要写成 `floor(vShape - SpriteBase + 0.5)`（那是"一条线性式子"的老写法）：
		//   多段图集下它会把巡检码映到格 5/6/7、把数字码映到格 11/12…，全画错格。
		float cell;
		if (vShape < 5.0) {
			cell = vShape - SpriteBase;                                  // 2/3/4 → 0/1/2
		} else if (vShape < 10.0) {
			cell = (vShape - ManualSpriteBase) + 3.0;                    // 7/8/9 → 3/4/5
		} else if (vShape < 12.5) {
			cell = 6.0;                                                  // 历史圆底 → 6
		} else if (vShape < 25.0) {
			cell = (vShape - ClusterDigitBase) + 7.0;                    // 13+digit → 7+digit
		} else {
			cell = (vShape - ClusterBadgeBase) + 17.0;                   // 40/41/42 → 17/18/19
		}

		cell = clamp(cell, 0.0, SpriteCells - 1.0);

		vec2 cellUv = clamp(vSpriteUv, 0.0, 1.0);
		vec4 sprite = texture(tSprite, vec2((cell + cellUv.x) / SpriteCells, cellUv.y));

		float alpha = sprite.a * vColor.a * occFactor;
		// ★2026-09-25：图集颜色**按 vColor 着色**（相乘）。
		//   图钉 / 角标圆底的图片自带颜色，业务侧一律传白色 ⇒ 相乘是恒等变换，一点没改；
		//   聚合数字用的是图集里的**白色**字形，靠这里上墨色：
		//   浅色圆底（青/橙）传深墨、深色圆底（红）传白墨，保证数字在任何底色上都读得清
		//   （见 useQatarLayers 的 CLUSTER_DIGIT_INK / clusterDigitInkOf）。
		vec3 color = sprite.rgb * vColor.rgb;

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
	// outlineD = **闭合轮廓**的有符号距离（米，> 0 在轮廓外侧、0 正好在边框上）。
	// 只有色带会填它，且**只服务于选中色带的涟漪** —— 见下面色带 SDF 之后的注释
	// （`d` 刻意不含端面，不能拿来当"边框"用）。非色带的 emphasis 实例永远是 1e6（无涟漪）。
	float outlineD = 1e6;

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

		// ★2026-09-24：**闭合轮廓**的 SDF（只给选中色带的涟漪当基准，不影响上面那个 `d`）。
		//   为什么不能用 `d`：`d` 的侧边是最长条 SDF、**端面不参与**（那是故意的，见上方注释：
		//   端面进距离场会在接缝处叠出抗锯齿暗线）。但"以路网边框为基准向外扩散"要求涟漪
		//   在端头也能收口 —— 拿 `d` 当基准的话，涟漪会顺着两条侧边一直画到几何四边形边缘，
		//   冲出路段端头很远（几何在 x 方向留了 1.8 倍半长）。
		//   所以这里另算一条：侧边 + 端面（圆头端 = 并上圆盘；方端/斜接端 = 与端面半空间求交，
		//   端面法线取 `vMiter` 的同一个角度 ⇒ **斜接端跟着几何走**，转角处涟漪也贴着切口）。
		//   正负号约定：> 0 在轮廓外、0 在边框上（下面涟漪用 `max(outlineD, 0)`）。
		outlineD = abs(m.y) - halfSize.y;

		if (startRound > 0.5) {
			float capCenterMinus = -(halfSize.x - capRadius);
			outlineD = min(outlineD, length(vec2(m.x - capCenterMinus, m.y)) - capRadius);
		} else {
			// 起点侧：轮廓外 = `s·y − c·(x + halfX)`（与 miterKeep 的 crossValue 同式，取反号）
			outlineD = max(outlineD, sin(vMiter.x) * m.y - cos(vMiter.x) * (m.x + halfSize.x));
		}

		if (endRound > 0.5) {
			float capCenterPlus = halfSize.x - capRadius;
			outlineD = min(outlineD, length(vec2(m.x - capCenterPlus, m.y)) - capRadius);
		} else {
			// 终点侧：轮廓外 = `s·y + c·(x − halfX)`
			outlineD = max(outlineD, sin(vMiter.y) * m.y + cos(vMiter.y) * (m.x - halfSize.x));
		}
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

		if (isDot) {
			// 圆点：一圈从点边缘向外扩张并淡出的光环（口径未动）。
			// ringOffset 是相对**点边缘**的外扩距离（0 → r0），于是光环中心线的半径从 r0
			// 长到 2r0（= 2 倍半径），环越来越细；最大范围 2r0 + ringWidth ≈ 2.1r0，
			// 正好落在 emphasis 实例的几何余量（2.8r0）之内。
			float r0 = min(halfSize.x, halfSize.y);
			float ringOffset = mix(0.0, 1.0, grow) * r0;
			float ringWidth = mix(0.30, 0.12, phase) * r0;
			float halo = (1.0 - smoothstep(0.0, max(ringWidth, 1e-4), abs(d - ringOffset))) * fade;
			// 呼吸：主体亮度/不透明度极小幅度起伏（±6%），克制、不闪烁
			float breathe = 0.06 * sin(phase * 2.0 * Pi);

			color *= 1.0 + breathe;
			// 光环强度跟着要素自身的不透明度走（低透明要素不会突然跳出一个亮圈）
			float haloAlpha = halo * 0.30 * clamp(vColor.a, 0.0, 1.0);

			alpha = clamp(alpha * (1.0 + breathe * 0.5) + haloAlpha, 0.0, 1.0);
			color = mix(color, mix(color, vec3(1.0), 0.20), halo * 0.6);
		} else {
			// ★2026-09-24 选中色带：**贴着色带边框向外扩散的细涟漪**。
			//   旧实现（`offset = mix(0.06, 0.42, grow) * halfSize.y`：沿带宽方向把整条带子
			//   外扩 + 主体整体提亮 + 呼吸）按用户口径「不需要太夸张」整段去掉：
			//   它既不是"沿路网边框"，又会把整条带子的颜色抬起来。
			//   现在的口径（参数见文件头 BandRipplePeriod 那一段）：
			//     · 基准 = `outlineD`（闭合轮廓 SDF，含圆头弧线 / 斜接端面）⇒ 与路网边框同形；
			//     · 只在轮廓**外侧**画（`outward`），带内一个像素都不碰 ⇒ 静态高亮完全不变；
			//     · 线宽不小于 1 个像素（`aa` = fwidth(d) = 一个像素多少米）：缩远了还是细线；
			//     · 外扩距离按几何余量（`EmphMarginHalfWidths`）封顶，涟漪既画不满整块四边形，
			//       也不会被几何切掉。
			float outsideD = max(outlineD, 0.0);
			float outward = smoothstep(-aa, 0.0, outlineD);   // 轮廓外 = 1、带内 = 0（1 px 过渡）
			float reach = min(BandRippleReachM, EmphMarginHalfWidths * halfSize.y * 0.75);
			float ripplePhase = fract(uTime / BandRipplePeriod);
			float ripple = 0.0;

			for (int i = 0; i < BandRippleLoops; i++) {
				// 2 圈错相跑：每圈从边框（offset = 0）扩到 reach、越往外越细、首尾亮度为 0
				float p = fract(ripplePhase + float(i) / float(BandRippleLoops));
				float pGrow = 1.0 - (1.0 - p) * (1.0 - p);
				float offset = mix(0.0, reach, pGrow);
				float width = max(mix(BandRippleWidthM, BandRippleTailM, pGrow), aa);

				ripple = max(ripple,
					(1.0 - smoothstep(0.0, max(width, 1e-4), abs(outsideD - offset))) * sin(p * Pi));
			}

			ripple *= outward;

			float rippleAlpha = ripple * BandRipplePeakAlpha * clamp(vColor.a, 0.0, 1.0);

			alpha = clamp(alpha + rippleAlpha, 0.0, 1.0);
			// 颜色：只把该段的**档位本色**往白提一点（不做整体提亮、不引入别的色系）
			color = mix(color, mix(color, vec3(1.0), 0.22), ripple * 0.85);
		}
	}

	// 预乘 alpha 输出：配合 blend(color: One/OneMinusSrcAlpha, alpha: One/OneMinusSrcAlpha)，
	// 多次叠加（重叠的病害点/路段）也能得到物理正确的合成结果。
	FragColor = vec4(color * alpha, alpha);
}
