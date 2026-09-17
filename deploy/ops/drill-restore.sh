#!/bin/bash
# 恢复演练：从最近一次备份里取快照 → 删除集合 → 重新恢复 → 校验点数一致
# 用途：验证"备份真的能用"（只验证 checksum 不算数）
# 用法：bash drill-restore.sh [集合名]
#   默认 collection_general_maintain（39 点，可从种子重建，风险最低）
#   也可以指定 collection_tenant_hneg 等；演练会短暂删除该集合，请避开业务高峰
set -u
source "$(dirname "$0")/config.sh"

COLL="${1:-collection_general_maintain}"
LOG="$BASE/logs/drill.log"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

LATEST=$(ls -t "$BACKUP_DIR" 2>/dev/null | head -1)
[ -n "${LATEST:-}" ] || { log "[FAIL] 备份目录为空，无法演练"; exit 2; }
SNAP="$BACKUP_DIR/$LATEST/qdrant/$COLL.snapshot"
[ -f "$SNAP" ] || { log "[FAIL] 快照不存在：$SNAP"; exit 2; }

before=$(curl -s -m 10 "$QDRANT_URL/collections/$COLL" | grep -o '"points_count":[0-9]*' | head -1 | cut -d: -f2)
log "===== 恢复演练开始：$COLL（当前 $before 点）；快照 $SNAP ====="

curl -s -m 60 -X DELETE "$QDRANT_URL/collections/$COLL" >/dev/null
gone=$(curl -s -m 10 -o /dev/null -w '%{http_code}' "$QDRANT_URL/collections/$COLL")
log "已删除集合（再查 HTTP $gone，期望 404）"

curl -s -m 60 -X PUT "$QDRANT_URL/collections/$COLL" -H 'Content-Type: application/json' \
  -d '{"vectors":{"size":1024,"distance":"Cosine"}}' >/dev/null
log "已重建空集合"

code=$(curl -s -m 300 -o /tmp/drill_upload.json -w '%{http_code}' \
  -X POST "$QDRANT_URL/collections/$COLL/snapshots/upload?priority=snapshot" -F "snapshot=@$SNAP")
after=$(curl -s -m 15 "$QDRANT_URL/collections/$COLL" | grep -o '"points_count":[0-9]*' | head -1 | cut -d: -f2)
log "恢复 HTTP $code；恢复后点数 $after"

if [ "${after:-0}" = "${before:-1}" ] && [ "${after:-0}" -gt 0 ]; then
  log "结论：恢复演练通过（$before → $after）"
  exit 0
fi
log "结论：恢复演练失败（$before → $after），请人工介入"
echo "[$(date '+%F %T')] 恢复演练失败：$COLL $before → $after" >> "$BASE/logs/ALERT-$(date '+%Y%m%d').txt"
exit 1
