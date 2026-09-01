---
name: file-placement-rules
description: Use when creating, moving, or reorganizing any file in the 养护管理模型 workspace (C:\Users\cc\Desktop\CC\养护管理模型) — new documents, scripts, data files, code, or assets. Applies when a file's destination directory is unclear, when the workspace root is cluttered, or when asked where a new project file should live.
---

# File Placement Rules (养护管理模型 工作区文件存放规范)

## Overview

本项目工作区已按**业务分类**整理为 7 大英文顶层目录 + 2 个保留目录（目录名统一英文，兼容 Linux 部署）。任何新文件/新目录都必须放入对应分类，**禁止散落在工作区根目录**，**禁止新建顶层分类目录**（除非更新本技能）。

## 顶层目录职责（唯一权威）

| 顶层目录 | 职责 | 放什么 | 典型例子 |
|---|---|---|---|
| `services/` | 后端服务与业务逻辑 | 每个服务一个自包含子目录（含 app/ 代码、prompts/、scripts/、data/ 运行时数据） | `services/maintain-saas/` |
| `frontend/` | 前端界面 | 前端工程目录（Vue/Vite 项目整体，直接是工程根） | `frontend/src/views/` |
| `models/` | 本地 AI 运行时（不入库） | Ollama 便携版、Qdrant 服务端与向量数据、模型相关二进制 | `models/ollama/`、`models/qdrant/` |
| `data/` | 业务数据源（入库） | 价格表 xlsx、通用知识库种子 md、规范文本提取、备份 | `data/细目清单列表.xlsx` |
| `requirements/` | 需求原始材料 | 思维导图 posm、需求说明、提取产物 | `requirements/养护建议模型.posm` |
| `docs/` | 文档 | 架构/评审/部署/解读 md、规范 PDF、架构图、设计系统 | `docs/架构设计文档.md` |
| `scripts/` | 脚本与工具 | 一键启停 bat、研究/验证脚本、便携工具 | `scripts/启动服务.bat` |
| `skills/` | Agent 技能库（独立目录） | 每个技能一个子目录 | `skills/file-placement-rules/` |
| `assets/` | 共享静态资源 | 图标、logo | `assets/app-icon.png` |

顶层仅保留：`README.md`、`.gitignore` 和上述 9 个目录。

## 文件类型 → 归属决策表

| 要放的文件 | 放哪里 |
|---|---|
| 需求评审/需求说明/思维导图 | `requirements/` |
| 架构/调研/评审/部署/技术解读文档 | `docs/` |
| 运维手册/使用手册 | `docs/` |
| 新 API 端点、后端逻辑、提示词 | `services/maintain-saas/app/` 对应模块 |
| 后端种子/迁移/模板脚本 | `services/maintain-saas/scripts/` |
| 后端运行时数据（db/向量/生成的模板） | `services/maintain-saas/data/` |
| 新前端页面/组件/store | `frontend/src/` 对应目录 |
| 验证脚本/联调脚本/一次性分析脚本 | `scripts/research/` |
| 一键启停/部署 bat | `scripts/` |
| 便携 CLI 工具 | `scripts/tools/` |
| 价格表/知识库种子/规范文本/备份 | `data/` |
| AI 模型/Ollama/Qdrant 运行时 | `models/` |
| Agent 技能 | `skills/<skill-name>/`（各自独立） |
| 图标/logo | `assets/` |

## 命名规则

- **目录名统一英文**（小写）：services/frontend/models/data/requirements/docs/scripts/skills/assets——与 Linux 部署兼容
- **代码/脚本**：`snake_case.py`、`kebab-case`（前端组件 `PascalCase.vue`），保持现有风格
- **文档**：中文名直接描述主题（如 `架构设计文档.md`），文件名中文不参与部署，无风险
- **种子/数据文件**：能看出版本/来源（如 `通用知识库种子数据-JTG5310版.md`）
- 不建 `新建文件夹`、`未命名`、`副本(2)` 这类名字

## 硬性规则（RED 基线失败教训）

| 借口/错误做法 | 正确做法 |
|---|---|
| "文档之前都在根目录，我放根目录" | 文档一律进 `docs/`，根目录只留 README 与目录 |
| "xlsx 是后端用的，放服务 data/" | 原始价格表是业务数据源，放 `data/`；只有解析产物 price_list.json 才在服务内 |
| "运维手册放根目录和部署指南同级" | 部署指南已在 `docs/`，运维手册同样进 `docs/` |
| "这是临时脚本，随便放" | 研究/验证脚本一律 `scripts/research/` |
| "新建一个目录更直观" | 先查上表；确需新顶层分类时，必须同步更新本技能并提交 |

**绝对禁止**：在工作区根目录创建文件（README.md、.gitignore 除外）。

## Common Mistakes

- 把运行时数据（maintain.db、向量库）当业务数据放进 `data/` —— 运行时数据必须留在 `services/maintain-saas/data/`（config.py 用相对路径定位，移动会断服务）
- 把原始 xlsx/md 拷贝进服务目录 —— 服务应引用 `data/` 或解析后产物，不复制源文件
- 移动 ollama/qdrant 二进制后忘记更新 `scripts/启动服务.bat` 的路径与 Qdrant 的 `QDRANT__STORAGE__STORAGE_PATH`
- 新建中文顶层目录 —— 目录名必须英文（Linux 部署兼容），中文名只允许用于文件级
