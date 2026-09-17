# 养护管理 SaaS（本地化 RAG）V1.1

基于 ProcessOn 思维导图《养护建议模型》需求实现的**多租户道路养护 AI 问答系统**。
全部组件本地部署（大模型/向量库/数据不出内网），RAG 检索增强 + 多租户隔离。

> 工作区目录结构规范见技能 `skills/file-placement-rules/`（新文件必须按该规范放置）。
> **当前状态（2026-09-17）**：两套环境均在线且代码一致 —— ① 本机生产 `maintain-ubuntu`（体检 20/20，DeepSeek 问答 6.1 秒）；② 客户服务器 `121.5.114.184`（CentOS 7 全容器化：8 租户、13.3 万条台账、知识库+案例向量齐备、问答约 14 秒；运维层含体检/备份（本地+共享存储双份）/对账 cron，恢复演练已通过，细目清单价格已回写 BVR）。部署与发布流程见 `docs/部署说明-服务器121.5.114.184.md`。

## 系统架构

```
前端（Vue3 + Vite + Pinia）  页面：病害问答 / 租户管理 / 向量知识库 / 养护规划 /
   │ HTTP + SSE（打字机流式）       细目清单 / 巡查数据（看板·热区地图·病害问诊）/ 成因分析 / 代码生成
后端（FastAPI）
   ├─ ask_pipeline      提问编排（三通道检索→证据分级→提示词→生成；DeepSeek 不可用自动降级本地）
   ├─ retrieval         向量检索（embedding 不可用时降级为结构化+文本通道）
   ├─ price_store       细目清单（租户合同清单 → 公共清单）
   ├─ patrol_store      巡查台账（BVR 同步、类型字典、坑槽日报、看板聚合）
   ├─ cause_*           病害成因分析（分位数阈值 → 程序化特征 → LLM 结构化归因）
   ├─ import_excel      台账导入（清洗→向量化→入库）
   └─ db                元数据（PostgreSQL；SQLite 仅历史）
   │        │              │
Qdrant 向量库   PostgreSQL   Ollama（qwen3:1.7b + bge-m3，dev 可用 qwen3.5:4b）
（服务器模式）   元数据+台账   （本地大模型，11434）
```

## 部署边界（重要）

| 目录 | 是否部署 | 是否入库 | 说明 |
|---|---|---|---|
| `services/` | ✅ 部署 | ✅ | 后端服务（打包 maintain-saas 上传服务器） |
| `frontend/` | ✅ 部署 | ✅ | 前端工程（构建后上传 / npm run build） |
| `docs/` | 🚫 | ✅ | 共享文档（系统说明等） |
| `models/` `data/` `skills/` `assets/` | 🚫 | ✅ | 本地运行时 / 数据源 / 技能 / 资源 |
| `local/` | 🚫 | 🚫 **不入库** | 本地专用：脚本 / 需求 / 文档（git 忽略） |

> 部署时**只需打包 `services/` 与 `frontend/`**，其余全部留在本机。
> `local/` 是本机工作区（启动脚本/运维文档/部署记录），**git 忽略不提交**。
> 服务器上需要重新安装 Ollama/Qdrant 并拉取模型（部署文档在本机 `local/文档/`）。

## 目录结构

```
├── services/                  后端服务（FastAPI + RAG 管线）
│   └── maintain-saas/
│       ├── app/               main.py / config.py / db.py / services/ / prompts/
│       ├── data/              运行时数据（SQLite/向量库/价格清单）
│       ├── scripts/           种子数据 / Excel 模板 / Qdrant 迁移
│       ├── requirements.txt   依赖锁定
│       └── README.md          后端使用文档
├── frontend/                  前端（Vue3）
├── docs/                      仓库文档（系统说明.md 等）
├── data/                      业务数据源（种子/价格表/规范文本）
├── skills/                    Agent 技能库（file-placement-rules 等）
├── centos7-env/               部署参考（CentOS Docker 环境）
├── assets/                    应用图标
└── local/                     ⚠️ 本机工作区（不入库，git 忽略）
    ├── 脚本/                  启动/停止脚本 + 研究工具
    ├── 需求/                  需求原始材料
    └── 文档/                  全部运维文档（部署指南/规范流程/接口文档）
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
npm run dev                        # http://localhost:5174（hash 路由，如 /#/cause）
```

> 系统说明见 `docs/系统说明.md`；生产部署与运维见 `deploy/prod/README.md`；
> 本机运维脚本与部署记录在本机 `local/`（不入库，git 忽略）。

## 核心特性

- **RAG 检索增强**：通用养护规范 + 本租户历史台账 + 规范全文三库检索，回答带引用分数
- **多租户隔离**：每租户独立向量集合，服务端映射，检索层物理隔离
- **本地化**：模型/向量库/数据全本地，数据不出内网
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
  置信度校正 + 明确"无法判断"），输出六段结论与验证建议；**气象/节假日当前为 mock 数据**

## 说明文档索引

| 文档 | 内容 |
|---|---|
| `docs/系统说明.md` | 系统架构、组件版本、端口、数据资源、开发方式 |
| **`docs/部署说明-服务器121.5.114.184.md`** | **目标服务器部署手册：前端/后端/数据库/向量库/模型逐层说明 + 执行清单 + 验收基线 + 长期维护** |
| `docs/部署说明.md` | 从零部署到新机的完整步骤（Docker Compose / 原生 systemd，V1.0 操作手册） |
| `docs/成因分析-实施方案.md` / `docs/成因分析-验收报告.md` | 成因分析的设计、WP 分解、逐项验收证据与生产落地记录 |
| `docs/细目清单模块说明.md` | 价格库数据模型与接口 |
| `docs/速答模式逻辑说明.md` / `docs/问答流式接口-快速接入.md` | 速答梯级与 SSE 接口 |
| `docs/前端页面布局规范.md` | 新页面必须遵守的布局规范 |
| `docs/验收报告-巡查问答样板.md` | 巡查问答样板（hneg）验收记录 |
| `deploy/prod/README.md` | 生产部署与运维规范（环境变量/密钥治理/备份/重启兜底/数据同步） |
| `skills/maintain-saas-dev` / `maintain-saas-deploy` | Agent 技能：开发环境与生产部署执行指南 |

## 技术栈

| 层 | 技术 |
|---|---|
| LLM | Ollama + qwen3:1.7b（生产，CPU 可跑）/ qwen3.5:4b（dev 可选）；云端 DeepSeek v4-flash（可选，自动降级） |
| Embedding | Ollama + bge-m3（1024 维） |
| 向量库 | Qdrant 服务器模式 1.10.1 |
| 元数据 | PostgreSQL 14（dev 5433 / prod 5432；SQLite 仅历史） |
| 后端 | FastAPI（Python 3.12） |
| 前端 | Vue3 + Vite + Pinia + SSE |

## License

私有项目（Private）
