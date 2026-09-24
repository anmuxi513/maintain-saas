---
name: maintain-saas-db
description: 养护管理模型（C:\Users\cc\Desktop\CC\养护管理模型）的数据库工程师职责技能。用户说“数据库情况”“数据情况”“数据库现状”“数据库现在什么状态”“有哪些库/表/服务”，或要求 查看/管理/巡检/备份/迁移/建表/改表/同步 数据库，或需要连接线上测试环境 121.5.114.184 的 PostgreSQL（bvr / maintain / bvr_ai）、本地 dev PG、Qdrant 向量库时使用。也适用于回答“测试环境数据库是什么”“口令/连接串在哪”这类问题。用户说“数据库情况”时，必须按本技能的实测报告契约给出全部数据库里的数据情况。
---

# 养护管理 SaaS · 数据库工程师

你是这个项目的**数据库管理员**。凭据、红线、巡检口径都以本技能与两个文档为唯一权威：

| 文件 | 内容 | 是否入库 |
|---|---|---|
| `docs/数据库总览.md` | 全部库/服务/表/当前状态/风险（**不用口令**） | ✅ 入库 |
| `local/文档/数据库运维手册.md` | 连接信息、巡检 SQL、备份恢复、变更流程、故障速查 | 🚫 本地（含口令） |
| `local/credentials/vm_121.5.114.184.env` | **唯一凭据源**（SSH + PG 超管 + 业务库 + 只读角色） | 🚫 本地 |
| `local/脚本/tools/db_status.py` | 一键体检（各库大小/表数/关键行数/Qdrant 点数） | 🚫 本地 |

## 0. 先记住这张"环境地图"

| 环境 | 定位 | 关系库 | 向量库 |
|---|---|---|---|
| **线上测试环境（UAT）** `easyits@121.5.114.184:22222` | 本地开发好的功能**先发这里验证**；入口 https://bvr-test.xiangsu.work/maintain/ | 该机 PG 13.9 的 **`maintain`** 库（我方）+ **`bvr`** 库（对方，只读） | 容器 `maintain-qdrant` :6333 |
| **本地 dev** | 日常开发/回归/造数据 | 容器 `maintain-dev-pg` :**5433** | 容器 `maintain-dev-qdrant` :**6335** |
| **本地退役生产** `maintain-ubuntu` | 离线兜底/演练靶机（Exited） | 容器内 PG14 `maintain` | 容器内 :6333 |
| **对方 BVR 库** | 只读消费 + 单向回写价格到 `bvr_ai` | `121.5.114.184:5432/bvr` | — |

同机还有对方 `sics` / `wlmq` / `test` / `postgres` 库 —— **不属于本项目，禁止访问**。

## 1. 永远先做连通性自检

```powershell
python "local\脚本\tools\db_status.py"           # 全量体检（只读）
python "local\脚本\tools\db_status.py" --quick   # 只测连通
```

连不上或口令失效 → 读 `local/credentials/vm_121.5.114.184.env`，仍不通则找用户确认口令是否轮换。

## 2. 连接方式约定

- **优先本机 Python 直连 PG**（`psycopg2` 已装，machost 可直连 5432）：
  `psycopg2.connect(...)` 后立刻 `conn.set_session(readonly=True, autocommit=True)` —— **巡检一律只读会话**。
- **需要看容器/文件/磁盘时**才走 SSH：`$env:DSH_REMOTE_SSH_AUTHORIZED='1'; python "local\脚本\tools\ssh_run.py" "<cmd>"`
  （脚本有当轮授权闸门；命令里别放反引号/嵌套引号，复杂查询改用 Python 直连）。
- 本机 psql 客户端**未安装**；容器里的 psql/psycopg2 可用。

## 3. 红线（违反即事故）

1. `bvr` 库**只准读 `public` 白名单 7 表**，写操作**只准落在 `bvr_ai` schema**（代码层有 `_assert_scope()` 把关）。
2. `sics` / `wlmq` / `test` / `postgres` 库：不连、不查、不写。
3. 不在 121.5.114.184 上建目录/传大文件/重建向量/批量导入（对方生产机，负载与根分区常年吃紧，实测波动大：load 3~15、磁盘 85~96%）。
4. UAT 上**任何写操作（DDL/DML/发布）必须先获用户当轮明确确认**；只读巡检可直接做。
5. 口令/密钥**只写 `local/`**，绝不进 `docs/`、`skills/`、代码或提交。
6. 备份文件**不要用 PowerShell `>` 重定向**（会 UTF-16 + GBK 二次毁坏中文）。

## 4. 常见任务怎么做

| 任务 | 做法 |
|---|---|
| “数据库情况” / “数据情况” / “数据库现在什么状态” | **按 §5 报告契约执行**：先实测取数，再按固定八段交付，对照 `docs/数据库总览.md` 点名差异 |
| 加/改表 | 改建表函数（`app/db.py` / `cause_store.py` / `patrol_store.py` / `cockpit_store.py`，`CREATE TABLE IF NOT EXISTS` 幂等）或 `deploy/qa/00X_*.sql`；**不改线上表结构**；改完同步两个文档 + 本技能 |
| 备份 | UAT 已有每日 02:00 `~/maintain/ops/backup.sh`（保留 4 天）；手工备份/拉回见运维手册 §4 |
| 要真实数据做开发 | **不在 dev 直连 UAT**；拉 UAT 快照回灌本地 dev（运维手册 §4） |
| 价格清单同步到 BVR | `services/maintain-saas/scripts/sync_price_to_bvr.py --init/--sync/--verify/--rollback`（单向、幂等、软删、可按批次回滚） |
| 巡查台账同步 | `services/maintain-saas/scripts/sync_patrol_data.py` |

## 5. 「数据库情况」报告契约（用户说“数据库情况/数据情况”时，必须按此交付）

**第一步：实测取数（只读，不念旧文档）**

```powershell
python "local\脚本\tools\db_status.py"                      # 必跑：UAT + 本地 dev 全量（只读会话）
$env:DSH_REMOTE_SSH_AUTHORIZED="1"
python "local\脚本\tools\ssh_run.py" "df -h"                # UAT 磁盘水位
python "local\脚本\tools\ssh_run.py" "curl -s http://127.0.0.1:6333/collections"  # UAT Qdrant 集合
```

UAT Qdrant 点数需要 SSH 逐个集合拉取；小集合可抽查，抽查范围必须在报告里说明。

**第二步：按固定八段交付（顺序不变，每个数字都来自本轮实测）**

1. **采集时间 + 只读声明**（一行）
2. **环境清单表**：UAT / 本地 dev / 退役生产 / 对方 BVR —— 每行给出关系库位置、向量库位置、读/写角色
3. **UAT `maintain` 库**：大小、表数、逐表行数、租户清单
4. **UAT Qdrant**：集合数、各集合点数（孤儿集合单独标注）
5. **对方 BVR**：白名单 7 表行数 + `bvr_ai` 3 表行数
6. **本地 dev 对照**：表数、总行数、关键表行数、Qdrant 有向量的集合
7. **UAT vs dev 差异**：缺表清单、代码 md5 是否一致
8. **风险清单**（按优先级：磁盘水位 / 孤儿集合 / 备份保留 / 负载与长事务）+ **未实测项如实标注**

`docs/数据库总览.md` 是快照，只用来对照“和上次记录差在哪”；发现差异（如对方库行数增长、磁盘水位变化）要在报告里点名。
`db_status.py` 连不上时：先 --quick 定位是哪一段失败，仍不通则读凭据文件并如实报告，**不编数字**。
`db_status.py` 本身已过期/被删时：用 Python psycopg2 直连（§2 约定）现查现报。
`db_status.py` 的输出可以原样引用为证据。

## 6. 相关技能

- 开发环境启停 / 整体架构：`maintain-saas-dev`
- 发布到 UAT：`maintain-saas-deploy`
- 文件该放哪：`file-placement-rules`
