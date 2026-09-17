#!/bin/bash
# 后端升级（镜像方式）：切 tag → 重启容器 → 体检 → 失败自动回滚
# 用法：./upgrade-backend.sh py312-20260920      （镜像需已 docker load 到本机）
set -u
source "$(dirname "$0")/config.sh"

NEW_TAG="${1:-}"
LOG="$BASE/logs/upgrade.log"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

[ -n "$NEW_TAG" ] || { echo "用法: $0 <新镜像 tag，如 py312-20260920>"; exit 2; }
docker image inspect "${BACKEND_IMAGE}:${NEW_TAG}" >/dev/null 2>&1 \
  || { echo "[FAIL] 本地不存在镜像 ${BACKEND_IMAGE}:${NEW_TAG}，请先 docker load"; exit 2; }

OLD_TAG="$BACKEND_TAG"
log "===== 后端升级：${OLD_TAG} → ${NEW_TAG} ====="

# 1) 备份当前配置与代码版本信息
mkdir -p "$BASE/backup"
cp -a "$BASE/env.prod" "$BASE/backup/env.prod.$OLD_TAG" 2>/dev/null
cp -a "$BASE/secret.env" "$BASE/backup/secret.env.$OLD_TAG" 2>/dev/null

# 2) 用新 tag 起容器（先起在临时名字上，验证通过再顶替，保证最小中断）
docker rm -f maintain-backend-new >/dev/null 2>&1
log "启动候选容器 maintain-backend-new（${NEW_TAG}）"
docker run -d --name maintain-backend-new --network "$NET" \
  --add-host=host.docker.internal:host-gateway \
  -p "127.0.0.1:18000:8000" \
  -v "$BASE/data:/opt/maintain/data:ro" \
  --env-file "$BASE/env.prod" --env-file "$BASE/secret.env" \
  --memory=2g --log-opt max-size=50m --log-opt max-file=3 \
  "${BACKEND_IMAGE}:${NEW_TAG}" >/dev/null

log "等待候选容器就绪（最多 60s）"
ok=0
for i in $(seq 1 20); do
  sleep 3
  [ "$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:18000/health)" = "200" ] && { ok=1; break; }
done

if [ "$ok" != "1" ]; then
  log "[FAIL] 候选容器未通过健康检查，输出最后 20 行日志："
  docker logs --tail 20 maintain-backend-new >> "$LOG" 2>&1
  docker rm -f maintain-backend-new >/dev/null 2>&1
  log "已回滚：现有 maintain-backend（${OLD_TAG}）保持不变"
  exit 1
fi

# 3) 顶替：切换正式容器
log "候选容器健康检查通过，切换正式容器"
docker rm -f maintain-backend >/dev/null 2>&1
docker rename maintain-backend-new maintain-backend
docker update --restart unless-stopped maintain-backend >/dev/null

# 4) 更新 config 里的 tag（保留旧 tag 便于回滚）
sed -i "s/^BACKEND_TAG=.*/BACKEND_TAG=\"${NEW_TAG}\"/" "$(dirname "$0")/config.sh"

log "===== 升级完成：${NEW_TAG}（回滚办法：./upgrade-backend.sh ${OLD_TAG}）====="
bash "$(dirname "$0")/health.sh" | tail -5
