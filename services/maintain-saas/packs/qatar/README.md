# 卡塔尔补充包（`qatar` · v1.0.0）

> 契约见 `../README.md`；内容依据需求文档《病害成因分析模型提示词》**§2.1 卡塔尔知识包**，并引用
> §3.2.2 叠加特征判定阈值、§3.2.4 分析范式切换表、§3.4.2 湿度与结露、§3.4.6 节假日与货车禁行（含 (7) 时变重叠分析）、
> §3.5.1 Sabkha、§3.5.2~3.5.4 盐渍/硫酸盐/地下水、§3.8.2 干旱高温沙漠区归因矩阵、§3.9.2 水—盐耦合、§3.9.3 温度—荷载—老化耦合。

## 1. 适用条件（`applies_when`）

| 项 | 值 |
|---|---|
| `country` | `QA` |
| `climate_type` | `干旱高温沙漠区`（名称与内核 `regions.json` 完全一致） |
| 叠加特征 | 沿海盐渍 + 内陆盐渍 + 陆地盐雾 + 硫酸盐型盐渍 + 氯盐型盐渍 + Sabkha 分布 + 风沙 + 高湿（沿海结露）+ 大温差 + 高地下水位 |
| `priority` | 100（省级/国家级档；内核 0、日历包 50） |
| `parents` | `qa-holiday`（自动补齐，提供 2026/2027 日历、周五/周六周制、MOI 货车禁行三时段） |
| `kind` | `region` |

**不适用**：非卡塔尔路段、非干旱高温沙漠区（如湿润多雨区）——内核 `purity` 与 `forbidden_when` 护栏共同保证不可跨区套用；
本包的 Sabkha 判据**不得**用于湖南，湖南包的膨胀土/岩溶判据**也不得**用于卡塔尔。

**典型适用路段**：距海岸线 ≤50km 的沿海走廊（当前 `profile.distance_to_coast_km` 取 3km，命中陆地盐雾 ≤5km）；
内陆路段须按实际距海岸线距离与当地 Sabkha 分布资料重算 `profile`——**内陆 Sabkha 同样存在风险，不能只排查沿海路段**。

## 2. 数据前提（`requires_data`）

按 §3.2.5「干旱沙漠区必需」映射：`rainfall`（**须事件型**，非分位数）、`temperature`、`diurnal_range`（昼夜温差，必需）、
`humidity`（相对湿度/露点/结露，必需）、`wind_sand`（风速与沙尘日数，必需）、`soil_chemistry`（土壤盐分/硫酸盐/氯离子，必需）、
`groundwater`（地下水位，必需）、`geology`（Sabkha/盐渍分布）、`holiday`（节假日日历与车流等级，必需）、
`hourly_traffic`（**分时段车流/车型构成，必需**——货车禁行时段判定依据）、`maintenance`（养护记录）、
`utility_records`（**管网与施工档案，必需**——Sabkha 溶解水源追溯）。

数据缺失的影响必须写入结论：

| 缺失项 | 影响 |
|---|---|
| `utility_records` | 水—盐耦合方向**无法判断**（管网渗漏是 Sabkha 溶解的主要淡水源） |
| `soil_chemistry` | 硫酸盐／氯离子侵蚀方向无法判断；`profile` 中的盐分值为区级代表值，不可当作实测结果 |
| `hourly_traffic` | 车辙风险可能被高估或低估（无法做路表温度 × 重载的时变重叠分析），须声明精度限制 |
| `humidity` | 「无降雨型水损害」（结露）方向无法判断——注意降雨稀少**不等于**排除水损害 |

`soil_salt_pct` / `soil_chloride_ratio` 等标注「**待实测校准**」的字段为区级代表值，接入本地实测数据后以实测为准（字段级合并规则：实测 > 包校准值 > 内核默认）。

## 3. 文件

| 文件 | 内容 |
|---|---|
| `pack.json` | manifest（id/kind/version/priority/applies_when/parents/requires_data/files） |
| `profile.json` | 区域指标与本地校准值，每项 `{value, source}` |
| `overlays.json` | 10 项叠加特征（`when` 为空＝装载本包即生效） |
| `matrix.json` | 干旱高温沙漠区归因矩阵**整行覆盖**（内核矩阵为湿润区口径，不整表替换内核，按格子 patch 生效） |
| `geology.json` | Sabkha 四机制三条关键事实、硫酸盐与氯离子侵蚀、盐渍土与湿陷性土、地下水位与排水、管网档案 |
| `couplings.json` | 水—盐耦合、温度—荷载—老化耦合（+ 本地补充：高湿携盐耦合） |
| `verification.json` | §2.1.5 专用验证手段 9 条（高 4 / 中 4 / 低 1） |
| `narrative.md` | 供 prompt 的卡塔尔判据摘要 |

## 4. 自检

```bash
cd services/maintain-saas
python scripts/pack_tool.py validate packs/qatar   # 期望：通过（错误 0）
python scripts/pack_tool.py list                   # 期望：清单中出现 qatar@1.0.0
python scripts/pack_tool.py diff _kernel qatar     # 评审用：矩阵格子差异 + 新增验证手段
python scripts/pack_tool.py purity                 # 内核纯净度：不得因本包引入地区专名
```

租户绑定（下次分析即生效，需用户确认后再执行）：

```bash
python scripts/pack_tool.py bind <tenant_code> qatar --priority 100
```

## 5. 维护人

研发组（数据源：需求文档《病害成因分析模型提示词》§2.1 等；气象与地质实测定值待本地项目资料接入后校准）。

## 6. 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| 1.0.0 | 2026-09-17 | 首版：区域画像（年降雨 75mm/雨日 8/夏季 47℃/日温差 24℃/冻融 0/夏季湿度 68%/沙尘日数 45/地下水位 1.5m/SO4²⁻ 0.8%）、10 项叠加特征、17 形态干旱区归因矩阵整行覆盖、Sabkha 地质判据（四机制三事实）、水—盐耦合与温度—荷载—老化耦合、9 条专用验证手段、卡塔尔判据摘要。① 土壤易溶盐 `1.0%`、Cl⁻/SO4²⁻ `2.5`、路表温度 `75℃`、劲度损失 `80%`、路网 `20 年` 等为本地补充值（文档仅给区间或定性描述），已逐项在 `profile.json` 的 `source` 中标注「待实测校准」或取值口径；② 新增第 3 条本地耦合链「高湿携盐耦合」（依据 §2.1.2 第一层「高湿（沿海）」+ §3.4.2 结露阈值，内核 6 类耦合中无对应命名）；③ `matrix.json` 对 §3.8.2 有一处有意从严的口径差异：**突发塌陷的 `rainfall` 取「极弱」**（原表为「中」），理由与判定要求见 `matrix.json.divergence_note`；④ §3.8.2 未列形态（纵向裂缝、龟裂）为补充行，依据 §3.5.1/§3.5.3/§3.5.4 与 §2.1.4。 |
