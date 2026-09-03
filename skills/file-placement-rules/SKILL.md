---
name: file-placement-rules
description: Use when creating, moving, or reorganizing any file in the 养护管理模型 workspace (C:\Users\cc\Desktop\CC\养护管理模型) — new documents, scripts, data files, code, or assets. Applies when a file's destination directory is unclear, when the workspace root is cluttered, or when asked where a new project file should live.
---

# File Placement Rules (养护管理模型 工作区文件存放规范)

## Overview

本项目工作区按**仓库/本地**边界组织：
- **入库**（git 提交）：`services/` `frontend/` `docs/` `data/` `skills/` `assets/` `centos7-env/` `deploy/`
- **本地专用（git 忽略，不提交）**：`local/`（内部中文子目录：脚本 / 需求 / 文档）
目录名英文为主（兼容 Linux 部署），`local/` 内部用中文子目录。任何新文件都必须放入对应位置，**禁止散落在工作区根目录**，**禁止新建顶层目录**（除非更新本技能）。

## 顶层结构（唯一权威）

```
养护管理模型/
├── services/      ✅ 入库 · 部署：后端服务（每个服务一个自包含子目录）
├── frontend/      ✅ 入库 · 部署：前端工程（Vue/Vite 项目根）
├── docs/          ✅ 入库 · 仓库共享文档（系统说明等）
├── data/          ✅ 入库 · 业务数据源（xlsx / 种子 md / 规范文本）
├── skills/        ✅ 入库 · Agent 技能库（每个技能一个独立目录）
├── assets/        ✅ 入库 · 共享静态资源（图标、logo）
├── centos7-env/   ✅ 入库 · 部署参考（Docker 环境定义）
├── deploy/        ✅ 入库 · 环境编排（dev compose + init 脚本，团队共享）
├── local/         🚫 不入库（git 忽略）· 本地专用
│   ├── 脚本/      一键启停 bat、运维/部署脚本、研究工具、便携工具
│   ├── 需求/      需求原始材料（posm、需求说明、提取产物）
│   └── 文档/      全部本地文档（部署指南/规范流程/接口文档/部署记录）
├── README.md
└── .gitignore
```

**边界规则**：
1. **部署**：只打包 `services/` 与 `frontend/`
2. **入库**：`local/` 整体 git 忽略（`.gitignore` 含 `local/`），其中的内容永不提交
3. 需要进仓库的文档（如系统说明）放 `docs/`，不放 `local/文档/`

## 目录职责（唯一权威）

| 目录 | 是否入库 | 职责 | 放什么 |
|---|---|---|---|
| `services/maintain-saas/` | ✅ | 部署 · 后端 | app/ 代码、prompts/、scripts/、data/ 运行时数据 |
| `frontend/` | ✅ | 部署 · 前端 | Vue 工程（src/views、src/stores、public） |
| `docs/` | ✅ | 仓库文档 | 共享文档（系统说明等，供 git 协作者阅读） |
| `data/` | ✅ | 业务数据源 | 价格表 xlsx、通用知识库种子 md、规范文本 |
| `skills/` | ✅ | Agent 技能库 | 每个技能一个子目录 |
| `assets/` | ✅ | 共享静态资源 | 图标、logo |
| `centos7-env/` | ✅ | 部署参考 | Dockerfile、部署 README |
| `deploy/` | ✅ | 环境编排（团队共享） | dev compose、init 脚本、服务器部署编排 |
| `local/脚本/` | 🚫 | 本地脚本与工具 | 一键启停 bat、运维/研究脚本、便携工具 |
| `local/需求/` | 🚫 | 需求原始材料 | posm 思维导图、需求说明 |
| `local/文档/` | 🚫 | 本地文档 | 全部运维/部署/接口文档（体积大、含机器路径，不入库） |

## 文件类型 → 归属决策表

| 要放的文件 | 放哪里 |
|---|---|
| 后端代码：新 API 端点、逻辑、提示词 | `services/maintain-saas/app/` 对应模块 |
| 后端静态资源（Excel 模板） | `services/maintain-saas/app/static/templates/` |
| 后端种子/迁移/模板脚本 | `services/maintain-saas/scripts/` |
| 后端运行时数据（db/向量） | `services/maintain-saas/data/` |
| 新前端页面/组件/store | `frontend/src/` 对应目录 |
| **需要给 git 协作者看的共享文档** | `docs/` |
| 需求评审/需求说明/思维导图 | `local/需求/`（不入库） |
| 部署/运维/接口/开发流程文档 | `local/文档/`（不入库） |
| 验证脚本/联调脚本/一次性分析脚本 | `local/脚本/research/`（不入库） |
| 一键启停/部署 bat | `local/脚本/`（不入库） |
| 便携 CLI 工具 | `local/脚本/tools/`（不入库） |
| 价格表/知识库种子/规范文本 | `data/` |
| AI 模型/Ollama/Qdrant 运行时 | `models/`（git 忽略） |
| Agent 技能 | `skills/<skill-name>/` |

## 命名规则

- **顶层目录英文**：services/frontend/docs/data/skills/assets/centos7-env/deploy/local
- **local/ 内部中文子目录**：脚本 / 需求 / 文档（用户约定）
- **代码/脚本**：`snake_case.py`、`kebab-case`（前端组件 `PascalCase.vue`）
- **文档**：中文名直接描述主题（如 `系统说明.md`）
- 不建 `新建文件夹`、`未命名`、`副本(2)` 这类名字

## 硬性规则

| 借口/错误做法 | 正确做法 |
|---|---|
| "文档写好了放 local/文档/ 并 git add" | `local/` 已 git 忽略，add 无效；共享文档放 `docs/`，其余留本地 |
| "运维文档很重要，提交到仓库" | 运维文档含本机路径/部署记录，放 `local/文档/` 本地保留即可 |
| "这是部署相关，放顶层" | 除 services/、frontend/ 外没有顶层部署目录；其余按类型进对应目录 |
| "新建一个目录更直观" | 先查上表；确需新顶层分类时，必须同步更新本技能并提交 |

**绝对禁止**：在工作区根目录创建文件（README.md、.gitignore 除外）；新建顶层目录（除非同步更新本技能）；提交 `local/` 下任何内容。

## Common Mistakes

- 把运行时数据（maintain.db、向量库）当业务数据放进 `data/` —— 运行时数据必须留在 `services/maintain-saas/data/`（config.py 用相对路径定位）
- `git add -A` 提交了 `local/` —— local 整目录在 .gitignore，需确认 `git status` 无 local 条目
- 把原始 xlsx/md 拷贝进服务目录 —— 服务应引用 `data/` 或解析后产物
- 移动 ollama/qdrant 后忘记更新 `local/脚本/启动服务.bat` 的路径
- 在 local/ 下新建英文子目录 —— local/ 内部约定中文名（脚本/需求/文档）
