#!/bin/bash
# ============================================================
# 幂等重启后端（容器内）：/opt/restart-backend.sh [--force]
#   - 从 /opt/maintain/secret.env（密钥，600）与 /opt/maintain/env.prod 加载环境变量（唯一来源）
#   - 已在健康状态则直接返回；--force 强制重启（改了 env.prod/secret.env 后用它生效）
#   - 供 /opt/start.sh 调用，也可手动执行：
#       docker exec maintain-ubuntu bash /opt/restart-backend.sh --force
# ============================================================
set -o pipefail

ENV_FILE=/opt/maintain/env.prod
SECRET_FILE=/opt/maintain/secret.env
APP_DIR=/opt/maintain/maintain-saas
PY=/opt/py312/bin/python

FORCE=0
[ "$1" = "--force" ] && FORCE=1

if [ -f "$SECRET_FILE" ]; then
    set -a
    # shellcheck disable=SC1090
    . "$SECRET_FILE"
    set +a
fi

if [ -f "$ENV_FILE" ]; then
    set -a
    # shellcheck disable=SC1090
    . "$ENV_FILE"
    set +a
fi

if [ "$FORCE" = "0" ] && curl -s --max-time 5 http://127.0.0.1:8000/health >/dev/null 2>&1; then
    echo "  后端已在运行（如需强制重载配置请加 --force）"
    exit 0
fi

# 清掉可能残留的僵尸进程
pkill -f "[u]vicorn app.main:app" 2>/dev/null
sleep 1

cd "$APP_DIR" || { echo "  [ERROR] 目录不存在: $APP_DIR"; exit 1; }
nohup "$PY" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 >/tmp/backend.log 2>&1 &
echo "  后端已启动（env: $ENV_FILE）"

# 等待就绪并回显关键变量，便于日志排查
for i in $(seq 1 20); do
    sleep 1
    if curl -s --max-time 3 http://127.0.0.1:8000/health >/dev/null 2>&1; then
        pid=$(pgrep -f "[u]vicorn app.main" | head -1)
        echo "  后端就绪 pid=$pid (${i}s)"
        tr '\0' '\n' < "/proc/$pid/environ" | grep -E "^(OLLAMA_HOST|LLM_MODEL|QDRANT_URL|DB_URL|CODER_ENABLED|CODER_MODEL|CODER_API_KEY)=" \
            | sed 's/\(CODER_API_KEY=.\{8\}\).*/\1.../' | sed 's/^/    /'
        # 密钥注入自检（缺失不再致命：会自动降级本地模型，这里只做显式告知）
        # injected=yes/no 供宿主机脚本（deploy/prod/apply.ps1）机器解析，勿改格式
        if tr '\0' '\n' < "/proc/$pid/environ" | grep -q "^CODER_API_KEY=."; then
            echo "    [ENV] CODER_API_KEY injected=yes（已注入进程环境，DeepSeek 模式可用）"
        else
            echo "    [ENV][WARN] CODER_API_KEY injected=no（未注入，DeepSeek 模式将自动降级本地模型）"
        fi
        exit 0
    fi
done
echo "  [ERROR] 后端启动超时，请查看 /tmp/backend.log"
exit 1
