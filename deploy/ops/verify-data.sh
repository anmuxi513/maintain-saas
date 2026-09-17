#!/bin/bash
# 数据对账：我方台账 vs BVR 源（只读）——租户列表从接口动态取，无需手工维护
# 周任务：每周一 03:00
set -u
source "$(dirname "$0")/config.sh"

LOG="$BASE/logs/verify-data.log"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
FAIL=0

log "===== 数据对账开始 ====="

TENANTS=$(curl -s -m 20 http://127.0.0.1:8000/api/v1/auth/tenants | grep -o '"code":"[^"]*"' | cut -d'"' -f4)
[ -n "$TENANTS" ] || { log "[FAIL] 取租户列表失败"; exit 1; }

for org in $TENANTS; do
  src=$(docker exec maintain-backend /opt/py312/bin/python -c "
import sys; sys.path.insert(0,'/opt/maintain/maintain-saas')
from app.services import bvr
print(bvr.query('select count(*) as n from public.bvr_t_risk where org_code = %s', ('$org',))[0]['n'])
" 2>/dev/null)
  ours=$(docker exec maintain-backend /opt/py312/bin/python -c "
import sys; sys.path.insert(0,'/opt/maintain/maintain-saas')
from app import db
c = db.get_conn(); cur = db.dict_cursor(c)
cur.execute('select count(*) as n from patrol_risk_point where tenant_code = %s', ('$org',))
print(cur.fetchone()['n'])
" 2>/dev/null)

  if [ -z "${src:-}" ] || [ -z "${ours:-}" ]; then
    log "[FAIL] $org：取数失败（src=${src:-空} ours=${ours:-空}）"; FAIL=1
  elif [ "$ours" -gt "$src" ]; then
    log "[FAIL] $org：我方 $ours > BVR 源 $src（异常）"; FAIL=1
  else
    log "[OK]   $org：我方 $ours / BVR 源 $src（滞后 $((src - ours)) 条，属快照正常）"
  fi
done

tbl=$(docker exec maintain-backend /opt/py312/bin/python -c "
import sys; sys.path.insert(0,'/opt/maintain/maintain-saas')
from app import db
c = db.get_conn(); cur = db.dict_cursor(c)
cur.execute(\"select count(*) as n from pg_tables where schemaname='public'\")
print(cur.fetchone()['n'])
" 2>/dev/null)
[ "${tbl:-0}" -ge 10 ] && log "[OK]   我方库表数 ${tbl}" || { log "[FAIL] 表数异常：${tbl:-取不到}"; FAIL=1; }

[ "$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$QDRANT_URL/collections")" = "200" ] \
  && log "[OK]   Qdrant 可读" || { log "[FAIL] Qdrant 不可读"; FAIL=1; }

log "===== 对账结束：$([ "$FAIL" = 0 ] && echo 全部通过 || echo 存在异常) ====="
exit "$FAIL"
