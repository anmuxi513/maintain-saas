---
name: maintain-saas-deploy
description: Use when the user asks to 部署 / 发布 / 更新线上环境 / 把最新代码放到测试环境或服务器 / deploy or update the maintain SaaS on the online test environment (121.5.114.184, https://bvr-test.xiangsu.work/maintain/) from the 养护管理模型 workspace (C:\Users\cc\Desktop\CC\养护管理模型). Covers both the online test environment release flow and the legacy local maintain-ubuntu container.
---

# 养护管理 SaaS · 生产部署执行指南

> 目标：把**当前最新**的后端/前端代码部署到生产环境（maintain-ubuntu 容器）并验证生效。
> 面向：执行部署的智能体。读了本文件就能完整、安全地完成一次生产部署。
> 前置理解：系统逻辑与开发环境见技能 `maintain-saas-dev`。
> **目标服务器 121.5.114.184 部署手册**（前端 / 后端 / 数据库 / 向量库 / 模型逐层：放哪 → 怎么部署 → 怎么验证 → 怎么长期维护；
> 含执行清单、验收基线、风险处置）：`docs/部署说明-服务器121.5.114.184.md`；
> 现网容器（本机 `maintain-ubuntu`）的运维细节见 `deploy/prod/README.md`。

## 0.2 ★ 目标服务器的现行发布流程：**本地做好 → 一次上传 → 服务器 48 秒应用**

该机是**我们的线上测试环境**（同时承载对方 BVR 侧的测试环境：Xeon 2.5GHz 16 核被业务占满、内核 3.10、无 swap），**绝不在服务器上构建/调优/跑长任务**（慢 20 倍以上）。
标准流程（2026-09-17 实测）：

```
本地：① 改代码 → 本地 dev 环境回归（5174/8000/5433/6335）
      ② pwsh deploy/images/build.ps1 -Tag <新tag>              # 构建并导出 backend/web 镜像 tar
      ③ python deploy/images/export_qdrant_snapshot.py         # 导出本地 Qdrant 集合快照（替代服务器端 seed）
      ④ 上传：镜像 tar + 快照 + deploy/ops 脚本（ssh_run.py --put）
服务器：bash ~/maintain/ops/apply-release.sh <后端tag> [前端tag]
         → load 镜像 → 恢复快照 → 重建 Ollama（调优）→ 重建前后端 → 自检（实测 48 秒）
```

运维层（已安装）：`~/maintain/ops/` 9 个脚本 + `config.sh`；cron 三条（备份 02:00 / 体检每 15 分钟 / 对账每周一 03:00）。
新增租户用：`bash ~/maintain/ops/onboard-tenant.sh <租户编码…>`（台账直读本机 BVR，纯 DB 读写、不调模型，8 万行约 13 秒）。

**必须记住的三条实测教训**：
1. **知识库不要在服务器上 seed** —— CPU 推理 1~3 小时；改用本地快照恢复（22 秒）。
2. **Ollama 必须带调优参数**：`NUM_PARALLEL=2 / NUM_THREADS=8 / KEEP_ALIVE=30m` + 启动后后台预热。
   否则大 batch 会独占唯一槽位，一次 embed 拖到 34~155 秒，用户侧表现为"问答几分钟/网络错误"。
3. **`docker restart` 不会重读 `--env-file`** —— 改 env 必须重建容器（用 `start-all.sh` 或 `apply-release.sh`）。

## 0.0 ★★ 环境角色与长期约定（2026-09-17 用户定义，最高优先级）

| 环境 | 位置 | 角色与用途 | 数据 |
|---|---|---|---|
| 本地 dev | 本机 5174/8000 + 容器 5433/6335 | 日常开发、回归、随意造数据 | `local/docker-data-dev/`，可随意破坏 |
| **线上测试环境** | **121.5.114.184，SSH `easyits@121.5.114.184:22222`**，入口 `https://bvr-test.xiangsu.work/maintain/` | **本地开发好的功能一律先发布到这里验证**：联调、验收、给客户演示 | 该机 PG = **线上测试数据库**（`~/maintain/env.prod` 的 `DB_URL`/`BVR_DB_URL`/`BVR_WRITE_DB_URL`） |
| 本地 prod 容器 | 本机 `maintain-ubuntu`（8090） | **不再是日常环境**：只作离线演示/兜底、恢复演练靶机；不随新功能同步 | `local/docker-data/`（35 个集合，约 2.4GB） |

**长期流程**：本地改代码 + dev 回归 → 发布到**线上测试环境** → 在测试环境验收 → 之后才谈正式环境（正式环境尚未确定）。
用户原话："这个服务以后就当作线上的测试环境，它的数据库也是线上的测试数据库，本地开发好的功能就要放到这个测试环境上去。"

**凭据（2026-09-17 起改为长期保存）**：`local/secrets/vm_121.5.114.184.env`（`HOST/PORT/USER/PASS`）。
- 只在本机：`local/` 已被 `.gitignore` **整目录排除**，仓库会推到远端，**凭据绝不入库**。
- `ssh_run.py` 仍要求**当轮授权**（`DSH_REMOTE_SSH_AUTHORIZED=1`）才连；未经用户当轮明确要求不连、不探测。

**写权限边界（同一台机器上还有对方的容器/库，别碰）**：
- ✅ 可写：我们的 `~/maintain/`（`env.prod`、`secret.env`、`ops/`、镜像 tar、Qdrant 快照）、四个容器
  （`maintain-backend`/`maintain-web`/`maintain-qdrant`/`maintain-ollama`）、`maintain` 库、`bvr_ai` 镜像表。
- ⛔ 仍只读：对方的其它容器、`postgres:13.9` 上的 `bvr`(11GB)/`sics`/`wlmq` 等库（只经 `maintain_ro` 只读角色读 7 张表），
  除非用户当轮明确授权。**任何操作都不能影响对方业务。**

**版本更新粒度（"只更后端"什么时候成立）**：

| 改了什么 | 需要更新什么 |
|---|---|
| `app/` 业务逻辑、检索策略、prompt、接口字段（绝大多数迭代） | **只重建后端镜像**：`bash ~/maintain/ops/apply-release.sh <后端tag>`（实测 48 秒） |
| `frontend/`（养护管理端 SPA） | 重建 web 镜像（`deploy/images/build.ps1` 的前端 tag） |
| PG 结构/种子/字典（新表、新列、`init_dev_env`、`scripts/` 下 seed） | 在测试库执行迁移/seed（seed 脚本靠 `scripts/_seed_paths.py` 定位数据目录） |
| 切分/embedding/集合命名（影响检索质量） | 重新导出并恢复 Qdrant 快照（`deploy/images/export_qdrant_snapshot.py`） |
| nginx 路由/子路径/`VITE_BASE` | 重建 web 镜像（`nginx.conf` 随镜像走） |
| `deploy/ops/` 运维脚本 | `apply-ops.sh`（重装 ops + 三条 cron） |

> **sass-patrol**（对外主前端，独立仓库 `C:\Users\cc\Desktop\SAAS\sass-patrol`）通过 HTTPS 调我们的 API，
> **我们改后端不需要同步改它**；只有接口字段/事件名变了才需要它配合（其消费实现见 `src/composables/useAskStream.ts`）。

## 0. ⛔ 铁律一：未经用户**当轮明确要求**，禁止连接远程服务器 121.5.114.184

- **默认不连**：用户没在本轮说"连接/登录/看一下这台服务器"，就**不要**发起任何 SSH/SFTP 连接，也不要试探性探测。
- **凭据**：长期保存在 `local/secrets/vm_121.5.114.184.env`（本机私有、不入库，见 §0.0）；但"有凭据"≠"可连接"，
  每次连接仍需用户当轮授权（`DSH_REMOTE_SSH_AUTHORIZED=1`）。
- **即使获得授权，默认也只读**：该机除我方测试环境外，还跑着**对方的** 19 个容器与 `postgres:13.9` 上的 `bvr` 11GB 库。

## 0.1 ⛔ 铁律二：连上后（仅在用户明确授权时）**只读**

- 工具：`local/脚本/tools/ssh_run.py`（`--put/--get` 对这台机器**禁用**，只用于我们自己可控的主机）。
- **只允许**：`cat/grep/df/free/netstat`、`docker ps|images|logs|inspect|system df`、`psql ... -c "select ..."`。
- **禁止**（除非用户当轮明确授权）：建目录/传文件、`docker pull/rmi/run/stop/prune`、任何 `CREATE/INSERT/UPDATE/DELETE/GRANT`、
  修改对方容器或配置、清镜像腾空间。需要写操作的部署步骤**一律写进文档交管理员执行**。
- 连接用完即断（`ssh_run.py` 每次调用自建自断，无长连）；离开前确认本机无残留 ssh 进程/连接。
- 2026-09-16 只读巡检记录（供参考，勿据此重连）：CentOS 7.9 / glibc 2.17 / 内核 3.10 / Docker 20.10.17 / 磁盘仅剩 3.2G(99%) /
  空闲端口 8000·8001·8090·6333·11434 / `bvr` 库 `public.bvr_t_risk` 787,000 行 / `bvr_ai` 已建好（3 表、294 行价格）/
  我方 7 个租户在 BVR 有数据（hneg 101,615、blcd 40,000、szcar 18,314、dcsws 7,661、hbjtSaas 5,837、crswi 637、sz-saas 2）。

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

### 3.5 重启容器内后端（★ 必须走 /opt/restart-backend.sh）
```bash
# ★ 唯一正确姿势：脚本自己加载 /opt/maintain/secret.env + env.prod，幂等 + 强制重载
docker exec maintain-ubuntu bash /opt/restart-backend.sh --force
# 输出应包含：后端就绪 pid=... / [ENV] CODER_API_KEY injected=yes / 关键变量回显
```
> ⛔ **禁止**再手写 `docker exec -d ... env OLLAMA_HOST=... uvicorn ...` 这种内联变量启动方式：
> 一旦漏了 `CODER_*`（2026-09-15 生产事故就是这么来的）DeepSeek 模式会崩、SSE 断流成"网络 error"。
> 变量只在 `secret.env`（密钥）/ `env.prod`（其他）里，别的地方都不要写。
>
> 改完 `env.prod` / `secret.env` 后同样用 `--force`（不加 `--force` 时脚本发现后端健康会直接返回、**不重载配置**）。

### 3.6 改了生产配置/脚本文件（回灌）
`deploy\prod\` 下的 `env.prod`、`secret.env.example`、`start.sh`、`restart-backend.sh` 是仓库副本，
**容器重建后会回到镜像里的旧版本**。一条命令回灌（含密钥注入 + 重启 + 体检）：

```powershell
powershell -ExecutionPolicy Bypass -File deploy\prod\apply.ps1
```
变体：`-ConfigOnly`（只回灌不重启）、`-SkipVerify`、`-Key 'sk-...'`、`-NoBackup`；
密钥来源顺序：`-Key` → `-KeyFile` → `$env:CODER_API_KEY` → `local\secrets\prod_secret.env`。
细节见 `deploy/prod/README.md` §二。

### 3.7 清理备份（确认稳定后）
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

**一键体检（推荐，20 项）**：`python deploy\prod\verify_prod.py`（`--quick` 跳过 LLM 调用）
—— 覆盖容器/端口/后端进程变量/密钥治理/Ollama 连通/nginx/两种模型真实提问。

## 5. 回滚（部署出问题）

```bash
# 恢复备份代码
docker exec maintain-ubuntu bash -c "rm -rf /opt/maintain/maintain-saas && cp -r /opt/maintain/maintain-saas.bak /opt/maintain/maintain-saas"
# 重启后端（唯一姿势）
docker exec maintain-ubuntu bash /opt/restart-backend.sh --force
# 验证恢复后 /health + 问答正常
python deploy\prod\verify_prod.py
```

## 6. 常见坑

| 坑 | 说明/解法 |
|---|---|
| ★ 用内联 env 启动后端 | **禁止**。漏 `CODER_*` → DeepSeek 崩 + SSE 断流（2026-09-15 事故）。一律 `docker exec maintain-ubuntu bash /opt/restart-backend.sh --force` |
| 改了 env.prod / secret.env 不生效 | 不加 `--force` 时脚本发现后端健康会直接返回（不重载）。必须 `--force` |
| 容器重建后配置又丢了 | 容器内 `/opt/*.sh`、`/opt/maintain/env.prod` 会被镜像旧版覆盖 → 跑 `apply.ps1` 回灌（含密钥注入） |
| 覆盖了容器内 data/ | 容器 `/opt/maintain/maintain-saas/data/` 里有**容器自己的** maintain.db/qdrant_local（LocalMode 残留）——若你整体 docker cp 了本地 maintain-saas 会把本地 data 覆盖进去。**只覆盖 app/ scripts/ requirements.txt** |
| 忘记重启后端 | docker cp 后不重启 = 旧代码还在跑。重启后确认进程：`docker exec maintain-ubuntu bash -c "ps aux \| grep '[u]vicorn app.main'"` |
| 依赖没装 | 新增依赖后必须 pip install，否则 import 报错 |
| 端口连错 | 生产验证用 8001（后端）、8090（前端）、6333（Qdrant）、5432（PG）；**不是**开发用的 8000/5174/6335/5433 |
| LLM_MODEL | 生产固定 qwen3:1.7b（env 已含）；health 端点的 "qwen3.5:4b" 字样是硬编码展示，勿误解 |
| docker cp 目录斜杠 | 拷目录内容用 `dist\.`（结尾带 `.`）或 `app` 整目录；注意 Windows PowerShell 路径 |
| 密钥/明文 | `CODER_API_KEY` 只放 `local\secrets\prod_secret.env`（git 忽略）与容器 `/opt/maintain/secret.env`(600)，**任何脚本、文档、env.prod 里都不要出现明文** |

## 6.5 生产"不会被用不了"的三道保险（2026-09-15 起）

1. **优雅降级（LLM）**：请求 DeepSeek 但无 Key / Key 失效 / 云端超时 → 后端**自动改用本地模型**作答，
   响应带 `provider`/`fallback`/`provider_note`，前端显示"本次已自动改用本地模型"；
   流式中途断连则保留已生成内容 + 提示。仅当**本地 Ollama 也挂**才返回 503 / 可读 SSE 兜底消息。
2. **优雅降级（检索）**：embedding（bge-m3）也在宿主 Ollama 上，Ollama 掉线时 `retrieval.search()`
   不再抛异常，改为「结构化字段过滤 + 文本匹配」通道继续召回，全量/速答**照常作答**，
   响应带 `search_note`（前端显示"向量检索通道不可用…"）。验收脚本：
   `scripts/vector_fallback_check.py`（宿主机/容器内均可跑，14 项）。
   ⚠️ 部署 retrieval 改动后务必回归"正常态命中数"（hneg 正常 general=3/tenant=3）。
3. **启动自检**：`/opt/start.sh` 打印 `[ENV]`（必需变量、密钥 injected）与 `[OLLAMA]`（宿主可达性）行。
4. **巡检自愈**：任务 `MaintainProdHealth` 每 15 分钟检查（**Docker 引擎 → 容器 → Ollama → 后端**），
   异常自动拉起并写 `local\backup\prod_health.log`；另有登录后自愈 `LoginSelfHeal.lnk`（静默跑一次巡检）。

> 注意：巡检周期内 Ollama 掉线属"已降级可答"状态（检索质量下降），15 分钟内会被自动拉起。

## 6.6 宿主重启后的恢复链（重要，2026-09-15 事故）

**事故证据**：09-14 20:34 Windows Update 无人值守重启 → 直到 09-15 08:45 才有人登录 →
Docker Desktop / Ollama / 容器约 12 小时未运行。本机是 Windows 10 Home，
Docker Desktop（`HKCU\Run`）与 Ollama（启动文件夹）都是**登录会话级自启**。

**恢复链**（登录后应完全自动）：开机 →（自动）登录 → Docker Desktop → WSL2 引擎 →
容器（`restart=unless-stopped`）→ 容器内 `/opt/start.sh` 拉起 PG/Qdrant/后端/nginx；
Ollama 由启动文件夹 VBS 起；三者任一滞后/失败由巡检与登录自愈补齐。

**判据与排查**：

```bash
docker inspect -f '{{.State.Running}} {{.State.StartedAt}}' maintain-ubuntu   # 容器何时起来的
docker version --format '{{.Server.Version}}'                                  # 引擎是否在
docker start maintain-ubuntu                                                   # 容器被停掉时手动拉起
```

- 若"无人登录"：`Winlogon\AutoAdminLogon` 必须为 1（账号无密码 → 不存密码）。
  脚本：`local\脚本\enable_autologon.ps1`（**需管理员**，会弹 UAC）。
  **2026-09-15 已启用并通过静态验收**（`AutoAdminLogon=1`、`DefaultPassword` 空、`AutoLogonCount` 无、
  账号 Local/PasswordRequired=False、Docker Desktop 与两个启动项/任务齐备）。
- **重启后验收（一条命令，PW1 即可）**：
  `powershell -NoProfile -ExecutionPolicy Bypass -File "local\<scripts dir>\tools\boot_acceptance.ps1"`
  → 判四项证据：开机→登录间隔 <3 分钟 / 容器 StartedAt≥开机时间 / `8001/health` 正常 /
  巡检日志本次开机后 `OK ...` 且无 `ALERT boot-to-logon gap`。**早于配置时间的那次开机判 SKIP**，
  需下次重启后才判定（详见 `deploy/prod/README.md` §七）。
- 回滚：管理员执行 `reg add "HKLM\...\Winlogon" /v AutoAdminLogon /t REG_SZ /d 0 /f`。
- 未开启自动登录时，**任何无人值守重启都会让生产停到有人登录为止**（这是已知残余风险）。
- 部署后/重启后验证：`python deploy\prod\verify_prod.py`（20 项）。

## 7. 何时需要额外做 seed

- **新部署、集合为空**（`curl :6333/collections` 为空）→ 需 seed：
  ```bash
  docker exec maintain-ubuntu bash -c "set -a; . /opt/maintain/secret.env 2>/dev/null; . /opt/maintain/env.prod; set +a; cd /opt/maintain/maintain-saas && /opt/py312/bin/python scripts/seed_knowledge.py --replace && /opt/py312/bin/python scripts/seed_jtg5310_full.py"
  ```
  （同样从 env 文件取变量，避免内联漏项）
  > 5 个 seed 脚本（`seed_knowledge` / `seed_jtg5310_full` / `seed_asphalt_spec` / `seed_cement_spec` / `seed_cjj36`）
  > 通过 `scripts/_seed_paths.py` 自动定位种子目录：优先 `$SEED_DATA_DIR`，其次上溯找含目标文件的 `data/`，
  > **同时兼容生产布局 `/opt/maintain/data/` 与仓库布局 `<工作区>/data/`**（2026-09-16 修：此前 3 个规范脚本按仓库布局硬编码，部署到 `/opt/maintain` 会找不到文件）。
- **已有数据的常规升级**：不要 seed（会清空重建，覆盖用户上传的台账案例）！只在确认集合空/首次部署时 seed。

## 9. 数据同步（dev → prod，代码部署**不含数据**）

生产库是空的、而开发库已有 BVR 台账时，需要把**数据**搬过去（`sync_patrol_data.py` 需要 BVR 凭据；
没凭据就走本节）。完整命令与实测数据见 `deploy/prod/README.md` §九，要点：

```powershell
$T='--table=patrol_risk_point --table=patrol_risk_daily --table=patrol_pothole_daily --table=patrol_check_task --table=patrol_advice_log --table=bvr_risk_type_map --table=bvr_dict'
# 1) 写库前备份生产侧；2) 从 dev 导出 --data-only --column-inserts
# 3) 拷入生产 → truncate 目标表 → psql -1（单事务）+ ON_ERROR_STOP=1 导入
# 4) Qdrant 租户案例按 id 补差：python local\backup\sync_qdrant_tenants.py --apply（dry-run 先行）
```

| 坑 | 现象 | 处理 |
|---|---|---|
| **建表缺列** | 导入报 `column "category" of relation "bvr_risk_type_map" does not exist` | 9 个列原先只在同步函数的 ALTER 里补；已修复 `patrol_store.py` 的 CREATE TABLE（2026-09-15），旧库由 ALTER 兜底 |
| **半途失败留脏数据** | 再次导入报主键冲突 | 每轮先 truncate + `psql -1` 单事务 |
| PowerShell 里拼 SQL 带 `\|\|` | 整段命令解析失败、什么都没执行 | SQL 放进 `.sh` 用 `docker cp` 执行；别在 PS 双引号串里拼 SQL |
| 成因分析无数据 | 页面显示"该租户没有路面病害数据" | 先同步 patrol 台账；再在容器内跑 `scripts/build_cause_base.py --tenant <code> --years 10` 生成 mock 气象/节假日 |

## 8. 备份（动手部署前先确认它是好的）

```powershell
Get-Content local\backup\backup.log -Tail 20    # 期望：PG restore self-test: PASS / checksum ok / empty=0
```

- 备份脚本：`local\脚本\daily_backup.ps1`（计划任务 `MaintainDailyBackup`，每日 02:00）。
  **只改这一个**；`每日自动备份.ps1` 现在只是薄封装（曾是重复实现）。
- 两个必须遵守的写法（2026-09-15 踩过，详见 `deploy/prod/README.md` §八）：
  1. **不要用 PowerShell `>` 接 docker 输出**：会写成 UTF-16 **并把 UTF-8 中文按 GBK 毁掉**。
     正解：容器内 `pg_dump -f /tmp/x.sql` → `docker cp` 取回。
  2. **psql 恢复必须加 `-v ON_ERROR_STOP=1`**：否则遇错继续、退出码仍为 0，坏备份会被当成好的。
- 恢复自检靠"临时 PG 集群"（`maintain` 角色没有 createdb 权限，不能建临时库）：initdb → 恢复 → 逐表比对行数。
- 部署前若发现 `VERIFY FAIL` / `checksum` 异常：**先查备份，再动生产**。
- 写脚本前先看编码规范：**`.bat` 纯 ASCII、`.ps1` 带中文要 UTF-8 BOM、容器内 `.sh` 必须 LF、脚本里不要 `chcp`**
  （见技能 `maintain-saas-dev` §9，2026-09-15 两次真实事故：批处理拆行导致"启动卡死"、`>` 重定向让备份全废）。
