#!/bin/bash
# ============================================================
# maintain-ubuntu 容器自启脚本（PG -> Qdrant -> 后端 -> nginx）
#
# 规范（2026-09-15 起）：
#   1) 环境变量**只从 /opt/maintain/env.prod 读取**（唯一来源），脚本内不再内联写变量；
#      原因：内联变量在容器重建后会回到镜像旧版本，曾导致 CODER_* 丢失、DeepSeek 模式崩溃。
#   2) 启动前做**前置自检**：必需变量是否齐全、宿主 Ollama 是否可达；
#      缺项直接打印 [ENV][ERROR] 明确报错（而不是等用户提问时才 500）。
#   3) 后端可用 /opt/restart-backend.sh 单独重启（改 env.prod 后无需重启容器）。
# ============================================================
set -o pipefail

ENV_FILE=/opt/maintain/env.prod
APP_DIR=/opt/maintain/maintain-saas
PY=/opt/py312/bin/python
REQUIRED="OLLAMA_HOST LLM_MODEL QDRANT_URL DB_URL CODER_API_KEY"

echo "[start.sh] 拉起 maintain-ubuntu 全部服务..."

# ---------- 0. 加载并校验环境变量 ----------
if [ -f "$ENV_FILE" ]; then
    set -a
    # shellcheck disable=SC1090
    . "$ENV_FILE"
    set +a
    echo "  [ENV] 已加载 $ENV_FILE"
else
    echo "  [ENV][ERROR] 缺少 $ENV_FILE —— 后端将使用代码默认值，DeepSeek/Ollama 相关功能可能不可用"
fi

ENV_MISSING=""
for v in $REQUIRED; do
    eval "val=\${$v}"
    if [ -z "$val" ]; then
        ENV_MISSING="$ENV_MISSING $v"
    fi
done
if [ -n "$ENV_MISSING" ]; then
    echo "  [ENV][ERROR] 以下必需变量为空:$ENV_MISSING  （请检查 $ENV_FILE）"
else
    echo "  [ENV] 必需变量齐全（含 CODER_API_KEY，长度 ${#CODER_API_KEY}）"
fi

# ---------- 1. PostgreSQL 14 ----------
if pg_lsclusters 2>/dev/null | grep -q "14.*online"; then
    echo "  PG 已在运行"
else
    chown -R postgres:postgres /var/lib/postgresql/14/main 2>/dev/null
    chmod 700 /var/lib/postgresql/14/main
    pg_ctlcluster 14 main start
    echo "  PG 已启动"
fi

# ---------- 2. Qdrant ----------
if ! curl -s http://127.0.0.1:6333/collections >/dev/null 2>&1; then
    cd /opt/qdrant && nohup ./qdrant >/tmp/qdrant.log 2>&1 &
    echo "  Qdrant 已启动"
else
    echo "  Qdrant 已在运行"
fi
sleep 3

# ---------- 2.5 宿主 Ollama 可达性自检（生产问答强依赖）----------
if curl -s --max-time 5 "${OLLAMA_HOST}/api/tags" >/dev/null 2>&1; then
    echo "  [OLLAMA] 宿主 Ollama 可达: $OLLAMA_HOST"
else
    echo "  [OLLAMA][ERROR] 宿主 Ollama 不可达: $OLLAMA_HOST —— 本地模型问答会失败！"
    echo "            排查：宿主机 netstat -ano | findstr :11434；未监听则 schtasks /Run /TN OllamaServeWatch"
fi

# ---------- 3. FastAPI 后端 ----------
if [ -x /opt/restart-backend.sh ]; then
    /opt/restart-backend.sh
else
    echo "  [WARN] 未找到 /opt/restart-backend.sh，使用内联方式启动"
    cd "$APP_DIR" && nohup "$PY" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >/tmp/backend.log 2>&1 &
fi
sleep 3

# ---------- 4. nginx ----------
nginx 2>/dev/null || nginx
echo "  nginx 已启动"

echo "[start.sh] 完成。"
curl -s http://127.0.0.1:8000/health && echo

# 保持前台运行（容器 CMD 不能退出，否则 restart policy 会循环重启）
tail -f /dev/null
