#!/bin/bash
# 体检：容器状态 / 后端健康 / 端口 / 磁盘 / Qdrant 集合点数 / 数据库连通 / BVR 只读授权
# 输出：终端摘要 + 追加写 $BASE/logs/health.log；有异常时 exit 1
set -u
source "$(dirname "$0")/config.sh"

LOG="$BASE/logs/health.log"
mkdir -p "$BASE/logs"
FAIL=0

say() { echo "$*" | tee -a "$LOG" >/dev/null; echo "$*"; }
line() { echo "[$(date '+%F %T')] $*" >> "$LOG"; }
chk() { if [ "$1" = "1" ]; then echo "  [OK]   $2"; line "OK   $2"; else echo "  [FAIL] $2"; line "FAIL $2"; FAIL=1; fi; }

echo "===== 养护管理 SaaS 体检 $(date '+%F %T') ====="
line "===== health ====="

echo "① 容器"
for c in maintain-qdrant maintain-ollama maintain-backend maintain-web; do
  st=$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)
  [ "$st" = "true" ] && chk 1 "$c 运行中" || chk 0 "$c 未运行（用 ops/start-all.sh 拉起）"
done

echo "② 后端健康"
code=$(curl -s -o /tmp/_h.json -m 10 -w '%{http_code}' "http://127.0.0.1:${HOST_PORT_API}/health" 2>/dev/null)
[ "$code" = "200" ] && chk 1 "GET /health → 200 $(cat /tmp/_h.json)" || chk 0 "GET /health → ${code:-无响应}"

echo "③ 前端与反代"
[ "$(curl -s -o /dev/null -m 10 -w '%{http_code}' "http://127.0.0.1:${HOST_PORT_WEB}/")" = "200" ] \
  && chk 1 "前端首页 200" || chk 0 "前端首页非 200"
[ "$(curl -s -o /dev/null -m 15 -w '%{http_code}' "http://127.0.0.1:${HOST_PORT_WEB}/api/v1/auth/tenants")" = "200" ] \
  && chk 1 "经 nginx 的 /api 反代可用" || chk 0 "经 nginx 的 /api 反代异常"

echo "④ 向量库与模型"
[ "$(curl -s -o /dev/null -m 10 -w '%{http_code}' "${QDRANT_URL}/collections")" = "200" ] \
  && chk 1 "Qdrant 可访问" || chk 0 "Qdrant 不可访问"
for spec in "${BASELINE_COLLECTIONS[@]}"; do
  name=${spec%%:*}; want=${spec##*:}
  got=$(curl -s -m 10 "${QDRANT_URL}/collections/${name}" | grep -o '"points_count":[0-9]*' | head -1 | cut -d: -f2)
  [ -n "$got" ] && [ "$got" -ge "$want" ] \
    && chk 1 "集合 ${name} 点数 ${got}（基线 ${want}）" \
    || chk 0 "集合 ${name} 点数 ${got:-取不到}（基线 ${want}）"
done
[ "$(curl -s -o /dev/null -m 10 -w '%{http_code}' "${OLLAMA_URL}/api/tags")" = "200" ] \
  && chk 1 "Ollama 可访问" || chk 0 "Ollama 不可访问"

echo "⑤ 磁盘与内存"
avail=$(df -BG --output=avail / | tail -1 | tr -dc '0-9')
[ "${avail:-0}" -ge "$DISK_ALERT_GB" ] && chk 1 "磁盘可用 ${avail}G（阈值 ${DISK_ALERT_GB}G）" \
  || chk 0 "磁盘可用仅 ${avail}G，低于阈值 ${DISK_ALERT_GB}G"
mem=$(free -m | awk '/Mem:/{print $7}')
chk 1 "内存可用 ${mem}MB"

echo "⑥ 数据库与 BVR 授权（经后端容器内的代码检查）"
docker exec maintain-backend /opt/py312/bin/python - <<'PY' 2>/dev/null | tee -a "$LOG"
import sys
sys.path.insert(0, "/opt/maintain/maintain-saas")
try:
    from app import db
    from app.services import bvr
    conn = db.get_conn(); cur = db.dict_cursor(conn)
    cur.execute("select count(*) as n from tenants"); t = cur.fetchone()["n"]
    cur.execute("select count(*) as n from price_items"); p = cur.fetchone()["n"]
    print(f"  [OK]   业务库连通：tenants={t} price_items={p}")
    conn.close()
    if bvr.enabled():
        rows = bvr.query("select count(*) as n from public.bvr_t_risk where org_code = %s", ("hneg",))
        print(f"  [OK]   BVR 只读授权可用：hneg 风险点 {rows[0]['n']}")
    else:
        print("  [FAIL] BVR 未接入（BVR_DB_URL 为空或不可用）")
except Exception as exc:
    print(f"  [FAIL] 数据库/BVR 检查异常：{type(exc).__name__}: {exc}")
PY

echo "⑦ 与 BVR 共机隔离检查（只读）"
docker ps -q | wc -l | xargs -I{} echo "  当前容器总数（含我方 4 个）：{}"
docker ps --format '{{.Names}}' | grep -c '^bvr-\|^nginx$\|^postgres$\|^mysql$\|^rd$' \
  | xargs -I{} echo "  BVR 侧容器仍为：{} 个"

echo
if [ "$FAIL" = "0" ]; then
  echo "结论：全部检查通过 ✅"
  line "===== 全部通过 ====="
  # 若当天有未处理的告警，追加"已恢复"标记（不删，保留痕迹）
  ALERT="$BASE/logs/ALERT-$(date '+%Y%m%d').txt"
  [ -f "$ALERT" ] && grep -q '\[RESOLVED\]' "$ALERT" 2>/dev/null || \
    { [ -f "$ALERT" ] && echo "[$(date '+%F %T')] [RESOLVED] 本次体检已恢复正常" >> "$ALERT"; }
  exit 0
fi

echo "结论：存在异常，见上方 [FAIL]（详见 $LOG）"
line "===== 存在异常 ====="

# ---------- 告警留痕 ----------
ALERT="$BASE/logs/ALERT-$(date '+%Y%m%d').txt"
{
  echo "[$(date '+%F %T')] 体检失败项："
  grep '\[FAIL\]' "$LOG" 2>/dev/null | tail -12 | sed 's/^/    /'
} >> "$ALERT"
echo "[$(date '+%F %T')] 已写告警文件 $ALERT"

# 可选 Webhook（在 config.sh 里设 ALERT_WEBHOOK 即启用，不设则只留文件）
if [ -n "${ALERT_WEBHOOK:-}" ]; then
  curl -s -m 10 -X POST -H 'Content-Type: application/json' \
    -d "{\"text\":\"[养护管理 SaaS] 体检失败 $(date '+%F %T')，详见服务器 $ALERT\"}" \
    "$ALERT_WEBHOOK" >/dev/null 2>&1 && echo "[$(date '+%F %T')] 已推送 Webhook" || echo "[WARN] Webhook 推送失败"
fi
exit 1
