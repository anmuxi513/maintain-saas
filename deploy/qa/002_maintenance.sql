-- ============================================================================================
-- 卡塔尔养护决策大屏 · 阶段 2：养护历史（病害修复 + 整体养护） + 三套路况评估
-- 目标租户：qa-demo
-- 幂等：create table / add column if not exists
--
-- 口径来源（远程 bvr 只读实测，见 local/backup/oneoff/_bvr_phase2_calibre_out.txt）：
--   bvr_t_risk_operate_flow.operate_type : 2=派发(160万) 9=处置反馈(1.8万) 14/13/5/7/4…
--   .handle_type=6 时才有 handle_result（'已撤离'/'处理完毕'/'已搬至应急车道'/'道路通行恢复正常'）
--   .handler_type ∈ {1,2,3,9}（处置单位类型）
--   bvr_t_risk.status : 1/2/4/13 为主；audit_result : 1=通过 0=待审 2=不通过
--   bvr_t_risk_segment : severity 1~5、aggregation_type 1|2、density(条/km) 均值 132、pci 均值 94.75
--   ★ bvr_t_risk_segment.repair_count 在 hneg **全为 NULL** → 修复关联不能用它，必须走 operate_flow
--   处置流转发生在病害发现后平均 0.68 天（min -16 / max 50）
--   病害组 first_time→last_time 平均持续 7.71 天（max 28.97）
-- ============================================================================================

-- --------------------------------------------------------------------------------------------
-- 1. 路况综合评估（三套打分口径并行）
--    口径① 基于病害数量；口径② 基于实测 PCI；口径③ 基于 LCMS 12 类病种综合评分
--    参考 JTG 5210 的 MQI/PQI 思路与 BVR bvr_t_risk_segment 的 severity/density/dr 字段
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_road_condition (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    segment_code        text        not null,
    road_name           text,
    stake_start         text,
    stake_end           text,
    length_m            numeric(10,2),
    -- 口径① 病害数量
    defect_count        integer     not null default 0,
    defect_density      numeric(10,4),                    -- 条/km
    defect_count_score  numeric(6,2),                     -- 0~100
    -- 口径② 实测 PCI
    pci_measured        numeric(6,2),
    pci_score           numeric(6,2),
    -- 口径③ LCMS 12 类病种（high=3 / mod=2 / low=1 加权后归一）
    lcms_weighted       numeric(12,3),
    lcms_density        numeric(10,4),                    -- 加权值/100m
    lcms_score          numeric(6,2),
    -- BVR 口径借鉴
    severity            smallint,                         -- 1~5，5 最严重
    dr                  numeric(10,6),                    -- 破损率
    main_disease        text,                             -- 主导病种（LCMS 加权最大者）
    main_disease_share  numeric(6,4),
    -- 综合
    composite_score     numeric(6,2),
    composite_grade     text,                             -- 优|良|中|次|差
    model_version       text        not null default 'qc-v1.0',
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, segment_code)
);
create index if not exists qa_road_condition_grade_idx on public.qa_road_condition (tenant_code, composite_grade);
create index if not exists qa_road_condition_road_idx  on public.qa_road_condition (tenant_code, road_name);

-- --------------------------------------------------------------------------------------------
-- 2. 养护方案目录（三型：经济型 / 性能型 / 长远型）
--    需求文档第 115~117 行要求三型；现有 plan_catalog 只有两型，这里补齐并带上修复增益参数
--    —— 阶段 4 会在 qa_plan_resource 里补「工具/器械/材料/人力」明细，金额必须与这里对得上
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_treatment_catalog (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    plan_code           text        not null,
    plan_name           text        not null,
    plan_type           text        not null,             -- economic|performance|longterm
    disease_code        text        not null,             -- allg/long/tran/mesh/ravl/rut/poth/spall/kerb/edge
    severity            text,                             -- light|medium|severe（空=不限）
    method              text,                             -- 工艺说明
    unit                text        not null default 'm2',
    unit_cost           numeric(12,2) not null,           -- QAR
    durability_years    numeric(4,1)  not null,           -- 耐久年限
    pci_gain            numeric(4,1)  not null,           -- 修复后 PCI 提升
    decay_per_year      numeric(4,2)  not null,           -- 该工艺下年衰减速率
    remark              text,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, plan_code)
);

-- --------------------------------------------------------------------------------------------
-- 3. 养护工单（病害修复 + 整体养护）
--    order_type：disease_repair 病害修复 / routine 日常养护 / preventive 预防性养护 / overlay 罩面大修
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_maintenance_order (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    order_no            text        not null,
    order_type          text        not null default 'disease_repair',
    source              text,                             -- inspection|plan|manual
    road_name           text,
    segment_code        text,
    is_branch           boolean     not null default false,
    chainage_start_m    numeric(12,2),
    chainage_end_m      numeric(12,2),
    stake_start         text,
    stake_end           text,
    length_m            numeric(10,2),
    defect_count        integer     not null default 0,
    main_disease        text,
    plan_code           text,
    plan_name           text,
    plan_type           text,
    quantity            numeric(14,3),
    unit                text,
    amount              numeric(14,2),
    currency            text        not null default 'QAR',
    status              text        not null default 'open',   -- open|dispatched|repairing|repaired|verified|closed
    priority            smallint,
    crew                text,
    org_name            text,
    plan_date           date,
    dispatch_time       timestamptz,
    start_time          timestamptz,
    finish_time         timestamptz,
    accept_time         timestamptz,
    pci_before          numeric(6,2),
    pci_after           numeric(6,2),
    pqi_before          numeric(6,2),
    pqi_after           numeric(6,2),
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, order_no)
);
create index if not exists qa_mo_road_idx   on public.qa_maintenance_order (tenant_code, road_name, plan_date);
create index if not exists qa_mo_type_idx   on public.qa_maintenance_order (tenant_code, order_type, status);
create index if not exists qa_mo_seg_idx    on public.qa_maintenance_order (tenant_code, segment_code);

-- --------------------------------------------------------------------------------------------
-- 4. 处置流转（借 bvr_t_risk_operate_flow 口径）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_maintenance_flow (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    order_no            text        not null,
    seq                 smallint    not null,
    operate_type        smallint    not null,             -- 2=派发 9=处置反馈 13=开工 14=完工 …（BVR 口径）
    operate_name        text        not null,
    handler_type        text,                             -- 处置单位类型（BVR handler_type）
    handler_name        text,
    handle_result       text,                             -- '处理完毕' / '已撤离' / '道路通行恢复正常' …
    remark              text,
    check_id            text,
    operate_time        timestamptz not null,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, order_no, seq)
);
create index if not exists qa_mf_order_idx on public.qa_maintenance_flow (tenant_code, order_no, seq);

-- --------------------------------------------------------------------------------------------
-- 5. 修复明细（一行一病害，借 bvr_t_repair_info 口径）
--    与 patrol_risk_point 的病害一一对应；patrol_risk_point.dispose_type 同步置位，
--    从而「未修复病害」筛选可用
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_maintenance_item (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    order_no            text        not null,
    defect_risk_id      text        not null,
    defect_type         text,
    severity            text,
    segment_code        text,
    road_name           text,
    stake               text,
    plan_code           text,
    method              text,
    quantity            numeric(12,3),
    unit                text,
    unit_cost           numeric(12,2),
    amount              numeric(14,2),
    repaired_at         timestamptz,
    before_image        text,
    after_image         text,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, defect_risk_id)
);
create index if not exists qa_mi_order_idx on public.qa_maintenance_item (tenant_code, order_no);
create index if not exists qa_mi_seg_idx   on public.qa_maintenance_item (tenant_code, segment_code);

-- --------------------------------------------------------------------------------------------
-- 6. patrol_risk_point 补列：养护状态（供「优先展示未修复病害」使用）
--    repair_state: pending 未修复 / repaired 已修复 / verified 已验收
-- --------------------------------------------------------------------------------------------
alter table public.patrol_risk_point add column if not exists repair_state   text;
alter table public.patrol_risk_point add column if not exists repaired_at    timestamptz;
alter table public.patrol_risk_point add column if not exists order_no       text;
create index if not exists patrol_risk_point_repair_idx on public.patrol_risk_point (tenant_code, repair_state);
