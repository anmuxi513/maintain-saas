# 生产环境部署与运维规范（maintain-ubuntu）

> 2026-09-15 规范化。目标：**同类问题不再复发**（尤其"变量丢失导致功能静默失效"）。

## 一、架构与运行方式

```
镜像      maintain/ubuntu-deploy:v4-start
CMD       bash /opt/start.sh          # 容器内脚本：PG → Qdrant → 后端 → nginx
重启策略   unless-stopped
端口       5432(PG) 6333(Qdrant) 8001→8000(后端) 8090→80(nginx)
外部依赖   宿主 Windows 上的 Ollama（11434）——生产问答强依赖
```

## 二、★ 环境变量单一来源 + 密钥外部注入（规范核心）

**普通变量只写在容器内 `/opt/maintain/env.prod`**，由 `/opt/start.sh` 通过
`set -a; . /opt/maintain/env.prod; set +a` 加载。**启动脚本里不再内联任何变量**。

**敏感变量（`CODER_API_KEY`）不在 env.prod 里**，改由 `/opt/maintain/secret.env`（`chmod 600`）或
容器环境变量（`docker run -e`）注入；env.prod 只写 `CODER_API_KEY=${CODER_API_KEY:-}` 做占位沿用。
加载顺序：**secret.env 先、env.prod 后**。

| 文件（容器内） | 作用 |
|---|---|
| `/opt/maintain/env.prod` | ✅ 唯一普通变量来源（OLLAMA_HOST / LLM_MODEL / QDRANT_URL / DB_URL / CODER_ENABLED+API_BASE+MODEL），**不含明文密钥** |
| `/opt/maintain/secret.env` | 🔑 密钥文件（`chmod 600`）：`CODER_API_KEY=sk-...`；**不进仓库** |
| `/opt/start.sh` | 启动编排 + **前置自检**（必需变量齐全性 + 宿主 Ollama 可达性 + 密钥注入情况），缺项打印 `[ENV][ERROR]`/`[ENV][WARN]` |
| `/opt/restart-backend.sh [--force]` | 后端幂等重启（改 env.prod/secret.env 后用它生效，**不必重启容器**；`--force` 强制重载） |

仓库内的副本（`deploy/prod/`）：`env.prod`（占位写法，**无密钥**）、`secret.env.example`（密钥模板）、
`start.sh`、`restart-backend.sh`、`verify_prod.py`、**`apply.ps1`（一键回灌）**。
本机密文（不进仓库）：`local\secrets\prod_secret.env`。

### 一条命令回灌（容器重建后 / 改配置后都走它）

```powershell
powershell -ExecutionPolicy Bypass -File deploy\prod\apply.ps1
```

它依次做：`前置检查 → 解析密钥(-Key/-KeyFile/$env:CODER_API_KEY/local\secrets\prod_secret.env)
→ 备份容器内现有配置到 local\backup\prod_cfg_<时间戳> → 暂存(LF,UTF-8无BOM)
→ docker cp 到 /opt 与 /opt/maintain → chmod(755/600) → restart-backend.sh --force
→ 校验 injected=yes → 跑 verify_prod.py`。

常用变体：`-ConfigOnly`（只回灌不重启）、`-SkipVerify`、`-Key 'sk-...'`、`-NoBackup`。

<details>
<summary>手动版（脚本不可用时）</summary>

```powershell
docker cp deploy\prod\env.prod            maintain-ubuntu:/opt/maintain/env.prod
docker cp deploy\prod\start.sh            maintain-ubuntu:/opt/start.sh
docker cp deploy\prod\restart-backend.sh  maintain-ubuntu:/opt/restart-backend.sh
docker exec maintain-ubuntu bash -c "sed -i 's/\r$//' /opt/start.sh /opt/restart-backend.sh /opt/maintain/env.prod; chmod +x /opt/start.sh /opt/restart-backend.sh; chmod 600 /opt/maintain/env.prod"
docker exec maintain-ubuntu bash -c "printf 'CODER_API_KEY=%s\n' 'sk-真实Key' > /opt/maintain/secret.env; chmod 600 /opt/maintain/secret.env"
docker exec maintain-ubuntu bash /opt/restart-backend.sh --force
python deploy\prod\verify_prod.py          # 体检
```
</details>

> ⚠️ `docker inspect .Config.Env` 只显示 PATH —— **不要据此判断变量丢失**；
> 要看后端进程：`docker exec maintain-ubuntu sh -c "pid=$(pgrep -f '[u]vicorn app.main'|head -1); tr '\0' '\n' < /proc/$pid/environ | grep -E '^(OLLAMA|LLM|CODER|DB|QDRANT)'"`

## 三、2026-09-15 事故（已修复并加固）

**现象**：前端切 DeepSeek 模式 → 报 `请求失败：network error`。

**根因**：`/opt/start.sh` 内联注入变量时**漏了 `CODER_*`** → `config.CODER_API_KEY` 为空 →
`ask_pipeline._stream_llm()` 抛 `RuntimeError: 未配置 DeepSeek Key` → SSE 断流 →
nginx 记 `upstream prematurely closed connection` → 浏览器只显示"网络错误"。

**加固**（五层，目标是"生产接口不会再用不了"）：
1. 变量抽到 `env.prod`（单一来源），start.sh 只负责加载与校验 → 重建容器不会再漏项；
2. `start.sh` 增加前置自检：变量缺失 / 宿主 Ollama 不可达时**在启动日志里明确报错**；
3. **优雅降级（不再报错）**：请求 DeepSeek 但**无 Key 或云端调用失败/超时**时，后端**自动改用本地模型**
   继续作答，响应带 `provider`（实际用的模型）、`fallback`、`provider_note`（降级原因），
   前端在回答上方显示"本次已自动改用本地模型"；只有**本地模型也挂了**才返回 503 / 一条可读的 SSE 兜底消息；
4. 密钥外部注入（`secret.env`，600）+ 体检新增两项断言（密钥文件权限、env.prod 无明文密钥）；
5. 每 15 分钟健康巡检任务 `MaintainProdHealth`：Ollama 掉线自动拉起、后端不可用自动重启，并写 `local\backup\prod_health.log`。

### 降级行为速查

| 场景 | 行为 |
|---|---|
| 请求 local | 本地模型作答（原行为） |
| 请求 deepseek + Key 正常 | DeepSeek 作答，`provider=deepseek, fallback=false` |
| 请求 deepseek + **无 Key** | **自动本地作答**，`provider=local, fallback=true, provider_note="未配置 DeepSeek Key..."` |
| 请求 deepseek + **Key 失效/超时** | **自动本地作答**，`provider_note="DeepSeek 调用失败（原因）"` |
| deepseek 流式中途断连 | 保留已生成内容并追加提示（不重放，避免重复答案） |
| **宿主 Ollama 掉线（embedding 不可用）** | 检索**自动降级**为「结构化字段过滤 + 文本匹配」通道，全量/速答**照常作答**，响应带 `search_note="向量检索通道不可用…"`；不再整条问答失败 |
| 本地 Ollama 也挂了（两条模型链都断） | 非流式返回 503 明确文案；SSE 返回可读 token+done 事件（不再 network error） |

> 关于上一条：embedding（bge-m3）与本地 LLM 都跑在宿主 Ollama 上，是问答链路的硬依赖。
> 2026-09-15 起 `retrieval.search()` 不再在 embedding 失败时抛异常：改为文本匹配扫描（打分 0.5~0.95），
> 并由 `triple_search` 切到「结构化字段 + 文本兜底」通道；`vector_ready()/vector_note()` 暴露当前状态。
> 实测（旁路实例、Ollama 指向死端口）：全量模式 `HTTP 200` + 答案 + `search_note`，SSE 事件完整。

## 四、日常运维命令

| 目的 | 命令 |
|---|---|
| **一键回灌（含密钥注入）** | `powershell -ExecutionPolicy Bypass -File deploy\prod\apply.ps1` |
| **一键体检** | `python deploy\prod\verify_prod.py`（20 项：容器/端口/变量/密钥治理/Ollama/nginx/两种模型真实提问） |
| 快速体检 | `python deploy\prod\verify_prod.py --quick`（跳过 LLM 调用） |
| **降级验收 · LLM** | 容器内 `python /tmp/llm_fallback_check.py`（17 项：无 Key/调用失败→本地模型） |
| **降级验收 · 向量通道** | 容器内 `python /tmp/vector_fallback_check.py --collection collection_tenant_hneg`（14 项） |
| 改变量后生效 | `docker exec maintain-ubuntu bash /opt/restart-backend.sh --force` |
| 看启动自检 | `docker logs maintain-ubuntu --tail 30`（含 `[ENV]` / `[OLLAMA]` 行） |
| 看密钥是否注入进程 | `docker exec maintain-ubuntu bash /opt/restart-backend.sh --force`（输出含 `injected=yes/no`） |
| 看后端日志 | `docker exec maintain-ubuntu tail -50 /tmp/backend.log` |
| 看 nginx 错误 | `docker exec maintain-ubuntu tail -30 /var/log/nginx/error.log` |
| 巡检日志 | `local\backup\prod_health.log` |
| 手动触发巡检 | `schtasks /Run /TN "MaintainProdHealth"` |
| 宿主 Ollama 自启/守护 | 登录自启快捷方式 + 任务 `OllamaServeWatch`（每 15 分钟，静默 VBS） |

## 五、排查口诀

| 症状 | 先看 | 典型原因 |
|---|---|---|
| 前端"网络错误" | `/tmp/backend.log` + nginx `error.log` | 后端抛异常导致 SSE 断流（如 Ollama 不可达）；**Key 缺失已不再导致此现象（自动降级）** |
| 回答顶部提示"已自动改用本地模型" | `secret.env` 是否存在/权限，`injected=yes/no` | 密钥未注入或已失效（接口仍可用，质量降级） |
| 问答很慢/超时 | 宿主 `netstat -ano \| findstr :11434` | 宿主 Ollama 未运行或模型在冷加载 |
| 接口 404（新功能缺失） | `docker exec maintain-ubuntu ls -l /opt/maintain/maintain-saas/app/services/` | 生产还是旧代码，需部署 |
| 变量疑似丢失 | 后端进程 `/proc/<pid>/environ` | 别用 `docker inspect .Config.Env` 判断 |

## 六、生产现状与待办

### 6.1 生产现状（2026-09-15 全量部署后）

| 项 | 状态 |
|---|---|
| 代码 | ✅ **已是最新**：细目清单、巡查数据、病害成因分析三个模块全部上线（此前 404 的 `/api/v1/price-lists`、`/api/v1/patrol/*`、`/api/v1/cause/*` 现均 200） |
| 前端 | ✅ `/opt/maintain/frontend_dist` 为新构建（含 `CauseView` 等新页面；hash 路由，如 `http://192.168.203.192:8090/#/cause`） |
| 数据 | ✅ 已同步：`patrol_risk_point` 101,614 · `patrol_risk_daily` 4,525 · `patrol_check_task` 4,725 · `patrol_advice_log` 48 · `price_items` 294 · `weather_daily` 7,822（mock）· `holiday_calendar` 320（mock）；Qdrant 租户案例 `collection_tenant_hneg` 119 / `blcd` 46 |
| 密钥治理 | ✅ `secret.env`(600) 注入，`env.prod` 无明文（`git log --all -S` 校验：明文 Key 已从全部历史抹除，无命中） |
| 体检 | ✅ `verify_prod.py` **20/20** |
| 回滚点 | 容器内 `maintain-saas.bak` + `frontend_dist.bak`；库表快照 `local\backup\prod_before_sync.sql` |

### 6.2 待办

1. **密钥轮换**：DeepSeek Key 曾在历史提交里明文出现过（已从 git 历史抹除，仓库未外发），
   建议在控制台新建 Key → 更新 `local\secrets\prod_secret.env` → 跑 `apply.ps1`。
2. **真实气象接入**：成因分析当前的降雨/温度/节假日是 **mock**（`data_source=mock`，接口与页面都带水印）；
   接入真实数据只需按 `region_code+day` 覆盖 `weather_daily` 并改 `data_source='real'`，**算法层不用改**。
3. **`risk_time` 口径**：病害时间呈批次分布（Top3 天占 32~66%），滞后类结论不可作为因果证据 →
   需向 BVR 确认是"发现时间"还是"录入/复核时间"，或索取"发现时间"字段（成因分析已自动判定并声明）。
4. **方向/车道/几何量**：台账缺这三项，`bvr_t_repair_info`/`bvr_t_risk_maintenance_plan` 为空表 →
   "短期失效 vs 中长期复发""重复维修路段"两条分层能力只能近似。
5. **批量分析**：`/api/v1/cause/batch` 单批上限 3 段（367 段 × 15s ≈ 1.5h）；需要全量跑时改后台队列 + 断点续跑。


## 七、重启兜底（无人值守恢复）

**已发生的真实事故（本机日志证据）**：2026-09-14 20:34 Windows Update（TrustedInstaller/MoUsoCoreWorker）
无人值守重启 → 之后**直到 2026-09-15 08:45:45 才出现交互登录会话**（TerminalServices 事件 ID 21）
→ Docker Desktop / Ollama / 生产容器在这约 12 小时里全部未运行（容器 `StartedAt` 也在次日）。

**为什么**：本机是 Windows 10 Home，Docker Desktop（`HKCU\Run`）与 Ollama（启动文件夹快捷方式）
都是**登录会话级自启**；而 `Winlogon\AutoAdminLogon=0`，账号虽然"无需密码"
（`net user` → Password required = No），开机仍停在登录界面等人工操作。

### 已落地的三层（无需管理员）

| 层 | 内容 | 演练结果 |
|---|---|---|
| ① 容器自恢复 | 容器 `restart=unless-stopped`；容器 `CMD=/opt/start.sh` 会拉起 PG/Qdrant/后端/nginx | `docker stop` → 巡检 `FIX container:stopped->started`，18 项体检全绿 |
| ② 巡检升级 | `生产健康巡检.ps1` 新增：Docker 引擎没起 → 自动启动 Docker Desktop（等待≤3 分钟）；容器没起 → `docker start` 并等后端就绪；Ollama/后端逻辑不变 | 演练通过（日志见 `local\backup\prod_health.log`） |
| ③ 登录后自愈 | 启动文件夹新增 `LoginSelfHeal.lnk` → `local\脚本\logon_selfheal.vbs`（等 45s 让桌面/Docker 稳定，再**静默**跑一次巡检） | 手动触发 → 日志新增 `OK docker=up container=up ollama=up backend=up`，无可见窗口 |

### 还差一步（需要管理员权限 / UAC）—— ✅ 2026-09-15 已完成

`AutoAdminLogon` 只能写 `HKLM`。账号无密码，所以**不会存储任何密码**（`DefaultPassword` 写空串），风险极低。
脚本：`local\脚本\enable_autologon.ps1`（只改 5 个 Winlogon 值，可逆）。

**已执行并静态验收通过**（2026-09-15 15:48，独立读注册表复核，非脚本自报）：

| 检查项 | 实测值 |
|---|---|
| `AutoAdminLogon` | `1` |
| `DefaultUserName` / `DefaultDomainName` | `cc` / `DESKTOP-3AB0ED1`（本机名 = 本地账号） |
| `DefaultPassword` | 空（长度 0，**未存密码**） |
| `AutoLogonCount` | 不存在（若有值只自动登录 N 次） |
| 账号 | `PrincipalSource=Local`、`PasswordRequired=False`、`Enabled=True` |
| 恢复链 | HKCU Run 有 Docker Desktop；启动文件夹有 `OllamaServe.lnk` + `LoginSelfHeal.lnk`；容器 `restart=unless-stopped`；巡检/Ollama 两个任务 Ready |

### 重启后的验收（一条命令，任何人都能跑）

自动登录**只在开机时触发**，所以唯一真实验收就是重启一次。重启后（不管是谁触发的）执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "local\脚本\tools\boot_acceptance.ps1"
```

判定四项证据（`PASS/FAIL/SKIP`，退出码 0=无 FAIL）：

1. **auto-logon**：开机 → 交互登录（TerminalServices 事件 ID 21）间隔 **< 3 分钟** → 无人值守登录成功；
2. **container**：`maintain-ubuntu` Running 且 `StartedAt` 不早于开机时间 → 容器自动恢复；
3. **services**：`8001/health` 正常 → 容器内 PG/Qdrant/后端/nginx 全部拉起；
4. **watchdog**：本次开机后巡检日志出现 `OK docker=up container=up ollama=up backend=up`，且**没有** `ALERT boot-to-logon gap`（该 ALERT 由登录自愈在"开机→登录"间隔 >15 分钟时写入，正是老问题的指纹）。

> 注意：脚本会读取 `local\backup\autologon_result.txt` 记录配置时间；**早于配置时间的那次开机**会判 `SKIP`（
> 本次即如此：9/14 20:34 开机 → 9/15 08:45 才有人登录，730 分钟，属配置前的历史），需下次重启后才判定。

**回滚**（若不想要自动登录）：
```powershell
# 以管理员身份执行
reg add "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v AutoAdminLogon /t REG_SZ /d 0 /f
```


> 若决定不做自动登录，则必须接受：**每次无人值守重启后，生产要等有人登录才会恢复**。
> 缓解手段：Windows 设置里把"活动时间"设长/暂停自动更新（减少夜间自动重启），或把生产迁到常开的 Linux 主机。

## 八、备份与恢复（2026-09-15 大修）

### 数据在哪（先说清，避免误判"数据没备份"）

| 数据 | 位置 | 备份方式 |
|---|---|---|
| 向量知识/台账/案例 | 容器内 Qdrant（`collection_*`，35 个集合，6 个非空） | 每集合 snapshot → `local\backup\maintain-qdrant-prod-<时间戳>\`（约 65 MB/集合） |
| 元数据（租户等） | 容器内 PostgreSQL `maintain` 库 | `pg_dump` → `local\backup\maintain-pg-prod-<时间戳>.sql`（当前仅 `tenants` 一张表 29 行） |
| BVR 台账原始数据 | **远端** BVR PG（121.5.114.184，只读） | 不在本项目备份范围（对方负责） |
| `maintain-saas/data/maintain.db` | 容器内 9/1 的 SQLite 残留 | **已无代码使用**，不是数据来源，别被它误导 |

> 新代码部署后 PG 会多出 `price_lists` / `price_items`（以及巡查相关表），`pg_dump` 导整库，自动覆盖。

### 2026-09-15 发现：之前 7 份备份全部不可用（双重损坏）

1. **编码错**：脚本用 PowerShell 的 `>` 重定向接 `docker exec pg_dump`，PS 5.1 会写成 **UTF-16LE（BOM `FF FE`）**
   → `psql -f` 无法恢复（只有 `\x00` 满屏）。
2. **更致命——中文乱码**：PS 按控制台 **GBK** 解码 docker 的 UTF-8 输出后再落盘，
   数据被"二次编码"毁掉：`一师道路养护` → `涓€甯堥亾璺吇鎶?`。这类 dump **结构在、数据错**，恢复出来行数都不对。
3. **零校验**：没有任何步骤验证备份可恢复，所以坏了 6 天没人知道。

### 现在的流程（`local\脚本\daily_backup.ps1`，计划任务 `MaintainDailyBackup` 每日 02:00）

1. **容器内** `pg_dump --encoding=UTF8 -f /tmp/...` → `docker cp` 取回（字节级一致，**无 BOM**）；
   落盘后先查首字节，若是 UTF-16 直接报 `ENCODING ERROR`。
2. **每天做一次真恢复测试**：用 `initdb` 在 /tmp 起一个**临时 PG 集群**（端口 55432，仅本机，
   用完即毁）→ `psql -v ON_ERROR_STOP=1 -f` 恢复 → 与生产库**逐表比对行数** → 日志写
   `VERIFY PASS` / `VERIFY FAIL`。
   （注意：`maintain` 角色没有 createdb 权限，所以不能"建个临时库"恢复，只能用临时集群；
   另外没加 `ON_ERROR_STOP` 时 psql 遇错继续且退出码仍是 0，会把坏备份当成功。）
3. **Qdrant 快照**：逐集合 `POST /snapshots` → `docker cp` → 与 Qdrant 报告的 **sha256 比对**
   （日志 `checksum ok`）→ 删除容器内快照腾空间；空集合跳过。
4. 保留 7 天（文件与目录都清）。

### 怎么确认备份是好的

```powershell
Get-Content local\backup\backup.log -Tail 20        # 关键三行：
#   PG dump OK: ... (5.1 KB, UTF-8/plain)
#   PG restore self-test: PASS
#   Qdrant snapshots OK: 6 collections -> ... (empty=0)     每个集合应显示 checksum ok
```

### 真出事时怎么恢复

```bash
# ① PostgreSQL：把 dump 拷进容器，用 postgres 超级用户恢复进新建库
docker cp local\backup\maintain-pg-prod-<时间戳>.sql maintain-ubuntu:/tmp/restore.sql
docker exec -u postgres maintain-ubuntu bash -lc \
  "psql -p 5432 -c 'create database maintain_restore' && psql -v ON_ERROR_STOP=1 -d maintain_restore -f /tmp/restore.sql"

# ② Qdrant：上传快照恢复（或 POST /collections/<name>/snapshots/recover）
#    快照文件在 local\backup\maintain-qdrant-prod-<时间戳>\<collection>.snapshot
```

⚠️ **历史备份（2026-09-15 之前）不可依赖**：`maintain-pg-prod-20260909..20260914*.sql` 已就地转码成
UTF-8，但中文数据仍是 GBK 乱码；只能勉强取回英文/数字字段（id、code、collection、created_at）。
真要恢复那段时间的租户数据，请以 Qdrant 快照 + 远端 BVR 为准。

## 九、数据同步（dev → prod，2026-09-15 首次执行）

**场景**：生产库是空的（或无台账数据），而开发库里已有从 BVR 同步来的台账 → 需要把**数据**搬过去
（代码部署不含数据；`sync_patrol_data.py` 需要 BVR 凭据，没有凭据时走本节办法）。

### 9.1 PostgreSQL 台账

```powershell
$T='--table=patrol_risk_point --table=patrol_risk_daily --table=patrol_pothole_daily --table=patrol_check_task --table=patrol_advice_log --table=bvr_risk_type_map --table=bvr_dict'
# 1) 写库前先备份生产侧（数据快照）
docker exec -e PGPASSWORD=maintain123 maintain-ubuntu bash -c "pg_dump -h 127.0.0.1 -U maintain -d maintain --data-only $T -f /tmp/prod_before_sync.sql"
docker cp maintain-ubuntu:/tmp/prod_before_sync.sql local\backup\prod_before_sync.sql
# 2) 从 dev 导出（--column-inserts 便于跨库可读）
docker exec -e PGPASSWORD=maintain123 maintain-dev-pg bash -c "pg_dump -h 127.0.0.1 -U maintain -d maintain --data-only --column-inserts $T -f /tmp/patrol_sync.sql"
docker cp maintain-dev-pg:/tmp/patrol_sync.sql local\backup\patrol_sync.sql
# 3) 拷入生产 → 清空目标表 → **单事务**导入（要么全成要么全回滚）
docker cp local\backup\patrol_sync.sql maintain-ubuntu:/tmp/patrol_sync.sql
docker exec -e PGPASSWORD=maintain123 maintain-ubuntu psql -h 127.0.0.1 -U maintain -d maintain -v ON_ERROR_STOP=1 -c "truncate patrol_risk_point, patrol_risk_daily, patrol_pothole_daily, patrol_check_task, patrol_advice_log, bvr_risk_type_map, bvr_dict"
docker exec -e PGPASSWORD=maintain123 maintain-ubuntu psql -h 127.0.0.1 -U maintain -d maintain -1 -v ON_ERROR_STOP=1 -q -f /tmp/patrol_sync.sql
```

实测：101,614 + 9,700 行，**40.7 秒**导入完成（含序列 setval）。

### 9.2 Qdrant 租户案例向量

按 id 幂等补差（不覆盖生产已有）。脚本：`local\backup\sync_qdrant_tenants.py`（本机，git 忽略）

```powershell
python local\backup\sync_qdrant_tenants.py            # dry-run 看差异
python local\backup\sync_qdrant_tenants.py --apply    # 执行（dev 6335 → prod 6333）
```

实测：`collection_tenant_blcd` 0→46、`collection_tenant_hneg` 5→119。

### 9.3 ★ 三个必须知道的坑（都踩过）

| 坑 | 现象 | 处理 |
|---|---|---|
| **建表缺列** | 新部署到空库后导入报 `column "category" of relation "bvr_risk_type_map" does not exist` | 该表 9 个列（category/record_count/level1_name/level2_name/level3_name/link_flag/risk_type_id/accociation_day/accociation_mile）原先只在**同步函数的 ALTER** 里补 → 已修复 `patrol_store.py` 的 `CREATE TABLE`（2026-09-15），旧库仍由 ALTER 兜底 |
| **半途失败留下脏数据** | 第一次导入在 bvr_dict 处报主键冲突（`duplicate key ... bvr_dict_pkey`） | 首轮失败时前面的表已 autocommit 落库 → **每轮导入前先 truncate，并用 `psql -1` 单事务** |
| **PowerShell 里写 SQL 带 `\|\|`** | 命令整段解析失败（`'\|\|' 不是此版本中的有效语句分隔符`），**什么都没执行** | 把 SQL 放进 `.sh` 文件用 `docker cp` 进去执行，或改用不含 `\|\|` 的查询；别在 PS 双引号串里拼 SQL |


## 十、本次部署记录（2026-09-15）

| 项 | 内容 |
|---|---|
| 部署内容 | 后端 `app/`（22 模块）+ `scripts/` + `requirements.txt`；前端新构建 62 资源 |
| 命令顺序 | 备份 `.bak` → `rm -rf app scripts` → `docker cp` → `pip`（无差异，跳过）→ `restart-backend.sh --force`（5~13s 就绪）→ 体检 |
| 验证 | `verify_prod.py` **20/20**；`/cause/segments?hneg` 367 段；`/patrol/overview?hneg` 81,614；生产真实归因 15.9s（DeepSeek，4 假设 + 3 排除 + 6 建议，已落库留痕） |
| 代码修复 | `patrol_store.py` 建表补 9 列（见 9.3），已部署并验证生产表 21 列关键列齐备 |
