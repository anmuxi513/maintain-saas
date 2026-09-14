# 细目清单 → 外部 BVR 库同步说明（bvr_ai schema）

> 目标库：`121.5.114.184:5432 / bvr`（PostgreSQL 13.9）
> 写入区：**`bvr_ai`** 独立 schema（与对方 `public` / `limited_schema` 完全隔离）
> 方向：**单向**（我方 maintain-saas → BVR），对方只读
> 状态：2026-09-14 首次全量同步完成并通过对账

## 1. 表结构（命名对齐对方库规范）

| 我方表 | BVR 库 | 说明 |
|---|---|---|
| `price_lists` | `bvr_ai.bvr_t_price_list` | 清单头；`tenant_code='__public__'` 为公共清单；`org_code`：公共清单=`public`，租户清单=租户编码 |
| `price_items` | `bvr_ai.bvr_t_price_item` | 细目行（`UNIQUE(list_id, item_no)`） |
| （新增） | `bvr_ai.bvr_t_price_sync_log` | 同步日志（批次号/行数/软删数/成败/耗时） |

命名对齐：表名前缀 `bvr_t_`；审计字段 `crt_time / upd_time / crt_user / upd_user`；删除标记 `delete_flag`（0=正常，1=软删）；索引 `idx_<业务简称>_<字段>`；主键 `id BIGINT`（沿用来源库 id，**不使用序列**，便于对账与幂等）。

字段映射要点：
- `status`(1=正常/0=停用) → `delete_flag`(0/1)，**语义相反**；
- `created_at/updated_at`(TIMESTAMPTZ) → `crt_time/upd_time`(TIMESTAMP，本地时间)；
- `crt_user/upd_user` 固定 `ai_maintain_sync`；新增 `sync_batch_no` 支持整批回滚；
- `price` 语义不变：NULL=未填、0=明确 0 元，均不参与取价。

DDL 文件：`deploy/bvr/001_init_price_schema.sql`（幂等，可重复执行，**只在 bvr_ai 内建对象**）。

## 2. 安全边界（代码强制）

- 所有写语句经过 `bvr_sync._assert_scope()` 校验：**目标不是 `bvr_ai.*` 直接拒绝**（`CREATE INDEX` 按 `ON <表>` 判断）；
- 读连接（`app/services/bvr.py`）强制 `readonly` 会话 + 只允许 SELECT/WITH；
- 写连接（`app/services/bvr_sync.py`）走 `BVR_WRITE_DB_URL`（缺省回退 `BVR_DB_URL`），事务提交/回滚；
- **不做物理删除**：来源库删除的行在对方库置 `delete_flag=1`，保留痕迹；
- 凭据只从环境变量读取，不写入代码/文档/仓库。

## 3. 同步 CLI

```powershell
cd services/maintain-saas
$env:BVR_DB_URL='postgresql://<用户>:<密码>@121.5.114.184:5432/bvr'   # 密码中的 @ # 需转义 %40 %23
$env:BVR_WRITE_DB_URL=$env:BVR_DB_URL
$env:DB_URL='postgresql://maintain:***@127.0.0.1:5433/maintain'        # 来源库（dev；同步生产时换生产 DSN）

python scripts/sync_price_to_bvr.py --ping         # 只读连通性自检
python scripts/sync_price_to_bvr.py --init         # 幂等建 bvr_ai 结构
python scripts/sync_price_to_bvr.py --write-test   # 可写自检（插→读→删）
python scripts/sync_price_to_bvr.py --sync         # 全量同步（幂等，可重复执行）
python scripts/sync_price_to_bvr.py --verify       # 对账（行数/分组/抽样单价），不一致退出码 1
python scripts/sync_price_to_bvr.py --rollback <batch_no>   # 按批次回滚
# 部分同步：--sync --list-id 3 --list-id 5
```

## 4. 验收结果（2026-09-14 首次同步）

| 验收项 | 结果 |
|---|---|
| 建结构 | 18 条语句执行成功；bvr_ai 内仅 3 表 + 6 索引 + 1 序列 |
| 可写自检 | 插入→读回→删除 均成功，测试行已清理 |
| 首次全量 | 1 份清单 / 294 条细目，耗时 ~1.2s |
| 对账 | 来源 1 单 294 条（带价 196）＝ 对方 1 单 294 条（带价 196）；`org_code=public` 分组一致 |
| 抽样单价 | B202-3-1=123.5、B201-5-1=552.91、B501-1-1-1=201.76 三端一致 |
| 幂等复跑 | 再次同步行数不变（294 → 294），仅 `upd_time` 刷新 |
| 回滚演练 | 临时清单同步 2 行 → 按批次回滚删除 2 行 1 清单，公共清单不受影响 |
| 对方原有库 | 对象数 1889 / 列数 13906 / 18 张有数据表行数**完全一致**；`bvr_t_system_log` 的变化来自对方前端自身访问日志，与本同步无关 |

## 5. 已知边界与后续

- **当前来源库只有公共清单**（各租户尚未配置细则清单）；租户清单建好后**重跑 `--sync` 即可**全量推送（增量/定时同步尚未启用）。
- 定时同步（建议每 10 分钟或每日）与失败告警尚未挂载；需要时用同一 CLI 挂计划任务。
- 若后续要把 AI 的**方案/估价回写** BVR，对方已有空表 `bvr_t_risk_maintenance_plan`（养护计划）、`bvr_t_repair_info`（维修信息）、`bvr_t_risk_disease_group_detail`（病害分组），优先对接这些，比新建表更贴合他们的数据模型。
- 生产部署时：`DB_URL` 指向生产库、`BVR_*` 放部署环境变量；建议改用**专用只写 bvr_ai 的账号**替代 `postgres`。
