# 养护管理平台 · 前端

基于 Vue 3 的养护管理 SaaS 前端，对接本地后端（FastAPI + Ollama RAG）。

> 视觉规范由 [UI UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) 设计系统生成（Minimalism & Swiss Style，专业蓝 + service green）

## ✨ 功能

| 模块 | 说明 |
|---|---|
| 💬 病害问答 | 输入病害信息 → 后端 RAG 流式输出养护建议（打字机效果）；检索命中面板展示通用库/租户库引用；多会话管理、停止生成、快捷键（`Esc` 停止、`/` 聚焦） |
| 📚 知识库 | Excel 台账导入（模板下载、上传、结果反馈）、租户管理（列表/选中/注册，自动建向量集合） |
| 🗄️ 向量知识库 | Qdrant 全库数据浏览：集合 Tab 切换，查看每条知识原文与元数据标签（通用规范 + 各租户案例） |

**核心能力（对接后端）：**
- 双库检索：通用养护规范 + 当前租户历史台账（租户隔离）
- 造价参考只引用本租户历史案例，无匹配时提示"暂无历史造价参考"
- 固定输出结构：病害诊断 / 判定依据 / 养护方式 / 施工工序 / 参考造价 / 风险备注 + 免责声明

## 🛠 技术栈

- **Vue 3.5** + **Vite** + **vue-router**（hash 模式）+ **Pinia**
- **marked** + **DOMPurify**（Markdown 渲染与消毒）
- **@fontsource/outfit** + **@fontsource/work-sans**（本地化字体）
- 样式：CSS 变量设计令牌（`tokens.css`，勿手改语义）+ 响应式布局

## 🚀 快速开始

```bash
# 1. 先启动后端（FastAPI :8000，见 ../../services/maintain-saas/README.md）
cd ../../services/maintain-saas
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2. 启动前端（:5174，/api 代理到后端）
cd ../../frontend
npm install
npm run dev        # http://localhost:5174
npm run build      # 构建产物 → dist/
```

> 国内网络：`.npmrc` 已配置 npmmirror 镜像。

## 📁 目录结构

```
src/
├── App.vue                  # 布局（深色侧边栏 + 顶栏 + 导航）
├── views/
│   ├── ChatView.vue         # 病害问答（主界面，SSE 流式）
│   ├── KnowledgeView.vue    # 知识库（Excel 导入 + 租户管理）
│   └── VectorKBView.vue     # 向量知识库（Qdrant 全库浏览）
├── components/
│   └── ChatMessage.vue      # 消息气泡（Markdown + 复制）
├── stores/
│   ├── chat.js              # 聊天状态（Pinia + SSE 流式调用后端）
│   └── tenant.js            # 租户状态（列表/当前租户/注册）
├── router/index.js          # 路由（hash 模式）
└── styles/
    ├── tokens.css           # 设计令牌（颜色/字体/间距/阴影）
    └── base.css             # 基础组件样式
```

## 🔌 后端接口依赖

| 前端调用 | 后端接口 |
|---|---|
| `POST /api/v1/ask/stream` | SSE 流式提问（search/token/done 事件） |
| `GET /api/v1/auth/tenants` | 租户列表 |
| `POST /api/v1/auth/register` | 租户注册 |
| `GET /api/v1/knowledge/template` | Excel 模板下载 |
| `POST /api/v1/knowledge/import` | Excel 台账导入 |

## 📄 License

MIT
