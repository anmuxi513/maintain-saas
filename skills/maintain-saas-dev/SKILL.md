---
name: maintain-saas-dev
description: Use when the user asks to 启动开发环境 / start the development environment, or when beginning any development, debugging, or feature task in the 养护管理模型 workspace (C:\Users\cc\Desktop\CC\养护管理模型). Also use to quickly understand this system's overall architecture and logic (multi-tenant road maintenance RAG SaaS) before working on it.
---

# 养护管理 SaaS · 系统逻辑与开发环境上手

> 目标：读一遍就懂这个系统怎么运转、开发环境怎么启动、怎么验证。适用于任何新智能体在本工作区开始工作前。

## 1. 系统是什么（一句话）

**多租户道路养护 AI 问答系统**：用户描述路面病害（坑槽/龟裂/沉陷…）+ 面积，系统检索知识库给出**养护方案 + 施工工序 + 参考造价**。技术形态 = **本地化 RAG**（FastAPI 后端 + Qdrant 向量库 + Ollama 本地大模型 + PostgreSQL 元数据），数据不出内网。

## 2. 一次问答的完整链路（核心逻辑）

```
用户提问（如"沥青路面坑槽40㎡怎么处理，多少钱？"）
  → ask_pipeline.ask()
    ① 解析租户：db.get_tenant(tenant_id) → 服务端映射出向量集合 collection_tenant_{code}
       ★ 租户查询优先按 code（数字 code '1' 也走 code），避免 PG id 重排错位
    ② 三库并行检索 retrieval.triple_search():
       - collection_general_maintain  通用养护规范库（39 条，JTG5310 精选）
       - collection_tenant_{code}     本租户历史台账（隔离）
       - collection_jtg5310_full      规范全文兜底（精选库 top1 < 0.6 才触发）
    ③ 造价计算 price.price_service.estimate(query)（确定性代码，不交 LLM）：
       - 优先：租户历史案例单价
       - 兜底：细目清单标准价（data/price_list.json，按病害映射表 DISEASE_MAP 匹配）
       - 单位/数量归一化、等级分层（轻/中/重 → 不同工艺）
    ④ 组提示词 build_prompt() → 调 Ollama LLM（qwen3:1.7b）生成
    ⑤ 金额强制校验：若 LLM 没写金额而程序算出了 → 用正则强制回写"预估维修金额"
       ★ 造价是程序算的，LLM 只生成方案文本——这是本系统的关键设计
```

**固定输出结构**：病害诊断 / 判定依据 / 养护方式 / 施工工序 / 参考造价 / 免责声明。
**免责声明**（用户指定保留）："造价来自历史市场行情价格参考，不做为工程量结算依据。本方案仅供技术参考，最终处置方案需经现场检测和专业人员确认。"

## 3. 代码地图（改哪里）

| 功能 | 文件 |
|---|---|
| 全部 API 端点 | `services/maintain-saas/app/main.py` |
| 问答编排核心 | `services/maintain-saas/app/services/ask_pipeline.py` |
| 三库检索 | `services/maintain-saas/app/services/retrieval.py` |
| 向量化 (bge-m3) | `services/maintain-saas/app/services/embed.py` |
| 造价计算 | `services/maintain-saas/app/services/price.py` |
| 台账导入 | `services/maintain-saas/app/services/import_excel.py` |
| 养护规划 | `services/maintain-saas/app/services/planning.py` |
| 元数据 (SQLite/PG) | `services/maintain-saas/app/db.py` |
| 配置（全环境变量可覆盖） | `services/maintain-saas/app/config.py` |
| 提示词规则 | `services/maintain-saas/app/prompts/system_prompt.txt` |
| 前端页面 | `frontend/src/views/*.vue` |

**关键 API**：`GET /health`、`POST /api/v1/ask`、`POST /api/v1/ask/stream`(SSE)、`POST /api/v1/auth/register`、`GET /api/v1/auth/tenants`、`GET /api/v1/knowledge/template`(模板下载)、`POST /api/v1/knowledge/import`、`GET /api/v1/knowledge/collections|points`、`POST /api/v1/planning/analyze|projects`、`GET /api/v1/knowledge/price-items`、`GET /admin`。

## 4. 部署边界（重要：决定文件放哪、提交什么）

```
services/   ✅ 入库+部署（后端）
frontend/   ✅ 入库+部署（前端）
docs/       ✅ 入库（共享文档，如 系统说明.md）
data/ skills/ assets/ centos7-env/   ✅ 入库（数据源/技能/资源/部署参考）
local/      🚫 不入库（.gitignore 整目录忽略）：启动脚本/运维文档/部署记录/需求
models/     🚫 不入库：Ollama/Qdrant 运行时
```

**规矩**：
- `git add` 永不包含 `local/`（已忽略，但别用 `git add -A` 后不检查）
- 需要入库的新文档放 `docs/`，其余开发文档放 `local/文档/`（本地）
- 文件放置规范见技能 `file-placement-rules`

## 5. 启动开发环境（用户说"启动开发环境"时执行这套）

### 5.1 环境概览（dev 与 prod 分离）
| 服务 | dev（开发） | prod（maintain-ubuntu 容器） |
|---|---|---|
| PG | 5433（maintain-dev-pg 容器） | 5432 |
| Qdrant 1.10.1 | 6335（maintain-dev-qdrant 容器） | 6333 |
| 后端 | 8000（本机 uvicorn） | 8001 |
| 前端 | 5174（Vite） | 8090（nginx） |
| Ollama | 11434（本机，共享） | 11434 |

**dev 环境数据在 `local/docker-data-dev/`，可随意破坏；prod 数据在 `local/docker-data/`，勿动。**

### 5.2 启动步骤
```powershell
# 方式 A：一键脚本（推荐）
local\脚本\启动开发服务.bat
# 内部执行：docker compose up dev 容器 → Ollama → 后端(连 dev) → 前端

# 方式 B：手动分步（调试时用）
docker compose -f deploy\dev\docker-compose.dev.yml up -d   # 起 dev PG+Qdrant（配置已 git 入库）
# Ollama（若未运行）
Start-Process "C:\Users\cc\Desktop\CC\养护管理模型\local\ollama\ollama.exe" -ArgumentList "serve" -WindowStyle Hidden
# 后端（必须连 dev 端口，环境变量齐全）
cd services\maintain-saas
$env:OLLAMA_HOST='http://127.0.0.1:11434'
$env:LLM_MODEL='qwen3:1.7b'
$env:QDRANT_MODE='server'
$env:QDRANT_URL='http://127.0.0.1:6335'          # ★ dev Qdrant
$env:DB_URL='postgresql://maintain:maintain123@127.0.0.1:5433/maintain'   # ★ dev PG
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
# 前端
cd frontend && npm run dev
```

### 5.3 dev 数据弄乱后重置
```powershell
python deploy\dev\init_dev_env.py   # 重置 6 租户 + 通用39 + 全文33 + 演示案例4×2（脚本已入库）
```

### 5.4 停止
```powershell
local\脚本\停止服务.bat    # 停 5174/8000 + dev 容器
```

## 6. 验证开发环境正常（全链路冒烟）

```bash
# 1. 健康
curl http://127.0.0.1:8000/health            # {"status":"ok",...}

# 2. 租户列表（应 6 个：muni3/yanghu4/test/1/2/yangguan）
curl http://127.0.0.1:8000/api/v1/auth/tenants

# 3. RAG 问答·有案例租户（应命中租户案例 + 出金额）
curl -X POST http://127.0.0.1:8000/api/v1/ask -H 'Content-Type: application/json' \
  -d '{"tenant_id":1,"query":"沥青路面坑槽，面积约40平方米，怎么处理？费用？"}'
#   → tenant_hits ≥ 1（本租户历史案例），price_amount 非空

# 4. RAG 问答·空租户（金额应走细目标准价 4940 元）
curl -X POST http://127.0.0.1:8000/api/v1/ask -H 'Content-Type: application/json' \
  -d '{"tenant_id":"yangguan","query":"沥青路面坑槽，面积约40平方米，费用？"}'

# 5. 模板下载（200 + xlsx）
curl -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/api/v1/knowledge/template

# 6. SSE 流式（事件应含 search→token…→done）
curl -N -X POST http://127.0.0.1:8000/api/v1/ask/stream -H 'Content-Type: application/json' \
  -d '{"tenant_id":1,"query":"水泥路面沉陷200平米"}'

# 7. 价格清单接口
curl "http://127.0.0.1:8000/api/v1/knowledge/price-items?keyword=坑槽"

# 8. 前端页面
curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:5174/    # 200
```

**预期金额基准**（验证正确性）：
- 坑槽 40㎡ 空租户 → 约 4940.0 元（B202-3-1 单层 123.5元/m²）
- 混凝土路面板 10m³ → 约 5529.1 元（B201-5-1 552.91元/m³）

## 7. 常见坑（务必注意）

| 坑 | 说明/解法 |
|---|---|
| qdrant-client 版本 | 必须 **1.10.1**（与 Qdrant server 同版）。1.19 会告警且 query_points 行为不一致 |
| 本地后端连错端口 | 开发必须连 dev：QDRANT_URL=6335、DB_URL=5433；连 6333/5432 会碰生产数据 |
| 租户数字 code | tenant_id=1 实际是 code='1' 的演示租户A（db.py 已按 code 优先）；PG 里 id=1 是 muni3 |
| seed 脚本默认路径 | seed_knowledge/jtg5310_full 默认 `parent.parent.parent/data` 在本地 services/ 结构下失效，需 `--file` 显式传或覆盖 SRC（容器内结构无此问题） |
| Windows 卷权限 | 容器 PG 数据卷重启后若 777 → 容器内 `chmod 700 /var/lib/postgresql/14/main && chown -R postgres:postgres`（start.sh 已内置） |
| 内存不足 | 若 embed 500，查是否有残留 llama-server.exe 僵尸进程占用内存，杀掉即可 |
| Ollama 模型 | 需要 bge-m3(embedding 必装) + qwen3:1.7b（默认对话模型） |

## 8. 关键约定

- 集合命名：`collection_tenant_{code}`，服务端解析，客户端不可指定
- 向量维度 1024（bge-m3），换模型需重建索引
- 生产/开发统一 LLM_MODEL=qwen3:1.7b（qwen3.5:4b 为备选大模型）
- 元数据库：dev/prod 均为 PostgreSQL（DB_URL 前缀 postgresql://），SQLite 仅历史
- 端口冲突时先查 `netstat -ano | findstr :端口`
