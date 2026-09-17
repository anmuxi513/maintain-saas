#!/bin/bash
# 批量为租户重建"案例向量"（问答的租户案例通道）
# 用法：bash rebuild-cases.sh [每个租户上限条数] [租户1 租户2 ...]
#   bash rebuild-cases.sh                       # 默认 150 条/租户，全部已开通租户
#   bash rebuild-cases.sh 300 hneg blcd         # 指定条数与租户
# 说明：需要调用 bge-m3 做向量化（CPU），建议低峰执行；跑完自动核对集合点数
set -u
LIMIT="${1:-150}"; shift || true
if [ $# -gt 0 ]; then TENANTS=("$@"); else TENANTS=(hneg blcd szcar dcsws hbjtSaas crswi sz-saas); fi

BASE="$HOME/maintain"
LOG="$BASE/logs/rebuild-cases.log"
mkdir -p "$BASE/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "===== 案例向量重建开始（limit=$LIMIT，租户 ${TENANTS[*]}）====="
for t in "${TENANTS[@]}"; do
  log "--- 重建 $t ---"
  curl -s -m 1800 -X POST http://127.0.0.1:8000/api/v1/patrol/cases/rebuild \
    -H 'Content-Type: application/json' \
    -d "{\"tenant_code\":\"$t\",\"dedup\":true,\"with_rule_cases\":true,\"only_maintained\":false,\"limit\":$LIMIT}" \
    2>&1 | tail -c 300 | tee -a "$LOG"
  echo | tee -a "$LOG"
  n=$(curl -s -m 10 "http://127.0.0.1:6333/collections/collection_tenant_$t" | grep -o '"points_count":[0-9]*' | head -1 | cut -d: -f2)
  log "  collection_tenant_$t 点数：${n:-0}"
done
log "===== 案例向量重建结束 ====="
