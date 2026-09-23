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
| 细目清单数据层（公共+租户清单 / CRUD / Excel 导入导出） | `services/maintain-saas/app/services/price_store.py` |
| 台账导入 | `services/maintain-saas/app/services/import_excel.py` |
| 养护规划 | `services/maintain-saas/app/services/planning.py` |
| 元数据 (SQLite/PG) | `services/maintain-saas/app/db.py` |
| 配置（全环境变量可覆盖） | `services/maintain-saas/app/config.py` |
| 提示词规则 | `services/maintain-saas/app/prompts/system_prompt.txt` |
| **病害成因分析 v3（2026-09-17 内核/补充包 + 可视化）** | 内核 `packs/_kernel/`（区域判定阈值/形态指纹/判据矩阵/置信度/耦合/可视化契约/叙述片段）；包运行时 `cause_pack.py`；区域判定 `cause_region.py`（第零步）；节假日三窗口 `cause_holiday.py`；可视化 `cause_visual.py`；红线校验 `cause_validate.py`；包工具 `scripts/pack_tool.py`；页面新增两图组件 `CauseRadar.vue`/`CauseConfidenceBars.vue` |
| **病害成因分析 v1 基础（2026-09-15）** | `cause_dict.py`（范围/形态/补丁类字典）、`cause_store.py`（三表+区域×季节分位数打标+包绑定表）、`cause_features.py`（路段聚合+滞后扫描/前移检伪/事件对齐/水荷耦合/养护±20m/阈值敏感性/时间可信度）、`cause_analysis.py`（提示词组装+JSON schema 校验+置信度校正+十段渲染+兜底）；接口 `/api/v1/cause/*`；页面 `/#/cause` |
| 前端页面 | `frontend/src/views/*.vue` |

**成因分析必读**：v3 实现与验收见 `docs/成因分析v3-补充包与可视化.md`；包契约与"加一个地区"手册见 `services/maintain-saas/packs/README.md`；
v1 设计/验收见 `docs/成因分析-实施方案.md` / `docs/成因分析-验收报告.md`。
三表 `weather_daily` / `holiday_calendar` / `cause_analysis_result` + `tenant_region_pack`（包绑定）
+ v3 扩展表 `geology_profile` / `hourly_traffic` / `utility_records` / `segment_city` / `cause_task`（批量任务落库）。
**气象/节假日/地质/车流/管网当前全部为 mock**（`data_source='mock'`，前端显示 MOCK 水印）：
生成脚本 `scripts/build_cause_mock_ext.py --target hneg|qa-demo|all`（本地 dev 专用，不爬真实数据；
接真实数据后按 `region_code + day` 覆盖即可，代码无需改）。演示租户 `qa-demo`（卡塔尔 · 干旱高温沙漠区口径）。
量产数据仍用 `scripts/build_cause_base.py --tenant <code> --years 10` 生成。
验收：`pytest tests/ -q`（103 项单测）、`scripts/verify_cause_v3.py`（51 项，内核/包/区域判定/可视化/红线）、
`scripts/run_cause_golden.py`（46 项，含真实 DeepSeek）、浏览器渲染 `local\backup\verify_cause_ui_v3.py`（40 项）、
mock 扩展数据核查 `local\backup\verify_mock_ext.py`（21 项）。
批量分析已改为**落库任务 + 断点续跑**：`POST /api/v1/cause/batch`（`limit=0` 为全量）、
`GET /api/v1/cause/batch/{task_id}`、`POST /api/v1/cause/batch/{task_id}/resume`、`GET /api/v1/cause/tasks`。
**加一个地区 = 加一个包目录 + `pack_tool.py bind`，不改任何内核代码**（有两条自动断言守着：内核纯净度 0 命中地区专名、虚构包 demo-x 不改代码即生效）。

**关键 API**：`GET /health`、`POST /api/v1/ask`、`POST /api/v1/ask/stream`(SSE)、`POST /api/v1/auth/register`、`GET /api/v1/auth/tenants`、`GET /api/v1/knowledge/template`(模板下载)、`POST /api/v1/knowledge/import`、`GET /api/v1/knowledge/collections|points`、`POST /api/v1/planning/analyze|projects`、`GET /api/v1/knowledge/price-items`、`GET /admin`、`GET/POST /api/v1/price-lists`、`GET/POST/PUT/DELETE /api/v1/price-items*`（含 `template`/`export`/`import`/`source`）。

### 3.1 细目清单（价格库，2026-09 改造）

- **数据**：PG 两表 `price_lists`（`tenant_code` 唯一；公共清单固定 `__public__`）+ `price_items`（`(list_id,item_no)` 唯一、`parent_no` 树）。建表在 `app/db.py::_init_price_tables`，服务启动自动建表。
- **公共清单**：启动时由 `data/price_list.json` 幂等种子化（不覆盖人工维护数据）；`POST /api/v1/price-items/seed-public?force=true` 强制重建。
- **取价链**：租户历史案例 → **本租户清单** → **公共清单（回退）** → 空（待现场踏勘）。回答新增字段 `price_source`（`tenant_case`/`tenant`/`public`/空），SSE 的 `search` 与 `done` 事件都带。
- **开关**（环境变量）：`PRICE_SOURCE=json` 一键退回文件模式；`PRICE_FALLBACK_PUBLIC=0` 禁止回退公共；`PRICE_CACHE_TTL` 清单缓存秒数（写操作主动失效，改价即时生效）。
- **容灾**：PG 不可用时自动回退读 JSON 文件（已实测返回 4940 元不中断）。
- **验证**：`tests/test_price_store.py`（临时 SQLite 自包含 11 例，含导入预览与批量改价）、`local/脚本/research/price_regression.py`（公共清单 294 行逐行对账 + 基准取价 + 租户生效/回退）、`price_api_test.py`（HTTP 端到端 16 项）、`price_batch_api_test.py`（导入预览/批量改价/批量删除 10 项）。验收基线：坑槽 40㎡=4940 元、水泥换板 10m³=5529.1 元、护栏 20m=4035.2 元。
- **管理端新增接口**（2026-09 交互优化配套）：`POST /api/v1/price-items/import/preview`（导入预览，不写库：新增/覆盖/无价/问题行 + 价格变化）、`POST /api/v1/price-items/batch-update`（`op=set|percent|delta`）、`POST /api/v1/price-items/batch-delete`。
- 细节见 `docs/细目清单模块说明.md`。

### 3.2 外部 BVR 库（巡查系统）接入与同步

- **连接**：`121.5.114.184:5432/bvr`（PostgreSQL 13.9，478 表/仅 19 张有数据）。只读接入 `app/services/bvr.py`（强制 readonly 会话 + SELECT 白名单 + 写关键字黑名单），`GET /api/v1/bvr/ping|tables` 可自检。凭据只走环境变量 `BVR_DB_URL` / `BVR_WRITE_DB_URL`（**用户明确授权后才能连**）。
- **同步**：细目清单 → 对方**独立 schema `bvr_ai`**（`bvr_t_price_list` / `bvr_t_price_item` / `bvr_t_price_sync_log`，命名对齐对方 `bvr_t_` + `crt_time/upd_time/delete_flag/org_code` 规范）。写入 `app/services/bvr_sync.py`（`_assert_scope()` 强制只写 `bvr_ai.*`），CLI `scripts/sync_price_to_bvr.py --init|--write-test|--sync|--verify|--rollback`，DDL `deploy/bvr/001_init_price_schema.sql`。
- **语义**：单向（我方→BVR）、幂等 upsert（主键沿用来源 id）、删除只软删 `delete_flag=1`、部分同步（`--list-id`）不影响范围外清单、支持按 `sync_batch_no` 回滚。
- 细节见 `docs/BVR库同步说明.md`；三级方案文档：能力清单 `docs/BVR数据-AI问答增强需求文档.md` → 总体方案 `docs/系统化优化方案-租户数据与问答效果.md` → 按有数据租户落地（实测：29 租户中仅 7 个有数据，其中只有 hneg 有病害明细 2,828 条/119 组合，其余 6 个是统计级、22 个无数据）见 `docs/优化方案-按有数据租户落地.md`；**用 hneg 做全链路样板与长期维护沉淀（H1~H5 + 9 个决策点）见 `docs/hneg样板工程方案.md`；已确认前提（D1 允许复制、13 病种名、dispose_type 字典、补丁/块状裂缝单列、映射走"反推+置信度"B 方案、合同价先用公共复制）与 T1~T14 执行清单见 `docs/最终优化清单-执行版.md`**。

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
（三套环境各自角色、以及"用线上测试库真实数据"的正确做法见 §5.1.3。）

### 5.1.1 ★ Ollama 是开发与生产的共同依赖（2026-09 线上事故教训）

- **生产容器不跑 Ollama**：prod 后端环境变量是 `OLLAMA_HOST=http://host.docker.internal:11434`、`LLM_MODEL=qwen3:1.7b`，
  即**生产问答完全依赖宿主机（Windows）上的 Ollama**。宿主机 Ollama 一停，生产每条提问都 **HTTP 500**（2026-09 实际发生过一次）。
- **必须绑 `0.0.0.0`**：Ollama 默认只监听 `127.0.0.1`，容器**永远连不上**；必须 `OLLAMA_HOST=0.0.0.0:11434` 启动。
- **自启已配置（无需管理员权限、且完全无窗口）**：
  1. **静默启动器** `local\脚本\启动Ollama服务.vbs`（VBS，`sh.Run "...ollama.exe serve", 0` → 窗口样式 0 = 不可见；幂等：已在跑就直接退出；路径用 `WScript.ScriptFullName` 相对定位，避免中文路径编码问题）；
  2. 启动文件夹快捷方式 `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\OllamaServe.lnk`
     → 指向 `wscript.exe //B "...\启动Ollama服务.vbs"`（登录自启）；
  3. 计划任务 `OllamaServeWatch`（每 15 分钟触发同一 VBS，`schtasks` 建的当前用户任务，无需提权）。
  （`schtasks /SC ONLOGON` 需要管理员，不可用；启动文件夹是等效替代。）
- **★ 必须无窗口**：用户明确要求"不要在桌面出现 Ollama 窗口"。**禁止用 `start /min`**（会留一个最小化控制台在任务栏）；
  必须用 VBS `Run(..., 0, False)`。验证方式：`Get-Process ollama | Select MainWindowHandle` → **0 = 无窗口**。
- **脚本要点**：`local\脚本\启动Ollama服务.cmd` 用 `start /min` 让任务立刻返回、Ollama 独立运行
  （否则计划任务超时会连带杀掉 Ollama）；内容保持 **ASCII**（cmd 代码页安全），路径用 `%~dp0..\ollama\ollama.exe` 相对定位，避免中文路径编码问题。
- **排查口诀**：生产问答 500 → 先看 `netstat -ano | findstr :11434`；没监听就 `schtasks /Run /TN "OllamaServeWatch"`，2 秒即恢复。

### 5.1.2 ★★ 生产容器环境变量：单一来源 `/opt/maintain/env.prod`（2026-09-15 规范化）

- **规范**：生产后端所有环境变量（`OLLAMA_HOST / LLM_MODEL / EMBED_MODEL / QDRANT_URL / DB_URL / CODER_*`）
  **只写在容器内 `/opt/maintain/env.prod`**（chmod 600），由 `/opt/start.sh` 用
  `set -a; . /opt/maintain/env.prod; set +a` 加载；**start.sh 里不再内联任何变量**。
  仓库副本：`deploy/prod/{env.prod,start.sh,restart-backend.sh,verify_prod.py,README.md}`。
- **容器内脚本**：`/opt/start.sh`（启动编排 + `[ENV]`/`[OLLAMA]` 前置自检）、
  `/opt/restart-backend.sh`（后端幂等重启；改 env.prod 后用它生效，**不必重启容器**）。
- **禁止的判断方式**：`docker inspect .Config.Env` **只显示 PATH**，别据此判断"变量丢了"；
  要看后端进程：`docker exec maintain-ubuntu sh -c "pid=$(pgrep -f '[u]vicorn app.main'|head -1); tr '\0' '\n' < /proc/$pid/environ | grep -E '^(OLLAMA|LLM|CODER|DB|QDRANT)'"`。
  （`pkill` 必须用 `'[u]vicorn'` 方括号写法，否则会匹配并杀掉自己的 shell。）
- **事故复盘（2026-09-15）**：start.sh 内联变量时**漏了 `CODER_*`** → 前端切 DeepSeek 模式 →
  `_stream_llm()` 抛 `RuntimeError: 未配置 DeepSeek Key` → **SSE 断流** → nginx 记
  `upstream prematurely closed connection` → 浏览器只显示 **"请求失败：network error"**。
- **四层加固**：① 变量抽到 env.prod（容器重建不再漏项）；② start.sh 前置自检并在启动日志明确报错；
  ③ 代码 `main.py::_ensure_provider_ready()` 在**建立 SSE 之前**返回 400 明确文案；
  ④ 健康巡检任务 **`MaintainProdHealth`**（每 15 分钟）——Ollama 掉线自动静默拉起、后端不可用自动
  `/opt/restart-backend.sh`，日志 `local\backup\prod_health.log`（实测演练：双杀 → 一条日志两处自愈）。
- **一键体检**：`python deploy\prod\verify_prod.py`（18 项：容器/端口/进程变量/Ollama 连通/nginx/两种模型真实提问），
  `--quick` 跳过 LLM 调用。**任何生产改动后必跑。**
- **排查映射**：前端"网络错误" → 先看 `docker exec maintain-ubuntu tail -30 /tmp/backend.log`（后端异常）
  + `tail -20 /var/log/nginx/error.log`（`upstream prematurely closed connection` = 后端崩，502/504 = 上游不可达）。

### 5.1.3 ★★ 三套环境的角色与数据策略（2026-09-17 用户定，最高优先级）

| 环境 | 位置 | 角色 | 数据 |
|---|---|---|---|
| **本地 dev** | 本机 5174/8000 + 容器 5433/6335 | 日常开发、回归、随便造数据 | `local/docker-data-dev/`，可随意破坏 |
| **线上测试环境** | `easyits@121.5.114.184:22222`，入口 `https://bvr-test.xiangsu.work/maintain/` | **本地开发好的功能一律先发到这里验证**（联调/验收/演示） | 该机 PG = **线上测试数据库** |
| 本地 prod 容器 | 本机 `maintain-ubuntu`（8090） | **已退役为"离线兜底/演示/恢复演练靶机"**，不再随新功能同步 | `local/docker-data/`（35 集合≈2.4GB） |

- **凭据**：`local/secrets/vm_121.5.114.184.env`（`local/` 被 .gitignore 整目录排除，**不入库**）；
  `ssh_run.py` 仍需当轮授权 `DSH_REMOTE_SSH_AUTHORIZED=1`。
- **★ 不要用开发环境直连线上测试库**：dev 会写（`init_dev_env.py` 重置、seed、价格回写、租户增删、向量重建），
  直连会破坏大家共用的测试环境；且跨公网到那台被业务占满的机器，迭代慢 10~20 倍。
- **要"真实数据"的正确姿势 —— 拉快照回灌本地**（真实、可反复、零风险）：
  ```powershell
  # 1) 测试环境产出：pg_dump + Qdrant 快照 + sha256（脚本已装：~/maintain/ops/backup.sh）
  # 2) 取回本机：python "local/脚本/tools/ssh_run.py" --get ~/maintain/backups/<最新>/ <本地目录>   （需当轮授权）
  # 3) 灌进 dev：docker exec -i maintain-dev-pg psql -U maintain -d maintain < dump.sql
  #    Qdrant：按集合恢复快照到 dev 的 6335（POST /collections/<名>/snapshots/recover）
  # 4) 只想查真实数据、不写：用 HTTP API 打 https://bvr-test.xiangsu.work/maintain/api/v1/...（只读、最省事）
  ```
- **发布**：`skills/maintain-saas-deploy`（§0.0 有"只更后端 vs 还要更什么"的对照表）。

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
local\脚本\停止服务.bat    # 停 5174/8000 + dev 容器（★ 默认不停 Ollama：生产也依赖它）
```

> **启动/停止脚本现状（2026-09-15 重写）**：`.bat` 只是**纯 ASCII 壳**，真逻辑在
> `local\脚本\dev_up.ps1` / `dev_down.ps1`（UTF-8 **带 BOM**，中文安全）。
> 旧版 `.bat` 在批处理里直接写中文 + `chcp 65001`，实测被 cmd 拆错行导致"启动卡死"，原因见 §9。
> 启动脚本会**轮询就绪**（PG `pg_isready` → Qdrant `/healthz` → 后端 `/health` → 前端 5174），
> 每步打印进度点；后端/前端输出分别落到 `local\backup\dev_backend.log` / `dev_frontend.log`。

> **后端/前端是"后台静默"运行的（2026-09-17 起）**：`Start-Process ... -WindowStyle Hidden`，
> **不弹 cmd 窗口、不进任务栏**，实时输出看上面两个日志文件。
> 之前用的 `-WindowStyle Minimized` 会留下**两个常驻的最小化黑窗口**（用户会以为"又弹出 cmd 了"）
> —— **最小化 ≠ 无窗口**；要真的没窗口必须 Hidden。仍经 `cmd.exe` 是因为要用 `set VAR=x&&`
> 注入环境变量（含 `local\secrets\*.env` 的 Key），且 cmd 能正确接收含中文路径的 Unicode 命令行。
> 验证方式：`Get-CimInstance Win32_Process -Filter "Name='cmd.exe'"` 里那两条服务壳的
> `MainWindowHandle` 应为 **0**；启动后 `Get-Process cmd | ? MainWindowHandle -ne 0` 应为空。
>
> ⚠️ 用工具（含各类改写脚本）编辑 `dev_up.ps1` / `dev_down.ps1` 后**必须确认 UTF-8 BOM 还在**：
> 很多编辑器会静默去掉 BOM，PS 5.1 随即按 ANSI 解码 → 中文乱码，并报出莫名其妙的解析错
> （实测：「标记 && 不是此版本中的有效语句分隔符」，指向的却是字符串里的 `set X=..&&` 那几行，
> 看着像逻辑错、其实是编码错）。一行校验：
> `$b=[IO.File]::ReadAllBytes($p); '{0:X2}{1:X2}{2:X2}' -f $b[0],$b[1],$b[2]` 必须是 `EFBBBF`；
> 丢了就补：`[IO.File]::WriteAllBytes($p, [byte[]](0xEF,0xBB,0xBF) + [IO.File]::ReadAllBytes($p))`。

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
| **前端选 DeepSeek 却提示"已自动改用本地模型"** | **不是 bug，是降级提示**：说明后端进程没有 `CODER_API_KEY`。开发环境靠 `local\secrets\*.env` 提供（`dev_up.ps1` 现在会自动注入，并打印"已注入本机密文"；找不到则打印 WARN）。手动起后端时四个变量要给全：`CODER_ENABLED=1`、`CODER_API_BASE=https://api.deepseek.com`、`CODER_MODEL=deepseek-v4-flash`、`CODER_API_KEY=...`；**缺 Key 时编码专家同样是 `ready=False`**（同一个变量） |
| 降级提示怎么读 | `provider_note` 非空 = 请求的模型没生效、已换本地模型（无 Key / Key 失效 / 云端超时）。**金额与用哪个模型无关**（程序算价），降级不影响造价正确性 |
| 脚本编码 | `.bat` 必须纯 ASCII、`.ps1` 带中文必须存 UTF-8 **BOM**、`.sh` 必须 LF；不要 chcp —— 见 §9（2026-09-15 两次真实事故） |
| 用 PowerShell 调接口测中文 | PS 5.1 的 `Invoke-RestMethod -Body <字符串>` 会把中文按 Latin-1 发出去 → 后端收到乱码 → 表现为"检索 0 命中、金额为空"。**测中文请求用 Python**（`json.dumps(..., ensure_ascii=False).encode('utf-8')`），现成脚本 `local\backup\dev_smoke.py`、`services\maintain-saas\scripts\llm_fallback_check.py` |
| 通配符找脚本 | `Get-ChildItem -Filter '*.ps1' \| Select-Object -First 1` 这类"取第一个"在同目录新增脚本后**会抓错**（实测：登录自愈误跑 `daily_backup.ps1` 3 次；巡检差点抓到自愈脚本）。显式传路径，或按名字里的 ASCII 关键词过滤（如 `-match 'Ollama'`） |
| 技能文件有两份 | 工作区 `skills\<name>\SKILL.md`（入库、团队共享）与 `~\.dsh\skills\<name>\SKILL.md`（**实际被加载**）。改完请两边同步，否则新会话读不到：`powershell -File local\脚本\tools\sync_skills.ps1` |

## 8. 关键约定

- **★ 提交与部署必须先经用户确认（2026 用户明确要求）**：任何 `git commit`/`git push`、生产部署（docker cp/镜像重建/容器重启/写生产数据 seed）都必须等用户本轮明确说"提交/部署/发布"；未确认一律不做；自动续跑中"规划含提交部署"不算确认。部署流程见技能 `maintain-saas-deploy`，其开头有同一条铁律。
- **★ 禁止未经授权连接外部服务器（2026 用户明确要求）**：不主动 SSH/连接任何外部主机（如 121.5.114.184:22222）；只读巡检也必须在用户当轮明确授权后进行；授权后的凭据/脚本用完即删，不留明文于工作区；用户说"断开/不允许连接"立即断开并清理。用户自有的 SSH 会话（如 Xshell）不得代关。
- 集合命名：`collection_tenant_{code}`，服务端解析，客户端不可指定
- **前端页面布局（新模块必须遵守）**：除「病害问答」ChatView 外，所有页面统一「flex 占满 .content + 四周固定 20px 边距 + 页面不整页滚动（超高内容内部滚动）+ 禁止 max-width 整页居中」；新模块照此实现。规范见 `docs/前端页面布局规范.md`（已在 views 样式注释中引用）
- 向量维度 1024（bge-m3），换模型需重建索引
- 生产/开发统一 LLM_MODEL=qwen3:1.7b（qwen3.5:4b 为备选大模型）
- 元数据库：dev/prod 均为 PostgreSQL（DB_URL 前缀 postgresql://），SQLite 仅历史
- 端口冲突时先查 `netstat -ano | findstr :端口`

## 9. Windows 脚本编码规范（2026-09-15 两次真实事故总结）

### 9.1 铁律

| 文件类型 | 规矩 | 不遵守的后果（实测） |
|---|---|---|
| `.bat` / `.cmd` | **内容必须 0 个非 ASCII 字节**；业务逻辑不要写在批处理里 | cmd 按"当前代码页"逐字节读文件：中文 Windows 双击是 936，脚本里再有 `chcp 65001` 就会丢字节/拆行，报 `'d' is not recognized`、`'|' was unexpected` 这类错 → 脚本半路死掉、窗口停在 `pause` → 用户看到的就是"**启动卡死**" |
| `.ps1` | 含中文必须存 **UTF-8 带 BOM**（PS 5.1 认 BOM）；否则内容保持纯 ASCII | 无 BOM 时 PS 5.1 按 ANSI 解码 → 中文乱码，写日志时还会抛 `UnicodeEncodeError`；**改写工具常静默去 BOM**，改完必查（§5.4） |
| 进容器执行的 `.sh` | **LF 行尾** + UTF-8（`.gitattributes` 已配 `*.sh text eol=lf`） | `#!/bin/bash\r` 直接 `bad interpreter` |
| 任何脚本 | **不要在脚本里 `chcp`**，也不要假定控制台编码 | 代码页属于调用方，脚本改不动调用方，只会让自己解析崩 |

### 9.2 本仓库现行（已验证可用）

- 启动/停止：`启动开发服务.bat`/`启动服务.bat`/`停止服务.bat`（纯 ASCII 壳）→ `dev_up.ps1` / `dev_down.ps1`（UTF-8 BOM，中文逻辑）；后端/前端 `-WindowStyle Hidden` **后台静默、无 cmd 窗口**（改完记得查 BOM，见 §5.4）
- 巡检/备份：`生产健康巡检.ps1`、`daily_backup.ps1`（纯 ASCII，日志行也是 ASCII）
- 容器脚本：`deploy/prod/*.sh`（LF、UTF-8），改完用 `deploy/prod/apply.ps1` 回灌（它会做 CRLF→LF）
- 排查顺序：脚本行为诡异 → **先怀疑编码/代码页**，再怀疑逻辑

### 9.3 同类坑：不要用 PowerShell `>` 接 docker 输出（备份事故）

- PS 5.1 的 `>` 默认写 **UTF-16LE**，并把 docker 的 UTF-8 输出**按 GBK 解码**后落盘 → 中文数据二次毁坏
  （`一师道路养护` → `涓€甯堥亾璺吇鎶?`）。此前 7 份 PG 备份**全部不可恢复**且 6 天无人发现。
- 正解：容器内 `pg_dump --encoding=UTF8 -f /tmp/x.sql` → `docker cp` 取回；
  校验必须 `psql -v ON_ERROR_STOP=1` **真恢复一遍**再比对行数（`deploy/prod/README.md` §八）。

### 9.4 养护数据现状（做"成因分析/养护归因"前必须知道）

- BVR 侧 `bvr_t_repair_info`（维修信息）、`bvr_t_risk_maintenance_plan`（养护计划）等**都是空表**
  （结构在、0 行，是留给未来回写的落点）；本地只有 `patrol_risk_point.dispose_type`（hneg 覆盖 **14%**）
  与坑槽日报（24 天、52 个坑槽）。
- 影响：任何依赖"养护历史"的分析（如病害成因分析里区分"新发 vs 修补失效"）**目前缺真实数据支撑**，
  只能近似；补齐要么靠对方回填工单，要么靠我方工具回写。
- 探查脚本（只读，凭据走 `BVR_DB_URL`）：`services\maintain-saas\scripts\bvr_maintenance_probe.py`

