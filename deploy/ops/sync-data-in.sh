#!/bin/bash
# ============================================================
# 把本地数据包同步到测试环境(UAT) —— 让 UAT 数据与本地数据一致
#
# 用法：
#   bash ~/maintain/ops/sync-data-in.sh ~/maintain/datapack/<tag> [选项]
# 选项：
#   --with-qdrant     同时恢复 Qdrant 集合快照（默认不恢复，只同步 PG）
#   --prune-qdrant    删除 UAT 上"本地没有"的多余集合（真正做到完全一致）
#   --no-backup       跳过导入前备份（不推荐）
#
# 设计（每条都是踩过的坑）：
#  1) 导入前**必须先备份**（可回滚）；备份走 postgres 容器内 pg_dump -Fc，不经过 PowerShell 管道。
#  2) PG 用 data-only SQL：先 TRUNCATE 全表（RESTART IDENTITY CASCADE）再单事务导入（-1 + ON_ERROR_STOP=1）。
#     —— 半途失败会整体回滚，不会留半截脏数据。
#  3) Qdrant 快照恢复用 priority=snapshot 覆盖；集合不存在则按 1024/Cosine 先建。
#  4) 只碰我方 maintain 库与我方集合，绝不触碰 bvr / sics / wlmq。
# ============================================================
set -u
source "$(dirname "$0")/config.sh"

PACK="${1:-}"
shift || true
WITH_QDRANT=0
PRUNE_QDRANT=0
DO_BACKUP=1
for a in "$@"; do
  case "$a" in
    --with-qdrant) WITH_QDRANT=1 ;;
    --prune-qdrant) PRUNE_QDRANT=1 ;;
    --no-backup) DO_BACKUP=0 ;;
  esac
done

STAMP=$(date '+%Y%m%d-%H%M%S')
LOG="$BASE/logs/sync-data-$STAMP.log"
mkdir -p "$BASE/logs"
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

[ -n "$PACK" ] || { echo "用法: $0 <datapack目录> [--with-qdrant] [--prune-qdrant] [--no-backup]"; exit 2; }
[ -d "$PACK" ] || { echo "[FAIL] 数据包目录不存在: $PACK"; exit 2; }

PG_SQL="$PACK/pg/maintain-data.sql"
QD_DIR="$PACK/qdrant"
MANIFEST="$PACK/manifest.json"

log "===== 数据同步开始（包：$PACK）====="
log "选项：with_qdrant=$WITH_QDRANT prune_qdrant=$PRUNE_QDRANT backup=$DO_BACKUP"

# ---------- 0) 前置检查 ----------
if [ ! -f "$PG_SQL" ]; then
  log "[FAIL] 缺少 PG 数据文件：$PG_SQL"; exit 1
fi
pg_mb=$(( $(stat -c %s "$PG_SQL") / 1024 / 1024 ))
avail_gb=$(df -BG --output=avail "$BASE" | tail -1 | tr -dc '0-9')
log "PG 数据 ${pg_mb}MB；$BASE 可用 ${avail_gb}G"
[ "$avail_gb" -lt 5 ] && { log "[FAIL] 磁盘不足 5G，放弃"; exit 1; }

# 容器必须在位
if ! docker ps --format '{{.Names}}' | grep -qx maintain-backend; then
  log "[WARN] maintain-backend 不在运行 —— 建议先 apply-release 应用代码（表结构由启动自动建）"
fi

# ---------- 1) 导入前备份（可回滚）----------
PRE_DIR="$BASE/backup/pre-sync-$STAMP"
if [ "$DO_BACKUP" = 1 ]; then
  mkdir -p "$PRE_DIR"
  log "[1/4] 备份现有 maintain 库 → $PRE_DIR"
  if docker exec postgres bash -c "pg_dump -h 127.0.0.1 -p 5432 -U postgres -Fc -d maintain -f /tmp/pre-sync.dump" 2>>"$LOG"; then
    docker exec postgres bash -c "cat /tmp/pre-sync.dump" > "$PRE_DIR/maintain.dump" 2>>"$LOG"
    docker exec postgres rm -f /tmp/pre-sync.dump
    ( cd "$PRE_DIR" && sha256sum maintain.dump > maintain.dump.sha256 )
    log "      已备份 $(du -m "$PRE_DIR/maintain.dump" | cut -f1)MB（sha $(cut -c1-16 "$PRE_DIR/maintain.dump.sha256")）"
  else
    log "[FAIL] 备份失败 —— 为安全起见中止同步"; exit 1
  fi
else
  log "[1/4] 跳过备份（--no-backup）"
fi

# ---------- 2) Qdrant 快照恢复（可选）----------
if [ "$WITH_QDRANT" = 1 ]; then
  log "[2/4] 恢复 Qdrant 集合快照"
  if [ ! -d "$QD_DIR" ]; then
    log "      [WARN] 无 $QD_DIR 目录，跳过"
  else
    local_snaps=$(ls "$QD_DIR"/*.snapshot 2>/dev/null | wc -l)
    log "      待恢复快照 $local_snaps 份"
    for snap in "$QD_DIR"/*.snapshot; do
      [ -f "$snap" ] || continue
      name=$(basename "$snap" .snapshot)
      if ! curl -s -m 10 "$QDRANT_URL/collections/$name" | grep -q '"status":"ok"'; then
        curl -s -m 30 -X PUT "$QDRANT_URL/collections/$name" \
          -H 'Content-Type: application/json' \
          -d '{"vectors":{"size":1024,"distance":"Cosine"}}' >/dev/null
        log "      已创建集合 $name"
      fi
      code=$(curl -s -m 900 -o /tmp/qd_upload.json -w '%{http_code}' \
        -X POST "$QDRANT_URL/collections/$name/snapshots/upload?priority=snapshot" \
        -F "snapshot=@$snap")
      pts=$(curl -s -m 15 "$QDRANT_URL/collections/$name" | grep -o '"points_count":[0-9]*' | head -1 | cut -d: -f2)
      log "      $name → HTTP $code，点数 ${pts:-?}"
    done

    if [ "$PRUNE_QDRANT" = 1 ]; then
      # 删除 UAT 有、本地包内没有的集合（达到完全一致）
      keep=$(ls "$QD_DIR"/*.snapshot 2>/dev/null | xargs -n1 basename 2>/dev/null | sed 's/\.snapshot$//')
      for c in $(curl -s -m 15 "$QDRANT_URL/collections" | grep -o '"name":"[^"]*"' | cut -d'"' -f4); do
        if ! echo "$keep" | grep -qx "$c"; then
          curl -s -m 60 -X DELETE "$QDRANT_URL/collections/$c" >/dev/null && log "      已删除多余集合 $c"
        fi
      done
    fi
  fi
else
  log "[2/4] 跳过 Qdrant（未指定 --with-qdrant）"
fi

# ---------- 3) PG 数据同步：补列 → truncate → 单事务导入 ----------
log "[3/4] 同步 PG 数据（补列 → truncate → 单事务导入）"

# 3.0) 补列：目标库表由代码 CREATE TABLE IF NOT EXISTS 建，**已存在的表不会自动加新列**，
#      直接导 data-only 会报 `column "xxx" does not exist`。
#      数据包里的 fix_columns.sql 由本地 compare_columns.py 生成（幂等 ADD COLUMN IF NOT EXISTS）。
FIX_SQL="$PACK/fix_columns.sql"
if [ -f "$FIX_SQL" ]; then
  docker cp "$FIX_SQL" postgres:/tmp/fix_columns.sql >/dev/null 2>&1
  n=$(grep -c '^ALTER TABLE' "$FIX_SQL" 2>/dev/null || echo 0)
  if docker exec postgres bash -c "psql -h 127.0.0.1 -U postgres -d maintain -v ON_ERROR_STOP=1 -f /tmp/fix_columns.sql" >>"$LOG" 2>&1; then
    log "      已补齐缺失列（$n 条 ALTER）"
  else
    log "[FAIL] 补列失败（详见 $LOG）"; exit 1
  fi
else
  log "      [WARN] 数据包无 fix_columns.sql —— 若导入报缺列，请先在本地跑 compare_columns.py 生成"
fi

docker cp "$PG_SQL" postgres:/tmp/maintain-data.sql >/dev/null 2>&1 || {
  log "[FAIL] docker cp 数据文件失败"; exit 1; }

# TRUNCATE 用 heredoc 落成 SQL 文件再执行：
# 绝不能用 `psql -c "DO \$\$ ... \$\$"` —— 多层 shell（本地 bash → docker exec → 容器 bash）
# 会把 $$ 当 PID 展开，实测报 `syntax error at or near "49188"`。
docker exec -i postgres bash -c "cat > /tmp/truncate.sql" <<'SQLEOF'
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP
    EXECUTE 'TRUNCATE TABLE public.' || quote_ident(r.tablename) || ' RESTART IDENTITY CASCADE';
  END LOOP;
END $$;
SQLEOF

if ! docker exec postgres bash -c "psql -h 127.0.0.1 -U postgres -d maintain -v ON_ERROR_STOP=1 -f /tmp/truncate.sql" >>"$LOG" 2>&1; then
  log "[FAIL] TRUNCATE 失败（详见 $LOG）—— 已备份在 $PRE_DIR，可回滚"; exit 1
fi
log "      已清空我方全部表"

if ! docker exec postgres bash -c "psql -h 127.0.0.1 -U postgres -d maintain -1 -v ON_ERROR_STOP=1 -f /tmp/maintain-data.sql" >>"$LOG" 2>&1; then
  log "[FAIL] 导入失败（单事务已回滚，数据仍为空表状态）"
  log "       回滚命令：docker exec postgres bash -c 'pg_restore -h 127.0.0.1 -U postgres -d maintain --clean --if-exists /tmp/pre-sync.dump'"
  exit 1
fi
docker exec postgres rm -f /tmp/maintain-data.sql >/dev/null 2>&1
log "      导入完成"

# ---------- 3.5) 修表/序列 owner ----------
# 用 postgres 超管执行建表/导入后，owner 可能是 postgres，而应用与巡检都用 maintain 连接
# → 会报 `permission denied for table xxx`（实测踩过）。统一改为 maintain。
docker exec -i postgres bash -c "cat > /tmp/fix_owner.sql" <<'SQLEOF'
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP
    EXECUTE 'ALTER TABLE public.' || quote_ident(r.tablename) || ' OWNER TO maintain';
  END LOOP;
  FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname='public' LOOP
    EXECUTE 'ALTER SEQUENCE public.' || quote_ident(r.sequencename) || ' OWNER TO maintain';
  END LOOP;
END $$;
SQLEOF
if docker exec postgres bash -c "psql -h 127.0.0.1 -U postgres -d maintain -v ON_ERROR_STOP=1 -f /tmp/fix_owner.sql" >>"$LOG" 2>&1; then
  owners=$(docker exec postgres bash -c "psql -h 127.0.0.1 -U postgres -d maintain -tAc \"select string_agg(distinct tableowner,',') from pg_tables where schemaname='public'\"" 2>/dev/null | tr -d '[:space:]')
  log "      表 owner 已统一为：$owners"
else
  log "[WARN] owner 修复失败（应用可能报 permission denied，详见 $LOG）"
fi
docker exec postgres rm -f /tmp/fix_owner.sql >/dev/null 2>&1

# ---------- 4) 校验 ----------
log "[4/4] 校验"
sql="select relname, n_live_tup from pg_stat_user_tables where schemaname='public' order by relname"
docker exec postgres bash -c "psql -h 127.0.0.1 -U postgres -d maintain -tAc \"$sql\"" 2>/dev/null | while IFS='|' read -r t n; do
  [ -n "$t" ] && log "      $t = $n"
done
log "Qdrant 集合点数："
for c in $(curl -s -m 15 "$QDRANT_URL/collections" | grep -o '"name":"[^"]*"' | cut -d'"' -f4); do
  n=$(curl -s -m 10 "$QDRANT_URL/collections/$c" | grep -o '"points_count":[0-9]*' | head -1 | cut -d: -f2)
  log "      $c = ${n:-?}"
done
log "后端健康：$(curl -s -m 20 http://127.0.0.1:$HOST_PORT_API/health)"
log "===== 数据同步完成（日志：$LOG，回滚备份：$PRE_DIR）====="
