import AABB3D from "~/lib/math/AABB3D";
import Vec3 from "~/lib/math/Vec3";
import {ModelSourceBuffers} from "~/app/objects/models/ModelManager";
import {InstanceTextureIdList} from "~/app/render/textures/createInstanceTexture";
import {Tile3DInstanceType} from "~/lib/tile-processing/tile3d/features/Tile3DInstance";

/**
 * 程序化设施原型（facility archetypes）——**纯代码生成的设施几何，不依赖任何外部 GLB 资产**。
 *
 * 为什么要有这一层：
 *   `FacilityInstances` 原来的模型通道只能吃 `ModelManager.getGLTFModel(name)`，
 *   即**资源库里已登记、且结构为 Generic 的 GLB**。卡塔尔大屏要的不是引擎自带的那 15 个
 *   欧美城市物件（塔吊/消防栓/长椅…），而是**中东道路设施**：路灯杆、监控杆、情报板门架…
 *   这些资产短时间内没有，所以这里用代码把它们的几何"长"出来，直接产出引擎要的
 *   `ModelSourceBuffers`（position/normal/uv/indices/boundingBox），走**与 GLB 完全相同**的
 *   实例化渲染路径（GBufferPass.renderFacilities ⇒ 真遮挡、ShadowMappingPass ⇒ 投 CSM 阴影）。
 *
 * 坐标口径（与引擎/`FacilityInstances` 一致，见 `lib/math/MathUtils.degrees2meters`）：
 *   y = 上、x = 北、z = 东；单位 = 米；**脚底在 y = 0**（所以 `boundingBox.min.y === 0`，
 *   `FacilityInstances.updateBuffers` 的 feetOffset 校正量天然为 0，原型正好站在地面上）。
 *
 * 几何规格（每个原型的默认尺寸写在对应 builder 里，报告里有完整表格）：
 *   · 全部**闭合**（圆柱两端封盖、盒体六面俱全）——背面剔除开启后不会露内壁；
 *   · 绕序 **CCW = 正面**（`GenericInstanceMaterialContainer` 是 frontFace CCW + cullMode Back，
 *     绕序写反 = 该面直接消失，这是最容易踩的坑）；
 *   · 法线：圆柱侧面取**径向**（周向平滑）、端盖取**轴向**（平）、盒体逐面（硬边）——都保证单位长度；
 *   · UV：圆柱侧面 u = 沿周向 0→1、v = 沿轴向 0→1；端盖/球用极坐标 0.5+0.5·cos/sin；
 *     盒体逐面 [0,1]² 展开。贴图槽位见下方 `FacilityArchetypeTextureSlots`。
 *
 * 顶点预算：单个原型 ≤ 1.5k 顶点（实测见 `getFacilityArchetypeStats`：最大的 lampDualPole
 * 408 顶点 / 136 三角形，8 个原型没有一个超过 0.5k）。
 * 不共享顶点（每个四边形/三角形自带顶点）是**故意**的：换来平面法线/硬边的正确性与代码简单，
 * 这点顶点量对 GPU 完全无感。
 */

/**
 * 8 个原型的名字。★ 这是**对外契约**：业务侧 `FacilityFeature.model` 直接写这些字符串
 * （或 `FacilityInstances` 里的 GLB 名），`setGlobeFacilities` / `#/globe` 都吃。
 */
export const FacilityArchetypeNames = [
	'lampPole',
	'lampDualPole',
	'cctvPole',
	'ptzPole',
	'gantry',
	'platePole',
	'cabinet',
	'dmsSign'
] as const;

export type FacilityArchetypeName = typeof FacilityArchetypeNames[number];

/**
 * 与 `FacilityArchetypeNames` 同内容的数组（校验/自检脚本遍历用）。
 * ★ 从 `FacilityArchetypeNames` 派生而不是抄一遍：两处列表一旦漂移，
 *   校验脚本就会"通过"一个根本不存在的原型名。
 */
export const VALIDATE_FACILITY_ARCHETYPES: readonly FacilityArchetypeName[] = FacilityArchetypeNames.slice();

/** 类型守卫：字符串是不是本文件里的原型名 */
export const isFacilityArchetype = (name: string): name is FacilityArchetypeName => {
	return (FacilityArchetypeNames as readonly string[]).includes(name);
};

// ---------------------------------------------------------------------------
// ★★ 原型 ⇒ 引擎既有纹理槽位（**唯一一处映射**）★★
//
// 为什么是"槽位**名**"而不是数字：GBufferPass.renderFacilities / ShadowMappingPass.renderFacilities
// 都是拿 `InstanceTextureIdList[group.name]` 取 textureId 的（那两处属既有接法、不在这轮改动范围），
// 所以 `FacilityInstances` 建原型实例组时把 `group.name` 直接**设成这里的槽位名**，
// 数字 textureId 仍由既有代码去查（= `InstanceTextureIdList[槽位名]`）。
//
// 为什么选 'utilityPole'：它的 diffuse/normal（512×512，`/models/utility_pole/`）是**中性深色
// 金属/杆件**贴图，与"杆件 + 金属箱体"类原型最贴；实测该 diffuse **整张 alpha = 224**
// （0.878 ≥ 0.5 ⇒ 不会被 `instanceGeneric.frag` 的 `color.a < 0.5 → discard` 剔掉），
// normal 图 92% 是平坦值 ⇒ 配程序化 UV 不会出现怪异凹凸。
//
// ★ 将来有原型专用贴图时**只改这张表 + createInstanceTexture 的槽位**，本文件其它地方不用动。
// ★ 注意别用 'tree'（它在 InstanceTextureIdList 里是 -1 = 无贴图）。
// ---------------------------------------------------------------------------

/** 纹理槽位名 = `InstanceTextureIdList` 的键 */
export type FacilityArchetypeTextureSlot = Tile3DInstanceType;

export const FacilityArchetypeTextureSlots: Record<FacilityArchetypeName, FacilityArchetypeTextureSlot> = {
	lampPole: 'utilityPole',
	lampDualPole: 'utilityPole',
	cctvPole: 'utilityPole',
	ptzPole: 'utilityPole',
	gantry: 'utilityPole',
	platePole: 'utilityPole',
	cabinet: 'utilityPole',
	dmsSign: 'utilityPole'
};

/**
 * 原型当前的数值 textureId（= `InstanceTextureIdList[槽位名]`，当前 8 个原型全是 12）。
 * 只读读数用；渲染时由 pass 自己按 `group.name` 查表，两者同源不会漂移。
 */
export const getFacilityArchetypeTextureId = (name: FacilityArchetypeName): number => {
	return InstanceTextureIdList[FacilityArchetypeTextureSlots[name]];
};

// ---------------------------------------------------------------------------
// 几何生成工具（盒体 / 圆柱 / 球体）——只在本文件内使用，不依赖任何第三方库
// ---------------------------------------------------------------------------

type Vec3Tuple = [number, number, number];
/** 一个顶点：x, y, z, nx, ny, nz, u, v */
type Vertex = [number, number, number, number, number, number, number, number];

interface BufferBuilder {
	position: number[];
	normal: number[];
	uv: number[];
	indices: number[];
}

const createBuilder = (): BufferBuilder => ({position: [], normal: [], uv: [], indices: []});

const pushVertex = (builder: BufferBuilder, vertex: Vertex): number => {
	const index = builder.position.length / 3;

	builder.position.push(vertex[0], vertex[1], vertex[2]);
	builder.normal.push(vertex[3], vertex[4], vertex[5]);
	builder.uv.push(vertex[6], vertex[7]);

	return index;
};

/** 逆时针（从外侧看）= 正面（材质 frontFace CCW + cull Back） */
const addTriangle = (builder: BufferBuilder, v0: Vertex, v1: Vertex, v2: Vertex): void => {
	builder.indices.push(pushVertex(builder, v0), pushVertex(builder, v1), pushVertex(builder, v2));
};

const addQuad = (builder: BufferBuilder, v0: Vertex, v1: Vertex, v2: Vertex, v3: Vertex): void => {
	addTriangle(builder, v0, v1, v2);
	addTriangle(builder, v0, v2, v3);
};

/**
 * 轴对齐长方体：中心 (cx, cy, cz) + 三个方向的**全长**（米）。
 * 六个面各 1 个四边形（[0,1]² 展开），各面自带顶点 ⇒ 棱边法线是硬的（盒体本来就该硬）。
 */
const addBox = (
	builder: BufferBuilder,
	cx: number, cy: number, cz: number,
	sizeX: number, sizeY: number, sizeZ: number
): void => {
	const hx = sizeX / 2;
	const hy = sizeY / 2;
	const hz = sizeZ / 2;

	// 每个面：外法线 n、面内两轴 (a, b)，满足 a × b = n
	// ⇒ 四角按 (-a,-b) → (+a,-b) → (+a,+b) → (-a,+b) 排列时，从外侧看就是 CCW
	// ★ 顶点 = 中心 + **沿法线偏移半厚**（把面推到盒子表面）+ 面内两轴的偏移。
	//   漏掉沿法线那一项的话，六个面会全部塌到过中心的三个平面上（实测踩过：
	//   包围盒 x 恒为 0、闭合性检查报"边被 4 个面共用"、有向体积算出来是 0）。
	const faces: Array<{n: Vec3Tuple; a: Vec3Tuple; b: Vec3Tuple}> = [
		{n: [1, 0, 0], a: [0, 1, 0], b: [0, 0, 1]},   // +X 面（朝北）
		{n: [-1, 0, 0], a: [0, 0, 1], b: [0, 1, 0]},  // -X 面（朝南）
		{n: [0, 1, 0], a: [0, 0, 1], b: [1, 0, 0]},   // +Y 顶面
		{n: [0, -1, 0], a: [1, 0, 0], b: [0, 0, 1]},  // -Y 底面
		{n: [0, 0, 1], a: [1, 0, 0], b: [0, 1, 0]},   // +Z 面（朝东）
		{n: [0, 0, -1], a: [0, 1, 0], b: [1, 0, 0]}   // -Z 面（朝西）
	];

	for (const face of faces) {
		// 面内半长（a / b 都是单位轴向量，所以正好挑出对应的半边长）
		const halfA = Math.abs(face.a[0]) * hx + Math.abs(face.a[1]) * hy + Math.abs(face.a[2]) * hz;
		const halfB = Math.abs(face.b[0]) * hx + Math.abs(face.b[1]) * hy + Math.abs(face.b[2]) * hz;

		const corner = (sa: number, sb: number): Vertex => {
			const x = cx + face.n[0] * hx + face.a[0] * sa * halfA + face.b[0] * sb * halfB;
			const y = cy + face.n[1] * hy + face.a[1] * sa * halfA + face.b[1] * sb * halfB;
			const z = cz + face.n[2] * hz + face.a[2] * sa * halfA + face.b[2] * sb * halfB;

			return [x, y, z, face.n[0], face.n[1], face.n[2], (sa + 1) / 2, (sb + 1) / 2];
		};

		addQuad(builder, corner(-1, -1), corner(1, -1), corner(1, 1), corner(-1, 1));
	}
};

/**
 * 任意轴向的圆柱（**两端都封盖**，保证闭合）。start / end 是两端**圆心**（米），radius 半径（米）。
 *
 * 关键点：
 *   · 由轴 d 构造右手系 (u, v, d)：u = normalize(up × d)、v = d × u ⇒ u × v = d。
 *     于是侧面四边形 (start_j, start_j+1, end_j+1, end_j) 的法线天然朝外
 *     （推导：(B−A) ≈ rΔφ·v、(C−B) = L·d ⇒ 叉乘 = rΔφL·(v × d) = 外径向 u）。
 *   · 轴几乎竖直时把参考 up 换成 +X，避免 up × d 退化。
 *   · 侧面法线取径向（周向平滑着色）；端盖用三角扇、法线取轴向（平）。
 *   · UV：侧面 u = j/segments、v = 0→1（沿轴向）；端盖 u = 0.5+0.5cos φ、v = 0.5+0.5sin φ。
 */
const addCylinder = (
	builder: BufferBuilder,
	start: Vec3Tuple, end: Vec3Tuple,
	radius: number, segments: number
): void => {
	const dx = end[0] - start[0];
	const dy = end[1] - start[1];
	const dz = end[2] - start[2];
	const length = Math.sqrt(dx * dx + dy * dy + dz * dz);

	if (!(length > 1e-6) || !(radius > 0) || !(segments >= 3)) {
		return;
	}

	const d: Vec3Tuple = [dx / length, dy / length, dz / length];
	const up: Vec3Tuple = Math.abs(d[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0];

	// u = normalize(up × d)
	const ux = up[1] * d[2] - up[2] * d[1];
	const uy = up[2] * d[0] - up[0] * d[2];
	const uz = up[0] * d[1] - up[1] * d[0];
	const uLength = Math.sqrt(ux * ux + uy * uy + uz * uz);

	if (!(uLength > 1e-6)) {
		return;
	}

	const u: Vec3Tuple = [ux / uLength, uy / uLength, uz / uLength];
	// v = d × u（(u, v, d) 右手系）
	const v: Vec3Tuple = [
		d[1] * u[2] - d[2] * u[1],
		d[2] * u[0] - d[0] * u[2],
		d[0] * u[1] - d[1] * u[0]
	];

	/** t = 0 → start 端、t = 1 → end 端（同一个表达式 ⇒ 侧面与端盖的同名顶点数值完全一致） */
	const ringPoint = (t: number, angle: number): Vec3Tuple => {
		const cos = Math.cos(angle);
		const sin = Math.sin(angle);
		const offsetX = radius * (cos * u[0] + sin * v[0]);
		const offsetY = radius * (cos * u[1] + sin * v[1]);
		const offsetZ = radius * (cos * u[2] + sin * v[2]);

		return [
			start[0] + dx * t + offsetX,
			start[1] + dy * t + offsetY,
			start[2] + dz * t + offsetZ
		];
	};

	const ringNormal = (angle: number): Vec3Tuple => {
		const cos = Math.cos(angle);
		const sin = Math.sin(angle);

		return [cos * u[0] + sin * v[0], cos * u[1] + sin * v[1], cos * u[2] + sin * v[2]];
	};

	const step = (Math.PI * 2) / segments;

	for (let j = 0; j < segments; j++) {
		const a0 = j * step;
		const a1 = (j + 1) * step;
		const n0 = ringNormal(a0);
		const n1 = ringNormal(a1);
		const s0 = ringPoint(0, a0);
		const s1 = ringPoint(0, a1);
		const e0 = ringPoint(1, a0);
		const e1 = ringPoint(1, a1);
		const u0 = j / segments;
		const u1 = (j + 1) / segments;

		// 侧面：start_j → start_j+1 → end_j+1 → end_j
		addQuad(
			builder,
			[s0[0], s0[1], s0[2], n0[0], n0[1], n0[2], u0, 0],
			[s1[0], s1[1], s1[2], n1[0], n1[1], n1[2], u1, 0],
			[e1[0], e1[1], e1[2], n1[0], n1[1], n1[2], u1, 1],
			[e0[0], e0[1], e0[2], n0[0], n0[1], n0[2], u0, 1]
		);
	}

	// end 端盖（法线 +d）：扇形 (圆心, ring_j, ring_j+1)
	// ★ 圆心必须用**轴上的点**（start + d·length），不能用 `ringPoint(t, 0)`——
	//   后者是"环上角度 0 的那个点"，拿它当圆心会让扇形绕环顶点转、端盖 UV 歪掉，
	//   还会多出零面积三角形（实测踩过）。
	const endCenter: Vec3Tuple = [end[0], end[1], end[2]];
	const startCenter: Vec3Tuple = [start[0], start[1], start[2]];

	for (let j = 0; j < segments; j++) {
		const a0 = j * step;
		const a1 = (j + 1) * step;
		const e0 = ringPoint(1, a0);
		const e1 = ringPoint(1, a1);
		const s0 = ringPoint(0, a0);
		const s1 = ringPoint(0, a1);

		addTriangle(
			builder,
			[endCenter[0], endCenter[1], endCenter[2], d[0], d[1], d[2], 0.5, 0.5],
			[e0[0], e0[1], e0[2], d[0], d[1], d[2], 0.5 + 0.5 * Math.cos(a0), 0.5 + 0.5 * Math.sin(a0)],
			[e1[0], e1[1], e1[2], d[0], d[1], d[2], 0.5 + 0.5 * Math.cos(a1), 0.5 + 0.5 * Math.sin(a1)]
		);

		// start 端盖（法线 -d）：绕序反过来
		addTriangle(
			builder,
			[startCenter[0], startCenter[1], startCenter[2], -d[0], -d[1], -d[2], 0.5, 0.5],
			[s1[0], s1[1], s1[2], -d[0], -d[1], -d[2], 0.5 + 0.5 * Math.cos(a1), 0.5 + 0.5 * Math.sin(a1)],
			[s0[0], s0[1], s0[2], -d[0], -d[1], -d[2], 0.5 + 0.5 * Math.cos(a0), 0.5 + 0.5 * Math.sin(a0)]
		);
	}
};

/**
 * 球（球机 / PTZ 半球）：球心 + 半径，segments × rings 经纬网格。
 * 绕序推导：把 (e1, e2, Y) 取成 (+Z, +X, +Y) 的右手系后，四边形
 * (下_j, 下_j+1, 上_j+1) + (下_j, 上_j+1, 上_j) 的法线朝外。
 * 顶/底两圈是极点（整环退化成一个点），那里只发**一个**真三角形，不发零面积三角形。
 * UV：u = j/segments（沿周向）、v = 1 → 0（从顶到底）。
 */
const addSphere = (
	builder: BufferBuilder,
	cx: number, cy: number, cz: number,
	radius: number, segments: number, rings: number
): void => {
	if (!(radius > 0) || !(segments >= 3) || !(rings >= 2)) {
		return;
	}

	const point = (ring: number, segment: number): Vertex => {
		const theta = (Math.PI * ring) / rings;
		const phi = (Math.PI * 2 * segment) / segments;
		const sinTheta = Math.sin(theta);
		const cosTheta = Math.cos(theta);
		const x = sinTheta * Math.sin(phi);
		const y = cosTheta;
		const z = sinTheta * Math.cos(phi);

		return [
			cx + radius * x,
			cy + radius * y,
			cz + radius * z,
			x, y, z,
			segment / segments,
			1 - ring / rings
		];
	};

	for (let i = 0; i < rings; i++) {
		for (let j = 0; j < segments; j++) {
			const lowerJ = point(i + 1, j);
			const lowerJ1 = point(i + 1, j + 1);
			const upperJ1 = point(i, j + 1);
			const upperJ = point(i, j);

			// 顶/底那一圈是极点：整环退化成一个点，只保留真正有面积的三角形
			if (i === 0) {
				addTriangle(builder, lowerJ, lowerJ1, upperJ1);
				continue;
			}

			if (i === rings - 1) {
				addTriangle(builder, lowerJ, upperJ1, upperJ);
				continue;
			}

			addQuad(builder, lowerJ, lowerJ1, upperJ1, upperJ);
		}
	}
};

/** 收尾：把累加器变成引擎要的 `ModelSourceBuffers`（包围盒从顶点实测，不手写常量） */
const finalize = (builder: BufferBuilder): ModelSourceBuffers => {
	const position = new Float32Array(builder.position);
	const normal = new Float32Array(builder.normal);
	const uv = new Float32Array(builder.uv);
	const indices = new Uint32Array(builder.indices);

	let minX = Number.POSITIVE_INFINITY;
	let minY = Number.POSITIVE_INFINITY;
	let minZ = Number.POSITIVE_INFINITY;
	let maxX = Number.NEGATIVE_INFINITY;
	let maxY = Number.NEGATIVE_INFINITY;
	let maxZ = Number.NEGATIVE_INFINITY;

	for (let i = 0; i < position.length; i += 3) {
		minX = Math.min(minX, position[i]);
		minY = Math.min(minY, position[i + 1]);
		minZ = Math.min(minZ, position[i + 2]);
		maxX = Math.max(maxX, position[i]);
		maxY = Math.max(maxY, position[i + 1]);
		maxZ = Math.max(maxZ, position[i + 2]);
	}

	return {
		position,
		normal,
		uv,
		indices,
		boundingBox: new AABB3D(new Vec3(minX, minY, minZ), new Vec3(maxX, maxY, maxZ))
	};
};

// ---------------------------------------------------------------------------
// 8 个原型的构造（尺寸 = 默认值，单位米；改这里就是改外观）
// ---------------------------------------------------------------------------

/**
 * 路灯杆（单侧悬臂）
 *   · 主杆：圆柱 ⌀0.24 m（半径 0.12）× 高 9 m，位于原点
 *   · 悬臂：圆柱 半径 0.08 m、长 2 m，沿 **+X（北）** 伸出，装在 y = 8.7 m（杆顶下方 0.3 m）
 *   · 灯头：盒体 0.6(X) × 0.2(Y) × 0.25(Z) m，吊在悬臂末端下方
 *
 * ★ 悬臂内端从 |x| = 0.06 起（不是杆心 0）：两端封盖正好埋在主杆内部，
 *   既不影响外观，也不会与另一侧的杆件产生**完全重合**的顶点/端盖
 *   （重合会让几何自检的"每条边恰好被 2 个面共用"失效，见双臂杆的注释）。
 */
const buildLampPole = (): ModelSourceBuffers => {
	const builder = createBuilder();
	const poleRadius = 0.12;
	const poleHeight = 9;
	const armRadius = 0.08;
	const armLength = 2;
	const armInset = 0.06;
	const armHeight = poleHeight - 0.3;
	const headSize: Vec3Tuple = [0.6, 0.2, 0.25];
	const armOuter = armInset + armLength;

	addCylinder(builder, [0, 0, 0], [0, poleHeight, 0], poleRadius, 12);
	addCylinder(builder, [armInset, armHeight, 0], [armOuter, armHeight, 0], armRadius, 8);
	addBox(
		builder,
		armOuter + headSize[0] / 2 - 0.1, armHeight - armRadius - headSize[1] / 2, 0,
		headSize[0], headSize[1], headSize[2]
	);

	return finalize(builder);
};

/**
 * 双臂路灯杆
 *   · 主杆同上（半径 0.12 × 高 9 m）
 *   · 两根悬臂沿 **±X（北 / 南）** 各伸 2 m（半径 0.08 m），对称装在 y = 8.7 m
 *   · 两个灯头各吊在悬臂末端下方（0.6 × 0.2 × 0.25 m）
 *   ⇒ 适合"路中间绿化带 / 双向照明"的杆位
 *
 * ★ 悬臂内端从 |x| = 0.06 起（不是杆心 0）：两侧悬臂若都从杆心开始，
 *   两个端盖会**完全重合**（半径相同、中心相同 ⇒ 8 个环顶点位置逐一重合），
 *   几何自检里"每条边恰好被 2 个面共用"会直接失效（4 个面共用同一条边）。
 *   内缩 6 cm 后两端盖都埋在主杆（半径 0.12）里，视觉无差别、几何干净。
 */
const buildLampDualPole = (): ModelSourceBuffers => {
	const builder = createBuilder();
	const poleRadius = 0.12;
	const poleHeight = 9;
	const armRadius = 0.08;
	const armLength = 2;
	const armInset = 0.06;
	const armHeight = poleHeight - 0.3;
	const headSize: Vec3Tuple = [0.6, 0.2, 0.25];
	const armOuter = armInset + armLength;

	addCylinder(builder, [0, 0, 0], [0, poleHeight, 0], poleRadius, 12);

	for (const sign of [1, -1]) {
		addCylinder(
			builder,
			[sign * armInset, armHeight, 0], [sign * armOuter, armHeight, 0],
			armRadius, 8
		);
		addBox(
			builder,
			sign * (armOuter + headSize[0] / 2 - 0.1), armHeight - armRadius - headSize[1] / 2, 0,
			headSize[0], headSize[1], headSize[2]
		);
	}

	return finalize(builder);
};

/**
 * 监控杆（固定摄像机）
 *   · 主杆：圆柱 半径 0.1 m × 高 6 m
 *   · 相机盒：盒体 0.35(X) × 0.25(Y) × 0.5(Z) m，贴在杆北侧、**镜头朝 +X（北）**，
 *     中心 (0.275, 5.75, 0) ⇒ 盒体背面正好贴住杆面（半径 0.1）
 */
const buildCctvPole = (): ModelSourceBuffers => {
	const builder = createBuilder();
	const poleRadius = 0.1;
	const poleHeight = 6;
	const cameraSize: Vec3Tuple = [0.35, 0.25, 0.5];

	addCylinder(builder, [0, 0, 0], [0, poleHeight, 0], poleRadius, 12);
	addBox(
		builder,
		poleRadius + cameraSize[0] / 2, poleHeight - 0.25, 0,
		cameraSize[0], cameraSize[1], cameraSize[2]
	);

	return finalize(builder);
};

/**
 * PTZ 球机杆
 *   · 主杆：圆柱 半径 0.1 m × 高 6 m
 *   · 球机：球体 半径 0.2 m，球心 (0, 5.7, 0) = **杆顶下方 0.3 m**（与杆同轴）
 *   ⇒ 球体半径大于杆半径，球形机体在杆顶下方明显鼓出；杆尖仍高出球顶 0.1 m（真实球机杆就这样）
 */
const buildPtzPole = (): ModelSourceBuffers => {
	const builder = createBuilder();
	const poleRadius = 0.1;
	const poleHeight = 6;
	const domeRadius = 0.2;

	addCylinder(builder, [0, 0, 0], [0, poleHeight, 0], poleRadius, 12);
	addSphere(builder, 0, poleHeight - 0.3, 0, domeRadius, 12, 4);

	return finalize(builder);
};

/**
 * 情报板 / 标志门架（跨路桁架）
 *   · 立柱 2 根：圆柱 半径 0.25 m × 高 6 m，位于 x = ±6（**间距 12 m，沿南北向跨路**）
 *   · 横梁：盒体 12(X) × 0.4(Y) × 0.4(Z) m，中心 (0, 5.8, 0) ⇒ 梁顶与柱顶齐平（y = 6）
 */
const buildGantry = (): ModelSourceBuffers => {
	const builder = createBuilder();
	const columnRadius = 0.25;
	const columnHeight = 6;
	const columnOffset = 6;
	const beamSize: Vec3Tuple = [12, 0.4, 0.4];

	for (const sign of [1, -1]) {
		addCylinder(builder, [sign * columnOffset, 0, 0], [sign * columnOffset, columnHeight, 0], columnRadius, 12);
	}

	addBox(builder, 0, columnHeight - beamSize[1] / 2, 0, beamSize[0], beamSize[1], beamSize[2]);

	return finalize(builder);
};

/**
 * 车牌识别杆（相机 + 补光灯）
 *   · 主杆：圆柱 半径 0.1 m × 高 5.5 m
 *   · 相机盒：盒体 0.35(X) × 0.25(Y) × 0.5(Z) m，中心 (0.275, 5.2, 0)，**朝 +X（北）**
 *   · 补光灯盒：盒体 0.25 × 0.2 × 0.25 m，中心 (0.225, 4.5, 0)，同侧朝 +X
 */
const buildPlatePole = (): ModelSourceBuffers => {
	const builder = createBuilder();
	const poleRadius = 0.1;
	const poleHeight = 5.5;
	const cameraSize: Vec3Tuple = [0.35, 0.25, 0.5];
	const lightSize: Vec3Tuple = [0.25, 0.2, 0.25];

	addCylinder(builder, [0, 0, 0], [0, poleHeight, 0], poleRadius, 12);
	addBox(builder, poleRadius + cameraSize[0] / 2, 5.2, 0, cameraSize[0], cameraSize[1], cameraSize[2]);
	addBox(builder, poleRadius + lightSize[0] / 2, 4.5, 0, lightSize[0], lightSize[1], lightSize[2]);

	return finalize(builder);
};

/**
 * 路侧机柜（箱体 + 底座）
 *   · 底座：盒体 1.3(X) × 0.15(Y) × 0.9(Z) m，从地面 y = 0 起（顶面 y = 0.15）
 *   · 箱体：盒体 1.2 × 1.5 × 0.8 m，坐在底座上（y = 0.15 → 1.65）
 */
const buildCabinet = (): ModelSourceBuffers => {
	const builder = createBuilder();
	const baseSize: Vec3Tuple = [1.3, 0.15, 0.9];
	const bodySize: Vec3Tuple = [1.2, 1.5, 0.8];

	addBox(builder, 0, baseSize[1] / 2, 0, baseSize[0], baseSize[1], baseSize[2]);
	addBox(builder, 0, baseSize[1] + bodySize[1] / 2, 0, bodySize[0], bodySize[1], bodySize[2]);

	return finalize(builder);
};

/**
 * 可变情报板（DMS：立柱 + 屏体）
 *   · 立柱：圆柱 半径 0.15 m × 高 6 m
 *   · 屏体：盒体 0.2(X 厚) × 2(Y 高) × 4(Z 宽) m，中心 (0, 5, 0)
 *     ⇒ 屏面法线朝 **±X（南北）**，屏宽沿 **Z（东西向）**：沿南北行驶的车能看到它
 */
const buildDmsSign = (): ModelSourceBuffers => {
	const builder = createBuilder();
	const columnRadius = 0.15;
	const columnHeight = 6;
	const panelThickness = 0.2;
	const panelHeight = 2;
	const panelWidth = 4;

	addCylinder(builder, [0, 0, 0], [0, columnHeight, 0], columnRadius, 12);
	addBox(
		builder,
		0, columnHeight - panelHeight / 2, 0,
		panelThickness, panelHeight, panelWidth
	);

	return finalize(builder);
};

const ArchetypeBuilders: Record<FacilityArchetypeName, () => ModelSourceBuffers> = {
	lampPole: buildLampPole,
	lampDualPole: buildLampDualPole,
	cctvPole: buildCctvPole,
	ptzPole: buildPtzPole,
	gantry: buildGantry,
	platePole: buildPlatePole,
	cabinet: buildCabinet,
	dmsSign: buildDmsSign
};

/**
 * 原型几何缓存：同一个原型的所有实例共用一份顶点缓冲（几何是常量，没必要每次重建）。
 * ★ 返回的是**共享只读对象**：调用方只读（`GenericInstancedObject` 会把它上传到 GPU），
 *   不要就地修改 position/normal/uv/indices/boundingBox。
 */
const archetypeBuffers: Map<FacilityArchetypeName, ModelSourceBuffers> = new Map();

/**
 * 取原型的几何缓冲（首次调用时生成，之后走缓存）。
 * ★ 原型名非法时**抛错**（不返回 null）：调用方（`FacilityInstances.resolveGroups`）会 catch 并
 *   `console.warn`，避免"静默跳过不渲染"这种最难查的失败。
 */
export const getFacilityArchetypeBuffers = (name: FacilityArchetypeName): ModelSourceBuffers => {
	const cached = archetypeBuffers.get(name);

	if (cached) {
		return cached;
	}

	const builder = ArchetypeBuilders[name];

	if (!builder) {
		throw new Error(`[facility] 未知原型名 "${name}"（可用：${FacilityArchetypeNames.join(' / ')}）`);
	}

	const buffers = builder();

	archetypeBuffers.set(name, buffers);

	return buffers;
};

/** 单个原型的几何读数（只读；验收脚本 / 调试用） */
export interface FacilityArchetypeStats {
	name: FacilityArchetypeName;
	/** 顶点数（= position.length / 3） */
	vertices: number;
	/** 三角形数（= indices.length / 3） */
	triangles: number;
	/** 包围盒（米，局部坐标；y 从 0 起 = 脚底在地面） */
	min: Vec3Tuple;
	max: Vec3Tuple;
	/** 几何高度（米，= max.y − min.y） */
	height: number;
	/** 纹理槽位名（`InstanceTextureIdList` 的键） */
	textureSlot: FacilityArchetypeTextureSlot;
	/** 数值 textureId */
	textureId: number;
}

/** 取单个原型的几何读数（会触发一次几何生成 = 与渲染的是同一份缓存） */
export const getFacilityArchetypeStats = (name: FacilityArchetypeName): FacilityArchetypeStats => {
	const buffers = getFacilityArchetypeBuffers(name);

	return {
		name,
		vertices: buffers.position.length / 3,
		triangles: buffers.indices.length / 3,
		min: [buffers.boundingBox.min.x, buffers.boundingBox.min.y, buffers.boundingBox.min.z],
		max: [buffers.boundingBox.max.x, buffers.boundingBox.max.y, buffers.boundingBox.max.z],
		height: buffers.boundingBox.max.y - buffers.boundingBox.min.y,
		textureSlot: FacilityArchetypeTextureSlots[name],
		textureId: getFacilityArchetypeTextureId(name)
	};
};

/** 全部原型的几何读数（验收脚本一次拿全） */
export const getAllFacilityArchetypeStats = (): FacilityArchetypeStats[] => {
	return FacilityArchetypeNames.map(name => getFacilityArchetypeStats(name));
};
