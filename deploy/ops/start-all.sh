#!/bin/bash
# 幂等拉起 maintain-* 四个容器（已在跑则跳过；不触碰任何非 maintain-* 资源）
# 参数与 apply-release.sh 保持一致：web 带 seccomp（老内核必需）、ollama 带调优参数
set -u
source "$(dirname "$0")/config.sh"

log() { echo "[$(date '+%F %T')] $*"; }
running() { [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = "true" ]; }

docker network inspect "$NET" >/dev/null 2>&1 || { docker network create "$NET" >/dev/null; log "已创建网络 $NET"; }

if ! running maintain-qdrant; then
  docker rm -f maintain-qdrant >/dev/null 2>&1
  docker run -d --name maintain-qdrant --restart unless-stopped --network "$NET" \
    -p 127.0.0.1:6333:6333 -v "$BASE/qdrant_storage:/qdrant/storage" \
    --memory=4g --log-opt max-size=50m --log-opt max-file=3 qdrant/qdrant:v1.10.1 >/dev/null
  log "已启动 maintain-qdrant"
else log "maintain-qdrant 运行中，跳过"; fi

if ! running maintain-ollama; then
  docker rm -f maintain-ollama >/dev/null 2>&1
  docker run -d --name maintain-ollama --restart unless-stopped --network "$NET" \
    -p 127.0.0.1:11434:11434 -v "$BASE/ollama_models:/root/.ollama" \
    -e OLLAMA_KEEP_ALIVE="$OLLAMA_KEEP_ALIVE" \
    -e OLLAMA_NUM_PARALLEL="$OLLAMA_NUM_PARALLEL" \
    -e OLLAMA_NUM_THREADS="$OLLAMA_NUM_THREADS" \
    -e OLLAMA_MAX_LOADED_MODELS=2 \
    --memory=8g --log-opt max-size=50m --log-opt max-file=3 ollama/ollama >/dev/null
  log "已启动 maintain-ollama（并发 $OLLAMA_NUM_PARALLEL / 线程 $OLLAMA_NUM_THREADS）"
  nohup sh -c "curl -s -m 900 -o /dev/null -w 'warmup=%{time_total}s\n' http://127.0.0.1:11434/api/embed -d '{\"model\":\"bge-m3\",\"input\":[\"预热\"]}' > $BASE/logs/warmup.log 2>&1" >/dev/null 2>&1 &
else log "maintain-ollama 运行中，跳过"; fi

if ! running maintain-backend; then
  docker rm -f maintain-backend >/dev/null 2>&1
  docker run -d --name maintain-backend --restart unless-stopped \
    --network "$NET" --add-host=host.docker.internal:host-gateway \
    -p "127.0.0.1:${HOST_PORT_API}:8000" -v "$BASE/data:/opt/maintain/data:ro" \
    --env-file "$BASE/env.prod" --env-file "$BASE/secret.env" \
    --memory=2g --log-opt max-size=50m --log-opt max-file=3 \
    "${BACKEND_IMAGE}:${BACKEND_TAG}" >/dev/null
  log "已启动 maintain-backend（${BACKEND_TAG}）"
else log "maintain-backend 运行中，跳过"; fi

if ! running maintain-web; then
  docker rm -f maintain-web >/dev/null 2>&1
  docker run -d --name maintain-web --restart unless-stopped --network "$NET" \
    -p "${HOST_PORT_WEB}:80" --memory=256m --security-opt seccomp=unconfined \
    --log-opt max-size=20m --log-opt max-file=3 "${WEB_IMAGE}:${WEB_TAG}" >/dev/null
  log "已启动 maintain-web（${WEB_TAG}）"
else log "maintain-web 运行中，跳过"; fi

log "===== 容器状态 ====="
docker ps --filter name=maintain- --format '{{.Names}} | {{.Status}}'
