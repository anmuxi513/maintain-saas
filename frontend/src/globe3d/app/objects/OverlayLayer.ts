import RenderableObject3D from "~/app/objects/RenderableObject3D";
import AbstractMesh from "~/lib/renderer/abstract-renderer/AbstractMesh";
import AbstractRenderer from "~/lib/renderer/abstract-renderer/AbstractRenderer";
import AbstractAttributeBuffer from "~/lib/renderer/abstract-renderer/AbstractAttributeBuffer";
import {RendererTypes} from "~/lib/renderer/RendererTypes";
import MathUtils from "~/lib/math/MathUtils";
import Vec2 from "~/lib/math/Vec2";

/**
 * 业务叠加图层（病害点标记 + 路段热力覆盖）。
 *
 * 设计要点（spike 结论，见 local/backup/overlay-layer-spike.md）：
 * 1. **实例化**：一个 mesh 画 N 个要素。几何只有两种基础图元（盒子 / 地面四边形），
 *    要素之间的差异全部放在 per-instance 属性里（位置、尺寸、颜色、不透明度）。
 *    → 病害点数量涨到几万也只是"一个 drawElementsInstanced"，不用重建几何。
 * 2. **per-feature 颜色**：instanceColor 里带 rgba，所以每个病害点/每个路段可以有自己的
 *    颜色（热力图按路段的病害密度上色就是这个通道）。
 * 3. **增量更新**：几何/VAO/属性缓冲只在第一次渲染时创建（isMeshReady()），之后更新数据
 *    只走 attributeBuffer.setData()，不重建 mesh、不重新编译 shader。
 * 4. **半透明**：材质用预乘 alpha 混合（OverlayMaterialContainer），CPU 侧按相机距离
 *    从远到近排序（painter's algorithm），depthWrite 关闭。
 * 5. **圆润形状 + 动效**（★2026-09-22）：图元不再是硬边矩形 —— 形状由 overlay.frag 用
 *    SDF 解析式画出（圆点 / 圆角色带），边缘 1px 抗锯齿；被标记为 emphasis 的实例带
 *    时间驱动的脉冲光环。形状与动效全部在 GPU 上按**每实例常量**完成：
 *    不新增顶点、不新增 draw call、每帧不重建实例缓冲（动效只吃 uTime uniform）。
 *
 * ★ 实例缓冲分量布局见下方 OverlayInstanceComponents 的注释表（改动宽度必须同步
 *   overlay.vert / OverlayMaterialContainer / OverlayPass 四处）。
 *
 * 坐标约定与引擎一致（见 lib/math/MathUtils.degrees2meters 与
 * app/systems/SceneSystem.ts:273-275 的浮动原点：x=北向米、z=东向米、y=绝对高度）。
 */

/**
 * ★ 实例缓冲分量布局（★2026-09-22 从 11 个 float 扩到 13 个）。
 *
 * 改动这里必须同步四处（缺一处就会"数据错位 / uniform 不在 shader 里"）：
 *   ① 本文件：本常量 / packGroup / updateMesh 里的 offset
 *   ② resources/shaders/overlay.vert：in 声明 + 几何外扩逻辑
 *   ③ app/render/materials/OverlayMaterialContainer.ts：uniform 声明
 *   ④ app/render/passes/OverlayPass.ts：每帧写入 uTime
 *
 *  index  分量名               字节偏移  含义
 *  ────────────────────────────────────────────────────────────────────────────────
 *  0..2   instancePosition      0        x/y/z（相对图层原点的米；y = 地面高 + lift）
 *  3..5   instanceScale         12       sizeX/sizeY/sizeZ（米；贴地图元的 y 分量恒为 1）
 *  6..9   instanceColor         24       r/g/b/alpha（alpha 已乘业务透明度）
 *  10     instanceRotation      40       绕 Y 轴偏航角（弧度，**单分量**）
 *  11     instanceShape         44       形状码（见 OverlayShapeCode）：
 *                                          0.0  = 圆点（圆盘 SDF）
 *                                          1.00 = 色带，两端圆头（两端都是自由端）
 *                                          1.25 = 色带，起点圆头 + 终点方端
 *                                          1.50 = 色带，起点方端 + 终点圆头
 *                                          1.75 = 色带，两端方端（两端都是接缝）
 *                                          2/3/4 = ★图片标记 billboard（码 = 2 + 图集格号）
 *                                          -1.0 = 立体盒子（markerGroup 历史几何，业务已不用）
 *  12     instanceEmphasis      48       0 = 静止；1 = 脉冲强调（uTime 驱动，只影响这几个实例）
 *  13..14 instanceMiter         52       色带两端的半转角（弧度）。0 = 垂直方端；
 *                                          非 0 时片元沿角平分线切开，两侧各画一半，不重叠。
 *  ────────────────────────────────────────────────────────────────────────────────
 *  一个实例 15 个 float = 60 字节。
 */
export const OverlayInstanceComponents = 15;

/**
 * 实例缓冲 [11] 的形状码（与 overlay.frag 的解析严格对应，改一处必须改另一处）。
 *
 * 色带码 = 1 + 0.25 ×（起点是接缝） + 0.5 ×（终点是接缝）：
 *   1.00 两端圆头 / 1.25 起点圆+终点方 / 1.50 起点方+终点圆 / 1.75 两端方（接缝）
 * 片元着色器用 `e = (code - 1) * 4` 解出 0/1/2/3，再取「起点是否圆头 = e ≤ 1」、
 * 「终点是否圆头 = e 为偶数」。
 */
export const OverlayShapeCode = {
	/** 立体盒子：markerGroup 的历史几何（业务已不用），保留原来的体积边缘提亮 */
	Box: -1,
	/** 圆点：圆盘 SDF（直径严格等于 sizeX，尺寸语义不变） */
	Dot: 0,
	/** 色带基码：两端都是自由端 ⇒ 两端都画圆头 */
	BandBothFree: 1,
	/**
	 * ★2026-09-23：**图片标记**（billboard：相机朝向 + 屏幕恒定像素尺寸）。
	 * 码 = `SpriteBase + 图集格号` ⇒ 2 / 3 / 4 对应图集第 0 / 1 / 2 格
	 * （业务侧：轻 / 中 / 重病害标记）。
	 *   · 尺寸语义与贴地图元**不同**：`sizeX` = 屏显宽度（px）、`sizeY` = 屏显高度（px）；
	 *   · 锚点 = 要素所在位置（贴地点），面片从锚点**向上**长 ⇒ 图钉的尖正好落在点位上；
	 *   · 与既有码不冲突（另外只用到 -1 / 0 / 1~1.75）。
	 */
	SpriteBase: 2,
	/**
	 * ★2026-09-23：**贴地圆形脉冲**（选中病害脚下的"雷达涟漪"，完全贴合地面）。
	 * 贴地四边形 + 片元里画 3 圈同心扩张环，比"整块要素放大"克制得多；
	 * 与 sprite（站起来的图钉 billboard）是两种不同的选中表达，常一起用。
	 * ⚠️ 码值必须 > sprite 的上界（2 + 格子数 - 1 = 4），所以取 5。
	 *
	 * ★2026-09-24：**本形状的世界尺寸在顶点着色器里另有一个"屏幕最小直径 46 px"下限**
	 *   （`overlay.vert` 的 `RingCode` / `RingMinScreenPx`）—— 原因是同一锚点上的 sprite 是
	 *   屏显恒定尺寸、而 ring 按米算，缩到 2000 m 时 18 m 只剩十几像素、与图钉脱节
	 *   （用户报的"缩小地图展示层级就偏移了"）。所以 ring 的 `sizeX/sizeZ`（米）是
	 *   **上限口径里的米制值**，实际生效的世界尺寸 = `max(米制尺寸, 最小屏显直径对应的米数)`。
	 *   其余形状码不受影响。
	 */
	GroundRing: 5,
	/**
	 * ★2026-09-24：**路灯亮灯光晕**（程序化 billboard，不用图集）。
	 *
	 * 与 sprite 共用 billboard 几何路径（相机朝向 + 屏幕恒定像素尺寸），但两处不同：
	 *   · 面片**以锚点为中心**（sprite 是"底边贴锚点、向上长"）⇒ 光晕正好罩在灯泡上；
	 *   · 片元里**程序化**画暖色柔光（亮核 + 衰减光晕），不读图集 ⇒ 与 `uSpriteReady` 无关。
	 * 锚点高度由业务用 `lift` 给（= 灯泡离地高度），所以远近/视角变化都贴在灯头上。
	 *
	 * ⚠️ 码值 6 落在两个区间之间（sprite 2~4 / ring 5）：三个着色器区间必须一起改
	 *   （overlay.vert 的 `SpriteMinCode`/`SpriteMaxCode` + `LampGlowCode`、
	 *   overlay.frag 的 sprite / ring 分支边界）。
	 */
	LampGlow: 6,
	/**
	 * ★2026-09-24：**人工巡检病害标记**（用户新给的青/橙/红扁平图钉）。
	 * 与病害图钉同一套 billboard 逻辑，只是**格段不同**：码 7/8/9 → 图集格 3/4/5。
	 *   · 业务侧 shape = `'sprite-manual'`，`sprite` 传 0/1/2（轻/中/重）；
	 *   · 为什么不复用 `SpriteBase + sprite`：图集已经扩到 17 格、落格是**分段映射**
	 *     （`overlay.frag` 里按码段算格号），一条线性式子会把巡检码算到别的格上。
	 */
	ManualSpriteBase: 7,
	/**
	 * ★2026-09-24：**聚合徽标**（簇的数量圆徽标）与**聚合数字**（0~9 逐位叠加）。
	 *
	 * 为什么要有它们：病害点 + 人工巡检点缩远了会挤成一团（563 + 339 个），
	 * 聚合后每簇只画**一个圆徽标 + 若干数字位**。
	 *   · 徽标码 12 → 图集格 6（深蓝圆 + 白描边）；数字码 13+digit → 格 7+digit；
	 *   · 两者都是**以锚点为中心**的 billboard（和灯晕一样），数字再叠 `offsetX/offsetY`（像素）
	 *     横向排开 —— 像素偏移复用实例缓冲里那两个空着的斜接分量（见 overlay.vert），
	 *     所以实例 stride 仍是 15，不需要改缓冲布局。
	 */
	ClusterBadge: 12,
	ClusterDigitBase: 13,
	/**
	 * ★2026-09-25：**带样式的角标圆底** —— 码 = `ClusterBadgeBase + 严重度序号`（40/41/42）。
	 *
	 * 用户要求「数字的样式也贴合病害点的 icon 样式」⇒ 圆底不再是那个深蓝圆，而是
	 * **从病害图钉的头上裁下来的圆盘**（深色圆盘 + 同色外圈 + 细白描边），
	 * 按严重度取三格：轻（青）/ 中（橙）/ 重（红），与簇的 icon 同色系 —— 数字角标因此
	 * 与图钉看起来是"一套东西"。
	 *   · 业务侧：`shape: 'cluster-badge'` + `sprite: 0|1|2`（严重度序号）；
	 *   · 图集格：40+序号 → **格 17+序号**（见 overlay.frag 的分段落格）；
	 *   · 中心锚定 + 吃像素偏移（和数字一样，靠 `offsetX/offsetY` 摆在 icon 右上角）。
	 * ⚠️ `ClusterBadge = 12`（格 6 的深蓝圆）是**历史口径**，业务已不再推，保留映射
	 *   （旧数据不会画错格，且它记录了格 6 的用途）。
	 */
	ClusterBadgeBase: 40
} as const;

/**
 * 图片标记图集里的格子数（与 overlay.frag 的 `SpriteCells` 必须一致）。
 * 格序：0/1/2 AI 病害 · 3/4/5 人工巡检 · 6 历史圆底 · 7..16 数字 0..9 · 17/18/19 角标圆底
 * （轻/中/重，取自病害图钉的头部）—— 共 **20 格**。
 *
 * ★2026-09-25：**聚合簇的图标就是这份图集里的病害/巡检图钉**（用户：「就用我已经有的病害
 *   icon 当聚合样式」）⇒ 不新增格位、不新增形状码，簇的 icon 就是一条普通的
 *   `'sprite'` / `'sprite-manual'` 要素。
 */
export const OverlaySpriteCellCount = 20;

/**
 * ★2026-09-25：**屏显恒定像素的 billboard 类形状**（实例 [4] 分量传的是像素高度，不是世界高的倍数）。
 *
 * 打包装箱时只有这些形状需要走「像素高度」分支，其余贴地图元该分量恒为 1
 * —— 判定必须与 `overlay.vert` 的 billboard 分支接受码段严格一致。
 */
export function isBillboardShape(shape: ResolvedShape): boolean {
	return shape === 'sprite'
		|| shape === 'sprite-manual'
		|| shape === 'lamp'
		|| shape === 'cluster-badge'
		|| shape === 'cluster-digit';
}

/**
 * ★2026-09-25：**吃屏幕像素偏移的聚合形状**（数字角标圆底 / 数字位）—— 唯一会把实例
 * [13]/[14] 当「屏幕像素偏移」用的形状，其余形状这两个分量仍是色带接缝的斜接量。
 * ⚠️ 聚合簇的 icon（普通的 `'sprite'` / `'sprite-manual'`）**不在**这里：它是图钉，
 * 底边贴锚点、偏移恒为 0。
 */
export function isClusterShape(shape: ResolvedShape): boolean {
	return shape === 'cluster-badge' || shape === 'cluster-digit';
}

/**
 * 贴地图元的几何四边形相对要素尺寸的**最大放大倍数**。
 *
 * 贴地图元的尺寸由实例属性 instanceScale 给，顶点着色器按实例把这块几何收缩到
 * 「要素尺寸 + 抗锯齿/脉冲余量」：普通实例 1.6 倍、emphasis 实例 4.6 倍
 * ⇒ 几何必须做到 ≥ 4.6 倍，否则 emphasis 的脉冲光环会被几何裁掉。
 * ★ 与 overlay.vert 的 `GeometryExtent` 常量必须保持一致（着色器里无法 import）。
 */
export const OverlayGeometryExtent = 4.6;

/* ── 色带端点"接缝 / 自由端"判定用的常量（见 resolveBandEnds）────────────────── */

/**
 * 端点量化网格边长（米）：配合 3×3 邻域探测 ⇒ ±2m 内的两个端点视为同一个点。
 * 容差**故意取大**：业务给的相邻段端点虽然理论重合，但引擎侧是"中点 + 半长"重建出来的，
 * 长段（公里级）会有分米级的重建误差。容差取大的代价只是"把本该圆头的端当接缝画成方端"
 * （纯视觉、且更保守），取小的代价是接缝漏判 ⇒ 圆头在接缝收成尖角 = 肉眼可见的缺口。
 * 而道路端点之间 2m 内还另有独立端点的情形几乎不存在，所以往大取是安全方向。
 */
const JointCellSize = 2;
/** 每轴网格数（0.5m 网格 ⇒ ±1000km），用来把 (qx, qz) 打包成一个安全整数 key */
const JointCellAxisCount = 1 << 22;
/** 做接缝判定的色带数量上限：超过就直接全部按"接缝"处理（方端），不做无谓的 CPU 开销 */
const MaxJointScanBands = 8000;

export interface OverlayFeatureParams {
	/** 纬度 */
	lat: number;
	/** 经度 */
	lon: number;
	/** 本地 x 方向尺寸（米，南北向；旋转后沿 yaw 方向） */
	sizeX: number;
	/** 高度（米；地面贴图类要素填 0） */
	sizeY: number;
	/** 本地 z 方向尺寸（米，东西向；旋转后垂直于 yaw 方向） */
	sizeZ: number;
	/** 要素颜色，0~1 */
	color: [number, number, number];
	/** 要素不透明度 */
	alpha: number;
	/**
	 * 绕 Y 轴偏航角（弧度），默认 0 = 本地 +x 轴朝正北。
	 * 计算口径（引擎坐标：x=北向米、z=东向米）：`yaw = atan2(-dz, dx)`，
	 * 其中 (dx, dz) 是该要素**本地 +x 轴**要指向的方向。热力色带沿道路走向铺就靠它。
	 * 用 `null`/不传 = 0（病害点标记不需要旋转）。
	 */
	yaw?: number;
	/** 离地抬升（米），贴在路面上的热力覆盖用它避免与地形共面 */
	lift?: number;
	/** 业务主键（病害点 id / 路段 id），为将来的拾取预留 */
	featureId?: string | number;
	/**
	 * ★2026-09-22 新增：图元形状。**不传就按几何推断**（sizeX === sizeZ ⇒ 'dot'，
	 * 否则是长条 ⇒ 'band'），所以现有调用方一行不改也能拿到圆点 / 圆角带。
	 *   'dot'    圆点（圆盘 SDF，直径 = sizeX）
	 *   'band'   圆角带（胶囊：细长条两端圆头 + 侧边 1px 柔化）
	 *   'sprite' ★2026-09-23：图片标记（相机朝向 billboard + 屏幕恒定像素尺寸）。
	 *            此时 `sizeX` = 屏显宽度（px）、`sizeY` = 屏显高度（px），
	 *            锚点是要素位置本身（图钉的尖落在点位上，面片向上长）；
	 *            配 `sprite` 指定图集格号。`color` 只当 alpha 用（颜色来自图片）。
	 *   'ring'   ★2026-09-23：**贴地圆形脉冲**（选中态用）——贴地圆盘，片元里画同心扩张环。
	 *            尺寸是**米**（`sizeX` = `sizeZ` = 直径），`color` 就是环的颜色。
	 *   'lamp'   ★2026-09-24：**路灯亮灯光晕**（程序化 billboard：相机朝向 + 屏幕恒定像素、
	 *            面片以锚点为中心）。尺寸是**像素**（`sizeX` = `sizeY` = 光晕边长），
	 *            `color` = 灯光颜色、`alpha` = 亮度；`lift` = 灯泡离地高度（米）。
	 *   'sprite-manual' ★2026-09-24：**人工巡检图钉**，与 `'sprite'` 同逻辑，只是落到图集的
	 *            3/4/5 格（码 7/8/9）—— 不需要分两个 shape 的话，业务侧也可以用 `'sprite'`
	 *            之外的名字来区分"落哪一段格子"。
	 *   'cluster-badge' / 'cluster-digit' ★2026-09-24：**数字角标的圆底与数字位**，
	 *            都是"以锚点为中心"的 billboard；用 `offsetX/offsetY`（像素）摆到 icon 的右上角。
	 *            ⚠️ 簇的 **icon 不在这里** —— 它就是普通的 `'sprite'` / `'sprite-manual'`（见上两条）。
	 */
	shape?: 'dot' | 'band' | 'sprite' | 'sprite-manual' | 'ring' | 'lamp' | 'cluster-badge' | 'cluster-digit';
	/**
	 * ★2026-09-23：图片标记的图集格号，`shape` 为 `'sprite'` / `'sprite-manual'` / `'cluster-digit'`
	 * 时有意义（聚合徽标固定落格 6，不用这个字段）。越界会被夹到 `[0, OverlaySpriteCellCount - 1]`。
	 */
	sprite?: number;
	/**
	 * ★2026-09-24：**屏幕像素偏移**（只对聚合徽标/数字有意义，单位 px，**右正、上正**）。
	 * 一个圆心徽标 + N 个数字位靠它横向排开；内部复用实例缓冲里那两个空分量，不新增 stride。
	 * ⚠️ 方向口径见 `overlay.vert`：偏移加在**视图空间**的 x/y 上（+x 向右、+y 向上）。
	 */
	offsetX?: number;
	offsetY?: number;
	/**
	 * ★2026-09-22 新增：是否播放脉冲动效（默认 'none'）。'pulse' 由 uTime 驱动，
	 * 给「选中态」表达用 —— 常态只有 1~2 个实例是 'pulse'，其余实例在 GPU 上完全静止。
	 */
	emphasis?: 'none' | 'pulse';
	/**
	 * 色带端点形状。传入后不再用端点网格猜测：
	 *   'butt'  方端硬切，用于和邻段算过斜接的接缝
	 *   'round' 圆头，用于真正的路头 / 断头
	 * 不传则仍走 resolveBandEnds 的自动判定。
	 */
	capStart?: 'round' | 'butt';
	capEnd?: 'round' | 'butt';
	/**
	 * 色带两端的半转角（弧度，右转为正）。
	 * 0 = 与走向垂直的矩形端。非 0 时沿角平分线与邻段拼接，不重叠。
	 */
	miterStart?: number;
	miterEnd?: number;
	/**
	 * ★2026-09-22 新增：**绘制层级**（同一组内按它从小到大画，后画的盖住先画的）。
	 * 业务要求的层级是「路网最下面 / 病害点在路网上面 / 其余最上层」，于是：
	 *   0 = 路网色带（贴地底图）—— 色带（shape 'band'）的默认值；
	 *   1 = 病害点 —— 圆点（shape 'dot'）的默认值；
	 *   2 = 其余叠加要素（设施点 / 特殊设施 / 巡检点 / 巡游线与游标）；
	 * 3D 设施模型不在这里排队：它们是实心几何，靠 GBuffer 深度的**真实遮挡**压在最上层
	 * （见 overlay.frag 的 DEPTH_OCCLUSION）。
	 *
	 * 名字故意不叫 `tier`：业务侧 useQatarLayers 的色带要素已经用 `tier` 表达
	 * 「PCI 上色分档」（值是 'green'/'yellow'/… 字符串），同名会让两边口径打架。
	 */
	drawLayer?: number;
}

/**
 * ★2026-09-24：已解析要素的形状联合类型（业务契约 `OverlayFeatureParams.shape` 去掉可选性）。
 * 抽成别名是因为新增了巡检图钉 / 聚合徽标 / 聚合数字，再到处复制联合类型容易漏改。
 */
export type ResolvedShape =
	'dot' | 'band' | 'sprite' | 'sprite-manual' | 'ring' | 'lamp' | 'cluster-badge' | 'cluster-digit';

interface ResolvedFeature {
	/** 相对图层原点的本地坐标（米） */
	x: number;
	z: number;
	/** 地面高度（绝对高度，米），由 terrainHeightProvider 写入 */
	groundY: number;
	sizeX: number;
	sizeY: number;
	sizeZ: number;
	lift: number;
	/** 绕 Y 轴偏航角（弧度） */
	yaw: number;
	color: [number, number, number];
	alpha: number;
	featureId: string | number;
	/** ★新增：已解析的图元形状（缺省按 sizeX === sizeZ 推断） */
	shape: ResolvedShape;
	/** ★新增：是否播放脉冲动效 */
	emphasis: boolean;
	/** ★新增：绘制层级（0 = 路网色带 / 1 = 病害点 / 2 = 其余），同组内从小到大画 */
	drawLayer: number;
	/** ★新增：色带起点端是否画圆头（false = 接缝，方端硬切；由 resolveBandEnds 写入） */
	roundStart: boolean;
	/** ★新增：色带终点端是否画圆头 */
	roundEnd: boolean;
	/** 业务侧显式指定的端点形状；有值时覆盖自动判定 */
	capStart: 'round' | 'butt' | null;
	capEnd: 'round' | 'butt' | null;
	miterStart: number;
	miterEnd: number;
	/** ★2026-09-23：图片标记的图集格号（只有 shape === 'sprite' 时有意义） */
	sprite: number;
	/**
	 * ★2026-09-25：聚合簇的**屏幕像素偏移**（右正上正，只对 cluster-badge / cluster-digit 生效）。
	 * 打包时写进实例缓冲 [13]/[14]（那两个分量原本承载色带接缝斜接量，两种用途互斥）。
	 */
	offsetX: number;
	offsetY: number;
}

interface InstanceGroup {
	features: ResolvedFeature[];
	/** true = 盒子（病害点标记），false = 地面四边形（路段热力覆盖） */
	isBox: boolean;
	mesh: AbstractMesh;
	attributeBuffer: AbstractAttributeBuffer;
	instanceArray: Float32Array;
	/** 上一帧的绘制顺序，用于判断是否需要重传缓冲 */
	lastOrder: number[];
	dataDirty: boolean;
}

/* 单位盒子：24 顶点 / 36 索引，以原点为中心，边长 1（-0.5~0.5）。 */
const BoxPositions = new Float32Array([
	-0.5, -0.5, -0.5, 0.5, -0.5, -0.5, 0.5, 0.5, -0.5, -0.5, 0.5, -0.5,
	-0.5, -0.5, 0.5, 0.5, -0.5, 0.5, 0.5, 0.5, 0.5, -0.5, 0.5, 0.5,
	-0.5, -0.5, -0.5, -0.5, 0.5, -0.5, -0.5, 0.5, 0.5, -0.5, -0.5, 0.5,
	0.5, -0.5, -0.5, 0.5, 0.5, -0.5, 0.5, 0.5, 0.5, 0.5, -0.5, 0.5,
	-0.5, -0.5, -0.5, -0.5, -0.5, 0.5, 0.5, -0.5, 0.5, 0.5, -0.5, -0.5,
	-0.5, 0.5, -0.5, -0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, -0.5
]);

/**
 * 贴地图元的四边形：躺在 XZ 平面上（y=0），半边长 = OverlayGeometryExtent / 2 = 2.3。
 *
 * ★2026-09-22：不再是 ±0.5 的单位四边形。展开的理由：图元尺寸来自实例属性，顶点着色器
 * **按实例**把这块几何收缩到「要素尺寸 + 余量」（见 overlay.vert）——
 *   · 普通实例（占 99.99%）：1.6 倍要素尺寸，多出来的只有抗锯齿所需的亚像素余量；
 *   · emphasis 实例（全场景 1~2 个）：4.6 倍，给脉冲光环留整圈余量。
 * 几何做小了，这些余量就没有地方放（圆角端、1px 抗锯齿、光环都会被几何切掉）。
 * ⇒ 想改这个值，必须同步改 overlay.vert 的 `GeometryExtent`（两处必须一致）。
 */
const QuadHalfExtent = OverlayGeometryExtent * 0.5;

const QuadPositions = new Float32Array([
	-QuadHalfExtent, 0, -QuadHalfExtent, QuadHalfExtent, 0, -QuadHalfExtent, QuadHalfExtent, 0, QuadHalfExtent, -QuadHalfExtent, 0, QuadHalfExtent
]);

const createIndices = (quadCount: number): Uint32Array => {
	const indices = new Uint32Array(quadCount * 6);

	for (let i = 0; i < quadCount; i++) {
		indices[i * 6 + 0] = i * 4 + 0;
		indices[i * 6 + 1] = i * 4 + 1;
		indices[i * 6 + 2] = i * 4 + 2;
		indices[i * 6 + 3] = i * 4 + 0;
		indices[i * 6 + 4] = i * 4 + 2;
		indices[i * 6 + 5] = i * 4 + 3;
	}

	return indices;
};

const BoxIndices = createIndices(6);
const QuadIndices = createIndices(1);

export default class OverlayLayer extends RenderableObject3D {
	public mesh: AbstractMesh = null;
	/** 图层原点（世界坐标，米）：实例坐标都相对它存，避免大数值精度问题 */
	public origin: Vec2 = new Vec2();
	private markerGroup: InstanceGroup = {features: [], isBox: true, mesh: null, attributeBuffer: null, instanceArray: null, lastOrder: null, dataDirty: true};
	private ribbonGroup: InstanceGroup = {features: [], isBox: false, mesh: null, attributeBuffer: null, instanceArray: null, lastOrder: null, dataDirty: true};
	private cameraScratch: [number, number] = [0, 0];

	/** 用业务数据替换病害点标记（增量更新，不重建 mesh） */
	public setMarkers(features: OverlayFeatureParams[]): void {
		this.markerGroup.features = features.map(f => this.resolveFeature(f));
		this.markerGroup.dataDirty = true;
		this.markerGroup.lastOrder = null;
	}

	/** 用业务数据替换路段热力覆盖（增量更新，不重建 mesh） */
	public setRibbons(features: OverlayFeatureParams[]): void {
		this.ribbonGroup.features = features.map(f => this.resolveFeature(f));
		// 色带的"接缝端/自由端"必须在打包前定好（决定圆头 vs 方端硬切）
		this.resolveBandEnds(this.ribbonGroup.features);
		this.ribbonGroup.dataDirty = true;
		this.ribbonGroup.lastOrder = null;
	}

	public get markerCount(): number {
		return this.markerGroup.features.length;
	}

	public get ribbonCount(): number {
		return this.ribbonGroup.features.length;
	}

	/**
	 * ★2026-09-22：**实际绘制顺序**的压缩读数（DEV 自检用）。
	 *
	 * 实例缓冲里的次序就是绘制次序（后画的盖住先画的），而缓冲次序由 `sortForDraw` 决定。
	 * 这里把两组的 `drawLayer` 按绘制顺序压成 `[层级, 个数, 层级, 个数, …]`：
	 *   · 单调不减 ⇒ 组内层级顺序正确；
	 *   · 配合 `draw()` 的「先 ribbon（路网）后 marker（点）」⇒ 业务要求的
	 *     「路网最下面 / 病害点上面 / 其余最上层」在引擎侧成立。
	 */
	public getDrawOrderRuns(group: 'marker' | 'ribbon'): number[] {
		const instanceGroup = this.getGroup(group);
		const order = instanceGroup.lastOrder ?? instanceGroup.features.map((_, index) => index);
		const runs: number[] = [];

		for (const index of order) {
			const layer = instanceGroup.features[index]?.drawLayer ?? 0;

			if (runs.length >= 2 && runs[runs.length - 2] === layer) {
				runs[runs.length - 1] += 1;
			} else {
				runs.push(layer, 1);
			}
		}

		return runs;
	}

	private resolveFeature(feature: OverlayFeatureParams): ResolvedFeature {
		const meters = MathUtils.degrees2meters(feature.lat, feature.lon);
		// ★2026-09-22：shape 缺省**按几何推断** —— sizeX === sizeZ（方点）⇒ 圆点，
		// 否则是细长条 ⇒ 圆角带。这就是"老调用方一行不改也能正确渲染"的默认值来源。
		// ★2026-09-23：'sprite'（图片标记）与 'ring'（贴地圆形脉冲）必须由业务**显式**指定，不参与推断。
		// ★2026-09-24：'lamp'（路灯亮灯光晕）同理 —— 它是 billboard，不能按 sizeX===sizeZ 被推断成圆点。
		// 本轮新增的 'sprite-manual' / 'cluster-badge' / 'cluster-digit' 也全部必须**显式**指定。
		const pick = (value: unknown): value is ResolvedShape => typeof value === 'string'
			&& (value === 'sprite' || value === 'sprite-manual' || value === 'ring'
				|| value === 'lamp' || value === 'cluster-badge' || value === 'cluster-digit');
		const shape: ResolvedShape =
			pick(feature.shape)
				? feature.shape
				: (feature.shape ?? (feature.sizeX === feature.sizeZ ? 'dot' : 'band'));

		return {
			x: meters.x - this.origin.x,
			z: meters.y - this.origin.y,
			groundY: 0,
			sizeX: feature.sizeX,
			sizeY: feature.sizeY,
			sizeZ: feature.sizeZ,
			lift: feature.lift ?? 0,
			yaw: Number.isFinite(feature.yaw) ? feature.yaw : 0,
			color: feature.color,
			alpha: feature.alpha,
			featureId: feature.featureId ?? null,
			shape,
			emphasis: feature.emphasis === 'pulse',
			// ★2026-09-22：绘制层级 —— 缺省按形状推断（色带 = 0 路网、圆点 = 1 病害点），
			// 业务要"其余要素在最上层"时显式传 2（设施点 / 特殊设施 / 巡检点 / 巡游线）。
			// ★2026-09-24：'lamp'（灯晕）与聚合数字角标缺省即 2 —— 灯光与簇标压在路网、病害点之上
			//   ★2026-09-25：数字角标与数字由业务显式给 3/4（要压在 icon 之上），这里只是缺省值。
			drawLayer: Number.isFinite(feature.drawLayer)
				? feature.drawLayer
				: (shape === 'band' ? 0
					: (shape === 'lamp' || shape === 'cluster-badge' || shape === 'cluster-digit' ? 2 : 1)),
			// 默认两端都是接缝（方端硬切）= 与改造前完全一致的观感，是**安全侧默认值**
			roundStart: false,
			roundEnd: false,
			capStart: feature.capStart === 'round' || feature.capStart === 'butt' ? feature.capStart : null,
			capEnd: feature.capEnd === 'round' || feature.capEnd === 'butt' ? feature.capEnd : null,
			miterStart: Number.isFinite(feature.miterStart) ? feature.miterStart : 0,
			miterEnd: Number.isFinite(feature.miterEnd) ? feature.miterEnd : 0,
			// ★2026-09-23：图集格号（越界夹住，避免一个错值画出别的图）
			sprite: Number.isFinite(feature.sprite)
				? Math.max(0, Math.min(OverlaySpriteCellCount - 1, Math.round(feature.sprite)))
				: 0,
			// ★2026-09-24：聚合簇的**屏幕像素偏移**（写进下面那两个空着的斜接分量）
			offsetX: Number.isFinite(feature.offsetX) ? Number(feature.offsetX) : 0,
			offsetY: Number.isFinite(feature.offsetY) ? Number(feature.offsetY) : 0
		};
	}

	/**
	 * ★2026-09-22：判定每条色带两端是「接缝」还是「自由端」（写回 roundStart / roundEnd）。
	 *
	 * 为什么必须判：同一路段是**逐段四边形**铺出来的，业务后端保证相邻段端点精确重合。
	 *   · 若每段两端都画圆头 ⇒ 圆头在端点收成一个尖角，接缝处出现肉眼可见的缺口；
	 *   · 若把圆头外扩去过缝 ⇒ 与邻段重叠、预乘 alpha 叠加出更深的色块（"缝隙状暗线"的变体）。
	 * 两个都不能要。所以：只有**真正的路段自由端**画圆头，接缝端用方端硬切
	 * （与邻段的硬边恰好互补，既无缺口也无叠加），片元着色器里靠 jointCut 实现。
	 *
	 * 代价：一次 O(色带数) 的端点哈希，只在**数据变更时**执行（setRibbons），不在每帧执行；
	 * 病斑点（dot）完全不参与（直接跳过）。色带数超过 MaxJointScanBands 时整体跳过，
	 * 退化成"全部方端"= 改造前的观感。
	 */
	private resolveBandEnds(features: ResolvedFeature[]): void {
		const bandIndices: number[] = [];

		for (let i = 0; i < features.length; i++) {
			const feature = features[i];

			if (feature.shape === 'band') {
				feature.roundStart = false;
				feature.roundEnd = false;
				bandIndices.push(i);
			}
		}

		if (bandIndices.length === 0 || bandIndices.length > MaxJointScanBands) {
			this.applyExplicitCaps(features);
			return;
		}

		/** 把 (x, z) 量化到 JointCellSize 网格并打包成一个安全整数 key（范围见 JointCellAxisCount） */
		const cellKey = (x: number, z: number): number => {
			const half = JointCellAxisCount >> 1;
			const qx = Math.min(JointCellAxisCount - 1, Math.max(0, Math.round(x / JointCellSize) + half));
			const qz = Math.min(JointCellAxisCount - 1, Math.max(0, Math.round(z / JointCellSize) + half));

			return qx * JointCellAxisCount + qz;
		};

		/**
		 * 每个网格记**两个不同的**要素下标。
		 * 只记一个是不够的：若网格里先写入的就是自己，查询时会因为"命中自己"而漏判，
		 * 结果是相邻两段里只有一段变方端、另一段仍画圆头 ⇒ 接缝上出现缺口。
		 * 记两个不同要素即可自洽：任何落在该网格里的要素，至少有一个槽位不是它自己。
		 */
		const firstOwner = new Map<number, number>();
		const secondOwner = new Map<number, number>();

		const keysOf = (feature: ResolvedFeature): [number, number] => {
			// 本地 +x 轴 = (北向 cos yaw, 东向 -sin yaw) —— 与 overlay.vert 的旋转、以及
			// bridge/globeBridge.ts 的 CPU 拾取严格一致（三处口径必须相同）
			const half = feature.sizeX * 0.5;
			const dirX = Math.cos(feature.yaw);
			const dirZ = -Math.sin(feature.yaw);

			return [
				cellKey(feature.x - dirX * half, feature.z - dirZ * half),
				cellKey(feature.x + dirX * half, feature.z + dirZ * half)
			];
		};

		for (const i of bandIndices) {
			for (const key of keysOf(features[i])) {
				const first = firstOwner.get(key);

				if (first === undefined) {
					firstOwner.set(key, i);
				} else if (first !== i) {
					secondOwner.set(key, i);
				}
			}
		}

		for (const i of bandIndices) {
			const feature = features[i];
			const keys = keysOf(feature);

			for (let end = 0; end < 2; end++) {
				const key = keys[end];
				const qx = Math.floor(key / JointCellAxisCount);
				const qz = key - qx * JointCellAxisCount;
				let joint = false;

				// 3×3 邻域探测：量化后最多差一格，所以 JointCellSize 内的端点一定能命中
				for (let dx = -1; dx <= 1 && !joint; dx++) {
					for (let dz = -1; dz <= 1; dz++) {
						const nx = qx + dx;
						const nz = qz + dz;

						if (nx < 0 || nz < 0 || nx >= JointCellAxisCount || nz >= JointCellAxisCount) {
							continue;
						}

						const neighbourKey = nx * JointCellAxisCount + nz;
						const first = firstOwner.get(neighbourKey);
						const second = secondOwner.get(neighbourKey);

						if ((first !== undefined && first !== i) || (second !== undefined && second !== i)) {
							joint = true;
							break;
						}
					}
				}

				if (end === 0) {
					feature.roundStart = !joint;
				} else {
					feature.roundEnd = !joint;
				}
			}
		}

		this.applyExplicitCaps(features);
	}

	/**
	 * 业务侧已经按转角算过斜接时，端点会被外扩，自动网格会把接缝误判成圆头。
	 * 显式 cap 覆盖这次判定：接缝保持方端，只有真正的路头画圆头。
	 */
	private applyExplicitCaps(features: ResolvedFeature[]): void {
		for (const feature of features) {
			if (feature.shape !== 'band') {
				continue;
			}

			if (feature.capStart === 'round' || feature.capStart === 'butt') {
				feature.roundStart = feature.capStart === 'round';
			}

			if (feature.capEnd === 'round' || feature.capEnd === 'butt') {
				feature.roundEnd = feature.capEnd === 'round';
			}
		}
	}

	/** 由已解析要素算出实例缓冲 [11] 的形状码（布局表见 OverlayInstanceComponents） */
	private getShapeCode(feature: ResolvedFeature): number {
		if (feature.shape === 'dot') {
			return OverlayShapeCode.Dot;
		}

		// ★2026-09-23：图片标记 —— 码 = SpriteBase + 图集格号（2/3/4）
		if (feature.shape === 'sprite') {
			return OverlayShapeCode.SpriteBase + feature.sprite;
		}

		// ★2026-09-23：人工巡检标记 —— 码 = ManualSpriteBase + 图集格号（7/8/9）
		if (feature.shape === 'sprite-manual') {
			return OverlayShapeCode.ManualSpriteBase + feature.sprite;
		}

		// ★2026-09-23：贴地圆形脉冲（选中态）
		if (feature.shape === 'ring') {
			return OverlayShapeCode.GroundRing;
		}

		// ★2026-09-24：路灯亮灯光晕（程序化 billboard，锚点在中心）
		if (feature.shape === 'lamp') {
			return OverlayShapeCode.LampGlow;
		}

		// ★2026-09-25：聚合点「数字角标圆底」（中心锚定 + 像素偏移，码 = 40 + 严重度序号）
		//   与其上的数字（码 = 13 + 数字）
		//   （聚合簇的 icon 直接复用 `'sprite'` / `'sprite-manual'`，走上面两条分支，不在这里）
		if (feature.shape === 'cluster-badge') {
			return OverlayShapeCode.ClusterBadgeBase + feature.sprite;
		}

		if (feature.shape === 'cluster-digit') {
			return OverlayShapeCode.ClusterDigitBase + feature.sprite;
		}

		// 1 + 0.25 ×（起点是接缝） + 0.5 ×（终点是接缝）
		return OverlayShapeCode.BandBothFree
			+ (feature.roundStart ? 0 : 0.25)
			+ (feature.roundEnd ? 0 : 0.5);
	}

	public getFeatureWorldPosition(group: 'marker' | 'ribbon', index: number): {x: number; z: number} {
		const feature = this.getGroup(group).features[index];

		return {x: feature.x + this.origin.x, z: feature.z + this.origin.y};
	}

	public setFeatureGroundHeight(group: 'marker' | 'ribbon', index: number, groundY: number): void {
		const instanceGroup = this.getGroup(group);
		const feature = instanceGroup.features[index];

		if (!Number.isFinite(groundY) || Math.abs(feature.groundY - groundY) < 0.25) {
			return;
		}

		feature.groundY = groundY;
		instanceGroup.dataDirty = true;
	}

	private getGroup(group: 'marker' | 'ribbon'): InstanceGroup {
		return group === 'marker' ? this.markerGroup : this.ribbonGroup;
	}

	public setOrigin(originX: number, originZ: number): void {
		const deltaX = originX - this.origin.x;
		const deltaZ = originZ - this.origin.y;

		if (deltaX === 0 && deltaZ === 0) {
			return;
		}

		for (const group of this.getGroups()) {
			for (const feature of group.features) {
				feature.x -= deltaX;
				feature.z -= deltaZ;
			}

			group.dataDirty = true;
		}

		this.origin.set(originX, originZ);
		this.position.set(originX, 0, originZ);
		this.updateMatrix();
	}

	private getGroups(): InstanceGroup[] {
		return [this.markerGroup, this.ribbonGroup];
	}

	public isMeshReady(): boolean {
		return this.markerGroup.mesh !== null && this.ribbonGroup.mesh !== null;
	}

	public updateMesh(renderer: AbstractRenderer): void {
		for (const group of this.getGroups()) {
			if (group.mesh) {
				continue;
			}

			group.attributeBuffer = renderer.createAttributeBuffer({
				usage: RendererTypes.BufferUsage.DynamicDraw
			});

			const source = group.isBox ? BoxPositions : QuadPositions;
			const indices = group.isBox ? BoxIndices : QuadIndices;
			const stride = OverlayInstanceComponents * 4;

			group.mesh = renderer.createMesh({
				indexed: true,
				indices,
				instanced: true,
				instanceCount: 0,
				attributes: [
					renderer.createAttribute({
						name: 'position',
						size: 3,
						type: RendererTypes.AttributeType.Float32,
						format: RendererTypes.AttributeFormat.Float,
						normalized: false,
						buffer: renderer.createAttributeBuffer({data: source})
					}),
					renderer.createAttribute({
						name: 'instancePosition',
						size: 3,
						type: RendererTypes.AttributeType.Float32,
						format: RendererTypes.AttributeFormat.Float,
						normalized: false,
						instanced: true,
						stride,
						offset: 0,
						buffer: group.attributeBuffer
					}),
					renderer.createAttribute({
						name: 'instanceScale',
						size: 3,
						type: RendererTypes.AttributeType.Float32,
						format: RendererTypes.AttributeFormat.Float,
						normalized: false,
						instanced: true,
						stride,
						offset: 3 * 4,
						buffer: group.attributeBuffer
					}),
					renderer.createAttribute({
						name: 'instanceColor',
						size: 4,
						type: RendererTypes.AttributeType.Float32,
						format: RendererTypes.AttributeFormat.Float,
						normalized: false,
						instanced: true,
						stride,
						offset: 6 * 4,
						buffer: group.attributeBuffer
					}),
					renderer.createAttribute({
						// 逐实例偏航角（弧度，单分量）—— 热力色带沿道路走向铺的关键
						name: 'instanceRotation',
						size: 1,
						type: RendererTypes.AttributeType.Float32,
						format: RendererTypes.AttributeFormat.Float,
						normalized: false,
						instanced: true,
						stride,
						offset: 10 * 4,
						buffer: group.attributeBuffer
					}),
					renderer.createAttribute({
						// ★2026-09-22：逐实例形状码（圆点 / 圆角带 / 立体盒子），见 OverlayShapeCode
						name: 'instanceShape',
						size: 1,
						type: RendererTypes.AttributeType.Float32,
						format: RendererTypes.AttributeFormat.Float,
						normalized: false,
						instanced: true,
						stride,
						offset: 11 * 4,
						buffer: group.attributeBuffer
					}),
					renderer.createAttribute({
						// ★2026-09-22：逐实例强调标记（0 = 静止 / 1 = 脉冲），动效在 GPU 上做
						name: 'instanceEmphasis',
						size: 1,
						type: RendererTypes.AttributeType.Float32,
						format: RendererTypes.AttributeFormat.Float,
						normalized: false,
						instanced: true,
						stride,
						offset: 12 * 4,
						buffer: group.attributeBuffer
					}),
					renderer.createAttribute({
						// 色带两端半转角（x = 起点，y = 终点）。圆点和盒子写 0。
						name: 'instanceMiter',
						size: 2,
						type: RendererTypes.AttributeType.Float32,
						format: RendererTypes.AttributeFormat.Float,
						normalized: false,
						instanced: true,
						stride,
						offset: 13 * 4,
						buffer: group.attributeBuffer
					})
				]
			});

			group.dataDirty = true;
		}

		this.mesh = this.markerGroup.mesh;
	}

	/**
	 * 每帧准备实例缓冲：先按**绘制层级**（tier 小的先画），同层内按相机距离从远到近
	 * （painter's algorithm）—— 实例缓冲里的顺序就是绘制顺序，所以"后画的在更上层"。
	 * 只有顺序或数据变化时才真正重传 GPU 缓冲。
	 */
	public prepare(cameraPosition: {x: number; y: number; z: number}): void {
		this.cameraScratch[0] = cameraPosition.x;
		this.cameraScratch[1] = cameraPosition.z;

		for (const group of this.getGroups()) {
			this.packGroup(group, cameraPosition);
		}
	}

	/**
	 * ★2026-09-22：排序键从「纯距离」改成「层级升序 + 同层内距离降序」。
	 * 层级承担业务要求的图层顺序（路网 → 病害点 → 其余），距离只负责同层内的
	 * 半透明叠加顺序（远 → 近，painter's algorithm，与改造前一致）。
	 */
	private sortForDraw(group: InstanceGroup, cameraPosition: {x: number; y: number; z: number}): number[] {
		const order = group.features.map((_, index) => index);

		order.sort((a, b) => {
			const featureA = group.features[a];
			const featureB = group.features[b];

			if (featureA.drawLayer !== featureB.drawLayer) {
				return featureA.drawLayer - featureB.drawLayer;
			}

			const distanceA = (featureA.x + this.origin.x - cameraPosition.x) ** 2
				+ (featureA.z + this.origin.y - cameraPosition.z) ** 2;
			const distanceB = (featureB.x + this.origin.x - cameraPosition.x) ** 2
				+ (featureB.z + this.origin.y - cameraPosition.z) ** 2;

			return distanceB - distanceA;
		});

		return order;
	}

	private packGroup(group: InstanceGroup, cameraPosition: {x: number; y: number; z: number}): void {
		const count = group.features.length;

		if (!group.mesh) {
			return;
		}

		if (count === 0) {
			if (group.mesh.instanceCount !== 0) {
				group.mesh.instanceCount = 0;
			}

			return;
		}

		const order = this.sortForDraw(group, cameraPosition);
		const orderChanged = group.lastOrder === null
			|| order.length !== group.lastOrder.length
			|| order.some((value, index) => value !== group.lastOrder[index]);

		if (!group.dataDirty && !orderChanged) {
			return;
		}

		const neededLength = count * OverlayInstanceComponents;

		if (!group.instanceArray || group.instanceArray.length < neededLength) {
			group.instanceArray = new Float32Array(Math.ceil(neededLength * 1.5));
		}

		const array = group.instanceArray;

		for (let i = 0; i < count; i++) {
			const feature = group.features[order[i]];
			const offset = i * OverlayInstanceComponents;

			if (group.isBox) {
				// 盒子：本地原点在中心，所以抬高半个身位，底面正好贴地
				array[offset + 0] = feature.x;
				array[offset + 1] = feature.groundY + feature.lift + feature.sizeY / 2;
				array[offset + 2] = feature.z;
				array[offset + 3] = feature.sizeX;
				array[offset + 4] = feature.sizeY;
				array[offset + 5] = feature.sizeZ;
			} else {
				// 四边形本身就躺在 y=0 平面上
				array[offset + 0] = feature.x;
				array[offset + 1] = feature.groundY + feature.lift;
				array[offset + 2] = feature.z;
				array[offset + 3] = feature.sizeX;
				// ★2026-09-23：sprite 的 sizeY 是**屏显像素高度**（顶点着色器做屏幕恒定尺寸），
				// 其余贴地图元的 y 分量恒为 1（它们的高度由 lift 承担，不参与渲染）。
				// ★2026-09-24：lamp（路灯亮灯光晕）同样是屏幕恒定像素的 billboard，一起走这条分支。
				// ★2026-09-25：人工巡检标记 / 聚合徽标 / 聚合数字 也是 billboard，同样传像素高度。
				array[offset + 4] = isBillboardShape(feature.shape) ? feature.sizeY : 1;
				array[offset + 5] = feature.sizeZ;
			}

			array[offset + 6] = feature.color[0];
			array[offset + 7] = feature.color[1];
			array[offset + 8] = feature.color[2];
			array[offset + 9] = feature.alpha;
			array[offset + 10] = feature.yaw;
			// ★2026-09-22：形状码 + 强调标记（分量布局见 OverlayInstanceComponents）
			// 立体盒子组恒用 Box 码（该组的几何是单位盒子，圆角/圆头都不适用于它）
			array[offset + 11] = group.isBox ? OverlayShapeCode.Box : this.getShapeCode(feature);
			array[offset + 12] = feature.emphasis ? 1 : 0;
			// ★2026-09-25：聚合徽标/数字复用 [13]/[14] 两个分量承载**屏幕像素偏移**
			// （顶点着色器只对聚合类形状取用，其他形状仍按原本的接缝斜接量解读）。
			if (!group.isBox && isClusterShape(feature.shape)) {
				array[offset + 13] = feature.offsetX ?? 0;
				array[offset + 14] = feature.offsetY ?? 0;
			} else {
				array[offset + 13] = group.isBox ? 0 : feature.miterStart;
				array[offset + 14] = group.isBox ? 0 : feature.miterEnd;
			}
		}

		// 只把有效数据上传（截断到实际长度），避免把扩容预留的垃圾数据喂给 GPU
		group.attributeBuffer.setData(array.subarray(0, neededLength));
		group.mesh.instanceCount = count;
		group.lastOrder = order;
		group.dataDirty = false;
	}

	/**
	 * ★2026-09-22：绘制顺序 = 「路网色带 → 点要素」。
	 *
	 * 改造前是先画 markerGroup（病害点等圆点）、再画 ribbonGroup（路网色带），
	 * 于是色带压在所有点上 —— 业务明确要求「路网最下面、病害点在路网上面」，
	 * 所以这里把两个组的顺序**调过来**：色带先画（在下），点后画（在上）。
	 * 组内再按 tier 排（见 sortForDraw），「其余要素最上层」由业务传 tier=2 表达；
	 * 3D 设施模型不在此列，它们靠 GBuffer 深度的真实遮挡永远盖在叠加层之上。
	 */
	public draw(): void {
		if (this.ribbonGroup.mesh) {
			this.ribbonGroup.mesh.draw();
		}

		if (this.markerGroup.mesh) {
			this.markerGroup.mesh.draw();
		}
	}
}
