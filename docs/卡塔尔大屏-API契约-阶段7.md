# 卡塔尔大屏 API 契约（阶段 7）

> 前端与后端以本文件为唯一契约。实现方不得擅自改动路径、字段名与语义；确需变更必须在交付报告里明确列出。

## 通用约定

- 基址：`/api/v1/qa/`
- 所有接口都接受 `tenant_code`（必填，卡塔尔为 `qa-demo`）与 `lang`（可选，`zh`|`en`|`ar`，缺省 = `zh`）
- `lang` 的解析走既有工具：`app.services.i18n_dict.normalize_lang()`；**缺省不得报错**，非法值回落到 `zh`
- 所有中文/英文/阿拉伯语**展示名**必须经 `public.qa_dict_i18n` 解析，不得硬编码
- 返回一律 JSON；列表接口统一 `{ "total": int, "items": [...] }`
- 分页参数 `limit`（默认 50，上限 500）、`offset`（默认 0）
- 金额单位一律 `QAR`，字段名带 `_amount` 或 `amount`
- 未知 `tenant_code` → 404；缺 `tenant_code` → 422（沿用既有 `_require_tenant`）

### 字典域（`public.qa_dict_i18n.domain`）

| domain | 用途 | 主要 code |
|---|---|---|
| `disease` | 病害类型 | `long` `tran` `mesh` `allg` `spall` `kerb` `poth` `edge` `bled` `depr` `lanedrp` `patc` `ravl` `rut` `shov` `unclassified` |
| `severity` | 病害等级 | `light` `medium` `severe` |
| `plan_type` | 方案型 | `economic` `performance` `longterm` |
| `resource_type` | 资源类 | `material` `machine` `labor` `tool` |
| `unit` | 计量单位 | `m` `m2` `m3` `kg` `t` `pcs` `machine_shift` `person_day` `套` `把` `片` `台` |
| `status` | 工单状态 | `open` `dispatched` `repairing` `repaired` `verified` `closed` |
| `order_type` | 工单类型 | `disease_repair` `routine` `preventive` `overlay` |
| `asset_category` / `asset_sub_category` | 设施分类 | 见库内 |
| `defect_type` | 设施缺陷类型 | 见库内 |
| `alert_type` | 预警类型 | `pci_below_80` `pci_below_70` `pci_below_60` `rapid_decay` |
| `scenario` | 预测情景 | `no_repair` `economic` `performance` `longterm` |
| `edge_type` | 演化边类型 | `default` `repair` |
| `surface_type` `subgrade_type` `drainage_type` `construction_kind` | 成因 6 类取值 | 见库内 |
| `cause_axis` | 成因轴 | `traffic` `climate` `aging` `construction` `drainage` `subgrade` |
| `sla` | SLA 是否超期 | `Yes` `No` |

**解析规则**：字典命中就用字典，未命中回落到数据库原始值（不得填空串）。

---

## 1. `GET /api/v1/qa/road-condition`

三套路况评估列表（口径①病害数量 ②实测 PCI ③LCMS 12 病种综合评分 + 综合分）。

**Query**：`tenant_code`、`road_name`（可选）、`grade`（可选，综合等级 优良中次差之一）、`lang`、`limit`、`offset`

**返回**
```json
{
  "total": 1020,
  "items": [{
    "segment_code": "3588_1", "road_name": "AL_Kassarat",
    "stake_start": "K0+000", "stake_end": "K0+068", "length_m": 68.04,
    "defect_count": 3, "defect_density": 44.09,
    "defect_count_score": 33.2, "pci_measured": 71.5, "pci_score": 71.5,
    "lcms_weighted": 12.0, "lcms_score": 62.1,
    "composite_score": 60.5, "composite_grade": "次",
    "severity": 4, "main_disease": "long", "main_disease_name": "纵向裂缝"
  }],
  "summary": {"grade_dist": {"优": 457, "良": 238, "中": 110, "次": 70, "差": 145},
              "avg_pci": 82.66, "avg_composite": 84.1},
  "model_version": "qc-v1.0"
}
```

## 2. `GET /api/v1/qa/maintenance-history`

养护历史（病害修复 + 整体养护），支持按类型/状态/路/时间过滤。

**Query**：`tenant_code`、`road_name`、`order_type`、`status`、`from`(YYYY-MM-DD)、`to`、`lang`、`limit`、`offset`

**返回**：`{total, items:[{order_no, order_type, order_type_name, source, road_name, segment_code, stake_start, stake_end, length_m, defect_count, main_disease, main_disease_name, plan_code, plan_name, plan_type, plan_type_name, quantity, unit, amount, currency, status, status_name, priority, crew, org_name, plan_date, dispatch_time, finish_time, accept_time, pci_before, pci_after, pqi_before, pqi_after, item_count, flow_count}], summary:{type_dist, status_dist, total_amount}}`

## 3. `GET /api/v1/qa/maintenance-order`

**Query**：`tenant_code`、`order_no`（必填）、`lang`

**返回**
```json
{
  "order": { …同 2 的 item 结构… },
  "flow": [{"seq":1,"operate_type":2,"operate_name":"任务派发","handler_type":"1",
            "handler_name":"Ashghal-Maint-A1","handle_result":null,"remark":"派发",
            "operate_time":"2025-08-04T08:12:00Z"}],
  "items": [{"defect_risk_id":"…","defect_type":"long","defect_type_name":"纵向裂缝",
             "severity":"medium","severity_name":"中等","stake":"K1+250",
             "method":"改性沥青灌缝","quantity":17.5,"unit":"m","unit_cost":16.92,
             "amount":296.1,"repaired_at":"…","before_image":"…","after_image":"…"}],
  "cost": {"direct_amount": 1234.56, "indirect_amount": 222.22, "total_amount": 1456.78,
           "material_amount": 100.0, "machine_amount": 200.0, "labor_amount": 300.0,
           "tool_amount": 50.0, "indirect_rate": 0.18},
  "resources": {
    "material": [{"resource_name":"改性沥青密封胶","spec":"…","unit":"kg",
                  "unit_rate":4.8,"quantity":123.4,"amount":592.3}],
    "machine":  [ … ], "labor": [ … ], "tool": [ … ]
  }
}
```
> `resources` 的四类**必须全部存在**（需求文档第 127 行：工具、器械、材料、人力）。空类返回 `[]`，不得省略键。

## 4. `GET /api/v1/qa/plan-resources`

**Query**：`tenant_code`、`plan_code`（必填）、`lang`
**返回**：`{plan:{plan_code, plan_name, plan_type, plan_type_name, disease_code, disease_name, method, unit, unit_cost, durability_years, pci_gain, decay_per_year}, resources:{material:[…],machine:[…],labor:[…],tool:[…]}, cost:{material_amount,machine_amount,labor_amount,tool_amount,unit_cost}}`

## 5. `GET /api/v1/qa/plan-cost`

三型方案对比。**Query**：`tenant_code`、`disease_code`（可选）、`lang`
**返回**：`{total, items:[{plan_code, plan_name, plan_type, plan_type_name, disease_code, disease_name, unit, unit_cost, durability_years, pci_gain, decay_per_year, material_share, machine_share, labor_share, tool_share, resource_count}]}`

## 6. `GET /api/v1/qa/facility/inventory`

设施盘点。**Query**：`tenant_code`、`category`、`sub_category`、`road_name`、`lang`、`limit`、`offset`
**返回**：`{total, items:[{asset_code, category, category_name, sub_category, sub_category_name, name, road_name, stake, longitude, latitude, defect_count, municipality, data_source}], summary:{by_category:[{category, category_name, count}], by_sub_category:[…], by_road:[…]}}`

## 7. `GET /api/v1/qa/facility/status`

设施状态监控。**Query**：`tenant_code`、`road_name`、`status`、`device_type`、`lang`、`limit`、`offset`
**返回**：`{total, items:[{device_code, device_type, device_type_name, function_group, road_name, stake, status, status_name, open_defect_count, sla_breach_count, uptime_pct_30d, mtbf_hours, last_event_time, provider, data_source}], summary:{status_dist:{normal:…,warning:…,fault:…,offline:…}, by_type:[{device_type, device_type_name, count}]}}`

## 8. `GET /api/v1/qa/facility/links`

**特殊设施数据链接集合**（需求文档第 67~89 行）。**Query**：`tenant_code`、`device_type`（可选，不传则返回全部类别）、`lang`

**返回**（每一类都返回 `device_type` / `device_type_name` / `title` / `items`）
```json
{
  "groups": [
    {"device_type":"StreetLight Pole","device_type_name":"路灯杆","group":"light",
     "metric":"light_on_count","metric_name":"亮灭次数",
     "items":[{"device_code":"DEV-280048","road_name":"AL_Kassarat","stake":"K1+250",
               "status":"warning","summary":"近 30 天累计亮灭 68 次 / 耗电 3.8 kWh",
               "series":[{"ts":"2026-04-19T23:00:00Z","value":6}], "unit":"次/日"}]},
    {"device_type":"StreetLight FeederPillar","group":"power","metric":"power_kwh", …},
    {"device_type":"Induction Loop","group":"traffic","metric":"volume", …},
    {"device_type":"Magnetometer Detection System","group":"traffic","metric":"volume", …},
    {"device_type":"Microwave Vehicle Detection System","group":"traffic","metric":"volume", …},
    {"device_type":"Overhead Vehicle Detection System","group":"traffic","metric":"volume", …},
    {"device_type":"CCTV Camera","group":"camera","stream_url":"/static/qa-cctv/….jpg", …},
    {"device_type":"Pan Tilt Zoom CCTV Camera","group":"camera","ptz_capable":true,
     "preset_count":6, …},
    {"device_type":"License Plate Reader","group":"plate",
     "recent_plates":[{"plate":"12345","plate_country":"QA","vehicle_type":"car",
                       "lane":2,"speed_kmh":68.4,"confidence":0.97,
                       "recognize_time":"2026-04-19T23:58:00Z"}], …}
  ]
}
```
**硬性要求**
- 车流类 4 类（Induction Loop / Magnetometer / Microwave / Overhead）**都要出现**，各自带 `series`
- CCTV 与 PTZ 必须返回 `stream_url`（No-Auth，指向后端静态目录）
- PTZ 必须带 `ptz_capable=true` 且 `preset_count>0`
- 车牌识别必须返回 `recent_plates`，**按时间倒序取最近 20 条**
- 每类的 `items` 最多返回 20 个设备（避免响应过大）

## 9. `GET /api/v1/qa/facility/device`

**Query**：`tenant_code`、`device_code`（必填）、`lang`
**返回**：`{device:{…台账…}, telemetry:{metric:[{ts,value,unit}]}, events:[{event_type,event_type_name,severity,event_time,detail}], recent_plates:[…]}`

## 10. `GET /api/v1/qa/cause/features`

成因分析 6 轴（雷达图数据源）。**Query**：`tenant_code`、`segment_code`（可选）、`road_name`（可选）、`lang`、`limit`、`offset`

**返回**
```json
{
  "total": 1020,
  "items": [{
    "segment_code":"3588_1","road_name":"AL_Kassarat","stake_start":"K0+000",
    "pci_measured":71.5,"defect_count":3,"cause_score":62.4,"main_cause":"drainage",
    "main_cause_name":"排水条件",
    "axes":[{"axis":"traffic","axis_name":"交通流量","factor":0.62,"weight":0.22,"contrib":0.1364},
            {"axis":"climate","axis_name":"气候环境","factor":0.41,"weight":0.15,"contrib":0.0615},
            {"axis":"aging","axis_name":"材料老化","factor":0.78,"weight":0.20,"contrib":0.156},
            {"axis":"construction","axis_name":"历史施工","factor":0.55,"weight":0.15,"contrib":0.0825},
            {"axis":"drainage","axis_name":"排水条件","factor":0.83,"weight":0.16,"contrib":0.1328},
            {"axis":"subgrade","axis_name":"路基结构","factor":0.44,"weight":0.12,"contrib":0.0528}],
    "raw": { "aadt": 11000, "heavy_ratio": 0.12, … },
    "model_version":"cause-qa-v1.0",
    "calibrated_to":"measured_pci"
  }],
  "axis_meta":[{"axis":"traffic","axis_name":"交通流量","weight":0.22}, …6 条…]
}
```
> `axes` **必须正好 6 条且顺序固定**（traffic, climate, aging, construction, drainage, subgrade）——雷达图直接按序绘制。

## 11. `GET /api/v1/qa/cause/datasets`

6 类数据集概览。**Query**：`tenant_code`、`road_name`（可选）、`lang`
**返回**：`{datasets:[{"key":"traffic","name":"交通流量数据","source":"qa_traffic_daily","rows":240,"window":{"from":"2026-03-21","to":"2026-04-19"},"stats":[{…}],"samples":[…]}, …6 条…]}`

## 12. `GET /api/v1/qa/predict`

**Query**：`tenant_code`、`segment_code`（可选）、`road_name`（可选）、`lang`、`limit`、`offset`
**返回**：`{total, items:[{"segment_code","road_name","stake_start","pci_now","treatment_indicated", "series":{"no_repair":[{"month_offset":0,"predict_month":"2026-04-01","pci":71.5,"rqi":92.4,"pqi":79.9}, …37 条…], "economic":[…],"performance":[…],"longterm":[…]},"pci_at_36":{"no_repair":…,"economic":…,"performance":…,"longterm":…}}], "scenarios":[{"scenario":"no_repair","scenario_name":"不修复（自然劣化）"}, …4 条…]}`

## 13. `GET /api/v1/qa/predict/alerts`

**Query**：`tenant_code`、`road_name`、`alert_level`、`alert_type`、`lang`、`limit`、`offset`
**返回**：`{total, items:[{segment_code, road_name, stake_start, alert_type, alert_type_name, alert_level, trigger_month, trigger_date, pci_at_trigger, pci_now, recommended_plan, recommended_plan_name, recommended_by, defect_count, remark}], summary:{by_level, by_type}}`

## 14. `GET /api/v1/qa/disease-evolution`

未修复病害演化预测。**Query**：`tenant_code`、`risk_id`（可选）、`road_name`（可选）、`lang`、`limit`、`offset`
**返回**：`{total, items:[{defect_risk_id, segment_code, road_name, stake, severity, severity_name, current_disease, current_disease_name, chain:[{seq, from_disease, from_disease_name, to_disease, to_disease_name, edge_type, edge_type_name, probability, expected_month, expected_date, trigger}]}]}`

## 15. `GET /api/v1/qa/road-segments`

**地球屏路网层数据源**（`qa_road_segment` 的几何 + 路况）。**Query**：`tenant_code`、`road_name`（可选）、`lang`

**返回**
```json
{
  "total": 1020,
  "items": [{
    "segment_code": "3588_1", "road_name": "AL_Kassarat", "road_name_ar": "شارع الكسارات",
    "stake_start": "K0+000", "stake_end": "K0+068", "length_m": 68.04,
    "road_start_m": 0.0, "road_end_m": 68.04, "is_branch": false,
    "highway": "tertiary", "width_m": 3.36, "survey_date": "2026-04-05",
    "pci": 71.5, "iri": 1.45, "rut": 2.41,
    "composite_score": 60.5, "composite_grade": "次", "defect_count": 3,
    "coordinates": [[51.437957, 25.186728], [51.437602, 25.187248]],
    "centroid_lon": 51.437779, "centroid_lat": 25.186988,
    "start_lon": 51.437957, "start_lat": 25.186728,
    "end_lon": 51.437602, "end_lat": 25.187248
  }],
  "roads": [{"road_name": "AL_Kassarat", "road_name_ar": "شارع الكسارات", "segment_count": 121,
             "mainline_len_m": 2961.0, "avg_pci": 71.5, "defect_count": 479}]
}
```
> `coordinates` 是 `[经度, 纬度]` 数组（WGS84）。**不要返回 WKT**，前端要直接画。
> 支线（`is_branch=true`）也要返回，前端需要它把路网画完整。

## 16. `GET /api/v1/qa/facility/points`

**地球屏设施/设备点层**。**Query**：`tenant_code`、`device_type`（可选）、`lang`

**返回**：`{total, items:[{device_code, device_type, device_type_name, function_group, road_name, stake, longitude, latitude, status, open_defect_count}]}`

---

## 实现约束（必须遵守）

1. **不得改动既有接口**的路径、参数、返回结构；只允许新增 `/api/v1/qa/*`。
2. **不得修改** `frontend/src/globe3d/**`（引擎内部）。
3. 数据库只读这些表（不改结构、不写数据）：`qa_road_segment` `qa_road_condition` `qa_treatment_catalog` `qa_maintenance_order` `qa_maintenance_flow` `qa_maintenance_item` `qa_order_resource` `qa_plan_cost` `qa_plan_resource` `qa_facility_device` `qa_facility_status` `qa_device_telemetry` `qa_device_event` `qa_plate_record` `qa_cctv_channel` `qa_cause_feature` `qa_climate_daily` `qa_traffic_daily` `qa_material_age` `qa_construction_history` `qa_drainage` `qa_subgrade` `qa_predict_index` `qa_predict_alert` `qa_disease_evolution` `qa_evolution_graph` `qa_dict_i18n` `qa_asset` `qa_asset_defect` `qa_manual_inspection` `patrol_risk_point` `pavement_quality`
   —— **若发现契约里有字段在库中不存在，不要擅自改库，直接报出来。**
4. DSN 走既有 `app.db`，不要新写连接。
5. 新增接口必须自带 `?lang=` 支持；三语缺失时回落到 zh，**不得返回空串**。
