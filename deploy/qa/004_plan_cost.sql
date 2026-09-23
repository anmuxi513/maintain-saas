-- ============================================================================================
-- 卡塔尔养护决策大屏 · 阶段 4：方案资源投入（工具 / 器械 / 材料 / 人力）
-- 目标租户：qa-demo
-- 幂等：create table / add column if not exists
--
-- 需求依据（卡塔尔Demo设计.md 第 127 行）：
--   「点击具体养护方案需要列出养护所需工具，器械，材料，人力投入」
--
-- 口径（关键）：
--   **方案单位造价由资源投入反算**：unit_cost = Σ(qty_per_unit × unit_rate)
--   因此本表与 qa_treatment_catalog.unit_cost 必然严格相等，可逐方案复算校验。
--   注意：卡塔尔人工与机械费率显著高于国内（外籍劳工 + 进口机械），费率按海湾地区
--   养护工程常规区间取值，data_source='derived'。
-- ============================================================================================

create table if not exists public.qa_plan_resource (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    plan_code           text        not null,             -- 关联 qa_treatment_catalog.plan_code
    plan_type           text        not null,             -- economic|performance|longterm
    disease_code        text        not null,
    plan_unit           text        not null,             -- 方案计量单位（m2|m|pcs）
    resource_type       text        not null,             -- material|machine|labor|tool
    resource_name       text        not null,
    spec                text,
    unit                text        not null,             -- kg|t|m|m2|m3|台班|工日|套|片|把|台
    unit_rate           numeric(12,2) not null,           -- 资源单价（QAR）
    qty_per_unit        numeric(14,4) not null,           -- 每 1 个方案单位的用量
    amount_per_unit     numeric(16,4) not null,           -- 每 1 个方案单位的金额（保留 4 位，避免折算放大误差）
    sort_order          integer     not null default 0,
    remark              text,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, plan_code, resource_type, resource_name)
);
create index if not exists qa_pr_plan_idx on public.qa_plan_resource (tenant_code, plan_code, resource_type);
create index if not exists qa_pr_type_idx on public.qa_plan_resource (tenant_code, resource_type);
alter table public.qa_plan_resource alter column amount_per_unit type numeric(16,4);

-- --------------------------------------------------------------------------------------------
-- 方案造价分类汇总（材料费 / 机械费 / 人工费 / 工具费），供"方案详情"直接读取
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_plan_cost (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    plan_code           text        not null,
    plan_type           text        not null,
    disease_code        text        not null,
    plan_unit           text        not null,
    unit_cost           numeric(14,2) not null,           -- 必须等于 qa_treatment_catalog.unit_cost
    material_cost       numeric(14,2) not null default 0,
    machine_cost        numeric(14,2) not null default 0,
    labor_cost          numeric(14,2) not null default 0,
    tool_cost           numeric(14,2) not null default 0,
    material_share      numeric(6,4),
    machine_share       numeric(6,4),
    labor_share         numeric(6,4),
    tool_share          numeric(6,4),
    resource_count      integer     not null default 0,
    durability_years    numeric(4,1) not null,
    pci_gain            numeric(4,1) not null,
    decay_per_year      numeric(4,2) not null,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, plan_code)
);

-- --------------------------------------------------------------------------------------------
-- 工单级资源投入（按工单实际工程量折算，供"养护方案详情"展开）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_order_resource (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    order_no            text        not null,
    plan_code           text        not null,
    resource_type       text        not null,
    resource_name       text        not null,
    unit                text        not null,
    unit_rate           numeric(12,2) not null,
    quantity            numeric(16,6) not null,           -- = qty_per_unit × 工单工程量
    amount              numeric(16,2) not null,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, order_no, resource_type, resource_name)
);
create index if not exists qa_or_order_idx on public.qa_order_resource (tenant_code, order_no);
create index if not exists qa_or_type_idx  on public.qa_order_resource (tenant_code, resource_type);
alter table public.qa_order_resource alter column quantity type numeric(16,6);
