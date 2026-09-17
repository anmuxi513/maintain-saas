// 统一 API 前缀（子路径部署时由构建变量覆盖，见 deploy/images/README.md）
//   VITE_API_BASE=/maintain/api/v1  → 完整前缀（含 /v1），供按 `${API_BASE}/xxx` 拼接的模块用
//   VITE_API_ROOT=/maintain/api     → 不含 /v1 的根前缀，供历史写法 `${ROOT}/v1/xxx` 的模块用
export const API_BASE = import.meta.env.VITE_API_BASE || '/api/v1'
export const API_ROOT = import.meta.env.VITE_API_ROOT || '/api'
