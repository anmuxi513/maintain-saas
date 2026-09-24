---
name: maintain-saas-deploy-test
description: Use when the user asks to 部署测试环境 / 部署到测试环境 / 发布到测试环境 / 把数据前端后端都部署好 / 同步数据到测试环境 / deploy or sync the maintain SaaS to the UAT test environment (121.5.114.184, https://bvr-test.xiangsu.work/maintain/) from the 养护管理模型 workspace (C:\Users\cc\Desktop\CC\养护管理模型). Covers the ONE-CLICK flow that deploys 后端 + 前端 + 数据 together and guarantees UAT data equals local dev data (PG + Qdrant parity check).
---

# 养护管理 SaaS · 一键部署测试环境（含数据一致）

> 用户说「**部署测试环境**」= 执行本技能：把**后端 + 前端 + 数据**一起部署到 UAT，并**保证 UAT 数据与本地 dev 数据一致**。
> 系统逻辑见 `maintain-saas-dev`；纯代码发布/服务器架构见 `maintain-saas-deploy`；数据库口径见 `maintain-saas-db`。

## 0. 一行命令

```powershell
# 在 121.5.114.184 授权后（当轮）：
$env:DSH_REMOTE_SSH_AUTHORIZED='1'
pwsh "local/脚本/部署测试环境.ps1"                 # 全量：后端+前端+PG+Qdrant
pwsh "local/脚本/部署测试环境.ps1" -SkipData       # 只发代码
pwsh "local/脚本/部署测试环境.ps1" -SkipWeb        # 只发后端
pwsh "local/脚本/部署测试环境.ps1" -SkipQdrant     # 数据只同步 PG
pwsh "local/脚本/部署测试环境.ps1" -BuildOnly      # 只本地构建+导出（不碰服务器）
pwsh "local/脚本/部署测试环境.ps1" -DryRun         # 只打印计划
```

## 1. 工作流（6 阶段）

```
[0] 前置检查   dev 容器在跑? 本地后端健康? 是否已获当轮授权?
[1] 构建镜像   deploy/images/build.ps1 -Tag <tag>   → local/images/{backend,web}-<tag>.tar
[2] 导出数据   export_dev_data.py --tag <tag>       → local/datapack/<tag>/{pg,qdrant}/ + manifest.json
               └ dev PG 5433（data-only + column-inserts）+ dev Qdrant 6335（集合快照）
[3] 上传       ssh_run.py --put 镜像 tar + datapack → ~/maintain/{images,datapack}/
[4] 服务器应用 ① bash ~/maintain/ops/apply-release.sh <beTag> [webTag]   （代码：load镜像→重建容器→自检）
               ② bash ~/maintain/ops/sync-data-in.sh ~/maintain/datapack/<tag> --with-qdrant
                  （数据：先备份→恢复Qdrant快照→truncate→单事务导入 PG→校验行数）
[5] 一致性校验 check_parity.py   → 逐表行数 + 逐集合点数对比（本地 vs UAT）
[6] 报告       版本 tag / 数据包 / 一致性结果 / 入口 / 回滚方式
```

## 2. 关键设计（为什么这样做）

| 设计 | 原因 |
|---|---|
| **先代码、后数据** | 表结构由代码 `CREATE TABLE IF NOT EXISTS`/`ALTER` 在启动时自动建；**表先到位，数据才导得进去** |
| **PG 用 data-only + column-inserts** | 只导数据不导结构（避免与 UAT 已有结构冲突）；显式列名避免列序错位 |
| **导入前必须先备份**（`pre-sync-<stamp>/maintain.dump`） | 覆盖式同步可回滚；这是唯一的安全网 |
| **truncate 全表 + `psql -1` 单事务 + `ON_ERROR_STOP=1`** | 半途失败整体回滚，不留半截脏数据 |
| **Qdrant 用快照 `priority=snapshot` 覆盖恢复** | 一致、快（22 秒/6 集合），替代在服务器上 seed（CPU 要 1~3 小时） |
| **`--prune-qdrant`（可选）** | 删除 UAT 上"本地没有"的多余集合 → 真正做到完全一致 |
| **绝不用 PowerShell `>` 接 docker 输出** | 会写 UTF-16 + GBK 二次毁坏中文（备份事故教训） |

## 3. 一致性校验（本技能的核心承诺）

```powershell
# PG：本地 5433 vs UAT 121.5.114.184:5432（直连，无需隧道）
python "local/脚本/tools/check_parity.py" --pg-only

# 含 Qdrant：UAT 的 6333 只绑 127.0.0.1，必须先起 SSH 隧道映射到本地 6336
ssh -N -L 6336:127.0.0.1:6333 easyits@121.5.114.184 -p 22222
python "local/脚本/tools/check_parity.py" --json local/datapack/<tag>/parity.json
```
输出逐项 `本地 / UAT / OK|不一致|仅本地|仅UAT`；**退出码 1 = 存在不一致**。全部 OK 才算"数据一致"。

## 4. 红线（违反即事故）

1. **写 UAT 必须先获用户当轮明确确认**；本技能所有服务器动作都在授权闸门（`DSH_REMOTE_SSH_AUTHORIZED=1`）之后。
2. **只写 `maintain` 库与我方集合**；绝不触碰 `bvr` / `sics` / `wlmq` / `test`。
3. **导入前必须备份成功**；备份失败 → 中止同步（脚本已实现）。
4. **不在服务器上构建/seed/跑长任务**（该机 load≈15、为对方 BVR 生产机）。
5. **回滚要有据**：代码回滚用上一个镜像 tag；数据回滚用 `~/maintain/backup/pre-sync-*/maintain.dump`。

## 5. 回滚

```bash
# 代码：换回上一个 tag（容器秒级切换，旧镜像保留）
bash ~/maintain/ops/apply-release.sh <上一个beTag> <上一个webTag>

# 数据：用 pre-sync 备份恢复我方库
docker cp ~/maintain/backup/pre-sync-<stamp>/maintain.dump postgres:/tmp/r.dump
docker exec postgres bash -c "pg_restore -h 127.0.0.1 -U postgres -d maintain --clean --if-exists /tmp/r.dump"

# Qdrant：用恢复前的快照（或本地重新导出）覆盖回去
```

## 6. 常见坑

| 现象 | 处理 |
|---|---|
| 导入报 `column ... does not exist` | 表结构落后 → **先跑 apply-release 让新代码建表/补列**，再导数据 |
| 导入报主键冲突 | 上一轮半途失败留脏数据 → 脚本每轮先 `truncate`；确认用了 `-1` 单事务 |
| Qdrant 对比全 `[SKIP]` | UAT Qdrant 只绑 127.0.0.1 → 先起 SSH 隧道（见 §3） |
| 中文变乱码 | 走了 PowerShell `>`；改为容器内 `-f` 落盘 + `docker cp`（脚本已合规） |
| `.ps1` 报诡异语法错 | **BOM 丢了** → 校验前三字节必须 `EFBBBF`（`部署测试环境.ps1` 已带 BOM） |
| `apply-release` 后问答 500 | Ollama 未起/未预热 → 脚本内有重建+预热；查 `~/maintain/logs/` |
| 数据"同步了但看起来没变" | 可能只同步了 PG，Qdrant 未加 `--with-qdrant`；或漏了 `--prune-qdrant` |

## 7. 相关文件

| 文件 | 作用 |
|---|---|
| `local/脚本/部署测试环境.ps1` | **一键入口**（6 阶段编排） |
| `local/脚本/tools/export_dev_data.py` | 导出本地 dev 数据包（PG + Qdrant + manifest） |
| `local/脚本/tools/check_parity.py` | 一致性校验（PG 行数 + Qdrant 点数） |
| `deploy/ops/sync-data-in.sh` | **UAT 侧**数据应用（备份→快照→truncate→单事务导入） |
| `deploy/ops/apply-release.sh` | UAT 侧代码应用（load 镜像→重建容器→自检） |
| `deploy/ops/backup.sh` | UAT 每日备份（02:00 cron，保留 3 天） |
| `deploy/images/build.ps1` | 本地构建后端/前端镜像 |
| `docs/部署说明-服务器121.5.114.184.md` | 服务器逐层部署手册 |
| `local/文档/开发与测试环境现状评估.md` | 三套环境全景与数据流 |

## 8. 首次使用前的自检

```powershell
pwsh "local/脚本/部署测试环境.ps1" -BuildOnly     # 验证本地构建+数据导出链路（不碰服务器）
python "local/脚本/tools/check_parity.py" --pg-only # 验证能否直连 UAT PG
```
