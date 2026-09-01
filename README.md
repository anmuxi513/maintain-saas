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

## 目录结构（分类整理版）

```
├── services/                  后端服务（FastAPI + RAG 管线）
│   └── maintain-saas/
│       ├── app/
│       │   ├── main.py        API 入口
│       │   ├── config.py      配置中心（环境变量可覆盖）
│       │   ├── db.py          元数据层（SQLite/PG 双后端）
│       │   ├── services/      核心服务（embed/retrieval/ask_pipeline/import_excel/price/planning）
│       │   └── prompts/       系统提示词（RAG 硬性规则）
│       ├── data/              运行时数据（SQLite/向量库/价格清单/模板）
│       ├── scripts/           种子数据 / Excel 模板 / Qdrant 迁移
│       └── README.md          后端使用文档
├── frontend/                  前端（Vue3）
│   ├── src/views/             病害问答 / 知识库 / 向量知识库 / 养护规划 / 细目清单
│   ├── src/stores/            chat(SSE) / tenant
│   └── README.md              前端使用文档
├── models/                    本地运行时（不入库）
│   ├── ollama/                Ollama 便携版（LLM + 向量模型）
│   └── qdrant/                Qdrant 服务端 + 向量数据
├── data/                      业务数据源（入库）
│   ├── 细目清单列表.xlsx       标准单价表（解析来源）
│   ├── 通用知识库种子数据*.md  通用知识库种子
│   └── JTG_T_5310-2026.txt    规范全文（兜底检索来源）
├── requirements/              需求原始材料（思维导图 + 提取产物）
├── docs/                      文档（调研/架构/部署/技术解读/规范PDF/架构图/设计系统）
├── scripts/                   一键启停 + 研究验证脚本
├── skills/                    Agent 技能库（各自独立目录）
├── assets/                    应用图标
└── README.md
```

## 快速开始

```bash
# 0. 一键启动（Qdrant + Ollama + 后端 + 前端）
scripts\启动服务.bat

# 手动方式：
# 1. 安装 Ollama 并拉模型
ollama pull qwen3.5:4b
ollama pull bge-m3

# 2. 启动后端（Qdrant 服务器模式 + 元数据库）
cd services\maintain-saas
pip install fastapi uvicorn qdrant-client ollama pandas openpyxl numpy
export QDRANT_MODE=server          # 或 local（开发简化）
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 3. 启动前端
cd frontend
npm install
npm run dev                        # http://localhost:5174
```

> 详细部署见 `docs/服务器部署指南.md`；完整技术原理见 `docs/项目技术解读.md`。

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
