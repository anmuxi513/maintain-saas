---
name: file-placement-rules
description: Use when creating, moving, or reorganizing any file in the 养护管理模型 workspace (C:\Users\cc\Desktop\CC\养护管理模型) — new documents, scripts, data files, code, or assets. Applies when a file's destination directory is unclear, when the workspace root is cluttered, or when asked where a new project file should live.
---

# File Placement Rules (养护管理模型 工作区文件存放规范)

## Overview

本项目工作区按**部署边界**分为两层：**部署单元**（`services/` + `frontend/`，需打包上传服务器）与 **本地专用**（`local/`，一切不部署的内容）。目录名统一英文（兼容 Linux 部署）。任何新文件都必须放入对应位置，**禁止散落在工作区根目录**，**禁止新建顶层目录**（除非更新本技能）。

## 顶层结构（唯一权威）

```
养护管理模型/
├── services/      ✅ 部署：后端服务（每个服务一个自包含子目录）
├── frontend/      ✅ 部署：前端工程（Vue/Vite 项目根）
├── local/         🚫 不部署：本机专用（模型/脚本/数据源/文档/需求/技能/资源）
├── README.md
└── .gitignore
```

**部署边界规则**：部署时只打包 `services/` 与 `frontend/`；`local/` 全部留在本机（服务器上重新安装 Ollama/Qdrant 并拉模型）。

## 目录职责（唯一权威）

| 目录 | 职责 | 放什么 | 典型例子 |
|---|---|---|---|
| `services/maintain-saas/` | 部署 · 后端 | app/ 代码、prompts/、scripts/、data/ 运行时数据 | `services/maintain-saas/app/main.py` |
| `frontend/` | 部署 · 前端 | Vue 工程（src/views、src/stores、public） | `frontend/src/views/ChatView.vue` |
| `local/models/` | 本地 AI 运行时（不入库） | Ollama 便携版、Qdrant 服务端与向量数据 | `local/models/ollama/`、`local/models/qdrant/` |
| `local/data/` | 业务数据源（入库） | 价格表 xlsx、通用知识库种子 md、规范文本、备份 | `local/data/细目清单列表.xlsx` |
| `local/requirements/` | 需求原始材料 | posm 思维导图、需求说明、提取产物 | `local/requirements/养护建议模型.posm` |
| `local/docs/` | 文档 | 架构/评审/部署/解读 md、规范 PDF、架构图、设计系统 | `local/docs/架构设计文档.md` |
| `local/scripts/` | 脚本与工具 | 一键启停 bat、研究/验证脚本、便携工具 | `local/scripts/启动服务.bat` |
| `local/skills/` | Agent 技能库（独立目录） | 每个技能一个子目录 | `local/skills/file-placement-rules/` |
| `local/assets/` | 共享静态资源 | 图标、logo | `local/assets/app-icon.png` |

顶层仅保留：`services/`、`frontend/`、`local/`、`README.md`、`.gitignore`。

## 文件类型 → 归属决策表

| 要放的文件 | 放哪里 |
|---|---|
| 后端代码：新 API 端点、逻辑、提示词 | `services/maintain-saas/app/` 对应模块 |
| 后端种子/迁移/模板脚本 | `services/maintain-saas/scripts/` |
| 后端运行时数据（db/向量/生成的模板） | `services/maintain-saas/data/` |
| 新前端页面/组件/store | `frontend/src/` 对应目录 |
| 需求评审/需求说明/思维导图 | `local/requirements/` |
| 架构/调研/评审/部署/技术解读/运维文档 | `local/docs/` |
| 验证脚本/联调脚本/一次性分析脚本 | `local/scripts/research/` |
| 一键启停/部署 bat | `local/scripts/` |
| 便携 CLI 工具 | `local/scripts/tools/` |
| 价格表/知识库种子/规范文本/备份 | `local/data/` |
| AI 模型/Ollama/Qdrant 运行时 | `local/models/` |
| Agent 技能 | `local/skills/<skill-name>/`（各自独立） |
| 图标/logo | `local/assets/` |

## 命名规则

- **目录名统一英文**（小写），顶层只有 services/frontend/local——与 Linux 部署兼容
- **代码/脚本**：`snake_case.py`、`kebab-case`（前端组件 `PascalCase.vue`），保持现有风格
- **文档**：中文名直接描述主题（如 `架构设计文档.md`），文件名中文不参与部署，无风险
- **种子/数据文件**：能看出版本/来源（如 `通用知识库种子数据-JTG5310版.md`）
- 不建 `新建文件夹`、`未命名`、`副本(2)` 这类名字

## 硬性规则（RED 基线失败教训）

| 借口/错误做法 | 正确做法 |
|---|---|
| "文档之前都在根目录，我放根目录" | 文档一律进 `local/docs/`，根目录只留 README 与目录 |
| "xlsx 是后端用的，放服务 data/" | 原始价格表是业务数据源，放 `local/data/`；只有解析产物 price_list.json 才在服务内 |
| "这是部署相关，放顶层" | 除 services/、frontend/ 外没有顶层部署目录；其余全进 `local/` 对应子目录 |
| "这是临时脚本，随便放" | 研究/验证脚本一律 `local/scripts/research/` |
| "新建一个目录更直观" | 先查上表；确需新顶层分类时，必须同步更新本技能并提交 |

**绝对禁止**：在工作区根目录创建文件（README.md、.gitignore 除外）；新建 services/frontend/local 之外的顶层目录。

## Common Mistakes

- 把运行时数据（maintain.db、向量库）当业务数据放进 `local/data/` —— 运行时数据必须留在 `services/maintain-saas/data/`（config.py 用相对路径定位，移动会断服务）
- 把原始 xlsx/md 拷贝进服务目录 —— 服务应引用 `local/data/` 或解析后产物，不复制源文件
- 移动 ollama/qdrant 二进制后忘记更新 `local/scripts/启动服务.bat` 的路径与 Qdrant 的 `QDRANT__STORAGE__STORAGE_PATH`
- 把模型/文档/脚本放到顶层或部署单元里 —— 非部署内容必须进 `local/` 对应子目录
- 新建中文顶层目录 —— 目录名必须英文（Linux 部署兼容），中文名只允许用于文件级
