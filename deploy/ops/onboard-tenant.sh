#!/bin/bash
# 批量开通租户（在服务器上执行）：注册 → 台账同步（直读本机 BVR）→ 类型映射 → 气象/节假日基础数据
# 用法：
#   bash ~/maintain/ops/onboard-tenant.sh hneg                    # 单个
#   bash ~/maintain/ops/onboard-tenant.sh blcd szcar dcsws hbjtSaas crswi sz-saas
# 说明：台账同步是"读本机 bvr 库 + 写我方 maintain 库"，不跨网、不调模型，速度很快（hneg 8 万行约 13 秒）
set -u
BASE="$HOME/maintain"
LOG="$BASE/logs/onboard.log"
mkdir -p "$BASE/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

[ $# -gt 0 ] || { echo "用法: $0 <租户编码> [更多租户…]"; exit 2; }

NAME_MAP_hneg="湖南高速"; NAME_MAP_blcd="长大养护公司"; NAME_MAP_szcar="跑车专用租户"
NAME_MAP_dcsws="广州市公路事务中心"; NAME_MAP_hbjtSaas="湖北交投道路巡查"
NAME_MAP_crswi="中铁西南院"; NAME_MAP_sz_saas="深圳测试SAAS"

for t in "$@"; do
  log "===== 开通租户 $t ====="

  # 1) 注册（已存在则忽略）
  cur=$(curl -s -m 20 "http://127.0.0.1:8000/api/v1/auth/tenants" | grep -c "\"code\":\"$t\"" || true)
  if [ "${cur:-0}" -gt 0 ]; then
    log "  租户已存在，跳过注册"
  else
    nm=$(eval echo "\${NAME_MAP_$(echo "$t" | tr -d '-')-}")
    [ -n "${nm:-}" ] || nm="$t"
    curl -s -m 30 -X POST http://127.0.0.1:8000/api/v1/auth/register \
      -H 'Content-Type: application/json' -d "{\"name\":\"$nm\",\"code\":\"$t\"}" | head -c 120
    echo | tee -a "$LOG"
  fi

  # 2) 台账同步（直读本机 BVR）
  docker exec -w /opt/maintain/maintain-saas maintain-backend python scripts/sync_patrol_data.py --tenant "$t" 2>&1 | tail -1 | tee -a "$LOG"

  # 3) 类型映射（覆盖率与"未映射"清单）
  docker exec -w /opt/maintain/maintain-saas maintain-backend python -c "from app.services import patrol_store as ps; print('  字典映射:', ps.sync_type_dictionary('$t'))" 2>&1 | tail -1 | tee -a "$LOG"
  docker exec -w /opt/maintain/maintain-saas maintain-backend python -c "from app.services import patrol_store as ps; print('  AI 映射:', ps.sync_ai_mapping('$t'))" 2>&1 | tail -1 | tee -a "$LOG"
  docker exec -w /opt/maintain/maintain-saas maintain-backend python -c "from app.services import patrol_store as ps; print('  覆盖率:', ps.type_map_coverage('$t'))" 2>&1 | tail -1 | tee -a "$LOG"

  # 4) 气象/节假日基础数据（成因分析用）
  docker exec -w /opt/maintain/maintain-saas maintain-backend python scripts/build_cause_base.py --tenant "$t" --years 10 2>&1 | tail -1 | tee -a "$LOG"

  log "  完成 $t"
done

log "===== 批量开通结束 ====="
curl -s -m 20 http://127.0.0.1:8000/api/v1/auth/tenants | head -c 400 | tee -a "$LOG"; echo
