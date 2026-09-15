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

## 二、★ 环境变量单一来源（规范核心）

**所有变量只写在容器内 `/opt/maintain/env.prod`**（`chmod 600`），由 `/opt/start.sh` 通过
`set -a; . /opt/maintain/env.prod; set +a` 加载。**启动脚本里不再内联任何变量**。

| 文件（容器内） | 作用 |
|---|---|
| `/opt/maintain/env.prod` | ✅ 唯一变量来源（OLLAMA_HOST / LLM_MODEL / QDRANT_URL / DB_URL / CODER_*） |
| `/opt/start.sh` | 启动编排 + **前置自检**（变量齐全性 + 宿主 Ollama 可达性），缺项打印 `[ENV][ERROR]` |
| `/opt/restart-backend.sh` | 后端幂等重启（改 env.prod 后用它生效，**不必重启容器**） |

仓库内的副本（`deploy/prod/`）：`env.prod`（含真实值，**注意保密**）、`start.sh`、`restart-backend.sh`、
`verify_prod.py`。**容器重建后**执行：

```powershell
docker cp deploy\prod\env.prod            maintain-ubuntu:/opt/maintain/env.prod
docker cp deploy\prod\start.sh            maintain-ubuntu:/opt/start.sh
docker cp deploy\prod\restart-backend.sh  maintain-ubuntu:/opt/restart-backend.sh
docker exec maintain-ubuntu bash -c "sed -i 's/\r$//' /opt/start.sh /opt/restart-backend.sh /opt/maintain/env.prod; chmod +x /opt/start.sh /opt/restart-backend.sh; chmod 600 /opt/maintain/env.prod"
docker restart maintain-ubuntu
python deploy\prod\verify_prod.py          # 体检
```

> ⚠️ `docker inspect .Config.Env` 只显示 PATH —— **不要据此判断变量丢失**；
> 要看后端进程：`docker exec maintain-ubuntu sh -c "pid=$(pgrep -f '[u]vicorn app.main'|head -1); tr '\0' '\n' < /proc/$pid/environ | grep -E '^(OLLAMA|LLM|CODER|DB|QDRANT)'"`

## 三、2026-09-15 事故（已修复并加固）

**现象**：前端切 DeepSeek 模式 → 报 `请求失败：network error`。

**根因**：`/opt/start.sh` 内联注入变量时**漏了 `CODER_*`** → `config.CODER_API_KEY` 为空 →
`ask_pipeline._stream_llm()` 抛 `RuntimeError: 未配置 DeepSeek Key` → SSE 断流 →
nginx 记 `upstream prematurely closed connection` → 浏览器只显示"网络错误"。

**加固**（四层）：
1. 变量抽到 `env.prod`（单一来源），start.sh 只负责加载与校验 → 重建容器不会再漏项；
2. `start.sh` 增加前置自检：变量缺失 / 宿主 Ollama 不可达时**在启动日志里明确报错**；
3. 后端 `_ensure_provider_ready()`：DeepSeek 无 Key 时在**建立 SSE 之前**返回 400 明确文案（不再表现为网络错误）；
4. 每 15 分钟健康巡检任务 `MaintainProdHealth`：Ollama 掉线自动拉起、后端不可用自动重启，并写 `local\backup\prod_health.log`。

## 四、日常运维命令

| 目的 | 命令 |
|---|---|
| **一键体检** | `python deploy\prod\verify_prod.py`（18 项：容器/端口/变量/Ollama/nginx/两种模型真实提问） |
| 快速体检 | `python deploy\prod\verify_prod.py --quick`（跳过 LLM 调用） |
| 改变量后生效 | `docker exec maintain-ubuntu bash /opt/restart-backend.sh` |
| 看启动自检 | `docker logs maintain-ubuntu --tail 30`（含 `[ENV]` / `[OLLAMA]` 行） |
| 看后端日志 | `docker exec maintain-ubuntu tail -50 /tmp/backend.log` |
| 看 nginx 错误 | `docker exec maintain-ubuntu tail -30 /var/log/nginx/error.log` |
| 巡检日志 | `local\backup\prod_health.log` |
| 手动触发巡检 | `schtasks /Run /TN "MaintainProdHealth"` |
| 宿主 Ollama 自启/守护 | 登录自启快捷方式 + 任务 `OllamaServeWatch`（每 15 分钟，静默 VBS） |

## 五、排查口诀

| 症状 | 先看 | 典型原因 |
|---|---|---|
| 前端"网络错误" | `/tmp/backend.log` + nginx `error.log` | 后端抛异常导致 SSE 断流（如 Key 缺失、Ollama 不可达） |
| 问答很慢/超时 | 宿主 `netstat -ano \| findstr :11434` | 宿主 Ollama 未运行或模型在冷加载 |
| 接口 404（新功能缺失） | `docker exec maintain-ubuntu ls -l /opt/maintain/maintain-saas/app/services/` | 生产还是旧代码，需部署 |
| 变量疑似丢失 | 后端进程 `/proc/<pid>/environ` | 别用 `docker inspect .Config.Env` 判断 |

## 六、待办建议

1. **密钥治理**：`env.prod` 里目前是明文 Key，建议改由部署时注入（脚本里写 `${CODER_API_KEY}`），并限制文件权限（已是 600）。
2. **代码部署流程**：生产目前仍是旧代码（`/api/v1/price-lists`、`/api/v1/patrol/*` 未上线）；需要时走 `maintain-saas-deploy` 技能流程，并在部署后跑 `verify_prod.py`。
