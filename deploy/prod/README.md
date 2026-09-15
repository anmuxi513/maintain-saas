# -*- coding: utf-8 -*-
"""生产容器部署说明（maintain-ubuntu）

## 一、容器是怎么跑起来的

```
镜像: maintain/ubuntu-deploy:v4-start
CMD : bash /opt/start.sh          # 容器内脚本，拉起 PG → Qdrant → 后端 → nginx
重启策略: unless-stopped
端口: 5432 / 6333 / 8001→8000 / 8090→80
```

**关键**：后端所需的环境变量（OLLAMA_HOST / LLM_MODEL / QDRANT_URL / DB_URL / CODER_*）
**不是通过 `docker run -e` 传的**，而是**写死在 `/opt/start.sh` 里**（`env VAR=... python -m uvicorn ...`）。
所以：

- 重建容器（docker run / docker compose up 新建）**不会丢**这些变量——因为它们在脚本文件里；
- 但 **`docker inspect .Config.Env` 只会显示 PATH**，别据此判断"变量丢了"；
- 判断变量是否生效，要看**后端进程的 /proc/<pid>/environ**。

## 二、2026-09-15 事故（已修复）

**现象**：前端切到 DeepSeek 模式后，请求报 `请求失败：network error`。

**根因**：`/opt/start.sh` 里给后端注入环境变量时**漏了 `CODER_*` 这一组**，
`config.CODER_API_KEY` 为空 → `ask_pipeline._stream_llm()` 抛
`RuntimeError: 未配置 DeepSeek Key（CODER_API_KEY）` → SSE 生成器中断 →
nginx 记录 `upstream prematurely closed connection while reading upstream` →
浏览器只看到"网络错误"（真正的错误被 Nginx 吞掉了）。

**修复**：在 `/opt/start.sh` 的后端启动块补上：

```bash
env OLLAMA_HOST=http://host.docker.internal:11434 \
    LLM_MODEL=qwen3:1.7b \
    QDRANT_MODE=server \
    QDRANT_URL=http://127.0.0.1:6333 \
    DB_URL=postgresql://maintain:maintain123@127.0.0.1:5432/maintain \
    CODER_ENABLED=1 \
    CODER_API_BASE=https://api.deepseek.com \
    CODER_API_KEY=<部署时注入> \
    CODER_MODEL=deepseek-v4-flash \
    /opt/py312/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 \
    >/tmp/backend.log 2>&1 &
```

然后 `docker restart maintain-ubuntu` 使其生效（本文件即修补后的 start.sh 脱敏副本）。

## 三、排查口诀（生产出问题时按序看）

| 症状 | 先看 | 判断 |
|---|---|---|
| 前端"网络错误" | `docker exec maintain-ubuntu tail -30 /tmp/backend.log` | 后端是否抛异常（如 Key 缺失、Ollama 连不上） |
| 同上 | `docker exec maintain-ubuntu tail -20 /var/log/nginx/error.log` | 是否 `upstream prematurely closed connection`（后端崩）或 502/504 |
| 问答超时 | `netstat -ano \| findstr :11434`（宿主机） | Ollama 是否在跑；不在就跑 `schtasks /Run /TN "OllamaServeWatch"` |
| 容器内变量 | `tr '\0' '\n' < /proc/$(pgrep -f uvicorn)/environ` | 拿没拿到 OLLAMA_HOST / CODER_* 等 |
| 容器重启 | `docker logs maintain-ubuntu --tail 20` | start.sh 是否每个服务都报"已启动" |

## 四、建议（待办）

1. **后端优雅降级**：`provider=deepseek` 且 Key 为空时，应返回明确的 400 文案
   （"DeepSeek 未配置，请切换到本地模型"）而不是让 SSE 断流；
   已在 `app/main.py` 加了守卫（见代码注释），下次部署随版本生效。
2. **密钥来源**：当前 Key 明文写在容器脚本里；建议改为部署时从环境变量/密管注入。
3. **容器重建后**：用本目录的 `start.sh` 覆盖 `/opt/start.sh`（`docker cp`），再重启容器。
