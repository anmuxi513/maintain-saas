#!/bin/bash
# maintain-ubuntu 容器自启脚本：容器启动时拉起全部服务
# PG → Qdrant → 后端 → nginx（依赖顺序）

echo "[start.sh] 拉起 maintain-ubuntu 全部服务..."

# 1. PostgreSQL 14（数据目录由卷挂载）
if pg_lsclusters 2>/dev/null | grep -q "14.*online"; then
    echo "  PG 已在运行"
else
    # Windows 卷挂载默认 777，PG 要求 0700/0750；属主须为 postgres
    chown -R postgres:postgres /var/lib/postgresql/14/main 2>/dev/null
    chmod 700 /var/lib/postgresql/14/main
    pg_ctlcluster 14 main start
    echo "  PG 已启动"
fi

# 2. Qdrant server（数据在 /opt/qdrant/storage，由卷挂载）
if ! curl -s http://127.0.0.1:6333/collections >/dev/null 2>&1; then
    cd /opt/qdrant && nohup ./qdrant >/tmp/qdrant.log 2>&1 &
    echo "  Qdrant 已启动"
else
    echo "  Qdrant 已在运行"
fi
sleep 3

# 3. FastAPI 后端（连 PG + Qdrant，Ollama 走宿主）
if ! curl -s http://127.0.0.1:8000/health >/dev/null 2>&1; then
    cd /opt/maintain/maintain-saas && \
    env OLLAMA_HOST=http://host.docker.internal:11434 \
        LLM_MODEL=qwen3:1.7b \
        QDRANT_MODE=server \
        QDRANT_URL=http://127.0.0.1:6333 \
        DB_URL=postgresql://maintain:maintain123@127.0.0.1:5432/maintain \
        CODER_ENABLED=1 \
        CODER_API_BASE=https://api.deepseek.com \
        CODER_API_KEY=${CODER_API_KEY} \
        CODER_MODEL=deepseek-v4-flash \
        /opt/py312/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 \
        >/tmp/backend.log 2>&1 &
    echo "  后端已启动"
else
    echo "  后端已在运行"
fi
sleep 3

# 4. nginx（前端静态 + /api 反代）
nginx 2>/dev/null || nginx
echo "  nginx 已启动"

echo "[start.sh] 完成。"
curl -s http://127.0.0.1:8000/health && echo

# 保持前台运行（容器 CMD 不能退出，否则 restart policy 会循环重启）
tail -f /dev/null
