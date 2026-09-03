# 养护管理 SaaS（本地化 RAG）V1.0

基于 ProcessOn 思维导图《养护建议模型》需求实现的**多租户道路养护 AI 问答系统**。
全部组件本地部署（大模型/向量库/数据不出内网），RAG 检索增强 + 多租户隔离。

> 工作区目录结构规范见技能 `skills/file-placement-rules/`（新文件必须按该规范放置）。

## 系统架构

```
前端（Vue3 + Vite + Pinia）
   │ HTTP + SSE（打字机流式）
后端（FastAPI）
   ├─ ask_pipeline  提问编排（双库检索→提示词→生成）
   ├─ import_excel  台账导入（清洗→向量化→入库）
   └─ db            元数据（SQLite / PostgreSQL 双后端）
   │        │              │
Qdrant 向量库   SQLite/PG   Ollama（qwen3.5:4b + bge-m3）
（服务器模式）   租户表      （本地大模型，11434）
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
# 0. 一键启动（dev 环境：Qdrant + Ollama + 后端 + 前端）
local\脚本\启动服务.bat          # local 为本机脚本，不入库

# 手动方式：
# 1. 安装 Ollama 并拉模型
ollama pull qwen3.5:4b
ollama pull bge-m3

# 2. 启动后端（Qdrant 服务器模式 + 元数据库）
cd services\maintain-saas
pip install -r requirements.txt
export QDRANT_MODE=server
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 3. 启动前端
cd frontend
npm install
npm run dev                        # http://localhost:5174
```

> 系统说明见 `docs/系统说明.md`；详细部署文档在本机 `local/文档/`（服务器部署指南/开发部署规范流程等）。

## 核心特性

- **RAG 检索增强**：通用养护规范 + 本租户历史台账双库并行检索，回答带引用分数
- **多租户隔离**：每租户独立向量集合，服务端映射，检索层物理隔离
- **本地化**：模型/向量库/数据全本地，数据不出内网
- **流式输出**：SSE 打字机效果，可停止生成
- **Excel 台账导入**：上传历史台账自动向量化入库
- **造价可信**：只引用本租户历史造价，无匹配则程序按标准单价表计算并强制回写
- **养护规划**：年度养护需求分析 + 项目级规划建议

## 技术栈

| 层 | 技术 |
|---|---|
| LLM | Ollama + qwen3.5:4b（Q4，CPU 可跑） |
| Embedding | Ollama + bge-m3（1024 维） |
| 向量库 | Qdrant 服务器模式（Windows/Linux） |
| 元数据 | SQLite（开发）/ PostgreSQL（生产） |
| 后端 | FastAPI（Python） |
| 前端 | Vue3 + Vite + Pinia + SSE |

## License

私有项目（Private）
