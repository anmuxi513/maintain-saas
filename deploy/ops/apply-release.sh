#!/bin/bash
# 一键应用发布（服务器侧只做"接收与切换"，不做构建/调优）
#
# 用法：bash ~/maintain/ops/apply-release.sh <后端镜像tag> [<前端镜像tag>]
#   例：bash ~/maintain/ops/apply-release.sh py312-20260916d 20260916d
#
# 做四件事：
#   1) docker load 本地已上传的镜像 tar
#   2) 恢复 Qdrant 快照（~/maintain/snapshots/*.snapshot）—— 替代在服务器上跑 seed
#   3) 重建 Ollama（带调优参数：并发 2 / 线程 8 / 保活 30m）
#   4) 重建后端与前端容器，并做健康自检
set -u
BASE=/home/easyits/maintain
NET=maintain-net
QDRANT=http://127.0.0.1:6333
LOG="$BASE/logs/apply-$(date '+%Y%m%d-%H%M%S').log"
mkdir -p "$BASE/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

BE_TAG="${1:-}"
WEB_TAG="${2:-}"
[ -n "$BE_TAG" ] || { echo "用法: $0 <后端tag> [前端tag]"; exit 2; }

log "===== 应用发布开始：backend=$BE_TAG web=${WEB_TAG:-保持} ====="

# ---------- 1) load 镜像 ----------
for f in "$BASE/images/maintain-backend-${BE_TAG}.tar" "$BASE/images/maintain-web-${WEB_TAG}.tar"; do
  [ -f "$f" ] && { docker load -i "$f" >/dev/null 2>&1 && log "已载入 $(basename "$f")"; }
done

# ---------- 2) 恢复 Qdrant 快照 ----------
if [ -d "$BASE/snapshots" ] && [ -n "$(ls -A "$BASE/snapshots" 2>/dev/null)" ]; then
  for snap in "$BASE/snapshots"/*.snapshot; do
    [ -f "$snap" ] || continue
    name=$(basename "$snap" .snapshot)
    # 集合不存在则先创建（维度 1024 = bge-m3）
    if ! curl -s -m 10 "$QDRANT/collections/$name" | grep -q '"status":"ok"'; then
      curl -s -m 30 -X PUT "$QDRANT/collections/$name" \
        -H 'Content-Type: application/json' \
        -d '{"vectors":{"size":1024,"distance":"Cosine"}}' >/dev/null
      log "已创建集合 $name"
    fi
    code=$(curl -s -m 900 -o /tmp/snap_upload.json -w '%{http_code}' \
      -X POST "$QDRANT/collections/$name/snapshots/upload?priority=snapshot" \
      -F "snapshot=@$snap")
    pts=$(curl -s -m 15 "$QDRANT/collections/$name" | grep -o '"points_count":[0-9]*' | head -1 | cut -d: -f2)
    log "恢复快照 $name → HTTP $code，点数 $pts"
  done
else
  log "无快照目录（跳过恢复）"
fi

# ---------- 3) 重建 Ollama（调优：并发/线程/保活）----------
log "重建 maintain-ollama（NUM_PARALLEL=2 / NUM_THREADS=8 / KEEP_ALIVE=30m）"
docker rm -f maintain-ollama >/dev/null 2>&1
docker run -d --name maintain-ollama --restart unless-stopped --network "$NET" \
  -p 127.0.0.1:11434:11434 \
  -v "$BASE/ollama_models:/root/.ollama" \
  -e OLLAMA_KEEP_ALIVE=30m \
  -e OLLAMA_NUM_PARALLEL=2 \
  -e OLLAMA_MAX_LOADED_MODELS=2 \
  -e OLLAMA_NUM_THREADS=8 \
  --memory=8g --log-opt max-size=50m --log-opt max-file=3 \
  ollama/ollama >/dev/null
sleep 8
# 后台预热 bge-m3（不阻塞后续步骤）
nohup sh -c "curl -s -m 900 -o /dev/null -w 'warmup=%{time_total}s\n' http://127.0.0.1:11434/api/embed -d '{\"model\":\"bge-m3\",\"input\":[\"预热\"]}' > $BASE/logs/warmup.log 2>&1" >/dev/null 2>&1 &
log "已启动后台预热（日志：$BASE/logs/warmup.log）"

# ---------- 4) 重建后端 / 前端 ----------
log "重建 maintain-backend（$BE_TAG）"
docker rm -f maintain-backend >/dev/null 2>&1
docker run -d --name maintain-backend --restart unless-stopped \
  --network "$NET" --add-host=host.docker.internal:host-gateway \
  -p 127.0.0.1:8000:8000 \
  -v "$BASE/data:/opt/maintain/data:ro" \
  --env-file "$BASE/env.prod" --env-file "$BASE/secret.env" \
  --memory=2g --log-opt max-size=50m --log-opt max-file=3 \
  "maintain/backend:${BE_TAG}" >/dev/null
sleep 12

if [ -n "$WEB_TAG" ]; then
  log "重建 maintain-web（$WEB_TAG）"
  docker rm -f maintain-web >/dev/null 2>&1
  docker run -d --name maintain-web --restart unless-stopped --network "$NET" \
    -p 8090:80 --memory=256m --security-opt seccomp=unconfined \
    --log-opt max-size=20m --log-opt max-file=3 \
    "maintain/web:${WEB_TAG}" >/dev/null
  sleep 5
fi

# ---------- 自检 ----------
log "----- 自检 -----"
log "健康：$(curl -s -m 20 http://127.0.0.1:8000/health)"
log "前端根路径：HTTP $(curl -s -o /dev/null -m 15 -w '%{http_code}' http://127.0.0.1:8090/)"
log "前端子路径：HTTP $(curl -s -o /dev/null -m 15 -w '%{http_code}' http://127.0.0.1:8090/maintain/)"
for c in collection_general_maintain collection_jtg5310_full collection_asphalt_spec_full collection_cement_pavement_full collection_cjj36_full collection_tenant_hneg; do
  n=$(curl -s -m 10 "$QDRANT/collections/$c" | grep -o '"points_count":[0-9]*' | head -1 | cut -d: -f2)
  log "集合 $c = ${n:-?}"
done
log "容器："$(docker ps --filter name=maintain- --format '{{.Names}}({{.Status}})' | tr '\n' ' ')
log "===== 应用发布完成（日志：$LOG）====="
