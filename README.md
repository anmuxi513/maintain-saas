# 养护管理 SaaS（本地化 RAG）V1.0

基于 ProcessOn 思维导图《养护建议模型》需求实现的**多租户道路养护 AI 问答系统**。
全部组件本地部署（大模型/向量库/数据不出内网），RAG 检索增强 + 多租户隔离。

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

## 目录结构

```
├── maintain-saas/            后端（FastAPI + RAG 管线）
│   ├── app/
│   │   ├── main.py           API 入口（8 个接口）
│   │   ├── config.py         配置中心（环境变量可覆盖）
│   │   ├── db.py             元数据层（SQLite/PG 双后端）
│   │   ├── services/         核心服务（embed/retrieval/ask_pipeline/import_excel）
│   │   └── prompts/          系统提示词（RAG 硬性规则）
│   ├── scripts/              种子数据 / Excel 模板 / Qdrant 迁移
│   └── README.md             后端使用文档
├── frontend/                 前端（Vue3）
│   ├── src/views/            病害问答 / 知识库 / 向量知识库
│   ├── src/stores/           chat(SSE) / tenant
│   └── README.md             前端使用文档
├── design-system/            UI/UX 设计令牌（Minimalism & Swiss）
├── archify/                  架构可视化图
├── assets/                   应用图标
├── 启动服务.bat / 停止服务.bat  一键启停
└── *.md                      文档（调研/架构/部署/技术解读）
```

## 快速开始

```bash
# 1. 安装 Ollama 并拉模型
ollama pull qwen3.5:4b
ollama pull bge-m3

# 2. 启动后端（Qdrant 服务器模式 + 元数据库）
cd maintain-saas
pip install fastapi uvicorn qdrant-client ollama pandas openpyxl numpy
export QDRANT_MODE=server          # 或 local（开发简化）
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 3. 启动前端
cd frontend
npm install
npm run dev                        # http://localhost:5174
```

> 详细部署见 `服务器部署指南.md`；完整技术原理见 `项目技术解读.md`。

## 核心特性

- **RAG 检索增强**：通用养护规范 + 本租户历史台账双库并行检索，回答带引用分数
- **多租户隔离**：每租户独立向量集合，服务端映射，检索层物理隔离
- **本地化**：模型/向量库/数据全本地，数据不出内网
- **流式输出**：SSE 打字机效果，可停止生成
- **Excel 台账导入**：上传历史台账自动向量化入库
- **造价可信**：只引用本租户历史造价，无匹配则明确提示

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
