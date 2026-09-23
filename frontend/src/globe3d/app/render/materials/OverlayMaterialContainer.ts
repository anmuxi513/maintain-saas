import Shaders from "../shaders/Shaders";
import MaterialContainer from "./MaterialContainer";
import {RendererTypes} from "~/lib/renderer/RendererTypes";
import AbstractRenderer from "~/lib/renderer/abstract-renderer/AbstractRenderer";

/**
 * 业务叠加图层材质：这是整个引擎里**第二个**开启真正 alpha 混合的材质
 * （第一个是 TextLabelMaterialContainer，见 app/render/materials/TextLabelMaterialContainer.ts:57-68）。
 *
 * 关键点（本引擎其余 60+ 个材质一律是 blend One/Zero 的不透明材质，见
 * app/render/materials/GenericInstanceMaterialContainer.ts:54-65）：
 * 1. 混合方式用「预乘 alpha」：color = One / OneMinusSrcAlpha，alpha = One / OneMinusSrcAlpha，
 *    着色器输出 rgb * a。这样多个半透明要素重叠时结果才是正确的（普通 SrcAlpha 混合会把
 *    alpha 通道累加错，多层叠加时边缘发灰）。
 * 2. depthWrite = false：半透明不写深度，靠 CPU 侧按相机距离从远到近排序（painter's algorithm）。
 * 3. depthCompare = LessEqual：叠加层渲染目标自带深度附件，同帧内多要素仍可做深度比较。
 * 4. cullMode = None：半透明体要同时看到正面和背面（不然盒子看起来是"缺一半"的）。
 *
 * ★2026-09-22 新增 `uTime`（**非 uniform block 的普通 uniform**）：
 *   脉冲动效的时间源，由 OverlayPass.render() 每帧写入 performance.now() * 0.001
 *   （与 GBufferPass 的 `time` 同一口径）。用普通 uniform 而不是塞进 MainBlock，是为了
 *   避开 WebGL2UBO 在"uniform 不在 shader 里就抛异常"这条硬约束 —— 这里更稳妥：
 *   location 为 null 时 WebGL2Material 直接跳过（见 setUniformValueAtLocation）。
 */
export default class OverlayMaterialContainer extends MaterialContainer {
	public constructor(renderer: AbstractRenderer) {
		super(renderer);

		this.material = this.renderer.createMaterial({
			name: 'Overlay material',
			uniforms: [
				{
					name: 'modelViewMatrix',
					block: 'MainBlock',
					type: RendererTypes.UniformType.Matrix4,
					value: new Float32Array(16)
				}, {
					name: 'projectionMatrix',
					block: 'MainBlock',
					type: RendererTypes.UniformType.Matrix4,
					value: new Float32Array(16)
				}, {
					name: 'opacityScale',
					block: 'MainBlock',
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([1])
				}, {
					// ★2026-09-22：脉冲动效的时间（秒）。声明在 overlay.frag 里，每帧由
					// OverlayPass 写入；只有 emphasis 实例的片元会用到它。
					name: 'uTime',
					block: null,
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([0])
				}, {
					// ── ★2026-09-22 深度遮挡（见 overlay.frag 顶部注释）──────────────
					// 全部用**普通 uniform**（不塞 MainBlock）：与本文件的 uTime 同一套做法，
					// 避开"UBO 里声明了但着色器没用会被 GPU 抛错"的坑；着色器里被 #if 编译掉时
					// location 为 null，WebGL2Material 直接跳过（见 setUniformValueAtLocation）。
					name: 'tDepth',
					block: null,
					type: RendererTypes.UniformType.Texture2D,
					value: null
				}, {
					name: 'uProjectionInverse',
					block: null,
					type: RendererTypes.UniformType.Matrix4,
					value: new Float32Array(16)
				}, {
					name: 'uViewportSize',
					block: null,
					type: RendererTypes.UniformType.Float2,
					value: new Float32Array([1, 1])
				}, {
					// 运行时开关：1 = 做深度遮挡（默认）。
					name: 'uDepthEnabled',
					block: null,
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([1])
				}, {
					// 遮挡判据的绝对偏置（米）。★2026-09-23 口径变化：
					//   旧 = 0.8，判据是"场景比叠加层本身近 bias"⇒ 叠加层自身的 0.4 m 抬升
					//   被算成遮挡证据、把容差吃掉大半，贴地色带/圆点边缘被地形误差啃成毛边；
					//   现在抬升由 uOverlayLiftM × uLiftDepthScale 先折算回地面，
					//   bias 只用来吸收地形误差 ⇒ 0.35 m 就够（同时模型能从更靠近根部遮挡）。
					name: 'uDepthBiasM',
					block: null,
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([0.35])
				}, {
					// 与视线深度成正比的偏置系数：2 km 处再放宽 0.6 m（远处深度精度更松）
					name: 'uDepthBiasRel',
					block: null,
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([0.0003])
				}, {
					// 叠加层抬离地面的高度（米）——与业务侧各图层的 lift 一致（当前统一 0.4）
					name: 'uOverlayLiftM',
					block: null,
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([0.4])
				}, {
					// 抬升 → 视线深度的换算系数（每帧由 OverlayPass 按相机朝向写入）
					name: 'uLiftDepthScale',
					block: null,
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([0.707])
				}, {
					// 临界区软过渡宽度（米）：避免判据在临界值上逐帧二值翻转（抖动）
					name: 'uDepthFadeM',
					block: null,
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([0.25])
				}, {
					// ── ★2026-09-23 图片标记（sprite）────────────────────────────────
					// 3 格横排图集（轻/中/重），由 OverlayPass 启动时从 /markers/disease_markers.png 载入
					name: 'tSprite',
					block: null,
					type: RendererTypes.UniformType.Texture2D,
					value: null
				}, {
					// 图片到位前是 0：片元直接不画（避免空 sampler 画出黑块）
					name: 'uSpriteReady',
					block: null,
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([0])
				}, {
					// tan(fovY / 2)：sprite 用它换算"一米等于几个像素"（透视矩阵 m11 的倒数）
					name: 'uTanHalfFovY',
					block: null,
					type: RendererTypes.UniformType.Float1,
					value: new Float32Array([0.364])
				}
			],
			// ⚠️⚠️ 这里**不能留空对象**：`WebGL2Material.createUBOs()` 对每个 uniform 判的是
			//   `uniform.block !== null`，而空对象没有 `block`（= undefined）⇒ 判定为真 ⇒
			//   去 ubos 里找 `undefined` 块 ⇒ 找不到就 `throw new Error()`（无 message）⇒
			//   OverlayPass 构造失败 ⇒ **整张渲染图一个 pass 都没注册** ⇒
			//   每帧 `Cannot read properties of undefined (reading 'setResource')`（2026-09-23 实测踩过）。
			//   —— `uViewportSize` 已经在上面（深度遮挡那组）声明过了，这里不再重复声明：
			//   片元与顶点着色器（sprite 的屏幕恒定尺寸）共用同一个普通 uniform。
			primitive: {
				frontFace: RendererTypes.FrontFace.CCW,
				cullMode: RendererTypes.CullMode.None
			},
			/**
			 * ★2026-09-22：`DEPTH_OCCLUSION` **必须在建材质时就给一个默认值**。
			 *
			 * 踩过的坑：overlay.frag 里写的是 `#if DEPTH_OCCLUSION == 1`，而 ANGLE 的
			 * GLSL 预处理器在宏**未定义**时会直接报
			 * "'DEPTH_OCCLUSION' : unexpected token after conditional expression" ——
			 * 材质是先编译后由 OverlayPass 写 define 的（`updateMaterialDefines` 在第一次
			 * render 时才开始改），中间这段"没有 define"的空窗期会让首编译失败，
			 * 进而 `createUBOs()` 抛错 ⇒ OverlayPass 构造失败 ⇒ 整张渲染图的 pass 都没注册
			 * （症状是每帧 `Cannot read properties of undefined (reading 'setResource')`）。
			 * 所以这里给 0 兜底（与 ScreenMaterialContainer 给 LABELS_ENABLED 默认值是同一套做法）。
			 */
			defines: {
				DEPTH_OCCLUSION: '0'
			},
			depth: {
				depthWrite: false,
				depthCompare: RendererTypes.DepthCompare.LessEqual
			},
			blend: {
				color: {
					operation: RendererTypes.BlendOperation.Add,
					srcFactor: RendererTypes.BlendFactor.One,
					dstFactor: RendererTypes.BlendFactor.OneMinusSrcAlpha
				},
				alpha: {
					operation: RendererTypes.BlendOperation.Add,
					srcFactor: RendererTypes.BlendFactor.One,
					dstFactor: RendererTypes.BlendFactor.OneMinusSrcAlpha
				}
			},
			vertexShaderSource: Shaders.overlay.vertex,
			fragmentShaderSource: Shaders.overlay.fragment
		});
	}
}
