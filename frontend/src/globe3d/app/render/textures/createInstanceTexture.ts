import AbstractRenderer from "~/lib/renderer/abstract-renderer/AbstractRenderer";
import AbstractTexture2DArray from "~/lib/renderer/abstract-renderer/AbstractTexture2DArray";
import ResourceLoader from "~/app/world/ResourceLoader";
import {RendererTypes} from "~/lib/renderer/RendererTypes";
import {Tile3DInstanceType} from "~/lib/tile-processing/tile3d/features/Tile3DInstance";

export const InstanceTextureIdList: Record<Tile3DInstanceType, number> = {
	tree: -1,
	adColumn: 0,
	transmissionTower: 1,
	hydrant: 2,
	trackedCrane: 3,
	towerCrane: 4,
	bench: 5,
	picnicTable: 6,
	busStop: 7,
	windTurbine: 8,
	memorial: 9,
	statueSmall: 10,
	shrubbery: 11,
	utilityPole: 12,
	wire: 13,
	statueBig: 14,
	sculpture: 15,
	/**
	 * 交通信号灯（红绿灯）。
	 * ★ 不走矢量瓦片：目前只由业务设施通道（app/facilities/FacilityInstances.ts）使用，
	 *   在卡塔尔大屏按 mock 经纬度摆到路网上。
	 * ★ 贴图槽位 16 ⇒ 纹理数组层 32(diffuse) / 33(normal)，数组 depth=45 仍有余量。
	 */
	trafficLight: 16,
	streetLight: 17,
	/**
	 * ★2026-09-23：卡塔尔设施台账 11 类设备各一个真实模型（用户提供的 GLB）。
	 * 贴图槽位 18~27 ⇒ 纹理数组层 36~55；数组 depth 因此从 `15 * 3`(45) 提到 `15 * 4`(60)。
	 * 资源与烘焙脚本：`frontend/public/models/<name>/`、`local/脚本/research/ingest_facility_models.py`。
	 */
	cctvCamera: 18,
	plateReaderSign: 19,
	magnetometer: 20,
	microwaveDetector: 21,
	overheadDetector: 22,
	ptzSpotlight: 23,
	inductionLoop: 24,
	feederPillar: 25,
	pointDetector: 26,
	dmsBillboard: 27
};

export default function createInstanceTexture(renderer: AbstractRenderer): AbstractTexture2DArray {
	return renderer.createTexture2DArray({
		width: 512,
		height: 512,
		// ★2026-09-23：id 最大 27 ⇒ 需要 28×2 = 56 层，所以由 15*3(45) 提到 15*4(60)
		depth: 15 * 4,
		anisotropy: 16,
		data: [
			ResourceLoader.get('adColumnDiffuse'),
			ResourceLoader.get('adColumnNormal'),

			ResourceLoader.get('transmissionTowerDiffuse'),
			ResourceLoader.get('transmissionTowerNormal'),

			ResourceLoader.get('hydrantDiffuse'),
			ResourceLoader.get('hydrantNormal'),

			ResourceLoader.get('trackedCraneDiffuse'),
			ResourceLoader.get('trackedCraneNormal'),

			ResourceLoader.get('towerCraneDiffuse'),
			ResourceLoader.get('towerCraneNormal'),

			ResourceLoader.get('benchDiffuse'),
			ResourceLoader.get('benchNormal'),

			ResourceLoader.get('picnicTableDiffuse'),
			ResourceLoader.get('picnicTableNormal'),

			ResourceLoader.get('busStopDiffuse'),
			ResourceLoader.get('busStopNormal'),

			ResourceLoader.get('windTurbineDiffuse'),
			ResourceLoader.get('windTurbineNormal'),

			ResourceLoader.get('memorialDiffuse'),
			ResourceLoader.get('memorialNormal'),

			ResourceLoader.get('statue0Diffuse'),
			ResourceLoader.get('statue0Normal'),

			ResourceLoader.get('shrubberyDiffuse'),
			ResourceLoader.get('shrubberyNormal'),

			ResourceLoader.get('utilityPoleDiffuse'),
			ResourceLoader.get('utilityPoleNormal'),

			ResourceLoader.get('wireDiffuse'),
			ResourceLoader.get('wireNormal'),

			ResourceLoader.get('statue1Diffuse'),
			ResourceLoader.get('statue1Normal'),

			ResourceLoader.get('sculptureDiffuse'),
			ResourceLoader.get('sculptureNormal'),

			ResourceLoader.get('trafficLightDiffuse'),
			ResourceLoader.get('trafficLightNormal'),

			// 槽位 17：路灯（streetLight）—— diffuse 由 GLB 内嵌图集抽出并压平 alpha，normal 为程序化平坦法线
			ResourceLoader.get('streetLightDiffuse'),
			ResourceLoader.get('streetLightNormal'),

			// ★2026-09-23：设施台账 11 类设备的真实模型（槽位 18~27）
			ResourceLoader.get('cctvCameraDiffuse'),
			ResourceLoader.get('cctvCameraNormal'),

			ResourceLoader.get('plateReaderSignDiffuse'),
			ResourceLoader.get('plateReaderSignNormal'),

			ResourceLoader.get('magnetometerDiffuse'),
			ResourceLoader.get('magnetometerNormal'),

			ResourceLoader.get('microwaveDetectorDiffuse'),
			ResourceLoader.get('microwaveDetectorNormal'),

			ResourceLoader.get('overheadDetectorDiffuse'),
			ResourceLoader.get('overheadDetectorNormal'),

			ResourceLoader.get('ptzSpotlightDiffuse'),
			ResourceLoader.get('ptzSpotlightNormal'),

			ResourceLoader.get('inductionLoopDiffuse'),
			ResourceLoader.get('inductionLoopNormal'),

			ResourceLoader.get('feederPillarDiffuse'),
			ResourceLoader.get('feederPillarNormal'),

			ResourceLoader.get('pointDetectorDiffuse'),
			ResourceLoader.get('pointDetectorNormal'),

			ResourceLoader.get('dmsBillboardDiffuse'),
			ResourceLoader.get('dmsBillboardNormal'),
		],
		minFilter: RendererTypes.MinFilter.LinearMipmapLinear,
		magFilter: RendererTypes.MagFilter.Linear,
		wrap: RendererTypes.TextureWrap.Repeat,
		format: RendererTypes.TextureFormat.RGBA8Unorm,
		mipmaps: true
	});
}