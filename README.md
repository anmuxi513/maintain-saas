# 养护管理 SaaS（多租户道路养护 AI 决策平台）V2.1.0

基于 ProcessOn 思维导图《养护建议模型》需求实现的**多租户道路养护 AI 问答与决策系统**。
全部组件本地部署（大模型 / 向量库 / 数据不出内网），RAG 检索增强 + 多租户隔离 +
**卡塔尔示范大屏（三维地图 + AI 病害/设施/人工巡检）**。

> 工作区目录结构规范见技能 `skills/file-placement-rules/`（新文件必须按该规范放置）。
> **本版状态（2026-09-24 · V2.1.0）**：
> ① 客户测试环境 `121.5.114.184`（`https://bvr-test.xiangsu.work/maintain/`）持续在线，8 租户 / 13.3 万条台账 /
> 知识库与案例向量齐备；运维层含体检、备份（本地 + 共享存储双份）、对账 cron，恢复演练已通过。
> ② 本机开发环境 PG 5433 + Qdrant 6335 + 后端 8000 + 前端 5174（局域网 `http://<内网IP>:5174`）。
> ③ **养护决策大屏（唯一地址 `/#/screen`）**：全站只有一个大屏路由、**不带任何 query 参数**
> （第七轮口径：租户由后台切换器决定，不再用 URL 传参）。内容 = 卡塔尔示范数据：
> 1,020 段路网 / 8 条路 / 563 个 AI 病害点 / 438 台设施（288 盏路灯 3D 实例化）/
> 339 条人工巡检（**405 张现场照片 + 逐张 AI 视觉分析**）；旧地址 `/#/globe`、`/#/qatar`
> 自动重定向到 `/#/screen`，老书签不失效。
> 部署与发布流程见 `docs/部署说明-服务器121.5.114.184.md`；版本变更见 `CHANGELOG.md`。

## 系统架构

```
前端（Vue3 + Vite + Pinia + ECharts + Element Plus）
   │  页面：病害问答 / 租户管理 / 向量知识库 / 养护规划 / 细目清单 / 巡查数据
   │        / 成因分析 / 代码生成 / 三维大屏（G55 主系统 · 卡塔尔示范）
   │ HTTP + SSE（打字机流式）
后端（FastAPI）
   ├─ ask_pipeline      提问编排（三通道检索→证据分级→提示词→生成；DeepSeek 不可用自动降级本地）
   ├─ retrieval         向量检索（embedding 不可用时降级为结构化+文本通道）
   ├─ price_store       细目清单（租户合同清单 → 公共清单）
   ├─ patrol_store      巡查台账（BVR 同步、类型字典、坑槽日报、看板聚合）
   ├─ cause_*           病害成因分析（分位数阈值 → 程序化特征 → LLM 结构化归因）
   ├─ qa_store          卡塔尔示范大屏数据层（26 个 /qa/* 接口：路网/病害/设施/人工巡检/LCMS/预测）
   ├─ import_excel      台账导入（清洗→向量化→入库）
   └─ db                元数据（PostgreSQL；SQLite 仅历史）
   │        │              │
Qdrant 向量库   PostgreSQL   Ollama（qwen3:1.7b + bge-m3，dev 可用 qwen3.5:4b）
（服务器模式）   元数据+台账   （本地大模型，11434）
```

三维大屏（WebGL 引擎）为**全局单例**：`App.vue` 常驻挂载 `GlobeView`，全屏路由
（`meta.fullscreen`）下由各屏的 HUD 组件把引擎 `#canvas` 搬进自己的地图宿主。
全站只有**一个**大屏路由 `/#/screen`（`meta.fullscreen = true`），
`/`、`/globe`、`/qatar` 与未匹配路径全部重定向到它。

## 部署边界（重要）

| 目录 | 是否部署 | 是否入库 | 说明 |
|---|---|---|---|
| `services/` | ✅ 部署 | ✅ | 后端服务（打包 maintain-saas 上传服务器） |
| `frontend/` | ✅ 部署 | ✅ | 前端工程（构建后上传 / npm run build） |
| `docs/` | 🚫 | ✅ | 共享文档（系统说明 / 数据口径 / 各轮改版需求） |
| `deploy/` | 🚫 | ✅ | 部署编排（dev compose / prod 规范 / 运维脚本 / 建库 SQL） |
| `data/` `models/` `skills/` `assets/` | 🚫 | ✅ | 数据源 / 本地运行时 / 技能 / 资源 |
| `local/` | 🚫 | 🚫 **不入库** | 本地专用：脚本 / 需求 / 文档 / 凭据（git 忽略） |

> 部署时**只需打包 `services/` 与 `frontend/`**，其余全部留在本机。
> `local/` 是本机工作区（启动脚本 / 运维文档 / 部署记录 / 凭据），**git 忽略不提交**。
> 服务器上需要重新安装 Ollama/Qdrant 并拉取模型（部署文档在本机 `local/文档/`）。

## 目录结构

```
├── services/                  后端服务（FastAPI + RAG 管线）
│   └── maintain-saas/
│       ├── app/               main.py / config.py / db.py / services/ / prompts/
│       │   └── static/        qa-cctv（CCTV 快照）/ qa-manual（人工巡检现场照片）
│       ├── data/              运行时数据（SQLite/向量库/价格清单）
│       ├── scripts/           种子数据 / Excel 模板 / Qdrant 迁移
│       ├── requirements.txt   依赖锁定
│       └── README.md          后端使用文档
├── frontend/                  前端（Vue3）
│   └── src/
│       ├── globe3d/           三维引擎（Streets GL 派生，全局单例）
│       ├── components/qatardemo/  卡塔尔示范大屏（HUD + 12 个子组件）
│       ├── components/globe/  主系统大屏（useCockpit / GlobeHud）
│       └── i18n/views/qatarDemo.js  大屏三语词条（zh/en/ar）
├── docs/                      仓库文档（系统说明 / 数据口径 / 各轮改版需求）
├── deploy/                    部署编排（dev / prod / images / ops / qa 建库 SQL）
├── data/                      业务数据源（种子/价格表/规范文本）
├── skills/                    Agent 技能库（dev / deploy / db / 各专项）
├── centos7-env/               部署参考（CentOS Docker 环境）
├── assets/                    应用图标
└── local/                     ⚠️ 本机工作区（不入库，git 忽略）
```

## 快速开始

```bash
# 0. 一键启动（dev 环境：dev PG/Qdrant 容器 + Ollama + 后端 + 前端）
local\脚本\启动开发服务.bat      # 纯 ASCII 壳 → dev_up.ps1（含就绪轮询/进度/日志）
                                # 后端/前端为**后台静默**（无 cmd 窗口），输出见 local\backup\dev_*.log
local\脚本\停止服务.bat          # 停 dev；默认不停 Ollama（生产也依赖它）

# 手动方式：
# 1. 安装 Ollama 并拉模型（生产固定 qwen3:1.7b；dev 可用 qwen3.5:4b）
ollama pull qwen3:1.7b
ollama pull bge-m3

# 2. 启动 dev 数据容器（PG 5433 + Qdrant 6335）
docker compose -f deploy\dev\docker-compose.dev.yml up -d

# 3. 启动后端（连 dev；需要 DeepSeek/编码专家时注入 local\secrets\*.env 的 CODER_API_KEY）
cd services\maintain-saas
pip install -r requirements.txt
export QDRANT_MODE=server QDRANT_URL=http://127.0.0.1:6335
export DB_URL=postgresql://maintain:maintain123@127.0.0.1:5433/maintain
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 4. 启动前端
cd frontend
npm install
npm run dev                        # http://localhost:5174（hash 路由）
```

**入口地址**

| 入口 | 地址 |
|---|---|
| **养护决策大屏（唯一地址）** | `http://localhost:5174/#/screen` |
| 局域网演示 | `http://<本机内网IP>:5174/#/screen` |
| 旧大屏地址（自动跳转） | `/#/globe`、`/#/qatar` → `/#/screen` |
| 后台与业务页 | `http://localhost:5174/#/chat`、`/#/cause`、`/#/patrol` 等 |
| 后端接口文档 | `http://localhost:8000/docs` |

> 大屏地址**不带参数**：读哪个租户的数据由后台的租户切换器决定（写入 localStorage），
> 大屏进入时按当前租户取数。现阶段所有租户都先展示卡塔尔那套数据
> （实现见 `frontend/src/views/GlobeView.vue` 的 `bootQatarDemo()`）。

> 系统说明见 `docs/系统说明.md`；生产部署与运维见 `deploy/prod/README.md`；
> 本机运维脚本与部署记录在本机 `local/`（不入库，git 忽略）。

## 核心特性

- **RAG 检索增强**：通用养护规范 + 本租户历史台账 + 规范全文三库检索，回答带引用分数
- **多租户隔离**：每租户独立向量集合，服务端映射，检索层物理隔离
- **本地化**：模型 / 向量库 / 数据全本地，数据不出内网
- **流式输出**：SSE 打字机效果，可停止生成
- **★ 优雅降级（不会因云端/模型问题不可用）**：DeepSeek 无 Key / 失效 / 超时 → 自动改用本地模型并标注；
  embedding 不可用 → 检索自动走结构化+文本通道；两者都不可用时返回可读提示而非网络错误
- **Excel 台账导入**：上传历史台账自动向量化入库
- **造价可信**：程序算价（租户案例价 → 租户合同清单 → 公共清单），LLM 只出方案不出价
- **养护规划**：年度养护需求分析 + 项目级规划建议
- **细目清单（价格库）**：公共清单 + 租户合同清单，树形浏览 / Excel 导入导出 / 批量改价 / 导入预览
- **巡查数据**：BVR 台账接入（只读）→ 巡查看板 / 热区地图 / 病害一键问诊 / 坑槽日报 / 类型字典覆盖率
- **★ 病害成因分析**：按《病害成因分析模型提示词》实现——程序化特征（滞后扫描+前移检伪、事件对齐、
  水荷耦合、养护 ±20m 匹配、阈值敏感性、时间可信度）+ LLM 结构化归因（严格 JSON + schema 校验 +
  置信度校正 + 明确"无法判断"），输出六段结论与验证建议

### ★ 养护决策大屏（V2.1.0 主体，唯一路由 `/#/screen`）

- **三维路网**：1,020 个路段几何（实测 62.91 km）+ 8 条规范路名；按数据上色（不用透明色遮蔽）
- **病害**：563 个 AI 病害点（按病种/严重度上色）+ 桩号病害曲线 + 百米桩切分方案
- **设施**：438 台设备台账、11 类真实 GLB 模型，**288 盏路灯按真实经纬度三维实例化**；
  设施只保留 3D 渲染（不再叠加 2D 贴地点）
- **人工巡检**：339 条巡检记录 + **405 张现场照片**（`/static/qa-manual/`）+
  **逐张 AI 视觉分析**（DeepSeek 视觉模型识别病害类型 / 严重程度 / 置信度 / 描述 / 建议处置，三语）
- **分析方法链**：AI 病种归一 → 成因雷达（参考站点病种成因，缺失回落路段六轴因子）→ 三型处置方案
- **多语言**：中 / 英 / 阿三语实时切换（接口按 `lang` 返回已本地化字段，界面零中文残留）
- **数据真实性口径**（演示话术必须遵守）：天气 / 交通 / CCTV 为生成或静态快照，非实时；
  照片按病害类型匹配而非坐标定位，界面同时给出匹配等级与距离；无数据一律显示「—」，不填 0

## 版本历史

| 版本 | 主题 | 说明 |
|---|---|---|
| **V2.1.0** | **卡塔尔示范大屏（六轮改版）+ ECharts/Element Plus 图表体系 + AI 视觉分析 + 运维/数据库技能** | 见 `CHANGELOG.md` |
| V2.0.0 | 造价确定性计算与统一输出格式 | 程序算价、统一输出结构 |
| V1.1.0 | JTG/T 5310-2026 落地 | 知识库升级 + 规范全文兜底检索 |
| V1.0.0 | 首个可用版本 | 多租户 RAG 问答 + 台账导入 + 细目清单 |

## 说明文档索引

| 文档 | 内容 |
|---|---|
| `CHANGELOG.md` | **版本变更记录（按版本列新增/修复/口径变更）** |
| `docs/系统说明.md` | 系统架构、组件版本、端口、数据资源、开发方式 |
| **`docs/部署说明-服务器121.5.114.184.md`** | **目标服务器部署手册：前端/后端/数据库/向量库/模型逐层说明 + 执行清单 + 验收基线** |
| `docs/数据库总览.md` | 库/表/状态/风险总览（不含口令） |
| `docs/卡塔尔演示大屏-需求分析.md` | 卡塔尔示范大屏的 40 条原始需求与口径决策 |
| `docs/卡塔尔演示大屏-改版需求-第二~六轮.md` | 六轮改版的需求、设计与验收清单（第六轮 = 人工巡检照片 + AI 视觉分析） |
| `docs/卡塔尔大屏-数据字典与口径说明.md` | 卡塔尔数据字段、单位、口径与数据真实性分级（A/B/C/D） |
| `docs/卡塔尔演示大屏-前端实施简报.md` | 前端 `data-role` 锚点表与 `window.__qatarDemo` 句柄契约 |
| `docs/大屏地图内容清单.md` | 三维地图图层内容清单与引擎能力边界 |
| `docs/成因与造价的统一口径.md` / `docs/成因分析v3-补充包与可视化.md` | 成因分析与造价的口径与可视化规范 |
| `docs/细目清单模块说明.md` | 价格库数据模型与接口 |
| `docs/速答模式逻辑说明.md` / `问答流式接口-快速接入.md` | 速答梯级与 SSE 接口 |
| `docs/前端页面布局规范.md` | 新页面必须遵守的布局规范 |
| `deploy/prod/README.md` | 生产部署与运维规范（环境变量/密钥治理/备份/重启兜底/数据同步） |
| `skills/maintain-saas-dev` / `-deploy` / `-deploy-test` / `-db` | Agent 技能：开发环境 / 生产部署 / 测试环境一键发布 / 数据库运维 |

## 技术栈

| 层 | 技术 |
|---|---|
| LLM | Ollama + qwen3:1.7b（生产，CPU 可跑）/ qwen3.5:4b（dev 可选）；云端 DeepSeek v4-flash（可选，自动降级） |
| 视觉分析 | DeepSeek 兼容接口 `deepseek-flash`（图片输入：病害类型/严重度/置信度/三语描述） |
| Embedding | Ollama + bge-m3（1024 维） |
| 向量库 | Qdrant 服务器模式 1.10.1 |
| 元数据 | PostgreSQL 14（dev 5433 / prod 5432 / 测试 121.5.114.184:5432；SQLite 仅历史） |
| 后端 | FastAPI（Python 3.12） |
| 前端 | Vue3 + Vite 8 + Pinia + Vue Router + ECharts 5.6 + Element Plus 2.14 + SSE |
| 三维 | Streets GL 派生引擎（WebGL2 / 瓦片 Worker / 实例化渲染） |

## License

私有项目（Private）
