---
name: maintain-saas-deploy-test
description: Use when the user asks to 部署测试环境 / 部署到测试环境 / 发布到测试环境 / 把数据前端后端都部署好 / 同步数据到测试环境 / deploy or sync the maintain SaaS to the UAT test environment (121.5.114.184, https://bvr-test.xiangsu.work/maintain/) from the 养护管理模型 workspace (C:\Users\cc\Desktop\CC\养护管理模型). Covers the ONE-CLICK flow that deploys 后端 + 前端 + 数据 together and keeps UAT data equal to local dev data (PG table intersection + column top-up + Qdrant snapshot + parity check).
---

# 养护管理 SaaS · 一键部署测试环境（含数据一致）

> 用户说「**部署测试环境**」= 执行本技能：把**后端 + 前端 + 数据**一起部署到 UAT，并尽量保证 UAT 数据与本地 dev 一致。
> 系统逻辑见 `maintain-saas-dev`；数据库口径见 `maintain-saas-db`；纯代码发布见 `maintain-saas-deploy`。
> **2026-09-24 首次完整跑通**（本文件末尾有实测记录与全部踩坑）。

## 0. 一行命令

```powershell
$env:DSH_REMOTE_SSH_AUTHORIZED='1'        # 用户当轮授权（说"部署测试环境"即为授权）
powershell -ExecutionPolicy Bypass -File "local/脚本/部署测试环境.ps1"
# 变体：-SkipData 只发代码 | -SkipWeb 只发后端 | -SkipQdrant 数据只同步 PG | -BuildOnly 只本地 | -DryRun | -Yes
```
> 本机没装 PowerShell 7（pwsh）时脚本会自动回退 `powershell`。

## 1. 工作流（8 步，均已实测）

```
[0] 前置检查   dev 容器在跑? 后端健康? 是否已授权?
[1] 构建镜像   build.ps1 -Tag <tag> → local/images/{backend,web}-<tag>.tar
[2] 导出数据   export_dev_data.py --tables-from
               ★ 自动查 UAT 表清单并与本地取交集（否则本地独有表会让整批导入失败）
               ★ Qdrant：导出本地非空集合快照
[2.5] 生成补列 SQL  compare_columns.py --sql <包>/fix_columns.sql
               ★ UAT 表由代码 CREATE TABLE IF NOT EXISTS 建，已存在的表不会自动加新列
[3] 上传       镜像 tar + 数据包(含 fix_columns.sql) + sync-data-in.sh
               ★ --put 目录是"把内容放进目标目录"，远端路径必须自己带 tag 子目录
[4] 应用代码   apply-release.sh <beTag> [webTag]（load 镜像 → 重建容器 → 自检，约 43 秒）
[5] 数据同步   sync-data-in.sh <远端包> --with-qdrant
               备份 → 补列 → 恢复 Qdrant 快照 → truncate → 单事务导入
[6] 一致性校验 check_parity.py（PG 逐表行数；Qdrant 逐集合点数需 SSH 隧道）
[7] 报告       版本/数据量/一致性/入口/回滚
```

## 2. 关键设计（每条都对应一次真实故障）

| 设计 | 原因（实测故障） |
|---|---|
| **导出必须取表交集** | 本地 58 张表 vs UAT 15 张；全量导出导入报 `relation "public.bvr_t_risk" does not exist`，整批回滚 |
| **导入前先补列** | UAT 表结构落后 → `column "schema_version" of relation "cause_analysis_result" does not exist`；本地生成 `ALTER TABLE ADD COLUMN IF NOT EXISTS`（幂等）后导入成功 |
| **TRUNCATE 用 heredoc 落文件** | `psql -c "DO \$\$...\$\$"` 经多层 shell（本地→docker exec→容器 bash）会把 `$$` 展开成 **PID**，报 `syntax error at or near "49188"` |
| **truncate + `psql -1` + `ON_ERROR_STOP=1`** | 单事务，失败整体回滚，不留脏数据 |
| **导入前必须备份** | 覆盖式同步的唯一安全网（`~/maintain/backup/pre-sync-*`） |
| **Qdrant 快照 `priority=snapshot` 覆盖** | 快（22 秒），替代服务器端 seed（CPU 要 1~3 小时） |
| **默认不 prune** | UAT 有本地没有的租户集合（真实数据）；prune 会删掉它们 |
| **`.ps1` 必须 UTF-8 BOM** | `build.ps1` 缺 BOM → PS 5.1 中文乱码 → **整脚本解析失败、构建根本没执行**（write/edit 工具会静默去 BOM，改完必查前三字节 `EFBBBF`） |

## 3. 一致性校验

```powershell
python "local/脚本/tools/check_parity.py" --pg-only    # PG：本地 5433 vs UAT（直连）
# 含 Qdrant 需先起隧道（UAT 的 6333 只绑 127.0.0.1）：
#   ssh -N -L 6336:127.0.0.1:6333 easyits@121.5.114.184 -p 22222
python "local/脚本/tools/check_parity.py" --json local/datapack/<tag>/parity.json
```
- 输出 `本地 / UAT / OK|不一致|仅本地|仅UAT`；**退出码 1 = 有不一致**。
- **"仅本地"通常是正常的**：卡塔尔 `qa_*`（21 张）、`bvr_t_risk`、`cause_task` 等 UAT 没有。
- **两面可能互补**：本地 PG 数据全、向量少；UAT 反之。若要把 UAT 独有的租户向量也补齐到本地，用「反向快照」：在 UAT 导出 → 恢复到本地 6335。

## 3.5 ★★ 前端必须按「子路径」构建（否则整站资源 404）

UAT 入口是 **`https://bvr-test.xiangsu.work/maintain/`**（对方 nginx 只透传 `/maintain/` 前缀到我们容器）。
若 dist 用默认 `base='/'` 构建，index.html 会引用 `/assets/...` → 对方 nginx 上不存在 → **整页 JS/CSS 全 404、白屏**。

**正确构建命令**（`build.ps1` 只拷贝 `frontend/dist`，**不做 npm build**，所以必须先在本地手动构建）：
```powershell
cd frontend
$env:PATH = "C:\nvm\v22.22.2;" + $env:PATH      # ★ 本机默认 node 可能是 v16，Vite 8/rolldown 需 Node 20+
$env:VITE_BASE     = '/maintain/'
$env:VITE_API_BASE = '/maintain/api/v1'
$env:VITE_API_ROOT = '/maintain/api'
npm run build
# 校验：dist/index.html 里必须是 /maintain/assets/... 而不是 /assets/...
Select-String -Path dist\index.html -Pattern 'assets/'
```
然后再 `build.ps1`（或用手工方式只重建 web 镜像）——`Dockerfile.web` 会把同一个 dist 同时放到
`/usr/share/nginx/html/` 与 `/usr/share/nginx/html/maintain/`，配合 `nginx.conf` 的 `/maintain/` location，
**根路径与子路径两种部署都能用**。

> 实测（2026-09-24）：漏了 `VITE_BASE` → `GET /assets/index-*.js 404` 全站白屏；按上述重建后
> `/maintain/` = 200、`/maintain/assets/*.js` = 200、`/maintain/api/v1/auth/tenants` = 200。

### 只重建 web 镜像（后端没变时，避免动 Ollama/backend）
```powershell
$ctx = "local/tmp/webctx"; Remove-Item $ctx -Recurse -Force -EA SilentlyContinue
New-Item -ItemType Directory -Force -Path $ctx | Out-Null
Copy-Item "frontend/dist" "$ctx/dist" -Recurse -Force
Copy-Item "deploy/images/nginx.conf" "$ctx/nginx.conf" -Force
docker build --provenance=false --sbom=false -f deploy/images/Dockerfile.web -t maintain/web:<新tag> $ctx
docker save -o "local/images/maintain-web-<新tag>.tar" maintain/web:<新tag>
# 上传后服务器侧（绝对路径、逐行独立）：
#   docker load -i /home/easyits/maintain/images/maintain-web-<新tag>.tar
#   docker rm -f maintain-web
#   docker run -d --name maintain-web --restart unless-stopped --network maintain-net -p 8090:80 \
#     --memory=256m --security-opt seccomp=unconfined --log-opt max-size=20m --log-opt max-file=3 \
#     maintain/web:<新tag>
```

## 4. 红线

1. 写 UAT 必须先获用户当轮确认；`ssh_run.py` 需 `DSH_REMOTE_SSH_AUTHORIZED=1`。
2. 只写 `maintain` 库与我方集合；**绝不碰** `bvr` / `sics` / `wlmq` / `test`。
3. 导入前备份失败 → 中止（脚本已实现）。
4. 不在服务器构建/seed/跑长任务（该机 load 3~15、磁盘 89~96%）。
5. 上传前注意磁盘：UAT 根分区常年高位，**先清理 `~/maintain/images` 旧 tar**（当前在用的镜像保留）。

## 5. 常见坑速查

| 现象 | 处理 |
|---|---|
| `relation "xxx" does not exist` | 本地有 UAT 没有的表 → 导出必须 `--tables-from` 取交集 |
| `column "xxx" ... does not exist` | UAT 表结构落后 → 本地 `compare_columns.py` 生成补列 SQL，随包上传（sync-data-in 自动执行） |
| **`permission denied for table xxx`** | 用 postgres 超级用户建的表 owner=postgres，应用连 maintain 无权限 → **必须 `ALTER TABLE ... OWNER TO maintain`**（见 §5.1） |
| **目标库完全没有这些表** | 需先建表：`export_missing_tables.py` 导出 schema.sql + data.sql → 建表 → 导入（见 §5.2） |
| `syntax error at or near "49188"` | `$$` 被 shell 展开成 PID → 用 heredoc 落 SQL 文件 |
| **`docker cp` 报 `lstat //xxx.sql: no such file`** | `docker cp` 的相对路径**不跟随 shell 的 cd**（在 docker 客户端 cwd 解析）→ **必须用绝对路径** |
| **`ssh_run.py --file` 里变量不生效** | `--file` 模式**每行独立执行**（各自新 shell）→ 每行必须自包含，不能用跨行变量；且 heredoc 跨行不可用（改用"本地写 SQL 文件 → 上传 → psql -f"） |
| `.ps1` 报莫名语法错 / 中文乱码 | BOM 丢了 → 前三字节必须是 `EFBBBF` |
| 上传后远端找不到 `datapack/<tag>` | `--put` 把目录内容放进目标目录 → 远端路径要写全 `.../datapack/<tag>` |
| Qdrant 对比全 `[SKIP]` | 需 SSH 隧道（见 §3） |

### 5.1 表 owner 修复（建表后必做）

用 postgres 超级用户执行 `CREATE TABLE` 后，表归 postgres；而应用与校验脚本都用 `maintain` 连接 → 报 `permission denied`。
上传 `fix_owner.sql` 后执行（模板 `local/tmp/fix_owner.sql`）：

```sql
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP
    EXECUTE 'ALTER TABLE public.' || quote_ident(r.tablename) || ' OWNER TO maintain';
  END LOOP;
  FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname='public' LOOP
    EXECUTE 'ALTER SEQUENCE public.' || quote_ident(r.sequencename) || ' OWNER TO maintain';
  END LOOP;
END $$;
```
验证：`select tableowner, count(*) from pg_tables where schemaname='public' group by tableowner;` → 应全部 `maintain`。

### 5.2 目标库缺失表的同步（本地独有表）

```powershell
python "local/脚本/tools/export_missing_tables.py" --tag <tag>-missing   # 自动找差异表 → schema.sql + data.sql
python "local/脚本/tools/ssh_run.py" --put "local/datapack/<tag>-missing" "~/maintain/datapack/<tag>-missing"
# 服务器（绝对路径 + 逐行独立）：
#   docker cp <绝对路径>/schema.sql postgres:/tmp/s.sql
#   docker exec postgres bash -c "psql -h 127.0.0.1 -U postgres -d maintain -v ON_ERROR_STOP=1 -f /tmp/s.sql"
#   docker cp <绝对路径>/data.sql postgres:/tmp/d.sql
#   docker exec postgres bash -c "psql -h 127.0.0.1 -U postgres -d maintain -1 -v ON_ERROR_STOP=1 -f /tmp/d.sql"
# 然后按 §5.1 修 owner
```
实测：44 张本地独有表（卡塔尔 `qa_*` 系列）→ 建表 + 179MB 数据导入成功，表数 15 → **59**，与本地全等。

## 9. ★ 快速路径（2026-09-24 复盘后的目标流程）

> 首次部署踩了 14 个坑（逐条见 `local/文档/测试环境部署复盘与提速.md`）。现已全部自动化，**正常情况应一条命令 ≈10 分钟完成**。

```powershell
# ① 预检（30 秒，自动拦截环境类坑；主脚本也会自动跑这一步）
python "local/脚本/tools/deploy_precheck.py"

# ② 一键部署（主脚本内含：预检 → 构建 → 导出 → 上传 → 应用 → 校验）
$env:DSH_REMOTE_SSH_AUTHORIZED='1'
powershell -ExecutionPolicy Bypass -File "local/脚本/部署测试环境.ps1" -Yes

# ③ 日常只发代码（最快，跳过数据包上传）
powershell -ExecutionPolicy Bypass -File "local/脚本/部署测试环境.ps1" -SkipData -Yes
```

**耗时构成**：预检 30s → 构建 ~3min（后端 324MB + 前端 211MB）→ 上传 ~5min → 服务器应用 43s → 数据导入 21s → 校验 1min。

### 9.1 已自动化的防坑清单

| 坑 | 现在的自动化 |
|---|---|
| `.ps1` 缺 BOM → 脚本不执行 | 预检项 1 检查全部 .ps1；脚本改完补 BOM |
| Node 版本过低（v16）→ Vite 8 构建失败 | 预检项 2 检测并给出 `C:\nvm\v22.22.2`；`build.ps1 -WebBase` 自动找 Node 20+ |
| 前端非子路径构建 → 线上 404 白屏 | 预检项 3 校验 dist 前缀；`build.ps1 -WebBase /maintain/` 自动构建 + 校验（不合格直接中止） |
| 目标库缺表 → 整批导入回滚 | `export_dev_data.py --tables-from` 自动取交集 |
| 目标库缺列 → 导入报错 | `compare_columns.py` + `sync-data-in.sh` 自动补列 |
| 表 owner 是 postgres → permission denied | **`sync-data-in.sh` 已内置 owner 统一修复** |
| `$$` 被 shell 展开成 PID | `sync-data-in.sh` 用 heredoc 落文件 |
| `docker cp` 相对路径 / `--file` 变量不跨行 | skill §5 记录；模板一律绝对路径、逐行自包含 |

### 9.2 部署后要做的一件事

**修复过权限/表后，提醒使用 DBeaver 的人 `Invalidate/Reconnect`**（客户端会缓存旧的权限元数据，否则会看到已修复的错误）。

### 9.3 一键构建参数速查

```powershell
# 后端 + 前端（子路径，推荐：会自动 npm build 并校验前缀）
powershell -File deploy/images/build.ps1 -Tag 20260924 -WebBase /maintain/
# 只发后端
powershell -File deploy/images/build.ps1 -Tag 20260924 -SkipWeb
# 指定 Node 目录（默认自动探测）
powershell -File deploy/images/build.ps1 -Tag x -WebBase /maintain/ -NodeDir C:\nvm\v22.22.2
```

## 6. 回滚

```bash
# 代码：换回上一个 tag（旧镜像保留，秒级）
bash ~/maintain/ops/apply-release.sh <上一个beTag> <上一个webTag>
# 数据：用 pre-sync 备份恢复
docker cp ~/maintain/backup/pre-sync-<stamp>/maintain.dump postgres:/tmp/r.dump
docker exec postgres bash -c "pg_restore -h 127.0.0.1 -U postgres -d maintain --clean --if-exists /tmp/r.dump"
```

## 7. 文件清单

| 文件 | 作用 |
|---|---|
| `local/脚本/部署测试环境.ps1` | **一键入口**（8 步编排，含确认闸门） |
| `local/脚本/tools/export_dev_data.py` | 导出数据包（`--tables` / `--tables-from` 取交集） |
| `local/脚本/tools/compare_columns.py` | 表结构列对比 + 生成补列 SQL |
| `local/脚本/tools/export_missing_tables.py` | **本地独有表**：导出建表 SQL + 数据 SQL |
| `local/脚本/tools/check_parity.py` | 一致性校验（PG 行数 + Qdrant 点数） |
| `deploy/ops/sync-data-in.sh` | UAT 侧数据应用（备份→补列→快照→truncate→单事务导入） |
| `deploy/ops/apply-release.sh` | UAT 侧代码应用 |
| `deploy/images/build.ps1` | 本地构建镜像（**需 BOM**） |

## 8. 实测记录（2026-09-24 首次完整部署）

| 项 | 值 |
|---|---|
| 镜像 | 后端 `py312-20260924` 323.8MB / 前端 `20260924` 210.8MB |
| 数据包 | PG 88.3MB（**15 张交集表**）+ Qdrant 7 快照 455MB |
| 应用代码 | apply-release 43 秒（load + 重建 Ollama/backend/web + 自检通过） |
| 数据导入 | 21 秒；`patrol_risk_point` 101511 行、`tenants` 30 个、`weather_daily` 7563 行 |
| 补列 | 3 张表共 28 列（patrol_risk_point 9 / weather_daily 17 / cause_analysis_result 2） |
| 一致性 | PG 15 张共有表 **100% 一致**；Qdrant 8 个共有集合**全部一致**（asphalt 409/cement 316/cjj36 367/general 39/jtg5310 33/blcd 46/hneg 114） |
| **第二轮（补齐缺失表）** | 44 张本地独有表（卡塔尔 `qa_*` 等）建表 + 179MB 数据导入 → 表数 **15 → 59**；修 owner 后 **PG 全 59 张表 100% 一致（不一致 0 项）** |
| 未同步 | ~~UAT 独有 5 个租户向量集合~~ → **2026-09-24 已反向补齐**（见 §10）：crswi 13/dcsws 18/hbjtSaas 22/szcar 14/tenant_1 4 现已导入本地 |
| **最终一致性** | PG **59/59 张表一致**；Qdrant **12 个非空集合全部一致**（不一致 0）；本地 dev 时区已统一 Asia/Shanghai |

---

## 10. 反向同步：把 UAT 独有的数据补回本地（Qdrant 双向对齐）

当 UAT 有本地没有的向量集合（对方真实租户数据）时，**不要 prune 删除**，而是反向补齐：

```bash
# 1) 服务器：对目标集合创建快照
for c in <集合1> <集合2> ...; do curl -s -m 300 -X POST "http://127.0.0.1:6333/collections/$c/snapshots?wait=true" -o /dev/null -w "$c -> %{http_code}\n"; done

# 2) 服务器：把最新快照从容器拷到宿主并打包
#    ★ 坑：docker exec 直接跑 ls 时通配符 **不展开**（没经过 shell）→ 必须 sh -c
#      snap=$(docker exec maintain-qdrant ls -t /qdrant/snapshots/$c/*.snapshot)   ← 失败（* 当字面量）
#      snap=$(docker exec maintain-qdrant sh -c "ls -t /qdrant/snapshots/$c/*.snapshot | head -1")  ← 正确
for c in <集合...>; do snap=$(docker exec maintain-qdrant sh -c "ls -t /qdrant/snapshots/$c/*.snapshot 2>/dev/null | head -1"); docker cp "maintain-qdrant:$snap" "/home/easyits/maintain/latest_snapshots/${c}.snapshot"; done
cd /home/easyits/maintain && tar -czf latest_snapshots.tar.gz latest_snapshots   # 5×64.5MB → 压缩后仅 1.1MB

# 3) 下载到本地
python "local/脚本/tools/ssh_run.py" --get "~/maintain/latest_snapshots.tar.gz" "local/snapshots_from_uat.tar.gz"
tar -xzf local/snapshots_from_uat.tar.gz -C local

# 4) 本地恢复（集合已存在时直接覆盖；不存在需先 PUT 创建 1024/Cosine）
curl -s -X POST "http://127.0.0.1:6335/collections/<集合>/snapshots/upload?priority=snapshot" -F "snapshot=@local/latest_snapshots/<集合>.snapshot"

# 5) 用完立刻清理服务器上的临时快照（UAT 磁盘常年 89~96%）
rm -rf /home/easyits/maintain/latest_snapshots /home/easyits/maintain/latest_snapshots.tar.gz
```

> 实测（2026-09-24）：5 个集合 71 点 → 本地补齐后 **Qdrant 12 个非空集合与 UAT 100% 一致**。

### 10.1 本地 dev 时区统一（避免"数据不一致"误判）

容器默认 UTC → `timestamptz` 显示比 UAT（+08）少 8 小时，看着像不同数据。两种方式都已做：

```bash
# ① 数据库级（立即生效，无需重建容器）
docker exec maintain-dev-pg psql -U maintain -d maintain -c "ALTER DATABASE maintain SET timezone TO 'Asia/Shanghai';"
# ② 写入 compose（重建容器也生效）—— deploy/dev/docker-compose.dev.yml 的 dev-pg 已加：
#    TZ: Asia/Shanghai
#    PGTZ: Asia/Shanghai
```
校验：`show timezone` → `Asia/Shanghai`；`select min(crt_time) from xxx` 应与 UAT 显示一致。
