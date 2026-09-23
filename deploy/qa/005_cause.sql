-- ============================================================================================
-- 卡塔尔养护决策大屏 · 阶段 5：成因分析 6 类数据
-- 目标租户：qa-demo
-- 幂等：create table / add column if not exists
--
-- 需求依据（卡塔尔Demo设计.md 第 95~107 行「成因分析功能」）：
--   交通流量数据 / 气候环境数据 / 材料老化数据 / 历史施工数据 / 排水条件数据 / 路基结构数据
--
-- 数据来源说明（重要，UI 不得声称实测）：
--   · 交通流量：由**真实道路等级与车道数**（Ashghal gpkg）经卡塔尔小时分布模型推出 —— 半实测
--   · 气候环境：多哈气候特征模型（夏季 35~45℃、年降水约 75 mm 集中 12~3 月、春季沙尘）
--   · 材料老化 / 历史施工 / 排水 / 路基：原始 GeoPackage **完全没有**，按物理模型生成，
--     并按该段**实测 PCI 亏损**做单调标定，使成因排序与实际路况一致
--   阶段 5 之后**新写入**的行一律 data_source='derived'
--
-- 排水口径借用远程 BVR 的渗水公式实测形态（只读抽样 98 行后拟合）：
--   渗水系数 y = 0.0242 · e^(0.1076·T)   R² = 0.9883（指数；线性 R² 仅 0.9077）
-- ============================================================================================

-- --------------------------------------------------------------------------------------------
-- 1. 气候环境（日）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_climate_daily (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    region_code         text        not null default 'qatar-doha',
    day                 date        not null,
    tmax                numeric(5,1),
    tmin                numeric(5,1),
    tavg                numeric(5,1),
    diurnal_range       numeric(5,1),
    rainfall_mm         numeric(7,2),
    is_rain             boolean     not null default false,
    humidity_avg        numeric(5,1),
    wind_speed          numeric(5,1),
    is_dust_day         boolean     not null default false,
    season              text,                              -- summer|winter|transition
    road_temp_max       numeric(5,1),                      -- 路面温度（气温 + 辐射增量）
    is_extreme_heat     boolean     not null default false,
    is_freeze_thaw      boolean     not null default false,
    cloudburst_index    numeric(5,2),                      -- 短时强降雨指数（排水致害相关）
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, region_code, day)
);
create index if not exists qa_cd_day_idx on public.qa_climate_daily (tenant_code, day);

-- --------------------------------------------------------------------------------------------
-- 2. 交通流量（日 × 道路）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_traffic_daily (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    road_name           text        not null,
    highway             text,
    lanes               integer,
    day                 date        not null,
    aadt                integer,                           -- 双向日均交通量
    heavy_count         integer,                           -- 重车数
    heavy_ratio         numeric(6,4),
    peak_hour           smallint,
    peak_hour_volume    integer,
    esal_18k            numeric(14,2),                     -- 当量单轴荷载（累计）
    is_weekend          boolean     not null default false,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, road_name, day)
);
create index if not exists qa_td_road_idx on public.qa_traffic_daily (tenant_code, road_name, day);

-- --------------------------------------------------------------------------------------------
-- 3. 材料老化
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_material_age (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    segment_code        text        not null,
    road_name           text,
    surface_type        text,                              -- AC|SMA|micro-surfacing|surface-treatment
    build_year          smallint,
    last_overlay_year   smallint,
    overlay_count       smallint    not null default 0,
    age_years           numeric(5,2),
    design_life_years   numeric(4,1),
    aging_ratio         numeric(6,4),                      -- 实际龄期 / 设计寿命
    oxidation_index     numeric(6,4),                      -- 氧化老化指数（高温+紫外线）
    raveling_index      numeric(6,4),                      -- 松散/掉粒指数
    binder_grade        text,
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, segment_code)
);

-- --------------------------------------------------------------------------------------------
-- 4. 历史施工
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_construction_history (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    segment_code        text        not null,
    road_name           text,
    event_date          date        not null,
    kind                text        not null,               -- new_build|major_overlay|minor_repair|
                                                            -- utility_excavation|patch|kerb_works
    layer_desc          text,
    thickness_mm        numeric(7,1),
    area_m2             numeric(12,2),
    contractor          text,
    quality_grade       text,                               -- A|B|C（施工质量等级）
    note                text,
    is_excavation       boolean     not null default false,  -- 是否开挖类（回填压实是主要病害诱因）
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, segment_code, event_date, kind)
);
create index if not exists qa_ch_seg_idx on public.qa_construction_history (tenant_code, segment_code, event_date);

-- --------------------------------------------------------------------------------------------
-- 5. 排水条件
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_drainage (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    segment_code        text        not null,
    road_name           text,
    drainage_type       text,                               -- kerb_gutter|median_drain|soakaway|surface
    curb_height_mm      numeric(6,1),
    culvert_count       smallint,
    inlet_spacing_m     numeric(7,1),
    groundwater_depth_m numeric(5,2),
    ponding_risk        numeric(6,4),                       -- 积水风险 0~1
    seepage_coeff_25c   numeric(8,4),                       -- 25℃ 渗水系数（公式基准点）
    seepage_coeff_40c   numeric(8,4),                       -- 40℃ 渗水系数（公式基准点）
    seepage_coeff_road_temp numeric(8,4),                   -- 该段路面温度下的渗水系数（逐段）
    drainage_score      numeric(6,2),                       -- 排水条件评分（越高越好）
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, segment_code)
);
alter table public.qa_drainage add column if not exists seepage_coeff_road_temp numeric(8,4);

-- --------------------------------------------------------------------------------------------
-- 6. 路基结构
--     说明：远程 BVR 的 bvr_t_base_ljlm 里 mqi/pqi 仅 19/1437 行有值、
--           sri/pssi/rdi/tci/bci 各仅 3 行（0.21%），**事实空置**，无法借其口径，
--           因此这里自建；指标名沿用 JTG 5210 的 SCI/SSI 语义但不声称实测。
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_subgrade (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    segment_code        text        not null,
    road_name           text,
    subgrade_type       text,                               -- sabkha|silty_sand|sandy|cemented_base
    soil_class          text,                               -- A-1|A-2|A-6（AASHTO）
    cbr_pct             numeric(5,1),
    deflection_mm       numeric(6,3),                       -- 弯沉
    ssi_score           numeric(6,2),                       -- 路面结构强度指数（0~100）
    sci_score           numeric(6,2),                       -- 路基技术状况指数（0~100）
    soil_sulfate_pct    numeric(6,3),                       -- 卡塔尔沿海盐渍土特征
    soil_chloride_ratio numeric(6,3),
    water_table_depth_m numeric(5,2),
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, segment_code)
);

-- --------------------------------------------------------------------------------------------
-- 7. 成因因子（每段 6 轴，供成因分析雷达图直接读取）
-- --------------------------------------------------------------------------------------------
create table if not exists public.qa_cause_feature (
    id                  bigserial primary key,
    tenant_code         text        not null default 'qa-demo',
    segment_code        text        not null,
    road_name           text,
    stake_start         text,
    -- 6 轴因子（0~1，越大越不利）
    traffic_factor      numeric(6,4) not null default 0,
    climate_factor      numeric(6,4) not null default 0,
    aging_factor        numeric(6,4) not null default 0,
    construction_factor numeric(6,4) not null default 0,
    drainage_factor     numeric(6,4) not null default 0,
    subgrade_factor     numeric(6,4) not null default 0,
    cause_score         numeric(6,2),                       -- 加权综合成因评分（0~100）
    main_cause          text,                               -- 贡献最大的轴
    raw_json            jsonb,                              -- 6 轴背后的原始工程取值
    weights_json        jsonb,                              -- 权重与加权贡献
    -- 标定与校核
    pci_measured        numeric(6,2),
    defect_count        integer     not null default 0,
    calibrated_to       text        not null default 'measured_pci',
    model_version       text        not null default 'cause-qa-v1.0',
    data_source         text        not null default 'derived',
    crt_time            timestamptz not null default now(),
    unique (tenant_code, segment_code)
);
create index if not exists qa_cf_seg_idx  on public.qa_cause_feature (tenant_code, segment_code);
create index if not exists qa_cf_road_idx on public.qa_cause_feature (tenant_code, road_name);
