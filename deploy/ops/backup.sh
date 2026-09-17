#!/bin/bash
# 每日备份：我方库 pg_dump + Qdrant 快照（含校验）+ 清理过期
# 说明：知识库集合可从本地快照重建，但为省事一并备份；单份约 400MB，保留 BACKUP_KEEP_DAYS 天
set -u
source "$(dirname "$0")/config.sh"

LOG="$BASE/logs/backup.log"
STAMP=$(date '+%Y%m%d-%H%M%S')
DEST="$BACKUP_DIR/$STAMP"
mkdir -p "$DEST/qdrant" "$DEST/pg" "$BASE/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
FAIL=0

log "===== 备份开始（$STAMP）====="

# ---------- 1) 我方库 pg_dump（只导自己的库，不碰对方任何库）----------
if docker exec postgres bash -c "pg_dump -h 127.0.0.1 -p 5432 -U postgres -Fc -d maintain -f /tmp/maintain.dump" 2>>"$LOG"; then
  docker exec postgres bash -c "cat /tmp/maintain.dump" > "$DEST/pg/maintain.dump" 2>>"$LOG"
  docker exec postgres rm -f /tmp/maintain.dump
  size=$(du -m "$DEST/pg/maintain.dump" | cut -f1)
  sha=$(sha256sum "$DEST/pg/maintain.dump" | cut -c1-16)
  log "PG 导出 ok：maintain.dump ${size}MB（sha256 ${sha}…）"
else
  log "[FAIL] PG 导出失败"; FAIL=1
fi

# ---------- 2) Qdrant 快照（逐个集合，含 sha256 校验）----------
if [ "$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$QDRANT_URL/collections")" = "200" ]; then
  for c in $(curl -s -m 15 "$QDRANT_URL/collections" | grep -o '"name":"[^"]*"' | cut -d'"' -f4); do
    n=$(curl -s -m 10 "$QDRANT_URL/collections/$c" | grep -o '"points_count":[0-9]*' | head -1 | cut -d: -f2)
    [ -z "${n:-}" ] && continue
    [ "$n" -eq 0 ] && continue
    snap=$(curl -s -m 300 -X POST "$QDRANT_URL/collections/$c/snapshots?wait=true" | grep -o '"name":"[^"]*"' | head -1 | cut -d'"' -f4)
    if [ -n "${snap:-}" ] && curl -s -m 900 -o "$DEST/qdrant/${c}.snapshot" "$QDRANT_URL/collections/$c/snapshots/$snap"; then
      ( cd "$DEST/qdrant" && sha256sum "${c}.snapshot" > "${c}.snapshot.sha256" )
      if ( cd "$DEST/qdrant" && sha256sum -c "${c}.snapshot.sha256" >/dev/null 2>&1 ); then
        log "  快照 $c（$n 点，$(du -m "$DEST/qdrant/${c}.snapshot" | cut -f1)MB，checksum ok）"
      else
        log "  [FAIL] $c 校验不通过"; FAIL=1
      fi
    else
      log "  [FAIL] $c 快照失败"; FAIL=1
    fi
  done
else
  log "[FAIL] Qdrant 不可访问"; FAIL=1
fi

# ---------- 3) 外推共享存储（异盘副本，避免"盘坏=数据+备份一起没"）----------
if [ -d "$(dirname "$NFS_BACKUP_DIR")" ]; then
  if mkdir -p "$NFS_BACKUP_DIR" 2>/dev/null && cp -a "$DEST" "$NFS_BACKUP_DIR/" 2>/dev/null; then
    log "已外推共享存储：$NFS_BACKUP_DIR/$(basename "$DEST")"
  else
    log "[WARN] 外推共享存储失败（本地备份仍在 $DEST）"
  fi
else
  log "[WARN] 共享存储未挂载，跳过外推（本地备份：$DEST）"
fi

# ---------- 4) 清理过期 ----------
find "$BACKUP_DIR" -maxdepth 1 -type d -name '20*' -mtime +"$BACKUP_KEEP_DAYS" -exec rm -rf {} + 2>/dev/null
[ -d "$NFS_BACKUP_DIR" ] && find "$NFS_BACKUP_DIR" -maxdepth 1 -type d -name '20*' -mtime +"$BACKUP_KEEP_DAYS" -exec rm -rf {} + 2>/dev/null
log "已清理 ${BACKUP_KEEP_DAYS} 天前的备份（本地 + 共享存储）"
log "本次备份占用：$(du -sm "$DEST" | cut -f1) MB；目录 $DEST"
log "===== 备份结束（$([ "$FAIL" = 0 ] && echo 成功 || echo 有失败) ）====="

# 失败即留痕（供告警/排查）
if [ "$FAIL" != "0" ]; then
  echo "[$(date '+%F %T')] 备份失败，详见 $LOG" >> "$BASE/logs/ALERT-$(date '+%Y%m%d').txt"
fi
exit "$FAIL"
