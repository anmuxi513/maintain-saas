-- 本文件由 local/脚本/tools/gen_deploy_creds.py 生成（脱敏模板，口令为占位符）
-- 实际执行用 local/secrets/init_maintain_db.sql（未入库）

-- =============================================================
-- 养护管理 SaaS · 目标服务器 121.5.114.184 建库与授权（幂等、只新增）
-- 执行：psql -h 127.0.0.1 -p 5432 -U postgres -f init_maintain_db.sql
-- 安全：本文件只含 CREATE ROLE / CREATE DATABASE / GRANT，
--       不含任何 DROP / ALTER / TRUNCATE / DELETE，不触碰对方任何业务表数据。
-- =============================================================

-- ① 我方业务库（应用启动会自动建表，故账号需 CREATE 权限 → 设为 OWNER）
CREATE ROLE maintain LOGIN PASSWORD '<强密码>';
CREATE DATABASE maintain OWNER maintain;

-- 兜底：确保应用能在该库建表（PG 15+ 默认收紧 public schema 的 CREATE 权限；PG 13 上重复授权无副作用）
\connect maintain
GRANT CREATE, USAGE ON SCHEMA public TO maintain;

-- ② BVR 只读角色（只给巡查同步用到的 7 张表）
CREATE ROLE maintain_ro LOGIN PASSWORD '<强密码>';
GRANT CONNECT ON DATABASE bvr TO maintain_ro;
\connect bvr
GRANT USAGE ON SCHEMA public TO maintain_ro;
GRANT SELECT ON
        public.bvr_t_risk,
        public.bvr_t_risk_pothole_daily,
        public.bvr_t_risk_class_count,
        public.bvr_t_check_task,
        public.bvr_t_risk_class_children,
        public.bvr_t_risk_class_badmin,
        public.bvr_t_risk_class_dadmin
    TO maintain_ro;

-- ③ bvr_ai 回写权限（schema 与 3 张表已存在，只加权限）
GRANT CONNECT ON DATABASE bvr TO maintain;
GRANT USAGE ON SCHEMA bvr_ai TO maintain;
-- 注意：必须给 DELETE —— sync 的 --rollback 与 --write-test 的清理步骤都要物理删除自己的镜像行；
--       只给 a/r/w 时表现是 "permission denied for table bvr_t_price_list"（2026-09-17 实测踩过）
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA bvr_ai TO maintain;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA bvr_ai TO maintain;

-- ④ 只读角色也要能读我方镜像区（供 sync_price_to_bvr.py --verify 对账）
GRANT USAGE ON SCHEMA bvr_ai TO maintain_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA bvr_ai TO maintain_ro;
