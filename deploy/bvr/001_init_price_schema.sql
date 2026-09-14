-- =============================================================
-- 细目清单 → 外部 BVR 库 同步结构（幂等，可重复执行）
-- 目标库：121.5.114.184:5432 / bvr（PostgreSQL 13.9）
-- 目标 schema：bvr_ai（独立 schema，与对方 public / limited_schema 完全隔离）
--
-- 命名规范：完全对齐对方库既有约定
--   表名前缀 bvr_t_ ；审计字段 crt_time / upd_time / crt_user / upd_user / delete_flag
--   业务维度 org_code ；主键 id BIGINT（应用层生成，不使用序列）
--   索引命名 idx_<业务简称>_<字段> ；主键约束 <表名>_pkey
--
-- 安全约束：本文件只在 bvr_ai schema 内创建对象，不读写对方任何业务表。
-- =============================================================

CREATE SCHEMA IF NOT EXISTS bvr_ai;

COMMENT ON SCHEMA bvr_ai IS '养护管理 AI 系统写入区（细目清单/造价），来源：maintain-saas 细目清单模块；只由 AI 系统写入';

-- -------------------------------------------------------------
-- 1. 清单头：公共清单 + 各租户清单
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bvr_ai.bvr_t_price_list (
    id            BIGINT       NOT NULL,
    tenant_code   VARCHAR(64)  NOT NULL,
    org_code      VARCHAR(64),
    list_name     VARCHAR(128) NOT NULL,
    is_public     SMALLINT     DEFAULT 0,
    source_file   VARCHAR(255),
    version       VARCHAR(32),
    item_count    INTEGER      DEFAULT 0,
    priced_count  INTEGER      DEFAULT 0,
    sync_batch_no VARCHAR(32),
    crt_time      TIMESTAMP    DEFAULT now(),
    upd_time      TIMESTAMP    DEFAULT now(),
    crt_user      VARCHAR(64),
    upd_user      VARCHAR(64),
    delete_flag   SMALLINT     DEFAULT 0,
    CONSTRAINT bvr_t_price_list_pkey PRIMARY KEY (id),
    CONSTRAINT bvr_t_price_list_uk_tenant UNIQUE (tenant_code)
);
COMMENT ON TABLE bvr_ai.bvr_t_price_list IS '细目清单头（tenant_code=__public__ 为公共清单；org_code：公共清单=public，租户清单=租户编码）';
COMMENT ON COLUMN bvr_ai.bvr_t_price_list.id IS '沿用来源库 price_lists.id（幂等键）';
COMMENT ON COLUMN bvr_ai.bvr_t_price_list.org_code IS '机构编码：公共清单=public；租户清单=租户编码';

-- -------------------------------------------------------------
-- 2. 细目行：全部细目数据
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bvr_ai.bvr_t_price_item (
    id            BIGINT       NOT NULL,
    list_id       BIGINT       NOT NULL,
    tenant_code   VARCHAR(64)  NOT NULL,
    org_code      VARCHAR(64),
    item_no       VARCHAR(64)  NOT NULL,
    item_name     VARCHAR(255) NOT NULL,
    unit          VARCHAR(32),
    unit_std      VARCHAR(32),
    price         NUMERIC(12,2),
    chapter_no    VARCHAR(32),
    chapter_name  VARCHAR(128),
    chapter_code  VARCHAR(64),
    parent_no     VARCHAR(64),
    sort_order    INTEGER,
    sync_batch_no VARCHAR(32),
    crt_time      TIMESTAMP    DEFAULT now(),
    upd_time      TIMESTAMP    DEFAULT now(),
    crt_user      VARCHAR(64),
    upd_user      VARCHAR(64),
    delete_flag   SMALLINT     DEFAULT 0,
    CONSTRAINT bvr_t_price_item_pkey PRIMARY KEY (id),
    CONSTRAINT bvr_t_price_item_uk_list_no UNIQUE (list_id, item_no)
);
COMMENT ON TABLE bvr_ai.bvr_t_price_item IS '细目清单行（单价/单位/章节/层级），来源：maintain-saas price_items';
COMMENT ON COLUMN bvr_ai.bvr_t_price_item.price IS '标准单价（元）；NULL=未填，0=明确 0 元，两者均不参与取价';
COMMENT ON COLUMN bvr_ai.bvr_t_price_item.delete_flag IS '0=正常；1=已删除（软删，来源库删除或变更时置 1，不做物理删除）';

-- -------------------------------------------------------------
-- 3. 同步日志
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bvr_ai.bvr_t_price_sync_log (
    id          BIGSERIAL    PRIMARY KEY,
    sync_batch_no VARCHAR(32) NOT NULL,
    direction   VARCHAR(16)  DEFAULT 'push',   -- push=我方→BVR
    source_db   VARCHAR(64),
    list_count  INTEGER      DEFAULT 0,
    item_count  INTEGER      DEFAULT 0,
    soft_deleted INTEGER     DEFAULT 0,
    status      VARCHAR(16)  DEFAULT 'success', -- success / failed
    message     VARCHAR(500),
    cost_ms     INTEGER,
    crt_time    TIMESTAMP    DEFAULT now(),
    crt_user    VARCHAR(64)
);
COMMENT ON TABLE bvr_ai.bvr_t_price_sync_log IS '细目清单同步日志（每次同步一条，便于对账与按批次回滚）';

-- -------------------------------------------------------------
-- 4. 索引（命名对齐对方 idx_<业务简称>_<字段> 风格）
-- -------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_price_list_org      ON bvr_ai.bvr_t_price_list (org_code);
CREATE INDEX IF NOT EXISTS idx_price_item_tenant   ON bvr_ai.bvr_t_price_item (tenant_code);
CREATE INDEX IF NOT EXISTS idx_price_item_org_no   ON bvr_ai.bvr_t_price_item (org_code, item_no);
CREATE INDEX IF NOT EXISTS idx_price_item_name     ON bvr_ai.bvr_t_price_item (item_name);
CREATE INDEX IF NOT EXISTS idx_price_item_list     ON bvr_ai.bvr_t_price_item (list_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_price_sync_batch    ON bvr_ai.bvr_t_price_sync_log (sync_batch_no);
