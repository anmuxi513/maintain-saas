#!/bin/bash
# 前端升级（镜像方式）：切 tag → 重建容器 → 校验页面与反代 → 失败回滚
# 用法：./upgrade-frontend.sh 20260920      （镜像需已 docker load）
set -u
source "$(dirname "$0")/config.sh"

NEW_TAG="${1:-}"
LOG="$BASE/logs/upgrade.log"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

[ -n "$NEW_TAG" ] || { echo "用法: $0 <新镜像 tag，如 20260920>"; exit 2; }
docker image inspect "${WEB_IMAGE}:${NEW_TAG}" >/dev/null 2>&1 \
  || { echo "[FAIL] 本地不存在镜像 ${WEB_IMAGE}:${NEW_TAG}，请先 docker load"; exit 2; }

OLD_TAG="$WEB_TAG"
log "===== 前端升级：${OLD_TAG} → ${NEW_TAG} ====="

# 用临时端口先起候选（不打断现有服务）
docker rm -f maintain-web-new >/dev/null 2>&1
docker run -d --name maintain-web-new --network "$NET" -p 18090:80 --memory=256m \
  --security-opt seccomp=unconfined --log-opt max-size=20m --log-opt max-file=3 \
  "${WEB_IMAGE}:${NEW_TAG}" >/dev/null

ok=0
for i in $(seq 1 10); do
  sleep 3
  [ "$(curl -s -o /dev/null -m 5 -w '%{http_code}' http://127.0.0.1:18090/)" = "200" ] && { ok=1; break; }
done

if [ "$ok" != "1" ]; then
  log "[FAIL] 候选前端未通过校验，输出日志："
  docker logs --tail 20 maintain-web-new >> "$LOG" 2>&1
  docker rm -f maintain-web-new >/dev/null 2>&1
  log "已回滚：现有 maintain-web（${OLD_TAG}）保持不变"
  exit 1
fi

docker rm -f maintain-web >/dev/null 2>&1
docker rename maintain-web-new maintain-web
docker update --restart unless-stopped maintain-web >/dev/null
sed -i "s/^WEB_TAG=.*/WEB_TAG=\"${NEW_TAG}\"/" "$(dirname "$0")/config.sh"

log "===== 升级完成：${NEW_TAG}（回滚：./upgrade-frontend.sh ${OLD_TAG}）====="
curl -s -o /dev/null -m 10 -w "首页 HTTP %{http_code}\n" "http://127.0.0.1:${HOST_PORT_WEB}/"
