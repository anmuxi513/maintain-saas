import Tile3DFeature from "~/lib/tile-processing/tile3d/features/Tile3DFeature";
import AABB3D from "~/lib/math/AABB3D";

export type Tile3DInstanceType = 'tree' | 'adColumn' | 'transmissionTower' | 'utilityPole' | 'wire' | 'hydrant'
	| 'trackedCrane' | 'towerCrane' | 'bench' | 'picnicTable' | 'busStop' | 'windTurbine' | 'shrubbery'
	| 'memorial' | 'statueSmall' | 'statueBig' | 'sculpture' | 'trafficLight'
	| 'streetLight'
	// ★2026-09-23：卡塔尔设施台账 11 类设备各配一个真实模型（用户提供的 GLB，见 local/脚本/research/ingest_facility_models.py）
	| 'cctvCamera' | 'plateReaderSign' | 'magnetometer' | 'microwaveDetector' | 'overheadDetector'
	| 'ptzSpotlight' | 'inductionLoop' | 'feederPillar' | 'pointDetector' | 'dmsBillboard';

export enum InstanceStructure {
	Generic,
	Tree,
	Advanced
}

export interface InstanceStructureSchema {
	componentsPerInstance: number;
	getComponents(instance: Tile3DInstance): number[];
	transformBoundingBox(boundingBox: AABB3D, components: number[]): AABB3D;
}

export const InstanceStructureSchemas: Record<InstanceStructure, InstanceStructureSchema> = {
	[InstanceStructure.Generic]: {
		componentsPerInstance: 5,
		getComponents(instance: Tile3DInstance): number[] {
			return [instance.x, instance.y, instance.z, instance.scale, instance.rotation];
		},
		transformBoundingBox(boundingBox: AABB3D, components: number[]): AABB3D {
			const [x, y, z, scale, rotation] = components;
			return boundingBox
				.scaleScalar(scale)
				.rotate2D(rotation)
				.move(x, y, z);
		}
	},
	[InstanceStructure.Tree]: {
		componentsPerInstance: 6,
		getComponents(instance: Tile3DInstance): number[] {
			return [instance.x, instance.y, instance.z, instance.scale, instance.rotation, instance.textureId];
		},
		transformBoundingBox(boundingBox: AABB3D, components: number[]): AABB3D {
			const [x, y, z, scale, rotation] = components;
			return boundingBox
				.scaleScalar(scale)
				.rotate2D(rotation)
				.move(x, y, z);
		}
	},
	[InstanceStructure.Advanced]: {
		componentsPerInstance: 9,
		getComponents(instance: Tile3DInstance): number[] {
			return [
				instance.x, instance.y, instance.z,
				instance.scaleX, instance.scaleY, instance.scaleZ,
				instance.rotationX, instance.rotationY, instance.rotationZ
			];
		},
		transformBoundingBox(boundingBox: AABB3D, components: number[]): AABB3D {
			const [
				x, y, z,
				scaleX, scaleY, scaleZ,
				rotationX, rotationY, rotationZ
			] = components;

			return boundingBox
				.scale(scaleX, scaleY, scaleZ)
				.rotateEuler(rotationX, rotationY, rotationZ)
				.move(x, y, z);
		}
	}
};

export interface LODConfig {
	structure: InstanceStructure;
	LOD0MaxDistance: number;
	LOD1MaxDistance: number;
	LOD1Fraction: number;
}

export const Tile3DInstanceLODConfig: Record<Tile3DInstanceType, LODConfig> = {
	tree: {
		structure: InstanceStructure.Tree,
		LOD0MaxDistance: 2000,
		LOD1MaxDistance: 5000,
		LOD1Fraction: 0.5
	},
	shrubbery: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1200,
		LOD1MaxDistance: 2500,
		LOD1Fraction: 0.5,
	},
	adColumn: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	transmissionTower: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 3000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	utilityPole: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 3000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	/**
	 * 路灯（业务模型：`/models/streetLight/streetLight.glb`，Kay Lousberg 单臂路灯，2026-09-23 换新）。
	 * 与 `utilityPole` 同一档 LOD（1000 m 内 LOD0、之后直接剔）：路侧杆件细，远处没有可读性。
	 */
	streetLight: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	/**
	 * ★2026-09-23：卡塔尔设施台账 11 类设备的真实模型。
	 * 统一按"杆件/路侧设备"这一档 LOD：1500 m 内画 LOD0，之后剔除
	 * （它们都是 0.6~8 m 的小物件，远近细节差异无意义，也省掉远处的实例开销）。
	 */
	cctvCamera: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	plateReaderSign: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	magnetometer: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	microwaveDetector: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	overheadDetector: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	ptzSpotlight: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	inductionLoop: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	feederPillar: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	pointDetector: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	dmsBillboard: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1500,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	wire: {
		structure: InstanceStructure.Advanced,
		LOD0MaxDistance: 3000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	hydrant: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	trackedCrane: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 2000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	towerCrane: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 3000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	bench: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	picnicTable: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	busStop: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	windTurbine: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 5000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	memorial: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 2000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	statueSmall: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	statueBig: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	sculpture: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 1000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	// 交通信号灯：同样不进瓦片通道（矢量瓦片不会产出它的实例），
	// 这里登记只是为了满足 Record<Tile3DInstanceType, LODConfig> 的完整性，
	// 实际由业务设施通道按数据库/mock 经纬度摆放。距离给大一些：路口信号灯要在远处可见。
	trafficLight: {
		structure: InstanceStructure.Generic,
		LOD0MaxDistance: 2000,
		LOD1MaxDistance: 0,
		LOD1Fraction: 0,
	},
	// power lines, etc.
};

export default interface Tile3DInstance extends Tile3DFeature {
	type: 'instance';
	instanceType: Tile3DInstanceType;
	x: number;
	y: number;
	z: number;
	scale?: number;
	rotation?: number;
	scaleX?: number;
	scaleY?: number;
	scaleZ?: number;
	rotationX?: number;
	rotationY?: number;
	rotationZ?: number;
	textureId?: number;
	seed?: number;
}

