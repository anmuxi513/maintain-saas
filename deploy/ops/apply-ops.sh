#!/bin/bash
# 一键安装运维层（在服务器上执行一次）：
#   1) 生成 ~/maintain/ops/config.sh（当前 tag / 参数）
#   2) 安装 3 条定时任务（每日备份、15 分钟体检、每周对账）
#   3) 立即跑一次体检 + 一次备份（验证链路真能用）
# 用法：bash ~/maintain/ops/apply-ops.sh
set -u
OPS="$(cd "$(dirname "$0")" && pwd)"
BASE="$(dirname "$OPS")"
LOG="$BASE/logs/apply-ops.log"
mkdir -p "$BASE/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "===== 安装运维层 ====="

# ---------- 1) config.sh ----------
if [ ! -f "$OPS/config.sh" ]; then
  [ -f "$OPS/config.sh.template" ] && cp "$OPS/config.sh.template" "$OPS/config.sh" || log "[WARN] 缺 config.sh.template"
  log "已生成 $OPS/config.sh"
else
  log "config.sh 已存在（保留现值）"
fi
chmod +x "$OPS"/*.sh 2>/dev/null

# ---------- 2) crontab（只动我方三行，保留对方任务）----------
TMP=$(mktemp)
crontab -l 2>/dev/null | grep -v 'maintain/ops/' > "$TMP" || true
cat >> "$TMP" <<EOF
0 2 * * *    $OPS/backup.sh      >> $BASE/logs/cron.log 2>&1
*/15 * * * * $OPS/health.sh      >> $BASE/logs/cron.log 2>&1
0 3 * * 1    $OPS/verify-data.sh >> $BASE/logs/cron.log 2>&1
EOF
crontab "$TMP" && rm -f "$TMP"
log "crontab 已安装（备份 02:00 / 体检每 15 分钟 / 对账每周一 03:00）："
crontab -l 2>/dev/null | grep 'maintain/ops/' | sed 's/^/    /' | tee -a "$LOG"

# ---------- 3) 首跑：体检 + 备份（验证链路）----------
log "----- 立即执行一次体检 -----"
bash "$OPS/health.sh" 2>&1 | tail -20 | tee -a "$LOG"
log "----- 立即执行一次备份 -----"
bash "$OPS/backup.sh" 2>&1 | tail -12 | tee -a "$LOG"

log "===== 运维层安装完成 ====="
