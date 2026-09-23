/**
 * 业务设施模型（3D 地图上的养护设施/机械）· 占位数据 + 推送入口
 *
 * ★★ 这是**最小验证用**的占位数据：经纬度是编的，模型是引擎自带的 GLB（塔吊/履带吊/杆件…），
 *    **换真实数据时只改 `FACILITY_PLACEHOLDERS` 这一个数组**，其余代码一行不动：
 *      · 真实模型：把 .glb 放进 frontend/public/models/<名>/，在
 *        src/globe3d/resources/resources.json 登记，并在
 *        src/globe3d/app/render/textures/createInstanceTexture.ts 的 InstanceTextureIdList 里给槽位；
 *      · 真实坐标：从后端接口取（病害/路段/设施表里的 lat/lon 字段直接照搬）。
 *
 * 模型 — 业务语义对应（占位阶段先用引擎已有资产顶上）：
 *   towerCrane        塔吊            → 养护机械（起重类）
 *   trackedCrane      履带吊           → 养护机械（土方/吊装）
 *   utilityPole       电线杆           → 监控杆 / 情报板杆
 *   transmissionTower 输电塔           → 高压铁塔
 *   busStop           公交站台         → 养护站/工区岗亭
 *   bench             长椅             → 路侧休憩设施
 *   hydrant           消防栓           → 沿线附属设施
 *   adColumn          广告柱           → 标志柱
 *   shrubbery         灌木             → 绿化
 *   windTurbine       风机             → 风光互补供电杆
 */
import { clearGlobeFacilities, getGlobeFacilityState, setGlobeFacilities } from '../../globe3d/bridge/globeBridge'

/** 占位数据的中心点：与 bridge 里 DEFAULT_START_POSITION 一致（湖南·长沙默认视角） */
export const FACILITY_CENTER = { lat: 28.2282, lon: 112.9388 }

/**
 * 占位设施列表。
 * 坐标偏移量级：纬度 0.0005° ≈ 55m；经度 0.0005°（北纬 28°）≈ 49m。
 * 为了在不转动相机的情况下就能看到，**故意摆成一个环**（北/东/南/西都有）。
 */
export const FACILITY_PLACEHOLDERS = [
  // —— 北侧（相机默认朝北，正对画面）——
  { featureId: 'YH-001', model: 'towerCrane', lat: FACILITY_CENTER.lat + 0.00075, lon: FACILITY_CENTER.lon + 0.0002, scale: 1 },
  { featureId: 'YH-002', model: 'utilityPole', lat: FACILITY_CENTER.lat + 0.00050, lon: FACILITY_CENTER.lon - 0.0003, scale: 1 },
  { featureId: 'YH-003', model: 'trackedCrane', lat: FACILITY_CENTER.lat + 0.00040, lon: FACILITY_CENTER.lon + 0.0006, scale: 1 },
  // —— 东侧 ——
  { featureId: 'YH-004', model: 'busStop', lat: FACILITY_CENTER.lat + 0.00008, lon: FACILITY_CENTER.lon + 0.00075, scale: 1 },
  { featureId: 'YH-005', model: 'adColumn', lat: FACILITY_CENTER.lat - 0.00020, lon: FACILITY_CENTER.lon + 0.00060, scale: 1 },
  // —— 南侧 ——
  { featureId: 'YH-006', model: 'transmissionTower', lat: FACILITY_CENTER.lat - 0.00055, lon: FACILITY_CENTER.lon + 0.00010, scale: 1 },
  { featureId: 'YH-007', model: 'hydrant', lat: FACILITY_CENTER.lat - 0.00035, lon: FACILITY_CENTER.lon - 0.00045, scale: 1 },
  // —— 西侧 ——
  { featureId: 'YH-008', model: 'bench', lat: FACILITY_CENTER.lat - 0.00005, lon: FACILITY_CENTER.lon - 0.00070, scale: 1 },
  { featureId: 'YH-009', model: 'shrubbery', lat: FACILITY_CENTER.lat + 0.00022, lon: FACILITY_CENTER.lon - 0.00062, scale: 1 },
  // —— 稍远一个（约 220m，验证缩放/远处不丢）——
  { featureId: 'YH-010', model: 'windTurbine', lat: FACILITY_CENTER.lat + 0.00150, lon: FACILITY_CENTER.lon - 0.00120, scale: 1 }
]

/** 把占位设施推给引擎（幂等：重复调用 = 替换） */
export const pushPlaceholderFacilities = async () => {
  return setGlobeFacilities(FACILITY_PLACEHOLDERS)
}

/** 清空（切租户/排查用） */
export const clearFacilities = clearGlobeFacilities

/** 读数（验证用） */
export const readFacilityState = getGlobeFacilityState
