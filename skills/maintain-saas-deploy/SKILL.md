---
name: maintain-saas-deploy
description: Use when the user asks to 生产环境部署 / deploy to production / 把最新代码部署到生产, or when asked to update the running production environment (maintain-ubuntu container) with the latest service code in the 养护管理模型 workspace (C:\Users\cc\Desktop\CC\养护管理模型).
---

# 养护管理 SaaS · 生产部署执行指南

> 目标：把**当前最新**的后端/前端代码部署到生产环境（maintain-ubuntu 容器）并验证生效。
> 面向：执行部署的智能体。读了本文件就能完整、安全地完成一次生产部署。
> 前置理解：系统逻辑与开发环境见技能 `maintain-saas-dev`。

> **适用范围判断（先定走哪条路）**：
> - 常规代码升级（改动 app/、scripts/ 内文件，结构/依赖未变）→ 按 §3 `docker cp` 流程执行。
> - **结构级变更**（改了启动方式、新增运行期组件、requirements 大改、要复刻到新机器）→ `docker cp` 不够干净，
>   应改用《Ubuntu容器打包部署流程.md》方式一（Dockerfile + docker compose 重建镜像），本 skill 不覆盖，执行前先与用户确认走镜像重建。

## 1. 生产环境是什么（先认清目标）

```
生产 = Docker 容器 maintain-ubuntu（Ubuntu 22.04）
  容器内：
    /opt/maintain/maintain-saas/      ← 后端代码（部署目标，可覆盖）
    /opt/maintain/frontend_dist/      ← 前端构建产物 dist（部署目标，可覆盖）
    /opt/maintain/data/               ← 种子文件（勿动）
  数据卷（挂载，与容器层分离，勿删）：
    local/docker-data/pgdata      → /var/lib/postgresql/14/main   （PG 数据）
    local/docker-data/qdrant-storage → /opt/qdrant/storage        （Qdrant 数据）
  宿主端口映射：
    nginx 8090 → 容器80 | 后端 8001 → 容器8000 | PG 5432 | Qdrant 6333
```

**★ 第一条铁律：部署代码绝不触碰数据卷**。PG/Qdrant 数据在数据卷里，docker cp 代码不会覆盖它们——但绝不要删容器数据目录、不要对数据卷执行清空操作。

## 2. 本地源（从哪拿最新代码）

| 内容 | 本地位置 | 要部署到 |
|---|---|---|
| 后端 | `C:\Users\cc\Desktop\CC\养护管理模型\services\maintain-saas\` | 容器 `/opt/maintain/maintain-saas/` |
| 前端 | `C:\Users\cc\Desktop\CC\养护管理模型\frontend\dist\`（**须先 npm run build**） | 容器 `/opt/maintain/frontend_dist/` |
| 种子 | `data/` | 容器 `/opt/maintain/data/`（一般不动） |

> 前端 dist 若不存在或比容器旧，先 `cd frontend && npm run build` 再部署。

## 3. 部署流程（按序执行）

### 3.0 前置检查
```bash
# 1. 容器在运行
docker ps --filter "name=maintain-ubuntu" --format "{{.Status}}"
# 2. 记录部署前基线（便于验证/回滚）——记录当前代码 hash
docker exec maintain-ubuntu bash -c "md5sum /opt/maintain/maintain-saas/app/db.py /opt/maintain/maintain-saas/app/main.py /opt/maintain/maintain-saas/app/services/ask_pipeline.py 2>/dev/null"
# 3. 确认服务健康（部署前能跑）
curl http://127.0.0.1:8001/health
```

### 3.1 备份容器内当前代码（可回滚）
```bash
docker exec maintain-ubuntu bash -c "rm -rf /opt/maintain/maintain-saas.bak && cp -r /opt/maintain/maintain-saas /opt/maintain/maintain-saas.bak"
```

### 3.2 后端代码进容器（docker cp 覆盖）
```powershell
$root = 'C:\Users\cc\Desktop\CC\养护管理模型'
# 先同步到容器（用 docker cp 单文件或整目录；推荐整目录排除 __pycache__）
docker exec maintain-ubuntu bash -c "rm -rf /opt/maintain/maintain-saas/app/__pycache__ /opt/maintain/maintain-saas/app/services/__pycache__ 2>/dev/null"
# 方式一：整目录覆盖（注意本地 data/ 目录含运行时数据，别把本地 maintain.db 覆盖进去）
#   安全做法：只覆盖代码目录 app/ scripts/ requirements.txt，保留容器内 data/
docker cp "$root\services\maintain-saas\app" maintain-ubuntu:/opt/maintain/maintain-saas/
docker cp "$root\services\maintain-saas\scripts" maintain-ubuntu:/opt/maintain/maintain-saas/
docker cp "$root\services\maintain-saas\requirements.txt" maintain-ubuntu:/opt/maintain/maintain-saas/
```

### 3.3 前端 dist 进容器（若有前端改动或要求全量部署）
```powershell
# 确保已构建
cd "$root\frontend"; npm run build
# 清掉容器旧 dist 再拷新的
docker exec maintain-ubuntu bash -c "rm -rf /opt/maintain/frontend_dist/*"
docker cp "$root\frontend\dist\." maintain-ubuntu:/opt/maintain/frontend_dist/
```

### 3.4 安装新依赖（若 requirements.txt 有变化）
```bash
docker exec maintain-ubuntu bash -c "/opt/py312/bin/python3.12 -m pip install -r /opt/maintain/maintain-saas/requirements.txt 2>&1 | tail -3"
```

### 3.5 重启容器内后端
```bash
# 先杀旧进程
docker exec -u root maintain-ubuntu bash -c "pkill -f 'uvicorn app.main' 2>/dev/null; sleep 2"
# ★ 用 docker exec -d 后台启动（实测教训：`docker exec ... nohup ... &` 的 &
#   在 exec 会话结束时会被回收，后端起不来；-d 脱离会话才可靠）
docker exec -d -u root maintain-ubuntu bash -c "cd /opt/maintain/maintain-saas && env OLLAMA_HOST=http://host.docker.internal:11434 LLM_MODEL=qwen3:1.7b QDRANT_MODE=server QDRANT_URL=http://127.0.0.1:6333 DB_URL=postgresql://maintain:maintain123@127.0.0.1:5432/maintain /opt/py312/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >/tmp/backend.log 2>&1"
sleep 8
# 确认进程真的起来了（否则排查 /tmp/backend.log）
docker exec maintain-ubuntu bash -c "ps aux | grep 'uvicorn app.main' | grep -v grep"
```
> nginx 无需重启（静态 dist 即时生效）；若 nginx 没起：`docker exec -u root maintain-ubuntu bash -c "nginx"`。

### 3.6 清理备份（确认稳定后）
```bash
docker exec maintain-ubuntu bash -c "rm -rf /opt/maintain/maintain-saas.bak"
```

## 4. 部署后验证（必须全过）

```bash
# 1. 后端健康
curl http://127.0.0.1:8001/health                 # {"status":"ok",...}

# 2. 租户列表（数据未丢）
curl http://127.0.0.1:8001/api/v1/auth/tenants    # 6 个租户（数据卷完好）

# 3. 核心 RAG 问答（tenant_id=1 演示租户A 有案例）
curl -X POST http://127.0.0.1:8001/api/v1/ask -H 'Content-Type: application/json' \
  -d '{"tenant_id":1,"query":"沥青路面坑槽，面积约40平方米，怎么处理？费用？"}'
# 预期：tenant_hits ≥ 1 + answer 含方案+金额+免责声明

# 4. 前端
curl -I http://127.0.0.1:8090/                    # 200

# 5. 数据完整性抽查（与部署前一致）
curl http://127.0.0.1:6333/collections            # 集合数与部署前一致
```

**验证要点**：数据库/向量数据在部署前后必须一致（部署只换代码不动数据）；金额能正常算出。

## 5. 回滚（部署出问题）

```bash
# 恢复备份代码
docker exec maintain-ubuntu bash -c "rm -rf /opt/maintain/maintain-saas && cp -r /opt/maintain/maintain-saas.bak /opt/maintain/maintain-saas"
# 重启后端（同 3.5 命令）
# 验证恢复后 /health + 问答正常
```

## 6. 常见坑

| 坑 | 说明/解法 |
|---|---|
| 覆盖了容器内 data/ | 容器 `/opt/maintain/maintain-saas/data/` 里有**容器自己的** maintain.db/qdrant_local（LocalMode 残留）——若你整体 docker cp 了本地 maintain-saas 会把本地 data 覆盖进去。**只覆盖 app/ scripts/ requirements.txt** |
| 忘记重启后端 / 重启后进程没起来 | docker cp 后不重启 = 旧代码还在跑。重启**必须用 `docker exec -d`**（`nohup ... &` 在 exec 会话结束时被回收，后端起不来）；重启后 `ps aux | grep uvicorn` 确认进程在 |
| 依赖没装 | 新增依赖后必须 pip install，否则 import 报错 |
| 端口连错 | 生产验证用 8001（后端）、8090（前端）、6333（Qdrant）、5432（PG）；**不是**开发用的 8000/5174/6335/5433 |
| LLM_MODEL | 生产固定 qwen3:1.7b（env 已含）；health 端点的 "qwen3.5:4b" 字样是硬编码展示，勿误解 |
| docker cp 目录斜杠 | 拷目录内容用 `dist\.`（结尾带 `.`）或 `app` 整目录；注意 Windows PowerShell 路径 |

## 7. 何时需要额外做 seed

- **新部署、集合为空**（`curl :6333/collections` 为空）→ 需 seed：
  ```bash
  docker exec maintain-ubuntu bash -c "cd /opt/maintain/maintain-saas && env QDRANT_MODE=server QDRANT_URL=http://127.0.0.1:6333 OLLAMA_HOST=http://host.docker.internal:11434 /opt/py312/bin/python scripts/seed_knowledge.py --replace && /opt/py312/bin/python scripts/seed_jtg5310_full.py"
  ```
- **已有数据的常规升级**：不要 seed（会清空重建，覆盖用户上传的台账案例）！只在确认集合空/首次部署时 seed。
