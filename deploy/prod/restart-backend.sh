#!/bin/bash
# ============================================================
# 幂等重启后端（容器内）：/opt/restart-backend.sh
#   - 从 /opt/maintain/env.prod 加载环境变量（唯一来源）
#   - 已在健康状态则直接返回
#   - 供 /opt/start.sh 调用，也可手动执行：docker exec maintain-ubuntu bash /opt/restart-backend.sh
# ============================================================
set -o pipefail

ENV_FILE=/opt/maintain/env.prod
APP_DIR=/opt/maintain/maintain-saas
PY=/opt/py312/bin/python

if [ -f "$ENV_FILE" ]; then
    set -a
    # shellcheck disable=SC1090
    . "$ENV_FILE"
    set +a
fi

if curl -s --max-time 5 http://127.0.0.1:8000/health >/dev/null 2>&1; then
    echo "  后端已在运行"
    exit 0
fi

# 清掉可能残留的僵尸进程
pkill -f "uvicorn app.main:app" 2>/dev/null
sleep 1

cd "$APP_DIR" || { echo "  [ERROR] 目录不存在: $APP_DIR"; exit 1; }
nohup "$PY" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >/tmp/backend.log 2>&1 &
echo "  后端已启动（env: $ENV_FILE）"

# 等待就绪并回显关键变量，便于日志排查
for i in $(seq 1 20); do
    sleep 1
    if curl -s --max-time 3 http://127.0.0.1:8000/health >/dev/null 2>&1; then
        pid=$(pgrep -f "uvicorn app.main" | head -1)
        echo "  后端就绪 pid=$pid (${i}s)"
        tr '\0' '\n' < "/proc/$pid/environ" | grep -E "^(OLLAMA_HOST|LLM_MODEL|QDRANT_URL|DB_URL|CODER_ENABLED|CODER_MODEL|CODER_API_KEY)=" \
            | sed 's/\(CODER_API_KEY=.\{8\}\).*/\1.../' | sed 's/^/    /'
        exit 0
    fi
done
echo "  [ERROR] 后端启动超时，请查看 /tmp/backend.log"
exit 1
