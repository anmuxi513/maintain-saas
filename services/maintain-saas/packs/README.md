# 补充包（Region Pack）机制与契约

> 目标：**加一个地区 = 加一个目录 + 绑到租户，不改任何内核代码。**
> 内核（判断模型）在 `packs/_kernel/`，只放通用判据；地区专有内容一律放补充包。
> 相关需求：`local/需求/病害成因分析模型v3-需求分析.md`；实现与验收：`docs/成因分析v3-补充包与可视化.md`

---

## 1. 三层结构

```
K0 内核 packs/_kernel/        五步管线骨架 / 统计层 / 输出契约 / 红线校验 / 可视化契约 / 通用判据
K1 包运行时 cause_pack.py     扫描 → 匹配 → 合并（字段级 + 矩阵格子级）→ 冲突留痕 → 注入 prompt
K2 补充包 packs/<id>/         地区判据 / 校准值 / 日历 / 验证手段 / 叙述片段 / 示例
```

**内核纯净度**是可自动校验的：内核文件（`app/services/cause_analysis.py`、`cause_features.py`、`cause_region.py`）
里出现**地区专名**（省/市/国/地名）即判失败 —— `python scripts/pack_tool.py purity`。
通用地质术语（岩溶、膨胀土、红黏土、采空区、Sabkha 等）属内核通用词表，允许出现在内核中。

---

## 2. 包目录契约

```
packs/<pack_id>/
  pack.json          # 必备：manifest（也可用 pack.yaml，需环境有 PyYAML）
  profile.json       # 可选：区域指标与**本地校准值**（实测数据优先于包值）
  overlays.json      # 可选：本区叠加特征（判定条件 + 影响方向）
  matrix.json        # 可选：归因矩阵**格子级覆盖**（{"cells": {"病害": {"轴": "强度"}}}）
  geology.json       # 可选：地层/特殊土判据（名称 + 要点）
  couplings.json     # 可选：本地耦合破坏链（覆盖/补充内核 6 类）
  holidays.json      # 可选：本地日历与荷载节律（按年）
  verification.json  # 可选：本区专用验证手段（priority/method/target）
  narrative.md       # 可选：供 prompt 的叙述片段（判据说明）
  examples/*.md      # 可选：few-shot 示例
  README.md          # 建议：适用条件 / 数据前提 / 维护人 / 变更记录
```

> **格式**：JSON 为准（标准库解析，生产离线镜像无需 PyYAML）；有 PyYAML 的环境也接受 YAML。

---

## 3. manifest（`pack.json`）字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | ✅ | 包标识（唯一），如 `hunan`、`qa-holiday` |
| `name` | ✅ | 中文名 |
| `kind` | ✅ | `kernel` / `region` / `country-policy` / `calendar` / `geology` / `overlay` |
| `version` | ✅ | 语义版本，进入 `engine_version` 留痕 |
| `priority` | | 冲突时用：市州级 200 > 省级 100 > 国家级 50（内核 0） |
| `kernel_compat` | | 内核兼容区间，如 `">=3.0 <4"`；不匹配则拒绝加载 |
| `applies_when` | | 自动匹配条件（未显式绑定时生效）：`country/province/climate_type/overlays/…` |
| `forbidden_when` | | **跨区套用护栏**：命中即拒绝加载（绑定也不例外） |
| `parents` | | 依赖包（自动补齐；缺失会记录到 rejected） |
| `requires_data` | | 数据前提（缺则对应判据标记"未加载"） |
| `files` | | 文件映射（key → 文件名），不写则按约定名探测 |

---

## 4. 加载 / 合并 / 冲突规则

| 步骤 | 规则 |
|---|---|
| ① 选包 | 内核恒定生效；**显式绑定的包不再要求 `applies_when` 命中**（绑定即意图）；未绑定则按 `applies_when` 自动匹配；多命中**全部加载**（并集） |
| ② 护栏 | `forbidden_when` 命中 / `kernel_compat` 不兼容 → 拒绝并记入 `packs_rejected`（结论中可见） |
| ③ 合并 | 字段级：**实测数据 > 包校准值 > 内核默认**；矩阵：**格子级 patch**（只覆盖声明的格子，不整表替换） |
| ④ 冲突 | 同字段多包冲突 → `priority` 高者胜；同优先级 → 更具体者胜（市州 > 省 > 国）；**全部写入 `resolution` 留痕** |
| ⑤ 回溯 | 结论输出 `region_profile.region_package`（生效包+版本）、`calibration_note`（含与实测冲突提示）、`_meta.packs` |

租户绑定表：`tenant_region_pack(tenant_code, pack_id, priority, enabled, note)`；
结论的 `engine_version` 形如 `cause-v3+kernel3.0.0+hunan@1.0.0+cn-holiday@2026`。

---

## 5. 包来源（两级，兼顾保密）

| 来源 | 路径 | 用途 |
|---|---|---|
| 仓库内置 | `services/maintain-saas/packs/`（入库，随镜像发布） | 公开判据（内核、通用地区包） |
| 私有 | 环境变量 `CAUSE_PACK_DIRS`（服务器建议 `/opt/maintain/packs`；本机 `local/packs/`） | 客户保密资料衍生的判据（地质图、采挖档案），**不入库** |

搜索顺序：内置 → `local/packs` → `CAUSE_PACK_DIRS`；同名包后者覆盖前者（客户校准优先）。

---

## 6. 新增一个地区的操作手册（零代码）

```bash
cd services/maintain-saas

# 1) 复制模板（或从 tests/packs/demo-x 起步）
cp -r tests/packs/demo-x packs/<新地区id>

# 2) 改 pack.json：id / name / applies_when / requires_data / priority
#    改 profile.json：本地气候与地质指标（多年平均，注明来源与年份）
#    改 matrix.json：本区与通用判据不同的格子（只写差异，别整表抄）
#    改 verification.json：本区必须做的检测
#    改 narrative.md：本区判据说明（供 prompt）

# 3) 校验
python scripts/pack_tool.py validate packs/<新地区id>

# 4) 绑定到租户（下次分析即生效）
python scripts/pack_tool.py bind <tenant_code> <新地区id> --priority 100

# 5) 复核
curl "http://127.0.0.1:8000/api/v1/cause/region?tenant_code=<tenant>&segment_id=<段>"
curl http://127.0.0.1:8000/api/v1/cause/packs
```

私有/保密包：把包目录拷到 `local/packs/`（本机）或服务器 `/opt/maintain/packs/`，
并确保后端环境变量 `CAUSE_PACK_DIRS` 指向它。

---

## 7. 工具命令（`scripts/pack_tool.py`）

| 命令 | 作用 |
|---|---|
| `list` | 已加载的包、来源、搜索目录、解析错误 |
| `validate <包id或目录>` | manifest 必填、文件引用、内核兼容、日历年份覆盖、profile 类型 |
| `install <目录> --to local\|<绝对路径>` | 安装到私有包目录 |
| `uninstall <包id>` | 从私有目录卸载（内置包受保护） |
| `bind/unbind <租户> <包id>` | 租户绑定/解绑 |
| `diff <包A> <包B>` | 矩阵格子差异 + 新增验证手段（评审用） |
| `purity` | 内核纯净度检查（地区专名 0 命中） |

## 8. 现装包

| 包 | 版本 | kind | 说明 |
|---|---|---|---|
| `_kernel` | 3.0.0 | kernel | 内核：区域判定阈值表（5 类气候区 + 6 条优先级 + 16 项叠加特征）、形态指纹、变量判据与矩阵、置信度分级、6 类耦合机制、可视化契约与红线、通用叙述片段 |
| `hunan` | 1.0.0 | region | **湖南省级包**：省级画像与本地校准值（年降雨 1435.6mm/雨日 160/夏季最高 34℃/日温差 8.5℃/冻融 20 次/年相对湿度 80%）、10 项省级叠加特征（全年型高湿、岩溶、膨胀土、红黏土、软土、采空区、山区不良地质、春融期、雨热同期、雨凇除冰盐）、湖南型地质敏感矩阵、省内 4 条耦合链、12 条专用验证手段、**12 市州速查**；`parents: [cn-holiday]`、`priority: 100` |
| `cn-holiday` | 2026.1 | calendar | **中国节假日与荷载节律**：2026 年 7 个假期 + 6 个调休补班日 + 免费通行范围 + 三窗口 + 共线性控制要点 |
| `qa-holiday` | 2026.1 | calendar | **卡塔尔节假日与荷载节律**：2026/2027 日历、周五/周六周制、MOI 货车禁行三时段、斋月/开斋节/宰牲节/体育日/国庆日/夏季休假季节律 |
| `tests/packs/demo-x` | 1.0.0 | region | **验收夹具**（虚构地区）：证明"加包不改代码"。不属于发布内容 |

**两条生效规则（重要）**
1. **mock/合成数据不得压过包的本地校准值**：气象 `data_source='mock'` 时，区域判定改用包校准值（并在结论中声明）；接入真实数据后自动以实测为准。
2. **包声明的日历对该年份是权威的**：包提供了某年日历时，该年不再使用库里（可能是 mock 的）假期数据，避免"端午/端午节"这类重复与错位。

**当前绑定（dev 库）**：`hneg → hunan(p100)`（绑定后自动带出依赖包 `cn-holiday`）；其他租户未绑定 → 仅内核判据可用。

> 后续地区包（其他省份/国家）按同样契约新增；`qa-holiday` 已就位，卡塔尔地区包待数据接入后补 `profile/geology`。
