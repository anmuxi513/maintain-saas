---
name: file-placement-rules
description: Use when creating, moving, or reorganizing any file in the 养护管理模型 workspace (C:\Users\cc\Desktop\CC\养护管理模型) — new documents, scripts, data files, code, or assets. Applies when a file's destination directory is unclear, when the workspace root is cluttered, or when asked where a new project file should live.
---

# File Placement Rules (养护管理模型 工作区文件存放规范)

## Overview

本项目工作区按**部署边界**组织：**部署单元**（`services/` + `frontend/`，需打包上传服务器）与 **本地内容**（根目录 `models/` `data/` `skills/` `assets/` + `local/` 下的中文子目录，全部不部署）。目录名以英文为主（兼容 Linux 部署），`local/` 内部使用中文子目录。任何新文件都必须放入对应位置，**禁止散落在工作区根目录**，**禁止新建顶层目录**（除非更新本技能）。

## 顶层结构（唯一权威）

```
养护管理模型/
├── services/      ✅ 部署：后端服务（每个服务一个自包含子目录）
├── frontend/      ✅ 部署：前端工程（Vue/Vite 项目根）
├── models/        🚫 本地运行时（Ollama/Qdrant，不入库）
├── data/          🚫 业务数据源（xlsx / 种子 md / 规范文本 / 备份，入库）
├── skills/        🚫 Agent 技能库（每个技能一个独立目录）
├── assets/        🚫 共享静态资源（图标、logo）
├── local/         🚫 本地专用（中文子目录：脚本 / 需求 / 文档）
│   ├── 脚本/      一键启停 bat、研究/验证脚本、便携工具
│   ├── 需求/      需求原始材料（posm、需求说明、提取产物）
│   └── 文档/      文档（架构/评审/部署/解读 md、规范 PDF、架构图、设计系统）
├── README.md
└── .gitignore
```

**部署边界规则**：部署时只打包 `services/` 与 `frontend/`；`models/` `data/` `skills/` `assets/` `local/` 全部留在本机（服务器上重新安装 Ollama/Qdrant 并拉模型）。

## 目录职责（唯一权威）

| 目录 | 职责 | 放什么 | 典型例子 |
|---|---|---|---|
| `services/maintain-saas/` | 部署 · 后端 | app/ 代码、prompts/、scripts/、data/ 运行时数据 | `services/maintain-saas/app/main.py` |
| `frontend/` | 部署 · 前端 | Vue 工程（src/views、src/stores、public） | `frontend/src/views/ChatView.vue` |
| `models/` | 本地 AI 运行时（不入库） | Ollama 便携版、Qdrant 服务端与向量数据 | `models/ollama/`、`models/qdrant/` |
| `data/` | 业务数据源（入库） | 价格表 xlsx、通用知识库种子 md、规范文本、备份 | `data/细目清单列表.xlsx` |
| `skills/` | Agent 技能库（独立目录） | 每个技能一个子目录 | `skills/file-placement-rules/` |
| `assets/` | 共享静态资源 | 图标、logo | `assets/app-icon.png` |
| `local/脚本/` | 本地脚本与工具 | 一键启停 bat、研究/验证脚本、便携工具 | `local/脚本/启动服务.bat` |
| `local/需求/` | 需求原始材料 | posm 思维导图、需求说明、提取产物 | `local/需求/养护建议模型.posm` |
| `local/文档/` | 本地文档 | 架构/评审/部署/解读 md、规范 PDF、架构图、设计系统 | `local/文档/架构设计文档.md` |

顶层仅保留：`services/`、`frontend/`、`models/`、`data/`、`skills/`、`assets/`、`local/`、`README.md`、`.gitignore`。

## 文件类型 → 归属决策表

| 要放的文件 | 放哪里 |
|---|---|
| 后端代码：新 API 端点、逻辑、提示词 | `services/maintain-saas/app/` 对应模块 |
| 后端静态资源（Excel 模板、前端资源） | `services/maintain-saas/app/static/templates/`（随代码发布） |
| 后端种子/迁移/模板脚本 | `services/maintain-saas/scripts/` |
| 后端运行时数据（db/向量） | `services/maintain-saas/data/` |
| 新前端页面/组件/store | `frontend/src/` 对应目录 |
| 需求评审/需求说明/思维导图 | `local/需求/` |
| 架构/调研/评审/部署/技术解读/运维文档 | `local/文档/` |
| 验证脚本/联调脚本/一次性分析脚本 | `local/脚本/research/` |
| 一键启停/部署 bat | `local/脚本/` |
| 便携 CLI 工具 | `local/脚本/tools/` |
| 价格表/知识库种子/规范文本/备份 | `data/` |
| AI 模型/Ollama/Qdrant 运行时 | `models/` |
| Agent 技能 | `skills/<skill-name>/`（各自独立） |
| 图标/logo | `assets/` |

## 命名规则

- **顶层目录英文**：services/frontend/models/data/skills/assets/local——与 Linux 部署兼容
- **local/ 内部中文子目录**：脚本 / 需求 / 文档（用户约定）
- **代码/脚本**：`snake_case.py`、`kebab-case`（前端组件 `PascalCase.vue`），保持现有风格
- **文档**：中文名直接描述主题（如 `架构设计文档.md`），文件名中文不参与部署，无风险
- **种子/数据文件**：能看出版本/来源（如 `通用知识库种子数据-JTG5310版.md`）
- 不建 `新建文件夹`、`未命名`、`副本(2)` 这类名字

## 硬性规则（RED 基线失败教训）

| 借口/错误做法 | 正确做法 |
|---|---|
| "文档之前都在根目录，我放根目录" | 文档一律进 `local/文档/`，根目录只留 README 与目录 |
| "xlsx 是后端用的，放服务 data/" | 原始价格表是业务数据源，放 `data/`；只有解析产物 price_list.json 才在服务内 |
| "这是部署相关，放顶层" | 除 services/、frontend/ 外没有顶层部署目录；其余按类型进对应目录 |
| "这是临时脚本，随便放" | 研究/验证脚本一律 `local/脚本/research/` |
| "新建一个目录更直观" | 先查上表；确需新顶层分类时，必须同步更新本技能并提交 |

**绝对禁止**：在工作区根目录创建文件（README.md、.gitignore 除外）；新建顶层目录（除非同步更新本技能）。

## Common Mistakes

- 把运行时数据（maintain.db、向量库）当业务数据放进 `data/` —— 运行时数据必须留在 `services/maintain-saas/data/`（config.py 用相对路径定位，移动会断服务）
- 把 Excel 模板/静态资源放进 `data/` —— 模板是应用资源，必须放 `services/maintain-saas/app/static/templates/`（随代码打包发布，data/ 只放运行时数据）
- 把原始 xlsx/md 拷贝进服务目录 —— 服务应引用 `data/` 或解析后产物，不复制源文件
- 移动 ollama/qdrant 二进制后忘记更新 `local/脚本/启动服务.bat` 的路径与 Qdrant 的 `QDRANT__STORAGE__STORAGE_PATH`
- 把模型/文档/脚本放到部署单元里 —— 非部署内容必须进对应本地目录
- 在 local/ 下新建英文子目录 —— local/ 内部约定中文名（脚本/需求/文档）
